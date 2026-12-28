"""Tileable PBR surface imports. UV transforms apply together to corresponding data maps."""

import math, re
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops
from .tex import resize_linear
from .looks import CHANNELS, image_path
from .files import need

HINTS = {
    "rmaos": ("rmaos", "rmaosmap"),
    "orm": ("orm", "occlusionroughnessmetallic", "arm", "aorm", "occlusionroughnessmetalness"),
    "normal": (
        "n",
        "normal",
        "nor",
        "norm",
        "nrm",
        "normaldx",
        "nordx",
        "normalgl",
        "norgl",
        "normalmap",
        "法线",
    ),
    "metallic": ("metal", "metalness", "metallic", "metallicity", "metalmap", "金属度"),
    "roughness": ("roughness", "rough", "rgh", "粗糙度", "粗糙"),
    "ao": ("ao", "occ", "occlusion", "ambientocclusion", "环境遮蔽"),
    "specular": ("specular", "spec", "s", "高光"),
    "glow": ("glow", "emission", "emissive", "emit", "g", "发光"),
    "base": (
        "base",
        "basecolor",
        "color",
        "col",
        "diffuse",
        "diff",
        "albedo",
        "d",
        "底色",
        "颜色",
        "漫反射",
    ),
}


def identify(path):
    name = Path(path).stem.lower()
    words = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", name)
    words = [
        w
        for w in words
        if not re.fullmatch(r"(\d+k|1?024|2048|4096|8192|16bit|8bit|png|jpg|tex|srgb|linear)", w)
    ]
    for n in (3, 2, 1):
        if len(words) < n:
            continue
        tag = "".join(words[-n:])
        for role, names in HINTS.items():
            if tag in names:
                return role
    return ""


def classify(files):
    out = {}
    other = []
    for path in files:
        role = identify(path)
        if not role:
            other.append(path)
            continue
        need(role not in out, "Multiple files match this channel. Assign one manually: " + role)
        out[role] = image_path(str(path))
    if len(other) == 1 and "base" not in out:
        out["base"] = image_path(str(other.pop()))
    need(
        not other, "Assign channels for these files individually: " + ", ".join(Path(p).name for p in other)
    )
    need(not ("rmaos" in out and "orm" in out), "Choose either ORM or RMAOS")
    return out


def repeat(im, size, scale, angle, check):
    """Bilinear repeat sampling in normalized UV. No premultiplication of data channels."""
    w, h = size
    tw = max(2, min(im.width, round(w * scale)))
    th = max(2, min(im.height, round(h * scale)))
    im = resize_linear(im, (tw, th))
    if abs(scale - 1.0) < 1e-6 and abs(angle) < 1e-6:
        return resize_linear(im, size)
    a = math.radians(angle)
    cs = math.cos(a) / scale
    sn = math.sin(a) / scale
    src = np.asarray(im)
    result = Image.new("RGBA", size)
    x = (np.arange(w, dtype="f4")[None, :] + 0.5) / w - 0.5
    for top in range(0, h, 96):
        check()
        end = min(h, top + 96)
        y = (np.arange(top, end, dtype="f4")[:, None] + 0.5) / h - 0.5
        u = (x * cs + y * sn + 0.5) * tw - 0.5
        v = (-x * sn + y * cs + 0.5) * th - 0.5
        i = np.floor(u)
        j = np.floor(v)
        du = (u - i)[:, :, None]
        dv = (v - j)[:, :, None]
        i = i.astype("i4") % tw
        j = j.astype("i4") % th
        m = (i + 1) % tw
        n = (j + 1) % th
        px = (src[j, i] * (1 - du) + src[j, m] * du) * (1 - dv) + (
            src[n, i] * (1 - du) + src[n, m] * du
        ) * dv
        result.paste(Image.fromarray((px + 0.5).astype("u1")), (0, top))
    return result


