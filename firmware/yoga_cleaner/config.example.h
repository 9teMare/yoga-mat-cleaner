// ============================================================================
// config.example.h  ->  复制为 config.h 后填写（config.h 不要提交到 git）
//
// 已经预先填好：服务器 IP、端口、设备 ID、用户名、CA 证书
// 你只需要填 3 项：WIFI_SSID、WIFI_PASSWORD、MQTT_PASSWORD（密码私发给你）
// ============================================================================
#pragma once

// ---------- Wi-Fi (2.4GHz，ESP32 不支持 5GHz) ----------
#define WIFI_SSID      "your-wifi"             // <-- 填
#define WIFI_PASSWORD  "your-wifi-password"    // <-- 填

// ---------- 设备身份 ----------
#define DEVICE_ID      "yoga-001"              // 同时作为 MQTT Client ID，必须唯一

// ---------- MQTT (阿里云服务器上的 Mosquitto) ----------
#define MQTT_HOST      "47.112.204.239"        // 服务器公网 IP，不带 mqtts:// 和端口
#define MQTT_PORT      8883                    // TLS 端口
#define MQTT_USERNAME  "yoga-001"              // = DEVICE_ID
#define MQTT_PASSWORD  "ask-software-lead"     // <-- 填：软件负责人私发的 yoga-001 密码
#define TOPIC_PREFIX   "yoga-cleaner"

// ---------- CA 根证书（= 同目录下的 yoga-ca.crt，已填好，不要改） ----------
static const char MQTT_CA_CERT[] = R"EOF(
-----BEGIN CERTIFICATE-----
MIIDDjCCAfagAwIBAgIUR6+YSTHpcZc/KxQ96vmH/QRuK6cwDQYJKoZIhvcNAQEL
BQAwHzEdMBsGA1UEAwwUWW9nYSBDbGVhbmVyIFJvb3QgQ0EwHhcNMjYxMjAzMDgw
MTMxWhcNMzYxMTMwMDgwMTMxWjAfMR0wGwYDVQQDDBRZb2dhIENsZWFuZXIgUm9v
dCBDQTCCASIwDQYJKoZIhvcNAQEBBQADggEPADCCAQoCggEBAMkOUTKewk3mrYoq
AuoFTZlLcXADKoGH34RqoKVI6pn3KegVnvkCSIKPRtD0ka0MWSFJ2sU4LNRx34Hp
EYBkxYRU3ZVXnyHYlx92F/FeWW7v/SdV9u0uXNaYw3aQNdVJ/CdfRVD0J9YjIYZu
C+7I0eRswEzpaGy0FqdyndfB20ng6xtKB8XFvVopV9QTMWSVP8R6x7k1/zvU48Gu
vGMIr6N+AVR2E3diBaINqYUz1CBXcP6prhoTYYBzS5iBzar7SWmz8bf4imjmPThu
LdD+GkzsSIwcVH8fmHkMxSfQtSZWEpdva4ZmCyMxS6SwvHTJ+PmoIbVcSuq+8DwQ
FG8Z2g8CAwEAAaNCMEAwDwYDVR0TAQH/BAUwAwEB/zAOBgNVHQ8BAf8EBAMCAQYw
HQYDVR0OBBYEFHoxbCz4VwycyrDzceqXpXDRyNMvMA0GCSqGSIb3DQEBCwUAA4IB
AQA3b/W7xO7W6UuhWWzu7wYaV4C+JpLRKyM1kUAL6D4cnncSyCBWsTg9Wd2t05Yu
CDUohsDL7NVHZBEpK5OczpoYIvbhkz6S4BR7CjRJ5FQONhspHaSSnOaSrJDXs+nt
XA5AuJZLcNARA+C27CY4rqQGITS3YFZhe1QgOiFEz1C5ehqDaK8shOu3FuvopReM
sU3ghro4Y07V0/L7HGOWfbY5sYLYLstsOf/+MCcytT20OtheUYzzRMXRH5fK5N6k
65wxiWjeabRsCpf4EiNvzoXQPlGmtxw0wmjUth3/xcbQCRoE89drC1KYL00UxgHA
4jpIX5VULCFH9u/gv4Fe2Icv
-----END CERTIFICATE-----
)EOF";
