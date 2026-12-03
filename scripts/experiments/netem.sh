#!/bin/sh
# Runs inside the Fog network namespace. Presets are intentionally bounded.
set -eu
preset=${1:-baseline}
seconds=${2:-15}
case "$seconds" in
  5|10|15|30|60) ;;
  *) echo 'duration must be 5, 10, 15, 30 or 60 seconds' >&2; exit 2 ;;
esac
case "$preset" in
  baseline) sleep "$seconds"; exit ;;
  delay-50) set -- delay 50ms ;;
  delay-100) set -- delay 100ms ;;
  delay-250) set -- delay 250ms ;;
  jitter) set -- delay 100ms 20ms ;;
  loss-1) set -- loss 1% ;;
  loss-5) set -- loss 5% ;;
  *) echo 'unknown preset' >&2; exit 2 ;;
esac
address=$(getent hosts mqtt-broker | awk 'NR == 1 {print $1}')
test -n "$address"
iface=$(ip route get "$address" | awk '{for (i=1; i<NF; i++) if ($i=="dev") {print $(i+1); exit}}')
test -n "$iface"
tc qdisc add dev "$iface" root netem "$@"
cleanup() { tc qdisc del dev "$iface" root; }
trap cleanup EXIT
trap 'exit 130' INT TERM
tc qdisc show dev "$iface"
sleep "$seconds"
