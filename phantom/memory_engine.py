"""In-RAM filesystem engine.

Three dictionaries, nothing on disk:

    inodes[ino]  -> attribute dict
    data[ino]    -> bytearray with the file's contents
    tree[ino]    -> {child_name: child_ino}

Phase 2 adds an optional AntiForensicGuard. When supplied, file data is mlock'd
on allocation and securely zeroed before it is freed (unlink, truncate-shrink,
rename-replace). With the default NullGuard, behaviour is identical to Phase 1.
"""

import os
import stat
import time
from threading import RLock

from .errors import FSError
from .antiforensic import NullGuard
import errno

ROOT_INO = 1


class MemoryEngine:
    def __init__(self, uid=None, gid=None, guard=None):
        self._lock = RLock()
        self.inodes: dict[int, dict] = {}
        self.data: dict[int, bytearray] = {}
        self.tree: dict[int, dict[str, int]] = {}
        self._next_ino = ROOT_INO
        self._uid = os.getuid() if uid is None else uid
        self._gid = os.getgid() if gid is None else gid
        self.guard = guard or NullGuard()

        root = self._alloc_ino()  # == ROOT_INO
        now = time.time()
        self.inodes[root] = {
            "st_mode": stat.S_IFDIR | 0o755,
            "st_nlink": 2, "st_size": 0,
            "st_ctime": now, "st_mtime": now, "st_atime": now,
            "st_uid": self._uid, "st_gid": self._gid,
        }
        self.tree[root] = {}

    def _alloc_ino(self) -> int:
        ino = self._next_ino
        self._next_ino += 1
        return ino

    @staticmethod
    def _components(path: str) -> list[str]:
        return [p for p in path.split("/") if p]

    def _resolve(self, path: str) -> int:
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

    def _resolve_parent(self, path: str):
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

    def getattr(self, path: str) -> dict:
        with self._lock:
            return dict(self.inodes[self._resolve(path)])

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
            node["st_mode"] = (node["st_mode"] & 0o170000) | (mode & 0o7777)
            self._touch(ino, mtime=True)

    def utimens(self, path: str, times=None):
        with self._lock:
            node = self.inodes[self._resolve(path)]
            if times is None:
                now = time.time()
                node["st_atime"] = node["st_mtime"] = now
            else:
                node["st_atime"], node["st_mtime"] = times

    def create(self, path: str, mode: int) -> int:
        with self._lock:
            parent, name = self._resolve_parent(path)
            if name in self.tree[parent]:
                raise FSError(errno.EEXIST, path)
            ino = self._alloc_ino()
            now = time.time()
            self.inodes[ino] = {
                "st_mode": stat.S_IFREG | (mode & 0o7777),
                "st_nlink": 1, "st_size": 0,
                "st_ctime": now, "st_mtime": now, "st_atime": now,
                "st_uid": self._uid, "st_gid": self._gid,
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
            return bytes(self.data[ino][offset: offset + size])

    def write(self, path: str, buf: bytes, offset: int) -> int:
        with self._lock:
            ino = self._resolve(path)
            if stat.S_ISDIR(self.inodes[ino]["st_mode"]):
                raise FSError(errno.EISDIR, path)
            data = self.data[ino]
            if offset > len(data):
                data.extend(b"\x00" * (offset - len(data)))
            data[offset: offset + len(buf)] = buf
            self.inodes[ino]["st_size"] = len(data)
            self.guard.lock(data)          # (re)pin possibly-reallocated buffer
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
                self.guard.wipe_tail(data, length)   # scrub discarded bytes
                del data[length:]
            else:
                data.extend(b"\x00" * (length - len(data)))
                self.guard.lock(data)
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
        """Securely wipe file data, then drop the inode."""
        buf = self.data.get(ino)
        if buf is not None:
            self.guard.wipe(buf)
        self.inodes.pop(ino, None)
        self.data.pop(ino, None)
        self.tree.pop(ino, None)

    def mkdir(self, path: str, mode: int):
        with self._lock:
            parent, name = self._resolve_parent(path)
            if name in self.tree[parent]:
                raise FSError(errno.EEXIST, path)
            ino = self._alloc_ino()
            now = time.time()
            self.inodes[ino] = {
                "st_mode": stat.S_IFDIR | (mode & 0o7777),
                "st_nlink": 2, "st_size": 0,
                "st_ctime": now, "st_mtime": now, "st_atime": now,
                "st_uid": self._uid, "st_gid": self._gid,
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
                self._free_inode(dst)      # securely wipes the replaced file

            was_dir = stat.S_ISDIR(self.inodes[ino]["st_mode"])
            del self.tree[old_parent][old_name]
            self.tree[new_parent][new_name] = ino
            if was_dir and old_parent != new_parent:
                self.inodes[old_parent]["st_nlink"] -= 1
                self.inodes[new_parent]["st_nlink"] += 1
            self._touch(old_parent, mtime=True)
            self._touch(new_parent, mtime=True)

    def wipe_all(self):
        """Zero every file buffer (used by the SIGUSR1 panic handler)."""
        with self._lock:
            for buf in self.data.values():
                self.guard.wipe(buf)
            self.data.clear()
            self.inodes.clear()
            self.tree.clear()

    def statfs(self) -> dict:
        with self._lock:
            used = sum(len(b) for b in self.data.values())
            block = 4096
            total_blocks = (1 << 30) // block
            used_blocks = (used + block - 1) // block
            return {
                "f_bsize": block, "f_frsize": block,
                "f_blocks": total_blocks,
                "f_bfree": total_blocks - used_blocks,
                "f_bavail": total_blocks - used_blocks,
                "f_files": len(self.inodes),
                "f_ffree": (1 << 20) - len(self.inodes),
                "f_namemax": 255,
            }
