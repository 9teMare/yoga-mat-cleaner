#!/usr/bin/env bash
# 生成自签 CA + MQTT 服务器证书。
#   用法: bash gen_certs.sh <公网IP或域名> [输出目录]
# 产物: ca.crt (发给硬件/调试工具)  ca.key (保密!)  server.crt  server.key
set -euo pipefail
HOST="${1:?用法: bash gen_certs.sh <公网IP或域名> [输出目录]}"
OUT="${2:-./certs}"
mkdir -p "$OUT"
cd "$OUT"

if [[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  # IP 同时写进 IP SAN 和 DNS SAN：新版 TLS 库按 IP SAN 匹配，
  # 旧版 mbedTLS（Arduino-ESP32 2.x）只认 DNS SAN / CN，按字符串比较也能匹配。
  SAN="IP:${HOST},DNS:${HOST}"
else
  SAN="DNS:${HOST}"
fi

cat > ca.cnf <<CNF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = Yoga Cleaner Root CA
[v3_ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
CNF

cat > server.ext <<EXT
basicConstraints = CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = ${SAN}
authorityKeyIdentifier = keyid,issuer
EXT

if [ ! -f ca.key ]; then
  openssl req -x509 -new -nodes -newkey rsa:2048 -sha256 -days 3650 \
    -keyout ca.key -out ca.crt -config ca.cnf -extensions v3_ca
else
  echo "复用已有 CA: $OUT/ca.crt（硬件端无需更换 CA 证书）"
fi

openssl req -new -nodes -newkey rsa:2048 -keyout server.key -out server.csr -subj "/CN=${HOST}"
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days 825 -sha256 -extfile server.ext
rm -f server.csr ca.cnf server.ext
chmod 600 ca.key server.key

echo
echo "证书已生成到 $OUT ，SAN = $SAN"
openssl verify -CAfile ca.crt server.crt
