# Yoga Mat Cleaning Machine
## Hardware–Software Integration Handoff

**Project:** Smart Yoga Mat Cleaning Machine  
**Document:** Hardware–Software Integration Specification  
**Version:** 1.0  
**Status:** Initial Draft  
**Firmware:** ESP32 + Arduino  
**IoT Protocol:** MQTT 3.1.1 + JSON  
**Backend:** Python FastAPI  
**Frontend:** Next.js  
**MQTT Broker:** EMQX Cloud (Mainland China region)

---

# 1. Project Objective

Build an IoT-enabled yoga mat cleaning machine that supports remote control, real-time status monitoring, and cleaning history.

The initial goal is to deliver a working Hackathon prototype, not a production-ready commercial product.

### Core Features

- Remote start / stop cleaning
- Cleaning mode selection
- Real-time device status
- Cleaning progress monitoring
- Sensor data monitoring (where supported by hardware)
- Device online / offline detection
- Cleaning history
- Error reporting

# 2. System Architecture

```text
                 User
                  |
                  v
          Next.js Dashboard
                  |
          REST API / WebSocket
                  |
                  v
           FastAPI Backend
                  |
             MQTT Client
                  |
                  v
           EMQX Cloud (CN)
                  |
             MQTTS : 8883
                  |
                  v
          ESP32 + Arduino
                  |
          GPIO / Sensors
                  |
                  v
       Yoga Mat Cleaning Machine
```

### Architecture Responsibilities

| Component | Responsibility |
|---|---|
| ESP32 | Hardware control and telemetry |
| Arduino Firmware | Device logic and MQTT client |
| EMQX Cloud | MQTT message broker |
| FastAPI | Business logic and device management |
| SQLite | Device states and cleaning history |
| Next.js | User interface |
| WebSocket | Real-time frontend updates |

The frontend must communicate with the backend rather than directly connecting to MQTT.

# 3. Team Responsibilities

## 3.1 Software / IoT Lead

**Owner: Software Engineer**

Responsible for system architecture, communication protocol and cloud integration.

Deliverables:

- Define MQTT topics and message formats
- Define JSON schemas
- Set up EMQX Cloud
- Implement MQTT Publisher / Subscriber
- Develop FastAPI backend
- Implement device registration and status management
- Develop Next.js dashboard
- Implement WebSocket updates
- Implement command acknowledgement and timeout handling
- Maintain integration documentation
- Perform end-to-end testing

## 3.2 Hardware / Firmware Engineer

**Owner: Hardware Engineer**

Responsible for ESP32 firmware and physical hardware integration.

Deliverables:

- ESP32 hardware setup
- GPIO pin mapping
- Arduino firmware development
- Wi-Fi connectivity
- MQTT client integration
- Subscribe to device command topic
- Publish device state and telemetry
- Implement command acknowledgement
- Integrate motors, pumps and sensors
- Implement automatic reconnection
- Implement local safety mechanisms
- Provide firmware source code and hardware documentation

# 4. Hardware–Software Interface Requirements

The hardware engineer must provide the following information.

| Item | Required Information |
|---|---|
| MCU | Exact ESP32 model |
| Firmware | Arduino framework and library versions |
| GPIO | Pin mapping |
| Motor | Model, voltage and control interface |
| Pump | Model, voltage and control interface |
| Sensors | Sensor types and available readings |
| Power | Power supply specifications |
| Wi-Fi | Connection and reconnection status |
| Firmware | Source code and flashing instructions |
| State Machine | Supported device states |

### Hardware Handover Deliverables

1. Hardware specification
2. Circuit diagram / wiring diagram
3. GPIO mapping
4. Arduino source code
5. Dependency list
6. Firmware flashing instructions
7. List of supported commands
8. List of available sensor readings

# 5. MQTT Communication Protocol

## 5.1 Connection Configuration

| Parameter | Value |
|---|---|
| Protocol | MQTT 3.1.1 |
| Transport | MQTT over TLS |
| Port | 8883 |
| Payload | JSON / UTF-8 |
| Authentication | Username + Password |
| QoS | Topic-dependent |
| Broker | EMQX Cloud |

All clients must use TLS when communicating over the public internet.

