// ============================================================================
// Yoga Mat Cleaner - ESP32 参考固件 (协议 v1.0)
//
// 依赖 (Arduino IDE -> 库管理器):
//   - "MQTT" by Joel Gaehwiler (256dpi/arduino-mqtt)  >= 2.5.2   <- 支持 QoS1 发布 / 遗嘱 / retain
//   - "ArduinoJson" by Benoit Blanchon                 >= 7.0
// 开发板: esp32 by Espressif Systems (Arduino-ESP32 core 2.x 或 3.x)
//
// 使用:
//   1. 复制 config.example.h 为 config.h，填入软件端给的参数
//   2. 按实际接线修改下方 "引脚定义" 和 "传感器开关"
//   3. 编译烧录，打开串口监视器 115200
//
// 结构: loop() 全程非阻塞。急停走中断 + 每轮轮询，不依赖网络。
// ============================================================================

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <MQTT.h>
#include <ArduinoJson.h>
#include <time.h>
#include "soc/gpio_reg.h"
#include "soc/soc.h"
#include "config.h"

#define FW_VERSION "0.1.0"
#define PROTOCOL_VERSION "1.0"

// ============================ 引脚定义 (按实际接线修改) ============================
#define PIN_MOTOR        25   // 电机 继电器/MOSFET，HIGH = 运行
#define PIN_PUMP         26   // 水泵 继电器/MOSFET，HIGH = 运行
#define PIN_ESTOP        27   // 急停按钮输入
#define ESTOP_ACTIVE_LEVEL HIGH  // 推荐常闭(NC)接 GND + 内部上拉: 正常=LOW，按下/断线=HIGH
#define PIN_STATUS_LED    2   // 板载 LED，联网状态指示

// ============================ 传感器开关 (没有就设 0) ============================
#define HAS_WATER_SENSOR  0   // 水位传感器 (模拟量)
#define PIN_WATER_LEVEL  34   // ADC1 引脚 (Wi-Fi 开启时不能用 ADC2)
#define WATER_ADC_EMPTY  500  // 校准: 空水箱 ADC 读数
#define WATER_ADC_FULL  3000  // 校准: 满水箱 ADC 读数
#define WATER_LOW_PERCENT 10  // 低于此值报 ERROR(2)

// ============================ 清洁参数 (设备侧拥有) ============================
const uint32_t PREPARE_MS = 1500;  // 预备阶段 (水泵预喷等)
// 标称时长（秒）= 用户看到的预估时间：快速 10 / 标准 20 / 深度 30
uint32_t modeDurationSec(const char* m) {
  if (!strcmp(m, "QUICK")) return 10;
  if (!strcmp(m, "DEEP_CLEAN")) return 30;
  return 20;  // STANDARD
}
// 每次实际清洁时长 = 标称值 + 0~2 秒随机：快速 10~12 秒、标准 20~22 秒、深度 30~32 秒（random() 使用硬件随机数）
uint32_t actualRunMs = 20000;

// ============================ 协议常量 ============================
const uint32_t HEARTBEAT_MS = 30000;        // 空闲时 state 心跳
const uint32_t RUN_STATE_MS = 1000;         // 运行中 state 进度上报（每次清洁只有 10~30 秒，需每秒更新）
const uint32_t TELEMETRY_RUN_MS = 2000;
const uint32_t TELEMETRY_IDLE_MS = 10000;
const uint32_t STALE_COMMAND_SEC = 30;      // 超过 30 秒的旧命令拒绝执行
const int MQTT_KEEPALIVE_SEC = 30;

// ============================ 全局状态 ============================
WiFiClientSecure net;
MQTTClient mqtt(1024);  // 缓冲区 1024 字节，默认 128 不够

char T_COMMAND[96], T_ACK[96], T_STATE[96], T_TELEMETRY[96], T_EVENT[96], T_AVAIL[96];
char LWT_PAYLOAD[128];

enum Status { IDLE, PREPARING, RUNNING, PAUSED, COMPLETED, STOPPED, ERROR_ };
const char* STATUS_STR[] = {"IDLE", "PREPARING", "RUNNING", "PAUSED", "COMPLETED", "STOPPED", "ERROR"};

Status status = IDLE;
char mode[16] = "STANDARD";
uint32_t phaseStartMs = 0;   // 当前 PREPARING/RUNNING 阶段开始时间
uint32_t elapsedMs = 0;      // 已清洁时长 (暂停时冻结)
int errorCode = 0;
bool stateDirty = true;

volatile bool estopIsrFlag = false;

