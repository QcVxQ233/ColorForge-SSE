"""Base color conversion with original Skyrim alpha and mipmapped BC7."""

from functools import lru_cache
from collections import OrderedDict
import struct, math, io, os
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageOps
import numpy as np
import ispc_texcomp as tc
from .files import Problem, need, digest


def rgba(path):
    try:
        b = path.read_bytes()
        if b.startswith(b"DDS ") and b[84:88] == b"DX10":
            fmt = struct.unpack_from("<I", b, 128)[0]
            if fmt in (29, 72, 75, 78, 91, 99):
                b = b[:128] + struct.pack("<I", fmt - 1) + b[132:]
        im = Image.open(io.BytesIO(b))
        need(
            max(im.size) <= 16384 and im.width * im.height <= 67108864,
            "Source texture is too large: " + path.name,
        )
        if b.startswith(b"DDS ") and (
            b[84:88] in (b"ATI2", b"BC5U", b"BC5S") or (b[84:88] == b"DX10" and fmt in (83, 84))
        ):
            # BC5 stores only XY. Reconstruct the upper hemisphere for tangent-space normal maps.
            im = im.convert("RGBA")
            z = Image.new("L", im.size)
            for top in range(0, im.height, 128):
                data = (
                    np.asarray(im.crop((0, top, im.width, min(top + 128, im.height))), dtype="f4")[:, :, :2]
                    / 127.5
                    - 1
                )
                nz = np.sqrt(np.maximum(0.0, 1.0 - np.sum(data * data, axis=2)))
                z.paste(Image.fromarray(np.clip(nz * 127.5 + 128.0, 0, 255).astype("u1")), (0, top))
            x, y, _, a = im.split()
            return Image.merge("RGBA", (x, y, z, a))
        return im.convert("RGBA")
    except Exception as exc:
        raise Problem("Cannot read source texture " + path.name + ": " + str(exc)) from exc


def resize_linear(im, size):
    # Alpha holds independent data for PBR maps. Never pre-multiply it.
    if im.size == size:
        return im
    return Image.merge("RGBA", tuple(ch.resize(size, Image.Resampling.LANCZOS) for ch in im.split()))