## 5.2 Topic Naming Convention

Base format:

```text
yoga-cleaner/{device_id}/{message_type}
```

| Topic | Direction | QoS | Retain |
|---|---|---|---|
| `{id}/command` | Backend → Device | 1 | No |
| `{id}/ack` | Device → Backend | 1 | No |
| `{id}/state` | Device → Backend | 1 | Yes |
| `{id}/telemetry` | Device → Backend | 0 | No |
| `{id}/event` | Device → Backend | 1 | No |
| `{id}/availability` | Device → Backend | 1 | Yes |

Example device ID: `yoga-001`

Example topic:

```text
yoga-cleaner/yoga-001/command
yoga-cleaner/yoga-001/state
```

## 5.3 Command Message

Backend publishes commands to the device.

```json
{
  "protocol_version": "1.0",
  "command_id": "cmd-000001",
  "device_id": "yoga-001",
  "action": "START",
  "parameters": {
    "mode": "DEEP_CLEAN"
  },
  "timestamp": 1796280000
}
```

### Supported Commands

| Command | Parameters | Description |
|---|---|---|
| START | mode | Start cleaning |
| STOP | None | Stop cleaning |
| PAUSE | None | Pause cleaning |
| RESUME | None | Resume cleaning |
| SET_MODE | mode | Set cleaning mode |
| GET_STATUS | None | Request current state |

Supported modes:

- QUICK
- STANDARD
- DEEP_CLEAN

Commands must be validated against the current device state before execution.

## 5.4 Command Acknowledgement

Device publishes an ACK after receiving a command.

```json
{
  "protocol_version": "1.0",
  "command_id": "cmd-000001",
  "device_id": "yoga-001",
  "result": "ACCEPTED",
  "message": "Command accepted",
  "timestamp": 1796280001
}
```

Supported results:

- ACCEPTED
- REJECTED
- FAILED

An ACCEPTED response only confirms that the command was accepted. It does not mean that the cleaning process has completed.

The backend should correlate ACK messages using `command_id`.

## 5.5 Device State Message

Device publishes state updates.

```json
{
  "protocol_version": "1.0",
  "device_id": "yoga-001",
  "timestamp": 1796280000,
  "status": "RUNNING",
  "mode": "DEEP_CLEAN",
  "progress": 45,
  "remaining_time": 480,
  "error_code": 0
}
```

### Supported Device States

| State | Description |
|---|---|
| IDLE | Standby |
| PREPARING | Preparing to clean |
| RUNNING | Cleaning |
| PAUSED | Paused |
| COMPLETED | Cleaning completed |
| STOPPED | Manually stopped |
| ERROR | Device error |

Progress should be an integer from 0 to 100.

Progress and remaining time should reflect actual hardware logic or be explicitly marked as simulated data.

## 5.6 Telemetry Message

Device publishes sensor readings.

```json
{
  "protocol_version": "1.0",
  "device_id": "yoga-001",
  "timestamp": 1796280000,
  "sensors": {
    "water_level": 80,
    "temperature": 35.5,
    "motor_running": true
  }
}
```

Only implemented and available sensors should be reported.

Optional sensor fields may be omitted.

## 5.7 Availability Message

Device publishes online status.

Online:

```json
{
  "device_id": "yoga-001",
  "status": "ONLINE",
  "timestamp": 1796280000
}
```

Offline:

```json
{
  "device_id": "yoga-001",
  "status": "OFFLINE",
  "timestamp": 1796280000
}
```

Configure MQTT Last Will and Testament (LWT) so the broker can publish OFFLINE if the device disconnects unexpectedly.

# 6. MQTT Operational Requirements

| Parameter | Initial Setting |
|---|---|
| Command QoS | 1 |
| ACK QoS | 1 |
| State QoS | 1 |
| Telemetry QoS | 0 |
| Event QoS | 1 |
| Heartbeat | Every 30 seconds |
| Telemetry interval | Every 5–10 seconds |
| ACK timeout | 5 seconds |
| Transport security | TLS 1.2+ |

Additional requirements:

