#!/bin/sh
set -eu

url=${SONAR_HOST_URL:-http://127.0.0.1:9000}
for attempt in $(seq 1 90); do
  if status=$(curl -fsS "$url/api/system/status" 2>/dev/null) &&
    [ "$(printf '%s\n' "$status" | jq -r .status)" = UP ]; then
    break
  fi
  if [ "$attempt" -eq 90 ]; then
    echo 'SonarQube did not reach UP' >&2
    exit 1
  fi
  sleep 4
done

# Used with a fresh, loopback-only SonarQube instance on a disposable CI runner.
password="Aa9!$(openssl rand -hex 24)"
curl -fsS -u admin:admin -X POST "$url/api/users/change_password" \
  --data-urlencode login=admin --data-urlencode previousPassword=admin \
  --data-urlencode "password=$password" >/dev/null

gate=EV-Lab
api() {
  endpoint=$1
  shift
  if ! response=$(curl --fail-with-body -sS -u "admin:$password" -X POST "$url/api/$endpoint" "$@"); then
    printf 'SonarQube %s: %s\n' "$endpoint" "$response" >&2
    return 1
  fi
  printf '%s\n' "$response"
}
api projects/create --data-urlencode project=ev-edge-fog-lab --data-urlencode 'name=EV Edge Fog Charging Lab' --data-urlencode mainBranch=main >/dev/null
api qualitygates/create --data-urlencode "name=$gate" >/dev/null
# Overall code thresholds apply even when the first commit has no earlier source baseline.
for condition in 'coverage LT 80' 'duplicated_lines_density GT 3' 'reliability_rating GT 1' 'security_rating GT 1' 'sqale_rating GT 1' 'security_hotspots_reviewed LT 100' 'blocker_violations GT 0' 'critical_violations GT 0'; do
  set -- $condition
  api qualitygates/create_condition --data-urlencode "gateName=$gate" \
    --data-urlencode "metric=$1" --data-urlencode "op=$2" --data-urlencode "error=$3" >/dev/null
done
api qualitygates/select --data-urlencode "gateName=$gate" --data-urlencode projectKey=ev-edge-fog-lab >/dev/null
api user_tokens/generate --data-urlencode name=ci --data-urlencode type=PROJECT_ANALYSIS_TOKEN \
  --data-urlencode projectKey=ev-edge-fog-lab | jq -er .token
