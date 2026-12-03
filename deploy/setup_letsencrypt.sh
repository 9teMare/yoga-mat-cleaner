#!/usr/bin/env bash
# 用 Let's Encrypt 给服务器公网 IP 签发公共受信任证书 —— 手机/浏览器无需再安装 yoga-ca.crt。
#   用法: sudo bash /opt/yoga/deploy/setup_letsencrypt.sh [公网IP] [邮箱(可选)]
#
# 前提:
#   - 已运行 setup_server.sh 和 setup_https.sh（nginx 在 8443 提供 HTTPS）
#   - 阿里云安全组放行入站 TCP 80（授权对象 0.0.0.0/0）：Let's Encrypt 通过 http-01 在 80 端口验证
#
# 说明:
#   - IP 证书只能用 Let's Encrypt 的 shortlived 配置，有效期约 6 天，本脚本装好每日自动续期。
#   - 只替换网页 HTTPS(8443) 的证书；MQTT(8883) 继续用自签 CA（ESP32 固件里已内置）。
#   - 任何一步失败都不改动 nginx，现有自签证书继续工作。
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "请用 root / sudo 运行"; exit 1; }

IP="${1:-$(openssl x509 -in /root/yoga-certs/server.crt -noout -subject 2>/dev/null | sed 's/.*CN *= *//')}"
EMAIL="${2:-}"
[[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "用法: sudo bash setup_letsencrypt.sh <公网IP> [邮箱]"; exit 1; }
CERT_NAME=yoga-ip
VENV=/opt/certbot
CERTBOT="$VENV/bin/certbot"
NGINX_CONF=/etc/nginx/sites-available/yoga.conf
PIP_INDEX=https://mirrors.aliyun.com/pypi/simple

[ -f "$NGINX_CONF" ] || { echo "找不到 $NGINX_CONF，请先运行 setup_https.sh"; exit 1; }

echo "==> 1/6 安装最新 certbot（Ubuntu 自带版本太旧，不支持 IP 证书）"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q -i "$PIP_INDEX" --upgrade pip certbot
"$CERTBOT" --version
if ! "$CERTBOT" --help all 2>/dev/null | grep -q -- "--ip-address"; then
  echo "!! 当前 certbot 不支持 --ip-address（IP 证书）。请把上面的版本号发给软件负责人。现有自签证书不受影响。"
  exit 1
fi
PROFILE_ARGS=()
if "$CERTBOT" --help all 2>/dev/null | grep -q -- "--required-profile"; then
  PROFILE_ARGS=(--required-profile shortlived)
fi

echo "==> 2/6 检查 80 端口"
if ss -ltn '( sport = :80 )' | grep -q LISTEN; then
  echo "!! 80 端口已被占用（$(ss -ltnp '( sport = :80 )' | tail -1)）。certbot standalone 需要临时使用 80 端口。"
  exit 1
fi

ACCOUNT_ARGS=(--agree-tos --non-interactive)
if [ -n "$EMAIL" ]; then ACCOUNT_ARGS+=(-m "$EMAIL"); else ACCOUNT_ARGS+=(--register-unsafely-without-email); fi
ISSUE_ARGS=(certonly --standalone --preferred-challenges http --ip-address "$IP" --cert-name "$CERT_NAME" "${PROFILE_ARGS[@]}" "${ACCOUNT_ARGS[@]}")

echo "==> 3/6 演练（Let's Encrypt 测试环境，不消耗正式额度）"
if ! "$CERTBOT" "${ISSUE_ARGS[@]}" --dry-run; then
  cat <<MSG
!! 演练失败，nginx 未改动。常见原因：
   - 阿里云安全组没有放行入站 TCP 80（授权对象需为 0.0.0.0/0）
   - 服务器本机防火墙：ufw status（active 时执行 ufw allow 80）
   - Let's Encrypt 暂不接受该 IP / 未开放 IP 证书（看上面 certbot 的报错详情）
MSG
  exit 1
fi

echo "==> 4/6 申请正式证书"
"$CERTBOT" "${ISSUE_ARGS[@]}" --keep-until-expiring
LIVE=/etc/letsencrypt/live/$CERT_NAME
openssl x509 -in "$LIVE/cert.pem" -noout -subject -issuer -enddate -ext subjectAltName

echo "==> 5/6 切换 nginx 证书"
cp "$NGINX_CONF" "$NGINX_CONF.bak"
sed -i "s#ssl_certificate .*#ssl_certificate     $LIVE/fullchain.pem;#; s#ssl_certificate_key .*#ssl_certificate_key $LIVE/privkey.pem;#" "$NGINX_CONF"
if nginx -t; then
  systemctl reload nginx
else
  echo "!! nginx 配置检查失败，已回滚到自签证书"
  mv "$NGINX_CONF.bak" "$NGINX_CONF"
  nginx -t && systemctl reload nginx
  exit 1
fi

echo "==> 6/6 自动续期（每天检查一次，剩余 ≤3 天时续期，续期后重载 nginx）"
RENEWAL=/etc/letsencrypt/renewal/$CERT_NAME.conf
if grep -q '^renew_before_expiry' "$RENEWAL"; then
  sed -i 's/^renew_before_expiry.*/renew_before_expiry = 3 days/' "$RENEWAL"
else
  sed -i '1i renew_before_expiry = 3 days' "$RENEWAL"
fi
cat > /etc/systemd/system/certbot-yoga.service <<UNIT
[Unit]
Description=Renew Let's Encrypt IP certificate for yoga cleaner
After=network-online.target

[Service]
Type=oneshot
ExecStart=$CERTBOT renew --cert-name $CERT_NAME --non-interactive --deploy-hook "systemctl reload nginx"
UNIT
cat > /etc/systemd/system/certbot-yoga.timer <<UNIT
[Unit]
Description=Daily renewal check for yoga cleaner IP certificate

[Timer]
OnCalendar=*-*-* 04:17:00
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now certbot-yoga.timer >/dev/null
"$CERTBOT" renew --cert-name "$CERT_NAME" --dry-run --non-interactive >/dev/null && echo "续期演练 ✅"

echo
echo "==================== 完成 ===================="
echo "访问 https://${IP}:8443/  —— 手机无需安装任何证书"
echo "证书到期: $(openssl x509 -in "$LIVE/cert.pem" -noout -enddate | cut -d= -f2)（自动续期）"
echo "续期计划: systemctl list-timers certbot-yoga.timer"
echo "续期日志: journalctl -u certbot-yoga.service"
echo "回滚到自签: cp $NGINX_CONF.bak $NGINX_CONF && systemctl reload nginx"
echo "=============================================="
