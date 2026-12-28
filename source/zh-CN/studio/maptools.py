"""Standalone tools for linear True PBR data. PNG carries exact RGBA bytes, BC7 is compressed."""

from pathlib import Path
import json, tempfile, shutil, uuid
from datetime import datetime
from PIL import Image, ImageChops
from .files import need
from .looks import image_path, CHANNELS, verified_style, MAP_NAMES
from .tex import rgba, resize_linear, bc7, checkdds
from .paint import edit_bundle, output_size, mkw, glowing, work_size

PACKINGS = {"rmaos": CHANNELS, "orm": ("ao", "roughness", "metallic")}
DEFAULTS = {"roughness": 0.55, "metallic": 0.0, "ao": 1.0, "specular": 0.55}


def openmap(p):
    return rgba(Path(image_path(str(p))))


def unpack(im, packing="rmaos"):
    need(packing in PACKINGS, "通道布局仅限 rmaos / orm")
    return dict(zip(PACKINGS[packing], im.split()))


def pack(maps, packing="rmaos", size=None, values=None):
    need(packing in PACKINGS, "通道布局仅限 rmaos / orm")
    values = values or {}
    need(
        set(values) <= set(PACKINGS[packing]) and set(maps) <= set(PACKINGS[packing]),
        "通道和打包格式不对应",
    )
    need(all(type(v) in (float, int) and 0 <= v <= 1 for v in values.values()), "通道常数应为 0 到 1")
    if size is None:
        size = max((im.size for im in maps.values()), key=lambda sz: sz[0] * sz[1], default=(1024, 1024))
    channels = []
    for role in PACKINGS[packing]:
        if role in maps:
            channels.append(maps[role].convert("L").resize(size, Image.Resampling.LANCZOS))
        else:
            channels.append(mkw(size, values.get(role, DEFAULTS[role])))
    if len(channels) == 3:
        channels.append(Image.new("L", size, 255))
    return Image.merge("RGBA", channels)


def verify_png(im, path):
    im.save(path, format="PNG", compress_level=3)
    with Image.open(path) as actual:
        need(
            actual.size == im.size
            and actual.mode == im.mode
            and not ImageChops.difference(actual, im).getbbox(alpha_only=False),
            "PNG 回读不一致 " + path.name,
        )


def process(
    action,
    output,
    *,
    source="",
    maps=None,
    packing="rmaos",
    values=None,
    style=None,
    resolution=None,
    dds=True,
    check=lambda: None,
    log=lambda x: None,
):
    """All outputs are written to a fresh subdirectory. No source path is replaced."""
    need(action in ("pbr_split", "pbr_pack", "pbr_surface"), "不支持的贴图任务")
    need(isinstance(output, (str, Path)) and str(output).strip(), "请选择输出文件夹")
    need(type(dds) is bool, "dds 应为布尔值")
    need(packing in PACKINGS, "支持 RMAOS 和 ORM")
    need(
        resolution is None or type(resolution) is int and resolution in (256, 512, 1024, 2048, 4096, 8192),
        "不支持的输出分辨率",
    )
    maps = maps or {}
    values = values or {}
    need(isinstance(maps, dict) and isinstance(values, dict), "maps 与 values 需要对象")
    check()
    images = {}
    records = {}
    if action == "pbr_split":
        need(source and not maps and not style and not values, "拆分需要一张输入贴图")
        log("无损拆分 " + packing.upper())
        images = unpack(openmap(source), packing)
        dds = False
    elif action == "pbr_pack":
        need(not style and (maps or source or values), "请提供至少一张单通道贴图、源贴图或一个常数")
        need(set(maps) <= set(PACKINGS[packing]), "通道选择不符")
        log("组合 " + packing.upper() + " · 线性数据")
        supplied = unpack(openmap(source), packing) if source else {}
        for role in values:
            supplied.pop(role, None)
        for k, v in maps.items():
            check()
            supplied[k] = openmap(v)
        size = None if not resolution else (resolution, resolution)
        images[packing] = pack(supplied, packing, size, values)
    else:
        need(source and set(maps) <= set(MAP_NAMES) - {"base"} and not values, "请选择底色和合法辅助贴图")
        log("处理底色、法线及 True PBR 通道")
        s = verified_style(style if style is not None else {})
        im = openmap(source)
        aux = {k: openmap(p) for k, p in {**maps, **s.get("maps", {})}.items()}
        size = work_size(im, s, resolution or 8192, aux)
        if size != im.size:
            im = im.resize(size, Image.Resampling.LANCZOS)
        images = edit_bundle(
            im,
            aux.pop("normal", None),
            aux.pop("rmaos", None),
            aux.pop("glow", None),
            s,
            check,
            True,
            aux,
            False,
            True,
            glowing(s),
        )
        if packing == "orm":
            channels = unpack(images.pop("rmaos"))
            images["orm"] = pack({k: channels[k] for k in PACKINGS["orm"]}, "orm")
    out = Path(output).resolve()
    out.mkdir(exist_ok=True, parents=True)
    target = out / (
        "CF_" + action[4:] + "_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:5]
    )
    with tempfile.TemporaryDirectory(prefix="CF_Maps_", dir=out) as temporary:
        root = Path(temporary)
        for k, im in images.items():
            check()
            log("校验 " + k + " · " + str(im.width) + " × " + str(im.height))
            p = root / (k + ".png")
            verify_png(im, p)
            row = {"png": str(target / p.name), "size": list(im.size)}
            if dds:
                fmt = k not in ("base", "glow")
                q = p.with_suffix(".dds")
                w, h = output_size(im.size, resolution or 8192)
                data = resize_linear(im, (w, h)) if fmt else im.resize((w, h), Image.Resampling.LANCZOS)
                bc7(data, q, check, fmt)
                need(checkdds(q.read_bytes(), fmt) == (w, h) and rgba(q).size == (w, h), "DDS 回读错误")
                row.update(dds=str(target / q.name), ddsSize=[w, h], dxgi=98 if fmt else 99)
            records[k] = row
        result = dict(
            directory=str(target),
            layout=packing,
            channels=list(PACKINGS[packing]),
            files=records,
            verified=True,
        )
        (root / "channels.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
        )
        check()
        temp_out = out / (".cf_maps_" + uuid.uuid4().hex)
        try:
            shutil.copytree(root, temp_out, copy_function=shutil.copyfile)
            temp_out.rename(target)
        finally:
            if temp_out.exists():
                shutil.rmtree(temp_out, ignore_errors=True)
    return result
