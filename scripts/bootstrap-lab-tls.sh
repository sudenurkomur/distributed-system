#!/bin/sh
# Issue one server identity per Compose service. The CA signing key is discarded.
set -eu
umask 077
if [ -s .lab-tls/ca.pem ]; then
  exit 0
fi
stage=$(mktemp -d .lab-tls.XXXXXX)
trap 'rm -rf "$stage"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 \
  -subj '/CN=EV Lab Transport CA' -keyout "$stage/ca.key" -out "$stage/ca.pem"
for slot in 01 02 03; do
  for service in "edge-$slot" "plc-simulator-$slot"; do
    mkdir "$stage/$service"
    openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$service" \
      -keyout "$stage/$service/key.pem" -out "$stage/request.pem"
    printf 'subjectAltName=DNS:%s,DNS:localhost\nextendedKeyUsage=serverAuth\n' "$service" > "$stage/extensions"
    openssl x509 -req -in "$stage/request.pem" -CA "$stage/ca.pem" -CAkey "$stage/ca.key" \
      -set_serial "0x$(openssl rand -hex 16)" -days 365 -sha256 -extfile "$stage/extensions" \
      -out "$stage/$service/cert.pem"
    chmod 755 "$stage/$service"
    chmod 644 "$stage/$service/"*.pem
  done
done
rm "$stage/ca.key" "$stage/request.pem" "$stage/extensions"
chmod 644 "$stage/ca.pem"
mv -n "$stage" .lab-tls
test -s .lab-tls/ca.pem
