"""Declarative, serializable per-slot material recipes shared by desktop, CLI and MCP."""

from dataclasses import dataclass
from pathlib import Path
from copy import deepcopy
import re, json, math
from .files import need, digest, key
from .scene import Variant
from .match import Choice

# Name, roughness, metallic, highlight level, micro-normal detail, suggested tint.
PRESETS = {
    "original": ("Original", None, None, 1.0, 0.0, None),
    "linen": ("Linen", 0.84, 0.0, 0.46, 0.88, "#C2A782"),
    "cotton": ("Cotton", 0.72, 0.0, 0.63, 0.38, "#E9E4D9"),
    "silk": ("Silk", 0.265, 0.055, 1.36, 0.12, "#E7D3FC"),
    "velvet": ("Velvet", 0.59, 0.025, 1.12, 0.54, "#6B355D"),
    "leather": ("Leather", 0.44, 0.015, 0.90, 0.67, "#7D4937"),
    "patent": ("Patent leather", 0.155, 0.035, 1.48, 0.18, "#282333"),
    "metal": ("Metal", 0.285, 0.96, 1.0, 0.09, "#A7B2C4"),
    "gold": ("Gold", 0.235, 0.97, 1.10, 0.07, "#F5BE5F"),
    "silver": ("Silver", 0.175, 0.99, 1.12, 0.04, "#DDE5F2"),
    "rose_gold": ("Rose gold", 0.24, 0.94, 1.06, 0.08, "#F0B2A2"),
    "bronze": ("Brass", 0.395, 0.88, 0.96, 0.15, "#C89746"),
    "steel": ("Black steel", 0.36, 0.93, 1.09, 0.16, "#555B68"),
    "matte": ("Matte", 0.92, 0.0, 0.40, 0.0, None),
    "satin": ("Satin", 0.425, 0.02, 0.99, 0.035, None),
    "mirror": ("Mirror", 0.085, 1.0, 1.12, 0.0, "#EBEFF5"),
}
CHANNELS = ("roughness", "metallic", "ao", "specular")
MAP_NAMES = ("base", "normal", "rmaos", "glow", "mask") + CHANNELS
TEXTURE_NAMES = ("base", "normal", "rmaos", "orm", "glow") + CHANNELS
RANGES = {
    "strength": (0, 1),
    "detail": (0, 1),
    "roughness": (0, 1),
    "metallic": (0, 1),
    "ao": (0, 1),
    "specular": (0, 2),
    "reflection": (0, 2),
    "normal_strength": (0, 2),
    "grain": (0, 1),
    "emission": (0, 3),
    "texture_scale": (0.05, 8),
    "texture_angle": (-180, 180),
    "texture_strength": (0, 1),
}
COLOR_KEYS = ("color", "specular_color", "glow_color")
ALLOWED = (
    set(RANGES)
    | set(COLOR_KEYS)
    | {"preset", "maps", "texture", "invert_y", "texture_gl", "tile_original", "patterns"}
)
EXT = {".png", ".tga", ".bmp", ".dds", ".webp", ".jpg", ".jpeg", ".tiff", ".tif"}


def image_path(value, root=None):
    need(
        isinstance(value, str) and value.strip() and not value.startswith(("\\\\", "//")),
        "Use a local file path for textures",
    )
    p = Path(value)
    if not p.is_absolute() and root:
        p = Path(root) / p
    p = p.resolve()
    need(
        p.is_file() and p.suffix.lower() in EXT and p.stat().st_size < 1024**3,
        "Texture missing, too large or unsupported: " + str(p),
    )
    return str(p)


