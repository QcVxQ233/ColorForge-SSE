"""Layered UV printing. Patterns modify the selected material, never its cutout/opacity."""

import math, re
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageChops, ImageFilter
from .files import need
from .tex import rgba

KINDS = {
    "lotus": "Lotus",
    "star": "Star",
    "moon": "Moon",
    "snow": "Snow",
    "bloom": "Blossom",
    "butterfly": "Butterfly",
    "heart": "Heart",
    "sun": "Sun",
    "diamond": "Diamond",
    "dots": "Dots",
    "stripe": "Stripes",
    "check": "Checks",
    "image": "Image",
}
EFFECTS = {"ink": "Print", "foil": "Foil", "stitch": "Stitch", "glow": "Emission"}
LIMITS = {
    "x": (0, 1),
    "y": (0, 1),
    "size": (0.01, 2),
    "rotation": (-360, 360),
    "opacity": (0, 1),
    "aspect": (0.1, 5),
}
DEFAULT = {
    "x": 0.5,
    "y": 0.5,
    "size": 0.24,
    "rotation": 0.0,
    "opacity": 1.0,
    "aspect": 1.0,
    "tile": False,
    "effect": "ink",
    "enabled": True,
}


def validate(values, root=None):
    from .looks import image_path

    need(isinstance(values, list) and len(values) <= 32, "Each shape supports up to 32 pattern layers")
    result = []
    for row in values:
        need(isinstance(row, dict), "A pattern must be an object")
        layer = dict(row)
        bad = set(row) - set(DEFAULT) - {"kind", "image", "color"}
        need(not bad, "Unknown pattern setting " + ", ".join(sorted(bad)))
        kind = row.get("kind")
        need(isinstance(kind, str) and kind in KINDS, "Unsupported pattern " + str(kind))
        effect = row.get("effect", "ink")
        need(isinstance(effect, str) and effect in EFFECTS, "Unsupported pattern effect " + str(effect))
        if kind == "image":
            layer["image"] = image_path(row.get("image"), root)
        else:
            need("image" not in row, "Only custom images can use image")
        if "color" in row:
            c = row["color"]
            need(
                isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c),
                "Enter pattern colors as #RRGGBB",
            )
            layer["color"] = c.upper()
        for k, (lo, hi) in LIMITS.items():
            if k in row:
                x = row[k]
                need(
                    type(x) in (int, float) and math.isfinite(x) and lo <= x <= hi,
                    f"Pattern setting {k} must be in the range {lo} and {hi}",
                )
                layer[k] = float(x)
        for k in ("tile", "enabled"):
            if k in row:
                need(type(row[k]) is bool, k + " must be a boolean")
        result.append(layer)
    return result


def active(style):
    return (p for p in style.get("patterns", []) if p.get("enabled", True) and p.get("opacity", 1.0) > 0)


def uses(style, *effects):
    return any(p.get("effect", "ink") in effects for p in active(style))


