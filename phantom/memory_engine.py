"""In-RAM filesystem engine.

Everything lives in three dictionaries and nothing ever touches disk:

    inodes[ino]  -> attribute dict (mode, size, timestamps, nlink, uid, gid)
    data[ino]    -> bytearray with the file's contents (regular files only)
    tree[ino]    -> {child_name: child_ino}          (directories only)

Inode 1 is always the root directory. Paths are resolved by walking the tree
from the root. The engine is thread-safe (FUSE is multi-threaded) via a single
reentrant lock, which is more than adequate for Phase 1.

The engine knows nothing about FUSE; it raises :class:`FSError` with a POSIX
errno on failure so it can be exercised directly in unit tests.
"""

import os
import stat
import time
from threading import RLock

from .errors import FSError
import errno

ROOT_INO = 1


class MemoryEngine:
    def __init__(self, uid: int | None = None, gid: int | None = None):
        self._lock = RLock()
        self.inodes: dict[int, dict] = {}
        self.data: dict[int, bytearray] = {}
        self.tree: dict[int, dict[str, int]] = {}
        self._next_ino = ROOT_INO
        self._uid = os.getuid() if uid is None else uid
        self._gid = os.getgid() if gid is None else gid

        # Create the root directory.
        root = self._alloc_ino()  # == ROOT_INO
        now = time.time()
        self.inodes[root] = {
            "st_mode": stat.S_IFDIR | 0o755,
            "st_nlink": 2,
            "st_size": 0,
            "st_ctime": now,
            "st_mtime": now,
            "st_atime": now,
            "st_uid": self._uid,
            "st_gid": self._gid,
        }
        self.tree[root] = {}

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _alloc_ino(self) -> int:
        ino = self._next_ino
        self._next_ino += 1
        return ino

    @staticmethod
    def _components(path: str) -> list[str]:
        """Split an absolute path into its non-empty components."""
        return [p for p in path.split("/") if p]

    def _resolve(self, path: str) -> int:
        """Return the inode number for ``path`` or raise FSError(ENOENT)."""
        ino = ROOT_INO
        for name in self._components(path):
            node = self.inodes[ino]
            if not stat.S_ISDIR(node["st_mode"]):
                raise FSError(errno.ENOTDIR, path)
            children = self.tree.get(ino, {})
            if name not in children:
                raise FSError(errno.ENOENT, path)
            ino = children[name]
        return ino

    def _resolve_parent(self, path: str) -> tuple[int, str]:
        """Return (parent_ino, basename) for ``path``."""
        comps = self._components(path)
        if not comps:
            raise FSError(errno.EINVAL, "cannot operate on root")
        parent = self._resolve("/" + "/".join(comps[:-1]))
        if not stat.S_ISDIR(self.inodes[parent]["st_mode"]):
            raise FSError(errno.ENOTDIR, path)
        return parent, comps[-1]

    def _touch(self, ino: int, mtime: bool = False):
        now = time.time()
        node = self.inodes[ino]
        node["st_atime"] = now
        if mtime:
            node["st_mtime"] = now
            node["st_ctime"] = now

    # ------------------------------------------------------------------ #
    # Metadata operations
    # ------------------------------------------------------------------ #
    def getattr(self, path: str) -> dict:
        with self._lock:
            ino = self._resolve(path)
            # Return a copy so callers can't mutate our state.
            return dict(self.inodes[ino])

    def readdir(self, path: str) -> list[str]:
        with self._lock:
            ino = self._resolve(path)
            if not stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.ENOTDIR, path)
            self._touch(ino)
            return [".", ".."] + list(self.tree[ino].keys())

    def chmod(self, path: str, mode: int):
        with self._lock:
            ino = self._resolve(path)
            node = self.inodes[ino]
            # preserve file type bits, replace permission bits
            node["st_mode"] = (node["st_mode"] & 0o170000) | (mode & 0o7777)
            self._touch(ino, mtime=True)

    def utimens(self, path: str, times: tuple[float, float] | None = None):
        with self._lock:
            ino = self._resolve(path)
            node = self.inodes[ino]
            if times is None:
                now = time.time()
                node["st_atime"] = node["st_mtime"] = now
            else:
                node["st_atime"], node["st_mtime"] = times

    # ------------------------------------------------------------------ #
    # File operations
    # ------------------------------------------------------------------ #
    def create(self, path: str, mode: int) -> int:
        with self._lock:
            parent, name = self._resolve_parent(path)
            if name in self.tree[parent]:
                raise FSError(errno.EEXIST, path)
            ino = self._alloc_ino()
            now = time.time()
            self.inodes[ino] = {
                "st_mode": stat.S_IFREG | (mode & 0o7777),
                "st_nlink": 1,
                "st_size": 0,
                "st_ctime": now,
                "st_mtime": now,
                "st_atime": now,
                "st_uid": self._uid,
                "st_gid": self._gid,
            }
            self.data[ino] = bytearray()
            self.tree[parent][name] = ino
            self._touch(parent, mtime=True)
            return ino

    def open(self, path: str, flags: int) -> int:
        with self._lock:
            ino = self._resolve(path)
            if stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.EISDIR, path)
            return ino

    def read(self, path: str, size: int, offset: int) -> bytes:
        with self._lock:
            ino = self._resolve(path)
            if stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.EISDIR, path)
            self._touch(ino)
            buf = self.data[ino]
            return bytes(buf[offset: offset + size])

    def write(self, path: str, buf: bytes, offset: int) -> int:
        with self._lock:
            ino = self._resolve(path)
            if stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.EISDIR, path)
            data = self.data[ino]
            # Zero-fill any gap if writing past the current end (sparse write).
            if offset > len(data):
                data.extend(b"\x00" * (offset - len(data)))
            data[offset: offset + len(buf)] = buf
            self.inodes[ino]["st_size"] = len(data)
            self._touch(ino, mtime=True)
            return len(buf)

    def truncate(self, path: str, length: int):
        with self._lock:
            ino = self._resolve(path)
            if stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.EISDIR, path)
            if length < 0:
                raise FSError(errno.EINVAL, path)
            data = self.data[ino]
            if length < len(data):
                del data[length:]
            else:
                data.extend(b"\x00" * (length - len(data)))
            self.inodes[ino]["st_size"] = length
            self._touch(ino, mtime=True)

    def unlink(self, path: str):
        with self._lock:
            parent, name = self._resolve_parent(path)
            children = self.tree[parent]
            if name not in children:
                raise FSError(errno.ENOENT, path)
            ino = children[name]
            if stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.EISDIR, path)
            del children[name]
            self._free_inode(ino)
            self._touch(parent, mtime=True)

    def _free_inode(self, ino: int):
        """Drop an inode and its data. (Phase 2 will securely wipe here.)"""
        self.inodes.pop(ino, None)
        self.data.pop(ino, None)
        self.tree.pop(ino, None)

    # ------------------------------------------------------------------ #
    # Directory operations
    # ------------------------------------------------------------------ #
    def mkdir(self, path: str, mode: int):
        with self._lock:
            parent, name = self._resolve_parent(path)
            if name in self.tree[parent]:
                raise FSError(errno.EEXIST, path)
            ino = self._alloc_ino()
            now = time.time()
            self.inodes[ino] = {
                "st_mode": stat.S_IFDIR | (mode & 0o7777),
                "st_nlink": 2,
                "st_size": 0,
                "st_ctime": now,
                "st_mtime": now,
                "st_atime": now,
                "st_uid": self._uid,
                "st_gid": self._gid,
            }
            self.tree[ino] = {}
            self.tree[parent][name] = ino
            self.inodes[parent]["st_nlink"] += 1
            self._touch(parent, mtime=True)

    def rmdir(self, path: str):
        with self._lock:
            parent, name = self._resolve_parent(path)
            children = self.tree[parent]
            if name not in children:
                raise FSError(errno.ENOENT, path)
            ino = children[name]
            if not stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.ENOTDIR, path)
            if self.tree[ino]:
                raise FSError(errno.ENOTEMPTY, path)
            del children[name]
            self._free_inode(ino)
            self.inodes[parent]["st_nlink"] -= 1
            self._touch(parent, mtime=True)

    def rename(self, old: str, new: str):
        with self._lock:
            old_parent, old_name = self._resolve_parent(old)
            if old_name not in self.tree[old_parent]:
                raise FSError(errno.ENOENT, old)
            ino = self.tree[old_parent][old_name]

            new_parent, new_name = self._resolve_parent(new)

            # If the destination exists, POSIX requires atomic replacement.
            if new_name in self.tree[new_parent]:
                dst = self.tree[new_parent][new_name]
                src_is_dir = stat.S_ISDIR(self.inodes[ino]["st_mode"])
                dst_is_dir = stat.S_ISDIR(self.inodes[dst]["st_mode"])
                if dst_is_dir and not src_is_dir:
                    raise FSError(errno.EISDIR, new)
                if src_is_dir and not dst_is_dir:
                    raise FSError(errno.ENOTDIR, new)
                if dst_is_dir and self.tree[dst]:
                    raise FSError(errno.ENOTEMPTY, new)
                self._free_inode(dst)

            was_dir = stat.S_ISDIR(self.inodes[ino]["st_mode"])
            del self.tree[old_parent][old_name]
            self.tree[new_parent][new_name] = ino
            if was_dir and old_parent != new_parent:
                self.inodes[old_parent]["st_nlink"] -= 1
                self.inodes[new_parent]["st_nlink"] += 1
            self._touch(old_parent, mtime=True)
            self._touch(new_parent, mtime=True)

    # ------------------------------------------------------------------ #
    # Filesystem stats
    # ------------------------------------------------------------------ #
    def statfs(self) -> dict:
        with self._lock:
            used = sum(len(b) for b in self.data.values())
            block = 4096
            total_blocks = (1 << 30) // block  # advertise a 1 GiB RAM budget
            used_blocks = (used + block - 1) // block
            return {
                "f_bsize": block,
                "f_frsize": block,
                "f_blocks": total_blocks,
                "f_bfree": total_blocks - used_blocks,
                "f_bavail": total_blocks - used_blocks,
                "f_files": len(self.inodes),
                "f_ffree": (1 << 20) - len(self.inodes),
                "f_namemax": 255,
            }
