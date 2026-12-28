"""Generate one patch. NIF model paths and their BodySlide project stay shared."""

from pathlib import Path
import shutil, json, zipfile, tempfile, csv, uuid
from datetime import datetime
from .tes import Writer, clone, walk, u, txt
from .merge import MergeWriter
from .files import need, key, digest
from .tex import checkdds
from .bs import paired_name, BS
from .match import uv_id
from .project import alt_for
from .convert import Conversion
from .physics import Physics
from collections import Counter


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def zipped(root, path, check):
    with zipfile.ZipFile(
        path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4, allowZip64=True
    ) as z:
        for p in sorted(root.rglob("*")):
            check()
            if p.is_file():
                z.write(p, p.relative_to(root).as_posix())
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            check()
            src = root / i.filename
            need(src.stat().st_size == i.file_size, "ZIP 写入不完整 " + i.filename)
            with z.open(i) as reader, src.open("rb") as fp:
                while buf := reader.read(1024**2):
                    need(buf == fp.read(len(buf)), "压缩回读不一致 " + i.filename)


def snapshot(a, dest, projects):
    a.bs.write_sources(dest / BS, projects, backup=True)
    (dest / "工程用途.txt").write_text(
        "独立的 BodySlide 共用源工程备份。每个输出仅收录一次。原包仍提供游戏插件、纹理、骨架及物理数据。\n"
        "在单独的 BodySlide 工作目录使用，不要与原包同名工程同时加载。常规安装只需原 Mod 与 MO2 补丁。\n"
        "若原项目依赖 3BA 等外部滑块，须保留对应依赖。\n",
        encoding="utf-8-sig",
    )


