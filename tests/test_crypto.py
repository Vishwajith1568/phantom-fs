"""Phase 3 tests for the AES-256-GCM crypto module."""

import pytest

from phantom.crypto_module import (
    encrypt, decrypt, derive_key, DecryptionError,
    MAGIC, VERSION, SALT_LEN, NONCE_LEN, TAG_LEN, KEY_LEN, _HEADER_LEN,
)


def test_round_trip():
    pt = b"the quick brown fox"
    assert decrypt(encrypt(pt, "pw"), "pw") == pt


def test_round_trip_empty():
    assert decrypt(encrypt(b"", "pw"), "pw") == b""


def test_round_trip_large():
    pt = bytes(range(256)) * 4096          # 1 MB
    assert decrypt(encrypt(pt, "pw"), "pw") == pt


def test_round_trip_bytes_passphrase():
    assert decrypt(encrypt(b"hi", b"\x00\x01key"), b"\x00\x01key") == b"hi"


def test_round_trip_unicode_passphrase():
    assert decrypt(encrypt(b"hi", "pÄ55wörd-🔐"), "pÄ55wörd-🔐") == b"hi"


def test_wrong_passphrase_raises():
    blob = encrypt(b"secret", "right")
    with pytest.raises(DecryptionError):
        decrypt(blob, "wrong")


def test_same_plaintext_gives_different_ciphertext():
    a = encrypt(b"same", "pw")
    b = encrypt(b"same", "pw")
    assert a != b                          # random salt + nonce
    assert decrypt(a, "pw") == decrypt(b, "pw") == b"same"


def test_flipping_a_ciphertext_bit_is_detected():
    blob = bytearray(encrypt(b"important data here", "pw"))
    blob[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        decrypt(bytes(blob), "pw")


def test_flipping_a_tag_bit_is_detected():
    blob = bytearray(encrypt(b"data", "pw"))
    tag_off = 5 + SALT_LEN + NONCE_LEN
    blob[tag_off] ^= 0x80
    with pytest.raises(DecryptionError):
        decrypt(bytes(blob), "pw")


def test_tampering_with_header_is_detected():
    blob = bytearray(encrypt(b"data", "pw"))
    blob[4] = 0x02                         # bogus version
    with pytest.raises(DecryptionError):
        decrypt(bytes(blob), "pw")


def test_truncated_blob_raises():
    blob = encrypt(b"data", "pw")
    with pytest.raises(DecryptionError):
        decrypt(blob[:_HEADER_LEN - 1], "pw")


def test_bad_magic_raises():
    with pytest.raises(DecryptionError):
        decrypt(b"XXXX" + b"\x00" * 60, "pw")


def test_blob_header_layout():
    blob = encrypt(b"x", "pw")
    assert blob[:4] == MAGIC
    assert blob[4] == VERSION
    assert len(blob) == _HEADER_LEN + 1


def test_derive_key_is_deterministic_and_correct_length():
    salt = b"0123456789abcdef"
    assert derive_key("pw", salt) == derive_key("pw", salt)
    assert len(derive_key("pw", salt)) == KEY_LEN


def test_derive_key_varies_with_salt():
    assert derive_key("pw", b"a" * 16) != derive_key("pw", b"b" * 16)


def test_encrypt_rejects_non_bytes():
    with pytest.raises(TypeError):
        encrypt("a string, not bytes", "pw")
