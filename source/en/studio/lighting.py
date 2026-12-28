"""Shared local preview for the UI, AI and the DDS proof sheet. No game hooks."""

from types import SimpleNamespace
import math
from collections import OrderedDict
import numpy as np
from PIL import Image
from .focus import contour
from .files import need, Cancelled
from .paint import rough_data, is_true
from .looks import preview_id
from .preview import visible, raster


def sample(im, at):
    xy = (at[:, 1:3] * np.array(im.size, dtype="f4")).astype("f4")
    x = np.floor(xy[:, 0]).astype("i4") % im.width
    y = np.floor(xy[:, 1]).astype("i4") % im.height
    return np.asarray(im)[y, x]


def norm(v):
    return v / np.maximum(0.00001, np.sqrt(np.sum(v * v, axis=-1, keepdims=True)))


def light(bundle, attrs, rotation=0.0, strength=1.0, mode="lit", dielectric=0.08):
    """Directional studio sources, GGX lobe, Schlick Fresnel and diffuse ambient occlusion."""
    base = sample(bundle["base"], attrs)
    if mode == "base":
        return base
    if mode == "normal" or mode == "rmaos" or mode == "glow":
        if mode in bundle:
            base[:, :3] = sample(bundle[mode], attrs)[:, :3]
        else:
            base[:, :3] = 0
        return base
    if attrs.shape[1] < 12:
        base[:, :3] = np.clip(base[:, :3] * attrs[:, 3:4], 0, 255)
        return base
    normal = sample(bundle["normal"], attrs)[:, :3].astype("f4") / 127.5 - 1
    geom = norm(attrs[:, 4:7])
    t = norm(attrs[:, 7:10])
    b = np.cross(geom, t) * np.sign(attrs[:, 10:11])
    N = norm(normal[:, 0:1] * t + normal[:, 1:2] * b + np.maximum(0.055, normal[:, 2:3]) * geom)
    nv = np.clip(N[:, 2:3], 0.02, 1)
    color = (base[:, :3].astype("f4") / 255.0) ** 2.2
    pack = sample(bundle["rmaos"], attrs).astype("f4") / 255.0
    rough = np.clip(pack[:, 0:1], 0.04, 1)
    metal = pack[:, 1:2]
    ao = attrs[:, 11:12] * (0.24 + 0.76 * pack[:, 2:3])
    spec = pack[:, 3:4]
    f0 = dielectric * spec * (1.0 - metal) + metal * color
    diffuse = (1.0 - metal) * (1.0 - f0) * color
    out = diffuse * (0.34 - 0.09 * N[:, 1:2])
    # Reflection of a broad overhead source and soft strip boxes on metal.
    reflection = 2 * nv * N - np.array([0, 0, 1], dtype="f4")
    ax = math.radians(rotation)
    c = math.cos(ax)
    s = math.sin(ax)
    rx = reflection[:, :1] * c + reflection[:, 1:2] * s
    ry = reflection[:, 1:2] * c - reflection[:, :1] * s
    blur = rough**2
    strip = np.exp(-(((rx + 0.63) / (0.15 + 0.56 * blur)) ** 2)) * np.exp(
        -(((ry + 0.12) / (0.8 + blur)) ** 4)
    )
    window = np.exp(
        -(((rx - 0.59) / (0.25 + 0.65 * blur)) ** 2) - ((ry + 0.36) / (0.50 + 0.46 * blur)) ** 2
    )
    env = 0.26 + 0.25 * (1.0 - ry) + (0.18 + strip * 1.38 + window * 1.12) * (1.0 - blur)
    envF = f0 + (np.maximum(1.0 - rough, f0) - f0) * (1.0 - nv) ** 5
    out += envF * (env * (1.0 - 0.28 * blur))
    # Finite angular width gives a stable offline highlight even at very low roughness.
    for (x, y, z), power, tint, spread in [
        ((-0.39, -0.62, 0.72), 2.31, (1.0, 0.975, 0.92), 0.25),
        ((0.76, -0.22, 0.34), 1.06, (0.80, 0.87, 1.0), 0.32),
        ((0.31, 0.67, 0.22), 0.40, (1.0, 0.93, 0.91), 0.40),
    ]:
        L = norm(np.array([x * c - y * s, y * c + x * s, z], dtype="f4"))
        H = norm(L + np.array([0, 0, 1], dtype="f4"))
        nl = np.clip(np.sum(N * L, axis=1, keepdims=True), 0, 1)
        nh = np.clip(np.sum(N * H, axis=1, keepdims=True), 0, 1)
        a2 = rough**4 + spread**2
        D = a2 / (np.pi * ((a2 - 1.0) * nh * nh + 1.0) ** 2)
        k = (rough + 1.0) ** 2 * 0.125
        G = 1.0 / ((nv * (1.0 - k) + k) * (nl * (1.0 - k) + k) * 4.0)
        F = f0 + (1.0 - f0) * float((1.0 - H[2]) ** 5)
        out += (diffuse / np.pi + D * G * F) * nl * power * np.array(tint, dtype="f4")
    out *= ao * strength
    if "glow" in bundle:
        out += (sample(bundle["glow"], attrs)[:, :3].astype("f4") / 255.0) ** 2.2 * 1.2
    # Soft shoulder only for intensities above a diffuse white.
    extra = np.maximum(out - 0.82, 0)
    out = np.minimum(out, 0.82) + 0.18 * (1.0 - np.exp(-extra / 0.18))
    base[:, :3] = np.clip(out ** (1.0 / 2.2) * 255 + 0.5, 0, 255)
    return base


