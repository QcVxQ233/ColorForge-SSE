"""Software rasterizer for outfit verification; only uses actual apparel shape data, no character bodies."""

from pathlib import Path
from functools import lru_cache
import struct, math, os
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from .nif import blocks, h, u
from .files import need
from .tex import rgba


def tris(d):
    s = 20 + u(d, 4)
    chunks = []
    for _ in range(u(d)):
        nv, nt, nb, ns, nw = struct.unpack_from("<5H", d, s)
        s += 10 + nb * 2
        need(not ns, "Triangle strips are not supported in the preview")
        s += 1 + (nv * 2 if d[s] else 0)
        s += 1 + (nv * nw * 4 if d[s] else 0)
        s += 1 + (nt * 6 if d[s] else 0)
        s += 1 + (nv * nw if d[s] else 0)
        s += 10
        chunks.append(np.frombuffer(d, dtype="<u2", count=3 * nt, offset=s).reshape(-1, 3))
        s += nt * 6
    return np.concatenate(chunks) if chunks else np.empty((0, 3), "i4")


def geometry(bb, block, shape):
    off = u(block, 4) * 4
    sk = u(block, 88 + off)
    p = shape.verts
    if sk < len(bb) and bb[sk][0] in ("BSDismemberSkinInstance", "NiSkinInstance"):
        data = bb[sk][1]
        raw = bb[u(data)][1]
        x = np.frombuffer(raw, "<f4", 13)
        if abs(x[12]) > 1e-9:
            p = ((p - x[9:12]) @ x[:9].reshape(3, 3)) / x[12]
        faces = tris(bb[u(data, 4)][1])
    else:
        x = np.frombuffer(block, "<f4", 13, offset=16 + off)
        p = (p @ x[3:12].reshape(3, 3).T) * x[12] + x[:3]
        stride = (block[100 + off] & 15) * 4
        faces = np.frombuffer(
            block, "<u2", count=h(block, 108 + off) * 3, offset=116 + off + len(p) * stride
        ).reshape(-1, 3)
    return p, faces.astype("i4")


def visible(a, patch, only=None):
    cache = {}
    items = []
    worn = set()
    # Mutually exclusive alternatives are shown in the first compatible combination.
    selected = {e["source"] for e in patch.items}
    omitted = []
    for f in a.families:
        if only is not None and not set(f.slots).intersection(only):
            continue
        if only is None and (f.id in a.exclude or (selected and f"{f.base.fid:08X}" not in selected)):
            continue
        slot = int.from_bytes(f.base.slot, "little")
        if only is None and slot and any((slot & t) for t in worn):
            omitted.append(f.label)
            continue
        worn.add(slot)
        for uid in f.slots:
            if only is not None and uid not in only:
                continue
            t = a.slots[uid]
            if only is None and t.alternate_body:
                continue
            sh = t.sh
            if sh.protected or not len(sh.verts) or re_excluded(sh):
                continue
            if t.path not in cache:
                bb, _ = blocks(a.assets.model(t.path).read_bytes())
                entries = [
                    b
                    for k, b in bb
                    if k in ("BSTriShape", "BSDynamicTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape")
                ]
                cache[t.path] = (bb, entries)
            bb, entries = cache[t.path]
            try:
                pos, faces = geometry(bb, entries[sh.index], sh)
            except Exception as exc:
                a.warn("Preview skipped " + sh.name + " because " + str(exc))
                continue
            if not len(faces) or faces.max() >= len(pos) or not np.isfinite(pos).all():
                continue
            uv = sh.uv.copy() if len(sh.uv) == len(pos) else np.full((len(pos), 2), 0.5, dtype="f4")
            uv = uv * sh.transform[2:] + sh.transform[:2]
            items.append((uid, pos, uv, faces))
    return items, omitted


def re_excluded(sh):
    nm = sh.name.lower()
    return (
        "virtual" in nm
        or "collider" in nm
        or "collision" in nm
        or "invisible" in nm
        or nm.startswith(("3ba", "bodyref", "cbbe", "bhunp"))
    )


