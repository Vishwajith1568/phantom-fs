<div align="center">

# 🕵️ PhantomFS

### A RAM-Resident Anti-Forensic Filesystem with Encrypted Steganographic Persistence

*Your data lives only in memory, leaves no trace on disk, and hides inside an ordinary image.*

![Python](https://img.shields.io/badge/Python-3.11-blue?logo=python&logoColor=white)
![FUSE](https://img.shields.io/badge/FUSE-Filesystem%20in%20Userspace-6c8ebf)
![Crypto](https://img.shields.io/badge/Crypto-AES--256--GCM%20%2B%20PBKDF2-2f7a55)
![Stego](https://img.shields.io/badge/Steganography-Randomized%20LSB-9673a6)
![Tests](https://img.shields.io/badge/tests-79%20passing-brightgreen)
![Platform](https://img.shields.io/badge/platform-Linux%20%2F%20WSL2-333)
![License](https://img.shields.io/badge/license-MIT-black)

</div>

---

## 📖 Overview

**PhantomFS** is a filesystem designed around one principle: **sensitive data should never touch persistent storage in plaintext.**

Conventional deletion only unlinks metadata — the bytes survive in free blocks, swap partitions, crash dumps, and caches, waiting to be recovered by forensic tools. Even full-disk encryption writes a *visible* encrypted container to disk and exposes plaintext to the OS while mounted.

PhantomFS takes a different route. All file data lives **exclusively in volatile memory** and is served through a standard POSIX interface via **FUSE**, so existing applications use it unmodified. A set of **anti-forensic guards** stops the operating system from ever leaking that memory to disk, and when you choose to persist a session, the entire filesystem is **encrypted and hidden inside an ordinary-looking image** — giving you confidentiality *and* plausible deniability in a single tool.

> 🎓 Built as a major project in the Department of CSBS, B V Raju Institute of Technology, Narsapur.

---

## ✨ Features

| | Feature | What it does |
|---|---|---|
| 🧠 | **RAM-only storage** | Every read/write is served from memory — nothing is written to disk by the engine. |
| 🔒 | **Memory lock (`mlock`)** | Pins pages in physical RAM so the OS can't swap your data to disk. |
| 💥 | **Core-dump suppression** | A crash can't write a memory image to disk. |
| 🧹 | **Secure wipe on delete** | File buffers are overwritten before the memory is freed. |
| 🚨 | **Emergency wipe (panic)** | Zeroes all file data instantly — from the dashboard or an OS signal (SIGUSR1). |
| 🔐 | **Authenticated encryption** | AES-256-GCM with PBKDF2 key derivation; integrity verified on recovery. |
| 🖼️ | **Steganographic persistence** | Hides the encrypted filesystem inside a PNG using **randomized LSB** embedding. |
| 📊 | **Quality metrics** | Reports PSNR, chi-square detectability, and a plaintext-leak check after every conceal. |
| 🖥️ | **Web dashboard** | A single-page control panel with light/dark themes, confirmations, and a one-click **guided demo**. |

---

## 🔄 How It Works

The full lifecycle — **create → protect → conceal → wipe → recover**:

```
   Mount PhantomFS (FUSE)
            │
   Create / read / write files  ── served entirely from RAM
            │
   Enable Secure Mode ──► mlock · core-dumps off · secure wipe · SIGUSR1 armed
            │
   Conceal:  generate carrier ─► serialize FS ─► PBKDF2 key
             ─► AES-256-GCM encrypt ─► randomized-LSB embed ─► stego PNG on disk
            │
   Emergency wipe (panic) ──► zero all RAM buffers  (disk shows only the image)
            │
   Recover:  load stego PNG ─► extract ─► decrypt + verify GCM tag ─► restore to RAM
```

<div align="center">
<em>See <code>docs/workflow.png</code> for the full diagram.</em>
</div>

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| **Language / Runtime** | Python 3.11, Linux / WSL2 (Ubuntu) |
| **Filesystem** | FUSE (libfuse) via `fusepy` |
| **Cryptography** | PyCryptodome — AES-256-GCM, PBKDF2 |
| **Steganography** | Pillow, NumPy, SciPy, piexif — randomized LSB, PSNR, chi-square |
| **Web / Control** | Flask, Gunicorn, vanilla HTML/CSS/JS |
| **Testing** | pytest (79 cases) |
| **Tooling** | Makefile, config.yaml, Git/GitHub |

---

## 🚀 Getting Started

PhantomFS relies on **FUSE**, a Linux kernel feature, so on Windows it runs through **WSL2**.

### Prerequisites
- Linux, or Windows 11 with WSL2 (Ubuntu)
- Python 3.10+

### Installation

```bash
# 1. (Windows only) Install WSL2 with Ubuntu, in PowerShell as Administrator
wsl --install -d Ubuntu-22.04

# 2. Install system dependencies (run inside Ubuntu)
sudo apt update && sudo apt upgrade -y
sudo apt install -y fuse3 libfuse3-dev libfuse2 python3 python3-pip python3-venv

# 3. Clone the repository
git clone https://github.com/Vishwajith1568/phantom-fs.git
cd phantom-fs

# 4. Create a virtual environment and install dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

> 💡 `libfuse2` is required because `fusepy` links against FUSE 2.

### Run the filesystem

```bash
mkdir -p /tmp/phantom
python3 phantom_fs.py /tmp/phantom
```

The terminal stays open while the filesystem is mounted — that's normal. Test it from a second terminal:

```bash
echo "secret" > /tmp/phantom/mission.txt
cat /tmp/phantom/mission.txt     # prints: secret
fusermount -u /tmp/phantom       # unmount when done
```

### Run the dashboard

```bash
python3 webapp/app.py
```

Then open **http://127.0.0.1:8000** in your browser.

---

## 🖥️ Using the Dashboard

1. **Create a file** — stored only in RAM.
2. **Enable Secure Mode** — watch the four anti-forensic guards go active.
3. **Generate a carrier image**, pick it, and enter a passphrase.
4. **Encrypt & hide** — the filesystem is concealed inside the image (see PSNR + chi-square metrics).
5. **Emergency wipe** — memory is zeroed; the disk shows only an ordinary photo.
6. **Recover** — enter the passphrase to restore your files from the image.

> ▶️ Prefer a tour? Click **Guided demo** to run the whole story automatically.

---

## ✅ Testing

```bash
source venv/bin/activate
pytest -v
```

Expected: **79 passed** — covering the in-memory engine, anti-forensic guard, cryptographic module, steganography engine, persistence serializer, and FUSE integration.

---

## 🛡️ Security Model

| Property | PhantomFS |
|---|---|
| No plaintext on disk | ✅ |
| Encrypted at rest | ✅ AES-256-GCM |
| Protected during use | ✅ mlock + core-dump suppression |
| Existence concealed | ✅ hidden inside an ordinary image |
| Emergency wipe | ✅ instant, signal-triggered |

**Threat model:** PhantomFS defends against offline disk forensics and data-remanence recovery. It does *not* defend against a live-memory (cold-boot) attacker while data is unlocked in RAM, or against malware running as the same user.

---

## 🗺️ Roadmap

- [ ] Upgrade key derivation to **Argon2id** (memory-hard)
- [ ] **Duress / decoy passphrase** for deniability under coercion
- [ ] Integrity layer over the whole persisted image
- [ ] Transform-domain / adaptive steganography for stronger steganalysis resistance
- [ ] Additional carrier types (e.g. audio)

---

## 📂 Project Structure

```
phantom-fs/
├── phantom_fs.py        # FUSE entry point
├── phantom/             # core modules (engine, guard, crypto, stego, persistence)
├── webapp/              # Flask JSON API + single-page dashboard
├── carrier_pool/        # generated carrier images
├── tests/               # 79-case pytest suite
├── requirements.txt
├── Makefile
└── config.yaml
```

---

## 👥 Authors

Developed by **Aila Vishwajith Teja**

## 📜 License

Released under the **MIT License** — see [`LICENSE`](LICENSE) for details.

---

<div align="center">

⭐ *If PhantomFS interests you, consider starring the repo!*

</div>