"""ColorForge 2 material baking. Base/glow are sRGB, normal and RMAOS are linear data."""

from collections import OrderedDict
from pathlib import Path
import math
import numpy as np
from PIL import Image, ImageOps, ImageChops
from .files import need
from .fabric import transfer
from .patterns import uses, active, print_layers
from .looks import expanded, style_id, preview_id, CHANNELS, parent_of
from .tex import rgba, resize_linear, compose


def rgb(s):
    return tuple(bytes.fromhex(s[1:]))


def output_size(size, limit):
    scale = min(1.0, limit / max(size))
    return tuple(max(4, 2 ** int(math.log2(max(4, z * scale)))) for z in size)


def work_size(base, style, limit, aux, normal=None, packed=None, glow=None):
    """A replacement atlas can be larger than the original. Keep its detail up to the requested limit."""
    w, h = base.size
    choices = [max(im.size) for im in [base, normal, packed, glow, *aux.values()] if im is not None]
    paths = list(style.get("texture", {}).values()) + [
        p["image"] for p in style.get("patterns", []) if p.get("enabled", True) and p.get("kind") == "image"
    ]
    for f in paths:
        if max(choices) >= limit:
            break
        try:
            with Image.open(f) as imported:
                choices.append(max(imported.size))
        except OSError:
            pass
    if any(p.get("enabled", True) for p in style.get("patterns", [])):
        choices.append(512)
    scale = min(limit, max(choices)) / max(w, h)
    return output_size((round(w * scale), round(h * scale)), limit)


def gray(x):
    return x.convert("L")


def mkw(s, v):
    return Image.new("L", s, int(np.clip(float(v) * 255 + 0.5, 0, 255)))


def marker(s):
    return (
        s.get("tile_original", False)
        or bool(set(s.get("texture", {})) - {"base", "glow"})
        or uses(s, "stitch", "foil")
        or any(
            k in s
            for k in (
                "roughness",
                "metallic",
                "specular",
                "specular_color",
                "ao",
                "grain",
                "reflection",
                "normal_strength",
                "invert_y",
            )
        )
        or s.get("preset", "original") != "original"
        or bool(set(s.get("maps", {})) - {"base", "mask", "glow"})
    )


def glowing(s):
    return (
        "glow" in s.get("texture", {})
        or uses(s, "glow")
        or "glow" in s.get("maps", {})
        or s.get("emission", 0) > 0
        or "glow_color" in s
    )


def recolor(im, st):
    """Reconstruct structure even from dark dyes. Preserve the source transparency byte-for-byte."""
    if not st.get("color") or st["strength"] <= 0:
        return im
    shade = gray(im)
    alpha = im.getchannel("A")
    hist = np.array(shade.histogram(mask=alpha))
    if not hist.sum():
        hist = np.array(shade.histogram())
    if hist[3:].sum() > hist.sum() * 0.015:
        hist[:3] = 0
    cut = max(1, int(np.searchsorted(hist.cumsum(), hist.sum() * 0.88)))
    # Dark pigments may have a narrow histogram. Lift the fabric without crushing folds.
    x = (np.arange(256, dtype=float) + max(3.0, cut * 0.10)) / (cut + max(3.0, cut * 0.10))
    detail = st.get("detail", 0.88)
    y = np.clip(x, 0, 1) ** 0.88 * detail + (1 - detail)
    shine = np.clip(x - 1, 0, 1) * 0.28 * detail
    channels = []
    for val in rgb(st["color"]):
        curve = np.clip(val * y + (255 - val) * shine, 0, 255)
        channels.append(shade.point(np.rint(curve).astype(int).tolist()))
    result = Image.merge("RGBA", (*channels, alpha))
    return result if st["strength"] >= 1 else Image.blend(im, result, st["strength"])


def scale_lum(ch, gain, offset=0):
    if abs(gain - 1) < 1e-6 and not offset:
        return ch
    return ch.point([int(max(0, min(255, v * gain + offset + 0.5))) for v in range(256)])


