"""Phase 2 live test: mounting with --secure must not break operations.
Skips automatically where FUSE is unavailable.
"""

import os
import shutil
import subprocess
import sys
import time

import pytest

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


def _unmount(path: str):
    if shutil.which("fusermount"):
        subprocess.run(["fusermount", "-u", path],
                       stderr=subprocess.DEVNULL, check=False)
    else:
        subprocess.run(["umount", path], stderr=subprocess.DEVNULL, check=False)


def test_secure_mount_reads_and_writes(tmp_path):
    mnt = tmp_path / "mnt"
    mnt.mkdir()
    proc = subprocess.Popen(
        [sys.executable, os.path.join(REPO_ROOT, "phantom_fs.py"),
         str(mnt), "--secure"],
        cwd=REPO_ROOT,
    )
    try:
        for _ in range(50):
            if os.path.ismount(str(mnt)):
                break
            time.sleep(0.1)
        assert os.path.ismount(str(mnt)), "secure filesystem never mounted"

        f = mnt / "secret.txt"
        f.write_text("classified\n")
        assert f.read_text() == "classified\n"

        (mnt / "d").mkdir()
        (mnt / "d" / "b.bin").write_bytes(os.urandom(64 * 1024))
        assert len((mnt / "d" / "b.bin").read_bytes()) == 64 * 1024

        f.unlink()
        assert not f.exists()
    finally:
        _unmount(str(mnt))
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    assert os.listdir(mnt) == []
