"""FUSE handler layer.

Thin adapter that translates libfuse callbacks into calls on
:class:`~phantom.memory_engine.MemoryEngine`. Its only real job is mapping our
:class:`FSError` (POSIX errno) into ``fuse.FuseOSError`` at the boundary, so the
engine itself stays free of any FUSE dependency and remains unit-testable.
"""

from __future__ import annotations

import functools

from fuse import FuseOSError, Operations, LoggingMixIn

from .memory_engine import MemoryEngine
from .errors import FSError


def _translate(method):
    """Turn FSError raised by the engine into the FuseOSError FUSE expects."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except FSError as exc:
            raise FuseOSError(exc.errno)

    return wrapper


class PhantomOperations(LoggingMixIn, Operations):
    def __init__(self, engine: MemoryEngine | None = None):
        self.engine = engine or MemoryEngine()

    # --- metadata ---------------------------------------------------- #
    @_translate
    def getattr(self, path, fh=None):
        return self.engine.getattr(path)

    @_translate
    def readdir(self, path, fh):
        return self.engine.readdir(path)

    @_translate
    def chmod(self, path, mode):
        self.engine.chmod(path, mode)
        return 0

    @_translate
    def chown(self, path, uid, gid):
        # Ownership is a no-op in a single-user RAM filesystem.
        return 0

    @_translate
    def utimens(self, path, times=None):
        self.engine.utimens(path, times)
        return 0

    # --- files ------------------------------------------------------- #
    @_translate
    def create(self, path, mode, fi=None):
        return self.engine.create(path, mode)

    @_translate
    def open(self, path, flags):
        return self.engine.open(path, flags)

    @_translate
    def read(self, path, size, offset, fh):
        return self.engine.read(path, size, offset)

    @_translate
    def write(self, path, data, offset, fh):
        return self.engine.write(path, data, offset)

    @_translate
    def truncate(self, path, length, fh=None):
        self.engine.truncate(path, length)
        return 0

    @_translate
    def unlink(self, path):
        self.engine.unlink(path)
        return 0

    # --- directories ------------------------------------------------- #
    @_translate
    def mkdir(self, path, mode):
        self.engine.mkdir(path, mode)
        return 0

    @_translate
    def rmdir(self, path):
        self.engine.rmdir(path)
        return 0

    @_translate
    def rename(self, old, new):
        self.engine.rename(old, new)
        return 0

    # --- fs ---------------------------------------------------------- #
    @_translate
    def statfs(self, path):
        return self.engine.statfs()

    def flush(self, path, fh):
        return 0

    def fsync(self, path, datasync, fh):
        return 0

    def release(self, path, fh):
        return 0
