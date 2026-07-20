# Phantom FS

> An encrypted, anti-forensic, steganographic in-memory filesystem.

Phantom FS is a mountable Linux filesystem whose contents live **only in RAM**.
Nothing is written to disk during normal use. When you choose to persist data,
it is **encrypted (AES-256-GCM)** and **hidden inside ordinary images**
(randomized-LSB steganography) — so the data survives an unmount without ever
existing as a readable file on disk.

Built in five phases, tested with **79 automated tests**, and shipped with a
browser dashboard for interactive demos.

---

## Features

- **In-memory FUSE filesystem** — full POSIX-style operations (create, read,
  write, mkdir, rename, truncate, …) backed entirely by RAM.
- **Anti-forensic guard** — memory locking (`mlock`) to prevent swap, disabled
  core dumps, secure zeroing of freed buffers, and a `SIGUSR1` emergency wipe.
- **Authenticated encryption** — AES-256-GCM with PBKDF2-HMAC-SHA256 key
  derivation; any tampering is detected and rejected.
- **Randomized-LSB steganography** — data hidden at secret, passphrase-seeded
  pixel positions; resists the statistical tests that catch sequential LSB.
- **Steganographic persistence** — the whole filesystem is snapshotted,
  encrypted, and embedded into carrier images; rebuilt on the next mount.
- **Web dashboard** — a control panel to drive and demonstrate every capability.

## How it works

```
        write("/secret.txt")
               │
        Linux VFS + FUSE
               │
        Phantom FUSE daemon ──────────────┐
               │                          │
        VOLATILE mode              PERSISTENT mode (on unmount)
               │                          │
        store in RAM dict          snapshot filesystem
        mlock() pages              → AES-256-GCM encrypt
        (never swapped)            → zlib compress
                                   → randomized-LSB embed into image
                                   → chi-square / PSNR verified
```

## Requirements

- Linux, or **Windows with WSL2** (FUSE is a Linux kernel feature).
- Python 3.10+  ·  `libfuse` (FUSE 2 runtime)  ·  a few Python packages.

## Installation

```bash
# system packages (Debian/Ubuntu/WSL)
sudo apt-get update
sudo apt-get install -y fuse libfuse2t64 python3-full python3-venv make

# python environment
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Usage

**Run the test suite** (no mounting required for the unit tests):

```bash
python -m pytest -q          # 79 passed
```

**Mount the filesystem** (Linux/WSL with FUSE):

```bash
mkdir -p /tmp/phantom
python phantom_fs.py /tmp/phantom                 # volatile, in-RAM
python phantom_fs.py /tmp/phantom --secure        # + anti-forensic guard
python phantom_fs.py /tmp/phantom --secure \
    --persistent --carrier-dir carrier_pool \
    --passphrase "your-key"                        # encrypted stego persistence
# unmount:
fusermount -u /tmp/phantom
```

**Run the phase demos:**

```bash
bash scripts/demo_phase1.sh     # RAM-only proof
bash scripts/demo_phase2.sh     # anti-forensic guard + panic wipe
python scripts/demo_phase4.py   # encrypt -> hide -> extract -> decrypt
bash scripts/demo_phase5.sh     # full product: persist, conceal, recover
```

**Launch the web dashboard:**

```bash
python -m pip install flask
python webapp/app.py            # then open http://127.0.0.1:8000
```

## Project structure

```
phantom-fs/
├── phantom_fs.py            CLI entry point (mount, --secure, --persistent)
├── phantom/
│   ├── memory_engine.py     in-RAM filesystem core (inodes/data/tree)
│   ├── antiforensic.py      mlock, no core dumps, secure wipe, panic
│   ├── crypto_module.py     AES-256-GCM + PBKDF2
│   ├── stego_engine.py      randomized-LSB embed/extract, chi-square, PSNR
│   ├── persistence.py       snapshot + encrypt + embed / scan + restore
│   ├── fuse_ops.py          FUSE handler layer
│   └── errors.py            FSError (POSIX errno)
├── webapp/                  Flask dashboard (app.py, index.html)
├── scripts/                 demos + carrier generator
├── tests/                   79 tests (unit + live mount)
├── carrier_pool/            carrier images
├── requirements.txt
├── README.md
└── DOCUMENTATION.md         full technical documentation
```

## Testing

```bash
python -m pytest -q          # all 79
python -m pytest -q -rs      # show which live-mount tests ran vs skipped
```

| Area | Tests |
|------|-------|
| Filesystem engine | 29 |
| Anti-forensic guard | 11 |
| Crypto (AES-GCM/PBKDF2) | 16 |
| Steganography | 12 |
| Persistence | 8 |
| Live FUSE mount (plain/secure/persistent) | 3 |
| **Total** | **79** |

## Threat model

| Defends against | Does **not** defend against |
|---|---|
| Offline disk forensics (data never hits disk) | A live, already-compromised/rooted machine |
| Data recovery after unmount | RAM forensics on the *running* process |
| Swap / core-dump leakage | Advanced steganalysis beyond chi-square (RS, sample-pair) |
| Casual steganalysis (chi-square) | Coercion to reveal the passphrase |

Framed accurately: Phantom FS **resists forensic recovery** of data at rest. It
is a privacy tool, not a defence against a live attacker.

## Known limitations (by design, documented honestly)

- **Secure wipe is best-effort.** Python may keep internal copies of byte
  buffers we cannot reach; a growing `bytearray` may be reallocated, leaving a
  stale copy. We guarantee the buffer we hold is zeroed, not that no copy existed.
- **`mlock` is capped** by `RLIMIT_MEMLOCK` for unprivileged users; failures are
  logged, not fatal.
- **Chi-square passing ≠ undetectable.** Randomized LSB defeats chi-square/RS in
  practice but is not a guarantee against all steganalysis.
- **Persistence happens on unmount.** Mounting with the *wrong* passphrase and
  unmounting would overwrite the snapshot; a production build should only persist
  after a successful restore.

## Roadmap

- Plausible deniability (dual-passphrase decoy volumes)
- Duress passphrase (mount triggers wipe)
- Shamir's Secret Sharing of the key across multiple carriers
- Edge-adaptive embedding for stronger detection resistance

## License

MIT (see `LICENSE`). Educational / research project.

## Author

Vishwajith — capstone project.
