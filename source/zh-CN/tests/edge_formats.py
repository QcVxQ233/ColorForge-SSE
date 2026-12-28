"""glTF and texture edge cases backed only by synthetic fixtures."""

from pathlib import Path
from types import SimpleNamespace
import sys, tempfile, base64, json, io

app = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(app), str(app / "deps")]
from PIL import Image
import numpy as np
from studio import looks, paint, patterns, api, tex, fabric, scene
from studio.files import Problem
from studio.nif import Shape
import DracoPy


def reject(func):
    try:
        func()
    except Problem:
        return
    raise AssertionError("Expected an input validation error")


def image_eq(a, b):
    return a.mode == b.mode and a.size == b.size and a.tobytes() == b.tobytes()


def test_glb(root):
    def save(name, data):
        f = root / name
        f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return f

    def doc(f):
        return scene.collect([str(f)], lambda s: None, lambda: None)

    coords = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=float)
    faces = np.array([[0, 1, 2]], dtype="u4")
    uv = coords[:, :2].copy()
    block = DracoPy.encode(coords, faces=faces, tex_coord=uv, preserve_order=True)
    got = DracoPy.decode(block)
    tag = next(a["unique_id"] for a in got.attributes if a["num_components"] == 2)
    (root / "衣料 [01].bin").write_bytes(block)
    im = Image.new("RGBA", (16, 16), (116, 34, 22, 107))
    im.save(root / "甲片 色.webp", lossless=True)
    ext = "KHR_draco_mesh_compression"
    data = {
        "asset": {"version": "2.0"},
        "buffers": [{"uri": "衣料%20[01].bin", "byteLength": len(block)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(block)}],
        "accessors": [
            {"componentType": 5126, "count": 3, "type": "VEC3"},
            {"componentType": 5126, "count": 3, "type": "VEC2"},
        ],
        "textures": [{"extensions": {"EXT_texture_webp": {"source": 0}}, "sampler": 0}],
        "samplers": [{"wrapS": 33071, "wrapT": 33648}],
        "images": [{"uri": "甲片%20色.webp"}],
        "materials": [
            {
                "name": "Linen",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {
                        "index": 0,
                        "texCoord": 0,
                        "extensions": {"KHR_texture_transform": {"texCoord": 1}},
                    }
                },
                "alphaMode": "BLEND",
            }
        ],
        "meshes": [
            {
                "primitives": [
                    {
                        "material": 0,
                        "attributes": {"POSITION": 0, "TEXCOORD_1": 1},
                        "extensions": {ext: {"bufferView": 0, "attributes": {"TEXCOORD_1": tag}}},
                    }
                ]
            }
        ],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
    }
    path = save("套装 海蓝.gltf", data)
    p = doc(path)[0].prims[0]
    assert (
        np.allclose(p.uv, uv)
        and p.vertexcount == 3
        and p.material.uvset == 1
        and p.material.wrap == (33071, 33648)
    )
    assert image_eq(p.material.im(), im)
    base = Image.new("RGBA", im.size, (215, 175, 80, 193))
    assert tex.compose(p.material, base, 16, alpha="auto").getpixel((0, 0))[-1] == 107
    assert tex.compose(p.material, base, 16, alpha="original").getpixel((0, 0))[-1] == 193
    # Normalized, strided accessor with a sparse replacement and a data URI.
    raw = bytes([0, 0, 0, 0, 255, 0, 0, 0, 0, 0, 0, 0, 2, 0, 255])
    data["buffers"] = [
        {
            "uri": "data:application/octet-stream;base64," + base64.b64encode(raw).decode(),
            "byteLength": len(raw),
        }
    ]
    data["bufferViews"] = [
        {"buffer": 0, "byteLength": 12, "byteStride": 4},
        {"buffer": 0, "byteOffset": 12, "byteLength": 1},
        {"buffer": 0, "byteOffset": 13, "byteLength": 2},
    ]
    data["accessors"][1] = {
        "componentType": 5121,
        "normalized": True,
        "count": 3,
        "type": "VEC2",
        "bufferView": 0,
        "sparse": {
            "count": 1,
            "indices": {"componentType": 5121, "bufferView": 1},
            "values": {"bufferView": 2},
        },
    }
    data["meshes"][0]["primitives"][0].pop("extensions")
    png = io.BytesIO()
    im.save(png, "PNG")
    data["images"][0]["uri"] = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
    data["materials"][0]["alphaMode"] = "OPAQUE"
    other = save("套装 粉蓝.gltf", data)
    assert len(doc(root)) == 2
    chosen = doc(other)[0].prims[0]
    assert np.allclose(chosen.uv, uv) and image_eq(chosen.material.im(), im)
    assert tex.compose(chosen.material, base, 16, alpha="auto").getpixel((0, 0))[-1] == 193
    assert tex.compose(chosen.material, base, 16, alpha="glb").getpixel((0, 0))[-1] == 255
    for i, x in enumerate((33071, 33648, 10497)):
        arr = np.zeros((16, 16, 4), "u1")
        arr[:, :, 0] = np.arange(16) * 10
        arr[:, :, 3] = 255
        result = tex.warp(
            Image.fromarray(arr), (16, 16), False, (1.0, 0.0, 1.0, 1.0, 0.0), (x, x), (0.0, 0.0, 1.0, 1.0)
        )
        assert result.getpixel((2, 2))[0] == (150, 130, 20)[i]
    data["bufferViews"][0]["extensions"] = {"EXT_meshopt_compression": {}}
    reject(lambda: doc(save("fault.gltf", data)))
    data["bufferViews"][0].pop("extensions")
    data["textures"] = [{"extensions": {"KHR_texture_basisu": {"source": 0}}}]
    reject(lambda: doc(save("fault.gltf", data)))
    data["textures"] = [{"source": 0}]
    for uri in ["../outside.png", "http://example.invalid/a.png", "%2e%2e/bad.png", "file://host/file"]:
        data["images"][0]["uri"] = uri
        reject(lambda: doc(save("fault.gltf", data)))
    data["nodes"][0]["children"] = [0]
    reject(lambda: doc(save("fault.gltf", data)))
    print(
        "Draco, external WebP, embedded PNG, sparse normalized UV, 3 alpha and 3 wrap modes, local glTF folder, error handling OK"
    )


