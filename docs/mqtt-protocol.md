# ESP32 清洁器 MQTT 对接说明

设备 ID 为 `yoga-001`。消息使用 UTF-8 JSON；协议版本为字符串 `"1.0"`，时间戳为 UTC Unix 秒。以下示例均为单条消息，为便于阅读进行了排版。

## 设备上报状态心跳

订阅 `yoga-cleaner/yoga-001/state`，QoS 1，retain 开启。每次 MQTT 连接成功立即发送当前状态，之后在线期间每 2 秒发送一次，包括待机、暂停和结束状态。设备处理新命令或状态变化时也会立即上报。网络延迟可能影响实际到达时间；重连后从当前状态继续上报。

```json
{
  "protocol_version": "1.0",
  "device_id": "yoga-001",
  "timestamp": 1796300003,
  "status": "RUNNING",
  "mode": "QUICK",
  "progress": 30,
  "remaining_time": 7,
  "error_code": 0,
  "simulated": false
}
```

| 字段 | 类型 | 含义 |
|---|---|---|
| `status` | 字符串 | 当前固件会上报 `IDLE`、`RUNNING`、`PAUSED`、`STOPPED` 或 `COMPLETED` |
| `mode` | 字符串 | `QUICK` 为 10 秒，`STANDARD` 为 20 秒，`DEEP_CLEAN` 为 30 秒 |
| `progress` | 整数，0–100 | 按累计运行毫秒计算，向下取整。暂停冻结，继续后累加，正常完成为 100，待机与手动中止为 0 |
| `remaining_time` | 整数，秒 | 剩余毫秒向上取整到秒。暂停保留剩余值，待机、停止与完成为 0 |
| `error_code` / `simulated` | 整数 / 布尔值 | 当前 GPIO4 固件正常状态为 `0`，设备本地计时上报 `false` |

示例是 10 秒模式累计运行 3 秒时的快照。心跳按 MQTT 会话的 2 秒节拍发送；若要主动获取当前进度，可下发 `GET_STATUS`。刚订阅时可能先收到上一次保留的状态；在线状态可同时查看 `yoga-cleaner/yoga-001/availability`。

## 后端下发与设备回执

发布到 `yoga-cleaner/yoga-001/command`，QoS 1，retain 关闭。以下 `GET_STATUS` 示例可直接用于手动联调，每发一条新命令就换一个 `command_id`。生产端 `timestamp` 填发送时的 UTC Unix 秒；手动测试填 `0` 可跳过 30 秒过期检查。

```json
{
  "protocol_version": "1.0",
  "device_id": "yoga-001",
  "command_id": "test-status-001",
  "action": "GET_STATUS",
  "parameters": {},
  "timestamp": 0
}
```

支持 `START`、`SET_MODE`、`PAUSE`、`RESUME`、`STOP`、`GET_STATUS`。`START` 和 `SET_MODE` 的 `parameters` 中须提供 `mode`，例如 `{"mode":"QUICK"}`。其余命令使用空对象。设备按 `command_id` 去重，重复命令返回缓存的回执。

后端订阅 `yoga-cleaner/yoga-001/ack`（QoS 1，retain 关闭）并用 `command_id` 匹配回执。成功处理上述命令时，回执如下。

```json
{"protocol_version":"1.0","device_id":"yoga-001","command_id":"test-status-001","result":"ACCEPTED","message":"status published","timestamp":1796300003}
```

串口设为 `115200`。`[mqtt RX]` 后跟命令主题和原始消息；`[mqtt TX]` 后跟成功发送给 broker 的心跳或 ACK；`[mqtt TX FAILED]` 表示本次发送失败。无效 JSON 或缺少 `command_id` 时串口显示忽略原因。
