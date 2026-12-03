#!/bin/sh
set -eu
umask 077
sh "$(dirname "$0")/bootstrap-lab-tls.sh"
if [ -e .env ]; then
  printf '%s\n' '.env already exists'
  exit 0
fi
mqtt=$(openssl rand -hex 24)
postgres=$(openssl rand -hex 24)
redis=$(openssl rand -hex 24)
set -C
printf 'MQTT_USERNAME=lab\nMQTT_PASSWORD=%s\nPOSTGRES_PASSWORD=%s\nREDIS_PASSWORD=%s\n' "$mqtt" "$postgres" "$redis" > .env