// 命令队列: MQTT 回调里不能 publish，只入队，在 loop() 中处理
const int CMD_QUEUE_LEN = 4;
String cmdQueue[CMD_QUEUE_LEN];
int cmdHead = 0, cmdCount = 0;

// 最近处理过的 command_id，用于去重（重复命令只重发 ACK，不重复执行）
struct RecentCmd { char id[48]; char result[10]; char msg[64]; };
const int RECENT_LEN = 16;
RecentCmd recent[RECENT_LEN];
int recentNext = 0;

// ============================ 工具函数 ============================
uint32_t currentElapsedMs();  // 前置声明
uint32_t nowEpoch() {
  time_t t = time(nullptr);
  return t > 1700000000 ? (uint32_t)t : 0;  // 未对时返回 0
}

void setOutputs(bool motor, bool pump) {
  digitalWrite(PIN_MOTOR, motor ? HIGH : LOW);
  digitalWrite(PIN_PUMP, pump ? HIGH : LOW);
}

void applyOutputsForStatus() {
  switch (status) {
    case PREPARING: setOutputs(false, true); break;   // 预喷水
    case RUNNING:   setOutputs(true, true);  break;   // 刷洗 + 喷水 (按实际流程改)
    default:        setOutputs(false, false); break;
  }
}

void setStatus(Status s) {
  if (s == RUNNING || s == PREPARING) phaseStartMs = millis();
  status = s;
  applyOutputsForStatus();
  stateDirty = true;
}

// 急停中断: 直接写寄存器关输出 (IRAM 安全)，再置标志让 loop 处理状态
void IRAM_ATTR onEstopIsr() {
  REG_WRITE(GPIO_OUT_W1TC_REG, (1UL << PIN_MOTOR) | (1UL << PIN_PUMP));  // 仅适用于 GPIO < 32
  estopIsrFlag = true;
}

int readWaterPercent() {
#if HAS_WATER_SENSOR
  int raw = analogRead(PIN_WATER_LEVEL);
  int pct = map(raw, WATER_ADC_EMPTY, WATER_ADC_FULL, 0, 100);
  return constrain(pct, 0, 100);
#else
  return -1;
#endif
}

// ============================ 发布 ============================
bool publishJson(const char* topic, JsonDocument& doc, bool retained, int qos) {
  if (!mqtt.connected()) return false;
  char buf[768];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  if (n == 0 || n >= sizeof(buf)) return false;
  return mqtt.publish(topic, buf, retained, qos);
}

void publishAvailability(const char* s) {
  JsonDocument d;
  d["device_id"] = DEVICE_ID;
  d["status"] = s;
  d["timestamp"] = nowEpoch();
  publishJson(T_AVAIL, d, true, 1);
}

void publishState() {
  uint32_t nominal = modeDurationSec(mode);
  uint32_t doneMs = currentElapsedMs();
  int progress = 0;
  uint32_t remaining = 0;
  if (status == COMPLETED) progress = 100;
  else if (status == RUNNING || status == PAUSED) {
    float frac = min(1.0f, (float)doneMs / actualRunMs);
    progress = min(99, (int)(frac * 100));
    remaining = (uint32_t)(nominal * (1.0f - frac) + 0.5f);  // 预估从标称值开始，和实际结束同时到 0
  } else if (status == PREPARING) remaining = nominal;

  JsonDocument d;
  d["protocol_version"] = PROTOCOL_VERSION;
  d["device_id"] = DEVICE_ID;
  d["timestamp"] = nowEpoch();
  d["status"] = STATUS_STR[status];
  d["mode"] = mode;
  d["progress"] = progress;
  d["remaining_time"] = remaining;
  d["error_code"] = errorCode;
  d["simulated"] = false;  // 进度由设备计时逻辑真实驱动
  if (publishJson(T_STATE, d, true, 1)) stateDirty = false;
}

void publishTelemetry() {
  JsonDocument d;
  d["protocol_version"] = PROTOCOL_VERSION;
  d["device_id"] = DEVICE_ID;
  d["timestamp"] = nowEpoch();
  JsonObject s = d["sensors"].to<JsonObject>();
  s["motor_running"] = digitalRead(PIN_MOTOR) == HIGH;
  s["pump_running"] = digitalRead(PIN_PUMP) == HIGH;
#if HAS_WATER_SENSOR
  s["water_level"] = readWaterPercent();
#endif
  s["rssi"] = WiFi.RSSI();
  // 只上报真实存在的传感器。如果某个值是假的/演示用的，把名字加进 simulated_sensors:
  // d["simulated_sensors"].add("temperature");
  publishJson(T_TELEMETRY, d, false, 0);
}

