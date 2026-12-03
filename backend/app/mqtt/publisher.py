"""Publishing commands to devices."""

import logging

from app.config import Settings
from app.models.schemas import CommandMessage
from app.mqtt.client import MqttClient

log = logging.getLogger(__name__)


class Publisher:
    def __init__(self, client: MqttClient, settings: Settings):
        self.client = client
        self.settings = settings

    def publish_command(self, msg: CommandMessage) -> bool:
        topic = f"{self.settings.topic_prefix}/{msg.device_id}/command"
        # Commands: QoS 1, NEVER retained (a retained command would re-run on every reconnect).
        ok = self.client.publish(topic, msg.model_dump_json(), qos=1, retain=False)
        log.info("command %s %s -> %s: %s", msg.command_id, msg.action.value, topic, "sent" if ok else "FAILED")
        return ok
