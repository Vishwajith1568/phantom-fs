#!/usr/bin/env python3
"""Phase 4 demo: encrypt -> hide in an image -> extract -> decrypt.

Run from the project root:  python scripts/demo_phase4.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phantom.crypto_module import encrypt, decrypt, DecryptionError
from phantom.stego_engine import (
    embed_payload, extract_payload, capacity_bytes, psnr,
    chi_square_detection, StegoError,
)

CARRIER = "carrier_pool/vacation.png"
STEGO = "carrier_pool/vacation_stego.png"
PW = "demo-key"
SECRET = b"CLASSIFIED: rendezvous at pier 39, 23:00"


def main():
    if not os.path.exists(CARRIER):
        print(f"Carrier {CARRIER} missing - run: python scripts/make_carrier.py")
        return 1

    print(f"==> Carrier: {CARRIER}")
    print(f"    capacity          : {capacity_bytes(CARRIER):,} bytes")
    print(f"    detection prob     : {chi_square_detection(CARRIER):.4f}  (clean)")

    print("==> Encrypt + hide the secret")
    embed_payload(encrypt(SECRET, PW), CARRIER, STEGO, PW)

    print(f"==> Stego image: {STEGO}")
    print(f"    PSNR vs original   : {psnr(CARRIER, STEGO):.2f} dB  (>40 = imperceptible)")
    print(f"    detection prob     : {chi_square_detection(STEGO):.4f}  (after embedding)")

    print("==> Recover with the right key")
    recovered = decrypt(extract_payload(STEGO, PW), PW)
    print(f"    recovered          : {recovered.decode(errors='replace')}")
    assert recovered == SECRET

    print("==> Try the wrong key")
    try:
        decrypt(extract_payload(STEGO, "wrong-key"), "wrong-key")
        print("    ERROR: recovered with wrong key!")
        return 1
    except (StegoError, DecryptionError) as e:
        print(f"    rejected           : {type(e).__name__}")

    print("\n===================================================")
    print(" PHASE 4 DEMO: PASS")
    print("===================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