void publishEvent(const char* event, const char* message) {
  JsonDocument d;
  d["protocol_version"] = PROTOCOL_VERSION;
  d["device_id"] = DEVICE_ID;
  d["timestamp"] = nowEpoch();
  d["event"] = event;
  d["message"] = message;
  d["data"]["mode"] = mode;
  publishJson(T_EVENT, d, false, 1);
}

void sendAck(const char* commandId, const char* result, const char* message) {
  JsonDocument d;
  d["protocol_version"] = PROTOCOL_VERSION;
  d["command_id"] = commandId;
  d["device_id"] = DEVICE_ID;
  d["result"] = result;
  d["message"] = message;
  d["timestamp"] = nowEpoch();
  publishJson(T_ACK, d, false, 1);
}

// ============================ 状态机 / 命令 ============================
bool isAllowed(const char* a) {
  bool start_like = (status == IDLE || status == COMPLETED || status == STOPPED);
  if (!strcmp(a, "GET_STATUS") || !strcmp(a, "STOP")) return true;
  if (!strcmp(a, "START") || !strcmp(a, "SET_MODE")) return start_like;
  if (!strcmp(a, "PAUSE")) return status == RUNNING;
  if (!strcmp(a, "RESUME")) return status == PAUSED;
  return false;
}

bool validMode(const char* m) {
  return m && (!strcmp(m, "QUICK") || !strcmp(m, "STANDARD") || !strcmp(m, "DEEP_CLEAN"));
}

bool estopActive() { return digitalRead(PIN_ESTOP) == ESTOP_ACTIVE_LEVEL; }

void enterError(int code, const char* msg) {
  errorCode = code;
  setStatus(ERROR_);  // setStatus 会关闭所有输出
  publishEvent(code == 1 ? "EMERGENCY_STOP" : "ERROR", msg);
}

// 执行命令，返回 result，并写入 msgOut
const char* executeCommand(JsonDocument& cmd, char* msgOut, size_t msgLen) {
  const char* deviceId = cmd["device_id"] | "";
  const char* action = cmd["action"] | "";
  uint32_t ts = cmd["timestamp"] | 0;

  if (strcmp(deviceId, DEVICE_ID)) { snprintf(msgOut, msgLen, "device_id mismatch"); return "REJECTED"; }
  uint32_t now = nowEpoch();
  if (now && ts && now > ts + STALE_COMMAND_SEC) { snprintf(msgOut, msgLen, "stale command"); return "REJECTED"; }
  if (!isAllowed(action)) { snprintf(msgOut, msgLen, "%s not allowed in %s", action, STATUS_STR[status]); return "REJECTED"; }

  if (!strcmp(action, "START") || !strcmp(action, "SET_MODE")) {
    const char* m = cmd["parameters"]["mode"] | "";
    if (!validMode(m)) { snprintf(msgOut, msgLen, "invalid mode"); return "REJECTED"; }
    strlcpy(mode, m, sizeof(mode));
    if (!strcmp(action, "SET_MODE")) { stateDirty = true; snprintf(msgOut, msgLen, "mode set"); return "ACCEPTED"; }
    if (estopActive()) { snprintf(msgOut, msgLen, "emergency stop active"); return "REJECTED"; }
#if HAS_WATER_SENSOR
    if (readWaterPercent() < WATER_LOW_PERCENT) { snprintf(msgOut, msgLen, "water level too low"); return "REJECTED"; }
#endif
    errorCode = 0;
    elapsedMs = 0;
    actualRunMs = modeDurationSec(mode) * 1000UL + random(0, 2001);
    Serial.printf("[run] %s nominal %lus actual %lums\n", mode, modeDurationSec(mode), actualRunMs);
    setStatus(PREPARING);
    publishEvent("CLEANING_STARTED", "");
    snprintf(msgOut, msgLen, "Command accepted");
    return "ACCEPTED";
  }
  if (!strcmp(action, "STOP")) {
    if (status == ERROR_) {
      if (estopActive()) { snprintf(msgOut, msgLen, "emergency stop still pressed"); return "REJECTED"; }
      errorCode = 0;
      setStatus(IDLE);
      snprintf(msgOut, msgLen, "error cleared");
      return "ACCEPTED";
    }
    if (status == PREPARING || status == RUNNING || status == PAUSED) {
      setStatus(STOPPED);
      publishEvent("CLEANING_STOPPED", "stopped by remote command");
    }
    snprintf(msgOut, msgLen, "stopped");
    return "ACCEPTED";
  }
  if (!strcmp(action, "PAUSE")) {
    elapsedMs += millis() - phaseStartMs;
    setStatus(PAUSED);
    snprintf(msgOut, msgLen, "paused");
    return "ACCEPTED";
  }
  if (!strcmp(action, "RESUME")) {
    setStatus(RUNNING);
    snprintf(msgOut, msgLen, "resumed");
    return "ACCEPTED";
  }
  // GET_STATUS
  stateDirty = true;
  snprintf(msgOut, msgLen, "status published");
  return "ACCEPTED";
}

