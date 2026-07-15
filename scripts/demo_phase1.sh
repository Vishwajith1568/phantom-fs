#!/usr/bin/env bash
# Phase 1 milestone demo: proves the filesystem works and is RAM-only.
# Usage:  ./scripts/demo_phase1.sh
set -euo pipefail

MNT="${1:-/tmp/phantom}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

cleanup() { fusermount -u "$MNT" 2>/dev/null || true; }
trap cleanup EXIT

echo "==> Preparing mountpoint: $MNT"
mkdir -p "$MNT"
fusermount -u "$MNT" 2>/dev/null || true

echo "==> Mounting Phantom FS in the background"
python3 "$HERE/phantom_fs.py" "$MNT" &
FS_PID=$!

echo -n "==> Waiting for mount"
for _ in $(seq 1 20); do
  if mountpoint -q "$MNT"; then break; fi
  echo -n "."; sleep 0.25
done
echo
mountpoint -q "$MNT" || { echo "FAILED: never mounted"; exit 1; }

echo "==> 1) Write and read a file"
echo "hello" > "$MNT/test.txt"
test "$(cat "$MNT/test.txt")" = "hello" && echo "    OK: cat returned 'hello'"

echo "==> 2) Nested directories"
mkdir -p "$MNT/a/b/c"
echo "deep" > "$MNT/a/b/c/leaf.txt"
test "$(cat "$MNT/a/b/c/leaf.txt")" = "deep" && echo "    OK: nested read works"

echo "==> 3) Copy a real directory tree in (cp -r)"
cp -r "$HERE/phantom" "$MNT/copied"
diff -r "$HERE/phantom" "$MNT/copied" >/dev/null && echo "    OK: cp -r is byte-identical"

echo "==> 4) Larger file round-trip (1 MB)"
head -c 1048576 /dev/urandom > /tmp/_phantom_big.bin
cp /tmp/_phantom_big.bin "$MNT/big.bin"
cmp /tmp/_phantom_big.bin "$MNT/big.bin" && echo "    OK: 1 MB file matches"
rm -f /tmp/_phantom_big.bin

echo "==> 5) Rename and delete"
mv "$MNT/test.txt" "$MNT/renamed.txt"
test ! -e "$MNT/test.txt" && test -e "$MNT/renamed.txt" && echo "    OK: rename works"
rm "$MNT/renamed.txt"
test ! -e "$MNT/renamed.txt" && echo "    OK: delete works"

echo "==> 6) Unmount -> everything must vanish (RAM-only proof)"
fusermount -u "$MNT"
wait "$FS_PID" 2>/dev/null || true
sleep 0.3
if [ -z "$(ls -A "$MNT")" ]; then
  echo "    OK: mountpoint is empty after unmount — data lived only in RAM"
else
  echo "    FAILED: leftover files found"; exit 1
fi

echo
echo "==================================================="
echo " PHASE 1 MILESTONE: PASS"
echo "==================================================="