def raster(items, w, h, angle, check, detail=False):
    entries = []
    xx = []
    offset = 0
    sn = math.sin(angle)
    cs = math.cos(angle)
    for k, (uid, v, uv, faces) in enumerate(items):
        check()
        x = -v[:, 0] * cs + v[:, 1] * sn
        z = v[:, 1] * cs + v[:, 0] * sn
        y = -v[:, 2] * 0.997 + z * 0.069
        depth = z * 0.997 + 0.069 * v[:, 2]
        points = np.stack((x, y, depth), axis=-1)
        xx.append(points)
        entries.append((faces + offset, uv, np.full(len(points), k, "i4")))
        offset += len(points)
    p = np.concatenate(xx).astype("f4")
    lo = p[:, :2].min(0)
    hi = p[:, :2].max(0)
    scale = 0.93 * min(w / max(hi[0] - lo[0], 1e-4), h / max(hi[1] - lo[1], 1e-4))
    p[:, :2] = (p[:, :2] - (lo + hi) * 0.5) * scale + [w * 0.5, h * 0.5]
    p[:, 2] *= scale
    ff, uv, oi = [np.concatenate(part) for part in zip(*entries)]
    points = p[ff]
    edge1 = points[:, 1] - points[:, 0]
    edge2 = points[:, 2] - points[:, 0]
    face = np.cross(edge1, edge2)
    norms = np.zeros_like(p)
    for k in range(3):
        np.add.at(norms, ff[:, k], face)
    norms /= np.maximum(1e-8, np.linalg.norm(norms, axis=1, keepdims=True))
    norms *= np.where(norms[:, 2:] < 0, -1.0, 1.0)
    bright = (
        0.67
        + 0.37 * np.clip(norms @ [-0.39, -0.61, 0.69], 0, 1)
        + 0.14 * np.clip(norms @ [0.86, -0.36, 0.29], 0, 1)
    )
    props = np.concatenate((p[:, 2:3], uv, bright[:, None]), axis=1).astype("f4")
    if detail:
        duv1 = uv[ff[:, 1]] - uv[ff[:, 0]]
        duv2 = uv[ff[:, 2]] - uv[ff[:, 0]]
        sign = np.sign(duv1[:, 0] * duv2[:, 1] - duv2[:, 0] * duv1[:, 1])[:, None]
        tangent = (edge1 * duv2[:, 1:] - edge2 * duv1[:, 1:]) * sign
        bitangent = (edge2 * duv1[:, :1] - edge1 * duv2[:, :1]) * sign
        t = np.zeros_like(p)
        b = np.zeros_like(p)
        for i in range(3):
            np.add.at(t, ff[:, i], tangent)
            np.add.at(b, ff[:, i], bitangent)
        t -= norms * np.sum(norms * t, axis=1, keepdims=True)
        t /= np.maximum(1e-8, np.linalg.norm(t, axis=1, keepdims=True))
        handedness = np.sign(np.sum(np.cross(norms, t) * b, axis=1, keepdims=True))
        props = np.concatenate((props, norms, t, handedness, np.ones_like(handedness)), axis=1)
    depth = np.full(w * h, -1e12, "f4")
    canvas = np.zeros((w * h, props.shape[1]), "f4")
    owner = np.full(w * h, -1, "i4")
    lo = np.clip(np.ceil(points[:, :, :2].min(axis=1)), [0, 0], [w, h]).astype("i4")
    hi = np.clip(np.floor(points[:, :, :2].max(axis=1)) + 1, [0, 0], [w, h]).astype("i4")
    span = np.maximum(hi - lo, 0)
    area = span[:, 0] * span[:, 1]
    area[np.abs(face[:, 2]) < 1e-7] = 0
    csum = area.cumsum()
    i = 0
    while i < len(ff):
        check()
        j = min(len(ff), max(i + 1, int(np.searchsorted(csum, csum[i] + 400000))))
        counts = area[i:j]
        n = int(counts.sum())
        if n:
            ix = np.repeat(np.arange(i, j), counts)
            shift = np.arange(n) - np.repeat(np.cumsum(counts) - counts, counts)
            x = shift % span[ix, 0] + lo[ix, 0]
            y = shift // span[ix, 0] + lo[ix, 1]
            dx = x - points[ix, 0, 0]
            dy = y - points[ix, 0, 1]
            b = (dx * edge2[ix, 1] - dy * edge2[ix, 0]) / face[ix, 2]
            c = (dy * edge1[ix, 0] - dx * edge1[ix, 1]) / face[ix, 2]
            ok = (b >= -1e-5) & (c >= -1e-5) & (b + c <= 1.00001)
            b = b[ok, None]
            c = c[ok, None]
            ids = ff[ix[ok]]
            pix = (x + y * w)[ok]
            values = (
                (1.0 - b - c) * props[ids[:, 0]] + b * props[ids[:, 1]] + c * props[ids[:, 2]]
            ).astype("f4")
            np.maximum.at(depth, pix, values[:, 0])
            keep = values[:, 0] >= depth[pix]
            canvas[pix[keep]] = values[keep]
            owner[pix[keep]] = oi[ids[keep, 0]]
        i = j
    depth = depth.reshape(h, w)
    ao = np.ones((h, w), "f4")
    for x, y in [
        (2, 0),
        (-2, 0),
        (0, 2),
        (0, -2),
        (6, 6),
        (-6, 6),
        (-6, -6),
        (6, -6),
        (12, 0),
        (-12, 0),
        (0, 12),
        (0, -12),
    ]:
        diff = np.roll(depth, shift=(x, y), axis=(1, 0)) - depth
        ao -= (diff > 1.4) * (diff < 35) * 0.024
    canvas[:, 3] *= ao.reshape(-1)
    if detail:
        canvas[:, 11] = ao.reshape(-1)
    return [
        (uid, index, canvas[index])
        for k, (uid, *_) in enumerate(items)
        if (index := np.flatnonzero(owner == k)).size
    ]