def planar_normal(original, detail, st, check):
    # Whiteout blend: preserve the garment's large folds under an imported fabric normal.
    w, h = detail.size
    if original is None:
        original = Image.new("RGBA", (w, h), (128, 128, 255, 115))
    else:
        original = resize_linear(original, (w, h))
    out = Image.new("RGBA", (w, h))
    a = math.radians(st["texture_angle"])
    c = math.cos(a)
    s = math.sin(a)
    for y in range(0, h, 128):
        check()
        box = (0, y, w, min(h, y + 128))
        pixels = np.array(original.crop(box))
        v = pixels[:, :, :3].astype("f4") / 127.5 - 1
        tex = np.asarray(detail.crop(box), dtype="f4")[:, :, :3] / 127.5 - 1.0
        x = tex[:, :, 0]
        b = tex[:, :, 1] * (-1 if st.get("texture_gl", False) else 1)
        amount = st["texture_strength"]
        v[:, :, 0] += (x * c - b * s) * amount
        v[:, :, 1] += (b * c + x * s) * amount
        v[:, :, 2] *= np.clip(1.0 + (tex[:, :, 2] - 1.0) * amount, 0.05, 1.0)
        v *= 127.5 / np.maximum(0.01, np.linalg.norm(v, axis=2, keepdims=True))
        pixels[:, :, :3] = np.clip(v + 128, 0, 255)
        out.paste(Image.fromarray(pixels), (0, y))
    return out


def transfer(base, normal, packed, glow, st, check, read):
    data = st["texture"]
    strength = st["texture_strength"]
    size = base.size
    if strength <= 0:
        return base, normal, packed, glow, set()
    if st.get("tile_original"):

        def tile(im):
            return repeat(im, size, st["texture_scale"], st["texture_angle"], check)

        def blend(image):
            if image is None:
                return None
            im = resize_linear(image, size)
            transformed = tile(image)
            return Image.blend(im, transformed, strength)

        al = base.getchannel("A")
        base = blend(base)
        base.putalpha(al)
        if normal is not None:
            old = resize_linear(normal, size)
            rotated = tile(normal)
            if st["texture_angle"]:
                unit = Image.new("RGBA", size, (128, 128, 255, 115))
                mixed = planar_normal(
                    unit, rotated, {**st, "texture_strength": 1.0, "texture_gl": False}, check
                )
                mixed.putalpha(rotated.getchannel("A"))
                rotated = mixed
            normal = Image.blend(old, rotated, strength)
        return (
            base,
            normal,
            blend(packed),
            blend(glow),
            set(CHANNELS) if packed is not None and st["preset"] == "original" else set(),
        )
    if not data:
        return base, normal, packed, glow, set()

    def get(role):
        check()
        t = read(Path(data[role]))
        return repeat(t, size, st["texture_scale"], st["texture_angle"], check)

    if "base" in data:
        tile = get("base")
        alpha = tile.getchannel("A").point([round(i * strength) for i in range(256)])
        # Normalize broad original folds around the cloth's upper midtone.
        shade = base.convert("L")
        hist = np.asarray(shade.histogram(mask=base.getchannel("A")))
        cap = max(8, int(np.searchsorted(np.cumsum(hist), hist.sum() * 0.88)))
        curve = [round(255 * (0.58 + 0.42 * min(1, i / cap) ** 0.72)) for i in range(256)]
        shade = shade.point(curve)
        rgb = ImageChops.multiply(tile.convert("RGB"), Image.merge("RGB", (shade, shade, shade)))
        old = base
        base = Image.composite(rgb, old.convert("RGB"), alpha)
        base.putalpha(old.getchannel("A"))
    if "normal" in data:
        normal = planar_normal(normal, get("normal"), st, check)
    changed = set()
    if set(data) & {"orm", "rmaos", *CHANNELS}:
        if packed is None:
            from .paint import rough_data

            packed = rough_data(
                None,
                normal if normal is not None else Image.new("RGBA", size, (128, 128, 255, 115)),
                size,
                False,
                st,
                {},
            )
        else:
            packed = resize_linear(packed, size)
        bands = list(packed.split())
        if "rmaos" in data:
            bands = list(get("rmaos").split())
            changed.update(CHANNELS)
        elif "orm" in data:
            ao, r, m, _ = get("orm").split()
            bands[:3] = [r, m, ao]
            changed.update(CHANNELS[:3])
        for i, role in enumerate(CHANNELS):
            if role in data:
                bands[i] = get(role).convert("L")
                changed.add(role)
        packed = Image.blend(packed, Image.merge("RGBA", bands), strength)
    if "glow" in data:
        if glow is None:
            glow = Image.new("RGBA", size, (0, 0, 0, 255))
        glow = Image.blend(glow.resize(size), get("glow"), strength)
    return base, normal, packed, glow, changed
