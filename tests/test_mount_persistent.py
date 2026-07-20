"""Phase 5 live test: data written in one mount is recovered in the next.
Skips automatically where FUSE is unavailable.
"""

import os
import shutil
import subprocess
import sys
import time

import numpy as np
import pytest
from PIL import Image

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fuse_available() -> bool:
    if not sys.platform.startswith("linux") and sys.platform != "darwin":
        return False
    if shutil.which("fusermount") is None and shutil.which("umount") is None:
        return False
    try:
        import fuse  # noqa: F401
    except Exception:
        return False
    return os.path.exists("/dev/fuse")


pytestmark = pytest.mark.skipif(
    not _fuse_available(),
    reason="FUSE not available (needs Linux/WSL/macOS + libfuse + /dev/fuse)",
)


def _unmount(path):
    if shutil.which("fusermount"):
        subprocess.run(["fusermount", "-u", path], stderr=subprocess.DEVNULL, check=False)
    else:
        subprocess.run(["umount", path], stderr=subprocess.DEVNULL, check=False)


def _make_carrier(path):
    rng = np.random.RandomState(7)
    g = np.tile(np.linspace(0, 255, 512), (512, 1))
    img = np.stack([g, g.T, (g + g.T) / 2], axis=-1)
    img = np.clip(img + rng.normal(0, 5, img.shape), 0, 255).astype(np.uint8)
    Image.fromarray(img, "RGB").save(path)


def _mount(mnt, pool, pw):
    proc = subprocess.Popen(
        [sys.executable, os.path.join(REPO_ROOT, "phantom_fs.py"), str(mnt),
         "--persistent", "--carrier-dir", str(pool), "--passphrase", pw],
        cwd=REPO_ROOT,
    )
    for _ in range(60):
        if os.path.ismount(str(mnt)):
            return proc
        time.sleep(0.1)
    proc.kill()
    raise AssertionError("filesystem never mounted")


def test_data_survives_remount(tmp_path):
    pool = tmp_path / "pool"; pool.mkdir()
    _make_carrier(str(pool / "vacation.png"))
    mnt = tmp_path / "mnt"; mnt.mkdir()
    pw = "demo-key"

    proc = _mount(mnt, pool, pw)
    try:
        (mnt / "report.txt").write_text("CLASSIFIED\n")
        (mnt / "docs").mkdir()
        (mnt / "docs" / "n.bin").write_bytes(bytes(range(256)) * 8)
    finally:
        _unmount(str(mnt))
        proc.wait(timeout=10)

    proc = _mount(mnt, pool, pw)
    try:
        assert (mnt / "report.txt").read_text() == "CLASSIFIED\n"
        assert (mnt / "docs" / "n.bin").read_bytes() == bytes(range(256)) * 8
    finally:
        _unmount(str(mnt))
        proc.wait(timeout=10)
