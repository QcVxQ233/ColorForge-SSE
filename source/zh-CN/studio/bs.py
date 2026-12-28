"""BodySlide selection, recovery and isolated command line builds."""

from dataclasses import dataclass
from copy import deepcopy
import struct, re, os, json, time, subprocess, shutil
from pathlib import Path
from .files import Problem, need, key, safe_name, local, xml, dumpxml, meshpath, tool_root, respath, digest
from .nif import shapes, txt
from .physics import choose_project
import numpy as np
import xml.etree.ElementTree as ET

BS = Path("CalienteTools/BodySlide")


def autodetect():
    paths = []
    if os.environ.get("BODYSLIDE_EXE"):
        paths.append(Path(os.environ["BODYSLIDE_EXE"]))
    paths.extend([tool_root() / "BodySlide x64.exe", tool_root() / "BodySlide" / "BodySlide x64.exe"])
    defaults = respath("paths.json")
    if defaults.is_file():
        paths.extend(Path(p) for p in json.loads(defaults.read_text(encoding="utf-8-sig"))["bodyslide"])
    return next((str(p) for p in paths if p.is_file()), "")


def clean(text):
    name = safe_name((text or "").strip())
    return name.replace("/", "\\")


def getout(proj):
    folder = clean(proj.findtext("OutputPath"))
    f = proj.find("OutputFile")
    # Some projects rely on a space immediately before the weight suffix.
    suffix = ("_1" if f.get("GenWeights", "true").lower() in ("true", "1") else "") + ".nif"
    stem = proj.findtext("OutputFile")
    need(stem and stem.strip() and not any(c in stem for c in "/\\"), "工程输出文件名无效")
    return meshpath(folder + "\\" + clean(stem + suffix))


@dataclass
class Project:
    node: object
    osp: Path
    out: str
    deps: list
    kind: str = "原工程"

    @property
    def name(self):
        return self.node.get("name", "")

    @property
    def folder(self):
        return clean(self.node.findtext("DataFolder"))

    @property
    def source(self):
        return clean(self.node.findtext("SourceFile"))


def tri_entries(p):
    b = p.read_bytes()
    need(b[:4] in (b"PIRT", b"\0IRT"), "仅支持 BodySlide 的 TRIP 文件 " + p.name)
    pos = 4

    def val(fmt):
        nonlocal pos
        a = struct.unpack_from("<" + fmt, b, pos)[0]
        pos += struct.calcsize("<" + fmt)
        return a

    def word():
        nonlocal pos
        ln = val("B")
        v = txt(b[pos : pos + ln])
        pos += ln
        return v

    for j in range(2):
        if pos >= len(b):
            break
        for _ in range(val("H")):
            name = word()
            for _ in range(val("H")):
                sl = word()
                scale = val("f")
                count = val("H")
                arr = np.frombuffer(b, dtype="<i2", count=(4 - j) * count, offset=pos).reshape(count, 4 - j)
                pos += count * (8 - j * 2)
                delta = np.zeros((count, 3), "f4")
                delta[:, : 3 - j] = arr[:, 1:] * scale
                yield name, sl, arr[:, 0].view("<u2"), delta, bool(j)
    need(pos == len(b), "TRI 文件尾无效 " + p.name)


def paired_name(path, num):
    return re.sub(r"_[01]\.nif$", f"_{num}.nif", path, flags=re.I)


def tripath(path):
    return re.sub(r"(_[01])?\.nif$", ".tri", path, flags=re.I)


def getref(paths, src, ref):
    return next((p for f in paths if (p := src.bsfile("ShapeData\\" + f + "\\" + ref))), None)


class IncompatiblePair(Problem):
    """Both source weights exist but cannot define a reliable shared slider."""


