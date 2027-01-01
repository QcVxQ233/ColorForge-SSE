"""Rebuild the original seamless swatches. Requires NumPy and Pillow only at authoring time."""
from pathlib import Path

import numpy as np
from PIL import Image

out = Path(__file__).resolve().parents[1] / "assets/textures/ColorForge/Live"
out.mkdir(exist_ok=True, parents=True)
y, x = (np.indices((256, 256)) + 0.5) / 256
tau = np.pi * 2


def swatch(name, relief, colors, gain):
    # Central differences wrap at tile boundaries. Encode tangent-space DirectX normals.
    dx = np.roll(relief, 1, 1) - np.roll(relief, -1, 1)
    dy = np.roll(relief, 1, 0) - np.roll(relief, -1, 0)
    n = np.stack([dx * gain, dy * gain, np.ones_like(dx)], axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    for suffix, array in [("", colors), ("_n", 0.5 + n * 0.5)]:
        Image.fromarray(np.rint(np.clip(array, 0, 1) * 255).astype("uint8")).save(
            out / f"{name}{suffix}.png", optimize=True
        )


def color(r, g, b):
    return np.array([r, g, b]) / 255


# Alternating raised yarns in a folded twill weave.
v = np.abs((x * 4 % 1) - 0.5)
thread = np.sin(tau * (y * 32 - v * 8))
weft = np.cos(tau * x * 64) * np.cos(tau * y * 64)
ridge = 0.5 + 0.32 * thread + 0.11 * weft
swatch("Twill", ridge, color(95, 109, 128) + ridge[..., None] * color(133, 132, 118), .42)

# Embossed overlapping diamond quilting with a narrow double seam.
u = np.sin(tau * 2 * (x + y))
v = np.sin(tau * 2 * (x - y))
seam = np.abs(u * v)
stitch = np.cos(tau * 24 * x) * np.exp(-90 * (seam - 0.18) ** 2)
relief = np.sqrt(seam) + 0.07 * stitch
swatch("Quilt", relief, color(66, 32, 42) + relief[..., None] * color(99, 52, 46), 1.05)

# A continuous wave of inlaid brass bands on indigo satin.
a = np.sin(tau * 2 * x)
b = np.sin(tau * 2 * y)
lines = np.minimum(np.abs(a - b * .63), np.abs(b - a * .63))
gold = np.clip(1.4 - lines * 16, 0, 1)
satin = np.sin(tau * 56 * (x - y))
swatch("Lattice", .52 * gold + .045 * satin,
       color(37, 54, 88) + gold[..., None] * color(174, 115, 22) + .03 * satin[..., None], .68)

# Long directional striations and fine cross-cuts, periodic at both edges.
r = np.random.default_rng(921)
streak = sum(np.sin(tau * (x * r.integers(1, 5) + y * i + r.random())) for i in range(9, 82))
steel = .52 + .021 * streak + .045 * np.sin(tau * x * 2)
swatch("Brushed", steel, color(74, 76, 80) + steel[..., None] * color(160, 166, 175), .52)
