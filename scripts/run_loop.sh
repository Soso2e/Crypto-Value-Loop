#!/bin/bash
# CVL paper runner loop: one run-once cycle every 15 minutes.
# Paper-only. Exits are always processed; entries are blocked by the
# KILLSWITCH file / halt rules inside cvl.runner.
cd "$(dirname "$0")/.." || exit 1
while true; do
  echo "[$(date -u +%FT%TZ)] cycle start"
  # timeout: a single hung HTTPS fetch must not block the loop forever
  # (observed 2026-12-07: one request via the egress proxy stalled >6 min
  # with no timeout firing; the cycle was killed manually).
  timeout 420 python3 -m cvl run-once || echo "[$(date -u +%FT%TZ)] cycle FAILED rc=$?"
  echo "[$(date -u +%FT%TZ)] cycle done, sleeping 900s"
  sleep 900
done
