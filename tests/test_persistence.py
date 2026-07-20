"""Phase 5 tests: snapshot serialization and carrier-backed persistence."""

import numpy as np
import pytest
from PIL import Image

from phantom.memory_engine import MemoryEngine
from phantom.persistence import (
    serialize_fs, restore_fs, save_snapshot, load_snapshot,
    scan_and_restore, pick_carrier,
)


def _populate(fs):
    fs.mkdir("/docs", 0o755)
    fs.mkdir("/docs/private", 0o700)
    fs.create("/docs/readme.txt", 0o644)
    fs.write("/docs/readme.txt", b"hello world", 0)
    fs.create("/docs/private/secret.bin", 0o600)
    fs.write("/docs/private/secret.bin", bytes(range(256)) * 4, 0)
    fs.create("/top.txt", 0o644)
    fs.write("/top.txt", b"top level", 0)


def _snapshot_equal(a, b):
    import stat as _s

    def dump(fs, path="/"):
        items = {}
        for name in fs.readdir(path):
            if name in (".", ".."):
                continue
            child = (path.rstrip("/") + "/" + name)
            attr = fs.getattr(child)
            if _s.S_ISDIR(attr["st_mode"]):
                items[child] = ("d", dump(fs, child))
            else:
                items[child] = ("f", fs.read(child, 10 ** 9, 0))
        return items
    assert dump(a) == dump(b)


@pytest.fixture
def carrier(tmp_path):
    rng = np.random.RandomState(3)
    g = np.tile(np.linspace(0, 255, 512), (512, 1))
    img = np.stack([g, g.T, (g + g.T) / 2], axis=-1)
    img = np.clip(img + rng.normal(0, 4, img.shape), 0, 255).astype(np.uint8)
    p = tmp_path / "pool"; p.mkdir()
    cp = p / "vacation.png"
    Image.fromarray(img, "RGB").save(cp)
    return str(p), str(cp)


def test_serialize_restore_round_trip():
    src = MemoryEngine(); _populate(src)
    dst = MemoryEngine(); restore_fs(dst, serialize_fs(src))
    _snapshot_equal(src, dst)


def test_empty_fs_round_trip():
    src = MemoryEngine(); dst = MemoryEngine()
    restore_fs(dst, serialize_fs(src))
    assert sorted(dst.readdir("/")) == [".", ".."]


def test_save_and_load_via_carrier(carrier):
    pool, cp = carrier
    src = MemoryEngine(); _populate(src)
    save_snapshot(src, cp, cp, "pw")
    dst = MemoryEngine(); load_snapshot(dst, cp, "pw")
    _snapshot_equal(src, dst)


def test_scan_and_restore_finds_the_snapshot(carrier):
    pool, cp = carrier
    src = MemoryEngine(); _populate(src)
    save_snapshot(src, cp, cp, "pw")
    dst = MemoryEngine()
    assert scan_and_restore(dst, pool, "pw") == cp
    _snapshot_equal(src, dst)


def test_scan_wrong_passphrase_restores_nothing(carrier):
    pool, cp = carrier
    src = MemoryEngine(); _populate(src)
    save_snapshot(src, cp, cp, "right")
    dst = MemoryEngine()
    assert scan_and_restore(dst, pool, "wrong") is None
    assert sorted(dst.readdir("/")) == [".", ".."]


def test_pick_carrier(carrier):
    pool, cp = carrier
    assert pick_carrier(pool) == cp


def test_pick_carrier_empty(tmp_path):
    assert pick_carrier(str(tmp_path)) is None


def test_persistence_survives_a_simulated_remount(carrier):
    pool, cp = carrier
    first = MemoryEngine(); _populate(first)
    save_snapshot(first, cp, cp, "pw")
    second = MemoryEngine()
    scan_and_restore(second, pool, "pw")
    assert second.read("/docs/readme.txt", 100, 0) == b"hello world"
    assert second.read("/docs/private/secret.bin", 10 ** 9, 0) == bytes(range(256)) * 4
