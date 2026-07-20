"""Persistence (Phase 5) - the layer that ties everything together.

A running Phantom filesystem lives only in RAM. Persistence takes a *snapshot*
of that RAM state, encrypts it (Phase 3), and hides it inside a carrier image
(Phase 4). On the next mount it scans the carrier pool, finds the snapshot,
decrypts it, and rebuilds the filesystem - so data survives an unmount without
ever existing as a plaintext file on disk.

Snapshot format (before compression): a parent-first list of entries

    | count (4) |  then for each entry:
    | is_dir (1) | mode (2) | path_len (2) | path | [ data_len (4) | data ] |

Directories come before their children, so replaying the list (mkdir / create
+ write) rebuilds the tree in order. The whole thing is zlib-compressed, then
encrypted, then embedded.
"""

from __future__ import annotations

import glob
import os
import stat
import struct
import zlib

from .memory_engine import MemoryEngine, ROOT_INO
from .crypto_module import encrypt, decrypt, DecryptionError
from .stego_engine import embed_payload, extract_payload, StegoError


def _walk(engine: MemoryEngine):
    """Yield (path, mode, is_dir, data) for every entry, parents first."""
    out = []

    def rec(ino: int, prefix: str):
        for name, child in sorted(engine.tree[ino].items()):
            node = engine.inodes[child]
            path = prefix + "/" + name
            if stat.S_ISDIR(node["st_mode"]):
                out.append((path, node["st_mode"], True, b""))
                rec(child, path)
            else:
                out.append((path, node["st_mode"], False, bytes(engine.data[child])))

    rec(ROOT_INO, "")
    return out


def serialize_fs(engine: MemoryEngine) -> bytes:
    """Serialize the whole filesystem to a compressed blob."""
    entries = _walk(engine)
    parts = [struct.pack(">I", len(entries))]
    for path, mode, is_dir, data in entries:
        pb = path.encode("utf-8")
        parts.append(struct.pack(">BHH", 1 if is_dir else 0, mode & 0xFFFF, len(pb)))
        parts.append(pb)
        if not is_dir:
            parts.append(struct.pack(">I", len(data)))
            parts.append(data)
    return zlib.compress(b"".join(parts), level=6)


def restore_fs(engine: MemoryEngine, blob: bytes) -> int:
    """Rebuild a (fresh) engine from a snapshot blob. Returns entry count."""
    raw = zlib.decompress(blob)
    off = 0
    (count,) = struct.unpack_from(">I", raw, off); off += 4
    for _ in range(count):
        is_dir, mode, plen = struct.unpack_from(">BHH", raw, off); off += 5
        path = raw[off:off + plen].decode("utf-8"); off += plen
        if is_dir:
            engine.mkdir(path, mode & 0o7777)
        else:
            (dlen,) = struct.unpack_from(">I", raw, off); off += 4
            data = raw[off:off + dlen]; off += dlen
            engine.create(path, mode & 0o7777)
            if data:
                engine.write(path, data, 0)
    return count


def save_snapshot(engine, carrier_path, output_path, passphrase) -> None:
    """Snapshot -> encrypt -> hide in ``carrier_path``, writing ``output_path``."""
    blob = encrypt(serialize_fs(engine), passphrase)
    embed_payload(blob, carrier_path, output_path, passphrase)


def load_snapshot(engine, carrier_path, passphrase) -> int:
    """Extract -> decrypt -> rebuild ``engine`` from one carrier. Entry count."""
    blob = extract_payload(carrier_path, passphrase)
    data = decrypt(blob, passphrase)
    return restore_fs(engine, data)


def scan_and_restore(engine, carrier_dir, passphrase) -> str | None:
    """Try every PNG in ``carrier_dir``; restore from the first that decodes.

    Carriers that don't contain a valid snapshot (wrong/absent data) are
    skipped silently. Returns the carrier path used, or None if none matched.
    """
    for path in sorted(glob.glob(os.path.join(carrier_dir, "*.png"))):
        try:
            load_snapshot(engine, path, passphrase)
            return path
        except (StegoError, DecryptionError, zlib.error, struct.error):
            continue
    return None


def pick_carrier(carrier_dir) -> str | None:
    """Choose the carrier image to persist into (first PNG, alphabetically)."""
    pngs = sorted(glob.glob(os.path.join(carrier_dir, "*.png")))
    return pngs[0] if pngs else None
