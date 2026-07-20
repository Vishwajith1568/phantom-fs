"""Phase 2 tests for the anti-forensic guard (run without FUSE)."""

import resource

import pytest

from phantom.memory_engine import MemoryEngine
from phantom.antiforensic import AntiForensicGuard, NullGuard, secure_wipe


def test_secure_wipe_zeros_bytearray():
    buf = bytearray(b"topsecret")
    secure_wipe(buf)
    assert bytes(buf) == b"\x00" * 9


def test_secure_wipe_empty_is_safe():
    buf = bytearray()
    secure_wipe(buf)
    assert bytes(buf) == b""


def test_enabled_guard_wipes_data_on_unlink():
    fs = MemoryEngine(guard=AntiForensicGuard(enabled=True))
    fs.create("/secret", 0o644)
    fs.write("/secret", b"CLASSIFIED", 0)
    buf = fs.data[fs._resolve("/secret")]
    assert bytes(buf) == b"CLASSIFIED"
    fs.unlink("/secret")
    assert bytes(buf) == b"\x00" * len(b"CLASSIFIED")


def test_disabled_guard_leaves_data_intact_on_unlink():
    fs = MemoryEngine()
    fs.create("/secret", 0o644)
    fs.write("/secret", b"CLASSIFIED", 0)
    buf = fs.data[fs._resolve("/secret")]
    fs.unlink("/secret")
    assert bytes(buf) == b"CLASSIFIED"


def test_enabled_guard_wipes_replaced_file_on_rename():
    fs = MemoryEngine(guard=AntiForensicGuard(enabled=True))
    fs.create("/a", 0o644); fs.write("/a", b"NEWDATA", 0)
    fs.create("/b", 0o644); fs.write("/b", b"OLDDATA", 0)
    victim = fs.data[fs._resolve("/b")]
    fs.rename("/a", "/b")
    assert bytes(victim) == b"\x00" * len(b"OLDDATA")


def test_wipe_tail_zeros_discarded_region_in_place():
    guard = AntiForensicGuard(enabled=True)
    buf = bytearray(b"KEEPdiscard")
    guard.wipe_tail(buf, 4)
    assert bytes(buf) == b"KEEP" + b"\x00" * 7


def test_disabled_guard_wipe_tail_is_noop():
    NullGuard().wipe_tail(bytearray(b"KEEPdiscard"), 4)


def test_wipe_all_zeros_every_buffer_and_clears_state():
    fs = MemoryEngine(guard=AntiForensicGuard(enabled=True))
    fs.create("/a", 0o644); fs.write("/a", b"AAAA", 0)
    fs.create("/b", 0o644); fs.write("/b", b"BBBB", 0)
    bufs = [fs.data[fs._resolve("/a")], fs.data[fs._resolve("/b")]]
    fs.wipe_all()
    assert all(bytes(b) == b"\x00" * 4 for b in bufs)
    assert fs.data == {} and fs.inodes == {} and fs.tree == {}


def test_harden_disables_core_dumps():
    AntiForensicGuard(enabled=True).harden()
    soft, hard = resource.getrlimit(resource.RLIMIT_CORE)
    assert soft == 0


def test_nullguard_harden_is_noop_on_limits():
    before = resource.getrlimit(resource.RLIMIT_CORE)
    NullGuard().harden()
    assert resource.getrlimit(resource.RLIMIT_CORE) == before


def test_secure_engine_still_reads_and_writes_correctly():
    fs = MemoryEngine(guard=AntiForensicGuard(enabled=True))
    fs.mkdir("/d", 0o755)
    fs.create("/d/f", 0o644)
    fs.write("/d/f", b"hello world", 0)
    fs.write("/d/f", b"WORLD", 6)
    assert fs.read("/d/f", 100, 0) == b"hello WORLD"
    fs.truncate("/d/f", 5)
    assert fs.read("/d/f", 100, 0) == b"hello"
