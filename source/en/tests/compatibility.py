"""Portable archive/record/recipe regression tests. All generated data is temporary."""

import os, sys, tempfile, struct, subprocess, zlib, zipfile
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy

app = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(app), str(app / "deps")]
import lz4.frame, lz4.block
from PIL import Image
from studio import looks, api
from studio.tes import Rec, Source, Writer, pack, z, walk, alt_read, alt_write, clone
from studio.files import xml, bsa, unzip, Problem, Assets
from studio.project import Config, Project
from studio.tex import Textures


def reject(fn):
    try:
        fn()
    except (Problem, ValueError):
        return
    raise AssertionError("Invalid input accepted")


def rar_file(name, data):
    def header(typ, flags, content):
        raw = struct.pack("<BHH", typ, flags, 7 + len(content)) + content
        return struct.pack("<H", zlib.crc32(raw) & 65535) + raw

    info = struct.pack(
        "<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data), 0, 20, 0x30, len(name), 0x20
    )
    return (
        b"Rar!\x1a\x07\x00"
        + header(0x73, 0, b"\0" * 6)
        + header(0x74, 0x8000, info + name)
        + data
        + header(0x7B, 0, b"")
    )


def virtual_bsa(ver, folder, name, payload, encoding="", embed=False):
    if encoding == "zlib":
        raw = pack(len(payload)) + zlib.compress(payload)
    elif encoding == "lz4":
        raw = pack(len(payload)) + lz4.frame.compress(payload)
    elif encoding == "block":
        raw = pack(len(payload)) + lz4.block.compress(payload, store_size=False)
    else:
        raw = payload
    if embed:
        raw = bytes([len(name)]) + name + raw
    flags = 3 + (4 if encoding else 0) + (0x100 if embed else 0)
    head = struct.pack("<4s8I", b"BSA\0", ver, 36, flags, 1, 1, len(folder) + 1, len(name) + 1, 0)
    folders = (
        struct.pack("<QI", 0, 1)
        + bytes(12 if ver == 105 else 4)
        + bytes([len(folder) + 1])
        + folder
        + b"\0"
    )
    entries = struct.pack("<QII", 0, len(raw), len(head) + len(folders) + 16 + len(name) + 1)
    return head + folders + entries + name + b"\0" + raw


def archives(root):
    def check():
        pass

    data = b"Material test only." * 57
    arc = root / "sample.bsa"
    for ver, encoding in [(104, ""), (104, "zlib"), (105, ""), (105, "block"), (105, "lz4")]:
        for embed in (False, True):
            arc.write_bytes(virtual_bsa(ver, b"textures\\folder", b"cloth.dds", data, encoding, embed))
            output = root / (str(ver) + encoding + str(embed))
            bsa(arc, output, check)
            assert (output / "textures/folder/cloth.dds").read_bytes() == data
    arc.write_bytes(virtual_bsa(105, b"textures", b"cloth.dds", data)[:-24])
    reject(lambda: bsa(arc, root / "short", check))
    warns = []
    arc.write_bytes(virtual_bsa(105, b"meshes\\smp", b"cloak??.xml", data))
    bsa(arc, root / "sidecar", check, warns.append)
    assert len(warns) == 1 and not (root / "sidecar").exists()
    for folder, name in [
        (b"meshes\\..", b"cloak??.xml"),
        (b"textures\\smp", b"??.xml"),
        (b"meshes\\smp", b"??.nif"),
    ]:
        arc.write_bytes(virtual_bsa(105, folder, name, data))
        reject(lambda: bsa(arc, root / "bad", check))
    xmlfile = root / "good.osp"
    xmlfile.write_bytes(
        b'\xef\xbb\xbf<?xml version="1.0" encoding="UT!PBF-8"?>\n<SliderSetInfo><Test>abc</Test></SliderSetInfo>'
    )
    assert xml(xmlfile, warns.append).findtext("Test") == "abc" and len(warns) == 2
    xmlfile.write_bytes(xmlfile.read_bytes()[:-8])
    reject(lambda: xml(xmlfile))
    print("BSA 104/105, raw, zlib, LZ4 frame/block, embedded names, OSP and path checks OK")
    folder = root / "inputs"
    folder.mkdir()
    sample = folder / "甲片[QH] 一.esp"
    sample.write_bytes(data)
    zipname = root / "压缩包.zip"
    with zipfile.ZipFile(zipname, "w", zipfile.ZIP_DEFLATED) as jar:
        jar.write(sample, sample.name)
        jar.writestr("docs/readme.md", b"ignored")
    unzip(zipname, root / "zip", check)
    assert (root / "zip" / sample.name).read_bytes() == data and not (root / "zip/docs").exists()
    tar = Path(os.getenv("SystemRoot", "C:/Windows")) / "System32/tar.exe"
    if tar.is_file():
        file7z = root / "样本.7z"
        subprocess.run(
            [str(tar), "-cf", str(file7z), "--format", "7zip", "-C", str(folder), sample.name],
            creationflags=0x08000000,
            check=True,
        )
        unzip(file7z, root / "7z", check)
        assert (root / "7z" / sample.name).read_bytes() == data
        file_rar = root / "归档.rar"
        file_rar.write_bytes(rar_file(b"x[QH].esl", data))
        unzip(file_rar, root / "rar", check)
        assert (root / "rar/x[QH].esl").read_bytes() == data
        print("ZIP, 7z, plain RAR4, spaces, brackets and Chinese paths OK")
    else:
        print("ZIP OK, Windows tar unavailable, 7z/RAR skipped")


