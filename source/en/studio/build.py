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
            need(src.stat().st_size == i.file_size, "Incomplete ZIP entry: " + i.filename)
            with z.open(i) as reader, src.open("rb") as fp:
                while buf := reader.read(1024**2):
                    need(buf == fp.read(len(buf)), "Archive verification failed for " + i.filename)


def snapshot(a, dest, projects):
    a.bs.write_sources(dest / BS, projects, backup=True)
    (dest / "Backup Readme.txt").write_text(
        "Shared BodySlide source backup. Each output appears once. Keep the original mod for the game plugin, textures, skeleton and physics.\n"
        "Use a separate BodySlide working folder. Avoid loading duplicate projects. Regular installation needs only the mod and the MO2 package.\n"
        "Keep any external slider dependencies such as 3BA.\n",
        encoding="utf-8-sig",
    )


class Patch:
    def __init__(self, a, dest):
        self.a = a
        self.c = a.cfg
        self.dest = dest
        need(self.c.plugin_mode in ("patch", "merge"), "Export mode must be patch or merge")
        self.merged = self.c.plugin_mode == "merge" and any(a.chosen.values())
        self.writer = MergeWriter(a.assets, a.src, a.tag, a.check) if self.merged else Writer(a.src, a.tag)
        self.outname = a.src.name if self.merged else a.tag + ".esp"
        if not self.merged:
            need(
                self.outname.casefold() not in {p.casefold() for p in self.writer.masters},
                "The patch would have the same name as a master. Change the prefix in Advanced settings.",
            )
        else:
            a.log(f"Merging into a copy of {self.outname} · {self.writer.layout.free} free IDs")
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
                self.a.warn("Duplicate shape names detected. Matching by index in " + path)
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
                    self.a.warn(
                        "Some source shapes are hidden after the rebuild: "
                        + path
                        + " / "
                        + ", ".join(sorted(missing))
                    )
                repl[no] = new
                evidence[no] = expected
                if self.route.path(path) != path:
                    redirects[no] = self.route.path(path)
        return repl, evidence, redirects

    def create_item(self, f, v):
        if self.c.resolution >= 1024:
            self.a.log("Building materials · " + self.a.labels[v.uid] + " / " + f.label)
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
        need(full not in self.writer.keys, "Duplicate item name. Rename the color or uncheck it: " + full)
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
            self.a.warn("No matching inventory model. Keeping the original for " + f.label)
        if b"VMAD" in item.d:
            self.a.warn(
                "Original script retained. Verify in game if it checks a specific item ID: " + f.label
            )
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
        need(
            len(set(labels)) == len(labels) and all(labels),
            "Give each selected color a unique, nonempty name",
        )
        families = [f for f in a.families if f.id not in a.exclude]
        need(families, "Keep at least one outfit part")
        for i, v in enumerate(requested):
            a.check()
            a.log(f"Building color {i + 1}/{len(requested)} · " + a.labels[v.uid])
            prev = len(self.items)
            for f in families:
                a.check()
                uncertain = [uid for uid in f.slots if uid in a.status[v.uid]["review"]]
                if uncertain:
                    msg = ", ".join(a.slots[uid].sh.name for uid in uncertain[:10])
                    need(
                        a.cfg.partial,
                        f"Review {a.labels[v.uid]} / {f.label} materials: {msg}. You can also enable Keep unmatched materials.",
                    )
                    a.warn(
                        a.labels[v.uid]
                        + " / "
                        + f.label
                        + " keeps original materials for unmatched shapes: "
                        + msg
                    )
                if not any(a.choice(v, uid).accepted for uid in f.slots):
                    continue
                self.create_item(f, v)
            need(
                len(self.items) > prev,
                a.labels[v.uid] + " has no items to export. Check material matches and selected parts.",
            )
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
            a.log("No new colors. Preparing shared BodySlide data only.")
        for p, n in sorted(self.fallbacks):
            a.warn("No reliable match for an extra mesh. Keeping the original for " + p + " / " + n)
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
            a.warn("New records exceed the conservative light plugin range. Using a regular ESP.")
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
                need(plugin_names == [self.outname], "Plugin count or filename mismatch")
                data = z.read(self.outname)
                recs = list(walk(data))
                head = recs.pop(0)
                need(
                    [txt(n) for k, n in head.fs if k == b"MAST"] == self.writer.masters,
                    "Master list mismatch",
                )
                if self.merged:
                    self.writer.verify(data, z)
                    recs = [r for r in recs if r.fid in self.writer.assigned]
                    need({r.fid for r in recs} == self.writer.assigned, "Missing merged records")
                    if self.writer.strings:
                        for r in recs:
                            if r.kind == b"ARMO":
                                need(
                                    len(r.d.get(b"FULL", b"")) == 4
                                    and u(r.d[b"FULL"]) in self.writer.added,
                                    "A new item has no localized string",
                                )
                else:
                    need(
                        u(head.d[b"HEDR"], 4) == len(recs) + len({r.kind for r in recs}),
                        "Incorrect record count",
                    )
                byid = {r.fid: r for r in recs}
                need(
                    len(byid) == len(recs) and len(set(r.ed for r in recs)) == len(recs),
                    "Duplicate FormID or EditorID",
                )
                need(
                    all(
                        r.fid >> 24 == len(self.writer.masters)
                        and 0x800
                        <= (r.fid & 0xFFFFFF)
                        < (self.writer.layout.limit + 1 if self.merged else self.writer.n)
                        for r in recs
                    ),
                    "Record ID out of range",
                )
                if not self.merged:
                    need(
                        bool(head.flags & 0x200) == (self.writer.n <= 0x1000),
                        "ESL flag does not match the patch record count",
                    )

                def prior(fid, kind):
                    if self.merged:
                        return self.writer.can_reference(fid, kind)
                    return fid >> 24 < len(self.writer.masters)

                need(
                    not head.flags & 0x200 or max(r.fid & 0xFFFFFF for r in recs) <= 0xFFF,
                    "ESL ID out of range",
                )
                for r in recs:
                    a.check()
                    if r.kind == b"TXST":
                        need(r.textures[0] in a.tex.info, "Generated base texture missing")
                        for n, texname in enumerate(r.textures):
                            if not texname:
                                continue
                            if texname not in a.tex.info:
                                if not a.assets.texture(texname):
                                    a.warn("Retaining external material " + texname)
                                continue
                            path = "textures\\" + texname
                            info = a.tex.info[texname]
                            need(
                                n
                                == {"base": 0, "normal": 1, "rmaos": 2, "environment": 2, "glow": 3}[
                                    info["role"]
                                ],
                                "Incorrect TXST texture slot",
                            )
                            need(key(path) in names, "Missing generated DDS file " + path)
                            if path not in seen:
                                b = z.read(names[key(path)])
                                checkdds(b, info["dxgi"] == 98)
                                need(digest(b) == info["sha256"], "DDS checksum mismatch")
                                seen.add(path)
                        continue
                    if r.kind == b"ARMO":
                        need(
                            all(
                                t in byid and byid[t].kind == b"ARMA" or prior(t, b"ARMA") for t in r.links
                            ),
                            "Broken armor reference",
                        )
                        need(any(t in byid for t in r.links), "Armor does not reference a new armor addon")
                    for no, path, alts in r.models():
                        if no not in self.expected[r.fid]:
                            continue
                        model = a.mesh(path)
                        models.add(path)
                        if path.lower().endswith("_1.nif"):
                            low = a.mesh(paired_name(path, 0))
                            need(
                                [s.name for s in model] == [s.name for s in low],
                                "Shape indices differ between weight meshes: " + path,
                            )
                        for (name, j), tx in alts.items():
                            need(
                                j < len(model) and model[j].name == name,
                                "Incorrect alternate texture index or shape name: " + path + " / " + name,
                            )
                            if tx in byid:
                                need(
                                    byid[tx].kind == b"TXST" and not model[j].protected,
                                    "Unexpected alternate texture type or body mesh override",
                                )
                                links += 1
                            else:
                                need(prior(tx, b"TXST"), "Broken alternate texture reference")
                        expected = self.expected[r.fid][no]
                        need(
                            all(alts.get(pair) == tid for pair, tid in expected.items()),
                            "Material binding verification failed for " + path,
                        )
                        checked += 1
                need(
                    len(self.items) == sum(r.kind == b"ARMO" for r in recs),
                    "Item count differs from the manifest",
                )
                need(len(seen) == len(a.tex.info), "Unreferenced DDS found")
            sources = a.bs.validate_sources(z, self.projects)
            physics = self.physics.validate(z)
            if a.cfg.bundle_meshes:
                for pr in self.projects:
                    for path in {pr.out, paired_name(pr.out, 0)}:
                        need(key("meshes\\" + path) in names, "Built mesh missing: " + path)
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
    dump(d / "Analysis.json", a.report())
    dump(d / "Mapping.json", a.profile())
    with (d / "MaterialMatches.csv").open("w", encoding="utf-8-sig", newline="") as h:
        writer = csv.writer(h)
        writer.writerow(
            [
                "Color ID",
                "Design",
                "Status",
                "Item",
                "Model",
                "Mesh",
                "Index",
                "Source texture",
                "GLB part and material",
                "Match",
                "Flip V",
                "Reason",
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
                    "Apply" if c.accepted else "Keep" if c.manual else "Unconfirmed",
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
    need(str(a.cfg.output).strip(), "Choose an output folder")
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
    target = destination(a, "Scan" if scan else "Build")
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
            a.log("Packaging for MO2 and verifying every file")
            zipped(stage, archive, a.check)
            validation = patch.validate(archive)
            if a.cfg.archive_bs:
                a.log("Saving shared BodySlide source projects")
                backup = Path(tmp) / "BS"
                snapshot(a, backup, projects)
                bszip = dest / "Shared_BS_Backup_Only.zip"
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
                    a.warn("No preview generated: " + str(exc))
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
                else ("ESP (ESL flag)" if validation["light"] else "Regular ESP")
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
            dump(dest / "BuildReport.json", report)
            guide = [
                "Outfit color export    /    ColorForge SSE",
                "",
                "Keep the original mod and all dependencies. Install "
                + name
                + " through MO2 and place it after the source mod in the left pane.",
                (
                    f"The merged copy keeps the original filename {a.src.name}. Keep that single plugin in its original load position in the right pane. No extra plugin slot is needed. "
                    f"Added {patch.writer.stats['addedRecords']} records. Original IDs and flags have been verified."
                    if patch.merged
                    else ""
                ),
                (
                    "Added "
                    + report["patchFormat"]
                    + ". Load "
                    + patch.outname
                    + " after "
                    + a.src.name
                    + "."
                    if patch.items and not patch.merged
                    else "This overlay is for the scanned version only. Rebuild after updating the mod. Disable the overlay to restore the original plugin."
                    if patch.merged
                    else "Only shared BodySlide data was exported. No ESP was added."
                ),
                "Original plugin format: "
                + a.src.format
                + ". The original file and FormIDs are unchanged. "
                + (
                    "Also keep " + ", ".join(a.src.override_masters) + ". "
                    if a.src.override_masters
                    else ""
                ),
                "The main ZIP includes the group, OSP files and local ShapeData. Keep the original body and slider dependencies.",
                "Open BodySlide through MO2, filter by the group "
                + a.bs.group
                + " and batch build once with your preset. Enable Build Morphs if applicable.",
                (
                    "Includes built meshes based on "
                    + getattr(a.bs, "presetname", "Project defaults")
                    + ". "
                    if a.cfg.bundle_meshes
                    else "Standard prebuilt meshes are not included. Build the group above with your preferred preset."
                ),
                "If present, Shared_BS_Backup_Only.zip is for separate editing. Leave it uninstalled.",
                (
                    "New items keep the original equipment slots. Materials and patterns follow your designs. "
                    f"Use an item browser to find the new items under {patch.outname}. Crafting, vendors and drops are unchanged."
                    if patch.items
                    else "Only projects were exported. Use the original items in game."
                ),
                "Test a new color selection on a clean save. Unequip old items and back up your save first. Use only one build of each plugin at a time.",
                "Offline verification only. Check equipped items, inventory, physics and transparency in game.",
                "",
                f"Added {validation['colors']} colors · {len(patch.items)} items · {len(projects)} shared BS outputs · {validation['dds']} DDS files",
                "Batch build the group once. Each distinct wearable model keeps its own sliders. All colors share the same output paths.",
                "",
            ]
            physics = validation["physics"]
            if physics["packed"] or physics["external"]:
                guide += [
                    "",
                    "SMP physics files",
                    "Keep the source mod enabled for original meshes, textures and dependencies. SMP requires a working FSMP installation.",
                ]
                guide += ["Verified in the main package  " + path for path in physics["packed"]]
                guide += ["Not bundled, check dependencies  " + path for path in physics["external"]]
                guide.append("")
            if patch.merged:
                guide += [
                    "Disable any separate patch or other merged copy from this source. Export all the colors you want together.",
                    "Changing the merged copy can change new IDs. Back up your save and unequip old items first. Original FormIDs are preserved.",
                    "Original SHA-256  " + a.src.sha,
                    "Merged SHA-256  " + patch.writer.stats["mergedSHA256"],
                ]
            if patch.route.manifest:
                guide += [
                    "This build includes separate shader projects. Converted shapes use their own shared NIF and BS paths. Keep the included projects and textures."
                ]
            if a.cfg.pbr_mode == "convert" or a.pbr_maps.linked or any(t.sh.pbr for t in a.slots.values()):
                guide += [
                    "True PBR rendering requires Community Shaders with True PBR. Only compatible meshes can be converted."
                ]
            if validation.get("sam", {}).get("archive"):
                guide += [
                    "The optional SAM package needs RaceMenu and Screen Archer Menu. See its separate layer guide.",
                    "",
                ]
            elif a.cfg.sam and patch.items:
                guide += ["No new SAM paths to add. No dye package was written. See the notes below.", ""]
            guide += ["Colors"] + [
                f"{a.labels[v.uid]}   {a.status[v.uid]['state']}   "
                + ("Checked" if a.chosen[v.uid] else "Unchecked")
                for v in a.variants
            ]
            guide += ["", "Shared projects"] + [
                p.name + "   →   " + p.out + "   " + p.kind for p in projects
            ]
            guide += ["", "New items"] + [row["form"] + "   " + row["name"] for row in patch.items]
            if a.warnings:
                guide += ["", "Notes"] + a.warnings
            (dest / "Installation and Items.txt").write_text("\n".join(guide), encoding="utf-8-sig")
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
    a.log("Done · " + str(target))
    return target
