#!/bin/sh
# Stops and restores only the Fog container of the explicitly named Compose project.
set -eu
if [ "$#" -ne 1 ]; then
  echo 'usage: sh scripts/experiments/fog-outage.sh COMPOSE_PROJECT' >&2
  exit 2
fi
project=$1
compose() { docker compose -p "$project" "$@"; }
plc_power() {
  compose exec -T plc-simulator-01 python -c '
from apps.lab_io import post
print(float(post("http://127.0.0.1:5020/status", {})["applied_power_kw"]))'
}
wait_for_power() {
  expected=$1
  for attempt in $(seq 1 25); do
    power=$(plc_power)
    if awk -v power="$power" -v expected="$expected" 'BEGIN { exit !((power > 0) == expected) }'; then
      printf 'applied_power_kw=%s\n' "$power"
      return
    fi
    sleep 1
  done
  echo "unexpected power after waiting: $power" >&2
  return 1
}
test -n "$(compose ps --status running --quiet fog-coordinator)"
wait_for_power 1
restore() { compose start fog-coordinator >/dev/null; }
trap restore EXIT
compose stop fog-coordinator >/dev/null
wait_for_power 0
restore
wait_for_power 1
trap - EXIT
