"""Non-interactive application test. Supply an installed outfit or archive and matching model."""

import os, sys, traceback, json, time, zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "deps"), str(root / "qtenv")]
from PySide6.QtCore import Qt, QPoint, QUrl, QMimeData
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import gui
from gui import App, Settings, Mapping, Items, style

qa = Path(sys.argv[1]).resolve()
mod = Path(sys.argv[2]).resolve()
glb = Path(sys.argv[3]).resolve()
qa.mkdir(exist_ok=True, parents=True)
app = QApplication([])
style(app)
errors = []


def error(t, v, tb):
    errors.append("".join(traceback.format_exception(t, v, tb)))
    print(errors[-1], flush=True)


sys.excepthook = error


def verify_msg(*args, **kw):
    print("NOTICE", args[1:3], flush=True)
    errors.append(str(args[1:3]))
    return False


gui.message = verify_msg
win = App()
win.setMinimumSize(910, 590)
win.resize(1236, 810)
win.show()


def pump():
    app.processEvents()
    if errors:
        raise RuntimeError(errors[-1])


def shot(name, widget=win):
    for _ in range(4):
        pump()
    print(name, widget.size().toTuple(), flush=True)
    assert widget.grab().save(str(qa / (name + ".png")))


def wait():
    limit = time.monotonic() + 360
    while win.busy:
        if time.monotonic() > limit:
            raise TimeoutError()
        pump()
        time.sleep(0.02)
    for _ in range(4):
        pump()
    if win.logs:
        print(win.logs[-1], flush=True)


def click(widget, pos=None):
    QTest.mouseClick(
        widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos or widget.rect().center()
    )
    pump()


shot("01_home")
stage = win.stage
click(stage, stage.hits[-1][0].center().toPoint())
assert stage.current == len(stage.colors) - 1
stage.theme()
stage.fade.setCurrentTime(180)
shot("01_dark")
stage.theme()
stage.sample()
mime = QMimeData()
mime.setUrls([QUrl.fromLocalFile(str(p)) for p in (mod, glb)])
actions = (Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
entry = QDragEnterEvent(QPoint(150, 175), *actions)
QApplication.sendEvent(win, entry)
assert entry.isAccepted()
drop = QDropEvent(QPoint(150, 175), *actions)
QApplication.sendEvent(win, drop)
pump()
assert Path(win.cfg.mod) == mod and [Path(v) for v in win.cfg.inputs] == [glb]
win.cfg.output = str(qa / "out")
win.cfg.resolution = 512
win.cfg.sam = True
win.show_import()
shot("02_files")
d = Settings(win, win.cfg)
d.show()
shot("03_settings", d)
d.tabs.setCurrentIndex(1)
shot("03_bs", d)
d.tabs.setCurrentIndex(2)
shot("03_advanced", d)
d.save()
assert d.new == win.cfg
d.deleteLater()
click(win.primary)
shot("04_progress")
wait()
assert win.a and win.page == 1
a = win.a
wd = win.wardrobe
print("swatches", wd.swatches, flush=True)
shot("05_review")
if len(a.variants) > 9:
    win.search.setText(a.labels[a.variants[-1].uid])
    pump()
    assert not win.cards[-1][0].isHidden()
    assert any(c[0].isHidden() for c in win.cards[:-1])
    shot("05_search")
    win.search.clear()
    pump()
key = next((k for k, v in enumerate(a.variants) if v.key == "白紫"), len(a.variants) - 1)
click(win.cards[key][0])
win.stage.fade.setCurrentTime(180)
assert win.index == key
shot("06_color")
stage.compare()
stage.fade.setCurrentTime(180)
assert stage.original
shot("06_original")
stage.compare()
stage.fade.setCurrentTime(180)
assert not stage.original
win.stage.reverse()
win.stage.fade.setCurrentTime(180)
win.stage.theme()
shot("07_back")
win.stage.theme()
win.stage.reverse()
win.stage.fade.setCurrentTime(180)
win.resize(1000, 660)
shot("08_small")
win.resize(1236, 810)
pump()
ck = win.cards[key][1]
v = a.variants[key]
pre = a.chosen[v.uid]
click(ck)
assert a.chosen[v.uid] != pre
click(ck)
assert a.chosen[v.uid] == pre
d = Items(win, a)
d.show()
shot("09_items", d)
ck1 = next(iter(d.boxes.values()))
click(ck1)
d.apply()
assert len(d.excluded) == 1
d.deleteLater()
d = Mapping(win, a, v)
d.show()
shot("10_mapping", d)
old = d.uid
d.combo.setCurrentIndex(0)
d.apply()
assert d.local[old].manual and d.local[old].ix == -1
d.search.setText("xyz123")
d.search.clear()
d.reject()
d.deleteLater()
profile = a.profile()
# Re-applying an original profile clears any later manual override.
a.matches[v.uid][old] = d.local[old]
win.choose_set("none")
assert not any(a.chosen.values())
win.edit_review(lambda: a.apply_profile(profile), saved=True)
wait()
assert a.chosen[v.uid] == pre and win.index == key and not a.matches[v.uid][old].manual
if "--scan" not in sys.argv:
    click(win.primary)
    shot("11_generating")
    wait()
    assert win.page == 2
    shot("12_result")
    assert len(stage.colors) == sum(a.chosen.values())
    win.resize(1000, 660)
    shot("13_resultsmall")
    t = json.loads((win.result / "BuildReport.json").read_text(encoding="utf8"))
    assert t["stats"]["verified"]
    with zipfile.ZipFile(win.result / t["install"]) as z:
        assert z.testzip() is None
    print("result", win.result, t["stats"], flush=True)
    win.show_review()
    pump()
    win.back(True)
    assert not win.cfg.inputs and win.page == 0 and not win.cfg.mod
win.dirty = False
win.close()
pump()
assert not errors
print("GUI_SMOKE_OK")
