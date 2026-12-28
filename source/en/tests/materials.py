"""Procedural fixtures. No game files, internet, test framework or GUI session needed."""

import io, sys, json, tempfile
from pathlib import Path

app = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(app), str(app / "deps")]
from PIL import Image
import numpy as np
from studio import looks, patterns, paint, maptools, api, fabric
from studio.files import Problem
from studio.tex import rgba, checkdds, resize_linear


def reject(fn):
    try:
        fn()
    except (Problem, ValueError):
        return
    raise AssertionError("accepted invalid input")


def equals(a, b):
    return a.mode == b.mode and a.size == b.size and a.tobytes() == b.tobytes()


def main():
    with tempfile.TemporaryDirectory(prefix="CFMaterial_") as sandbox:
        root = Path(sandbox)
        y, x = np.mgrid[:128, :128].astype("u1")
        base = Image.fromarray(np.dstack((x + 46, y + 80, x + y, 2 * y)))
        data = Image.fromarray(np.dstack((2 * x, 2 * y, x + y, y * 0)))
        normal = Image.new("RGBA", base.size, (128, 197, 236, 122))
        for role, image in [("normal", normal), ("base", base), ("rmaos", data)]:
            image.save(root / (role + ".png"))

        def run(style, pbr=True, aux=None):
            st = looks.verified_style(style, root)
            out = paint.edit_bundle(
                base, normal, data, None, st, lambda: None, pbr, aux or {}, True, True, paint.glowing(st)
            )
            assert equals(out["base"].getchannel("A"), base.getchannel("A"))
            return out

        assert equals(run({})["base"], base)
        assert equals(run({})["rmaos"], data)
        white = run({"color": "#FFFFFF"})["base"]
        r, g, b, _ = white.split()
        assert equals(r, g) and equals(g, b) and not equals(base, white)
        for k in looks.PRESETS:
            for pbr in [True, False]:
                st = {"color": "#7267BA", "preset": k, "specular": 0.91, "reflection": 1.22}
                out = run(st, pbr)
                assert out["normal"].size == base.size
                assert not equals(out["base"], base)
        for k in patterns.KINDS:
            st = {"kind": k, **({"image": "base.png"} if k == "image" else {})}
            for eff in patterns.EFFECTS:
                first = run(
                    {
                        "patterns": [
                            {
                                **st,
                                "effect": eff,
                                "color": "#E79F35",
                                "size": 0.41,
                                "x": 0.39,
                                "opacity": 0.86,
                                "rotation": -36.0,
                            }
                        ]
                    }
                )
                assert not equals(first["base"], base)
                if eff == "foil":
                    assert not equals(first["rmaos"], data)
                if eff == "glow":
                    assert first["glow"].getpixel((0, 0))[:3] == (0, 0, 0)
                    assert first["glow"].convert("RGB").getbbox()
                if eff == "stitch":
                    assert not equals(normal, first["normal"])
            assert equals(run({"patterns": [{**st, "enabled": False}]})["base"], base)
            assert not equals(
                run({"patterns": [{**st, "tile": True, "rotation": 43.0, "size": 0.12}]})["base"], base
            )
        m = Image.new("L", base.size, 255)
        m.paste(0, (0, 0, 64, 128))
        s = {
            "color": "#A25AD3",
            "preset": "gold",
            "patterns": [{"kind": "moon", "tile": True, "effect": "stitch"}],
        }
        masked = run(s, True, {"mask": m})
        for k, old in [("base", base), ("normal", normal), ("rmaos", data)]:
            assert equals(masked[k].crop((0, 0, 64, 128)), old.crop((0, 0, 64, 128))), k
        vanilla = paint.edit_bundle(
            base,
            normal,
            None,
            None,
            {"patterns": [{"kind": "star", "size": 0.22, "effect": "foil"}]},
            pbr=False,
            environment=base,
        )
        assert vanilla["environment"].getpixel((1, 1)) == base.getpixel((1, 1))
        assert vanilla["normal"].getpixel((1, 1)) == normal.getpixel((1, 1))
        dark = run({"preset": "metal", "color": "#EAAA79", "specular": 0.2})
        bright = run({"preset": "metal", "color": "#EAAA79", "specular": 1.8, "specular_color": "#FF8AC4"})
        assert not equals(dark["base"], bright["base"]) and not equals(dark["rmaos"], bright["rmaos"])
        for role in ("rmaos", "orm"):
            src = root / "rmaos.png"
            split = maptools.process("pbr_split", root, source=str(src), packing=role)
            paths = {k: v["png"] for k, v in split["files"].items()}
            result = maptools.process("pbr_pack", root, maps=paths, packing=role)
            original = data.copy()
            if role == "orm":
                original.putalpha(255)
            assert equals(rgba(Path(result["files"][role]["png"])), original)
            dds = Path(result["files"][role]["dds"])
            assert checkdds(dds.read_bytes(), True) == (128, 128)
            assert np.abs(np.array(rgba(dds), dtype=float) - np.array(original)).mean() < 3.0
        assert resize_linear(data, (64, 64)).getchannel("R").getextrema()[1] > 245
        settings = {
            "texture": {"base": "base.png", "normal": "normal.png", "orm": "rmaos.png"},
            "texture_scale": 0.5,
            "texture_angle": 30.0,
        }
        one = run(settings)
        two = run({**settings, "texture_scale": 2.0})
        assert not equals(one["base"], two["base"]) and not equals(one["rmaos"], two["rmaos"])
        assert equals(run({**settings, "texture_strength": 0})["base"], base)
        assert not equals(run({"tile_original": True, "texture_scale": 0.25})["rmaos"], data)
        assert equals(run({"tile_original": True, "texture_scale": 1})["base"], base)
        assert not equals(
            run({"preset": "linen", "texture_scale": 2.0})["normal"],
            run({"preset": "linen", "texture_scale": 6.0})["normal"],
        )
        test = Image.new("RGBA", (512, 256), (0, 0, 0, 255))
        assert paint.work_size(base, {}, 2048, {"base": test}) == (512, 512)
        assert paint.work_size(base, {}, 256, {"base": test}) == (256, 256)
        assert paint.work_size(test, {}, 256, {}) == (256, 128)
        assert fabric.identify("织锦_Normal_GL_2K.png") == "normal"
        assert fabric.identify("Fabric012_4K-JPG_Roughness.png") == "roughness"
        for item in [
            {"preset": "nonexistent"},
            {"specular": 3},
            {"color": "xx"},
            {"unknown": 2},
            {"texture_scale": 0},
            {"texture_strength": float("nan")},
            {"texture": {"orm": "base.png", "rmaos": "base.png"}},
            {"patterns": [{"kind": "none"}]},
            {"patterns": [{"kind": "dots", "size": -1}]},
            {"patterns": [{"kind": "image", "image": "invalid.png"}]},
            {"patterns": [{"kind": "star"}] * 33},
        ]:
            reject(lambda: looks.verified_style(item, root))
        res = api.execute(
            {"action": "pbr_surface", "source": "base.png", "output": ".", "style": settings}, root
        )
        assert (
            res["verified"] and res["files"]["base"]["dxgi"] == 99 and res["files"]["normal"]["dxgi"] == 98
        )
        assert len(api.mcp_tools()) == len(api.DESCRIPTION)
        for record in (
            {"action": "build", "mod": "bad", "output": ".", "unknown": None},
            {"action": "preview", "mod": "bad", "output": ".", "only": True},
            {"action": "inspect", "mod": "bad", "pbr_mode": "x"},
            {"action": "catalog", "other": 1},
        ):
            reject(lambda: api.execute(record, root))
        server = io.StringIO()
        api.serve(io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n{}\nnot json\n'), server)
        lines = [json.loads(l) for l in server.getvalue().splitlines()]
        assert (
            len(lines) == 3
            and lines[0]["result"] == {}
            and lines[1]["error"]["code"] == -32600
            and lines[2]["error"]["code"] == -32700
        )
        print(
            "PASS · 16 materials, 12 motifs + local alpha, 4 effects, masks, UV zoom, RMAOS/ORM, BC7, AI and MCP checks"
        )


if __name__ == "__main__":
    main()
