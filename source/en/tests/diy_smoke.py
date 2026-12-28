"""Use: python tests/diy_smoke.py <output-screens> <outfit-mod>. Mod is read-only."""

from pathlib import Path
import sys, os, traceback, time, zipfile, tempfile, json

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "deps"), str(root / "qtenv")]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image
from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import gui, qt_editor, qt_materials
from studio.patterns import symbol
from studio import looks
from studio.tex import rgba

qa = Path(sys.argv[1]).resolve()
qa.mkdir(parents=True, exist_ok=True)
mod = Path(sys.argv[2]).resolve()
app = QApplication([])
gui.style(app)
errors = []


def report(t, v, tb):
    e = "".join(traceback.format_exception(t, v, tb))
    errors.append(e)
    print(e, flush=True)


sys.excepthook = report


def alert(parent, title, msg, *a):
    if title == "Delete custom design":
        return True
    raise AssertionError((title, msg))


gui.message = qt_editor.message = qt_materials.message = alert


def pump():
    app.processEvents()
    if errors:
        raise RuntimeError(errors[-1])


def click(widget, pos=None):
    QTest.mouseClick(
        widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos or widget.rect().center()
    )
    pump()


def wait(win):
    end = time.monotonic() + 400
    while win.busy:
        pump()
        if time.monotonic() > end:
            raise TimeoutError("UI worker")
        time.sleep(0.01)
    for _ in range(3):
        pump()


def save(name, widget):
    if hasattr(widget, "paint_now"):
        widget.paint_now()
        assert not widget.stage_err
    for _ in range(3):
        pump()
    assert widget.grab().save(str(qa / (name + ".png")))
    print(name, widget.size(), flush=True)