def location(view, uid, w):
    selected = next(((ix, at) for u, ix, at in view if u == uid), None)
    if selected is None:
        return None
    ix, at = selected
    x = ix % w
    y = ix // w
    i = np.argmin((x - x.mean()) ** 2 + (y - y.mean()) ** 2)
    return tuple(round(float(v % 1), 5) for v in at[i, 1:3])


class Projection:
    def __init__(self, a, w=660, h=1024, only=None, sides=(0.12, math.pi + 0.12), size=512):
        self.a = a
        self.w = w
        self.h = h
        self.size = size
        self.views = []
        self.omitted = []
        self.parts = OrderedDict()
        self.visible = set()
        items, self.omitted = visible(a, SimpleNamespace(items=[]), only)
        if items:
            for angle in sides:
                a.check()
                view = raster(items, w, h, angle, a.check, True)
                self.views.append(view)
                self.visible.update(uid for uid, *_ in view)
        if not self.visible:
            self.views = []

    def locate(self, x, y, side=0):
        if not self.views or not 0 <= x < self.w or not 0 <= y < self.h:
            return None
        idx = int(y) * self.w + int(x)
        for uid, ix, at in self.views[side]:
            p = ix.searchsorted(idx)
            if p < len(ix) and ix[p] == idx:
                return uid, tuple(float(v % 1) for v in at[p, 1:3])
        return None

    def center(self, u, side=0):
        for view in self.views[side:] + self.views[:side]:
            pt = location(view, u, self.w)
            if pt is not None:
                return pt
        sh = self.a.slots[u].sh
        if len(sh.uv):
            uv = (sh.uv * sh.transform[2:] + sh.transform[:2]) % 1
            return tuple(map(float, uv[np.argmin(np.sum((uv - 0.5) ** 2, axis=1))]))
        return (0.5, 0.5)

    def draw(
        self, v, side=0, selected=(), rotation=0.0, strength=1.0, mode="lit", size=None, outline_scale=1.0
    ):
        a = self.a
        if not self.views:
            u = next(iter(selected), next(iter(a.slots)))
            return a.artist.surface(v, u, self.size)["base"]
        view = self.views[side]
        buf = np.zeros((self.w * self.h, 4), "u1")
        for u, ix, at in view:
            a.check()
            style, mat, flip = a.artist.details(v, u)
            k = (
                u,
                side,
                mode,
                rotation,
                strength,
                preview_id(style),
                mat.signature if mat else None,
                flip,
                v is None,
                a.cfg.pbr_mode,
                a.cfg.alpha,
                size,
            )
            pix = self.parts.pop(k, None)
            if pix is None:
                try:
                    bundle = a.artist.surface(v, u, size or self.size)
                    sh = a.slots[u].sh
                    spec = sh.gloss if sh.pbr and 0.0 < sh.gloss < 0.5 else 0.08
                    pix = light(bundle, at, rotation, strength, mode, spec)
                except Cancelled:
                    raise
                except Exception as e:
                    a.warn("Cannot preview " + a.slots[u].sh.name + ": " + str(e))
                    pix = np.full((len(ix), 4), [177, 151, 182, 255], dtype="u1")
            self.parts[k] = pix
            buf[ix] = pix
        while len(self.parts) > max(len(view) * 3, 90):
            self.parts.popitem(last=False)
        im = Image.fromarray(buf.reshape(self.h, self.w, 4))
        return contour(im, self.w, self.h, view, set(selected), scale=outline_scale) if selected else im

    def release(self):
        self.views.clear()
        self.parts.clear()
        self.a = None


def exported_bundle(a, patch, v, uid, read):
    t = a.slots[uid]
    tx = patch.material_paths.get((v.uid, uid), t.tx)

    def entry(n, linear=False):
        if not tx[n]:
            return None
        p = patch.dest / "textures" / tx[n]
        if not p.is_file():
            p = a.assets.texture(tx[n])
        return read(p, linear) if p else None

    base = entry(0)
    need(base, "Missing preview base texture: " + tx[0])
    normal = entry(1, True) or Image.new("RGBA", base.size, (128, 128, 255, 115))
    pbr = is_true(t.sh, a.cfg.pbr_mode)
    packed = rough_data(entry(2, True) if pbr else None, normal, base.size, pbr, {}, {})
    result = {"base": base, "normal": normal, "rmaos": packed}
    if (t.sh.shader == 2 or uid in patch.route.light) and (glow := entry(3)) is not None:
        result["glow"] = glow
    return result
