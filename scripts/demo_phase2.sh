#!/usr/bin/env bash
# Phase 2 demo: anti-forensic guard in action (--secure).
set -euo pipefail

MNT="${1:-/tmp/phantom}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

cleanup() { fusermount -u "$MNT" 2>/dev/null || true; }
trap cleanup EXIT

mkdir -p "$MNT"
fusermount -u "$MNT" 2>/dev/null || true

echo "==> Mounting in SECURE mode"
python3 "$HERE/phantom_fs.py" "$MNT" --secure &
FS_PID=$!

echo -n "==> Waiting for mount"
for _ in $(seq 1 20); do mountpoint -q "$MNT" && break; echo -n "."; sleep 0.25; done
echo
mountpoint -q "$MNT" || { echo "FAILED: never mounted"; exit 1; }

echo "==> 1) Core dumps are disabled for the FS process:"
grep -i "core file size" "/proc/$FS_PID/limits" | sed 's/^/    /'

echo "==> 2) Write a secret and read it back"
echo "CLASSIFIED" > "$MNT/secret.txt"
echo "    $(cat "$MNT/secret.txt")"

echo "==> 3) Emergency wipe via SIGUSR1 (kill -USR1)"
kill -USR1 "$FS_PID"
sleep 0.6
if kill -0 "$FS_PID" 2>/dev/null; then
  echo "    WARNING: FS process still alive"
else
  echo "    OK: RAM wiped and FS process exited instantly"
fi
fusermount -u "$MNT" 2>/dev/null || true

echo
echo "==================================================="
echo " PHASE 2 (secure mode) DEMO COMPLETE"
echo "==================================================="