def bc7(im, path, check, linear=False):
    w, h = im.size
    need(
        w >= 4 and h >= 4 and w & (w - 1) == 0 and h & (h - 1) == 0, "DDS dimensions must be powers of two"
    )
    n = max(w, h).bit_length()
    header = (
        struct.pack("<7I", 124, 0xA1007, h, w, w * h, 0, n)
        + bytes(44)
        + struct.pack("<II4s", 32, 4, b"DX10")
        + bytes(20)
        + struct.pack("<I", 0x401008)
        + bytes(16)
    )
    hdr = b"DDS " + header + struct.pack("<5I", 98 if linear else 99, 3, 0, 1, 0)
    has_alpha = im.getchannel("A").getextrema() != (255, 255)
    profile = "alpha_fast" if has_alpha else "fast"

    def chunk(row):
        # Independent 4×4 block rows permit concurrent CPU encoding without seams.
        check()
        data = surface.crop((0, row, surface.width, min(surface.height, row + band)))
        block = tc.RGBASurface(data.tobytes(), *data.size)
        return tc.compress_blocks_bc7(block, tc.BC7EncSettings.from_profile(profile))

    workers = max(1, min(8, (os.cpu_count() or 4) - 1))
    with path.open("wb") as f, ThreadPoolExecutor(max_workers=workers) as pool:
        f.write(hdr)
        while True:
            check()
            surface = (
                im if w >= 4 and h >= 4 else im.resize((max(w, 4), max(h, 4)), Image.Resampling.NEAREST)
            )
            band = max(4, min(128, (1048576 // surface.width // 4) * 4))
            rows = range(0, surface.height, band)
            nbytes = 0
            for block in pool.map(chunk, rows) if len(rows) > 1 else map(chunk, rows):
                check()
                nbytes += len(block)
                f.write(block)
            need(nbytes == max(w, 4) * max(h, 4), "BC7 encoding failed")
            if w == h == 1:
                break
            w = max(1, w // 2)
            h = max(1, h // 2)
            im = resize_linear(im, (w, h)) if linear else im.resize((w, h), Image.Resampling.LANCZOS)
    return n


def checkdds(b, linear=False):
    need(
        b[:4] == b"DDS "
        and b[84:88] == b"DX10"
        and struct.unpack_from("<I", b, 128)[0] == (98 if linear else 99),
        "Invalid DDS header or color space",
    )
    h, w = struct.unpack_from("<II", b, 12)
    n = struct.unpack_from("<I", b, 28)[0]
    need(
        4 <= max(h, w) <= 16384
        and n == max(h, w).bit_length()
        and len(b) == 148 + sum(max(4, w >> i) * max(4, h >> i) for i in range(n)),
        "Incomplete DDS mip data",
    )
    return w, h


def encode(x):
    return np.uint8(
        np.clip(
            np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(np.maximum(x, 0), 1 / 2.4) - 0.055) * 255
            + 0.5,
            0,
            255,
        )
    )


def apply_factor(im, fac):
    if all(x == 1 for x in fac):
        return im
    srgb = np.arange(256, dtype="f4") / 255.0
    lin = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    lut = [int(v) for f in fac[:3] for v in encode(lin * f)] + [
        min(255, round(i * fac[3])) for i in range(256)
    ]
    return im.point(lut)


def warp(im, size, flip, trans, wrap, niftrans):
    ox, oy, sx, sy, rad = trans
    ax, ay, bx, by = niftrans
    if np.allclose([ox, oy, sx, sy, rad, ax, ay, bx, by], [0, 0, 1, 1, 0, 0, 0, 1, 1]):
        if flip:
            im = ImageOps.flip(im)
        return im if im.size == size else im.resize(size, Image.Resampling.LANCZOS)
    need(abs(bx * by) > 1e-8, "Invalid NIF UV scale")

    def coord(x, n, mode):
        if mode == 33071:
            return np.clip(x, 0, n - 1)
        if mode == 33648:
            y = x % (n * 2)
            return np.where(y < n, y, n * 2 - y - 1)
        return x % n

    w, h = size
    xx = ((np.arange(w, dtype="f4")[None, :] + 0.5) / w - ax) / bx
    c = math.cos(rad)
    s = math.sin(rad)
    pix = np.asarray(im).astype("u1", copy=False)
    out = np.empty((h, w, 4), "u1")
    for start in range(0, h, 96):
        yy = ((np.arange(start, min(start + 96, h), dtype="f4")[:, None] + 0.5) / h - ay) / by
        if flip:
            yy = 1 - yy
        x = (ox + c * sx * xx - s * sy * yy) * im.width - 0.5
        y = (oy + s * sx * xx + c * sy * yy) * im.height - 0.5
        x0 = np.floor(x).astype("i4")
        y0 = np.floor(y).astype("i4")
        tx = (x - x0).astype("f4")[:, :, None]
        ty = (y - y0).astype("f4")[:, :, None]
        i = coord(x0, im.width, wrap[0])
        j = coord(x0 + 1, im.width, wrap[0])
        k = coord(y0, im.height, wrap[1])
        l = coord(y0 + 1, im.height, wrap[1])
        out[start : start + len(yy)] = np.clip(
            (pix[k, i] * (1 - tx) + pix[k, j] * tx) * (1 - ty)
            + (pix[l, i] * (1 - tx) + pix[l, j] * tx) * ty
            + 0.5,
            0,
            255,
        )
    return Image.fromarray(out)


def compose(
    mat, base, side, flip=False, alpha="original", trans=(0.0, 0.0, 1.0, 1.0), thumb=False, prepared=None
):
    src = mat.im() if prepared is None else prepared
    if thumb:
        size = (side, side)
    else:
        dims = src.size if src else base.size
        largest = max(dims)
        # Maximum resolution, never enlarge a low-resolution diffuse needlessly.
        target = min(side, 2 ** int(math.log2(max(largest, 4))))
        size = tuple(max(4, 2 ** round(math.log2(max(4, d * target / largest)))) for d in dims)
    if src is not None:
        im = warp(src, size, flip, mat.trans, mat.wrap, trans) if prepared is None else prepared.copy()
        im = apply_factor(im, mat.factor)
    else:
        # Factor-only material: retain folds from the original diffuse.
        shade = base.convert("L").resize(size, Image.Resampling.LANCZOS)
        hist = np.array(shade.histogram())
        hist[:3] = 0
        scale = np.searchsorted(hist.cumsum(), 0.90 * hist.sum()) if hist.sum() else 255
        rgb = encode(np.array(mat.factor[:3], dtype=float))
        chans = [
            shade.point([round(float(col) * min(1, x / max(1, scale))) for x in range(256)]) for col in rgb
        ]
        im = Image.merge("RGBA", (*chans, Image.new("L", size, round(255 * mat.factor[3]))))
    if alpha == "original" or (alpha == "auto" and mat.mode == "OPAQUE"):
        im.putalpha(base.getchannel("A").resize(size, Image.Resampling.LANCZOS))
    elif mat.mode == "OPAQUE":
        im.putalpha(255)
    return im


def pixels(im, shape):
    a = np.asarray(im)
    uv = shape.uv
    if not len(uv):
        return a.reshape(-1, 4)[:: max(a.size // 1200, 1)]
    d = np.array(shape.transform)
    uv = uv[:: max(1, len(uv) // 1800)] * d[2:] + d[:2]
    ii = np.floor((uv % 1) * im.size).astype(int)
    return a[ii[:, 1] % im.height, ii[:, 0] % im.width]


def comparison(a, b, shape):
    x = pixels(a, shape).astype("f4")
    y = pixels(b, shape).astype("f4")
    ok = (x[:, 3] > 10) | (y[:, 3] > 10)
    if ok.any():
        x = x[ok]
        y = y[ok]
    delta = np.abs(x[:, :3] - y[:, :3])
    error = delta.mean() * 0.70 + np.abs(x[:, :3].mean(axis=0) - y[:, :3].mean(axis=0)).mean() * 0.30
    return float(error + 0.18 * np.abs(x[:, 3] - y[:, 3]).mean())


class Textures:
    def __init__(self, assets, thumb_size=128, capacity=384):
        self.side = thumb_size
        self.assets = assets
        self.small = lru_cache(maxsize=capacity)(self._small)
        self.preview = lru_cache(maxsize=capacity)(self._preview)
        self.thumb_sources = OrderedDict()
        self.bakes = {}
        self.paths = {}
        self.info = {}

    def read(self, name):
        p = self.assets.texture(name)
        need(p, "Missing source base texture " + name)
        return rgba(p)

    def _small(self, name):
        return self.read(name).resize((self.side, self.side), Image.Resampling.LANCZOS)

    def clear_cache(self):
        self.small.cache_clear()
        self.preview.cache_clear()
        self.thumb_sources.clear()

    def _preview(self, mat, name, flip, alpha, trans):
        # Multiple variant factors can share a high-resolution image and UV warp.
        prepared = None
        if mat.image >= 0:
            key = (mat.doc, mat.image, flip, mat.trans, mat.wrap, trans)
            prepared = self.thumb_sources.pop(key, None)
            if prepared is None:
                prepared = warp(mat.im(), (self.side, self.side), flip, mat.trans, mat.wrap, trans)
            self.thumb_sources[key] = prepared
            if len(self.thumb_sources) > 36:
                self.thumb_sources.popitem(last=False)
        return compose(mat, self.small(name), self.side, flip, alpha, trans, True, prepared)

    def save(self, dest, rel, mat, orig, flip, side, alpha, trans, check):
        k = (mat.signature, orig.casefold(), flip, side, alpha, trans)
        if k in self.bakes:
            return self.bakes[k]
        check()
        base = self.read(orig)
        im = compose(mat, base, side, flip, alpha, trans)
        target = self.save_map(dest, rel, im, "base", check)
        self.bakes[k] = target
        return target

    def save_map(self, dest, rel, im, role, check):
        linear = role in ("normal", "rmaos", "mask", "environment", "height")
        h = digest((role + str(im.size)).encode() + im.tobytes())
        ident = (rel.casefold(), h)
        if ident in self.paths:
            return self.paths[ident]
        suffix = {"base": "d", "normal": "n", "glow": "g", "environment": "em"}.get(role, role)
        target = rel + "\\c_" + h[:18] + "_" + suffix + ".dds"
        out = dest / "textures" / target
        out.parent.mkdir(parents=True, exist_ok=True)
        mips = bc7(im, out, check, linear)
        checkdds(out.read_bytes(), linear)
        re = rgba(out)
        need(re.size == im.size, "DDS size verification failed")

        def error(channel):
            import PIL.ImageChops as ops

            hist = ops.difference(re.getchannel(channel), im.getchannel(channel)).histogram()
            return sum(i * n for i, n in enumerate(hist)) / (im.width * im.height)

        err = error("A")
        need(err < (13 if linear else 5), "Excessive error in the fourth DDS channel for " + target)
        errors = [round(error(ch), 3) for ch in "RGB"] + [round(err, 3)] if linear else None
        need(not errors or max(errors) < 17, "Excessive channel error in a data texture: " + target)
        self.info[target] = {
            "width": im.width,
            "height": im.height,
            "mips": mips,
            "alphaError": round(float(err), 3),
            "role": role,
            "dxgi": 98 if linear else 99,
            "channelMAE": errors,
            "sha256": digest(out.read_bytes()),
        }
        self.paths[ident] = target
        return target
