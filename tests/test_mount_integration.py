"""End-to-end mount test (Linux/WSL/macOS with FUSE only).

Spawns the real filesystem as a subprocess, mounts it, performs live file
operations through the kernel, then unmounts and verifies the data is gone.
Automatically SKIPPED where FUSE is unavailable (e.g. the CI sandbox, Windows),
so `pytest` stays green everywhere while still giving a real mount test where it
can run.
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
        import fuse  # noqa: F401  (fusepy)
    except Exception:
        return False
    return os.path.exists("/dev/fuse")


pytestmark = pytest.mark.skipif(
    not _fuse_available(),
    reason="FUSE not available (needs Linux/WSL/macOS + libfuse + /dev/fuse)",
)


def _is_mounted(path: str) -> bool:
    return os.path.ismount(path)


def _unmount(path: str):
    if shutil.which("fusermount"):
        subprocess.run(["fusermount", "-u", path],
                       stderr=subprocess.DEVNULL, check=False)
    else:
        subprocess.run(["umount", path],
                       stderr=subprocess.DEVNULL, check=False)


def test_end_to_end_mount(tmp_path):
    mnt = tmp_path / "mnt"
    mnt.mkdir()

    proc = subprocess.Popen(
        [sys.executable, os.path.join(REPO_ROOT, "phantom_fs.py"), str(mnt)],
        cwd=REPO_ROOT,
    )
    try:
        for _ in range(50):
            if _is_mounted(str(mnt)):
                break
            time.sleep(0.1)
        assert _is_mounted(str(mnt)), "filesystem never mounted"

        f = mnt / "test.txt"
        f.write_text("hello\n")
        assert f.read_text() == "hello\n"

        (mnt / "a" / "b").mkdir(parents=True)
        (mnt / "a" / "b" / "leaf").write_bytes(b"deep")
        assert (mnt / "a" / "b" / "leaf").read_bytes() == b"deep"

        blob = os.urandom(256 * 1024)
        (mnt / "big.bin").write_bytes(blob)
        assert (mnt / "big.bin").read_bytes() == blob

        (mnt / "test.txt").rename(mnt / "renamed.txt")
        assert not (mnt / "test.txt").exists()
        (mnt / "renamed.txt").unlink()
        assert not (mnt / "renamed.txt").exists()
    finally:
        _unmount(str(mnt))
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    assert os.listdir(mnt) == []
