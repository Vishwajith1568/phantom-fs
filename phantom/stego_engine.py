"""Steganographic engine (Phase 4) - randomized LSB.

Hides a byte payload inside the least-significant bits of a PNG carrier image.
Unlike naive sequential LSB, the bit positions are a secret permutation seeded
from a passphrase, so:

  * a detector doesn't know *where* the payload bits are, and
  * the changes are scattered across the whole image, which flattens the
    statistical fingerprint that catches sequential LSB (chi-square / RS).

Carriers must be lossless (PNG/BMP). JPEG re-compresses and would destroy the
LSB plane, so images are always saved as PNG.

Payload framing (before embedding):

    | length (4 bytes, big-endian) | payload bytes |

The 32-bit length header is embedded first (in permutation order), so the
extractor reads it, learns how many bits follow, and stops exactly there.

The permutation uses numpy's legacy ``RandomState`` (MT19937), whose stream is
frozen across numpy versions - essential so that data embedded today still
extracts after a numpy upgrade.
"""

from __future__ import annotations

import hashlib

import numpy as np
from PIL import Image

HEADER_BITS = 32          # 4-byte big-endian length prefix


class StegoError(Exception):
    """Raised on capacity overflow or a corrupt/mis-keyed carrier."""


def _to_bytes(passphrase) -> bytes:
    if isinstance(passphrase, str):
        return passphrase.encode("utf-8")
    return bytes(passphrase)


def _load_rgb(path) -> np.ndarray:
    """Load an image as a contiguous (H, W, 3) uint8 array."""
    with Image.open(path) as im:
        return np.ascontiguousarray(np.array(im.convert("RGB"), dtype=np.uint8))


def _permutation(passphrase, capacity_bits: int) -> np.ndarray:
    """Deterministic secret permutation of channel indices [0, capacity_bits)."""
    digest = hashlib.sha256(_to_bytes(passphrase)).digest()
    seed = np.frombuffer(digest, dtype=np.uint32)      # 8 x uint32 -> full entropy
    rng = np.random.RandomState(seed)                  # frozen MT19937 stream
    return rng.permutation(capacity_bits)


def capacity_bytes(carrier_path) -> int:
    """How many payload bytes a carrier can hold (after the 32-bit header)."""
    arr = _load_rgb(carrier_path)
    return max(0, (arr.size - HEADER_BITS) // 8)


def embed_payload(data: bytes, carrier_path, output_path, passphrase) -> None:
    """Embed ``data`` into ``carrier_path`` and write the stego image as PNG."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    data = bytes(data)

    arr = _load_rgb(carrier_path)
    flat = arr.reshape(-1)                     # view over channel values
    capacity_bits = flat.size

    framed = len(data).to_bytes(4, "big") + data
    nbits = len(framed) * 8
    if nbits > capacity_bits:
        raise StegoError(
            f"payload needs {nbits} bits but carrier holds only {capacity_bits}"
        )

    perm = _permutation(passphrase, capacity_bits)
    positions = perm[:nbits]
    bits = np.unpackbits(np.frombuffer(framed, dtype=np.uint8))  # MSB-first

    flat[positions] = (flat[positions] & 0xFE) | bits
    Image.fromarray(arr, mode="RGB").save(output_path, format="PNG")


def extract_payload(carrier_path, passphrase) -> bytes:
    """Extract and return the payload embedded by :func:`embed_payload`."""
    arr = _load_rgb(carrier_path)
    flat = arr.reshape(-1)
    capacity_bits = flat.size

    perm = _permutation(passphrase, capacity_bits)

    header_bits = (flat[perm[:HEADER_BITS]] & 1).astype(np.uint8)
    length = int.from_bytes(np.packbits(header_bits).tobytes(), "big")

    total_bits = (4 + length) * 8
    if length < 0 or total_bits > capacity_bits:
        raise StegoError(
            "no valid payload found (wrong passphrase or not a stego carrier)"
        )

    payload_bits = (flat[perm[:total_bits]] & 1).astype(np.uint8)
    framed = np.packbits(payload_bits).tobytes()
    return framed[4:4 + length]


def psnr(carrier_path, stego_path) -> float:
    """Peak signal-to-noise ratio (dB) between original and stego image.

    Higher = less visible distortion. > 40 dB is generally imperceptible.
    Returns ``inf`` if the images are identical.
    """
    a = _load_rgb(carrier_path).astype(np.float64)
    b = _load_rgb(stego_path).astype(np.float64)
    if a.shape != b.shape:
        raise StegoError("images differ in size")
    mse = np.mean((a - b) ** 2)
    if mse == 0:
        return float("inf")
    return 10.0 * np.log10((255.0 ** 2) / mse)


def chi_square_detection(image_path) -> float:
    """Westfeld-Pfitzmann chi-square attack -> probability of hidden data.

    Near 0.0 for a clean natural image; near 1.0 when the value-pair histogram
    has been equalized by heavy sequential LSB embedding. Randomized embedding
    of a modest payload keeps this low, which is the whole point.
    """
    from scipy.stats import chi2 as chi2dist

    arr = _load_rgb(image_path).reshape(-1)
    hist = np.bincount(arr, minlength=256).astype(np.float64)
    even = hist[0::2]                 # counts of values 2i
    odd = hist[1::2]                  # counts of values 2i+1
    expected = (even + odd) / 2.0
    mask = expected > 0
    if mask.sum() < 2:
        return 0.0
    obs = even[mask]
    exp = expected[mask]
    stat = float(np.sum((obs - exp) ** 2 / exp))
    dof = int(mask.sum() - 1)
    return float(1.0 - chi2dist.cdf(stat, dof))
