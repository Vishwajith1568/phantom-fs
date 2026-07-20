"""Authenticated encryption (Phase 3).

Turns a passphrase and some bytes into a self-contained encrypted blob, and
back again. AES-256 in GCM mode gives confidentiality *and* integrity: if a
single bit of the blob is altered, decryption fails loudly instead of returning
garbage. The key is stretched from the passphrase with PBKDF2-HMAC-SHA256.

Blob layout (all binary, concatenated):

    | magic (4) | ver (1) | salt (16) | nonce (12) | tag (16) | ciphertext (n) |
      "PHNT"       0x01     PBKDF2      GCM IV        GCM auth   AES-GCM output

The salt and nonce are random per call, so encrypting the same plaintext twice
yields completely different blobs. Nothing secret is stored in the header - it
only carries what decryption needs to re-derive the key and verify integrity.
"""

from __future__ import annotations

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import PBKDF2
from Crypto.Hash import SHA256
from Crypto.Random import get_random_bytes

MAGIC = b"PHNT"
VERSION = 1

SALT_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
KEY_LEN = 32          # AES-256
PBKDF2_ITERATIONS = 100_000

_HEADER_LEN = len(MAGIC) + 1 + SALT_LEN + NONCE_LEN + TAG_LEN  # 49 bytes


class DecryptionError(Exception):
    """Raised when a blob cannot be authenticated (wrong passphrase or tamper)."""


def _to_bytes(passphrase) -> bytes:
    if isinstance(passphrase, str):
        return passphrase.encode("utf-8")
    if isinstance(passphrase, (bytes, bytearray)):
        return bytes(passphrase)
    raise TypeError("passphrase must be str or bytes")


def derive_key(passphrase, salt: bytes) -> bytes:
    """Stretch a passphrase into a 256-bit key with PBKDF2-HMAC-SHA256."""
    return PBKDF2(
        _to_bytes(passphrase),
        salt,
        dkLen=KEY_LEN,
        count=PBKDF2_ITERATIONS,
        hmac_hash_module=SHA256,
    )


def encrypt(data: bytes, passphrase) -> bytes:
    """Encrypt ``data`` under ``passphrase``; return a self-contained blob."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    salt = get_random_bytes(SALT_LEN)
    nonce = get_random_bytes(NONCE_LEN)
    key = derive_key(passphrase, salt)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(MAGIC + bytes([VERSION]))          # authenticate the header
    ciphertext, tag = cipher.encrypt_and_digest(bytes(data))
    return MAGIC + bytes([VERSION]) + salt + nonce + tag + ciphertext


def decrypt(blob: bytes, passphrase) -> bytes:
    """Verify and decrypt a blob produced by :func:`encrypt`.

    Raises :class:`DecryptionError` on a wrong passphrase, a truncated blob, or
    any tampering with the ciphertext, tag, or header.
    """
    if not isinstance(blob, (bytes, bytearray)):
        raise TypeError("blob must be bytes")
    blob = bytes(blob)
    if len(blob) < _HEADER_LEN:
        raise DecryptionError("blob too short / truncated")
    if blob[:4] != MAGIC:
        raise DecryptionError("bad magic - not a Phantom blob")
    version = blob[4]
    if version != VERSION:
        raise DecryptionError(f"unsupported blob version {version}")

    off = 5
    salt = blob[off:off + SALT_LEN]; off += SALT_LEN
    nonce = blob[off:off + NONCE_LEN]; off += NONCE_LEN
    tag = blob[off:off + TAG_LEN]; off += TAG_LEN
    ciphertext = blob[off:]

    key = derive_key(passphrase, salt)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(MAGIC + bytes([VERSION]))
    try:
        return cipher.decrypt_and_verify(ciphertext, tag)
    except ValueError:
        raise DecryptionError("authentication failed (wrong passphrase or tampered data)")