void handleCommand(const String& payload) {
  JsonDocument cmd;
  if (deserializeJson(cmd, payload)) { Serial.println("[cmd] bad JSON, dropped"); return; }
  const char* commandId = cmd["command_id"] | "";
  if (!*commandId) { Serial.println("[cmd] missing command_id, dropped"); return; }

  for (int i = 0; i < RECENT_LEN; i++) {
    if (!strcmp(recent[i].id, commandId)) {  // 重复命令: 重发原 ACK，不再执行
      sendAck(commandId, recent[i].result, recent[i].msg);
      return;
    }
  }
  char msg[64];
  const char* result = executeCommand(cmd, msg, sizeof(msg));
  RecentCmd& r = recent[recentNext];
  recentNext = (recentNext + 1) % RECENT_LEN;
  strlcpy(r.id, commandId, sizeof(r.id));
  strlcpy(r.result, result, sizeof(r.result));
  strlcpy(r.msg, msg, sizeof(r.msg));

  Serial.printf("[cmd] %s -> %s (%s)\n", (const char*)(cmd["action"] | "?"), result, msg);
  sendAck(commandId, result, msg);
  publishState();
}

void onMqttMessage(String& topic, String& payload) {
  if (cmdCount >= CMD_QUEUE_LEN) { Serial.println("[cmd] queue full, dropped"); return; }
  cmdQueue[(cmdHead + cmdCount) % CMD_QUEUE_LEN] = payload;
  cmdCount++;
}

// ============================ 本地安全 + 清洁计时 (不依赖网络) ============================
void checkSafety() {
  static uint32_t estopSinceMs = 0;
  bool active = estopActive() || estopIsrFlag;
  estopIsrFlag = false;
  if (active) {
    setOutputs(false, false);
    if (!(status == ERROR_ && errorCode == 1)) {
      enterError(1, "emergency stop pressed");
      Serial.println("[safety] EMERGENCY STOP");
    }
    estopSinceMs = millis();
  } else if (status == ERROR_ && errorCode == 1 && millis() - estopSinceMs > 500) {
    // 急停释放 -> 回到 IDLE，不会自动重新启动
    errorCode = 0;
    setStatus(IDLE);
    Serial.println("[safety] emergency stop released -> IDLE");
  }
#if HAS_WATER_SENSOR
  if ((status == RUNNING || status == PREPARING) && readWaterPercent() < WATER_LOW_PERCENT) {
    enterError(2, "water level too low");
  }
#endif
}

void updateCleaning() {
  if (status == PREPARING && millis() - phaseStartMs >= PREPARE_MS) {
    setStatus(RUNNING);
  } else if (status == RUNNING) {
    uint32_t done = elapsedMs + (millis() - phaseStartMs);
    if (done >= actualRunMs) {
      elapsedMs = done;
      setStatus(COMPLETED);
      publishEvent("CLEANING_COMPLETED", "");
    }
  }
}

uint32_t currentElapsedMs() {
  return status == RUNNING ? elapsedMs + (millis() - phaseStartMs) : elapsedMs;
}

