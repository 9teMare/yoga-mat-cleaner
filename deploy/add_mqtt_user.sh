#!/usr/bin/env bash
# 新增 MQTT 账号（例如第二台设备）。在服务器上以 root 运行:
#   sudo bash /opt/yoga/deploy/add_mqtt_user.sh yoga-002
# 设备账号的用户名必须等于 device_id（ACL 按用户名限制主题）。
set -euo pipefail
U="${1:?用法: sudo bash add_mqtt_user.sh <用户名>}"
CRED=/root/yoga-mqtt-credentials.txt
if grep -q "^${U}:" /etc/mosquitto/passwd 2>/dev/null; then
  echo "用户 $U 已存在。要重置密码: mosquitto_passwd /etc/mosquitto/passwd $U"; exit 1
fi
P="$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-20)"
mosquitto_passwd -b /etc/mosquitto/passwd "$U" "$P"
chown root:mosquitto /etc/mosquitto/passwd && chmod 640 /etc/mosquitto/passwd
echo "$U $P" >> "$CRED" && chmod 600 "$CRED"
systemctl reload mosquitto 2>/dev/null || systemctl restart mosquitto
echo "已创建: $U / $P  （已追加到 $CRED）"
echo "如果是设备，记得把 $U 加到 /opt/yoga/backend/.env 的 DEVICE_IDS 并 systemctl restart yoga-backend"
