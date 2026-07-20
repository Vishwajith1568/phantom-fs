#!/usr/bin/env python3
"""Phantom FS - control dashboard backend.

A small Flask service that drives the Phantom FS engine *in-process*: no FUSE
mounting from the web layer, so the demo can never hang on a stuck mount. Every
capability the project has - the in-RAM filesystem, the anti-forensic guard,
AES-256-GCM encryption, randomized-LSB steganography, and persistence - is
exposed through a JSON API and rendered by a single-page dashboard.

Run:  python webapp/app.py    then open  http://127.0.0.1:8000
"""

from __future__ import annotations

import io
import os
import sys
import stat
import threading

from flask import Flask, jsonify, request, send_file, Response

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from phantom.memory_engine import MemoryEngine, ROOT_INO
from phantom.antiforensic import AntiForensicGuard
from phantom.crypto_module import encrypt, DecryptionError
from phantom.stego_engine import (
    embed_payload, capacity_bytes, psnr, chi_square_detection, StegoError,
)
from phantom import persistence

CARRIER_DIR = os.path.join(ROOT, "carrier_pool")
VAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vault")
os.makedirs(CARRIER_DIR, exist_ok=True)
os.makedirs(VAULT_DIR, exist_ok=True)

app = Flask(__name__)

_lock = threading.RLock()
_state = {
    "engine": MemoryEngine(guard=AntiForensicGuard(enabled=False)),
    "secure": False,
    "last_stego": None,
    "last_carrier": None,
}


def engine() -> MemoryEngine:
    return _state["engine"]


def _tree():
    eng = engine()
    rows = []

    def rec(ino, prefix, depth):
        for name in sorted(eng.tree.get(ino, {})):
            child = eng.tree[ino][name]
            node = eng.inodes[child]
            is_dir = stat.S_ISDIR(node["st_mode"])
            path = prefix + "/" + name
            rows.append({
                "name": name, "path": path, "depth": depth,
                "is_dir": is_dir, "size": node["st_size"],
            })
            if is_dir:
                rec(child, path, depth + 1)

    rec(ROOT_INO, "", 0)
    return rows


def _carriers():
    out = []
    for f in sorted(os.listdir(CARRIER_DIR)):
        if f.lower().endswith(".png"):
            out.append(f)
    return out


def _snapshot_state():
    eng = engine()
    used = sum(len(b) for b in eng.data.values())
    return {
        "secure": _state["secure"],
        "mlock_failures": eng.guard.mlock_failures,
        "files": sum(1 for b in eng.data),
        "bytes": used,
        "tree": _tree(),
        "carriers": _carriers(),
        "last_stego": (os.path.basename(_state["last_stego"])
                       if _state["last_stego"] else None),
    }


def _ok(**extra):
    data = {"ok": True}
    data.update(extra)
    return jsonify(data)


def _err(msg, code=400):
    return jsonify({"ok": False, "error": str(msg)}), code


def _forensic_leak(stego_path):
    with open(stego_path, "rb") as fh:
        raw = fh.read()
    leaked = []
    eng = engine()

    def rec(ino, prefix):
        for name in eng.tree.get(ino, {}):
            child = eng.tree[ino][name]
            node = eng.inodes[child]
            path = prefix + "/" + name
            if stat.S_ISDIR(node["st_mode"]):
                rec(child, path)
            else:
                content = bytes(eng.data[child])
                if len(content) >= 4 and content[:64] in raw:
                    leaked.append(path)

    rec(ROOT_INO, "")
    return leaked


@app.route("/")
def index():
    return send_file(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "index.html"))


@app.get("/api/state")
def api_state():
    with _lock:
        return jsonify(_snapshot_state())


@app.post("/api/reset")
def api_reset():
    with _lock:
        guard = AntiForensicGuard(enabled=_state["secure"], verbose=False)
        if _state["secure"]:
            guard.harden()
        _state["engine"] = MemoryEngine(guard=guard)
        return _ok(**_snapshot_state())


@app.post("/api/mkdir")
def api_mkdir():
    with _lock:
        path = (request.json or {}).get("path", "").strip()
        if not path.startswith("/"):
            return _err("path must be absolute (start with /)")
        try:
            _mk_parents(os.path.dirname(path))
            engine().mkdir(path, 0o755)
        except Exception as exc:
            return _err(exc)
        return _ok(**_snapshot_state())


@app.post("/api/write")
def api_write():
    with _lock:
        body = request.json or {}
        path = body.get("path", "").strip()
        content = body.get("content", "")
        if not path.startswith("/"):
            return _err("path must be absolute (start with /)")
        data = content.encode("utf-8")
        try:
            _mk_parents(os.path.dirname(path))
            eng = engine()
            try:
                eng.create(path, 0o644)
            except Exception:
                eng.truncate(path, 0)
            if data:
                eng.write(path, data, 0)
            if _state["secure"]:
                eng.guard.lock(eng.data[eng._resolve(path)])
        except Exception as exc:
            return _err(exc)
        return _ok(**_snapshot_state())


@app.get("/api/read")
def api_read():
    with _lock:
        path = request.args.get("path", "")
        try:
            data = engine().read(path, 10 ** 9, 0)
        except Exception as exc:
            return _err(exc, 404)
        try:
            text = data.decode("utf-8")
            binary = False
        except UnicodeDecodeError:
            text = data.hex()
            binary = True
        return _ok(content=text, binary=binary, size=len(data))