def test_maps(root):
    def save(name, img):
        f = root / name
        img.save(f)
        return str(f.resolve())

    y, x = np.mgrid[:64, :128]
    base = Image.fromarray(np.dstack((x, 2 * y, x + y, 2 * x)).astype("u1"))
    data = Image.fromarray(np.dstack((2 * x, 3 * y, x + y, y)).astype("u1"))
    normal = Image.new("RGBA", base.size, (128, 190, 241, 70))
    flat = Image.new("RGBA", base.size, (128, 128, 255, 107))
    glow = Image.new("RGBA", base.size, (219, 155, 70, 255))
    basefile = save("fabric_Base_Color.png", base)
    normfile = save("fabric_NormalGL_4K.png", normal)
    datafile = save("fabric_RMAOS.dds.png", data)
    glowfile = save("fabric_Emissive.png", glow)
    for ext in ("png", "bmp", "tiff", "webp", "tga", "jpg"):
        f = save("material." + ext, base.convert("RGB") if ext == "jpg" else base)
        assert tex.rgba(Path(f)).size == base.size

    def surface(**st):
        valid = looks.verified_style(st)
        return paint.edit_bundle(base, flat, data, glow, valid, pbr=True, enable_glow=True)

    raw = surface(texture={"normal": normfile})["normal"]
    ogl = surface(texture={"normal": normfile}, texture_gl=True)["normal"]
    rot = surface(texture={"normal": normfile}, texture_angle=90)["normal"]
    assert raw.getpixel((0, 0))[1] > 175 and ogl.getpixel((0, 0))[1] < 83 and rot.getpixel((0, 0))[0] < 83
    assert raw.getchannel("A").getextrema() == (107, 107)
    assert image_eq(surface(texture={"normal": normfile}, texture_strength=0)["normal"], flat)
    orm = surface(texture={"orm": datafile})["rmaos"]
    assert np.array_equal(np.asarray(orm), np.asarray(data)[:, :, [1, 2, 0, 3]])
    names = {"base": basefile, "normal": normfile, "glow": glowfile, "rmaos": datafile}
    for k, v in zip(looks.CHANNELS, (19, 51, 184, 244)):
        names[k] = save("stone_" + k + "_4096.png", Image.new("L", base.size, v))
    assert fabric.classify([p for k, p in names.items() if k != "rmaos"]) == {
        k: p for k, p in names.items() if k != "rmaos"
    }
    assert surface(texture=names)["rmaos"].getpixel((1, 1)) == (19, 51, 184, 244)
    reject(lambda: fabric.classify([basefile, basefile]))
    reject(lambda: fabric.classify([save("one.png", base), save("two.png", data)]))
    for sc, angle in [(0.05, -180), (0.25, -70), (0.5, 0), (1, 0), (2, 60), (8.0, 180)]:
        style = dict(
            texture={k: names[k] for k in ("base", "normal", "rmaos", "glow")},
            texture_angle=angle,
            texture_scale=sc,
        )
        out = surface(**style)
        assert image_eq(out["base"].getchannel("A"), base.getchannel("A"))
        assert image_eq(out["rmaos"], fabric.repeat(data, base.size, sc, angle, lambda: None))
    layers = [dict(kind="star", x=(k + 1) / 34, size=0.03, opacity=0.8, rotation=-55) for k in range(32)]
    assert len(looks.verified_style({"patterns": layers})["patterns"]) == 32
    assert not image_eq(surface(patterns=layers)["base"], base)
    reject(lambda: looks.verified_style({"patterns": layers + [layers[0]]}))
    inactive = surface(patterns=[{"kind": "sun", "effect": "glow", "opacity": 0}])
    assert image_eq(inactive["glow"], glow)
    for token in ["rmaos", "orm"]:
        res = api.execute(
            {
                "action": "pbr_pack",
                "packing": token,
                "source": datafile,
                "values": {"roughness": 0.2},
                "maps": {"metallic": names["metallic"]},
                "output": str(root),
                "dds": False,
            }
        )
        row = res["files"][token]
        assert "dds" not in row
        value = tex.rgba(Path(row["png"])).getpixel((7, 8))
        assert value == ((51, 51, 15, 8) if token == "rmaos" else (14, 51, 51, 255)), value
        p = api.execute(
            {
                "action": "pbr_surface",
                "packing": token,
                "source": basefile,
                "maps": {"normal": normfile, "glow": glowfile, "rmaos": datafile},
                "style": {"emission": 1.2, "invert_y": True},
                "output": str(root),
            }
        )
        assert set(p["files"]) == {"base", "normal", token, "glow"}
        assert all(row["dxgi"] == (99 if k in ("base", "glow") else 98) for k, row in p["files"].items())
    print(
        "Image formats, channel imports, DirectX/OpenGL normals, rotation, 5%-800%, 32/33 layers, disabled layers and both PBR layouts OK"
    )
    sh = Shape(
        "GlowPlate",
        0,
        (basefile, normfile, glowfile, "", "", "", "", "", ""),
        np.empty((0, 3)),
        np.empty((0, 2)),
        2,
        (0, 0, 1, 1),
    )
    assets = SimpleNamespace(texture=lambda f: Path(f))
    a = SimpleNamespace(
        cfg=SimpleNamespace(pbr_mode="auto", alpha="original", resolution=256),
        assets=assets,
        slots={"u": SimpleNamespace(sh=sh, tx=sh.tx)},
        check=lambda: None,
        warn=print,
    )
    artist = paint.Artist(a)
    v = SimpleNamespace(design={"styles": {"u": {"emission": 0}}})
    assert artist.surface(v, "u", 256, bake=True)["glow"].convert("RGB").getbbox() is None
    v.design["styles"]["u"] = {"patterns": [{"kind": "star", "size": 0.8, "effect": "ink"}]}
    bundle = artist.surface(v, "u", 256, bake=True)
    page = bundle["glow"]
    _, alpha = patterns.layer_image(v.design["styles"]["u"]["patterns"][0], page.size)
    assert alpha.getextrema() == (0, 255) and alpha.getpixel((128, 64)) == 0
    expected = Image.composite(Image.new("RGBA", page.size, (0, 0, 0, 255)), glow.resize(page.size), alpha)
    assert image_eq(page, expected)
    assert page.getpixel((128, 64)) == glow.getpixel((0, 0))
    assert np.max(np.asarray(page)[:, :, 0][np.asarray(alpha) == 255]) == 0
    v.design["styles"]["u"] = {"texture": {"base": basefile}}
    old = artist.surface(v, "u", 64)["base"]
    save(Path(basefile).name, Image.new("RGBA", (32, 32), "red"))
    assert not image_eq(artist.surface(v, "u", 64)["base"], old)
    print("Native zero emission, opaque ink on glowing material and replaced input texture cache OK")


def main():
    with tempfile.TemporaryDirectory(prefix="CFFormats_") as tmp:
        root = Path(tmp)
        test_glb(root)
        test_maps(root)
    assert not root.exists()
    print("EDGE_FORMATS_OK")


if __name__ == "__main__":
    main()
