"""paho-mqtt wrapper: TLS, auto-reconnect, subscriptions. Runs its own network thread."""

import logging
import ssl
from typing import Callable

import certifi
import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from app.config import Settings

log = logging.getLogger(__name__)

# message_type -> subscription QoS
SUBSCRIPTIONS = {"ack": 1, "state": 1, "telemetry": 0, "event": 1, "availability": 1}

MessageHandler = Callable[[str, bytes, bool], None]  # (topic, payload, retained)


class MqttClient:
    def __init__(self, settings: Settings, on_message: MessageHandler):
        self.settings = settings
        self._on_message_cb = on_message
        self._client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=settings.mqtt_client_id,
            clean_session=True,
            protocol=mqtt.MQTTv311,
        )
        if settings.mqtt_username:
            self._client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        if settings.mqtt_tls:
            self._client.tls_set(
                ca_certs=settings.mqtt_ca_cert or certifi.where(),
                cert_reqs=ssl.CERT_REQUIRED,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    @property
    def connected(self) -> bool:
        return self._client.is_connected()

    def start(self) -> None:
        log.info("connecting to MQTT %s:%s (tls=%s)", self.settings.mqtt_host, self.settings.mqtt_port, self.settings.mqtt_tls)
        self._client.connect_async(self.settings.mqtt_host, self.settings.mqtt_port, keepalive=self.settings.mqtt_keepalive)
        self._client.loop_start()

    def stop(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()

    def publish(self, topic: str, payload: str, qos: int, retain: bool = False) -> bool:
        if not self._client.is_connected():
            return False
        info = self._client.publish(topic, payload, qos=qos, retain=retain)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    # ---------------------------------------------------------------- callbacks (paho thread)
    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.error("MQTT connect failed: %s", reason_code)
            return
        prefix = self.settings.topic_prefix
        topics = [(f"{prefix}/+/{t}", qos) for t, qos in SUBSCRIPTIONS.items()]
        client.subscribe(topics)
        log.info("MQTT connected, subscribed to %s", [t for t, _ in topics])

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        log.warning("MQTT disconnected: %s (auto-reconnecting)", reason_code)

    def _on_message(self, client, userdata, msg: mqtt.MQTTMessage) -> None:
        try:
            self._on_message_cb(msg.topic, msg.payload, bool(msg.retain))
        except Exception:
            log.exception("error handling message on %s", msg.topic)
