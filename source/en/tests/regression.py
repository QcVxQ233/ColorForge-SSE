"""File/scene/patch safety and dynamic variant-count tests, all inside temporary directories."""

import json, sys, struct, zipfile, tempfile, io, copy
from pathlib import Path

app = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(app), str(app / "deps")]
from studio.scene import collect
from studio.tes import Writer, walk, Rec, z, Source, pack
from studio.files import unzip, local, Problem, Assets
from studio.tex import compose, bc7, checkdds, rgba
from PIL import Image


def rejected(func):
    try:
        func()
    except Problem:
        return
    raise AssertionError("should have been rejected")


def glb(path, j, bin):
    j["buffers"] = [{"byteLength": len(bin)}]
    js = json.dumps(j, ensure_ascii=False).encode()
    js += b" " * (-len(js) % 4)
    bin += b"\0" * (-len(bin) % 4)
    path.write_bytes(
        struct.pack("<4sIIII", b"glTF", 2, 28 + len(js) + len(bin), len(js), 0x4E4F534A)
        + js
        + struct.pack("<I4s", len(bin), b"BIN\0")
        + bin
    )


def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        path = root / "验证配色.glb"

        def scan():
            return collect([path], lambda s: None, lambda: None)

        bin = struct.pack("<15f", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1)
        K = "KHR_materials_variants"
        prim = {"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "material": 0}
        blue = {"name": "月光_青", "pbrMetallicRoughness": {"baseColorFactor": [0.05, 0.5, 1.0, 1.0]}}
        base = {
            "asset": {"version": "2.0"},
            "bufferViews": [
                {"buffer": 0, "byteLength": 36},
                {"buffer": 0, "byteLength": 24, "byteOffset": 36},
            ],
            "accessors": [
                {"componentType": 5126, "count": 3, "type": "VEC3", "bufferView": 0},
                {"componentType": 5126, "type": "VEC2", "count": 3, "bufferView": 1},
            ],
            "meshes": [{"name": "喇叭袖", "primitives": [prim]}],
            "materials": [blue],
            "nodes": [{"name": "喇叭袖", "mesh": 0}],
            "scenes": [{"nodes": [0]}],
        }
        for n in [1, 2, 3, 6, 7, 8, 11, 20, 73, 127, 251]:
            j = copy.deepcopy(base)
            j["materials"] = [
                {"name": f"区域{i}", "pbrMetallicRoughness": {"baseColorFactor": [i / n, 0.3, 0.8, 1]}}
                for i in range(n)
            ]
            j["extensionsUsed"] = [K]
            j["extensions"] = {K: {"variants": [{"name": "自定义配色 %d" % i} for i in range(n)]}}
            j["meshes"][0]["primitives"][0]["extensions"] = {
                K: {"mappings": [{"variants": [i], "material": i} for i in range(n)]}
            }
            glb(path, j, bin)
            v = scan()
            assert len(v) == n and [x.prims[0].material.index for x in v] == list(range(n))
            assert v[-1].key == "自定义配色 %d" % (n - 1)
        from studio.scene import layout_name

        artificial = copy.deepcopy(base)
        artificial["materials"][0].pop("name")
        artificial["extensions"] = {K: {"variants": [{}]}}
        artificial["meshes"][0]["primitives"][0]["extensions"] = {
            K: {"mappings": [{"variants": [0], "material": 0}]}
        }
        glb(path, artificial, bin)
        variant = scan()[0]
        assert variant.name == "Color 1" and layout_name(variant.name) == "方案 1"
        assert variant.prims[0].material.name == "Material 0"
        assert layout_name(variant.prims[0].material.name) == "材质 0"
        assert layout_name("Color 1") == "Color 1"
        print("Translated fallback names preserve project identity")
        print("Variant counts 1,2,3,6,7,8,11,20,73,127,251 OK")
        j = copy.deepcopy(base)
        j["materials"].append(
            {"name": "月光_紫", "pbrMetallicRoughness": {"baseColorFactor": [0.5, 0.1, 0.65, 1.0]}}
        )
        glb(path, j, bin)
        assert [x.origin for x in scan()] == ["Matching material group"] * 2
        j["meshes"].append(copy.deepcopy(j["meshes"][0]))
        j["meshes"][1]["primitives"][0]["material"] = 1
        j["nodes"].append({"mesh": 1, "name": "第二色"})
        j["scenes"][0]["nodes"].append(1)
        glb(path, j, bin)
        assert [x.origin for x in scan()] == ["Matching mesh group"] * 2
        j["scenes"] = [{"name": "蓝", "nodes": [0]}, {"name": "紫", "nodes": [1]}]
        glb(path, j, bin)
        assert [x.origin for x in scan()] == ["Scene"] * 2
        print("Scene, sibling, material-only OK")
        im = Image.new("RGBA", (16, 16), (50, 100, 150, 255))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        file = buf.getvalue()
        j = copy.deepcopy(base)
        j["bufferViews"].append({"buffer": 0, "byteLength": len(file), "byteOffset": len(bin)})
        j["images"] = [{"bufferView": 2, "mimeType": "image/png"}]
        j["textures"] = [{"source": 0}]
        j["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] = {
            "index": 0,
            "extensions": {"KHR_texture_transform": {"rotation": 1.5, "scale": [2, 1]}},
        }
        glb(path, j, bin + file)
        mat = scan()[0].prims[0].material
        x = compose(mat, Image.new("RGBA", (16, 16), (80, 20, 40, 139)), 512)
        assert x.getpixel((5, 5)) == (5, 71, 150, 139), x.getpixel((5, 5))
        bc7(x, root / "alpha.dds", lambda: None)
        b = (root / "alpha.dds").read_bytes()
        checkdds(b)
        rejected(lambda: checkdds(b[:-1]))
        assert abs(rgba(root / "alpha.dds").getpixel((4, 4))[3] - 139) <= 2
        print("sRGB factors, alpha, KHR_texture_transform and DDS mip integrity OK")
        j["images"] = [{"uri": "../test.png"}]
        glb(path, j, bin)
        rejected(scan)
        zipname = root / "test.zip"
        with zipfile.ZipFile(zipname, "w") as a:
            a.writestr("../escaped.esp", b"evil")
        rejected(lambda: unzip(zipname, root / "out", lambda: None))
        assert not (root / "escaped.esp").exists()
        for s in (
            "../path",
            "C:/path",
            "//server/share",
            "file:streams",
            "dir/./CON",
            "thing/../x",
            "path/.../data",
        ):
            rejected(lambda: local(root, s))
        print("Traversal and corrupt archive rejection OK")

        class Src:
            masters = ["Skyrim.esm"]
            name = "Demo.esp"

        for count, light in [(1, True), (2048, True), (2049, False)]:
            wr = Writer(Src(), "CF_Test")
            for i in range(count):
                wr.add(
                    Rec(
                        b"TXST",
                        wr.new(),
                        0,
                        [
                            (b"EDID", z("tx" + str(i))),
                            (b"OBND", bytes(12)),
                            (b"TX00", z("x.dds")),
                            (b"DNAM", bytes(2)),
                        ],
                    )
                )
            result = list(walk(wr.generate()))
            assert len(result) == count + 1 and bool(result[0].flags & 0x200) == light
        print("ESL / full plugin boundary 2048 -> 2049 OK")
        # Mixed plugin directories and a local body patch without own ARMO records.
        folder = root / "wardrobe"
        (folder / "meshes").mkdir(parents=True)
        (folder / "esp").mkdir()

        def header(*masters):
            return Rec(b"TES4", 0, 0, [(b"MAST", z(n)) for n in masters]).binary()

        def entry(typ, fid, links=()):
            return Rec(
                typ, fid, 0, [(b"EDID", z(typ.decode() + str(fid)))] + [(b"MODL", pack(n)) for n in links]
            ).binary()

        mod = folder / "W.esl"
        alt = folder / "esp" / "W.esp"
        armor, link, color, addon = 0x1000801, 0x1000802, 0x1000803, 0x2000800
        content = (
            header("Skyrim.esm")
            + entry(b"ARMO", armor, [link])
            + entry(b"ARMA", link)
            + entry(b"TXST", color)
        )
        mod.write_bytes(content)
        alt.write_bytes(content)

        def load(src=folder, plugin=""):
            return Source(Assets(src, root, lambda s: None, lambda: None, plugin))

        assert load().name == mod.name and load().light
        assert load(alt).name == alt.name and not load(alt).light
        assert load(plugin="esp/W.esp").name == alt.name
        patch = folder / "UBE.esp"
        patch.write_bytes(
            header("Skyrim.esm", "W.esl") + entry(b"ARMO", armor, [addon, link]) + entry(b"ARMA", addon)
        )
        rejected(load)
        src = load(patch)
        assert list(src.override_masters) == [mod.name] and src.recs[color].kind == b"TXST"
        assert src.items[0].links == [addon, link] and list(src.arms(src.items[0])) == [src.recs[addon]]
        assert Writer(src, "CF").masters == ["Skyrim.esm", mod.name, patch.name]
        mod.write_bytes(content.replace(b"Skyrim.esm", b"Otherx.esm"))
        rejected(lambda: load(patch))
        mod.write_bytes(content)
        (folder / "esp" / "W.esl").write_bytes(b"invalid alternative")
        assert load(mod).name == "W.esl" and load(plugin="W.esl").name == "W.esl"
        print("Plugin selection, standalone ESL, body override TXST and mismatched master checks OK")
        from studio.pbrconfig import LinkedMaps
        from types import SimpleNamespace

        configs = folder / "PBRNifPatcher"
        configs.mkdir()
        tex = folder / "textures"
        (tex / "pbr").mkdir(parents=True)
        for basename in ("fabric", "fabric_n", "fabric_rmaos"):
            (tex / "pbr" / (basename + ".dds")).write_bytes(b)
        for name, color in [
            ("src", (0, 0, 0, 0)),
            ("dark", (0, 0, 0, 255)),
            ("plain", (0, 0, 0, 255)),
            ("hidden", (0, 0, 0, 0)),
        ]:
            bc7(Image.new("RGBA", (16, 16), color), tex / (name + ".dds"), lambda: None)
        (configs / "src.json").write_text(
            json.dumps([{"texture": "src", "rename": "fabric"}]), encoding="utf-8-sig"
        )
        (configs / "dark.json").write_text(
            json.dumps(
                [
                    {
                        "texture": "dark",
                        "slot1": "pbr/fabric.dds",
                        "slot2": "pbr/fabric_n.dds",
                        "slot6": "pbr/fabric_rmaos.dds",
                    }
                ]
            ),
            encoding="utf-8",
        )
        dummy = SimpleNamespace(protected=False, can_convert=True, pbr=False, shader=0)
        report = []
        links = LinkedMaps(Assets(mod, root, lambda s: None, lambda: None), report.append)

        def tx(name):
            return (name + ".dds",) + ("",) * 7

        assert links.resolve(tx("plain"), dummy) == tx("plain")
        assert not links.resolve(tx("hidden"), dummy)[0]
        for mask in ["src", "dark"]:
            paths = links.resolve(tx(mask), dummy)
            assert paths in links.linked and paths[2].lower().endswith("fabric_rmaos.dds")
        print("PBRNifPatcher, transparent stubs and genuine black textures OK")


if __name__ == "__main__":
    main()