// ============================ 网络 (非阻塞重连) ============================
void ensureWifi() {
  static uint32_t lastTry = 0;
  if (WiFi.status() == WL_CONNECTED) return;
  if (millis() - lastTry < 10000 && lastTry != 0) return;
  lastTry = millis();
  Serial.println("[wifi] connecting...");
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void ensureMqtt() {
  static uint32_t nextTry = 0, backoff = 1000;
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED) return;
  if (millis() < nextTry) return;

  // 首次连接前等待 NTP 对时 (TLS 证书校验 & 时间戳需要)，最多等 10 秒
  static uint32_t wifiUpMs = 0;
  if (!wifiUpMs) wifiUpMs = millis();
  if (!nowEpoch() && millis() - wifiUpMs < 10000) return;

  Serial.printf("[mqtt] connecting to %s:%d ...\n", MQTT_HOST, MQTT_PORT);
  if (mqtt.connect(DEVICE_ID, MQTT_USERNAME, MQTT_PASSWORD)) {  // 阻塞 1~3 秒 (TLS 握手)，期间急停中断仍有效
    Serial.println("[mqtt] connected");
    backoff = 1000;
    mqtt.subscribe(T_COMMAND, 1);
    publishAvailability("ONLINE");
    publishState();
  } else {
    Serial.printf("[mqtt] failed, err=%d rc=%d, retry in %lus\n", mqtt.lastError(), mqtt.returnCode(), backoff / 1000);
    nextTry = millis() + backoff;
    backoff = min<uint32_t>(backoff * 2, 30000);
  }
}

// ============================ setup / loop ============================
void setup() {
  // 第一件事: 输出置安全状态
  pinMode(PIN_MOTOR, OUTPUT);
  pinMode(PIN_PUMP, OUTPUT);
  setOutputs(false, false);
  pinMode(PIN_ESTOP, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_ESTOP), onEstopIsr, ESTOP_ACTIVE_LEVEL == HIGH ? RISING : FALLING);
  pinMode(PIN_STATUS_LED, OUTPUT);

  Serial.begin(115200);
  Serial.printf("\nYoga Cleaner FW %s, device %s\n", FW_VERSION, DEVICE_ID);

  snprintf(T_COMMAND, sizeof(T_COMMAND), "%s/%s/command", TOPIC_PREFIX, DEVICE_ID);
  snprintf(T_ACK, sizeof(T_ACK), "%s/%s/ack", TOPIC_PREFIX, DEVICE_ID);
  snprintf(T_STATE, sizeof(T_STATE), "%s/%s/state", TOPIC_PREFIX, DEVICE_ID);
  snprintf(T_TELEMETRY, sizeof(T_TELEMETRY), "%s/%s/telemetry", TOPIC_PREFIX, DEVICE_ID);
  snprintf(T_EVENT, sizeof(T_EVENT), "%s/%s/event", TOPIC_PREFIX, DEVICE_ID);
  snprintf(T_AVAIL, sizeof(T_AVAIL), "%s/%s/availability", TOPIC_PREFIX, DEVICE_ID);
  snprintf(LWT_PAYLOAD, sizeof(LWT_PAYLOAD), "{\"device_id\":\"%s\",\"status\":\"OFFLINE\",\"timestamp\":0}", DEVICE_ID);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  configTime(0, 0, "ntp.aliyun.com", "ntp.tencent.com", "cn.pool.ntp.org");  // UTC epoch

  net.setCACert(MQTT_CA_CERT);
  mqtt.begin(MQTT_HOST, MQTT_PORT, net);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_SEC);
  mqtt.setCleanSession(true);  // 不让 broker 缓存离线期间的命令 -> 重连后不会执行旧命令
  mqtt.setTimeout(5000);
  mqtt.setWill(T_AVAIL, LWT_PAYLOAD, true, 1);  // 遗嘱: 异常断线时 broker 代发 OFFLINE (retained)
  mqtt.onMessage(onMqttMessage);
}

void loop() {
  checkSafety();       // 1. 安全永远第一，不依赖网络
  updateCleaning();    // 2. 清洁计时 / 状态推进
  ensureWifi();        // 3. 网络维护 (非阻塞)
  ensureMqtt();

  digitalWrite(PIN_STATUS_LED, mqtt.connected() ? HIGH : (millis() / 250) % 2);

  if (!mqtt.connected()) return;
  mqtt.loop();

  while (cmdCount > 0) {
    String p = cmdQueue[cmdHead];
    cmdHead = (cmdHead + 1) % CMD_QUEUE_LEN;
    cmdCount--;
    handleCommand(p);
  }

  static uint32_t lastState = 0, lastTel = 0, lastBootEvt = 0;
  bool active = (status == RUNNING || status == PREPARING);
  uint32_t now = millis();
  if (stateDirty || now - lastState >= (active ? RUN_STATE_MS : HEARTBEAT_MS)) {
    publishState();
    lastState = now;
  }
  if (now - lastTel >= (active ? TELEMETRY_RUN_MS : TELEMETRY_IDLE_MS)) {
    publishTelemetry();
    lastTel = now;
  }
  if (!lastBootEvt) {
    publishEvent("BOOT", "firmware " FW_VERSION);
    lastBootEvt = 1;
  }
}