def rough_data(source, normal, size, pbr, st, aux):
    if source is not None and pbr:
        r, m, o, s = resize_linear(source, size).split()
    else:
        a = normal.getchannel("A")
        if a.size != size:
            a = a.resize(size)
        r = a.point([round(215 - 0.47 * x) for x in range(256)])
        m = mkw(size, 0)
        o = mkw(size, 1)
        s = mkw(size, 0.54)
    raw = [r, m, o, s]
    for i, k in enumerate(CHANNELS):
        if k in aux:
            raw[i] = gray(aux[k]).resize(size, Image.Resampling.LANCZOS)
    return Image.merge("RGBA", raw)


def material_data(packed, st, override):
    """CS uses R roughness G metal B AO A dielectric specular level."""
    r, m, o, s = packed.split()
    if st["roughness"] is not None and "roughness" not in override:
        target = st["roughness"] * 255
        mean = np.average(np.arange(256), weights=r.histogram())
        # Retain relief variation in the original roughness map.
        r = scale_lum(r, 0.16 * st["detail"], target - 0.16 * st["detail"] * mean)
    if st["metallic"] is not None and "metallic" not in override:
        m = mkw(m.size, st["metallic"])
    if st["ao"] != 1:
        o = scale_lum(o, st["ao"], 255 * (1 - st["ao"]))
    spec = st["specular"]
    refl = st["reflection"]
    if st["preset"] != "original" and "specular" not in override:
        s = mkw(s.size, 0.55)
    s = scale_lum(s, spec * refl)
    if spec != 1 or refl != 1:
        # On a metal shader F0 is the base color. Change the lobe as well as the scalar alpha.
        d = spec * refl
        dark = 1.0 - min(1.0, d)
        adjust = scale_lum(r, 1.0 - 0.32 * max(0, min(d - 1.0, 1.0)), dark * 105.0 - max(0, d - 1) * 8.0)
        r = Image.composite(adjust, r, m)
    return Image.merge("RGBA", (r, m, o, s))


def metal_tint(diff, packed, st):
    color = rgb(st["specular_color"])
    gain = st["reflection"] * st["specular"]
    if color == (255, 255, 255) and abs(gain - 1) < 1e-5:
        return diff
    # Keep a little of the pigment in deep shadows. Reflectance tint is baked only where metallic > 0.
    weight = packed.getchannel("G")
    channels = []
    for src, val in zip(diff.split()[:3], color):
        factor = (0.20 + 0.80 * val / 255.0) * (max(0.035, gain) ** 0.32)
        channels.append(scale_lum(src, factor))
    tinted = Image.merge("RGBA", (*channels, diff.getchannel("A")))
    return Image.composite(tinted, diff, weight)


