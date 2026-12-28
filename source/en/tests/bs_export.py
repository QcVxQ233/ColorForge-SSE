"""Run with python tests/bs_export.py. Synthetic files only, no game or BodySlide needed."""

import io
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "deps")]

from studio.bs import BS, Body
from studio.build import snapshot, zipped
from studio.files import Assets, Problem, dumpxml


TAG = "CF_Test"
GROUP = BS / "SliderGroups/CF_Test_Shared.xml"
SETS = BS / "SliderSets"
NATIVE = SETS / "Tailor/Outfit.osp"
# Deliberately collide with the default generated filename.
SECOND = SETS / "CF_Test_Shared.osp"
DATA = BS / "ShapeData"
OSD = DATA / "Shared/Fit.osd"
BSD = DATA / "Coat/Legacy/Waist.bsd"
COAT = DATA / "Coat/Base.nif"
BOOTS = DATA / "Boots/Base.nif"
HAT = DATA / "Hat/Base.nif"
SELECTED = ["Wear/Coat_1.nif", "Wear/Boots_1.nif", "Wear/Coat_0.nif", "WEAR/BOOTS_1.NIF"]


def put(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def triangle(height):
    """A single BS100 BSTriShape sufficient for the real weight recovery reader."""
    block = bytearray(116)
    struct.pack_into("<iii", block, 88, -1, -1, -1)
    block[100], block[105] = 4, 16  # four floats per vertex, position present
    struct.pack_into("<HHI", block, 108, 1, 3, 54)
    block.extend(struct.pack("<12f3H", 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, height, 0, 0, 1, 2))
    header = b"Gamebryo File Format, Version 20.2.0.7\n"
    header += struct.pack("<IBIII3xH", 0x14020007, 1, 12, 1, 100, 1)
    header += struct.pack("<I10sHIIII4sI", 10, b"BSTriShape", 0, len(block), 1, 4, 4, b"Mesh", 0)
    return header + block


def native_sets(path, *names):
    document = ET.Element("SliderSetInfo", version="2")
    for name in names:
        project = ET.SubElement(document, "SliderSet", name=name)
        ET.SubElement(project, "DataFolder").text = name
        ET.SubElement(project, "SourceFile").text = "Base.nif"
        ET.SubElement(project, "OutputPath").text = r"meshes\Wear"
        ET.SubElement(project, "OutputFile", GenWeights="true").text = name
        ET.SubElement(project, "Shape", target="Mesh", DataFolder="Shared").text = "Mesh"
        slider = ET.SubElement(project, "Slider", name="Fit", big="100")
        ET.SubElement(slider, "Data", target="Mesh").text = r"Fit.osd\Mesh:Fit"
        if name == "Coat":
            waist = ET.SubElement(project, "Slider", name="Waist")
            ET.SubElement(waist, "Data", target="Mesh", local="true").text = "Legacy/Waist.bsd"
    dumpxml(path, document)


def load_body(mod, tmp):
    # Assets needs a plugin to identify the root. It never parses this placeholder.
    put(mod / "Test.esp", b"placeholder")
    assets = Assets(mod, tmp, lambda message: None, lambda: None)
    return Body(assets, TAG, lambda message: None, lambda: None, lambda message: None)


class BodySlideExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        mod = self.root / "input"
        native_sets(mod / NATIVE, "Coat", "Hat")
        native_sets(mod / SECOND, "Boots")
        self.data = {
            COAT: triangle(1), BOOTS: triangle(2), HAT: triangle(3),
            OSD: b"shared slider payload", BSD: b"nested local slider payload",
        }
        for rel, payload in self.data.items():
            put(mod / rel, payload)
        for name in ("Coat", "Boots", "Cape"):
            for weight in (0, 1):
                put(mod / f"meshes/Wear/{name}_{weight}.nif", triangle(weight))
        put(mod / "meshes/Wear/Pin.nif", triangle(0))
        self.bs = load_body(mod, self.root / "work")

    def export(self, paths):
        self.bs.require(paths)
        self.bs.run(no_build=True)
        self.assertFalse(self.bs.built)
        stage = self.root / "main"
        self.projects = self.bs.export(stage, paths, include_outputs=False)
        return self.read_package(stage)

    def read_package(self, stage, backup=False):
        path = stage.with_suffix(".zip")
        zipped(stage, path, self.bs.check)
        with ZipFile(path) as archive:
            self.bs.validate_sources(archive, self.projects, backup=backup)
            files = {Path(name): archive.read(name) for name in archive.namelist()}
            self.assertEqual(len(files), len(archive.namelist()))
        self.assertFalse(any(p.parts[0].lower() == "meshes" for p in files))
        members = ET.fromstring(files[GROUP]).findall("Group/Member")
        self.assertCountEqual([m.get("name") for m in members], [p.name for p in self.projects])
        return files

    def test_native_main_without_backup_or_built_meshes(self):
        files = self.export(SELECTED)
        self.assertCountEqual([p.name for p in self.projects], ["Coat", "Boots"])
        self.assertEqual(set(files), {GROUP, NATIVE, SECOND, *self.data})
        for rel, payload in self.data.items():
            self.assertEqual(files[rel], payload)
        sets = ET.fromstring(files[NATIVE]).findall("SliderSet")
        self.assertEqual([node.get("name") for node in sets], ["Coat", "Hat"])
        self.assertEqual(sets[0].findtext("Slider/Data"), r"Fit.osd\Mesh:Fit")
        # Re-index from the installation archive alone, including the unselected sibling.
        fresh = self.root / "reopened"
        with ZipFile(self.root / "main.zip") as archive:
            archive.extractall(fresh)
        reopened = load_body(fresh, self.root / "fresh-work")
        self.assertCountEqual([p.name for p in reopened.projects.values()], ["Coat", "Boots", "Hat"])
        for project in reopened.projects.values():
            reopened.fetch(project)
        for rel, payload in self.data.items():
            self.assertEqual((reopened.base / rel.relative_to(BS)).read_bytes(), payload)

    def test_mixed_recovery_collision_and_separate_backup(self):
        files = self.export(SELECTED + ["Wear/Cape_1.nif", "Wear/Pin.nif"])
        self.assertEqual(len(self.projects), 4)
        generated = {p for p in files if p.suffix == ".osp"} - {NATIVE, SECOND}
        self.assertEqual(len(generated), 1)
        self.assertEqual(ET.fromstring(files[SECOND]).find("SliderSet").get("name"), "Boots")
        recovered = ET.fromstring(files[generated.pop()]).findall("SliderSet")
        self.assertCountEqual([n.findtext("OutputFile") for n in recovered], ["Cape", "Pin"])
        for node in recovered:
            folder = DATA / node.findtext("DataFolder")
            source = folder / node.findtext("SourceFile")
            self.assertEqual(files[source], triangle(0))
            self.assertEqual(source.with_suffix(".osd") in files, node.findtext("OutputFile") == "Cape")

        stage = self.root / "backup"
        snapshot(SimpleNamespace(bs=self.bs), stage, self.projects)
        backup = self.read_package(stage, backup=True)
        self.assertEqual([p for p in backup if p.suffix == ".osp"], [SECOND])
        names = [n.get("name") for n in ET.fromstring(backup[SECOND]).findall("SliderSet")]
        self.assertCountEqual(names, [p.name for p in self.projects])
        self.assertNotIn(HAT, backup)
        for path in files:
            if path.is_relative_to(DATA) and path != HAT:
                self.assertEqual(backup[path], files[path])

    def test_missing_and_tampered_archive_entries_are_rejected(self):
        files = self.export(SELECTED)
        # Keep the XML well formed and binary lengths unchanged to test content checks.
        modified = {
            NATIVE: files[NATIVE].replace(b'big="100"', b'big="101"'),
            GROUP: files[GROUP].replace(b'name="Coat"', b'name="Fake"'),
            **{p: bytes([files[p][0] ^ 1]) + files[p][1:] for p in (COAT, OSD, BSD)},
        }
        for target, changed in modified.items():
            self.assertNotEqual(files[target], changed)
            for action in ("delete", "alter"):
                with self.subTest(target=target, action=action):
                    buf = io.BytesIO()
                    with ZipFile(buf, "w") as bad:
                        for name, original in files.items():
                            if name == target and action == "delete":
                                continue
                            bad.writestr(name.as_posix(), changed if name == target else original)
                    with ZipFile(buf) as archive, self.assertRaises(Problem):
                        self.bs.validate_sources(archive, self.projects)


if __name__ == "__main__":
    unittest.main(verbosity=2)