class Body:
    def __init__(self, assets, tag, log, check, warn):
        self.assets = assets
        self.tag = tag
        self.log = log
        self.check = check
        self.warn = warn
        self.base = assets.tmp / "bsproject"
        self.work = assets.tmp / "build"
        self.group = tag + "_Shared"
        self.projects = {}
        self.incompatible = {}
        self.data = {}
        self.select = {}
        self.originals = {}
        self.osp_paths = {}
        self.osp_sets = {}
        prefix = key(BS / "SliderSets") + "\\"
        for rel, path in assets.files.items():
            if rel.startswith(prefix) and rel.endswith(".osp"):
                # Keep the original case for loose files and files extracted from BSA.
                count = len(Path(rel[len(prefix):]).parts)
                self.osp_paths[path] = Path("SliderSets", *path.parts[-count:])
        self.done = False
        self.results = {}
        self.built = False
        self.haspreset = False
        candidates = {}
        for path in assets.osp():
            root = xml(path, self.warn)
            self.originals[path] = root
            self.osp_sets[path] = []
            for node in root.findall("SliderSet"):
                if not node.findtext("OutputFile") or not node.findtext("OutputPath"):
                    continue
                if any(row.get("zap", "false").lower() in ("true", "1") for row in node.findall("Slider")):
                    self.warn(
                        "源工程含可隐藏部件的 Zap。若另刷时删除了形状，请用同一预设重跑补丁，以免形状序号改变。"
                    )
                target = getout(node)
                f = clean(node.findtext("DataFolder"))
                src = clean(node.findtext("SourceFile"))
                deps = [(f, src)]
                refs = {s.get("target", s.text): s.get("DataFolder", f) for s in node.findall("Shape")}
                external = set()
                for row in node.findall(".//Data"):
                    if not row.text:
                        continue
                    # The final OSD lookup key is not a Windows path. Legacy OSPs use ":" in it.
                    ref = row.text.strip().replace("/", "\\")
                    match = re.fullmatch(r"(.+?\.osd)\\([^\\\x00-\x1f]+)", ref, re.I)
                    file = clean(match[1] if match else ref)
                    if not file.lower().endswith((".osd", ".bsd")):
                        continue
                    alt = refs.get(row.get("target"), f)
                    fd = f if row.get("local", "false").lower() in ("true", "1") else clean(alt)
                    if key(fd) != key(f) and not assets.bsfile("ShapeData\\" + fd + "\\" + file):
                        external.add(fd + "\\" + file)
                    else:
                        deps.append((fd, file))
                if external:
                    self.warn(
                        "原工程引用外部身体滑块，请保留原 3BA/身体依赖：" + ", ".join(sorted(external)[:3])
                    )
                proj = Project(node, path, target, list(dict.fromkeys(deps)))
                self.osp_sets[path].append(proj)
                candidates.setdefault(key(target), []).append(proj)
        for output, choices in candidates.items():
            self.check()
            chosen = choices[0] if len(choices) == 1 else choose_project(assets, choices)
            if len(choices) > 1:
                self.warn("同一输出有多个工程，已根据原模型物理引用和工程顺序选择：" + chosen.name + " / " + chosen.out)
            self.projects[output] = chosen

    def find(self, path):
        return self.projects.get(key(paired_name(meshpath(path), 1)))

    def selected(self, path):
        return self.select.get(key(paired_name(meshpath(path), 1)))

    def blocked(self, path):
        return key(paired_name(meshpath(path), 1)) in self.incompatible

    def recover(self, path):
        a = self.assets
        base = paired_name(meshpath(path), 1)
        if self.find(base):
            return self.find(base)
        pf = a.model(base)
        if not pf:
            if self.assets.model(path) and base.lower().endswith("_1.nif"):
                raise IncompatiblePair("缺少配对的 _1.nif，无法恢复 BS：" + base)
            return None
        pair = base.lower().endswith("_1.nif")
        zero = a.model(paired_name(base, 0)) if pair else pf
        if not zero:
            raise IncompatiblePair("缺少配对的 _0.nif，无法恢复 BS：" + base)
        try:
            n1 = shapes(pf.read_bytes())
            n0 = shapes(zero.read_bytes()) if pair else n1
        except ValueError as exc:
            raise ValueError(f"无法恢复工程 {base}。{exc}") from exc
        if [s.name for s in n1] != [s.name for s in n0] or len({s.name for s in n1}) != len(n1):
            raise IncompatiblePair("形状名重复或两个体重端点顺序不一致：" + base)
        for s, t in zip(n0, n1):
            if s.verts.shape != t.verts.shape or not len(s.verts) or s.uv.shape != t.uv.shape:
                raise IncompatiblePair(
                    f"无法按顶点重建两端 {base} / {s.name}（{len(s.verts)} 与 {len(t.verts)} 个顶点）"
                )
            if len(s.uv) and np.max(np.abs(s.uv - t.uv)) > 0.025:
                raise IncompatiblePair("两端 UV 差异过大，可能已重排顶点：" + base + " / " + s.name)
        if not n1:
            return None
        uid = self.tag + "_" + digest(key(base).encode())[:10]
        f = self.base / "ShapeData" / uid
        f.mkdir(parents=True, exist_ok=True)
        out = Path(base)
        name = self.tag + " " + out.stem.removesuffix("_1") + " " + uid[-5:]
        proj = ET.Element("SliderSet", name=name)
        for k, v in [
            ("DataFolder", uid),
            ("SourceFile", uid + ".nif"),
            ("OutputPath", "meshes" if str(out.parent) == "." else "meshes\\" + str(out.parent)),
            ("OutputFile", out.stem[:-2] if pair else out.stem),
        ]:
            field = ET.SubElement(proj, k)
            field.text = v
        field.set("GenWeights", "true" if pair else "false")
        shutil.copyfile(zero, f / (uid + ".nif"))
        for sh in n0:
            ET.SubElement(proj, "Shape", target=sh.name, SmoothSeamNormals="false").text = sh.name
        entries = []
        sliders = {}
        counts = {s.name: len(s.verts) for s in n0}

        def slider(nm, sl, ids, diff, uv=False, weight=False):
            if not len(ids):
                return
            need(
                nm in counts and max(ids) < counts[nm] and len(ids) < 65536 and np.isfinite(diff).all(),
                "TRI 与 NIF 顶点不兼容 " + nm,
            )
            if sl not in sliders:
                slide = ET.SubElement(
                    proj, "Slider", name=sl, small="0", big="100" if weight else "0", invert="false"
                )
                if uv:
                    slide.set("uv", "true")
                sliders[sl] = slide
            ent = "SC%07d" % len(entries)
            ET.SubElement(sliders[sl], "Data", target=nm, local="true", name=ent).text = (
                uid + ".osd\\" + ent
            )
            a = np.empty(len(ids), dtype=[("id", "<u2"), ("v", "<f4", 3)])
            a["id"] = ids
            a["v"] = diff
            entries.append(bytes([len(ent)]) + ent.encode() + struct.pack("<H", len(ids)) + a.tobytes())

        for s, t in zip(n0, n1):
            delta = t.verts - s.verts
            ids = np.where(np.any(abs(delta) > 1e-7, axis=1))[0]
            slider(s.name, "CF_Weight", ids, delta[ids], weight=True)
        tri = a.model(tripath(base))
        if tri:
            for sn, sl, ids, delta, uv in tri_entries(tri):
                slider(sn, sl, ids, delta, uv)
        deps = [(uid, uid + ".nif")]
        if entries:
            (f / (uid + ".osd")).write_bytes(
                b"\0DSO" + struct.pack("<II", 1, len(entries)) + b"".join(entries)
            )
            deps.append((uid, uid + ".osd"))
        kind = (
            "双体重 + TRI"
            if tri and pair
            else "仅双体重"
            if pair
            else "固定模型 + TRI"
            if tri
            else "固定模型"
        )
        pr = Project(proj, None, base, deps, kind)
        self.projects[key(base)] = pr
        self.warn(
            "恢复工程 "
            + base
            + "（"
            + kind
            + "），保留当前体型为基准，无法推回原作者的基形、Zap 与滑块规则。"
        )
        return pr

    def require(self, paths):
        for path in paths:
            self.check()
            p = self.find(path)
            if not p and self.assets.model(path):
                try:
                    p = self.recover(path)
                except IncompatiblePair as exc:
                    self.incompatible[key(paired_name(meshpath(path), 1))] = str(exc)
                    self.warn("无法安全恢复此模型，跳过并保留原外观：" + str(exc))
                    continue
            if p:
                self.select[key(p.out)] = p
        if not self.select and self.incompatible:
            raise Problem("没有可以安全恢复的 BS 工程。 " + "；".join(list(self.incompatible.values())[:4]))

    def fetch(self, project):
        for folder, name in project.deps:
            path = "ShapeData\\" + folder + "\\" + name
            dest = local(self.base, path)
            if dest.exists():
                continue
            src = self.assets.bsfile(path)
            need(src, "缺少 BS 源数据 " + path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)

    def write_group(self, folder, selected, group=None):
        root = ET.Element("SliderGroups")
        g = ET.SubElement(root, "Group", name=group or self.group)
        names = set()
        for pr in selected:
            need(pr.name and pr.name.casefold() not in names, "BS 工程名冲突 " + pr.name)
            names.add(pr.name.casefold())
            ET.SubElement(g, "Member", name=pr.name)
        dumpxml(folder / "SliderGroups" / (self.group + ".xml"), root)

    def run(self, exe="", preset="", no_build=False):
        if not self.select:
            return
        self.log("准备共用 BodySlide 工程 · " + str(len(self.select)) + " 项")
        for pr in self.select.values():
            self.fetch(pr)
        if no_build or not exe:
            for pr in self.select.values():
                need(
                    self.assets.model(pr.out),
                    "原包缺少预刷模型。请指定 BodySlide x64.exe 后重新分析：" + pr.out,
                )
            self.warn("使用 Mod 自带穿戴模型，未实际重刷。请在游戏前用附带组核对体型。")
            return
        binary = Path(exe).resolve()
        need(
            binary.is_file() and binary.name.casefold() in ("bodyslide x64.exe", "bodyslide.exe"),
            "请选择可信的 BodySlide x64.exe",
        )
        w = self.work
        w.mkdir(parents=True, exist_ok=True)
        for name in ["Data", "Output", "SliderGroups", "SliderPresets", "SliderCategories", "SliderSets"]:
            (w / name).mkdir(exist_ok=True)
        shutil.copyfile(binary, w / binary.name)
        for fn in binary.parent.glob("*.dll"):
            if fn.is_file():
                shutil.copyfile(fn, w / fn.name)
        for d in ["res", "lang"]:
            if (binary.parent / d).is_dir():
                shutil.copytree(binary.parent / d, w / d, dirs_exist_ok=True)
        shutil.copytree(self.base / "ShapeData", w / "ShapeData")
        # Only selected projects and their own assets are exposed to the test builder.
        root = ET.Element("SliderSetInfo", version="2")
        for pr in self.select.values():
            root.append(pr.node)
            local(w / "Output", "meshes\\" + pr.out).parent.mkdir(parents=True, exist_ok=True)
        dumpxml(w / "SliderSets" / "shared.osp", root)
        self.write_group(w, self.select.values())
        cfg = ET.Element("Config")
        for k, v in {
            "TargetGame": "4",
            "WarnMissingGamePath": "false",
            "BSATextureScan": "false",
            "GameDataPath": str(w / "Data") + "\\",
            "OutputDataPath": str(w / "Output") + "\\",
            "ProjectPath": "",
            "GameRegKey": "",
            "GameRegVal": "",
            "LogLevel": "3",
            "Language": "0",
            "WarnBatchBuildOverride": "false",
        }.items():
            ET.SubElement(cfg, k).text = v
        ET.SubElement(ET.SubElement(cfg, "GameDataPaths"), "SkyrimSpecialEdition").text = (
            str(w / "Data") + "\\"
        )
        dumpxml(w / "Config.xml", cfg)
        opts = ET.Element("BodySlideConfig")
        ET.SubElement(opts, "BuildMorphs").text = "true"
        dumpxml(w / "BodySlide.xml", opts)
        presets = ET.Element("SliderPresets")
        ref = next(iter(self.select.values()))
        if preset:
            src = xml(Path(preset))
            p = src.find("Preset") if src.tag != "Preset" else src
            need(p is not None, "预设 XML 里没有 Preset 节点")
            if len(src.findall("Preset")) > 1:
                self.warn("预设文件含多项，本次应用第一项 " + p.get("name", ""))
            self.haspreset = True
            self.presetname = p.get("name", "")
            presets.append(p)
            for g in list(p.findall("Group")):
                p.remove(g)
        else:
            p = ET.SubElement(presets, "Preset")
        p.set("name", "ColorForgeCheck")
        p.set("set", ref.name)
        ET.SubElement(p, "Group", name=self.group)
        dumpxml(w / "SliderPresets" / "local.xml", presets)
        self.log("隔离重刷 · " + getattr(self, "presetname", "原工程默认值") + " · 输出 0 / 100 体重")
        args = [str(w / binary.name), "-gbuild=" + self.group, "-p=ColorForgeCheck", "-t=Output", "-tri"]
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
        with subprocess.Popen(
            args,
            cwd=w,
            creationflags=subprocess.CREATE_NO_WINDOW,
            startupinfo=startup,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            t = time.monotonic()
            try:
                while proc.poll() is None:
                    self.check()
                    need(
                        time.monotonic() - t < max(75, 12 * len(self.select)),
                        "BodySlide 没有正常结束，请检查源工程、配套资源和输出路径。",
                    )
                    time.sleep(0.15)
            finally:
                if proc.poll() is None:
                    proc.terminate()
        if (w / "Log_BS.txt").is_file():
            self.buildlog = (w / "Log_BS.txt").read_text(encoding="utf-8", errors="replace")
        need(proc.returncode == 0, "BodySlide 构建失败，返回值 " + str(proc.returncode))
        for pr in self.select.values():
            out = w / "Output" / "meshes" / pr.out
            paths = [out]
            if pr.out.lower().endswith("_1.nif"):
                paths.append(Path(paired_name(str(out), 0)))
            for path in paths:
                need(
                    path.is_file(),
                    "BodySlide 未生成 "
                    + path.name
                    + "。请检查工程和预设。\n"
                    + getattr(self, "buildlog", "")[-400:],
                )
                self.assets.outputs[key(path.relative_to(w / "Output/meshes"))] = path
            tri = Path(tripath(str(out)))
            if tri.is_file():
                self.assets.outputs[key(tri.relative_to(w / "Output/meshes"))] = tri
            names = []
            ends = []
            for path in paths:
                ss = shapes(path.read_bytes())
                names.append([(s.name, len(s.verts)) for s in ss])
                ends.append(ss)
            need(names[0] and names[0] == names[-1], "两端重刷形状不一致：" + pr.out)
            error = 0.0
            if not pr.osp and not preset:
                for p, ss in zip(paths, ends):
                    rel = key(p.relative_to(w / "Output/meshes"))
                    baseline = shapes(self.assets.files["meshes\\" + rel].read_bytes())
                    prev = {s.name: s for s in baseline}
                    for s in ss:
                        need(
                            s.name in prev and prev[s.name].verts.shape == s.verts.shape,
                            "重建后顶点不匹配 " + s.name,
                        )
                        if len(s.verts):
                            error = max(error, float(np.max(abs(prev[s.name].verts - s.verts))))
                    need(error < 0.002, "重建后坐标误差过大：" + pr.out + f" ({error:.5f})")
            self.results[pr.out] = {
                "shapes": len(names[0]),
                "weights": len(paths),
                "tri": tri.is_file(),
                "recoveryMaxError": error,
            }
        self.built = True

    def _source_files(self, projects, backup=False):
        """Keep native OSP paths so MO2 overlays the same sets without duplicate names.
        Retain siblings in a shared OSP, but only build the requested group.
        """
        documents, data = {}, {}
        native = set()
        generated = ET.Element("SliderSetInfo", version="2")
        for pr in projects:
            if pr.osp and not backup:
                native.add(pr.osp)
                documents[self.osp_paths[pr.osp]] = self.originals[pr.osp]
            else:
                generated.append(pr.node)
            for fd, fn in pr.deps:
                rel = Path("ShapeData") / fd / fn
                data[rel] = self.base / rel

        # Other sets in the same OSP must remain visible after installing the overlay.
        # They may have optional external dependencies that were never selected.
        for osp in native:
            for sibling in self.osp_sets[osp]:
                for fd, fn in sibling.deps:
                    rel = Path("ShapeData") / fd / fn
                    if rel not in data:
                        source = self.assets.bsfile(str(rel))
                        if source:
                            data[rel] = source
        if len(generated):
            name = Path("SliderSets") / (self.group + ".osp")
            i = 1
            while not backup and (name in documents or self.assets.bsfile(str(name))):
                i += 1
                name = Path("SliderSets") / (self.group + "_" + str(i) + ".osp")
            documents[name] = generated
        return documents, data

    def write_sources(self, folder, projects, backup=False):
        self.write_group(folder, projects)
        documents, data = self._source_files(projects, backup)
        for rel, root in documents.items():
            self.check()
            dumpxml(local(folder, str(rel)), deepcopy(root))
        for rel, src in data.items():
            self.check()
            dest = local(folder, str(rel))
            need(src.is_file() and src.stat().st_size > 0, "BS 工程文件缺失或为空：" + str(rel))
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)

    def validate_sources(self, archive, projects, backup=False):
        """Read the actual installation ZIP, including native, recovered and shader sets."""
        files = {key(i.filename): i for i in archive.infolist()}
        need(len(files) == len(archive.infolist()), "导出包有重复路径")

        def member(rel):
            info = files.get(key(BS / rel))
            need(info and info.file_size, "BS 工程文件缺失或为空：" + str(rel))
            return info

        groups = ET.fromstring(archive.read(member(Path("SliderGroups") / (self.group + ".xml"))))
        group = groups.find("Group")
        need(groups.tag == "SliderGroups" and len(groups.findall("Group")) == 1
             and group.get("name") == self.group
             and [m.get("name") for m in group.findall("Member")] == [p.name for p in projects],
             "BodySlide 分组与工程不一致")
        documents, data = self._source_files(projects, backup)
        requested = {p.name.casefold(): p for p in projects}
        found = set()
        for rel, expected in documents.items():
            self.check()
            actual = ET.fromstring(archive.read(member(rel)))
            # Compare the complete slider definitions, not just names or the OSP count.
            expected = deepcopy(expected)
            ET.indent(expected)
            need(actual.tag == "SliderSetInfo" and ET.tostring(actual) == ET.tostring(expected),
                 "BS 工程回读不一致：" + str(rel))
            for node in actual.findall("SliderSet"):
                ref = node.get("name", "").casefold()
                if ref in requested:
                    pr = requested[ref]
                    need(ref not in found and node.get("name") == pr.name
                         and key(getout(node)) == key(pr.out)
                         and key(node.findtext("DataFolder")) == key(pr.folder)
                         and key(node.findtext("SourceFile")) == key(pr.source),
                         "BS 工程回读不一致：" + pr.name)
                    # Check the source definition and each requested dependency independently
                    # from the staging manifest, even when no optional BS archive is written.
                    member(Path("ShapeData") / pr.folder / pr.source)
                    for fd, fn in pr.deps:
                        member(Path("ShapeData") / fd / fn)
                    found.add(ref)
        need(found == requested.keys(), "BodySlide 分组与工程不一致")
        for rel, src in data.items():
            self.check()
            # The ZIP writer already verifies the archive against the staging tree.
            # Also verify against the actual source to catch a bad staging copy.
            with archive.open(member(rel)) as got, src.open("rb") as original:
                while chunk := original.read(1024**2):
                    need(got.read(len(chunk)) == chunk, "BS 工程回读不一致：" + str(rel))
                need(not got.read(1), "BS 工程回读不一致：" + str(rel))
        return {"osp": len(documents), "shapeData": len(data)}

    def export(self, dest, paths, include_outputs=False, converted=None):
        projs = {}
        for path in sorted(paths, key=key):
            pr = self.find(path)
            if pr:
                pr = (converted or {}).get(key(pr.out), pr)
                projs[key(pr.out)] = pr
        need(projs, "没有对应的 BodySlide 工程")
        self.write_sources(dest / BS, projs.values())
        for pr in projs.values():
            if include_outputs and pr.kind != "独立共用着色器工程":
                need(self.built, "请先选择 BodySlide 并执行重刷")
                for path in set([pr.out, paired_name(pr.out, 0), tripath(pr.out)]):
                    p = self.assets.outputs.get(key(path))
                    if p:
                        q = dest / "meshes" / path
                        q.parent.mkdir(exist_ok=True, parents=True)
                        shutil.copyfile(p, q)
        return list(projs.values())