def verified_style(s, root=None):
    need(isinstance(s, dict), "Color settings must be an object")
    bad = set(s) - ALLOWED
    need(not bad, "Unknown color setting " + ", ".join(sorted(bad)))
    result = {}
    for k, x in s.items():
        if x is None:
            continue
        if k in COLOR_KEYS:
            need(
                isinstance(x, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", x),
                "Use a hex color such as #RRGGBB for " + k,
            )
            x = x.upper()
        elif k in RANGES:
            lo, hi = RANGES[k]
            need(
                type(x) in (int, float) and math.isfinite(x) and lo <= x <= hi,
                f"{k} must be between {lo} and {hi}.",
            )
            x = float(x)
        elif k == "preset":
            need(isinstance(x, str) and x in PRESETS, "Unknown material preset " + str(x))
        elif k in ("invert_y", "texture_gl", "tile_original"):
            need(type(x) is bool, k + " must be a boolean")
        elif k == "patterns":
            from .patterns import validate

            x = validate(x, root)
        elif k == "texture":
            need(
                isinstance(x, dict) and not set(x) - set(TEXTURE_NAMES),
                "Supported tiled texture channels: " + ", ".join(TEXTURE_NAMES),
            )
            need(not ("orm" in x and "rmaos" in x), "Choose either ORM or RMAOS")
            x = {k1: image_path(v1, root) for k1, v1 in x.items()}
        elif k == "maps":
            need(
                isinstance(x, dict) and not set(x) - set(MAP_NAMES),
                "Supported map slots: " + ", ".join(MAP_NAMES),
            )
            x = {k1: image_path(v1, root) for k1, v1 in x.items()}
        result[k] = x
    need(
        not (result.get("texture") and result.get("tile_original")),
        "Imported textures cannot be used while tiling the source",
    )
    return result


def expanded(s):
    p = s.get("preset", "original")
    lab, rough, metal, spec, grain, tint = PRESETS[p]
    out = dict(
        preset=p,
        roughness=rough,
        metallic=metal,
        specular=spec,
        grain=grain,
        ao=1.0,
        reflection=1.0,
        normal_strength=1.0,
        detail=0.88,
        strength=1.0,
        specular_color="#FFFFFF",
        maps={},
        texture={},
        texture_scale=1.0,
        texture_angle=0.0,
        texture_strength=1.0,
        emission=1.0,
        glow_color="#FFFFFF",
        invert_y=False,
    )
    if tint and p in {"gold", "silver", "rose_gold", "bronze", "steel", "mirror"}:
        out["color"] = tint
    out.update(s)
    return out


def style_id(style):
    return digest(json.dumps(style, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


def preview_id(style):
    """Files can be overwritten in an external editor during a session."""
    links = [*style.get("texture", {}).values(), *style.get("maps", {}).values()]
    links += [layer["image"] for layer in style.get("patterns", []) if "image" in layer]
    stamps = []
    for p in links:
        try:
            stat = Path(p).stat()
            stamps.append((stat.st_size, stat.st_mtime_ns))
        except OSError:
            stamps.append(None)
    return (style_id(style), tuple(stamps))


def combine(parent, child):
    s = {**parent, **child}
    if child.get("texture"):
        s.pop("tile_original", None)
    if child.get("tile_original"):
        s.pop("texture", None)
    if parent.get("maps") and "maps" in child:
        s["maps"] = {**parent["maps"], **child["maps"]}
    return s


def selection(a, what):
    """Stable ids, full texture names and exact UI labels are accepted. Never guess ambiguous names."""
    need(isinstance(what, str), "Invalid part name or ID")
    if what == "*":
        return list(a.slots)
    if what in a.slots:
        return [what]
    for f in a.families:
        if what == f.id:
            return list(f.slots)
    if what.startswith("texture:"):
        out = [u for u, t in a.slots.items() if key(t.base) == key(what[8:])]
        need(out, "Base texture not found: " + what[8:])
        return out
    matches = [f.slots for f in a.families if f.label == what] + [
        [u] for u, t in a.slots.items() if t.sh.name == what
    ]
    need(matches, "Part not found: " + what)
    need(len(matches) == 1, "Several parts have this name. Use the ID from inspect for " + what)
    return list(matches[0])


def compile_look(a, row, root=None):
    need(isinstance(row, dict), "Each color must be an object")
    allowed = {"uid", "name", "enabled", "base", "default", "overrides", "styles"}
    need(not set(row) - allowed, "Unknown color field " + ", ".join(sorted(set(row) - allowed)))
    label = row.get("name", "")
    need(
        isinstance(label, str) and 0 < len(label.strip()) <= 100 and not any(ord(c) < 32 for c in label),
        "Choose a name between 1 and 100 characters",
    )
    need(type(row.get("enabled", True)) is bool, "enabled must be a boolean")
    parent = row.get("base", "")
    if parent:
        found = [x for x in a.variants if x.design is None and parent in (x.uid, x.key)]
        need(len(found) == 1, "GLB source color not found: " + str(parent))
        parent = found[0].uid
    default = verified_style(row.get("default", {}), root)
    styles = {u: deepcopy(default) for u in a.slots}
    layers = row.get("overrides", {})
    need(isinstance(layers, dict), "overrides must map part IDs to color settings")
    for k, txt in layers.items():
        s = verified_style(txt, root)
        for u in selection(a, k):
            styles[u] = combine(styles[u], s)
    direct = row.get("styles", {})
    need(isinstance(direct, dict) and set(direct) <= set(a.slots), "The recipe references a missing shape")
    for u, s in direct.items():
        styles[u] = verified_style(s, root)
    return {"base": parent or "", "styles": styles}


@dataclass
class PaintRef:
    label: str
    signature: str
    index: int
    image: int = -1

    @property
    def material(self):
        return self


def refresh(a, v):
    v.prims = []
    choices = {}
    parent = parent_of(a, v)
    review = []
    for i, (u, s) in enumerate(v.design["styles"].items()):
        desc = PRESETS[s.get("preset", "original")][0] + " " + s.get("color", "Original")
        signature = style_id(s)
        if parent:
            ref = a.material(parent, u)
            if ref:
                signature += ":" + ref.signature + str(a.choice(parent, u).flip)
            elif not a.choice(parent, u).manual:
                review.append(u)
        v.prims.append(PaintRef(desc, signature, i))
        choices[u] = Choice(i, 1.0, False, "Custom · " + desc, True, False)
    a.matches[v.uid] = choices
    a.status[v.uid] = dict(
        state="Custom",
        matched=len(a.slots) - len(review),
        total=len(a.slots),
        review=review,
        items=[f.id for f in a.families],
        same=[],
        closest={},
        duplicateOf="",
        mean=None,
        peak=None,
    )
    a.labels.setdefault(v.uid, v.key)
    return v


def parent_of(a, v):
    if v is None or v.design is None:
        return v
    parent = v.design.get("base")
    if not parent:
        return None
    return next(x for x in a.variants if x.uid == parent and x.design is None)


def add(a, row, root=None):
    d = compile_look(a, row, root)
    ids = {x.uid for x in a.variants}
    n = 1
    while f"d{n:03}" in ids:
        n += 1
    uid = row.get("uid", f"d{n:03}")
    need(
        isinstance(uid, str) and re.fullmatch("d[0-9]+", uid) and uid not in ids,
        "Invalid or duplicate custom color ID",
    )
    label = row["name"].strip()
    v = Variant(label, [], a.src.name, "DIY", uid, label, d)
    a.variants.append(v)
    a.chosen[uid] = row.get("enabled", True)
    return refresh(a, v)


def first_white(a):
    return add(a, {"name": "White", "default": {"color": "#FFFFFF"}})


def remove(a, v):
    need(v.design is not None, "You can delete custom designs only")
    a.variants.remove(v)
    for d in (a.chosen, a.labels, a.status, a.matches):
        d.pop(v.uid, None)


def dump_look(a, v):
    return deepcopy({"uid": v.uid, "name": a.labels[v.uid], "enabled": a.chosen[v.uid], **v.design})


def recipe(a, spec, root=None):
    need(isinstance(spec, dict), "The recipe must be an object")
    allowed = {"looks", "include_glb", "pbr_mode", "exclude", "schema"}
    need(not set(spec) - allowed, "Unknown recipe field " + ", ".join(sorted(set(spec) - allowed)))
    need(spec.get("schema", 1) == 1, "Unsupported recipe version")
    inp = spec.get("looks", [])
    need(
        isinstance(inp, list) and (inp or any(v.design is None for v in a.variants)),
        "Provide at least one color",
    )
    mode = spec.get("pbr_mode", a.cfg.pbr_mode)
    need(mode in ("auto", "convert"), "pbr_mode must be auto or convert")
    need(type(spec.get("include_glb", True)) is bool, "include_glb must be a boolean")
    exclude = spec.get("exclude", list(a.exclude))
    need(
        isinstance(exclude, list) and set(exclude) < {f.id for f in a.families},
        "Invalid exclusion or no items left",
    )
    # Build the new design set separately. Invalid later IDs or textures cannot
    # discard a working palette or a manual GLB mapping.
    from copy import copy

    draft = copy(a)
    draft.variants = [v for v in a.variants if v.design is None]
    for attr in ("chosen", "labels", "status", "matches"):
        table = getattr(a, attr)
        setattr(draft, attr, {v.uid: table[v.uid] for v in draft.variants})
    if not spec.get("include_glb", True):
        draft.chosen = dict.fromkeys(draft.chosen, False)
    for row in inp:
        add(draft, row, root)
    a.variants, a.labels, a.chosen = draft.variants, draft.labels, draft.chosen
    a.matches, a.status = draft.matches, draft.status
    a.cfg.pbr_mode = mode
    a.exclude = set(exclude)
    return a


def palette_info():
    return {
        k: dict(name=v[0], roughness=v[1], metallic=v[2], specular=v[3], grain=v[4], tint=v[5])
        for k, v in PRESETS.items()
    }


def save_profile(a, path):
    """Publish a complete JSON mapping or keep an existing mapping intact."""
    import tempfile

    dest = a.assets.external_path(path)
    need(dest.suffix.lower() == ".json", "Save the mapping file with a .json extension")
    data = json.dumps(a.profile(), ensure_ascii=False, indent=2)
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".cf_save_", delete=False) as tmp:
        staging = Path(tmp.name)
    try:
        staging.write_text(data, encoding="utf8")
        staging.replace(dest)
    finally:
        staging.unlink(missing_ok=True)


def archive_profile(a, parent):
    """Opt-in portable mapping directory, containing only external input textures and the profile."""
    import uuid, shutil, hashlib
    from datetime import datetime
    from .files import local

    data = a.profile()
    paths = {}
    root = a.assets.external_path(parent)
    root.mkdir(parents=True, exist_ok=True)
    ident = uuid.uuid4().hex[:8]
    target = root / (a.tag + "_Project_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + ident)
    staging = root / (".cf_save_" + ident)
    staging.mkdir()

    def store_file(path):
        a.check()
        if path in paths:
            return paths[path]
        p = Path(image_path(str(path)))
        with p.open("rb") as stream:
            h = hashlib.file_digest(stream, "sha256").hexdigest()
        rel = "Textures/" + h[:24] + p.suffix.lower()
        out = local(staging, rel)
        out.parent.mkdir(exist_ok=True)
        if not out.exists():
            shutil.copyfile(p, out)
        with out.open("rb") as stream:
            need(
                hashlib.file_digest(stream, "sha256").hexdigest() == h,
                "The source texture changed during the copy",
            )
        paths[path] = rel
        return rel

    try:
        for design in data["designs"]:
            for style in design["styles"].values():
                for role in ("maps", "texture"):
                    if role in style:
                        style[role] = {key: store_file(path) for key, path in style[role].items()}
                for layer in style.get("patterns", []):
                    if "image" in layer:
                        layer["image"] = store_file(layer["image"])
        (staging / "Mapping.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
        )
        (staging / "Open Project.txt").write_text(
            "Analyze the same mod and GLB files again. Open the menu on the Colors page and load Mapping.json from this folder. Move the Textures subfolder with it. This backup does not include the original mod or GLB files.",
            encoding="utf-8-sig",
        )
        a.check()
        staging.rename(target)
    finally:
        if staging.is_dir():
            shutil.rmtree(staging, ignore_errors=True)
    return target
