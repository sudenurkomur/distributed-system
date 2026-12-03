#!/bin/sh
# Stops and restores only an explicitly selected service in the lab Compose project.
set -eu
[ "$#" -eq 2 ] || { echo 'usage: failure.sh COMPOSE_PROJECT fog|broker|edge|database' >&2; exit 2; }
project=$1
scenario=$2
case "$scenario" in
  fog) target=fog-coordinator ;;
  broker) target=mqtt-broker ;;
  edge) target=edge-01 ;;
  database) target=timescaledb ;;
  *) echo 'unknown failure scenario' >&2; exit 2 ;;
esac
compose() { docker compose -p "$project" "$@"; }
plc_power() {
  compose exec -T plc-simulator-01 python -c '
from apps.lab_io import post
print(float(post("https://localhost:5020/status", {})["applied_power_kw"]))'
}
wait_for_power() {
  expected=$1
  for attempt in $(seq 1 40); do
    power=$(plc_power)
    if awk -v power="$power" -v expected="$expected" 'BEGIN { exit !((power > 0) == expected) }'; then
      printf '%s\n' "$power"
      return 0
    fi
    sleep 1
  done
  echo "unexpected power after waiting: $power" >&2
  return 1
}

test -n "$(compose ps --status running --quiet "$target")"
before=$(wait_for_power 1)
restore() { compose start "$target" >/dev/null; }
trap restore EXIT
started=$(date +%s)
compose stop -t 5 "$target" >/dev/null
during=$(wait_for_power 0)
stop_seconds=$(($(date +%s) - started))
started=$(date +%s)
restore
after=$(wait_for_power 1)
recovery_seconds=$(($(date +%s) - started))
trap - EXIT
printf '{"scenario":"%s","before_kw":%s,"during_kw":%s,"after_kw":%s,"stop_seconds":%s,"recovery_seconds":%s}\n' \
  "$scenario" "$before" "$during" "$after" "$stop_seconds" "$recovery_seconds"
