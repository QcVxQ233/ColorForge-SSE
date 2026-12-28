"""Isolated shared BS project redirects when a shape needs new NIF shader flags.
Only source shader blocks, texture strings and morph path references are rewritten.
The original Mod, vertex data, joints, partitions and physics blocks are never overwritten.
"""

from pathlib import Path
from copy import deepcopy
import struct, shutil, uuid
from .nif import Stream, u, shapes, blocks, TX_TO_NIF, txt
from .bs import paired_name, tripath, Project as BSProject
from .files import key, need, digest, local
from .paint import glowing

GEOMETRY = {"BSTriShape", "BSDynamicTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape"}
PBR = 0x00800000


def number(n):
    return struct.pack("<I", n)


def string(b):
    return number(len(b)) + b


def reassemble(raw, bb, newblocks, morph):
    s = Stream(raw)
    s.take(raw.index(b"\n") + 1 + 4 + 1 + 4)
    count = s.uint()
    need(count == len(bb) and s.uint() == 100, "NIF block table mismatch")
    for _ in range(3):
        s.take(s.take(1)[0])
    for _ in range(s.short()):
        s.take(s.uint())
    s.take(count * 2)
    cut = s.i
    s.take(count * 4)
    count_strings = s.uint()
    oldmax = s.uint()
    strings = []
    for _ in range(count_strings):
        b = s.take(s.uint())
        if (
            morph
            and b.lower().endswith(b".tri")
            and Path(txt(b)).name.casefold() == Path(morph).name.casefold()
        ):
            b = morph.encode("utf8")
        strings.append(b)
    start_groups = s.i
    s.take(s.uint() * 4)
    content = [newblocks.get(i, b) for i, (_, b) in enumerate(bb)]
    footer = s.i + sum(len(b) for _, b in bb)
    return (
        raw[:cut]
        + b"".join(number(len(b)) for b in content)
        + number(len(strings))
        + number(max([oldmax] + list(map(len, strings))))
        + b"".join(string(b) for b in strings)
        + raw[start_groups : s.i]
        + b"".join(content)
        + raw[footer:]
    )


def rewrite(raw, edits, morph="", *, source=False):
    bb, _ = blocks(raw)
    geo = [b for k, b in bb if k in GEOMETRY]
    original = shapes(raw)
    need(len(original) == len(geo), "Shape table mismatch")
    actions = {}
    replacement = {}
    found = set()
    guarded = set()
    guards = set()

    def refs(block):
        si = u(block, 92 + 4 * u(block, 4))
        if si >= len(bb) or bb[si][0] != "BSLightingShaderProperty":
            return -1, -1
        prop = bb[si][1]
        p = 24 + 4 * u(prop, 8)
        return si, u(prop, p + 16)

    name_rules = {}
    for (name, i), edit in edits.items():
        name_rules.setdefault(name, []).append(((name, i), edit))
    for sh, block in zip(original, geo):
        si, ti = refs(block)
        byname = name_rules.get(sh.name, [])
        k = (sh.name, sh.index)
        if k not in edits and len(byname) == 1:
            k = byname[0][0]
        if k not in edits or sh.protected:
            guarded.add(si)
            guards.add(ti)
            continue
        need(
            si >= 0 and ti < len(bb) and bb[ti][0] == "BSShaderTextureSet",
            "Cannot convert material " + sh.name,
        )
        promote, glow, tx = edits[k]
        found.add(k)
        if si in actions:
            need(actions[si] == (promote, glow), "Conflicting conversions for a shared shader: " + sh.name)
        actions[si] = (promote, glow)
        prop = bytearray(bb[si][1])
        p = 24 + 4 * u(prop, 8)
        typ = u(prop)
        f1 = u(prop, p - 8)
        f2 = u(prop, p - 4)
        need(typ in (0, 1, 2), f"Unsupported special shader {sh.name} ({typ})")
        if typ == 1:
            need(
                promote and len(prop) == p + 80,
                "Environment-mapped shapes must also be converted to True PBR: " + sh.name,
            )
            del prop[p + 76 :]
            f1 &= ~0x80
            typ = 0
        need(len(prop) == p + 76, "Unsupported BSLightingShaderProperty version for conversion")
        if promote:
            f2 |= PBR
            f1 |= 1
            # SLSF1 Environment Mapping, Parallax, Refraction, Parallax Occlusion
            # and conventional soft/rim/back light are not PBR material features.
            f1 &= ~(0x80 | 0x800 | 0x8000 | 0x10000000)
            f2 &= ~(0x02000000 | 0x04000000 | 0x08000000 | 0x01000000)
            struct.pack_into("<5f", prop, p + 48, 0.08, 0.0, 0.0, 0.0, 1.0)
        if glow:
            typ = 2
            f1 |= 0x02400000
            f2 |= 0x40
            struct.pack_into("<4f", prop, p + 20, 1.0, 1.0, 1.0, 1.0)
        struct.pack_into("<I", prop, 0, typ)
        struct.pack_into("<2I", prop, p - 8, f1, f2)
        replacement[si] = bytes(prop)
        rd = Stream(bb[ti][1])
        old = [rd.take(rd.uint()) for _ in range(rd.uint())]
        while len(old) < 9:
            old.append(b"")
        for j, name in enumerate(tx):
            old[TX_TO_NIF[j]] = ("textures\\" + name).encode("utf8") if name else b""
        txbytes = number(len(old)) + b"".join(string(v) for v in old)
        # The fallback map on the shared mesh uses one canonical color.
        # Per-color TXST overrides retain the individual assignments.
        replacement.setdefault(ti, txbytes)
    need(
        set(edits) == found,
        "Cannot map source shapes to built shapes. Conversion stopped for "
        + str(list(set(edits) - found)[:3]),
    )
    need(
        not guarded.intersection(actions),
        "The selected and protected meshes use the same shader and cannot be separated safely",
    )
    for t in guards:
        replacement.pop(t, None)
    data = reassemble(raw, bb, replacement, morph)
    actual = shapes(data)
    need(len(actual) == len(original), "Shape count changed during conversion")
    for s, t in zip(original, actual):
        need(
            t.name == s.name
            and s.verts.tobytes() == t.verts.tobytes()
            and s.uv.tobytes() == t.uv.tobytes(),
            "Conversion affected geometry or UVs",
        )
        if s.protected:
            need(
                t.textures == s.textures and t.flags1 == s.flags1 and t.flags2 == s.flags2,
                "A protected mesh was modified",
            )
    for (name, i), (p, g, _) in edits.items():
        sh = (
            actual[i]
            if i < len(actual) and actual[i].name == name
            else next(x for x in actual if x.name == name)
        )
        need(
            (not p or sh.pbr) and (not g or sh.shader == 2 and sh.flags2 & 64),
            "NIF shader verification failed for " + name,
        )
    return data


