#!/usr/bin/env bash
# 一键部署：Mosquitto + 证书 + MQTT 账号 + FastAPI 后端 (systemd)
# 适用：阿里云 ECS Ubuntu 22.04 / 24.04，代码已上传到 /opt/yoga
#   用法: sudo bash /opt/yoga/deploy/setup_server.sh <服务器公网IP或域名>
# 可重复执行：已存在的证书 / 账号 / .env 不会被覆盖。
set -euo pipefail

HOST="${1:?用法: sudo bash deploy/setup_server.sh <服务器公网IP或域名>}"
[ "$(id -u)" = 0 ] || { echo "请用 root / sudo 运行"; exit 1; }

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$(dirname "$DEPLOY_DIR")"
CERT_SRC=/root/yoga-certs                 # CA 私钥放这里，不放进 mosquitto 目录
CRED=/root/yoga-mqtt-credentials.txt
PIP_INDEX=https://mirrors.aliyun.com/pypi/simple
USERS=(yoga-backend yoga-001 yoga-mock yoga-debug)

echo "==> 1/6 安装软件包"
apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -y -q mosquitto mosquitto-clients python3-venv openssl

echo "==> 2/6 证书"
if [ ! -f "$CERT_SRC/server.crt" ]; then
  bash "$DEPLOY_DIR/gen_certs.sh" "$HOST" "$CERT_SRC"
else
  echo "已有证书 $CERT_SRC/server.crt，跳过（换了 IP/域名请删掉 server.crt 后重跑）"
fi
install -d -m 755 /etc/mosquitto/certs
install -m 644 "$CERT_SRC/ca.crt" /etc/mosquitto/certs/ca.crt
install -m 644 "$CERT_SRC/server.crt" /etc/mosquitto/certs/server.crt
install -m 640 -o root -g mosquitto "$CERT_SRC/server.key" /etc/mosquitto/certs/server.key
cp "$CERT_SRC/ca.crt" /root/yoga-ca.crt

echo "==> 3/6 Mosquitto 配置"
install -m 644 "$DEPLOY_DIR/mosquitto/yoga.conf" /etc/mosquitto/conf.d/yoga.conf
install -m 640 -o root -g mosquitto "$DEPLOY_DIR/mosquitto/acl" /etc/mosquitto/acl

echo "==> 4/6 MQTT 账号"
touch /etc/mosquitto/passwd "$CRED"
chmod 600 "$CRED"
BACKEND_PASS=""
for u in "${USERS[@]}"; do
  if grep -q "^${u}:" /etc/mosquitto/passwd; then
    echo "  $u 已存在"
  else
    p="$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-20)"
    mosquitto_passwd -b /etc/mosquitto/passwd "$u" "$p"
    echo "$u $p" >> "$CRED"
    echo "  创建 $u"
    [ "$u" = yoga-backend ] && BACKEND_PASS="$p"
  fi
done
chown root:mosquitto /etc/mosquitto/passwd
chmod 640 /etc/mosquitto/passwd
systemctl enable mosquitto >/dev/null
systemctl restart mosquitto
sleep 1
systemctl is-active --quiet mosquitto || { journalctl -u mosquitto -n 30 --no-pager; exit 1; }

echo "==> 5/6 后端"
id yoga >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin yoga
cd "$APP_DIR/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -i "$PIP_INDEX" -r requirements.txt
if [ ! -f .env ]; then
  [ -n "$BACKEND_PASS" ] || BACKEND_PASS="$(awk '$1=="yoga-backend"{print $2}' "$CRED" | tail -1)"
  cat > .env <<ENV
# 后端连本机 Mosquitto（127.0.0.1:1883，不走公网、不需要 TLS）
MQTT_HOST=127.0.0.1
MQTT_PORT=1883
MQTT_TLS=false
MQTT_USERNAME=yoga-backend
MQTT_PASSWORD=${BACKEND_PASS}
MQTT_CLIENT_ID=yoga-backend
TOPIC_PREFIX=yoga-cleaner
ACK_TIMEOUT_SECONDS=5
OFFLINE_TIMEOUT_SECONDS=90
DB_PATH=data/yoga.db
DEVICE_IDS=yoga-001
CORS_ORIGINS=http://localhost:3000
FRONTEND_DIST=../frontend/out
ENV
  chmod 600 .env
  echo "  已生成 backend/.env"
fi
mkdir -p data
chown -R yoga:yoga "$APP_DIR/backend"
install -m 644 "$DEPLOY_DIR/yoga-backend.service" /etc/systemd/system/yoga-backend.service
systemctl daemon-reload
systemctl enable yoga-backend >/dev/null
systemctl restart yoga-backend

echo "==> 6/6 自检"
sleep 3
systemctl is-active --quiet yoga-backend || { journalctl -u yoga-backend -n 40 --no-pager; exit 1; }
curl -s http://127.0.0.1:8000/api/health; echo
[ -d "$APP_DIR/frontend/out" ] || echo "!! 未找到 frontend/out：控制台网页不可用（在本地 npm run build 后重新上传）"

cat <<MSG

==================== 部署完成 ====================
控制台:        http://${HOST}:8000/
接口文档:      http://${HOST}:8000/docs
MQTT (设备):   ${HOST}:8883  (TLS)
CA 证书:       /root/yoga-ca.crt          -> 下载后发给硬件同学
账号密码:      /root/yoga-mqtt-credentials.txt
日志:          journalctl -u yoga-backend -f   |   journalctl -u mosquitto -f
别忘了:        阿里云安全组放行 TCP 8883 和 8000（不要放行 1883）
==================================================
MSG