@lru_cache(maxsize=32)
def symbol(kind, n=512):
    """Analytic ornament masks. All coordinates relative to the center."""
    n = int(n)
    s = max(192, min(3072, n * 3))
    pic = Image.new("L", (s, s), 0)
    draw = ImageDraw.Draw(pic)

    def point(x, y, a=0):
        c = math.cos(a)
        t = math.sin(a)
        return (round(s * (0.5 + x * c - y * t)), round(s * (0.5 + x * t + y * c)))

    def poly(ps, a=0, ink=255):
        draw.polygon([point(x, y, a) for x, y in ps], fill=ink)

    def line(ps, width=0.018, a=0, ink=255):
        draw.line([point(x, y, a) for x, y in ps], fill=ink, width=max(1, round(s * width)), joint="curve")

    def circle(x, y, r, ink=255, a=0):
        x, y = point(x, y, a)
        r = round(s * r)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=ink)

    def polar(r, ang):
        return r * math.sin(ang), -r * math.cos(ang)

    def beam(n, r, small, ang=0):
        return [polar(r if i % 2 == 0 else small, math.pi * i / n + ang) for i in range(2 * n)]

    def leaf(length, width, start):
        return [(width * math.sin(math.pi * i / 48), -start - length * i / 48) for i in range(49)] + [
            (-width * math.sin(math.pi * i / 48), -start - length * i / 48) for i in reversed(range(49))
        ]

    if kind == "lotus":
        for i in (-2, -1, 0, 1, 2):
            a = i * 0.67
            shift = 0.235

            def petal(l, w, b):
                return [
                    (x * math.cos(a) - y * math.sin(a), shift + y * math.cos(a) + x * math.sin(a))
                    for x, y in leaf(l, w, b)
                ]

            poly(petal(0.56 if i else 0.64, 0.091, 0.02))
            poly(petal(0.43 if i else 0.51, 0.061, 0.092), ink=0)
            poly(petal(0.28 if i else 0.32, 0.028, 0.115))
        line([(-0.375, 0.315), (-0.2, 0.333), (0, 0.396), (0.2, 0.333), (0.375, 0.315)], 0.018)
        circle(0, 0.291, 0.03)
    elif kind == "star":
        poly(beam(4, 0.36, 0.055, math.pi / 4))
        poly(beam(4, 0.472, 0.111))
        poly(beam(4, 0.23, 0.056), ink=0)
        for i in range(4):
            circle(0, -0.418, 0.028, a=i * math.pi / 2 + math.pi / 4)
    elif kind == "moon":
        circle(-0.053, 0.01, 0.421)
        circle(0.082, -0.11, 0.382, 0)
        poly([(x + 0.188, y - 0.082) for x, y in beam(4, 0.19, 0.047)])
        poly([(x - 0.075, y - 0.235) for x, y in beam(4, 0.08, 0.022)])
    elif kind == "snow":
        for i in range(6):
            a = i * math.pi / 3
            line([(0, 0), (0, -0.468)], 0.033, a)
            for y in (0.18, 0.309):
                line([(-0.1, -y - 0.09), (0, -y), (0.1, -y - 0.09)], 0.025, a)
            line([(0, -0.15), (0.075, -0.13), (0.13, -0.075)], 0.024, a)
            circle(0, -0.453, 0.025, a=a)
        circle(0, 0, 0.082)
        circle(0, 0, 0.046, 0)
    elif kind == "bloom":
        for i in range(5):
            a = i * math.pi * 0.4
            ps = [
                polar(0.31 + 0.125 * math.cos(j * math.pi / 48), 0.47 * math.sin(j * math.pi / 48))
                for j in range(97)
            ]
            ps = [(x, y + 0.051 * max(0.0, 1 - abs(x) * 23) if y < -0.35 else y) for x, y in ps]
            poly(ps, a)
            poly(leaf(0.24, 0.015, 0.078), a, 0)
            circle(0, -0.277, 0.026, 0, a)
        circle(0, 0, 0.101)
        circle(0, 0, 0.05, 0)
    elif kind == "butterfly":
        for flip in (1, -1):
            wing = [
                (0.025, -0.043),
                (0.18, -0.258),
                (0.36, -0.344),
                (0.452, -0.361),
                (0.43, -0.159),
                (0.361, -0.035),
                (0.218, 0.057),
                (0.342, 0.17),
                (0.287, 0.323),
                (0.165, 0.358),
                (0.062, 0.233),
                (0.02, 0.09),
            ]
            poly([(x * flip, y) for x, y in wing])
            for k in (1, 2):
                line(
                    [
                        (0.037 * flip, 0.027),
                        (0.203 * flip, -0.16 if k == 1 else 0.144),
                        (0.328 * flip, -0.24) if k == 1 else (0.221 * flip, 0.242),
                    ],
                    0.014,
                    ink=0,
                )
            circle(0.32 * flip, -0.118, 0.046, 0)
            circle(0.142 * flip, 0.212, 0.032, 0)
            line([(0, -0.046), (0.055 * flip, -0.158), (0.115 * flip, -0.191)], 0.012)
        poly(leaf(0.397, 0.03, -0.25))
    elif kind == "heart":
        poly(
            [
                (
                    math.sin(a) ** 3 * 0.44,
                    -0.026
                    * (13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))
                    - 0.035,
                )
                for a in np.linspace(0, 2 * math.pi, 200)
            ]
        )
    elif kind == "sun":
        for i in range(16):
            poly(leaf(0.226 if i % 2 == 0 else 0.15, 0.026, 0.24), i * math.pi / 8)
        circle(0, 0, 0.213)
        circle(0, 0, 0.175, 0)
        circle(0, 0, 0.125)
    elif kind == "diamond":
        line([(0, -0.5), (0.5, 0), (0, 0.5), (-0.5, 0), (0, -0.5)], 0.048)
        poly([(0, -0.11), (0.09, 0), (0, 0.11), (-0.09, 0)])
    elif kind == "dots":
        circle(0, 0, 0.185)
    elif kind == "stripe":
        for y in (-1.0, 0.0, 1.0):
            line([(-0.6, 0.6 + y), (0.6, -0.6 + y)], 0.235)
    elif kind == "check":
        draw.rectangle((0, 0, s // 2 - 1, s // 2 - 1), fill=255)
        draw.rectangle((s // 2, s // 2, s, s), fill=255)
    else:
        raise ValueError("Unknown built-in motif")
    return pic.resize((n, n), Image.Resampling.LANCZOS)


def layer_image(row, size, check=lambda: None):
    """UV axes are normalized, clockwise positive. Sampling uses premultiplied alpha."""
    st = {**DEFAULT, **row}
    w, h = size
    width = st["size"]
    height = width * st["aspect"]
    custom = st["kind"] == "image"
    if custom:
        icon = rgba(Path(st["image"]))
        height *= icon.height / icon.width
        icon.thumbnail(
            (max(8, round(width * w * 1.42)), max(8, round(height * h * 1.42))), Image.Resampling.LANCZOS
        )
    else:
        n = int(min(2048, max(64, 2 ** math.ceil(math.log2(max(width * w, height * h) * 1.25)))))
        icon = symbol(st["kind"], n)
    tint = st.get("color", None if custom else "#FFFFFF")
    if tint:
        alpha = icon.getchannel("A") if custom else icon
        tile = alpha
    else:
        tile = icon.convert("RGBa")
    tw, th = tile.size
    x, y = st["x"], st["y"]
    a = math.radians(st["rotation"])
    c = math.cos(a)
    s = math.sin(a)
    # Draw a rotated repeat unit once per UV tile. Integer step reuse avoids fractional gaps.
    sx, sy = tw / width, th / height
    A, B, D, E = c * sx / w, s * sx / h, -s * sy / w, c * sy / h
    C = tw * 0.5 - sx * (c * x + s * y)
    F = th * 0.5 - sy * (-s * x + c * y)

    def affine(canvas, offset=(0, 0)):
        return canvas.transform(
            size,
            Image.Transform.AFFINE,
            (A, B, C + offset[0], D, E, F + offset[1]),
            Image.Resampling.BICUBIC,
        )

    if st["tile"]:
        # Band processing bounds memory even for tiny repeat sizes on 8K textures.
        raw = np.asarray(tile)
        out = Image.new(tile.mode, size)
        px = np.arange(w, dtype="f4")[None, :] + 0.5
        for y0 in range(0, h, 96):
            check()
            end = min(y0 + 96, h)
            py = np.arange(y0, end, dtype="f4")[:, None] + 0.5
            u = (A * px + B * py + C - 0.5) % tw
            v = (D * px + E * py + F - 0.5) % th
            ui = u.astype("i4") % tw
            vi = v.astype("i4") % th
            du = u - np.floor(u)
            dv = v - np.floor(v)
            if raw.ndim > 2:
                du = du[:, :, None]
                dv = dv[:, :, None]
            uj = (ui + 1) % tw
            vj = (vi + 1) % th
            values = (raw[vi, ui] * (1 - du) + raw[vi, uj] * du) * (1 - dv) + (
                raw[vj, ui] * (1 - du) + raw[vj, uj] * du
            ) * dv
            band = Image.frombytes(
                tile.mode, (w, end - y0), np.clip(values + 0.5, 0, 255).astype("u1").tobytes()
            )
            out.paste(band, (0, y0))
    else:
        out = affine(tile)
    if tint:
        alpha = out
        color = Image.new("RGB", size, tint)
    else:
        out = out.convert("RGBA")
        color = out.convert("RGB")
        alpha = out.getchannel("A")
    if st["opacity"] != 1.0:
        alpha = alpha.point([round(k * st["opacity"]) for k in range(256)])
    return color, alpha


def stitched(normal, alpha, check):
    # A soft raised edge with a fine satin stitch through the interior.
    w, h = normal.size
    contour = alpha.filter(ImageFilter.GaussianBlur(max(0.65, min(w, h) / 970)))
    result = normal.copy()
    period = max(8, min(440, min(w, h) // 3))
    x = (np.arange(w, dtype="f4") + 0.5) * (math.pi * 2 * period / w)
    for top in range(0, h, 128):
        check()
        bottom = min(h, top + 128)
        rect = (0, top, w, bottom)
        m = np.asarray(contour.crop((0, max(0, top - 1), w, min(h, bottom + 1))), dtype="f4") / 255.0
        m = np.pad(m, ((int(top == 0), int(bottom == h)), (1, 1)), mode="edge")
        dy = m[2:, 1:-1] - m[:-2, 1:-1]
        dx = m[1:-1, 2:] - m[1:-1, :-2]
        wave = np.sin(
            x[None, :] + (np.arange(top, bottom, dtype="f4")[:, None] + 0.5) * (math.pi * 2 * period / h)
        )
        px = np.array(normal.crop(rect))
        v = px[:, :, :3].astype("f4") / 127.5 - 1
        v[:, :, 0] += (-dx * 0.98 + wave * 0.17) * m[1:-1, 1:-1]
        v[:, :, 1] += (dy * 0.98 - wave * 0.17) * m[1:-1, 1:-1]
        v *= 127.5 / np.maximum(0.05, np.linalg.norm(v, axis=2, keepdims=True))
        px[:, :, :3] = np.clip(v + 128, 0, 255)
        result.paste(Image.fromarray(px), (0, top))
    return result


def print_layers(result, style, mask, check, pbr):
    for layer in active(style):
        check()
        base = result["base"]
        size = base.size
        ink, alpha = layer_image(layer, size, check)
        if mask is not None:
            alpha = ImageChops.multiply(alpha, mask)
        effect = layer.get("effect", "ink")
        # Printing preserves the underlying diffuse alpha. Use slight lighting variation on the pigment.
        shade = base.convert("L").point([int(219 + i * 0.14) for i in range(256)])
        ink = ImageChops.multiply(ink, Image.merge("RGB", (shade, shade, shade)))
        comp = Image.composite(ink, base.convert("RGB"), alpha)
        comp.putalpha(base.getchannel("A"))
        result["base"] = comp
        if "glow" in result or effect == "glow":
            if "glow" not in result:
                result["glow"] = Image.new("RGBA", size, (0, 0, 0, 255))
            light = ink.convert("RGBA") if effect == "glow" else Image.new("RGBA", size, (0, 0, 0, 255))
            result["glow"] = Image.composite(light, result["glow"], alpha)
        if effect in ("foil", "stitch"):
            foil = effect == "foil"
            if "rmaos" in result:
                old = result["rmaos"]
                surface = Image.new("RGBA", size, (48, 249, 255, 211) if foil else (102, 7, 255, 177))
                bands = list(surface.split())
                bands[2] = old.getchannel("B")
                result["rmaos"] = Image.composite(Image.merge("RGBA", bands), old, alpha)
            if "normal" in result:
                n = result["normal"]
                if not foil:
                    n = Image.composite(stitched(n, alpha, check), n, alpha)
                if not pbr:
                    n = n.copy()
                    n.putalpha(
                        Image.composite(
                            Image.new("L", size, 220 if foil else 111), n.getchannel("A"), alpha
                        )
                    )
                result["normal"] = n
            if "environment" in result:
                result["environment"] = Image.composite(
                    Image.new("RGBA", size, (230, 230, 230, 255) if foil else (85, 85, 85, 255)),
                    result["environment"],
                    alpha,
                )
    return result
