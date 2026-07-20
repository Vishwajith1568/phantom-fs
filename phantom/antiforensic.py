"""Anti-forensic guard (Phase 2).

Hardens the in-RAM filesystem against forensic recovery. Four protections, each
a real Linux mechanism:

1. Secure wipe   - zero a buffer's bytes in place (ctypes.memset) before it is
                   dropped, so freed file contents don't linger in the heap.
2. mlock         - pin file-data pages in RAM so they can never be written to
                   swap (and thus never land on disk).
3. No core dumps - setrlimit(RLIMIT_CORE, 0) + prctl(PR_SET_DUMPABLE, 0) so a
                   crash can't spill RAM to a core file.
4. Panic wipe    - a SIGUSR1 handler that zeroes every buffer immediately.

HONEST LIMITATIONS (documented on purpose):
  * Python makes internal copies of bytes objects that we cannot reach, and a
    growing ``bytearray`` may be reallocated by the interpreter, leaving a stale
    copy of old contents behind. Secure wipe is therefore BEST-EFFORT: it
    guarantees the buffer we hold is zeroed, not that no copy ever existed.
  * mlock is limited by RLIMIT_MEMLOCK for unprivileged users; if the limit is
    hit we log and continue rather than failing the write.
These are inherent to doing this in Python and are the right things to disclose
in a security writeup, not to paper over.

The guard is a no-op when ``enabled=False``, so the Phase 1 engine and its tests
behave exactly as before.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import resource
import signal
import sys

# libc handle (used for mlock/munlock/memset via ctypes).
_libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)

# prctl option constant (from <linux/prctl.h>): PR_SET_DUMPABLE = 4
_PR_SET_DUMPABLE = 4


def _addr_and_len(buf: bytearray) -> tuple[int, int]:
    """Return (address, length) of a bytearray's underlying storage."""
    n = len(buf)
    if n == 0:
        return 0, 0
    arr = (ctypes.c_char * n).from_buffer(buf)
    return ctypes.addressof(arr), n


def secure_wipe(buf: bytearray) -> None:
    """Overwrite a bytearray's contents with zeros, in place."""
    addr, n = _addr_and_len(buf)
    if n:
        ctypes.memset(addr, 0, n)


class AntiForensicGuard:
    """Coordinates the anti-forensic protections for one filesystem."""

    def __init__(self, enabled: bool = True, verbose: bool = False):
        self.enabled = enabled
        self.verbose = verbose
        self.mlock_failures = 0

    def _warn(self, msg: str) -> None:
        if self.verbose:
            print(f"[antiforensic] {msg}", file=sys.stderr)

    def harden(self) -> None:
        """Disable core dumps so a crash cannot spill RAM to disk."""
        if not self.enabled:
            return
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (ValueError, OSError) as exc:
            self._warn(f"could not set RLIMIT_CORE: {exc}")
        try:
            if _libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
                self._warn("prctl(PR_SET_DUMPABLE) failed")
        except AttributeError:
            self._warn("prctl unavailable on this platform")

    def lock(self, buf: bytearray) -> None:
        """Pin a buffer's pages in RAM (best-effort)."""
        if not self.enabled:
            return
        addr, n = _addr_and_len(buf)
        if not n:
            return
        if _libc.mlock(ctypes.c_void_p(addr), ctypes.c_size_t(n)) != 0:
            self.mlock_failures += 1
            err = ctypes.get_errno()
            self._warn(f"mlock failed (errno {err}); page may be swappable")

    def unlock(self, buf: bytearray) -> None:
        if not self.enabled:
            return
        addr, n = _addr_and_len(buf)
        if n:
            _libc.munlock(ctypes.c_void_p(addr), ctypes.c_size_t(n))

    def wipe(self, buf: bytearray) -> None:
        """Zero a buffer and release its lock (call before dropping it).

        No-op when the guard is disabled, so plain mode leaves freed data
        exactly as Phase 1 did - this is the protection ``--secure`` buys.
        """
        if not self.enabled or buf is None:
            return
        addr, n = _addr_and_len(buf)
        if not n:
            return
        ctypes.memset(addr, 0, n)
        _libc.munlock(ctypes.c_void_p(addr), ctypes.c_size_t(n))

    def wipe_tail(self, buf: bytearray, start: int) -> None:
        """Zero ``buf[start:]`` in place (used when truncating shorter)."""
        if not self.enabled:
            return
        n = len(buf)
        if start < 0 or start >= n:
            return
        base, _ = _addr_and_len(buf)
        ctypes.memset(base + start, 0, n - start)

    def install_panic_handler(self, wipe_all) -> None:
        """Install a SIGUSR1 handler that runs ``wipe_all()`` immediately."""
        def _handler(signum, frame):
            self._warn("SIGUSR1 received - emergency wipe")
            try:
                wipe_all()
            finally:
                import os
                os._exit(0)

        signal.signal(signal.SIGUSR1, _handler)


class NullGuard(AntiForensicGuard):
    """A disabled guard: every protection is a no-op. Default for Phase 1."""

    def __init__(self):
        super().__init__(enabled=False)
