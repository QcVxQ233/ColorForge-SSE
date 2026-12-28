"""Offline checks for embedded SMP references and install ZIPs. Run with python tests/physics_export.py."""

from io import BytesIO
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "deps")]

from studio.files import Problem, key
from studio.physics import Physics, choose_project, xml_refs


HDT = "HDT Skinned Mesh Physics Object"
SKIRT = "meshes/Outfit/Skirt.xml"
SHAWL = "SKSE/Plugins/hdtSkinnedMeshConfigs/Outfit/Shawl.xml"
GLOBAL = "SKSE/Plugins/hdtSkinnedMeshConfigs/defaultBBPs.xml"
EXTERNAL = "meshes/Body/Shared.xml"


def nif(*entries, attached=True):
    """BS100 scene root with attached NiStringExtraData blocks and unused string table entries."""
    strings = ["Scene Root", HDT, "meshes/Outfit/Unused.xml"]

    def index(value):
        if value not in strings:
            strings.append(value)
        return strings.index(value)

    def sized(value):
        data = value.encode("utf-8")
        return struct.pack("<I", len(data)) + data

    count = len(entries) + 1
    node = struct.pack("<II", 0, len(entries) if attached else 0)
    if attached:
        node += b"".join(struct.pack("<I", i) for i in range(1, count))
    # Controller, flags, translation, identity rotation, scale, collision, children, effects.
    node += struct.pack("<iI3f9ffiII", -1, 14, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, -1, 0, 0)
    blocks = [node] + [struct.pack("<II", index(k), index(v)) for k, v in entries]
    header = b"Gamebryo File Format, Version 20.2.0.7\n"
    header += struct.pack("<IBIII3xH", 0x14020007, 1, 12, count, 100, 2)
    header += sized("NiNode") + sized("NiStringExtraData")
    header += struct.pack("<H", 0) + struct.pack("<H", 1) * len(entries)
    header += b"".join(struct.pack("<I", len(b)) for b in blocks)
    header += struct.pack("<II", len(strings), max(len(s.encode("utf-8")) for s in strings))
    header += b"".join(sized(s) for s in strings) + struct.pack("<I", 0)
    return header + b"".join(blocks) + struct.pack("<Ii", 1, 0)


def archive(files):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return ZipFile(out)


class PhysicsExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.warnings = []
        self.sources = {
            SKIRT: b'<system><bone name="Skirt"/></system>\r\n',
            SHAWL: b'\xef\xbb\xbf<system><bone name="Shawl"/></system>\n',
            GLOBAL: b"<default-bbps/>",
            "meshes/Outfit/Unused.xml": b"<system/>",
            "meshes/Outfit/Skirt.nif": b"synthetic binary",
        }
        files = {}
        for name, data in self.sources.items():
            path = self.root / "source" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            files[key(name)] = path
        self.app = SimpleNamespace(
            assets=SimpleNamespace(files=files), warn=self.warnings.append, check=lambda: None
        )

    def staged(self):
        return {
            p.relative_to(self.stage).as_posix(): p.read_bytes()
            for p in self.stage.rglob("*") if p.is_file()
        }

    def test_smp_and_static_projects_sharing_an_output(self):
        outfit = r"Outfit\Skirt_1.nif"
        choices = [SimpleNamespace(out=outfit, folder="Outfit", source=name)
                   for name in ("rigid.nif", "dynamic.nif", "other.nif")]
        for pr, data in zip(choices, (nif(), nif((HDT, SKIRT)), nif((HDT, SHAWL)))):
            (self.root / pr.source).write_bytes(data)
        assets = self.app.assets
        assets.bsfile = lambda rel: self.root / Path(rel).name
        assets.model = lambda rel: None
        self.assertIs(choose_project(assets, choices), choices[1])
        assets.model = lambda rel: self.root / "rigid.nif"
        self.assertIs(choose_project(assets, choices[::-1]), choices[0])
        assets.model = lambda rel: self.root / "other.nif"
        self.assertIs(choose_project(assets, choices), choices[2])
        assets.model = lambda rel: self.root / "dynamic.nif"
        self.assertIs(choose_project(assets, choices), choices[1])

    def test_only_named_extra_data_is_a_physics_reference(self):
        unused = "meshes/Outfit/Unused.xml"
        self.assertEqual(list(xml_refs(nif())), [])
        self.assertEqual(list(xml_refs(nif((HDT, unused), attached=False))), [])
        self.assertEqual(list(xml_refs(nif(("BODYTRI", unused)))), [])
        raw = nif((HDT, SKIRT), ("Other", unused), (HDT, SHAWL))
        self.assertCountEqual(xml_refs(raw), [SKIRT, SHAWL])

    def test_nested_configs_are_deduplicated_and_preserved(self):
        p = Physics(self.app)
        for ref in xml_refs(nif((HDT, r"Data\meshes\Outfit\Skirt.xml"), (HDT, SHAWL))):
            p.add(ref)
        p.add(SKIRT.upper())
        p.add("data/" + SHAWL.lower())
        p.install(self.stage)
        files = self.staged()
        self.assertEqual(len(files), 2)
        self.assertEqual(
            {key(s): b for s, b in files.items()},
            {key(s): self.sources[s] for s in (SKIRT, SHAWL)},
        )
        with archive(files) as z:
            result = p.validate(z)
        self.assertCountEqual(map(key, result["packed"]), [key(SKIRT), key(SHAWL)])
        self.assertEqual(result["external"], [])
        self.assertFalse(self.warnings)

    def test_report_paths_exist_with_exact_archive_case(self):
        p = Physics(self.app)
        p.add(SKIRT.upper())
        p.install(self.stage)
        with archive({SKIRT: self.sources[SKIRT]}) as z:
            info = p.validate(z)
            self.assertEqual(info["packed"], [SKIRT])
            self.assertEqual(z.read(info["packed"][0]), self.sources[SKIRT])

    def test_collect_source_weights_and_extra_path(self):
        self.app.bs = SimpleNamespace(base=self.root / "project")
        project = SimpleNamespace(name="TestSkirt", folder="Outfit", source="Skirt.nif", out=r"Outfit\Skirt_1.nif")
        extra = r"Outfit\Decoration.nif"
        model_refs = {project.out: SKIRT, r"Outfit\Skirt_0.nif": SHAWL, extra: EXTERNAL}
        models = {}
        for rel, ref in model_refs.items():
            path = self.root / "meshes" / Path(rel.replace("\\", "/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(nif((HDT, ref)))
            models[rel] = path
        self.app.assets.model = models.get
        source = self.app.bs.base / "ShapeData" / project.folder / project.source
        source.parent.mkdir(parents=True)
        source.write_bytes(nif((HDT, "meshes/Outfit/Unused.xml")))
        p = Physics(self.app)
        p.collect([project], [extra])
        self.assertTrue(any("TestSkirt" in w for w in self.warnings))
        p.install(self.stage)
        files = self.staged()
        self.assertCountEqual(map(key, files), map(key, [SKIRT, SHAWL, "meshes/Outfit/Unused.xml"]))
        with archive(files) as z:
            result = p.validate(z)
        self.assertEqual(list(map(key, result["external"])), [key(EXTERNAL)])

    def test_missing_dependency_is_reported_separately(self):
        p = Physics(self.app)
        p.add(SKIRT)
        p.add(EXTERNAL)
        p.install(self.stage)
        files = self.staged()
        self.assertEqual(list(map(key, files)), [key(SKIRT)])
        with archive(files) as z:
            result = p.validate(z)
        self.assertEqual(list(map(key, result["packed"])), [key(SKIRT)])
        self.assertEqual(list(map(key, result["external"])), [key(EXTERNAL)])
        self.assertTrue(any("shared.xml" in str(w).casefold() for w in self.warnings))

    def test_unsafe_paths_non_xml_and_global_config_are_skipped(self):
        for ref in (
            r"meshes\..\Outside.xml",
            r"Data\meshes\..\..\Outside.xml",
            r"C:\meshes\Outfit\Skirt.xml",
            r"\\example.invalid\meshes\Outfit\Skirt.xml",
            "meshes/Outfit/Skirt.nif",
            GLOBAL,
            "Data/" + GLOBAL.upper(),
            GLOBAL.replace("/default", "//default"),
        ):
            with self.subTest(ref=ref):
                self.warnings.clear()
                p = Physics(self.app)
                p.add(ref)
                p.install(self.stage)
                with archive(self.staged()) as z:
                    result = p.validate(z)
                self.assertEqual(result["packed"], [])
                self.assertEqual(self.staged(), {})
                self.assertTrue(self.warnings)
                self.assertFalse((self.root / "Outside.xml").exists())

    def test_rejected_path_cannot_mask_a_valid_relative_reference(self):
        for unsafe in ("\\" + SKIRT, SKIRT + "/"):
            for refs in [(unsafe, SKIRT), (SKIRT, unsafe)]:
                with self.subTest(refs=refs), tempfile.TemporaryDirectory(dir=self.root) as d:
                    stage = Path(d)
                    self.warnings.clear()
                    p = Physics(self.app)
                    for ref in refs:
                        p.add(ref)
                    p.install(stage)
                    self.assertEqual((stage / SKIRT).read_bytes(), self.sources[SKIRT])
                    self.assertTrue(self.warnings)
                    with archive({SKIRT: self.sources[SKIRT]}) as z:
                        result = p.validate(z)
                    self.assertEqual(list(map(key, result["packed"])), [key(SKIRT)])

    def test_missing_and_altered_install_files_fail_validation(self):
        p = Physics(self.app)
        p.add(SKIRT)
        p.add(SHAWL)
        p.install(self.stage)
        files = self.staged()
        self.assertEqual(len(files), 2)
        for name in files:
            for action in ("delete", "alter"):
                with self.subTest(name=name, action=action):
                    changed = files.copy()
                    if action == "delete":
                        del changed[name]
                    else:
                        changed[name] = changed[name].replace(b"bone", b"gone")
                        self.assertNotEqual(changed[name], files[name])
                    with archive(changed) as z, self.assertRaises(Problem):
                        p.validate(z)


if __name__ == "__main__":
    unittest.main(verbosity=2)