def records(root):
    folder = root / "special"
    folder.mkdir()

    def ent(kind, fid, fields=(), flags=0):
        return Rec(kind, fid, flags, [(b"EDID", z("item" + str(fid))), *fields]).binary()

    def hdr(*names, flags=0):
        return Rec(b"TES4", 0, flags, [(b"MAST", z(n)) for n in names]).binary()

    def load(p):
        return Source(Assets(p, root, lambda s: None, lambda: None))

    master = folder / "Armor.esl"
    master.write_bytes(
        hdr("Skyrim.esm", "Sounds.esm")
        + ent(b"ARMO", 0x02000800, [(b"MODL", pack(0x02000801))])
        + ent(b"ARMA", 0x02000801)
        + ent(b"TXST", 0x02000802, [(b"TX00", z("textures\\steel.dds"))])
    )
    override = folder / "Body.esp"
    override.write_bytes(
        hdr("Skyrim.esm", "BodyMain.esp", "Sounds.esm", "Armor.esl")
        + ent(b"ARMO", 0x03000800, [(b"MODL", pack(0x03000801)), (b"MODL", pack(0x04000801))])
        + ent(
            b"ARMA",
            0x04000801,
            [(b"MOD3", z("Meshes\\outfit.nif")), (b"MO3S", alt_write({("甲", 0): 0x03000802}))],
        )
    )
    src = load(override)
    a = src.items[0]
    assert a.fid == 0x03000800 and a.links == [0x03000801, 0x04000801]
    arm = src.arms(a)[0]
    alts = next(arm.models())[2]
    assert src.recs[alts["甲", 0]].textures[0] == "steel.dds" and 0x02000802 not in src.recs
    assert Writer(src, "CF_Test").masters[-2:] == ["Armor.esl", "Body.esp"]
    assert clone(a, 0x05000801, "test", links={arm.fid: 0x05000802}).links == [0x03000801, 0x05000802]
    original = override.read_bytes()
    for bad in (b"OtherS.esm", b"Skyrim.esm"):
        override.write_bytes(original.replace(b"Sounds.esm", bad))
        reject(lambda: load(override))
    override.write_bytes(original)
    esm = folder / "Local.esm"
    esm.write_bytes(
        hdr("Skyrim.esm", flags=0x81)
        + ent(b"ARMO", 0x01000800, [(b"MODL", pack(0x01000801)), (b"FULL", pack(31)), (b"DESC", pack(77))])
        + ent(b"ARMA", 0x01000801)
    )
    loc = folder / "strings"
    loc.mkdir()
    for name, id_, text in [
        ("english.strings", 31, "Helmet"),
        ("schinese.strings", 31, "头盔"),
        ("schinese.dlstrings", 77, "铸铁护甲"),
    ]:
        q = z(text)
        if "dlstrings" in name:
            q = pack(len(q)) + q
        (loc / ("Local_" + name)).write_bytes(pack(1) + pack(len(q)) + pack(id_) + pack(0) + q)
    src = load(esm)
    assert src.format == "ESM" and src.items[0].full == "Helmet" and src.items[0].get(b"DESC") == "铸铁护甲"
    alt = {("空格 甲", j): 0x1000000 + j for j in range(512)}
    assert alt_read(alt_write(alt)) == alt
    large = ent(b"TXST", 9, [(b"TX00", z("A" * 70000))])
    assert len(next(walk(large)).get(b"TX00")) == 70000
    body = large[24:]
    payload = pack(len(body)) + zlib.compress(body)
    compressed = large[:4] + pack(len(payload)) + pack(0x40000) + large[12:24] + payload
    assert next(walk(compressed)).binary() == large
    print(
        "Reordered local outfit masters, TXST, UTF-8, English ESM title and Chinese description fallback, XXXX and record compression OK"
    )


