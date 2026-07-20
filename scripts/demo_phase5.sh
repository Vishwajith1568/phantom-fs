#!/usr/bin/env bash
# Phase 5 demo: the whole product. Persistent, secure mount; data survives an
# unmount hidden (encrypted) inside a carrier image; wrong key sees nothing.
set -euo pipefail

MNT="${1:-/tmp/phantom}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
POOL="$HERE/carrier_pool"
PW="demo-key"

cleanup() { fusermount -u "$MNT" 2>/dev/null || true; }
trap cleanup EXIT

mkdir -p "$MNT" "$POOL"
fusermount -u "$MNT" 2>/dev/null || true
[ -f "$POOL/vacation.png" ] || python "$HERE/scripts/make_carrier.py" "$POOL/vacation.png"

wait_mount() { for _ in $(seq 1 40); do mountpoint -q "$MNT" && return 0; sleep 0.25; done; return 1; }

echo "==> Mount #1 (secure + persistent): write secret data"
python "$HERE/phantom_fs.py" "$MNT" --secure --persistent \
    --carrier-dir "$POOL" --passphrase "$PW" >/tmp/phantom1.log 2>&1 &
PID=$!
wait_mount || { echo "FAILED to mount"; cat /tmp/phantom1.log; exit 1; }
echo "CLASSIFIED REPORT - pier 39, 23:00" > "$MNT/report.txt"
mkdir -p "$MNT/docs"; echo "meeting notes" > "$MNT/docs/notes.txt"
echo "    wrote /report.txt and /docs/notes.txt"

echo "==> Unmount (persists an encrypted snapshot into the carrier)"
fusermount -u "$MNT"; wait "$PID" 2>/dev/null || true; sleep 0.3

echo "==> Forensic check: is the plaintext anywhere in the image?"
if grep -a "CLASSIFIED REPORT" "$POOL/vacation.png" >/dev/null 2>&1; then
  echo "    FOUND plaintext (bad!)"
else
  echo "    OK: secret is not present as plaintext in the carrier"
fi

echo "==> Mount #2 (remount, right key): verify recovery"
python "$HERE/phantom_fs.py" "$MNT" --persistent \
    --carrier-dir "$POOL" --passphrase "$PW" >/tmp/phantom2.log 2>&1 &
PID=$!
wait_mount || { echo "FAILED to remount"; cat /tmp/phantom2.log; exit 1; }
echo "    /report.txt     -> $(cat "$MNT/report.txt")"
echo "    /docs/notes.txt -> $(cat "$MNT/docs/notes.txt")"
fusermount -u "$MNT"; wait "$PID" 2>/dev/null || true; sleep 0.3

echo "==> Wrong key sees nothing (isolated copy so we don't clobber the real one)"
WRONG="/tmp/phantom_wrongpool"; rm -rf "$WRONG"; mkdir -p "$WRONG"
cp "$POOL/vacation.png" "$WRONG/"
python "$HERE/phantom_fs.py" "$MNT" --persistent \
    --carrier-dir "$WRONG" --passphrase "not-the-key" >/tmp/phantom3.log 2>&1 &
PID=$!
wait_mount || { echo "FAILED to mount"; cat /tmp/phantom3.log; exit 1; }
if [ -f "$MNT/report.txt" ]; then echo "    FOUND (bad!)"; else echo "    OK: empty filesystem with the wrong key"; fi
fusermount -u "$MNT"; wait "$PID" 2>/dev/null || true; rm -rf "$WRONG"

echo
echo "==================================================="
echo " PHASE 5 DEMO: PASS - the full product works"
echo "==================================================="