class Patch:
    def __init__(self, a, dest):
        self.a = a
        self.c = a.cfg
        self.dest = dest
        need(self.c.plugin_mode in ("patch", "merge"), "导出方式应为 patch 或 merge")
        self.merged = self.c.plugin_mode == "merge" and any(a.chosen.values())
        self.writer = MergeWriter(a.assets, a.src, a.tag, a.check) if self.merged else Writer(a.src, a.tag)
        self.outname = a.src.name if self.merged else a.tag + ".esp"
        if not self.merged:
            need(
                self.outname.casefold() not in {p.casefold() for p in self.writer.masters},
                "独立补丁与源插件重名，请在高级设置中换一个补丁标识。",
            )
        else:
            a.log(f"合并到 {self.outname} 的独立副本 · 可用 {self.writer.layout.free} 个安全编号")
        self.items = []
        self.arm_ids = {}
        self.expected = {}
        self.direct = set()
        self.rel = "ColorForge\\" + a.tag
        self.pathset = set()
        self.fallbacks = set()
        self.rowlog = []
        self.mapping_cache = {}
        self.bound = {}
        self.material_paths = {}
        self.route = Conversion(a)
        self.physics = Physics(a)

    def match_model(self, f, path, shape):
        ck = f.id, key(path), shape.index
        if ck in self.mapping_cache:
            return self.mapping_cache[ck]
        slots = [self.a.slots[uid] for uid in f.slots]

        def choose():
            for t in slots:
                if key(t.path) == key(path) and t.sh.index == shape.index:
                    return t
            names = [t for t in slots if t.sh.name.casefold() == shape.name.casefold()]
            if len(names) == 1:
                return names[0]
            if len(shape.uv):
                signature = uv_id(shape)
                hits = [t for t in (names or slots) if uv_id(t.sh) == signature]
                if len(hits) == 1:
                    return hits[0]
            # A separate ground mesh can have simplified UVs, but must share the atlas.
            same = [t for t in slots if key(t.sh.textures[0]) == key(shape.textures[0])]
            if same:
                sets = {
                    tuple(
                        (
                            self.a.material(v, t.uid).signature if self.a.material(v, t.uid) else "",
                            self.a.choice(v, t.uid).flip,
                        )
                        for v in self.a.variants
                    )
                    for t in same
                }
                if len(sets) == 1:
                    return same[0]
            return None

        t = choose()
        self.mapping_cache[ck] = t
        return t

    def assign(self, r, f, v):
        repl = {}
        evidence = {}
        redirects = {}
        for no, path, alts in r.models():
            if self.a.bs.blocked(path):
                continue
            model = self.a.mesh(path)
            if not model:
                continue
            if len({s.name for s in model}) != len(model):
                self.a.warn("模型内存在同名形状，按实际序号区分：" + path)
            changed = False
            new = {}
            expected = {}
            for s in model:
                old = alt_for(alts, s)
                if old is not None:
                    new[(s.name, s.index)] = old
                if s.protected:
                    continue
                t = self.match_model(f, path, s)
                if not t:
                    self.fallbacks.add((path, s.name))
                    continue
                ch = self.a.choice(v, t.uid)
                if not ch.accepted:
                    continue
                mat = self.a.material(v, t.uid)
                tx, prior = self.a.tx(s, alts)
                if not tx[0]:
                    continue
                original = self.a.assets.texture(tx[0])
                if original is None:
                    self.fallbacks.add((path, s.name))
                    continue
                flag = self.route.flags(s, t.uid, tx in self.a.pbr_maps.linked)
                if v.design is not None or any(flag):
                    paths = self.a.artist.bake(
                        self.dest, self.rel, v, t.uid, tx, self.a.pbr_maps.view(s, tx), flag[1]
                    )
                    if any(flag):
                        self.route.note(path, s, flag, paths)
                else:
                    rel = self.a.tex.save(
                        self.dest,
                        self.rel,
                        mat,
                        tx[0],
                        ch.flip,
                        self.c.resolution,
                        self.c.alpha,
                        s.transform,
                        self.a.check,
                    )
                    paths = (rel, *tx[1:])
                if r.kind == b"ARMA" and no in ("2", "3"):
                    self.bound[v.uid, t.uid] = paths[0]
                    self.material_paths[v.uid, t.uid] = paths
                idx = self.writer.tx(paths, prior)
                new[s.name, s.index] = idx
                expected[s.name, s.index] = idx
                changed = True
            if changed:
                # Drop stale alternate indices only after confirming every original name is present.
                missing = {nm for nm, idx in alts if nm not in {s.name for s in model}}
                if missing:
                    self.a.warn("重刷后源记录中有形状已隐藏：" + path + " / " + ", ".join(sorted(missing)))
                repl[no] = new
                evidence[no] = expected
                if self.route.path(path) != path:
                    redirects[no] = self.route.path(path)
        return repl, evidence, redirects

    def create_item(self, f, v):
        if self.c.resolution >= 1024:
            self.a.log("正在生成材质 · " + self.a.labels[v.uid] + " / " + f.label)
        item = f.base
        arm_ids = {}
        for arm in self.a.src.arms(item):
            # A reused ARMA may receive different colors from two separately edited items.
            ck = (v.uid, f.id, arm.fid)
            if ck in self.arm_ids:
                arm_ids[arm.fid] = self.arm_ids[ck]
                continue
            alts, evidence, redirects = self.assign(arm, f, v)
            if not alts:
                continue
            new = self.writer.new()
            rec = clone(arm, new, self.a.tag + f"_A{new & 0xFFFFFF:05X}", alts=alts, redirects=redirects)
            self.writer.add(rec)
            self.expected[new] = evidence
            arm_ids[arm.fid] = new
            self.arm_ids[ck] = new
        if not arm_ids:
            return
        # An item may use multiple ARMA models, including unpainted and first-person parts.
        self.pathset.update(
            path for _, no, path, _ in self.a.paths(item, main=False)
            if no in ("2", "3", "4", "5") and self.a.bs.selected(path)
        )
        ground, ground_e, ground_redir = self.assign(item, f, v)
        iid = self.writer.new()
        label = self.a.labels[v.uid].strip()
        full = f.label + "（" + label + "）"
        need(full not in self.writer.keys, "有重复装备名称，请更名或取消选择：" + full)
        self.writer.keys.add(full)
        rec = clone(
            item,
            iid,
            self.a.tag + f"_I{iid & 0xFFFFFF:05X}",
            name=full,
            links=arm_ids,
            alts=ground,
            redirects=ground_redir,
        )
        if self.merged:
            self.writer.armor_text(rec, item.fid)
        self.writer.add(rec)
        self.expected[iid] = ground_e
        if not ground and list(item.models()):
            self.a.warn("未匹配本地物品栏模型，沿用原件：" + f.label)
        if b"VMAD" in item.d:
            self.a.warn("装备关联脚本已原样保留。若脚本只检查原物品编号，请进游戏验证：" + f.label)
        self.items.append(
            dict(
                color=label,
                variant=v.uid,
                name=full,
                form=f"{iid & 0xFFFFFF:06X}",
                source=f"{item.fid:08X}",
                armors=[f"{x:08X}" for x in rec.links],
                modelPaths=[self.route.path(p) for p in f.paths],
            )
        )

    def make(self):
        a = self.a
        requested = [v for v in a.variants if a.chosen[v.uid]]
        labels = [a.labels[v.uid].strip() for v in requested]
        need(len(set(labels)) == len(labels) and all(labels), "请给每个选中的配色填写不同的非空名称")
        families = [f for f in a.families if f.id not in a.exclude]
        need(families, "至少保留一个装备部件")
        for i, v in enumerate(requested):
            a.check()
            a.log(f"生成配色 {i + 1}/{len(requested)} · " + a.labels[v.uid])
            prev = len(self.items)
            for f in families:
                a.check()
                uncertain = [uid for uid in f.slots if uid in a.status[v.uid]["review"]]
                if uncertain:
                    msg = "、".join(a.slots[uid].sh.name for uid in uncertain[:10])
                    need(
                        a.cfg.partial,
                        f"请先确认 {a.labels[v.uid]} / {f.label} 的材质：{msg}。也可选择“未匹配处保留原材质”。",
                    )
                    a.warn(a.labels[v.uid] + " / " + f.label + " 保留未匹配形状：" + msg)
                if not any(a.choice(v, uid).accepted for uid in f.slots):
                    continue
                self.create_item(f, v)
            need(len(self.items) > prev, a.labels[v.uid] + " 没有可生成的装备，请检查匹配或选中的物品")
        if self.items:
            (self.dest / self.outname).write_bytes(self.writer.generate())
            if self.merged:
                self.writer.write_tables(self.dest)
        else:
            self.pathset.update(path for f in families for path in f.paths)
            self.pathset.update(
                path
                for f in families
                for _, no, path, _ in a.paths(f.base, main=False)
                if no in ("4", "5") and a.bs.selected(path)
            )
            a.log("没有新增配色，仅整理共用 BodySlide 数据")
        for p, n in sorted(self.fallbacks):
            a.warn("额外模型未能可靠对应，原样保留：" + p + " / " + n)
        self.route.install(self.dest)
        self.projects = a.bs.export(self.dest, self.pathset, a.cfg.bundle_meshes, self.route.projects)
        # SMP reads XML at the path stored in each NIF, even for redirected shaders.
        extras = {row["target"] for row in self.route.manifest}
        # First-person models without an OSP can still have their own SMP bindings.
        used = {row["source"] for row in self.items}
        for f in families:
            if not self.items or f"{f.base.fid:08X}" in used:
                extras.update(p for _, _, p, _ in a.paths(f.base, main=False))
        self.physics.collect(self.projects, extras)
        self.physics.install(self.dest)
        if self.items and not self.merged and self.writer.n > 0x1000:
            a.warn("新增记录超出保守的轻量插件范围，已改用常规 ESP。")
        return self.projects

    def validate(self, archive):
        a = self.a
        seen = set()
        models = set()
        links = 0
        checked = 0
        with zipfile.ZipFile(archive) as z:
            names = {key(x): x for x in z.namelist()}
            self.route.validate(z, names)
            if self.items:
                plugin_names = [
                    p for p in z.namelist() if Path(p).suffix.lower() in (".esp", ".esl", ".esm")
                ]
                need(plugin_names == [self.outname], "插件数量或名称不符")
                data = z.read(self.outname)
                recs = list(walk(data))
                head = recs.pop(0)
                need(
                    [txt(n) for k, n in head.fs if k == b"MAST"] == self.writer.masters,
                    "依赖列表不一致",
                )
                if self.merged:
                    self.writer.verify(data, z)
                    recs = [r for r in recs if r.fid in self.writer.assigned]
                    need({r.fid for r in recs} == self.writer.assigned, "未找到全部合并记录")
                    if self.writer.strings:
                        for r in recs:
                            if r.kind == b"ARMO":
                                need(
                                    len(r.d.get(b"FULL", b"")) == 4
                                    and u(r.d[b"FULL"]) in self.writer.added,
                                    "新增装备缺少本地化字符串",
                                )
                else:
                    need(u(head.d[b"HEDR"], 4) == len(recs) + len({r.kind for r in recs}), "记录计数错误")
                byid = {r.fid: r for r in recs}
                need(
                    len(byid) == len(recs) and len(set(r.ed for r in recs)) == len(recs),
                    "FormID 或 EditorID 重复",
                )
                need(
                    all(
                        r.fid >> 24 == len(self.writer.masters)
                        and 0x800
                        <= (r.fid & 0xFFFFFF)
                        < (self.writer.layout.limit + 1 if self.merged else self.writer.n)
                        for r in recs
                    ),
                    "记录编号越界",
                )
                if not self.merged:
                    need(
                        bool(head.flags & 0x200) == (self.writer.n <= 0x1000), "补丁 ESL 标记与记录数不一致"
                    )

                def prior(fid, kind):
                    if self.merged:
                        return self.writer.can_reference(fid, kind)
                    return fid >> 24 < len(self.writer.masters)

                need(not head.flags & 0x200 or max(r.fid & 0xFFFFFF for r in recs) <= 0xFFF, "ESL 编号越界")
                for r in recs:
                    a.check()
                    if r.kind == b"TXST":
                        need(r.textures[0] in a.tex.info, "缺少生成的底色")
                        for n, texname in enumerate(r.textures):
                            if not texname:
                                continue
                            if texname not in a.tex.info:
                                if not a.assets.texture(texname):
                                    a.warn("沿用外部依赖材质 " + texname)
                                continue
                            path = "textures\\" + texname
                            info = a.tex.info[texname]
                            need(
                                n
                                == {"base": 0, "normal": 1, "rmaos": 2, "environment": 2, "glow": 3}[
                                    info["role"]
                                ],
                                "TXST 材质槽位错误",
                            )
                            need(key(path) in names, "缺少生成的 DDS " + path)
                            if path not in seen:
                                b = z.read(names[key(path)])
                                checkdds(b, info["dxgi"] == 98)
                                need(digest(b) == info["sha256"], "DDS 回读哈希错误")
                                seen.add(path)
                        continue
                    if r.kind == b"ARMO":
                        need(
                            all(
                                t in byid and byid[t].kind == b"ARMA" or prior(t, b"ARMA") for t in r.links
                            ),
                            "装备引用失效",
                        )
                        need(any(t in byid for t in r.links), "装备未引用新增外观")
                    for no, path, alts in r.models():
                        if no not in self.expected[r.fid]:
                            continue
                        model = a.mesh(path)
                        models.add(path)
                        if path.lower().endswith("_1.nif"):
                            low = a.mesh(paired_name(path, 0))
                            need(
                                [s.name for s in model] == [s.name for s in low],
                                "体重两端的形状编号不一致 " + path,
                            )
                        for (name, j), tx in alts.items():
                            need(
                                j < len(model) and model[j].name == name,
                                "替换序号或名称错误 " + path + " / " + name,
                            )
                            if tx in byid:
                                need(
                                    byid[tx].kind == b"TXST" and not model[j].protected,
                                    "替换材质类型异常或覆盖了身体",
                                )
                                links += 1
                            else:
                                need(prior(tx, b"TXST"), "替换材质引用失效")
                        expected = self.expected[r.fid][no]
                        need(
                            all(alts.get(pair) == tid for pair, tid in expected.items()),
                            "材质绑定回读错误 " + path,
                        )
                        checked += 1
                need(len(self.items) == sum(r.kind == b"ARMO" for r in recs), "装备数与生成清单不一致")
                need(len(seen) == len(a.tex.info), "存在未引用的 DDS")
            sources = a.bs.validate_sources(z, self.projects)
            physics = self.physics.validate(z)
            if a.cfg.bundle_meshes:
                for pr in self.projects:
                    for path in {pr.out, paired_name(pr.out, 0)}:
                        need(key("meshes\\" + path) in names, "缺失预刷模型：" + path)
        return {
            "colors": len(set(r["variant"] for r in self.items)),
            "items": len(self.items),
            "armorAddons": len(self.writer.groups[b"ARMA"]),
            "textureSets": len(self.writer.groups[b"TXST"]),
            "dds": len(seen),
            "maps": dict(Counter(v["role"] for v in a.tex.info.values())),
            "convertedModels": len(self.route.manifest),
            "alternateLinks": links,
            "modelReferences": checked,
            "distinctModels": len(models),
            "sharedBS": len(self.projects),
            "bsFiles": sources,
            "physics": physics,
            "light": bool(self.items and (a.src.light if self.merged else self.writer.n <= 0x1000)),
            "isolatedBuild": a.bs.built,
            "verified": True,
        }


