#!/usr/bin/env bash
# Seed the stack for the k6 load test: start an internal HTTP target and
# create 30 monitors pointing at it. Idempotent — safe to re-run.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:3000}"

# Internal target on the compose network so the load test pings no external
# sites. "|| true" keeps this idempotent if the container already exists.
docker run -d --name uptime-loadtarget --network uptime_default nginx:alpine >/dev/null 2>&1 || true

created=0
existing=0
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' \
    -X POST "${BASE_URL}/api/monitors" \
    -H 'Content-Type: application/json' \
    -d "{\"url\": \"http://uptime-loadtarget/?m=${i}\", \"name\": \"load-${i}\"}")
  case "$code" in
    201) created=$((created + 1)) ;;
    409) existing=$((existing + 1)) ;;   # already seeded on a previous run
    *) echo "Unexpected HTTP ${code} creating monitor ${i} via ${BASE_URL}" >&2; exit 1 ;;
  esac
done

echo "Seed done: ${created} monitors created, ${existing} already existed (target container: uptime-loadtarget)."