def modify_normal(normal, st, check, vanilla_mask=None):
    w, h = normal.size
    preset = st["preset"]
    amount = st["grain"]
    scale = st["normal_strength"]
    if not amount and abs(scale - 1.0) < 1e-6 and not st["invert_y"]:
        if vanilla_mask is None:
            return normal
        normal = normal.copy()
        normal.putalpha(vanilla_mask)
        return normal
    result = Image.new("RGBA", (w, h))
    # Periodic micro normals. Patterns use UV coordinates, hence no seams at tile edges.
    period = max(1, min(min(w, h) // 3, round(126 / st["texture_scale"])))
    theta = math.radians(st["texture_angle"])
    cs = math.cos(theta)
    sn = math.sin(theta)
    x0 = (np.arange(w, dtype="f4")[None, :] + 0.5) * (2 * np.pi * period / w)
    for y0 in range(0, h, 96):
        check()
        end = min(h, y0 + 96)
        y0uv = (np.arange(y0, end, dtype="f4")[:, None] + 0.5) * (2 * np.pi * period / h)
        x, y = (x0 * cs + y0uv * sn, y0uv * cs - x0 * sn) if theta else (x0, y0uv)
        pix = np.array(normal.crop((0, y0, w, end)))
        p = pix[:, :, :3].astype("f4") * (2.0 / 255.0) - 1.0
        nx = p[:, :, 0] * scale
        ny = p[:, :, 1] * scale * (-1 if st["invert_y"] else 1)
        nz = np.maximum(0.08, p[:, :, 2])
        if amount > 0:
            if preset in ("linen", "cotton"):
                over = np.sin(x) * np.sin(y)
                nx += amount * 0.35 * np.cos(x) * (0.55 + over * 0.43)
                ny += amount * 0.35 * np.cos(y) * (0.55 - over * 0.43)
            elif preset in ("leather", "patent", "velvet"):
                noise = np.sin(x * 1.0 + np.sin(2 * y)) + np.cos(y * 2.0 + np.cos(x))
                nx += amount * 0.15 * np.cos(x * 2 + y + noise)
                ny += amount * 0.15 * np.sin(x + 2 * y + noise)
            elif preset == "silk":
                nx += amount * 0.04 * np.sin(x + y)
                ny += amount * 0.33 * np.sin(y * 2 + np.sin(x) * 0.48)
            else:
                nx += amount * 0.12 * np.sin(x + y)
                ny += amount * 0.24 * np.cos(y * 2 + np.sin(x))
        norm = 127.5 / np.sqrt(nx * nx + ny * ny + nz * nz)
        for i, u in enumerate((nx, ny, nz)):
            pix[:, :, i] = np.clip(u * norm + 128, 0, 255)
        result.paste(Image.fromarray(pix), (0, y0))
    if vanilla_mask is not None:
        result.putalpha(vanilla_mask)
    return result


def edit_bundle(
    base,
    normal,
    rmaos,
    glow,
    style,
    check=lambda: None,
    pbr=True,
    aux=None,
    render=False,
    do_surface=True,
    enable_glow=False,
    reader=rgba,
    environment=None,
):
    """Process a single atlas. External maps win over derived data. Masks affect every edited channel."""
    st = expanded(style)
    size = base.size
    aux = aux or {}
    oldbase = base
    srcnormal, srcrmaos, srcglow = normal, rmaos, glow
    base, normal, rmaos, glow, texture_roles = transfer(base, normal, rmaos, glow, st, check, reader)
    mask = aux.get("mask")
    if mask is not None:
        mask = mask.convert("L").resize(size, Image.Resampling.LANCZOS)

    def merge(new, old):
        if mask is None:
            return new
        if new is old:
            return new
        return Image.composite(new, old, mask)

    if "base" in aux:
        base = aux["base"].resize(size, Image.Resampling.LANCZOS)
        base.putalpha(oldbase.getchannel("A"))
    base = recolor(base, st)
    check()
    result = {}
    if do_surface:
        if normal is None:
            normal = Image.new("RGBA", size, (128, 128, 255, 115))
        else:
            normal = resize_linear(normal, size)
        oldnormal = (
            resize_linear(srcnormal, size)
            if srcnormal is not None
            else Image.new("RGBA", size, (128, 128, 255, 115))
        )
        if "normal" in aux:
            normal = resize_linear(aux["normal"], size)
        original = rough_data(srcrmaos, oldnormal, size, srcrmaos is not None, st, {})
        if st.get("tile_original") or texture_roles or set(aux) & {"rmaos", *CHANNELS}:
            rough = rough_data(
                aux.get("rmaos", rmaos), normal, size, "rmaos" in aux or rmaos is not None, st, aux
            )
        else:
            rough = original
        pack = material_data(
            rough,
            st,
            set(aux) | (texture_roles - set(style)) | (set(CHANNELS) if "rmaos" in aux else set()),
        )
        if pbr or marker(style):
            base = metal_tint(base, pack, st)
        check()
        if pbr or render:
            result["rmaos"] = merge(pack, original)
        gloss = None
        if not pbr and marker(style):
            # Conventional Skyrim objects use normal alpha for the specular mask.
            if environment is not None:
                environment = resize_linear(environment, size)
            if marker({k: v for k, v in style.items() if k != "patterns"}):
                r, m, o, s = pack.split()
                gloss = ImageChops.multiply(ImageOps.invert(r), ImageChops.lighter(s, m))
                gloss = scale_lum(gloss, max(0.0, min(2.0, st["specular"] * st["reflection"])))
                if environment is not None:
                    edited = Image.merge("RGBA", (gloss, gloss, gloss, environment.getchannel("A")))
                    result["environment"] = merge(edited, environment)
            elif environment is not None:
                result["environment"] = environment
        result["normal"] = merge(modify_normal(normal, st, check, gloss), oldnormal)
    result["base"] = merge(base, oldbase)
    if enable_glow or glow is not None:
        initial = (
            srcglow.resize(size, Image.Resampling.LANCZOS)
            if srcglow is not None
            else Image.new("RGBA", size, (0, 0, 0, 255))
        )
        g = aux.get("glow", glow)
        if g is not None:
            g = g.resize(size, Image.Resampling.LANCZOS)
        elif style.get("emission", 0) > 0 or "glow_color" in style:
            g = result["base"]
        else:
            g = initial
        channels = [
            scale_lum(ch, st["emission"] * val / 255)
            for ch, val in zip(g.split()[:3], rgb(st["glow_color"]))
        ]
        result["glow"] = merge(Image.merge("RGBA", (*channels, g.getchannel("A"))), initial)
    return print_layers(result, style, mask, check, pbr)


def is_true(sh, mode):
    return sh.pbr or mode == "convert" and sh.can_convert


def target_info(t, mode):
    if t.sh.linked_pbr:
        return "True PBR config"
    if t.sh.pbr:
        return "True PBR"
    if is_true(t.sh, mode):
        return "True PBR"
    return "Standard material"


class Artist:
    """Bounded CPU caches, separate from full-resolution exports."""

    def __init__(self, a):
        self.a = a
        self.images = OrderedDict()
        self.preview_cache = OrderedDict()
        self.generated = {}

    def clear(self):
        self.images.clear()
        self.preview_cache.clear()
        self.generated.clear()

    def read(self, path, size=None, linear=False):
        if path is None:
            return None
        if size is None:
            return rgba(path)
        stat = path.stat()
        k = (str(path), size, linear, stat.st_size, stat.st_mtime_ns)
        val = self.images.pop(k, None)
        if val is None:
            im = rgba(path)
            val = resize_linear(im, size) if linear else im.resize(size, Image.Resampling.LANCZOS)
        self.images[k] = val
        while len(self.images) > 68:
            self.images.popitem(last=False)
        return val

    def details(self, v, uid):
        a = self.a
        style = v.design["styles"][uid] if v is not None and v.design is not None else {}
        parent = parent_of(a, v)
        mat = a.material(parent, uid) if parent else None
        flip = a.choice(parent, uid).flip if mat else False
        return style, mat, flip

    def surface(self, v, uid, side, tx=None, sh=None, *, bake=False, force_glow=False):
        a = self.a
        t = a.slots[uid]
        sh = sh or t.sh
        tx = tx or t.tx
        style, mat, flip = self.details(v, uid)
        pbr = is_true(sh, a.cfg.pbr_mode) if v is not None else sh.pbr
        converting = pbr and not sh.pbr
        # On a native glow shader, zero emission is an edit too. Ink and foil
        # cover the existing glow, just as they do in the live preview.
        edit_glow = (
            force_glow
            or glowing(style)
            or (
                sh.shader == 2 and ("emission" in style or style.get("tile_original") or any(active(style)))
            )
        )
        glowed = sh.shader == 2 or edit_glow
        k = (
            tuple(tx),
            sh.shader,
            sh.pbr,
            pbr,
            glowed,
            preview_id(style) if not bake else None,
            a.cfg.alpha,
            mat.signature if mat else "",
            flip,
            sh.transform,
            side,
        )
        if not bake and k in self.preview_cache:
            self.preview_cache.move_to_end(k)
            return self.preview_cache[k]
        base_path = a.assets.texture(tx[0])
        need(base_path, "Missing base color: " + tx[0])
        size = None if bake else (side, side)
        base = self.read(base_path, size)
        if mat:
            if not bake:
                base = compose(mat, base, side, flip, a.cfg.alpha, sh.transform, True)
            else:
                base = compose(mat, base, side, flip, a.cfg.alpha, sh.transform)
        a.check()
        aux = {}
        for role, p in style.get("maps", {}).items():
            aux[role] = self.read(Path(p), None if bake else size, role not in ("base", "glow"))

        def read_tx(ix, needed=True):
            if not needed or not tx[ix]:
                return None
            p = a.assets.texture(tx[ix])
            if not p:
                a.warn("Cannot read linked texture " + tx[ix] + ". Using neutral preview values.")
                return None
            return self.read(p, None if bake else size, ix != 3)

        edit = marker(style) or converting or (pbr and not tx[2])
        full = edit or not bake
        normal = read_tx(1, full)
        packed = read_tx(2, full and sh.pbr)
        environment = read_tx(2, bake and not pbr and sh.shader == 1 and edit)
        glow = read_tx(3, glowed and (not bake or edit_glow))
        if bake:
            size = work_size(base, style, side, aux, normal, packed, glow)
            if base.size != size:
                base = base.resize(size, Image.Resampling.LANCZOS)
        bundle = edit_bundle(
            base,
            normal,
            packed,
            glow,
            style,
            a.check,
            pbr,
            aux,
            not bake,
            full,
            glowed and (not bake or edit_glow),
            lambda path: self.read(path, None if bake else size, True),
            environment,
        )
        if bake:
            if not edit:
                for role in ("normal", "rmaos", "environment"):
                    bundle.pop(role, None)
            if not edit_glow:
                bundle.pop("glow", None)
            if not sh.shader == 1 or not tx[2] or pbr:
                bundle.pop("environment", None)
            if sh.flags1 & 0x1000 and "normal" in bundle:
                bundle.pop("normal")
                a.warn("Keeping original model-space normals and skipping tangent edits for " + sh.name)
        else:
            self.preview_cache[k] = bundle
            while len(self.preview_cache) > 48:
                self.preview_cache.popitem(last=False)
        return bundle

    def bake(self, dest, rel, v, uid, tx, sh, force_glow=False):
        a = self.a
        mode = a.cfg.pbr_mode
        style, mat, flip = self.details(v, uid)
        k = (
            tuple(tx),
            sh.shader,
            sh.pbr,
            sh.can_convert,
            sh.transform,
            style_id(style),
            mat.signature if mat else "",
            flip,
            mode,
            force_glow,
        )
        if k in self.generated:
            return self.generated[k]
        bundle = self.surface(v, uid, a.cfg.resolution, tx, sh, bake=True, force_glow=force_glow)
        paths = list(tx)
        if mode == "convert" and not sh.pbr and sh.can_convert:
            # Only supported conventional features become standard True PBR.
            paths[2] = ""
            paths[4] = ""
            paths[5] = ""
            paths[6] = ""
            paths[7] = ""
            if sh.shader != 2:
                paths[3] = ""
        if not is_true(sh, mode) and marker(style):
            a.warn(
                "Standard materials approximate highlights with normal map alpha. Enable True PBR conversion for metallic and separate roughness channels."
            )
        if is_true(sh, mode):
            rel = "PBR\\" + rel
        for role, idx in [("base", 0), ("normal", 1), ("rmaos", 2), ("glow", 3), ("environment", 2)]:
            if role in bundle:
                paths[idx] = a.tex.save_map(dest, rel, bundle[role], role, a.check)
        self.generated[k] = tuple(paths)
        return tuple(paths)