def report_files(a, d):
    dump(d / "分析.json", a.report())
    dump(d / "映射.json", a.profile())
    with (d / "材质对应.csv").open("w", encoding="utf-8-sig", newline="") as h:
        writer = csv.writer(h)
        writer.writerow(
            [
                "配色编号",
                "方案",
                "状态",
                "物品",
                "模型",
                "网格名",
                "索引",
                "原贴图",
                "GLB 部件与材质",
                "匹配",
                "V 翻转",
                "依据",
            ]
        )
        for v in a.variants:
            for uid, s in a.slots.items():
                c = a.choice(v, uid)
                row = [
                    v.uid,
                    a.labels[v.uid],
                    a.status[v.uid]["state"],
                    s.label,
                    s.path,
                    s.sh.name,
                    s.sh.index,
                    s.base,
                    v.prims[c.ix].label if c.ix >= 0 else "",
                    "应用" if c.accepted else "保留" if c.manual else "待确认",
                    int(c.flip),
                    c.why,
                ]
                writer.writerow(
                    [
                        "'" + i
                        if isinstance(i, str) and i.startswith(("=", "+", "-", "@", "\t", "\r"))
                        else i
                        for i in row
                    ]
                )
    if getattr(a.bs, "buildlog", ""):
        (d / "BodySlide.log").write_text(a.bs.buildlog, encoding="utf-8-sig")