with tempfile.TemporaryDirectory(prefix="CFUI_") as tmp:
    temp = Path(tmp)
    os.environ["COLORFORGE_SETTINGS_DIR"] = str(temp / "preferences")
    im = Image.new("RGBA", (256, 256), "#ECAD5F")
    im.putalpha(symbol("snow", 256))
    im.save(temp / "image.png")
    tex = Image.new("RGB", (256, 256), "#525193")
    tex.paste("#8B71AB", (0, 0, 256, 256), mask=symbol("diamond", 256))
    tex.save(temp / "Brocade_basecolor.png")
    norm = Image.new("RGBA", (256, 256), (128, 128, 255, 135))
    norm.save(temp / "Brocade_normal.png")
    Image.new("L", (256, 256), 102).save(temp / "Brocade_roughness.png")
    files = [str(p) for p in temp.glob("Brocade_*.png")]
    e = gui.App()
    e.resize(1236, 810)
    e.show()
    pump()
    save("start", e)
    e.receive([str(mod)])
    e.cfg.resolution = 256
    e.cfg.output = str(temp / "out")
    e.cfg.sam = True
    e.cfg.bundle_meshes = True
    e.show_import()
    save("input", e)
    finished = []

    def manipulate(d, op):
        d.resize(1350, 846)
        pump()
        if op == "first":
            assert len(d.a.variants) == 1 and d.title == "White"
            save("white", d)
            d.reject()
        elif op == "second":
            click(d.tabs.buttons[2])
            click(d.tile_original)
            d.sliders["texture_scale"].line.setValue(180)
            d.paint_now()
            assert d.main_style()["tile_original"] and d.main_style()["texture_scale"] == 1.8
            d.undo()
            d.undo()
            assert "tile_original" not in d.main_style()
            click(d.tabs.buttons[0])
            d.name.setText("Midnight Gold")
            d.choose(d.available)
            click(d.swatch_buttons[27])
            click(d.tabs.buttons[1])
            click(d.mat_tiles["silk"])
            metal = [
                u
                for u in d.available
                if any(k in d.a.slots[u].sh.name for k in ("MTop", "Belt", "Cat", "MHat", "HCat", "Heels"))
            ]
            if metal:
                d.choose(metal)
                click(d.mat_tiles["gold"])
            d.choose([d.main_uid()])
            d.sliders["specular"].line.setValue(141)
            save("metal", d)
            click(d.tabs.buttons[0])
            d.hex.setText("#4D3178")
            d.on_hex()
            assert d.main_style()["color"] == "#4D3178"
            d.keep()
            d.recent()
            save("color", d)
            click(d.tabs.buttons[2])
            d.load_texture(files)
            assert set(d.main_style()["texture"]) == {"base", "normal", "roughness"}
            d.sliders["texture_angle"].line.setValue(28)
            d.sliders["texture_scale"].line.setValue(12)
            d.sliders["texture_strength"].line.setValue(56)
            d.sliders["strength"].line.setValue(64)
            d.paint_now()
            old = d.canvas.img.toImage()
            d.zoom_texture(2)
            d.paint_now()
            assert d.canvas.img.toImage() != old
            d.undo()
            d.paint_now()
            assert d.canvas.img.toImage() == old
            d.redo()
            assert d.main_style()["texture_scale"] == 0.24
            save("texture", d)
            click(d.tabs.buttons[3])
            d.add_layer("lotus")
            d.repeat.setChecked(True)
            d.pattern_sliders["size"].line.setValue(7)
            d.pattern_effect.setCurrentIndex(d.pattern_effect.findData("foil"))
            d.change_layer("color", "#EEC078", True)
            d.add_layer("image", str(temp / "image.png"))
            d.layer_action("clone")
            d.layer_action(-1)
            d.layer_action("remove")
            assert len(d.layers()) == 2
            click(d.views.buttons[2])
            d.paint_now()
            pump()
            r = d.canvas.target
            click(d.canvas, QPointF(r.left() + 0.37 * r.width(), r.top() + 0.61 * r.height()).toPoint())
            assert abs(d.layer()["x"] - 0.37) < 0.005
            save("uv", d)
            click(d.views.buttons[0])
            d.paint_now()
            pump()
            r = d.canvas.target
            pr = d.canvas.projection
            uid = d.uid
            ix = next(ids for u, ids, _ in pr.views[0] if u == uid)
            old = d.layer()["x"]
            for val in ix[:: max(1, len(ix) // 55)]:
                pt = QPointF(
                    r.left() + ((val % pr.w) + 0.5) / pr.w * r.width(),
                    r.top() + ((val // pr.w) + 0.5) / pr.h * r.height(),
                ).toPoint()
                hit = d.canvas.at(pt)
                if hit and hit[0] == uid:
                    click(d.canvas, pt)
                    break
            assert d.layer()["x"] != old
            d.layer_action("remove")
            save("pattern", d)
            click(d.solo)
            save("solo", d)
            click(d.solo)
            d.resize(980, 630)
            save("compact", d)
            click(d.commit)
        elif op == "cancel":
            assert d.title.startswith("Midnight Gold")
            d.name.setText("Cancel test")
            d.choose(d.available)
            d.color("#55ABCE")
            d.pbr.setCurrentIndex(1)
            d.reject()
        else:
            d.name.setText("Lake blue")
            d.choose(d.available)
            d.color("#276F90")
            d.preset("velvet")
            click(d.commit)
        finished.append(op)

    def control(op):
        def check():
            d = getattr(e, "editor", None)
            if not d:
                QTimer.singleShot(25, check)
                return
            try:
                manipulate(d, op)
            except Exception as exc:
                report(type(exc), exc, exc.__traceback__)
                d.reject()

        QTimer.singleShot(40, check)

    control("first")
    click(e.primary)
    wait(e)
    assert "first" in finished and e.page == 1 and e.a
    control("second")
    click(e.duplicate)
    assert len(e.a.variants) == 2 and e.index == 1
    save("review", e)
    profile = e.a.profile()
    import shutil

    source = looks.archive_profile(e.a, temp / "portable")
    other = temp / "second" / "moved"
    shutil.copytree(source, other)
    moved = json.loads((other / "Mapping.json").read_text(encoding="utf8"))
    assert str(temp).replace("\\", "\\\\") not in (other / "Mapping.json").read_text(encoding="utf8")
    assert len(list((other / "Textures").iterdir())) == 3
    e.a.apply_profile(moved, other)
    refs = [
        path
        for look in e.a.profile()["designs"]
        for item in look["styles"].values()
        for path in item.get("texture", {}).values()
    ]
    assert refs and all(Path(f).resolve().is_relative_to(other.resolve()) for f in refs)
    e.a.apply_profile(profile)
    assert e.a.profile() == profile
    print("portable project moved and reloaded", flush=True)
    control("cancel")
    click(e.material_button)
    assert e.a.profile() == profile and e.cfg.pbr_mode == "auto"
    control("third")
    click(e.new_button)
    assert len(e.a.variants) == 3
    save("three", e)
    e.remove_design()
    pump()
    assert e.a.profile() == profile
    e.edit_review(lambda: e.a.apply_profile(profile), saved=True)
    wait(e)
    assert e.a.profile() == profile
    click(e.primary)
    wait(e)
    assert e.page == 2
    save("completed", e)
    rep = json.loads((e.result / "BuildReport.json").read_text(encoding="utf8"))
    assert rep["stats"]["verified"] and rep["stats"]["colors"] == 2 and rep["stats"]["sam"]
    assert not zipfile.ZipFile(e.result / rep["install"]).testzip()
    print("Stats", rep["stats"], flush=True)
    e.show_review()
    pump()
    e.back(True)
    pump()
    e.close()
    dialog_parent = gui.QWidget()
    d = qt_materials.MapStudio(dialog_parent, str(temp / "maps"))
    d.resize(640, 714)
    d.show()
    pump()
    d.switch(2)
    d.source.assign(str(temp / "Brocade_basecolor.png"))
    d.preset.setCurrentIndex(3)
    click(d.ok)
    wait(d)
    assert d.result["verified"]
    path = d.result["files"]["rmaos"]["png"]
    d.switch(0)
    d.source.assign(path)
    save("pbr", d)
    click(d.ok)
    wait(d)
    maps = d.result["files"]
    d.switch(1)
    for k, v in maps.items():
        d.packed[k].assign(v["png"])
    click(d.ok)
    wait(d)
    assert rgba(Path(path)).tobytes() == rgba(Path(d.result["files"]["rmaos"]["png"])).tobytes()
    save("pack", d)
    d.close()
assert not errors
print("DIY_SMOKE_OK")
