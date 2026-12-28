from pathlib import Path
from dataclasses import dataclass, field
from collections import defaultdict
import json, tempfile, re, os
import numpy as np
from .files import Assets, Problem, need, key, slug, digest
from .scene import collect
from .match import auto_assign, Choice, uv_id
from .tes import Source
from .pbrconfig import LinkedMaps
from .bs import Body, autodetect, paired_name
from .tex import Textures, comparison, pixels, encode
from .nif import shapes
from . import looks


@dataclass
class Config:
    mod: str
    inputs: list
    output: str
    plugin: str = ""
    bodyslide: str = ""
    preset: str = ""
    resolution: int = 2048
    alpha: str = "original"
    bundle_meshes: bool = False
    partial: bool = False
    no_build: bool = False
    archive_bs: bool = True
    sam: bool = False
    prefix: str = ""
    select: list = field(default_factory=list)
    force: bool = False
    pbr_mode: str = "auto"
    plugin_mode: str = "patch"


@dataclass
class Slot:
    uid: str
    path: str
    sh: object
    base: str
    label: str
    tx: tuple = ()
    body: str = ""
    alternate_body: bool = False


@dataclass
class Family:
    id: str
    label: str
    base: object
    items: list
    paths: list
    slots: list


def stem_name(s):
    return re.sub(r"(?:（[^（）]{1,22}）|\([^()]{1,22}\)|\[[^\[\]]{1,14}\])$", "", s).strip()


def recommended_name(group):
    names = [r.full for r in group]
    clean = [stem_name(n) for n in names]
    if len(names) > 1 and len(set(clean)) == 1:
        return clean[0]
    if len(names) > 1:
        first = min(names, key=len)
        if all(n.startswith(first) or n.endswith(first) for n in names):
            return first
        toks = [re.split(r"([·|/_\-])", n) for n in names]
        if len({len(t) for t in toks}) == 1 and len(toks[0]) >= 3:
            y = [values[0] if len(set(values)) == 1 else "" for values in zip(*toks)]
            result = re.sub("([·|/_-]){2,}", r"\1", "".join(y)).strip(" ·|/_-")
            if result:
                return result
    return names[0]


def alt_for(alts, sh):
    pair = (sh.name, sh.index)
    if pair in alts:
        return alts[pair]
    seen = [i for (nm, _), i in alts.items() if nm == sh.name]
    return seen[0] if len(seen) == 1 else None


