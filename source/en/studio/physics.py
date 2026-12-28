"""HDT-SMP sidecars used by exported outfit meshes. Never read the live game Data tree."""
import hashlib
import struct

from .files import Problem, key, local, meshpath, need, safe_name
from .nif import blocks, u


OWNERS = {
    "NiNode", "BSFadeNode", "NiBillboardNode", "BSLeafAnimNode", "BSOrderedNode",
    "BSTriShape", "BSSubIndexTriShape", "BSDynamicTriShape", "BSMeshLODTriShape",
}
SMP = "hdt skinned mesh physics object"
CONFIG = "skse\\plugins\\hdtskinnedmeshconfigs\\"


def xml_refs(raw):
    """Only follow NiObjectNET extra-data links. A string table can contain stale paths."""
    if b"HDT Skinned Mesh Physics Object" not in raw and SMP.encode() not in raw.lower():
        return []
    bb, strings = blocks(raw)
    refs = []
    for k, owner in bb:
        if k not in OWNERS or len(owner) < 8:
            continue
        count = u(owner, 4)
        need(count <= (len(owner) - 8) // 4, "Invalid NIF extra-data array")
        for i in range(count):
            pos = u(owner, 8 + 4 * i)
            if pos >= len(bb):
                continue
            kind, d = bb[pos]
            if kind != "NiStringExtraData" or len(d) < 8:
                continue
            name, val = u(d), u(d, 4)
            if name < len(strings) and strings[name].strip().casefold() == SMP:
                need(val < len(strings), "Invalid SMP XML path index")
                refs.append(strings[val].strip())
    return list(dict.fromkeys(refs))


def choose_project(assets, choices):
    """An outfit may ship static and SMP SliderSets for the very same mesh path."""
    from .bs import paired_name

    def bindings(path):
        if not path:
            return None
        try:
            return {key(ref).removeprefix("data\\") for ref in xml_refs(path.read_bytes())}
        except (OSError, ValueError, IndexError, struct.error, Problem):
            # A broken optional variant cannot provide positive selection evidence.
            return None

    out = choices[0].out
    shipped = [bindings(assets.model(p)) for p in dict.fromkeys([out, paired_name(out, 0)])]
    known = [refs for refs in shipped if refs is not None]
    target = set().union(*known)

    def score(pr):
        refs = bindings(assets.bsfile(f"ShapeData\\{pr.folder}\\{pr.source}"))
        if refs is None:
            return -1
        if known:
            # Match the actual installed variant, including an explicitly static one.
            return 2 if refs == target else int(bool(refs & target))
        return int(bool(refs) and all(k in assets.files for k in refs))

    # Preserve the source order when there is no evidence to prefer either variant.
    return max(choices, key=score)


class Physics:
    def __init__(self, a):
        self.a = a
        self.files = {}
        self.external = {}
        self.hashes = {}

    def add(self, ref):
        raw = ref.strip().replace("/", "\\")
        rel = raw[5:] if raw[:5].casefold() == "data\\" else raw
        try:
            path = safe_name(rel)
        except Problem:
            path = ""
        k = key(path)
        # These files control the whole physics engine, not any single outfit.
        global_config = k.startswith(CONFIG) and k[len(CONFIG):] in {
            "configs.xml", "defaultbbps.xml", "collisions.xml", "hdtskinnedmeshconfigs.xml"
        }
        if (not path or rel.startswith("\\") or not rel.casefold().endswith(".xml")
                or not k.startswith(("meshes\\", CONFIG)) or global_config):
            self.a.warn("Skipped an unsafe or non-outfit SMP path. Check the original dependency: " + ref)
            self.external[("excluded", raw.casefold())] = ref
            return
        if k in self.files or k in self.external:
            return
        src = self.a.assets.files.get(k)
        if not src or not src.is_file():
            self.a.warn("SMP file missing from the source mod. Check other dependencies for " + path)
            self.external[k] = path
            return
        # Match the installer's existing mesh root even if the NIF uses "Meshes".
        if k.startswith("meshes\\"):
            path = "meshes/" + path.split("/", 1)[1]
        self.files[k] = (path, src)

    def collect(self, projects, extra=()):
        from .bs import paired_name

        a = self.a
        scanned = {}

        def scan(file):
            if file is None:
                return set()
            if file in scanned:
                return scanned[file]
            a.check()
            refs = xml_refs(file.read_bytes())
            for ref in refs:
                self.add(ref)
            scanned[file] = {key(ref) for ref in refs}
            return scanned[file]

        for pr in projects:
            # The source NIF is needed even if neither a built mesh nor a BS backup is requested.
            source_refs = scan(a.bs.base / "ShapeData" / pr.folder / pr.source)
            if scan(a.assets.model(pr.out)) - source_refs:
                a.warn("The BS source lacks an SMP binding present on the wearable mesh. Check the project: " + pr.name)
        paths = {p.out for p in projects} | set(extra)
        for path in sorted(paths, key=key):
            for rel in dict.fromkeys((path, paired_name(path, 0))):
                current = a.assets.model(rel)
                loaded = scan(current)
                original = a.assets.files.get("meshes\\" + key(meshpath(rel)))
                if original and current and original != current and scan(original) - loaded:
                    a.warn("Rebuilt mesh has different SMP references. Check the selected BS project: " + rel)

    def install(self, stage):
        for k, (path, src) in self.files.items():
            self.a.check()
            target = local(stage, path)
            need(not target.exists(), "SMP path conflict: " + path)
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with src.open("rb") as reader, target.open("xb") as writer:
                while buf := reader.read(1024**2):
                    self.a.check()
                    digest.update(buf)
                    writer.write(buf)
            need(target.stat().st_size, "Empty SMP file: " + path)
            self.hashes[k] = digest.digest()

    def validate(self, archive):
        names = {key(info.filename): info for info in archive.infolist()}
        need(len(names) == len(archive.infolist()), "Duplicate install archive paths")
        for k, (path, _) in self.files.items():
            self.a.check()
            need(k in names and k in self.hashes, "Missing SMP file in main ZIP: " + path)
            with archive.open(names[k]) as reader:
                got = hashlib.file_digest(reader, "sha256").digest()
            need(got == self.hashes[k], "SMP file differs from the source: " + path)
        # Report the exact ZIP spelling, including any existing directory casing.
        return {"packed": sorted(names[k].filename for k in self.files), "external": sorted(self.external.values())}
