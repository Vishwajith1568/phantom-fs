# Phantom FS — Technical Documentation

**An encrypted, anti-forensic, steganographic in-memory filesystem.**

Version 0.2 · Python 3.10+ · Linux / WSL2

---

## Table of contents

1. [Overview](#1-overview)
2. [Motivation and threat model](#2-motivation-and-threat-model)
3. [Architecture](#3-architecture)
4. [Module reference](#4-module-reference)
5. [Data formats](#5-data-formats)
6. [Security analysis](#6-security-analysis)
7. [The web dashboard](#7-the-web-dashboard)
8. [Build and run](#8-build-and-run)
9. [Testing](#9-testing)
10. [Demonstration guide](#10-demonstration-guide)
11. [Limitations and future work](#11-limitations-and-future-work)
12. [References](#12-references)

---

## 1. Overview

Phantom FS is a userspace (FUSE) filesystem for Linux whose contents exist
**only in volatile memory**. Under normal operation no file data is ever written
to persistent storage. When the user explicitly opts to persist, the entire
filesystem is serialized, encrypted with AES-256-GCM, and hidden inside ordinary
image files using steganography; it is transparently rebuilt on the next mount.

The system is composed of five layers, each built and tested independently:

| Layer | Module | Responsibility |
|-------|--------|----------------|
| 1 | `memory_engine.py` | In-RAM filesystem data structures and operations |
| 2 | `antiforensic.py` | Memory locking, dump prevention, secure wipe, panic |
| 3 | `crypto_module.py` | Authenticated encryption (AES-256-GCM + PBKDF2) |
| 4 | `stego_engine.py` | Randomized-LSB steganography, capacity, steganalysis |
| 5 | `persistence.py` | Snapshot serialization and carrier-backed persistence |

The FUSE binding (`fuse_ops.py`) and CLI (`phantom_fs.py`) expose the system to
the kernel; a Flask dashboard (`webapp/`) provides an interactive front end.

## 2. Motivation and threat model

Conventional encrypted volumes leave clear evidence that encrypted data exists,
and deleted files routinely survive on disk in slack space, swap, and journals.
Phantom FS targets a different point in the design space: **leave no recoverable
trace on disk at all**, and when persistence is required, make the stored data
both encrypted *and* concealed.

### Adversary the system is designed to resist

- An adversary who obtains the powered-off machine or a disk image and performs
  **offline forensic analysis** (Sleuth Kit, Autopsy, `foremost`, carving).
- Data leakage through **swap** and **core dumps**.
- **Casual steganalysis** of carrier images (chi-square attack).

### Explicitly out of scope

- A **live, already-compromised** machine (root access to the running process).
- **Memory forensics** against the running process (cold-boot, LiME).
- **Advanced steganalysis** (RS analysis, sample-pair analysis, ML detectors).
- **Coercion** — the user being forced to reveal the passphrase.

Stated plainly: Phantom FS **resists forensic recovery of data at rest**. It is a
privacy tool, not protection against an attacker who is already inside the
running system.

## 3. Architecture

### 3.1 Component diagram

```
                        phantom_fs.py  (CLI / entry point)
                                │
                        fuse_ops.py  (FUSE ↔ engine adapter)
                                │
      ┌───────────────── memory_engine.py ─────────────────┐
      │                (inodes / data / tree)              │
      │                       │                            │
antiforensic.py         persistence.py                 errors.py
 (mlock, wipe,        (snapshot / restore)
  no-dump, panic)            │
                    ┌────────┴────────┐
             crypto_module.py    stego_engine.py
             (AES-256-GCM)       (randomized LSB)
```

### 3.2 Design principle: FUSE-free core

`memory_engine.py` has **no dependency on FUSE**. It raises `FSError` carrying a
POSIX errno, and `fuse_ops.py` translates those into `fuse.FuseOSError` at the
boundary. This separation is deliberate: it lets the entire engine — and every
layer built on it — be unit-tested without `libfuse` installed, which is why the
majority of the 79 tests run in any Python environment.

### 3.3 Write paths

**Volatile mode.** `write()` stores bytes in a `bytearray` inside the engine's
`data` dictionary. With `--secure`, the buffer is `mlock`-ed so it can never be
paged to swap. Nothing touches disk.

**Persistent mode.** The RAM filesystem operates identically during the session.
On unmount, FUSE calls `destroy()`, which triggers a snapshot: the whole tree is
serialized → zlib-compressed → AES-256-GCM encrypted → embedded into a carrier
image via randomized LSB. On the next mount, the carrier pool is scanned, the
snapshot extracted, decrypted, and the filesystem rebuilt.

## 4. Module reference

### 4.1 `memory_engine.py`

The core. Three dictionaries model the entire filesystem:

- `inodes[ino]` → attribute dict (`st_mode`, `st_size`, timestamps, `st_nlink`, …)
- `data[ino]` → `bytearray` of file contents (regular files)
- `tree[ino]` → `{child_name: child_ino}` (directories)

Inode 1 is always the root. Paths are resolved by walking the tree from root.
Access is serialized with a single reentrant lock (FUSE is multi-threaded).
Operations: `getattr, readdir, create, open, read, write, truncate, unlink,
mkdir, rmdir, rename, chmod, utimens, statfs`, plus `wipe_all()` for the panic
path. Failures raise `FSError(errno)`.

### 4.2 `antiforensic.py`

An `AntiForensicGuard` coordinates four protections; when `enabled=False`
(the default `NullGuard`) every method is a no-op, so plain mode is byte-for-byte
identical to a guard-free engine.

- **`harden()`** — `setrlimit(RLIMIT_CORE, 0)` + `prctl(PR_SET_DUMPABLE, 0)` to
  block core dumps.
- **`lock(buf)`** — `mlock()` the buffer's pages via `ctypes` so they cannot be
  swapped to disk (best-effort; bounded by `RLIMIT_MEMLOCK`).
- **`wipe(buf)` / `wipe_tail(buf, n)`** — `memset` the buffer to zero before it is
  freed (on unlink, truncate-shrink, rename-replace).
- **`install_panic_handler(cb)`** — a `SIGUSR1` handler that zeroes every buffer
  and exits immediately.

### 4.3 `crypto_module.py`

Authenticated encryption. `encrypt(data, passphrase)` returns a self-contained
blob; `decrypt(blob, passphrase)` verifies and returns the plaintext or raises
`DecryptionError`.

- Key derivation: **PBKDF2-HMAC-SHA256**, 100,000 iterations, 256-bit key.
- Cipher: **AES-256-GCM** with a random 12-byte nonce; the header is
  authenticated as associated data (AAD).
- Random 16-byte salt + 12-byte nonce per call → identical plaintext encrypts to
  completely different blobs.

### 4.4 `stego_engine.py`

Randomized-LSB steganography over PNG carriers (lossless — JPEG would destroy
the LSB plane).

- **Secret positions.** `numpy` legacy `RandomState` is seeded from
  `SHA-256(passphrase)`; `permutation(capacity)` yields the order in which
  channel LSBs are used. `RandomState` (MT19937) has a **frozen stream** across
  numpy versions, so data embedded today still extracts after an upgrade.
- **`embed_payload` / `extract_payload`** — a 32-bit big-endian length header is
  embedded first (in permutation order); the extractor reads it, learns the
  payload length, and stops exactly there.
- **`capacity_bytes`** — `(width × height × 3 − 32) // 8`.
- **`psnr`** — peak signal-to-noise ratio between original and stego image
  (> 40 dB ≈ imperceptible).
- **`chi_square_detection`** — Westfeld–Pfitzmann chi-square attack, returning an
  embedding probability in [0, 1] (≈ 0 for clean/randomly-embedded images).

### 4.5 `persistence.py`

Ties the layers together. `serialize_fs` walks the engine into a compact,
parent-first, zlib-compressed blob; `restore_fs` replays it into a fresh engine.
`save_snapshot` = serialize → encrypt → embed; `load_snapshot` = extract →
decrypt → restore. `scan_and_restore` tries each PNG in the carrier pool and
restores from the first that decodes with the given passphrase.

### 4.6 `fuse_ops.py` and `phantom_fs.py`

`PhantomOperations` maps FUSE callbacks onto the engine and translates
`FSError` → `FuseOSError`. Its `destroy()` hook fires on unmount and (in
persistent mode) writes the snapshot. `phantom_fs.py` parses arguments
(`--secure`, `--persistent`, `--carrier-dir`, `--passphrase`), wires the guard
and persistence, and mounts.

## 5. Data formats

### 5.1 Encrypted blob (`crypto_module.py`)

```
| magic "PHNT" (4) | version (1) | salt (16) | nonce (12) | tag (16) | ciphertext (n) |
```

The `magic + version` header is authenticated as AAD. `decrypt` validates magic,
version, and length before attempting to authenticate the ciphertext.

### 5.2 Steganographic layout (`stego_engine.py`)

Payload is framed as `| length (4, big-endian) | payload |`, converted to a bit
stream (MSB-first), and written to channel LSBs at positions
`permutation(seed)[:nbits]`. Extraction reproduces the permutation from the
passphrase, reads the 32-bit header, then the payload.

### 5.3 Filesystem snapshot (`persistence.py`)

```
| count (4) |  then, for each entry, parents first:
| is_dir (1) | mode (2) | path_len (2) | path (path_len) | [ data_len (4) | data ] |
```

Directories precede their children, so replaying the list (`mkdir` / `create` +
`write`) reconstructs the tree in order. The blob is zlib-compressed, then passed
to the crypto and stego layers.

## 6. Security analysis

### 6.1 Encryption

AES-256-GCM is an authenticated cipher: decryption fails if any byte of the blob
(header, nonce, tag, or ciphertext) is altered. PBKDF2 with 100,000 iterations
slows brute-force guessing of the passphrase. Per-call random salt and nonce
guarantee semantic security across repeated encryptions of the same plaintext.

### 6.2 Steganographic resistance

Sequential LSB embedding is trivially detectable: it equalizes the value-pair
histogram, which the chi-square attack flags. By scattering bits to secret,
passphrase-seeded positions and touching only a small fraction of pixels,
randomized LSB keeps the global histogram statistics intact — chi-square
detection stays near 0.0 and typical embeddings measure > 70 dB PSNR (visually
identical). This is **not** a guarantee against RS analysis, sample-pair
analysis, or modern ML detectors; those are noted as future work.

### 6.3 Anti-forensic guarantees and their limits

`mlock` genuinely prevents pages from reaching swap; core-dump prevention is
enforced by the kernel; and freed buffers are actively zeroed. However, **secure
wipe in Python is best-effort**: the interpreter can make internal copies of byte
objects that the application cannot reach, and a growing `bytearray` may be
reallocated, leaving a stale copy behind. The system guarantees the buffer it
holds is zeroed — not that no copy ever existed. This limitation is inherent to
doing anti-forensics in a managed-memory language and is disclosed rather than
hidden.

## 7. The web dashboard

`webapp/app.py` is a Flask service that drives the engine **in-process** — it
does not mount FUSE, so a live demo cannot hang on a stuck mount. It exposes a
JSON API (`/api/state`, `/api/write`, `/api/secure`, `/api/hide`,
`/api/recover`, `/api/panic`, …) consumed by a single-page dashboard
(`webapp/index.html`) with three panels: **Filesystem**, **Protection**, and
**Conceal & recover**. The "hide" flow reports live metrics (payload size,
capacity, PSNR, chi-square) and a forensic verdict confirming no plaintext is
present in the carrier image. The real FUSE mount is demonstrated separately via
the CLI and the `scripts/` demos.

## 8. Build and run

Phantom FS requires Linux; on Windows use **WSL2** (a genuine Linux kernel with
FUSE support). See the README for the full install. Summary:

```bash
sudo apt-get install -y fuse libfuse2t64 python3-full python3-venv
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q                 # 79 passed
python phantom_fs.py /tmp/phantom --secure
```

## 9. Testing

The suite has **79 tests**. Filesystem, guard, crypto, stego, and persistence
tests run in any Python environment (no FUSE); three live tests actually mount
the filesystem and are skipped automatically where FUSE is unavailable.

| Suite | File | Tests |
|-------|------|-------|
| Filesystem engine | `test_memory_engine.py` | 29 |
| Anti-forensic guard | `test_antiforensic.py` | 11 |
| Crypto | `test_crypto.py` | 16 |
| Steganography | `test_stego.py` | 12 |
| Persistence | `test_persistence.py` | 8 |
| Live mount (plain / secure / persistent) | `test_mount_*.py` | 3 |

Representative properties verified: RAM-only round-trips; wrong passphrase and
single-bit tampering are rejected; deleted data is zeroed under `--secure`;
identical plaintext yields different ciphertext; stego round-trips are
bit-perfect with > 50 dB PSNR; data written in one mount is recovered in the next.

## 10. Demonstration guide

1. **RAM-only** — create a file, unmount, show the mountpoint is empty
   (`scripts/demo_phase1.sh`).
2. **Anti-forensic** — enable `--secure`; show core dumps disabled and the
   `SIGUSR1` panic wipe (`scripts/demo_phase2.sh`).
3. **Crypto + stego** — encrypt, hide in an image, extract, decrypt; report PSNR
   and chi-square (`scripts/demo_phase4.py`).
4. **Full product** — write files, unmount, confirm no plaintext in the carrier,
   remount and recover, show wrong key fails (`scripts/demo_phase5.sh`).
5. **Interactive** — the web dashboard for a guided, visual walkthrough.

For a credible forensic demonstration of the "nothing on disk" claim, run on a
real Linux machine or a VM with a dedicated disk (on WSL, forensic tools inspect
a virtualized disk).

## 11. Limitations and future work

**Known limitations** (see §6): best-effort memory wiping; `mlock` bounded by
`RLIMIT_MEMLOCK`; chi-square resistance ≠ resistance to all steganalysis;
persistence-on-unmount can overwrite a snapshot if mounted with the wrong key.

**Future work**

- **Plausible deniability** — dual-passphrase decoy volumes (hidden-volume model).
- **Duress passphrase** — a second passphrase that triggers a wipe instead of a mount.
- **Shamir's Secret Sharing** — split the key across N carriers, requiring K to recover.
- **Adaptive / edge-aware embedding** and resistance to RS / sample-pair analysis.
- **Multi-carrier distribution** for payloads larger than one image.

## 12. References

- Westfeld, A., & Pfitzmann, A. (1999). *Attacks on Steganographic Systems.*
- Fridrich, J., Goljan, M., & Du, R. (2001). *Reliable Detection of LSB
  Steganography (RS analysis).*
- NIST SP 800-38D — *Galois/Counter Mode (GCM).*
- RFC 2898 / PKCS #5 — *PBKDF2.*
- libfuse and the FUSE (Filesystem in Userspace) kernel interface.
