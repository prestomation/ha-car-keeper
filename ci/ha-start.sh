#!/usr/bin/env bash
set -euo pipefail
# Start the Home Assistant container of tests/integration and wait until it is ready.
#
# 1. Pull the image with retries. A registry can drop a blob (`httpReadSeeker ... EOF`).
# 2. Start the container.
# 3. Wait until the HTTP API answers AND Home Assistant logs "Home Assistant initialized".
#    The HTTP API answers before the integrations are set up. Tests that start then can
#    find a service or an entity missing.
# 4. When the wait ends without success, print the container log and exit 1.
#
# Environment (all optional):
#   HA_TAG            image tag (default: stable, same as docker-compose.yml)
#   HA_PULL_TRIES     pull attempts (default: 5)
#   HA_READY_TIMEOUT  seconds to wait for readiness (default: 300)
#   HA_COMPOSE_FILE   compose file (default: tests/integration/docker-compose.yml)
#   HA_URL            API address (default: http://localhost:8123)
#   HA_COMPOSE_PROJECT  compose project name (default: the one that compose picks)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FILE="${HA_COMPOSE_FILE:-$ROOT/tests/integration/docker-compose.yml}"
URL="${HA_URL:-http://localhost:8123}"
TRIES="${HA_PULL_TRIES:-5}"
TIMEOUT="${HA_READY_TIMEOUT:-300}"
COMPOSE=(docker compose)
if [ -n "${HA_COMPOSE_PROJECT:-}" ]; then
  COMPOSE+=(--project-name "$HA_COMPOSE_PROJECT")
fi
COMPOSE+=(-f "$FILE")

for i in $(seq 1 "$TRIES"); do
  if "${COMPOSE[@]}" pull --quiet; then
    break
  fi
  if [ "$i" = "$TRIES" ]; then
    echo "error: the image pull failed $TRIES times" >&2
    exit 1
  fi
  echo "The image pull failed (attempt $i/$TRIES). Retry in $((i * 5))s."
  sleep $((i * 5))
done

"${COMPOSE[@]}" up -d

echo "Waiting for Home Assistant (at most ${TIMEOUT}s)..."
start=$SECONDS
while [ $((SECONDS - start)) -lt "$TIMEOUT" ]; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "$URL/api/" 2>/dev/null || true)
  if [ "$code" = "200" ] || [ "$code" = "401" ]; then
    # Read the whole log, then search it. With pipefail, `logs | grep -q` can fail on a
    # match: grep stops at the match, and the log command then has nobody to write to.
    log="$("${COMPOSE[@]}" logs --no-color homeassistant 2>&1 || true)"
    if [[ "$log" == *"Home Assistant initialized"* ]]; then
      echo "Home Assistant is ready after $((SECONDS - start))s (HTTP $code)."
      exit 0
    fi
  fi
  echo "$((SECONDS - start))s - HTTP ${code:-000} - waiting..."
  sleep 2
done

echo "error: Home Assistant was not ready within ${TIMEOUT}s." >&2
"${COMPOSE[@]}" ps -a || true
"${COMPOSE[@]}" logs --no-color homeassistant || true
exit 1