def recipes(root):
    im = Image.new("RGBA", (64, 32), (38, 62, 77, 86))
    img = root / "test.png"
    im.save(img)
    with Project(Config("", [], str(root)), lambda s: None) as a:
        a.variants = []
        a.src = SimpleNamespace(name="x.esp")
        a.families = [
            SimpleNamespace(id="one", slots=["u"], label="A"),
            SimpleNamespace(id="two", slots=["t"], label="B"),
        ]
        a.slots = {
            "u": SimpleNamespace(base="Steel.dds", sh=SimpleNamespace(name="Arm")),
            "t": SimpleNamespace(base="steel.dds", sh=SimpleNamespace(name="Arm")),
        }
        looks.first_white(a)
        assert looks.selection(a, "texture:STEEL.dds") == ["u", "t"]
        assert looks.selection(a, "*") == ["u", "t"] and looks.selection(a, "A") == ["u"]
        reject(lambda: looks.selection(a, "Arm"))
        before = deepcopy((a.labels, a.chosen, a.status, a.variants))
        for row in (
            dict(uid="d001", name="One"),
            dict(uid="bad", name="Two"),
            dict(name="Broken", default={"metallic": 12}),
        ):
            reject(
                lambda: looks.recipe(
                    a, dict(looks=[dict(name="Good"), row], pbr_mode="convert", exclude=["one"])
                )
            )
            assert (
                (a.labels, a.chosen, a.status) == before[:3]
                and len(a.variants) == 1
                and a.variants[0].design == before[3][0].design
                and not a.exclude
                and a.cfg.pbr_mode == "auto"
            )
        looks.recipe(
            a,
            {
                "looks": [
                    {
                        "name": "Swap",
                        "default": {"tile_original": True},
                        "overrides": {"one": {"texture": {"base": str(img)}}},
                    }
                ]
            },
        )
        st = a.variants[0].design["styles"]
        assert "tile_original" not in st["u"] and st["t"]["tile_original"]
        sig = looks.preview_id(st["u"])
        Image.new("RGBA", (128, 128), "green").save(img)
        assert sig != looks.preview_id(st["u"])
        a.cfg.select = ["Swap"]
        a.select_requested()
        assert a.chosen["d001"]
        a.cfg.select = ["missing"]
        reject(a.select_requested)
        tx = Textures(SimpleNamespace())
        standard = tx.save_map(root, "ColorForge\\Q", im, "base", lambda: None)
        pbr = tx.save_map(root, "PBR\\ColorForge\\Q", im, "base", lambda: None)
        assert pbr != standard and pbr.startswith("PBR\\") and len(tx.paths) == 2
        assert standard == tx.save_map(root, "ColorForge\\Q", im, "base", lambda: None)
    for bad in [
        dict(action="bad"),
        dict(action="build", mod="a", output="b", sam=True, bs_only=True),
        dict(action="preview", mod="a", output="b", brightness=5),
        dict(action="build", mod="a", output="b", recipe={}, profile="A"),
    ]:
        reject(lambda: api.execute(bad))
    print("Atomic recipes, input validation, independent previews and texture caching OK")


def outside_source(root):
    """A wrapper selected as the input is just as much a source as the plugin directory."""
    from unittest.mock import patch

    folder = root / "nested-source"
    nested = folder / "wrapper" / "Data"
    nested.mkdir(parents=True)
    plugin = nested / "demo.esp"
    plugin.write_bytes(b"input")
    assets = Assets(folder, root, lambda s: None, lambda: None)
    target = SimpleNamespace(assets=assets, profile=lambda: {"title": "丝绒"})
    for p in [folder, nested, folder / "sibling", nested / "later"]:
        reject(lambda: assets.external_path(p))
        reject(lambda: looks.save_profile(target, p / "settings.json"))
        reject(lambda: looks.archive_profile(target, p))
    assert plugin.read_bytes() == b"input" and not list(folder.rglob("*.json"))
    out = root / "output.json"
    out.write_bytes(b"working")
    with patch.object(Path, "replace", side_effect=PermissionError("locked")):
        try:
            looks.save_profile(target, out)
        except PermissionError:
            pass
        else:
            raise AssertionError("I/O failure was suppressed")
    assert out.read_bytes() == b"working" and not list(root.glob(".cf_save_*"))
    reject(lambda: looks.save_profile(target, out.with_suffix(".esp")))
    looks.save_profile(target, out)
    assert "丝绒" in out.read_text(encoding="utf8")
    print("Nested source protection and atomic profile save OK")


def main():
    with tempfile.TemporaryDirectory(prefix="CF_Compatibility_") as temp:
        root = Path(temp)
        archives(root)
        records(root)
        recipes(root)
        outside_source(root)
    assert not root.exists()
    print("COMPATIBILITY_OK")


if __name__ == "__main__":
    main()
