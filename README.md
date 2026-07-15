# Phantom FS

An in-memory, anti-forensic FUSE filesystem. Files live only in RAM; nothing
touches disk. Later phases add anti-forensic memory hardening, AES-256-GCM
encryption, and steganographic persistence into carrier images.

## Status
- [x] Phase 1 - FUSE filesystem (in-RAM core, all basic operations, tested)
- [ ] Phase 2 - Anti-forensic guard (mlock, no core dumps, secure wipe)
- [ ] Phase 3 - Crypto module (AES-256-GCM, PBKDF2)
- [ ] Phase 4 - Steganographic engine (LSB embed, chi-square)
- [ ] Phase 5 - Integration & persistence

## Install & test
    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python3 -m pytest -q          # 29 passed (unit tests, no FUSE needed)

## Run (Linux / WSL with FUSE)
    mkdir -p /tmp/phantom
    python3 phantom_fs.py /tmp/phantom
    # in another terminal:
    echo hello > /tmp/phantom/test.txt && cat /tmp/phantom/test.txt
    fusermount -u /tmp/phantom     # everything vanishes (RAM-only)

## Design note
memory_engine.py has no dependency on FUSE. It raises FSError (POSIX errno);
fuse_ops.py translates those into FuseOSError at the boundary. That separation
is what lets the engine be unit-tested without libfuse installed.
