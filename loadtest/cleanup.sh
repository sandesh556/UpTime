#!/usr/bin/env bash
# Remove everything seed.sh created: all monitors pointing at the internal
# load target, then the target container itself.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:3000}"

ids=$(curl -s "${BASE_URL}/api/monitors" | python3 -c '
import json, sys
for m in json.load(sys.stdin):
    if "uptime-loadtarget" in m["url"]:
        print(m["id"])
')

deleted=0
for id in ${ids}; do
  curl -s -o /dev/null -X DELETE "${BASE_URL}/api/monitors/${id}"
  deleted=$((deleted + 1))
done

docker rm -f uptime-loadtarget >/dev/null 2>&1 || true

echo "Cleanup done: deleted ${deleted} load-test monitors, removed uptime-loadtarget container."
