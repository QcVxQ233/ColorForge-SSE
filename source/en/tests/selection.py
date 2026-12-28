"""Run with python tests/selection.py. No mod or external textures needed."""

from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "deps")]

from PIL import Image
import numpy as np

from studio.focus import contour, widths, highlight


def checks():
    w, h = 200, 112
    arr = np.zeros((h, w, 4), dtype="u1")
    groups = np.zeros((h, w), dtype="u1")
    groups[12:100, 12:80] = 1
    groups[35:90, 100:101] = 2
    groups[10:60, 140:180] = 3
    groups[80:105, 130:180] = 4
    arr[groups == 1] = [255, 252, 246, 255]
    arr[groups == 2] = [255, 118, 0, 97]
    arr[groups == 3] = [32, 72, 241, 255]
    arr[groups == 4] = [12, 167, 60, 71]
    arr[20:30, 20:30, 3] = 0
    view = [
        (uid, np.flatnonzero(groups.ravel() == i), None)
        for i, uid in enumerate(("fabric", "wire", "blue", "sheer"), 1)
    ]
    src = Image.fromarray(arr)
    before = src.tobytes()
    for empty in [(), ("unavailable",)]:
        assert contour(src, w, h, view, empty).tobytes() == before
    for scale in (0.3, 0.54, 1.0, 2.0, 5.2):
        raw = contour(src, w, h, view, ("fabric", "wire"), scale=scale)
        out = np.asarray(raw)
        assert np.array_equal(out[(groups == 1) | (groups == 2)], arr[(groups == 1) | (groups == 2)])
        assert out[50, 101, 0] > 242 and out[50, 101, 1] < 120 and out[50, 101, 2] < 70
        assert out[11, 40, 0] > 242 and out[11, 40, 1] < 120 and out[11, 40, 2] < 70
        assert out[0, -1, 3] == 0
        assert out[38, 159, 3] == 107 and out[90, 157, 3] == 30
        assert np.all(out[groups >= 3, 0] == out[groups >= 3, 1]) and np.all(
            out[groups >= 3, 1] == out[groups >= 3, 2]
        )
        assert src.tobytes() == before
        assert contour(src, w, h, view, ("wire", "fabric"), scale=scale).tobytes() == raw.tobytes()
    # Overlay must not carry over to the next selection.
    other = np.asarray(contour(src, w, h, view, ("blue",)))
    assert other[51, 41, 3] == 107 and other[33, 165].tolist() == [32, 72, 241, 255]
    assert other[39, 100, 3] == 41
    all_parts = np.asarray(contour(src, w, h, view, tuple(uid for uid, *_ in view)))
    assert np.array_equal(all_parts[groups > 0], arr[groups > 0])
    assert np.array_equal(np.asarray(highlight(src, Image.new("L", src.size, 255))), arr)
    assert widths(0.4)[0] > widths(0.9)[0] > widths(3.2)[0]
    assert src.tobytes() == before
    print("PASS selection colors, thin/transparent shapes, 42% opacity, multi-select, widths, clean source")


if __name__ == "__main__":
    checks()
