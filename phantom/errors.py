"""Filesystem-level errors.

The memory engine is intentionally independent of FUSE so it can be unit
tested without libfuse installed. It raises :class:`FSError` carrying a POSIX
errno; the FUSE layer (``fuse_ops.py``) translates these into
``fuse.FuseOSError`` at the boundary.
"""

import errno as _errno


class FSError(Exception):
    """A filesystem operation failed with a POSIX errno code."""

    def __init__(self, code: int, message: str = ""):
        self.errno = code
        name = _errno.errorcode.get(code, str(code))
        super().__init__(message or name)
