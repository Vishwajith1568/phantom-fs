"""Unit tests for the in-RAM filesystem engine.

These exercise MemoryEngine directly, so they run without libfuse installed.
"""

import errno
import stat

import pytest

from phantom.memory_engine import MemoryEngine, ROOT_INO
from phantom.errors import FSError


@pytest.fixture
def fs():
    return MemoryEngine(uid=1000, gid=1000)


def test_root_exists_and_is_a_directory(fs):
    attr = fs.getattr("/")
    assert stat.S_ISDIR(attr["st_mode"])
    assert attr["st_nlink"] == 2


def test_empty_root_readdir(fs):
    assert sorted(fs.readdir("/")) == [".", ".."]


def test_getattr_missing_raises_enoent(fs):
    with pytest.raises(FSError) as ei:
        fs.getattr("/nope")
    assert ei.value.errno == errno.ENOENT


def test_create_then_read_back(fs):
    fs.create("/test.txt", 0o644)
    assert "test.txt" in fs.readdir("/")
    n = fs.write("/test.txt", b"hello\n", 0)
    assert n == 6
    assert fs.read("/test.txt", 100, 0) == b"hello\n"
    assert fs.getattr("/test.txt")["st_size"] == 6


def test_create_duplicate_raises_eexist(fs):
    fs.create("/dup", 0o644)
    with pytest.raises(FSError) as ei:
        fs.create("/dup", 0o644)
    assert ei.value.errno == errno.EEXIST


def test_write_at_offset_and_partial_read(fs):
    fs.create("/f", 0o644)
    fs.write("/f", b"abcdef", 0)
    fs.write("/f", b"XY", 2)
    assert fs.read("/f", 6, 0) == b"abXYef"
    assert fs.read("/f", 2, 2) == b"XY"


def test_sparse_write_zero_fills_gap(fs):
    fs.create("/sparse", 0o644)
    fs.write("/sparse", b"Z", 5)
    assert fs.read("/sparse", 100, 0) == b"\x00\x00\x00\x00\x00Z"
    assert fs.getattr("/sparse")["st_size"] == 6


def test_read_beyond_eof_returns_available(fs):
    fs.create("/f", 0o644)
    fs.write("/f", b"hi", 0)
    assert fs.read("/f", 100, 0) == b"hi"
    assert fs.read("/f", 100, 10) == b""


def test_truncate_shrink_and_grow(fs):
    fs.create("/f", 0o644)
    fs.write("/f", b"abcdefgh", 0)
    fs.truncate("/f", 3)
    assert fs.read("/f", 100, 0) == b"abc"
    fs.truncate("/f", 5)
    assert fs.read("/f", 100, 0) == b"abc\x00\x00"
    assert fs.getattr("/f")["st_size"] == 5


def test_truncate_negative_raises(fs):
    fs.create("/f", 0o644)
    with pytest.raises(FSError) as ei:
        fs.truncate("/f", -1)
    assert ei.value.errno == errno.EINVAL


def test_unlink_removes_file(fs):
    fs.create("/gone", 0o644)
    fs.unlink("/gone")
    assert "gone" not in fs.readdir("/")
    with pytest.raises(FSError):
        fs.getattr("/gone")


def test_unlink_missing_raises_enoent(fs):
    with pytest.raises(FSError) as ei:
        fs.unlink("/nope")
    assert ei.value.errno == errno.ENOENT


def test_unlink_directory_raises_eisdir(fs):
    fs.mkdir("/d", 0o755)
    with pytest.raises(FSError) as ei:
        fs.unlink("/d")
    assert ei.value.errno == errno.EISDIR


def test_mkdir_and_nested_paths(fs):
    fs.mkdir("/a", 0o755)
    fs.mkdir("/a/b", 0o755)
    fs.create("/a/b/deep.txt", 0o644)
    fs.write("/a/b/deep.txt", b"nested", 0)
    assert fs.read("/a/b/deep.txt", 100, 0) == b"nested"
    assert "b" in fs.readdir("/a")
    assert "deep.txt" in fs.readdir("/a/b")


def test_mkdir_bumps_parent_nlink(fs):
    before = fs.getattr("/")["st_nlink"]
    fs.mkdir("/d", 0o755)
    assert fs.getattr("/")["st_nlink"] == before + 1