def destination(a, title):
    need(str(a.cfg.output).strip(), "未选择输出目录")
    root = a.assets.external_path(a.cfg.output)
    root.mkdir(parents=True, exist_ok=True)
    name = a.tag + "_" + title + datetime.now().strftime("_%Y%m%d_%H%M%S")
    target = root / name
    i = 1
    while target.exists():
        i += 1
        target = root / (name + "_" + str(i))
    return target


def export(a, scan=False):
    # Private NIFs exist only while staging this particular export. Never keep
    # pointers to removed files when a user cancels, edits, or exports again.
    previous = a.assets.outputs.copy()
    try:
        return _export(a, scan)
    finally:
        for path in a.assets.outputs.keys() - previous.keys():
            a._cache.pop(path, None)
        a.assets.outputs.clear()
        a.assets.outputs.update(previous)


def _export(a, scan=False):
    target = destination(a, "分析" if scan else "成品")
    with tempfile.TemporaryDirectory(
        prefix="CF_pack_", dir=target.parent, ignore_cleanup_errors=True
    ) as tmp:
        dest = Path(tmp) / "result"
        dest.mkdir()
        a.tex.bakes.clear()
        a.artist.generated.clear()
        a.tex.paths.clear()
        a.tex.info.clear()
        if not scan:
            stage = Path(tmp) / "stage"
            stage.mkdir()
            patch = Patch(a, stage)
            projects = patch.make()
            name = (
                "01_MO2_"
                + a.tag
                + ("_Merged.zip" if patch.merged else ".zip" if patch.items else "_BS_Only.zip")
            )
            archive = dest / name
            a.check()
            a.log("生成 MO2 安装包并逐文件回读")
            zipped(stage, archive, a.check)
            validation = patch.validate(archive)
            if a.cfg.archive_bs:
                a.log("保存单套 BodySlide 源工程")
                backup = Path(tmp) / "BS"
                snapshot(a, backup, projects)
                bszip = dest / "共用BS工程_仅备份.zip"
                zipped(backup, bszip, a.check)
                with zipfile.ZipFile(bszip) as z:
                    a.bs.validate_sources(z, projects, backup=True)
            if a.cfg.sam and patch.items:
                from .sam import emit

                validation["sam"] = emit(a, patch, Path(tmp) / "sam", dest)
            if patch.items:
                try:
                    from .preview import render

                    validation["previews"] = render(a, patch, dest)
                except Exception as exc:
                    a.check()
                    a.warn("预览未生成：" + str(exc))
            report = {
                "version": 2,
                "install": name,
                "plugin": patch.outname if patch.items else None,
                "pluginMode": "merge" if patch.merged else "patch" if patch.items else "bs_only",
                "merged": patch.merged,
                "merge": patch.writer.stats if patch.merged else None,
                "required": a.src.name,
                "sourceLight": a.src.light,
                "sourceFormat": a.src.format,
                "outfitMasters": list(a.src.override_masters),
                "patchFormat": a.src.format
                if patch.merged
                else ("ESP（ESL 标记）" if validation["light"] else "常规 ESP")
                if patch.items
                else None,
                "patchMasters": patch.writer.masters if patch.items else [],
                "group": a.bs.group,
                "stats": validation,
                "items": patch.items,
                "sharedBS": [
                    {
                        "name": p.name,
                        "output": p.out,
                        "type": p.kind,
                        "sliders": len(p.node.findall("Slider")),
                    }
                    for p in projects
                ],
                "textures": a.tex.info,
                "converted": patch.route.manifest,
                "materialPaths": [
                    {"variant": v, "slot": u, "tx": paths} for (v, u), paths in patch.material_paths.items()
                ],
                "warnings": a.warnings,
            }
            dump(dest / "生成与校验.json", report)
            guide = [
                "服装补色结果    /    ColorForge SSE",
                "",
                "保留原 Mod 和它的依赖。在 MO2 中安装 " + name + "，左侧优先级放在原包之后。",
                (
                    f"合并副本与原插件同名 {a.src.name}。右侧只保留原来的一个插件和原加载位置，无需新增插件。"
                    f"本次新增 {patch.writer.stats['addedRecords']} 条记录，原有编号和标记不变，校验已通过。"
                    if patch.merged
                    else ""
                ),
                (
                    "新增 "
                    + report["patchFormat"]
                    + "，请让 "
                    + patch.outname
                    + " 排在 "
                    + a.src.name
                    + " 后。"
                    if patch.items and not patch.merged
                    else "同名覆盖仅作用于本次分析的版本。更新原 Mod 后请从新版本重新生成。停用此输出包即可恢复原文件。"
                    if patch.merged
                    else "本次仅输出共用 BS 数据，没有新增 ESP。"
                ),
                "原插件为 "
                + a.src.format
                + "。原文件及其 FormID 保持不变。"
                + (
                    "请一并保留 " + "、".join(a.src.override_masters) + "。"
                    if a.src.override_masters
                    else ""
                ),
                "主安装包已包含分组、OSP 和工程所需的本地 ShapeData。请保留原有的身体与滑块依赖。",
                "从 MO2 启动 BodySlide，按组 "
                + a.bs.group
                + " 过滤，选择自己的预设并批量生成一次。建议勾选 Build Morphs。",
                (
                    "已另附预刷模型，基于 " + getattr(a.bs, "presetname", "原工程默认值") + "。"
                    if a.cfg.bundle_meshes
                    else "未附带常规预刷模型。请用上述分组生成适合自己体型的模型。"
                ),
                "如有“共用BS工程_仅备份.zip”，仅供单独编辑，无需安装。",
                (
                    "新增物品沿用原装备槽位。材质与图案按方案导出。"
                    f"可用物品获取工具在 {patch.outname} 下查找新增物品。未改锻造、商店或掉落。"
                    if patch.items
                    else "仅整理工程，游戏中仍使用原装备。"
                ),
                "改用其他配色组合重新生成时，先在干净存档测试。替换旧补丁前卸下旧装备并备份存档。不要同时安装不同批次的同名插件。",
                "仅完成离线校验。需要游戏内确认穿戴、物品栏、物理和透明度。",
                "",
                f"新增 {validation['colors']} 套配色 · {len(patch.items)} 件装备 · 共用 {len(projects)} 个 BS 输出 · {validation['dds']} 张 DDS",
                "全组只刷一次。每个不同的穿戴模型保留对应滑块，颜色间共用同一输出路径。",
                "",
            ]
            physics = validation["physics"]
            if physics["packed"] or physics["external"]:
                guide += [
                    "",
                    "SMP 物理文件",
                    "原 Mod 仍需启用，用于提供原始模型、贴图和其他依赖。角色动态效果需要可用的 FSMP。",
                ]
                guide += ["已随主包校验  " + path for path in physics["packed"]]
                guide += ["未随主包提供，请核对依赖  " + path for path in physics["external"]]
                guide.append("")
            if patch.merged:
                guide += [
                    "不要同时启用由同一份原件生成的独立补丁或另一份同名合并包。保留所有配色时请一起导出。",
                    "更换合并包可能改变新增记录的编号。请先备份存档，并卸下旧装备。原插件的既有编号保持不变。",
                    "原文件 SHA-256  " + a.src.sha,
                    "合并后 SHA-256  " + patch.writer.stats["mergedSHA256"],
                ]
            if patch.route.manifest:
                guide += [
                    "本批次有独立着色器工程，转换后的形状使用单独的共用 NIF 和 BS 路径。请保留补丁内的工程与贴图。"
                ]
            if a.cfg.pbr_mode == "convert" or a.pbr_maps.linked or any(t.sh.pbr for t in a.slots.values()):
                guide += [
                    "True PBR 的显示需要 Community Shaders 与对应的 True PBR 功能。普通材质转换只处理可兼容的网格。"
                ]
            if validation.get("sam", {}).get("archive"):
                guide += ["可选 SAM 资源包需要 RaceMenu 和 Screen Archer Menu。图层表见独立说明。", ""]
            elif a.cfg.sam and patch.items:
                guide += ["没有待添加的 SAM 路径，未另存染色包。请查阅下方提醒。", ""]
            guide += ["配色清单"] + [
                f"{a.labels[v.uid]}   {a.status[v.uid]['state']}   "
                + ("已勾选" if a.chosen[v.uid] else "未勾选")
                for v in a.variants
            ]
            guide += ["", "共用工程"] + [p.name + "   →   " + p.out + "   " + p.kind for p in projects]
            guide += ["", "新增装备"] + [row["form"] + "   " + row["name"] for row in patch.items]
            if a.warnings:
                guide += ["", "需留意"] + a.warnings
            (dest / "安装与物品清单.txt").write_text("\n".join(guide), encoding="utf-8-sig")
        report_files(a, dest)
        a.check()
        # Destination uses its parent's normal user ACL even if the private temp has restricted ACLs.
        final_stage = target.parent / (".cf_export_" + uuid.uuid4().hex)
        try:
            shutil.copytree(dest, final_stage, copy_function=shutil.copyfile)
            if not scan and patch.merged:
                patch.writer.check_input()
            a.check()
            final_stage.rename(target)
        finally:
            if final_stage.is_dir():
                shutil.rmtree(final_stage, ignore_errors=True)
    a.log("完成 · " + str(target))
    return target
