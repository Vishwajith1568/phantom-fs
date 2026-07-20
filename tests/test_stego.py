"""Phase 4 tests for the randomized-LSB steganographic engine."""

import numpy as np
import pytest
from PIL import Image

from phantom.stego_engine import (
    embed_payload, extract_payload, capacity_bytes,
    psnr, chi_square_detection, StegoError,
)
from phantom.crypto_module import encrypt, decrypt, DecryptionError


@pytest.fixture
def carrier(tmp_path):
    """A natural-ish 256x256 carrier: smooth gradient plus mild noise."""
    rng = np.random.RandomState(0)
    x = np.linspace(0, 255, 256, dtype=np.float64)
    grad = np.tile(x, (256, 1))
    img = np.stack([grad, grad.T, (grad + grad.T) / 2], axis=-1)
    img = np.clip(img + rng.normal(0, 3, img.shape), 0, 255).astype(np.uint8)
    p = tmp_path / "carrier.png"
    Image.fromarray(img, "RGB").save(p)
    return str(p)


def test_capacity_matches_image_size(carrier):
    assert capacity_bytes(carrier) == (256 * 256 * 3 - 32) // 8


def test_embed_extract_round_trip(carrier, tmp_path):
    out = tmp_path / "stego.png"
    payload = b"hidden message \x00\x01\x02 with binary"
    embed_payload(payload, carrier, str(out), "seed-key")
    assert extract_payload(str(out), "seed-key") == payload


def test_embed_extract_empty_payload(carrier, tmp_path):
    out = tmp_path / "stego.png"
    embed_payload(b"", carrier, str(out), "k")
    assert extract_payload(str(out), "k") == b""


def test_larger_payload_round_trip(carrier, tmp_path):
    out = tmp_path / "stego.png"
    payload = bytes(range(256)) * 60          # ~15 KB, within capacity
    embed_payload(payload, carrier, str(out), "k")
    assert extract_payload(str(out), "k") == payload


def test_wrong_passphrase_does_not_recover(carrier, tmp_path):
    out = tmp_path / "stego.png"
    embed_payload(b"the real secret", carrier, str(out), "correct")
    try:
        recovered = extract_payload(str(out), "incorrect")
    except StegoError:
        return
    assert recovered != b"the real secret"


def test_crypto_stego_pipeline(carrier, tmp_path):
    out = tmp_path / "stego.png"
    secret = b"CLASSIFIED REPORT: coordinates 12.34, 56.78"
    pw = "demo-key"
    embed_payload(encrypt(secret, pw), carrier, str(out), pw)
    blob = extract_payload(str(out), pw)
    assert decrypt(blob, pw) == secret


def test_pipeline_wrong_key_fails_to_decrypt(carrier, tmp_path):
    out = tmp_path / "stego.png"
    pw = "demo-key"
    embed_payload(encrypt(b"secret", pw), carrier, str(out), pw)
    with pytest.raises((StegoError, DecryptionError)):
        blob = extract_payload(str(out), "wrong-key")
        decrypt(blob, "wrong-key")


def test_overflow_raises(carrier, tmp_path):
    out = tmp_path / "stego.png"
    too_big = b"x" * (capacity_bytes(carrier) + 1)
    with pytest.raises(StegoError):
        embed_payload(too_big, carrier, str(out), "k")


def test_psnr_is_high_after_embedding(carrier, tmp_path):
    out = tmp_path / "stego.png"
    embed_payload(b"a modest secret payload", carrier, str(out), "k")
    assert psnr(carrier, str(out)) > 50.0


def test_identical_images_have_infinite_psnr(carrier):
    assert psnr(carrier, carrier) == float("inf")


def test_chi_square_stays_low_after_randomized_embedding(carrier, tmp_path):
    out = tmp_path / "stego.png"
    embed_payload(b"small hidden note", carrier, str(out), "k")
    assert chi_square_detection(str(out)) < 0.5


def test_chi_square_returns_probability_in_range(carrier):
    p = chi_square_detection(carrier)
    assert 0.0 <= p <= 1.0