def test_rmdir_empty(fs):
    fs.mkdir("/d", 0o755)
    fs.rmdir("/d")
    assert "d" not in fs.readdir("/")


def test_rmdir_nonempty_raises_enotempty(fs):
    fs.mkdir("/d", 0o755)
    fs.create("/d/f", 0o644)
    with pytest.raises(FSError) as ei:
        fs.rmdir("/d")
    assert ei.value.errno == errno.ENOTEMPTY


def test_rmdir_on_file_raises_enotdir(fs):
    fs.create("/f", 0o644)
    with pytest.raises(FSError) as ei:
        fs.rmdir("/f")
    assert ei.value.errno == errno.ENOTDIR


def test_path_through_file_raises_enotdir(fs):
    fs.create("/f", 0o644)
    with pytest.raises(FSError) as ei:
        fs.getattr("/f/x")
    assert ei.value.errno == errno.ENOTDIR


def test_rename_within_dir(fs):
    fs.create("/a.txt", 0o644)
    fs.write("/a.txt", b"data", 0)
    fs.rename("/a.txt", "/b.txt")
    assert "a.txt" not in fs.readdir("/")
    assert fs.read("/b.txt", 100, 0) == b"data"


def test_rename_across_dirs(fs):
    fs.mkdir("/src", 0o755)
    fs.mkdir("/dst", 0o755)
    fs.create("/src/f", 0o644)
    fs.write("/src/f", b"x", 0)
    fs.rename("/src/f", "/dst/f")
    assert "f" not in fs.readdir("/src")
    assert fs.read("/dst/f", 100, 0) == b"x"


def test_rename_over_existing_file_replaces(fs):
    fs.create("/a", 0o644); fs.write("/a", b"AAA", 0)
    fs.create("/b", 0o644); fs.write("/b", b"BBB", 0)
    fs.rename("/a", "/b")
    assert "a" not in fs.readdir("/")
    assert fs.read("/b", 100, 0) == b"AAA"


def test_rename_dir_moves_nlink(fs):
    fs.mkdir("/src", 0o755)
    fs.mkdir("/dst", 0o755)
    fs.mkdir("/src/d", 0o755)
    src_nlink = fs.getattr("/src")["st_nlink"]
    dst_nlink = fs.getattr("/dst")["st_nlink"]
    fs.rename("/src/d", "/dst/d")
    assert fs.getattr("/src")["st_nlink"] == src_nlink - 1
    assert fs.getattr("/dst")["st_nlink"] == dst_nlink + 1


def test_rename_dir_over_file_raises_enotdir(fs):
    fs.mkdir("/d", 0o755)
    fs.create("/f", 0o644)
    with pytest.raises(FSError) as ei:
        fs.rename("/d", "/f")
    assert ei.value.errno == errno.ENOTDIR


def test_chmod_preserves_type_bits(fs):
    fs.create("/f", 0o644)
    fs.chmod("/f", 0o600)
    mode = fs.getattr("/f")["st_mode"]
    assert stat.S_ISREG(mode)
    assert stat.S_IMODE(mode) == 0o600


def test_getattr_returns_copy_not_reference(fs):
    fs.create("/f", 0o644)
    a = fs.getattr("/f")
    a["st_size"] = 9999
    assert fs.getattr("/f")["st_size"] == 0


def test_statfs_tracks_usage(fs):
    base = fs.statfs()["f_bfree"]
    fs.create("/big", 0o644)
    fs.write("/big", b"x" * 9000, 0)
    after = fs.statfs()["f_bfree"]
    assert after == base - 3


def test_deep_tree_stress(fs):
    for i in range(5):
        fs.mkdir(f"/lvl{i}" if i == 0 else "/" + "/".join(f"lvl{j}" for j in range(i + 1)), 0o755)
    path = "/" + "/".join(f"lvl{j}" for j in range(5))
    fs.create(path + "/leaf.txt", 0o644)
    fs.write(path + "/leaf.txt", b"bottom", 0)
    assert fs.read(path + "/leaf.txt", 100, 0) == b"bottom"


def test_many_files_in_one_dir(fs):
    for i in range(200):
        fs.create(f"/file{i}", 0o644)
        fs.write(f"/file{i}", str(i).encode(), 0)
    listing = fs.readdir("/")
    assert len([n for n in listing if n.startswith("file")]) == 200
    assert fs.read("/file150", 100, 0) == b"150"