class Project:
    def __init__(self, config, log=print, check=lambda: None):
        self.cfg = config
        self.log = log
        self.check = check
        self.tmp = tempfile.TemporaryDirectory(prefix="CF_", ignore_cleanup_errors=True)
        self.temp = Path(self.tmp.name)
        self.warnings = []
        self.families = []
        self.slots = {}
        self.chosen = {}
        self.status = {}
        self.labels = {}
        self.skipped = []
        self._cache = {}
        self.matches = {}
        self.exclude = set()
        self.channels = {}

    def close(self):
        self._cache.clear()
        if hasattr(self, "tex"):
            self.tex.clear_cache()
        if hasattr(self, "artist"):
            self.artist.clear()
        self.tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def warn(self, s):
        if s not in self.warnings:
            self.warnings.append(s)

    def mesh(self, path):
        k = key(path)
        if k not in self._cache:
            p = self.assets.model(path)
            if not p:
                return []
            try:
                self._cache[k] = shapes(p.read_bytes())
            except Exception as e:
                raise Problem("读取模型失败：" + path + "\n" + str(e)) from e
        return self._cache[k]

    def tx(self, sh, alts):
        k = alt_for(alts, sh)
        if k is None:
            return self.pbr_maps.resolve(sh.tx, sh), None
        tx = self.src.recs.get(k)
        need(
            tx and tx.kind == b"TXST",
            "替换材质引用了未提供的主文件 TXST，无法确认 " + sh.name + " 0x%08X" % k,
        )
        return self.pbr_maps.resolve(tx.textures, sh), tx

    def paths(self, item, main=True):
        for arm in self.src.arms(item):
            for no, path, alts in arm.models():
                if main and no not in ("3", "2"):
                    continue
                if self.bs.blocked(path) or not (self.bs.find(path) or self.assets.model(path)):
                    continue
                yield arm, no, path, alts

    def item_slots(self, item):
        for arm, no, path, alts in self.paths(item):
            for s in self.mesh(path):
                if s.protected:
                    continue
                tx, old = self.tx(s, alts)
                if tx[0]:
                    self.channels[item.fid, key(path), s.index] = tx
                    yield path, self.pbr_maps.view(s, tx), tx[0]

    def discover(self):
        families = defaultdict(list)
        by_path = {}
        by_geo = {}
        by_name = {}
        for item in self.src.items:
            self.check()
            parts = list(self.paths(item))
            pnames = tuple(key(x[2]) for x in parts)
            if not parts:
                self.skipped.append(item.full)
                for arm in self.src.arms(item):
                    for no, path, _ in arm.models():
                        if no not in ("2", "3"):
                            continue
                        same = [
                            p.out
                            for p in self.bs.projects.values()
                            if key(Path(p.out).name) == key(Path(path).name)
                        ]
                        if same:
                            self.warn(
                                "模型与 BS 输出的目录不一致，未自动跨体型套用：" + path + "  /  " + same[0]
                            )
                continue
            scope = (item.slot, item.d.get(b"EITM"), item.d.get(b"ETYP"))
            identity = (scope, pnames)
            geometry = (
                scope,
                tuple(
                    tuple(
                        (s.name, len(s.verts), digest(s.verts.tobytes() + s.uv.tobytes()))
                        for s in self.mesh(path)
                    )
                    for _, _, path, _ in parts
                ),
            )
            label = (scope, stem_name(item.full))
            # Same model path, identical geometry, or color suffix with strong geometric overlap.
            old = by_path.get(identity) or by_geo.get(geometry)
            if not old and label in by_name:
                other = by_name[label]
                a = {uv_id(s) for _, s, _ in self.item_slots(item) if len(s.uv)}
                b = {uv_id(s) for _, s, _ in self.item_slots(families[other][0]) if len(s.uv)}
                if a and b and len(a & b) / min(len(a), len(b)) >= 0.50:
                    old = other
            family = old or f"a{item.fid:08X}"
            families[family].append(item)
            by_path[identity] = family
            by_geo[geometry] = family
            by_name[label] = family
        for uid, items in families.items():
            base = min(
                items,
                key=lambda r: (
                    -len(list(self.item_slots(r))),
                    sum(len(a) for _, _, _, a in self.paths(r)),
                    r.fid,
                ),
            )
            label = recommended_name([base] + [r for r in items if r != base])
            ids = []
            paths = []
            roles = defaultdict(set)
            alternate = {}
            for arm in self.src.arms(base):
                by_role = {
                    no: key(path)
                    for no, path, _ in arm.models()
                    if no in ("2", "3") and not self.bs.blocked(path) and self.assets.model(path)
                }
                for no, path in by_role.items():
                    roles[path].add(no)
                if len(set(by_role.values())) == 2:
                    # Keep the first declared body for this ARMA in the combined view.
                    # The alternative remains selectable in isolation and in export.
                    alternate[by_role["3"]] = by_role["2"]
            for path, sh, tex in self.item_slots(base):
                if not self.assets.texture(tex):
                    self.warn("原包缺少底色，保留该部件：" + tex)
                    continue
                ident = (
                    uid + "_" + digest((key(path) + "\0" + sh.name + "\0" + str(sh.index)).encode())[:12]
                )
                if ident in ids:
                    continue
                self.slots[ident] = Slot(
                    ident,
                    path,
                    sh,
                    tex,
                    label,
                    self.channels[base.fid, key(path), sh.index],
                    "男款" if roles[key(path)] == {"2"} else "女款" if roles[key(path)] == {"3"} else "",
                    key(path) in alternate and roles[key(path)] == {"3"},
                )
                ids.append(ident)
                if path not in paths:
                    paths.append(path)
            if ids:
                # If only one body has a readable colour atlas, never hide that body.
                editable = {key(path) for path in paths}
                for u in ids:
                    t = self.slots[u]
                    if t.alternate_body and alternate[key(t.path)] not in editable:
                        t.alternate_body = False
                if any(self.slots[u].alternate_body for u in ids):
                    self.warn(
                        "男女模型各自保留。整套预览默认显示第一种可用模型，其他模型可在组件列表中独显。"
                    )
                self.families.append(Family(uid, label, base, items, paths, ids))
        # Color suffixes without separators (e.g. 丝袜黑 / 丝袜蓝) must not erase the part name.
        taken = set()
        common = [f.label for f in self.families]
        for f in self.families:
            if common.count(f.label) > 1 or f.label in taken:
                name = os.path.commonprefix([r.full for r in f.items]).rstrip(" ·|/_-（([")
                if not name or name in taken or name == f.label:
                    name = f.base.full
                if name in taken:
                    name += f" · {f.base.fid & 0xFFFFFF:06X}"
                f.label = name
                for u in f.slots:
                    self.slots[u].label = name
            taken.add(f.label)
        need(self.slots, "没有可用的服装网格。请确认 ESP、BodySlide 工程、模型和贴图是否属于同一整套 Mod")
        if self.skipped:
            self.warn("未找到这些物品的本地穿戴模型，未纳入：" + "、".join(self.skipped[:8]))

    def check_extra_models(self):
        # First-person and world models may exist without a project of their own.
        # A TXST index must refer to the same geometry at both weight endpoints.
        seen = set()
        for item in self.src.items:
            for rec in [*self.src.arms(item), item]:
                for no, path, _ in rec.models():
                    main = rec.kind == b"ARMA" and no in ("2", "3")
                    if (main and self.bs.built) or self.bs.blocked(path) or not self.assets.model(path):
                        continue
                    base = key(paired_name(path, 1))
                    if base in seen or not base.endswith("_1.nif"):
                        continue
                    seen.add(base)
                    self.check()

                    def layout(n):
                        return [
                            (s.name, len(s.verts), s.protected, s.shader, s.pbr)
                            for s in self.mesh(paired_name(path, n))
                        ]

                    if layout(0) != layout(1):
                        issue = (
                            ("穿戴模型" if main else "额外模型")
                            + "的体重端点缺失或形状、着色器不一致："
                            + path
                        )
                        self.bs.incompatible[base] = issue
                        self.warn("保留原外观。" + issue)

    def analyze(self):
        c = self.cfg
        need(
            not c.prefix or re.fullmatch("[A-Za-z0-9_]{1,32}", c.prefix),
            "补丁标识请使用最多 32 个英文字母、数字或下划线",
        )
        need(not (c.no_build and (c.preset or c.bundle_meshes)), "跳过重刷时无法使用体型预设或打包预刷模型")
        need(c.alpha in ("original", "auto", "glb"), "透明通道模式无效")
        need(c.resolution in (256, 512, 1024, 2048, 4096, 8192), "无效输出分辨率")
        self.assets = Assets(c.mod, self.temp, self.log, self.check, c.plugin)
        for warning in self.assets.warnings:
            self.warn(warning)
        need(c.plugin_mode in ("patch", "merge"), "导出方式应为 patch 或 merge")
        self.src = Source(self.assets)
        from .merge import describe

        self.merge_info = describe(self.assets, self.src, self.check)
        self.pbr_maps = LinkedMaps(self.assets, self.warn)
        if self.src.override_masters:
            self.warn(
                "已读取体型补丁及同目录的服装主文件 "
                + "、".join(self.src.override_masters)
                + "。仅为补丁提供的穿戴模型换色，其他种族或体型沿用原外观。请同时保留两者及依赖。"
            )
        if self.src.invalid_light_ids:
            self.warn(
                f"原插件有 {len(self.src.invalid_light_ids)} 条装备或材质记录超出 ESL 编号范围。请先用 xEdit 核查原插件，本工具不会改写主文件。"
            )
        self.tag = (
            "CF_"
            + slug(c.prefix or Path(self.src.name).stem)
            + "_"
            + digest(self.src.name.casefold().encode())[:6]
        )
        self.log(f"读取 {self.src.name} · {len(self.src.items)} 条装备记录")
        need(c.pbr_mode in ("auto", "convert"), "未知 PBR 模式")
        self.variants = collect(c.inputs, self.log, self.check) if c.inputs else []
        self.labels = {v.uid: v.key for v in self.variants}
        self.log(
            "找到 " + str(len(self.variants)) + " 个配色候选"
            if self.variants
            else "仅使用 Mod · 准备全白自定义方案"
        )
        self.bs = Body(self.assets, self.tag, self.log, self.check, self.warn)
        refs = {path for item in self.src.items for _, _, path, _ in self.paths(item)}
        need(
            refs,
            "没有找到插件所指向的穿戴模型或匹配的 OSP。若使用 UBE 等独立体型，请在高级设置中指定对应的体型补丁，并保留同目录的服装主文件。",
        )
        # Only use an exact, local first-person OSP. Never invent a BS project for a
        # ground model, a vanilla arm or a different body type sharing the filename.
        refs.update(
            path
            for item in self.src.items
            for _, no, path, _ in self.paths(item, main=False)
            if no in ("4", "5") and self.bs.find(path)
        )
        self.bs.require(sorted(refs))
        exe = c.bodyslide or autodetect()
        need(not (c.preset or c.bundle_meshes) or exe, "预设与预刷打包需要指定 BodySlide 程序")
        self.bs.run(exe, c.preset, c.no_build)
        self.check_extra_models()
        self.tex = Textures(self.assets)
        self.discover()
        from .paint import Artist

        self.artist = Artist(self)
        self.log(f"识别 {len(self.families)} 个部件 · {len(self.slots)} 个可换色形状")
        self.matches = auto_assign(
            self.variants, {i: s.sh for i, s in self.slots.items()}, self.check, self.log
        )
        self.defaults = {k: dict(row) for k, row in self.matches.items()}
        self.log("核对已有配色及重复材质")
        if not self.variants:
            looks.first_white(self)
        self.evaluate()
        self.log("分析完毕 · 建议生成 " + str(sum(self.chosen.values())) + " 个配色")
        return self

    def choice(self, v, uid):
        return self.matches[v.uid][uid]

    def material(self, v, uid):
        c = self.choice(v, uid)
        return v.prims[c.ix].material if c.accepted else None

    def preview(self, v, uid):
        t = self.slots[uid]
        if v.design is not None:
            return self.artist.surface(v, uid, 128)["base"]
        c = self.choice(v, uid)
        mat = self.material(v, uid)
        if not mat:
            return self.tex.small(t.base)
        return self.tex.preview(mat, t.base, c.flip, self.cfg.alpha, t.sh.transform)

    def find_old(self, f, item):
        slots = list(self.item_slots(item))
        result = {}
        for uid in f.slots:
            t = self.slots[uid]
            hits = [
                tex
                for p, s, tex in slots
                if s.name == t.sh.name and (key(p) == key(t.path) or len(s.uv) == len(t.sh.uv))
            ]
            if len(set(hits)) != 1:
                hits = [
                    tex
                    for _, s, tex in slots
                    if re.sub("_(Sheer|Opaque)$", "", s.name) == re.sub("_(Sheer|Opaque)$", "", t.sh.name)
                ]
            if len(set(hits)) == 1 and self.assets.texture(hits[0]):
                result[uid] = hits[0]
        return result

    def evaluate(self, reset=True):
        existing = {f.id: [(r, self.find_old(f, r)) for r in f.items] for f in self.families}
        seen = {}
        for v in self.variants:
            self.check()
            if v.design is not None:
                looks.refresh(self, v)
                continue
            good = [uid for uid in self.slots if self.choice(v, uid).accepted]
            bad = [
                uid
                for uid in self.slots
                if not self.choice(v, uid).accepted and not self.choice(v, uid).manual
            ]
            signature = tuple(
                (uid, self.material(v, uid).signature, self.choice(v, uid).flip) for uid in good
            )
            families = []
            exact = []
            errors = []
            per = {}
            gamma = []
            for f in self.families:
                ok = [i for i in f.slots if i in good]
                if not ok:
                    continue
                families.append(f.id)
                scores = []
                for r, old in existing[f.id]:
                    pairs = []
                    for uid in ok:
                        if uid not in old:
                            continue
                        try:
                            t = self.slots[uid]
                            p = self.preview(v, uid)
                            e = comparison(self.tex.small(old[uid]), p, t.sh)
                            pairs.append(e)
                        except Problem as ex:
                            raise Problem(v.key + " / " + f.label + " / " + str(ex)) from ex
                    if pairs:
                        scores.append((len(ok) - len(pairs), np.mean(pairs), max(pairs), r.fid, pairs))
                if not scores:
                    continue
                missing, mean, peak, rid, pairs = min(scores)
                errors.extend(pairs)
                if mean > 4:
                    old = next(oo for rr, oo in existing[f.id] if rr.fid == rid)
                    for uid in ok:
                        if uid not in old:
                            continue
                        t = self.slots[uid]
                        x = pixels(self.tex.small(old[uid]), t.sh)[:, :3].astype("f4")
                        y = pixels(self.preview(v, uid), t.sh)[:, :3].astype("f4")
                        gamma.append(float(np.abs(x - encode(y / 255.0)).mean()))
                per[f.id] = {
                    "record": f"{rid:08X}",
                    "mean": round(float(mean), 2),
                    "peak": round(float(peak), 2),
                    "missing": missing,
                }
                if not missing and mean <= 5.5 and peak <= 12:
                    exact.append(f.id)
            mean = float(np.mean(errors)) if errors else 999
            peak = float(max(errors)) if errors else 999
            if not good:
                state = "无可用匹配"
            elif signature in seen:
                state = "与输入重复"
            elif families and len(exact) == len(families):
                state = "原包已有"
            elif families and mean <= 4.8 and peak <= 14 and len(errors) == len(good):
                state = "原包已有"
            elif len(gamma) >= 3 and mean > 15 and np.mean(gamma) < 11 and np.mean(gamma) < mean * 0.42:
                state = "疑似已有"
            elif bad:
                state = "需核对"
            elif mean < 11 and peak < 30:
                state = "疑似已有"
            else:
                state = "新增"
            info = dict(
                state=state,
                matched=len(good),
                total=len(self.slots),
                review=bad,
                items=families,
                same=exact,
                mean=round(mean, 2),
                peak=round(peak, 2),
                closest=per,
                duplicateOf=seen.get(signature, ""),
            )
            self.status[v.uid] = info
            if good:
                seen.setdefault(signature, v.uid)
            if reset:
                c = self.cfg
                self.chosen[v.uid] = bool(
                    (state in ("新增", "需核对") or c.force and good)
                    and (not c.select or v.uid in c.select or v.key in c.select)
                )

    def select_requested(self, explicit=False):
        if self.cfg.select:
            for name in self.cfg.select:
                need(
                    any(name in (v.uid, v.key, self.labels[v.uid]) for v in self.variants),
                    "没有找到所选方案 " + str(name),
                )
            for v in self.variants:
                self.chosen[v.uid] = (self.chosen[v.uid] or explicit or self.cfg.force) and any(
                    n in (v.uid, v.key, self.labels[v.uid]) for n in self.cfg.select
                )

    def profile(self):
        return {
            "schema": 2,
            "designs": [looks.dump_look(self, v) for v in self.variants if v.design is not None],
            "pbr_mode": self.cfg.pbr_mode,
            "plugin": self.src.name,
            "espSHA256": self.src.sha,
            "outfitMasterHashes": self.src.override_masters,
            "layout": self.layout(),
            "excludeItems": sorted(self.exclude),
            "variants": [
                {
                    "uid": v.uid,
                    "inputName": v.name,
                    "source": v.source,
                    "label": self.labels[v.uid],
                    "enabled": self.chosen[v.uid],
                    "mapping": {
                        uid: {"index": ch.ix, "flip": ch.flip}
                        for uid, ch in self.matches[v.uid].items()
                        if ch.manual
                    },
                }
                for v in self.variants
                if v.design is None
            ],
        }

    def layout(self):
        seen = {}

        def uv_fingerprint(p):
            k = id(p.uv)
            if k not in seen:
                seen[k] = digest(np.asarray(p.uv, dtype="<f4").tobytes())
            return seen[k]

        return digest(
            json.dumps(
                [
                    [(s.uid, s.sh.name, len(s.sh.uv), uv_id(s.sh)) for s in self.slots.values()],
                    [
                        [
                            v.source,
                            v.name,
                            [
                                (
                                    p.name,
                                    p.material.name,
                                    p.material.index,
                                    p.vertexcount,
                                    uv_fingerprint(p),
                                )
                                for p in v.prims
                            ],
                        ]
                        for v in self.variants
                        if v.design is None
                    ],
                ],
                ensure_ascii=False,
            ).encode()
        )

    def apply_profile(self, profile, root=None):
        previous = (
            self.variants,
            self.exclude,
            self.matches,
            self.labels,
            self.status,
            self.chosen,
            self.cfg.pbr_mode,
        )
        self.variants = list(self.variants)
        self.matches = dict(self.matches)
        self.labels = dict(self.labels)
        self.status = dict(self.status)
        self.chosen = dict(self.chosen)
        try:
            self._apply_profile(profile, root)
        except Exception:
            (
                self.variants,
                self.exclude,
                self.matches,
                self.labels,
                self.status,
                self.chosen,
                self.cfg.pbr_mode,
            ) = previous
            raise

    def _apply_profile(self, profile, root=None):
        for v in list(self.variants):
            if v.design is not None:
                looks.remove(self, v)
        need(
            profile.get("schema") in (1, 2)
            and profile.get("espSHA256") == self.src.sha
            and profile.get("outfitMasterHashes", {}) == self.src.override_masters
            and profile.get("layout") == self.layout(),
            "映射表与本次 Mod 或 GLB 结构不一致，已停止，避免错配。",
        )
        if len(profile.get("variants", [])) != len(self.variants):
            raise Problem("映射表方案数与输入不符")
        for v, row in zip(self.variants, profile["variants"]):
            need(
                v.uid == row["uid"]
                and isinstance(row.get("label"), str)
                and isinstance(row.get("enabled"), bool),
                "映射表字段不正确",
            )
            need(row["label"].strip() and not any(ord(c) < 32 for c in row["label"]), "无效的配色名称")
            need(isinstance(row.get("mapping", {}), dict), "映射表格式无效")
            for uid, x in row.get("mapping", {}).items():
                need(
                    uid in self.slots
                    and isinstance(x, dict)
                    and type(x.get("index")) is int
                    and -1 <= x["index"] < len(v.prims)
                    and type(x.get("flip", False)) is bool,
                    "映射表指向不存在的材质或形状",
                )
        excluded = set(profile.get("excludeItems", []))
        need(excluded < {f.id for f in self.families}, "配置包含未知物品或排除了全部物品")
        self.exclude = excluded
        self.matches = {k: dict(row) for k, row in self.defaults.items()}
        for v, row in zip(self.variants, profile["variants"], strict=True):
            need(v.uid == row["uid"], "映射表顺序错误")
            self.chosen[v.uid] = bool(row["enabled"])
            self.labels[v.uid] = str(row["label"]).strip()
            for uid, x in row.get("mapping", {}).items():
                i = int(x["index"])
                need(-1 <= i < len(v.prims) and uid in self.slots, "映射表指向不存在的材质或形状")
                self.matches[v.uid][uid] = Choice(
                    i, 1, bool(x.get("flip")), ("人工指定" if i >= 0 else "保留原材质"), True, True
                )
        if profile.get("schema") == 2:
            looks.recipe(
                self,
                {"looks": profile.get("designs", []), "pbr_mode": profile.get("pbr_mode", "auto")},
                root,
            )
        self.evaluate(reset=False)

    def report(self):
        return {
            "plugin": self.src.name,
            "sourceFormat": self.src.format,
            "sourceLight": self.src.light,
            "mergeInfo": self.merge_info,
            "outfitMasters": list(self.src.override_masters),
            "originalArmors": len(self.src.items),
            "masters": self.src.masters,
            "bodySlide": {
                "group": self.bs.group,
                "built": self.bs.built,
                "projects": len(self.bs.select),
                "recovered": sum(not p.osp for p in self.bs.select.values()),
                "modelResults": self.bs.results,
                "incompatible": list(self.bs.incompatible.values()),
            },
            "items": [
                dict(
                    id=f.id,
                    name=f.label,
                    originals=[r.full for r in f.items],
                    shared=f.paths,
                    slots=f.slots,
                )
                for f in self.families
            ],
            "slots": {
                uid: dict(
                    name=t.sh.name,
                    model=t.path,
                    index=t.sh.index,
                    base=t.base,
                    textures=list(t.tx),
                    truePBR=t.sh.pbr,
                    linkedPBR=t.sh.linked_pbr,
                    modelRole=t.body,
                    alternateBody=t.alternate_body,
                    canConvert=t.sh.can_convert,
                    shader=t.sh.shader,
                    glow=bool(t.sh.shader == 2),
                )
                for uid, t in self.slots.items()
            },
            "variants": [
                dict(
                    id=v.uid,
                    name=self.labels[v.uid],
                    source=v.source,
                    origin=v.origin,
                    enabled=self.chosen[v.uid],
                    info=self.status[v.uid],
                    mapping={
                        uid: {**ch.as_dict(), "material": v.prims[ch.ix].label if ch.ix >= 0 else ""}
                        for uid, ch in self.matches[v.uid].items()
                    },
                    candidates=[p.label for p in v.prims],
                )
                for v in self.variants
            ],
            "warnings": self.warnings,
        }