def font(size, bold=False):
    path = (
        Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / ("msyhbd.ttc" if bold else "msyh.ttc")
    )
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size)


def render(a, patch, dest):
    from .lighting import exported_bundle, light
    from .tex import resize_linear

    items, omitted = visible(a, patch)
    if not items:
        return []
    a.log("Rendering front and back previews from the output meshes and DDS files")
    width, height = 300, 464
    w, h = width * 2, height * 2
    views = [raster(items, w, h, angle, a.check, True) for angle in (0.10, math.pi + 0.10)]

    @lru_cache(maxsize=64)
    def read(p, linear):
        im = rgba(p)
        return resize_linear(im, (512, 512)) if linear else im.resize((512, 512), Image.Resampling.LANCZOS)

    def tile(v, view):
        buf = np.zeros((w * h, 4), "u1")
        for uid, index, attr in view:
            sh = a.slots[uid].sh
            spec = sh.gloss if sh.pbr and 0.0 < sh.gloss < 0.5 else 0.08
            buf[index] = light(exported_bundle(a, patch, v, uid, read), attr, dielectric=spec)
        return Image.fromarray(buf.reshape(h, w, 4)).resize((width, height), Image.Resampling.LANCZOS)

    wanted = [v for v in a.variants if any(row["variant"] == v.uid for row in patch.items)]
    paths = []
    for start in range(0, len(wanted), 9):
        group = wanted[start : start + 9]
        cols = min(len(group), 3)
        rows = (len(group) + cols - 1) // cols
        cw = width * 2 + 26
        ch = height + 94
        sheet = Image.new("RGB", (cw * cols + 40, ch * rows + 169), "#F5F5FA")
        d = ImageDraw.Draw(sheet)

        def fitline(s, ft, limit):
            if d.textlength(s, font=ft) <= limit:
                return s
            while s and d.textlength(s + "…", font=ft) > limit:
                s = s[:-1]
            return s + "…"

        d.text((32, 22), "ColorForge    /    Outfit colors", font=font(18, True), fill="#624BD4")
        d.text(
            (32, 54),
            fitline(Path(a.src.name).stem, font(28, True), sheet.width - 220),
            font=font(28, True),
            fill="#262437",
        )
        d.text(
            (sheet.width - 34, 73),
            f"{start + 1}–{start + len(group)}   /   {len(wanted)}",
            font=font(19, True),
            fill="#787886",
            anchor="rm",
        )
        for i, v in enumerate(group):
            a.check()
            x = 26 + i % cols * cw
            y = 112 + i // cols * ch
            d.rounded_rectangle(
                (x, y, x + cw - 14, y + ch - 14), radius=19, fill="#FFFFFF", outline="#E9E8F1"
            )
            d.rounded_rectangle((x + 6, y + 6, x + cw - 20, y + height + 7), radius=14, fill="#E2E1EF")
            for j, view in enumerate(views):
                pic = tile(v, view)
                sheet.paste(pic, (x + 6 + j * width, y + 6), pic)
                d.text((x + 20 + j * width, y + 18), ("Front", "Back")[j], font=font(15), fill="#655F7A")
            d.text(
                (x + 21, y + height + 37),
                f"{start + i + 1:02}",
                font=font(18, True),
                fill="#6A52D9",
                anchor="lm",
            )
            d.text(
                (x + 75, y + height + 37),
                fitline(a.labels[v.uid], font(22, True), cw - 108),
                font=font(22, True),
                fill="#252339",
                anchor="lm",
            )
        d.text(
            (30, ch * rows + 124),
            fitline(
                "Shared body  ·  Studio preview with exported textures. Lighting and physics depend on the game."
                + ("  ·  Hidden in same slot  " + ", ".join(omitted) if omitted else ""),
                font(16),
                sheet.width - 60,
            ),
            font=font(16),
            fill="#706E80",
        )
        name = "ColorPreview_" + str(1 + start // 9).zfill(2) + ".png"
        sheet.save(dest / name)
        paths.append(name)
    read.cache_clear()
    return paths
