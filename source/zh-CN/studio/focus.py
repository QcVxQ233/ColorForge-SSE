"""Selection overlays for preview pixels. Source textures and lighting caches stay untouched."""

import numpy as np
from PIL import Image, ImageFilter

ORANGE = "#FF4B08"
GHOST_OPACITY = 0.42
# Keep both near-white and black outfits legible against either viewport background.
_GRAY = [round(80 + v * 0.39) for v in range(256)]
_ALPHA = [round(v * GHOST_OPACITY) for v in range(256)]


def widths(scale):
    """Keep the stroke near 2.4 displayed pixels as the canvas or zoom changes."""
    s = max(0.26, scale)
    return max(1, round(2.4 / s)), max(1, round(0.95 / s))


def _grow(mask, radius):
    """Binary dilation by rounded steps, limited to the selected bounding box."""
    a = np.asarray(mask)
    for j in range(radius):
        b = a.copy()
        np.maximum(b[1:], a[:-1], out=b[1:])
        np.maximum(b[:-1], a[1:], out=b[:-1])
        c = b if j % 3 else a
        result = b.copy()
        np.maximum(result[:, 1:], c[:, :-1], out=result[:, 1:])
        np.maximum(result[:, :-1], c[:, 1:], out=result[:, :-1])
        a = result
    return Image.fromarray(a)


def highlight(im, mask, scale=1.0, color=ORANGE):
    """Preserve all selected RGBA, including narrow strips. Draw outside the selection."""
    box = mask.getbbox()
    if box is None:
        return im
    w, h = im.size
    stroke, rim = widths(scale)
    pad = stroke + rim + 2
    x, y, r, b = box
    rect = max(0, x - pad), max(0, y - pad), min(w, r + pad), min(h, b + pad)
    cut = mask.crop(rect)
    hot = _grow(cut, stroke)
    edge = _grow(hot, rim)
    # Scale existing alpha so sheer and perforated pieces retain their transparency.
    gray = im.convert("L").point(_GRAY)
    ghost = Image.merge("RGBA", (gray, gray, gray, im.getchannel("A").point(_ALPHA)))
    aa = ImageFilter.GaussianBlur(0.55)
    ghost.paste((255, 255, 255, 250), rect, edge.filter(aa))
    ghost.paste(color, rect, hot.filter(aa))
    ghost.paste(im.crop(rect), rect, cut)
    return ghost


def contour(im, w, h, view, selection, color=ORANGE, scale=1.0):
    if not selection:
        return im
    idx = np.zeros(w * h, "u1")
    for uid, ix, _ in view:
        if uid in selection:
            idx[ix] = 255
    return highlight(im, Image.fromarray(idx.reshape(h, w)), scale, color)