@app.post("/api/delete")
def api_delete():
    with _lock:
        path = (request.json or {}).get("path", "").strip()
        eng = engine()
        try:
            attr = eng.getattr(path)
            if stat.S_ISDIR(attr["st_mode"]):
                _rmtree(path)
            else:
                eng.unlink(path)
        except Exception as exc:
            return _err(exc)
        return _ok(**_snapshot_state())


def _mk_parents(dirpath):
    if not dirpath or dirpath == "/":
        return
    eng = engine()
    parts = [p for p in dirpath.split("/") if p]
    cur = ""
    for p in parts:
        cur += "/" + p
        try:
            eng.getattr(cur)
        except Exception:
            eng.mkdir(cur, 0o755)


def _rmtree(path):
    eng = engine()
    ino = eng._resolve(path)
    for name in list(eng.tree.get(ino, {})):
        child = path.rstrip("/") + "/" + name
        attr = eng.getattr(child)
        if stat.S_ISDIR(attr["st_mode"]):
            _rmtree(child)
        else:
            eng.unlink(child)
    eng.rmdir(path)


@app.post("/api/secure")
def api_secure():
    with _lock:
        enabled = bool((request.json or {}).get("enabled"))
        guard = AntiForensicGuard(enabled=enabled, verbose=False)
        if enabled:
            guard.harden()
        eng = engine()
        eng.guard = guard
        if enabled:
            for buf in eng.data.values():
                guard.lock(buf)
        _state["secure"] = enabled
        return _ok(**_snapshot_state())


@app.post("/api/panic")
def api_panic():
    with _lock:
        eng = engine()
        wiped = sum(1 for _ in eng.data)
        eng.wipe_all()
        guard = AntiForensicGuard(enabled=_state["secure"], verbose=False)
        if _state["secure"]:
            guard.harden()
        _state["engine"] = MemoryEngine(guard=guard)
        return _ok(wiped=wiped, **_snapshot_state())


@app.post("/api/make_carrier")
def api_make_carrier():
    with _lock:
        import numpy as np
        from PIL import Image
        name = (request.json or {}).get("name", "carrier.png")
        if not name.lower().endswith(".png"):
            name += ".png"
        w, h = 960, 600
        rng = np.random.RandomState(len(_carriers()) + 1)
        gx = np.tile(np.linspace(0, 255, w), (h, 1))
        gy = np.tile(np.linspace(0, 255, h), (w, 1)).T
        img = np.stack([gx, gy, (gx + gy) / 2], axis=-1)
        img = np.clip(img + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
        Image.fromarray(img, "RGB").save(os.path.join(CARRIER_DIR, name))
        return _ok(**_snapshot_state())


@app.post("/api/hide")
def api_hide():
    with _lock:
        body = request.json or {}
        carrier = body.get("carrier", "")
        pw = body.get("passphrase", "")
        if not carrier or not pw:
            return _err("carrier and passphrase are required")
        original = os.path.join(CARRIER_DIR, os.path.basename(carrier))
        if not os.path.exists(original):
            return _err("carrier not found", 404)
        stego = os.path.join(VAULT_DIR, os.path.basename(carrier))
        try:
            blob = encrypt(persistence.serialize_fs(engine()), pw)
            cap = capacity_bytes(original)
            if len(blob) > cap:
                return _err(f"payload {len(blob)} B exceeds carrier capacity {cap} B")
            embed_payload(blob, original, stego, pw)
            metrics = {
                "capacity_bytes": cap,
                "payload_bytes": len(blob),
                "psnr_db": round(psnr(original, stego), 2),
                "detect_before": round(chi_square_detection(original), 4),
                "detect_after": round(chi_square_detection(stego), 4),
                "plaintext_leak": _forensic_leak(stego),
            }
        except Exception as exc:
            return _err(exc)
        _state["last_stego"] = stego
        _state["last_carrier"] = original
        return _ok(metrics=metrics, stego=os.path.basename(stego))


@app.post("/api/recover")
def api_recover():
    with _lock:
        body = request.json or {}
        pw = body.get("passphrase", "")
        stego_name = body.get("stego") or (
            os.path.basename(_state["last_stego"]) if _state["last_stego"] else None)
        if not stego_name:
            return _err("nothing has been hidden yet")
        stego = os.path.join(VAULT_DIR, os.path.basename(stego_name))
        if not os.path.exists(stego):
            return _err("stego image not found", 404)
        guard = AntiForensicGuard(enabled=_state["secure"], verbose=False)
        if _state["secure"]:
            guard.harden()
        fresh = MemoryEngine(guard=guard)
        try:
            count = persistence.load_snapshot(fresh, stego, pw)
        except (StegoError, DecryptionError) as exc:
            return _err(f"recovery failed: {exc}")
        except Exception as exc:
            return _err(exc)
        _state["engine"] = fresh
        return _ok(entries=count, **_snapshot_state())


@app.get("/api/image")
def api_image():
    kind = request.args.get("kind", "carrier")
    name = os.path.basename(request.args.get("name", ""))
    base = CARRIER_DIR if kind == "carrier" else VAULT_DIR
    path = os.path.join(base, name)
    if not os.path.exists(path):
        return _err("image not found", 404)
    return send_file(path, mimetype="image/png")


if __name__ == "__main__":
    print("Phantom FS dashboard -> http://127.0.0.1:8000")
    app.run(host="127.0.0.1", port=8000, debug=False)
