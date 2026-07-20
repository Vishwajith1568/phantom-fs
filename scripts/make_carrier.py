#!/usr/bin/env python3
"""Generate a natural-ish PNG carrier image for the carrier pool.

Usage:  python scripts/make_carrier.py [output.png] [width] [height]
"""

import sys

import numpy as np
from PIL import Image


def make(path="carrier_pool/vacation.png", w=1280, h=720, seed=0):
    rng = np.random.RandomState(seed)
    xs = np.linspace(0, 255, w)
    ys = np.linspace(0, 255, h)
    gx = np.tile(xs, (h, 1))
    gy = np.tile(ys, (w, 1)).T
    img = np.stack([gx, gy, (gx + gy) / 2], axis=-1)
    img = np.clip(img + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
    Image.fromarray(img, "RGB").save(path, format="PNG")
    print(f"wrote {path}  ({w}x{h})")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "carrier_pool/vacation.png"
    w = int(sys.argv[2]) if len(sys.argv) > 2 else 1280
    h = int(sys.argv[3]) if len(sys.argv) > 3 else 720
    make(path, w, h)
