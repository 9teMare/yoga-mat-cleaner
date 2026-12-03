#!/usr/bin/env bash
# 给控制台加 HTTPS（语音录音、PWA 安装都需要 HTTPS）。
# nginx 监听 8443 (TLS) -> 反代到 127.0.0.1:8000，复用 setup_server.sh 生成的自签证书（含服务器 IP）。
#   用法: sudo bash /opt/yoga/deploy/setup_https.sh
# 手机需信任 yoga-ca.crt 一次（见 docs/阿里云部署指南.md「语音助手」一节）。
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "请用 root / sudo 运行"; exit 1; }
CERT_SRC=/root/yoga-certs
[ -f "$CERT_SRC/server.crt" ] || { echo "找不到 $CERT_SRC/server.crt，请先运行 setup_server.sh"; exit 1; }

DEBIAN_FRONTEND=noninteractive apt-get install -y -q nginx
install -d -m 750 /etc/nginx/yoga
install -m 644 "$CERT_SRC/server.crt" /etc/nginx/yoga/server.crt
install -m 600 "$CERT_SRC/server.key" /etc/nginx/yoga/server.key

cat > /etc/nginx/sites-available/yoga.conf <<'NGINX'
map $http_upgrade $connection_upgrade { default upgrade; '' close; }

server {
    listen 8443 ssl http2;   # 兼容 Ubuntu 22.04/24.04 自带的 nginx 1.18/1.24
    server_name _;

    ssl_certificate     /etc/nginx/yoga/server.crt;
    ssl_certificate_key /etc/nginx/yoga/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 12m;          # 语音上传

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;   # keep :8443 so generated links are correct
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Upgrade $http_upgrade;       # /ws 实时推送
        proxy_set_header Connection $connection_upgrade;
        proxy_read_timeout 120s;                      # 语音: ASR + 大模型 + TTS
        proxy_buffering off;                          # MCP streamable HTTP
    }
}
NGINX
# 已经用 setup_letsencrypt.sh 申请过公共证书时，沿用它（不退回自签）
LE=/etc/letsencrypt/live/yoga-ip
if [ -f "$LE/fullchain.pem" ]; then
  sed -i "s#ssl_certificate .*#ssl_certificate     $LE/fullchain.pem;#; s#ssl_certificate_key .*#ssl_certificate_key $LE/privkey.pem;#" /etc/nginx/sites-available/yoga.conf
  echo "使用 Let's Encrypt 证书: $LE"
fi
ln -sf /etc/nginx/sites-available/yoga.conf /etc/nginx/sites-enabled/yoga.conf
rm -f /etc/nginx/sites-enabled/default        # 默认站点占用 80，用不到
nginx -t
systemctl enable nginx >/dev/null
systemctl restart nginx

IP=$(openssl x509 -in "$CERT_SRC/server.crt" -noout -subject | sed 's/.*CN *= *//')
echo
echo "HTTPS 已启用:  https://${IP}:8443/"
echo "CA 证书下载:  http://${IP}:8000/yoga-ca.crt   （手机先安装并信任它）"
echo "别忘了: 阿里云安全组放行 TCP 8443"
curl -sk "https://127.0.0.1:8443/api/health"; echo
