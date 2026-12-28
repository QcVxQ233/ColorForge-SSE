"""Optional RaceMenu/SAM TintData matching the exact shared shape names."""

import xml.etree.ElementTree as ET
import zipfile
from PIL import Image
from .files import dumpxml, key, xml, need, meshpath
from .tex import bc7, checkdds
from .bs import paired_name


def emit(a, patch, folder, dest):
    from .build import zipped

    folder.mkdir(parents=True, exist_ok=True)
    root = ET.Element("tintmasks")
    mask = f"ColorForge\\{a.tag}\\Mask_SAM.dds"
    dds = folder / "textures" / mask
    dds.parent.mkdir(parents=True, exist_ok=True)
    bc7(Image.new("RGBA", (16, 16), "white"), dds, a.check)
    known = set()
    for k, p in a.assets.files.items():
        if "\\nioverride\\tintdata\\" in k and k.endswith(".xml"):
            try:
                known.update(key(meshpath(e.get("path", ""))) for e in xml(p).iter("object"))
            except Exception:
                a.warn("原包染色 XML 无法解析 " + p.name)
    done = set()
    guide = [
        "可选 SAM 染色图层",
        "需 RaceMenu（skee64）和 Screen Archer Menu。启用后重启游戏。",
        "穿上装备，在 SAM → NiOverride → 染色管理器选择穿戴者、装备、图层。",
        "每件从第 0 层开始。先将 Alpha 提高到 40%~75%，再调饱和度和明度。默认 0 无染色。",
        "底色使用普通混合，拉满不透明度会覆盖原纹样。已有同路径染色补丁时请只启用一套。",
        "",
    ]
    count = 0
    for f in a.families:
        if f.id in a.exclude:
            continue
        included = {key(p) for p in patch.pathset}
        current = [t for t in f.slots if key(a.slots[t].path) in included]
        if not current:
            continue
        paths = [a.slots[t].path for t in current]
        paths.extend(
            p for _, no, p, _ in a.paths(f.base, main=False) if no in ("4", "5") and key(p) in included
        )
        objects = (
            paths
            + [paired_name(s, 0) for s in paths]
            + [p for _, p, _ in f.base.models() if a.assets.model(p)]
        )
        # A source XML can cover only one endpoint or the non-PBR source path.
        # Only omit objects which are already defined on the actual output path.
        pending = {}
        used = set()
        for original in dict.fromkeys(objects):
            path = patch.route.path(original)
            k = key(meshpath(path))
            if k in known:
                a.warn("已保留同一路径的原有 SAM 图层：" + f.label)
                continue
            if k in done or k in pending or a.bs.blocked(original):
                continue
            entries = []
            for sh in a.mesh(path):
                if sh.protected:
                    continue
                t = patch.match_model(f, original, sh)
                if t and t.uid in current:
                    used.add(t.uid)
                    entries.append((sh.name, t.uid))
            if entries:
                pending[k] = (path, entries)
        if not pending:
            continue
        labels = {uid: i for i, uid in enumerate(u for u in current if u in used)}
        guide.append(f.label)
        for uid, i in labels.items():
            guide.append(f"  {i}  {a.slots[uid].sh.name}")
        guide.append("")
        count += len(labels)
        for k, (path, entries) in pending.items():
            obj = ET.SubElement(root, "object", path=path)
            for name, uid in entries:
                g = ET.SubElement(obj, "geometry", name=name, texture="0")
                ET.SubElement(
                    g,
                    "mask",
                    path=mask,
                    color="ffffff",
                    alpha="0",
                    type="1",
                    index=str(labels[uid]),
                    blend="normal",
                )
            done.add(k)
    if not len(root):
        a.warn("没有需添加的 SAM 模型，未生成额外染色包。")
        return {"layers": 0, "objects": 0}
    rel = "SKSE/Plugins/NiOverride/TintData/Armor/" + a.tag + ".xml"
    dumpxml(folder / rel, root)
    note = dest / "SAM染色图层.txt"
    note.write_text("\n".join(guide), encoding="utf-8-sig")
    target = dest / ("02_SAM_" + a.tag + ".zip")
    zipped(folder, target, a.check)
    with zipfile.ZipFile(target) as z:
        tree = ET.fromstring(z.read(rel))
        for obj in tree:
            ss = {s.name for s in a.mesh(obj.get("path")) if not s.protected}
            need(all(g.get("name") in ss for g in obj), "SAM 图层网格错误")
        checkdds(z.read("textures/" + mask.replace("\\", "/")))
    return {"layers": count, "objects": len(done), "archive": target.name}