class Conversion:
    def __init__(self, a):
        self.a = a
        self.redirect = {}
        self.changes = {}
        self.projects = {}
        self.manifest = []
        self.light = set()
        for v in a.variants:
            if v.design and a.chosen[v.uid]:
                self.light.update(u for u, style in v.design["styles"].items() if glowing(style))

    def flags(self, sh, u, linked=False):
        promote = (linked or self.a.cfg.pbr_mode == "convert") and not sh.pbr
        if promote and not sh.can_convert:
            self.a.warn("Keeping the original mode for a special shader or model-space normals: " + sh.name)
            promote = False
        glow = sh.shader != 2 and u in self.light
        if glow:
            need(
                sh.shader == 0 or promote,
                "Enable conversion to True PBR before adding emission to " + sh.name,
            )
        return promote, glow

    def note(self, path, sh, flag, tx):
        src = paired_name(path, 1)
        ident = key(src)
        tag = self.a.tag
        parent = "ColorForge\\" + tag + "\\m_" + digest(ident.encode())[:10]
        dest = parent + "\\" + Path(src).name
        self.redirect[ident] = dest
        self.changes.setdefault(src, {}).setdefault((sh.name, sh.index), (*flag, tuple(tx)))

    def path(self, path):
        name = self.redirect.get(key(paired_name(path, 1)))
        if not name:
            return path
        return paired_name(name, 0) if path.lower().endswith("_0.nif") else name

    def install(self, stage):
        a = self.a
        if not self.changes:
            return
        a.log(
            "Writing shared meshes and BS sources for converted shaders · "
            + str(len(self.changes))
            + " paths"
        )
        for src, edits in self.changes.items():
            a.check()
            out = self.path(src)
            tri = a.assets.model(tripath(src))
            morph = tripath(out) if tri else ""
            if tri:
                target = local(stage / "meshes", morph)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(tri, target)
            for path in dict.fromkeys([src, paired_name(src, 0)]):
                old = a.assets.model(path)
                need(old, "Missing a weight mesh for conversion: " + path)
                updated = rewrite(old.read_bytes(), edits, morph)
                redirected = self.path(path)
                p = local(stage / "meshes", redirected)
                p.parent.mkdir(exist_ok=True, parents=True)
                p.write_bytes(updated)
                a.assets.outputs[key(redirected)] = p
                a._cache.pop(key(redirected), None)
            pr = a.bs.selected(src)
            if pr:
                folder = a.bs.base / "ShapeData"
                newfd = a.tag + "_" + digest(key(src).encode())[:12]
                newnode = deepcopy(pr.node)
                newnode.set("name", newfd + " · " + pr.name)
                if "id" in newnode.attrib:
                    newnode.set("id", str(uuid.uuid5(uuid.NAMESPACE_URL, newfd)))
                newnode.find("DataFolder").text = newfd
                newnode.find("OutputPath").text = "meshes\\" + str(Path(out).parent)
                for shape in newnode.findall("Shape"):
                    if key(shape.get("DataFolder", "")) == key(pr.folder):
                        shape.set("DataFolder", newfd)
                deps = []
                for fd, fn in pr.deps:
                    if key(fd) != key(pr.folder):
                        deps.append((fd, fn))
                        continue
                    ip = local(folder, fd + "\\" + fn)
                    op = local(folder, newfd + "\\" + fn)
                    op.parent.mkdir(parents=True, exist_ok=True)
                    if key(fn) == key(pr.source):
                        op.write_bytes(rewrite(ip.read_bytes(), edits, morph, source=True))
                    else:
                        shutil.copyfile(ip, op)
                    deps.append((newfd, fn))
                self.projects[key(pr.out)] = BSProject(newnode, None, out, deps, "Shared shader project")
            self.manifest.append(
                dict(
                    source=src,
                    target=out,
                    bodySlide=bool(pr),
                    morph=morph,
                    shapes=[
                        dict(name=n, index=i, truePBR=p, glow=g) for (n, i), (p, g, tx) in edits.items()
                    ],
                )
            )

    def validate(self, zipfile, names):
        for item in self.manifest:
            for path in {item["target"], paired_name(item["target"], 0)}:
                k = key("meshes\\" + path)
                need(k in names, "Converted NIF missing")
                ss = shapes(zipfile.read(names[k]))
                for sh in item["shapes"]:
                    t = ss[sh["index"]]
                    need(
                        t.name == sh["name"]
                        and (not sh["truePBR"] or t.pbr)
                        and (not sh["glow"] or t.shader == 2),
                        "Incorrect shader or index after conversion",
                    )
            if item["morph"]:
                need(key("meshes\\" + item["morph"]) in names, "Converted morph file missing")