- Command IDs must be unique.
- Device must prevent duplicate command execution.
- Commands must not use retained messages.
- State should use retained messages.
- Device must reconnect automatically after network interruption.
- Device must not automatically execute stale commands after reconnecting.
- STOP and emergency stop must be handled locally and safely.
- MQTT credentials must not be exposed in frontend code.

# 7. Backend Requirements

Technology: Python FastAPI.

### Core Modules

```text
backend/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── devices.py
│   │   └── cleaning.py
│   ├── mqtt/
│   │   ├── client.py
│   │   ├── publisher.py
│   │   └── subscriber.py
│   ├── services/
│   │   ├── device_service.py
│   │   └── cleaning_service.py
│   ├── models/
│   └── database/
└── requirements.txt
```

### Required API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/devices` | List devices |
| GET | `/api/devices/{id}` | Device details |
| GET | `/api/devices/{id}/state` | Current state |
| POST | `/api/devices/{id}/commands` | Send command |
| GET | `/api/devices/{id}/history` | Cleaning history |
| GET | `/api/health` | Backend health check |

### Backend Responsibilities

- Validate incoming MQTT messages.
- Publish device commands.
- Track command acknowledgement.
- Maintain latest device state.
- Persist cleaning history.
- Handle device online/offline status.
- Broadcast updates through WebSocket.

# 8. Frontend Requirements

Technology: Next.js.

### Dashboard Features

1. Device online/offline indicator
2. Start / Stop controls
3. Cleaning mode selection
4. Cleaning progress indicator
5. Remaining time
6. Water level (if sensor available)
7. Error messages
8. Cleaning history

The UI must clearly distinguish real sensor data from simulated demo data.

# 9. Deployment Plan

### Recommended Deployment

| Service | Deployment |
|---|---|
| MQTT Broker | EMQX Cloud, Mainland China region |
| Backend | Mainland China VPS / ECS |
| Database | SQLite |
| Frontend | Same backend server initially |
| Device | ESP32 connecting through Wi-Fi |

The Backend and MQTT Broker should ideally be deployed in the same geographical region.

For the initial prototype, use a single backend instance.

No Kubernetes or microservices are required.

# 10. Integration & Testing Plan

### Phase 1: Protocol Agreement

Software:
- Publish MQTT specification.
- Define JSON schemas.
- Configure broker.

Hardware:
- Confirm ESP32 model.
- Provide GPIO mapping.
- Confirm available hardware functions.

### Phase 2: Independent Development

Software:
- Implement Mock Device.
- Implement MQTT integration.
- Implement FastAPI.
- Implement dashboard.

Hardware:
- Implement Wi-Fi.
- Implement MQTT client.
- Implement command handling.
- Implement telemetry publishing.

### Phase 3: Integration

- Connect real ESP32 to broker.
- Test START / STOP.
- Test state updates.
- Test telemetry.
- Test command ACK.
- Test reconnection.
- Test offline detection.

### Phase 4: Demo Preparation

- Complete end-to-end workflow.
- Verify real hardware operation.
- Prepare demonstration scenarios.
- Handle network and hardware failures.

# 11. Acceptance Criteria

The prototype is considered ready when:

- [ ] ESP32 successfully connects to MQTT Broker.
- [ ] Backend receives device state.
- [ ] Dashboard displays online/offline status.
- [ ] User can remotely start cleaning.
- [ ] User can remotely stop cleaning.
- [ ] Device publishes command acknowledgement.
- [ ] Dashboard displays cleaning progress.
- [ ] Sensor data is displayed when available.
- [ ] Cleaning completion is reflected in the dashboard.
- [ ] Device automatically reconnects after network interruption.
- [ ] Emergency stop works independently of internet connectivity.

# 12. Development Principles

1. Software owns the communication protocol and data schemas.
2. Hardware owns physical execution and sensor implementation.
3. Both teams must follow the agreed JSON schema.
4. Hardware must not invent or modify MQTT topic names without agreement.
5. Software must not assume that unimplemented sensors exist.
6. Device safety must never depend on cloud availability.
7. The initial implementation should prioritize simplicity and reliability.

---

**Final Goal:** Deliver a functional IoT-enabled yoga mat cleaning machine with remote control, real-time monitoring and a complete end-to-end software demonstration.
