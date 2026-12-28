"""Channel selection, import, RMAOS/ORM studio. Work runs in a private thread."""

from pathlib import Path
import threading, queue
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget, QFileDialog, QLineEdit, QStackedWidget
from ui_kit import col, row, text, frame, btn, scroll, Elide, INK, MUTED, DARK
from qt_dialogs import Panel, Combo, message, switch_line, size_text
from qt_tools import IMAGES, LABELS, selector, Slider
from studio import looks, maptools, fabric
from studio.tex import rgba
from studio.files import Cancelled, Problem


class MapRow(QWidget):
    def __init__(self, role, change=None):
        super().__init__()
        self.role = role
        self.path = ""
        self.change = change
        line = row(self, 0, 6)
        self.title = text(LABELS.get(role, role), 13, INK, 500)
        self.title.setFixedWidth(78)
        line.addWidget(self.title)
        self.field = Elide("Not set", 12, MUTED, 500, True)
        line.addWidget(self.field, 1)
        self.pick_button = btn("", self.pick, "folder", "line", 31, "Select " + self.title.text(), 15)
        self.clear_button = btn("", lambda: self.assign(""), "close", "clean", 27, "Clear", 14)
        line.addWidget(self.pick_button)
        line.addWidget(self.clear_button)
        self.assign("", False)

    def pick(self):
        fn = QFileDialog.getOpenFileName(self, "Select " + self.title.text(), self.path, IMAGES)[0]
        if fn:
            self.assign(fn)

    def assign(self, path, emit=True):
        if path and emit:
            try:
                looks.image_path(path)
                rgba(Path(path))
            except Exception as e:
                message(self, "Cannot read texture", str(e))
                return
        self.path = path
        self.field.showtext(Path(path).name if path else "Not set")
        self.field.setToolTip(path or self.title.text())
        self.field.setStyleSheet("color:" + (DARK if path else "#A39FB0") + ";background:transparent;")
        self.clear_button.setEnabled(bool(path))
        if emit and self.change:
            self.change(self.role, path)

    def mouseDoubleClickEvent(self, e):
        self.pick()


class ChannelDialog(Panel):
    def __init__(self, parent, values, tiles=True):
        super().__init__(
            parent,
            "Import material" if tiles else "Replace UV maps",
            "All maps share the same scale and rotation. The base retains the outfit’s alpha edges."
            if tiles
            else "Use the original UV layout. White mask areas change, black areas stay as they are.",
            540,
            678,
        )
        self.tiles = tiles
        self.fields = {}
        line = row(space=8)
        line.addWidget(btn("Import set", self.batch, "upload", "accent", 35))
        line.addStretch()
        line.addWidget(btn("Clear all", self.clear_all, kind="quiet", h=34))
        self.root.addLayout(line)
        area = scroll()
        self.root.addWidget(area, 1)
        inner = frame()
        area.setWidget(inner)
        box = col(inner, (0, 0, 8, 0), 8)
        for k in looks.TEXTURE_NAMES if tiles else looks.MAP_NAMES:
            w = MapRow(k, self.set_channel)
            w.assign(values.get(k, ""), False)
            box.addWidget(w)
            self.fields[k] = w
        box.addStretch()
        self.hint = Elide("Double-click a channel to choose its file", 12, MUTED)
        self.root.addWidget(self.hint)
        self.footer("Apply" if tiles else "Apply", save=self.confirm)

    def set_channel(self, k, path):
        if k in ("rmaos", "orm") and path and self.tiles:
            self.fields["orm" if k == "rmaos" else "rmaos"].assign("", False)

    def clear_all(self):
        for w in self.fields.values():
            w.assign("", False)

    def batch(self):
        names = QFileDialog.getOpenFileNames(self, "Choose one or more texture maps", "", IMAGES)[0]
        if names:
            self.load(names)

    def load(self, names):
        try:
            assigned = fabric.classify(names)
            if not self.tiles and "orm" in assigned:
                raise Problem("This panel expects RMAOS. Split ORM in PBR maps first.")
            for p in assigned.values():
                rgba(Path(p))
            for k, p in assigned.items():
                self.fields[k].assign(p, False)
                self.set_channel(k, p)
            self.hint.showtext("Matched " + str(len(assigned)) + " maps. Each can be replaced.")
        except Exception as exc:
            message(self, "Check the material files", str(exc))

    def confirm(self):
        self.mapping = {k: w.path for k, w in self.fields.items() if w.path}
        self.accept()


class MapStudio(Panel):
    def __init__(self, parent, output):
        super().__init__(
            parent,
            "PBR map tools",
            "Use without a mod. Channel maps are linear, with a separate specular channel.",
            668,
            790,
        )
        self.setMinimumSize(550, 556)
        self.busy = False
        self.result = None
        self.pending = queue.Queue()
        self.cancel = threading.Event()
        self.tabs = selector(["Split", "Pack", "Create material"], self.switch)
        self.root.addWidget(self.tabs)
        self.area = scroll()
        self.root.addWidget(self.area, 1)
        inner = frame()
        self.area.setWidget(inner)
        box = col(inner, (1, 0, 10, 0), 11)
        common = row(space=9)
        self.packing = Combo()
        self.packing.addItem("RMAOS   ·   True PBR", "rmaos")
        self.packing.addItem("ORM   ·   glTF", "orm")
        common.addWidget(self.packing, 1)
        self.res = Combo()
        for n in (0, 256, 512, 1024, 2048, 4096, 8192):
            self.res.addItem(size_text(n) if n else "Use input size", n)
        common.addWidget(self.res, 1)
        box.addLayout(common)
        self.desc = Elide("", 12, DARK)
        box.addWidget(self.desc)
        self.source = MapRow("Source map")
        box.addWidget(self.source)
        self.surface = {}
        self.stack = QStackedWidget()
        blank = QWidget()
        empty = col(blank, 0, 9)
        for chan, color, name in [
            ("R", "#C74865", "Roughness"),
            ("G", "#28886F", "Metallic"),
            ("B", "#467CDC", "Occlusion"),
            ("A", "#7357C6", "Specular"),
        ]:
            panel = frame("mapkey", "#F8F7FC", 12)
            line = row(panel, (15, 11, 16, 11), 14)
            line.addWidget(text(chan, 18, color, 700))
            line.addWidget(text(name, 13, INK, 600))
            line.addStretch()
            line.addWidget(text("PNG    /    Grayscale", 12, MUTED))
            empty.addWidget(panel)
        self.legend = empty
        empty.addStretch()
        self.stack.addWidget(blank)
        packpage = QWidget()
        packed = col(packpage, 0, 6)
        self.packed = {}
        self.values = {}
        for k in looks.CHANNELS:
            c = MapRow(k, self.toggle)
            self.packed[k] = c
            packed.addWidget(c)
            l = Slider("Constant")
            l.set(maptools.DEFAULTS[k])
            self.values[k] = l
            packed.addWidget(l)
        packed.addStretch()
        self.stack.addWidget(packpage)
        surfacepage = QWidget()
        tools = col(surfacepage, 0, 9)
        self.preset = Combo()
        for k, values in looks.PRESETS.items():
            self.preset.addItem(values[0], k)
        tools.addWidget(self.preset)
        for k in ("normal", "rmaos", "glow"):
            c = MapRow(k)
            self.surface[k] = c
            tools.addWidget(c)
        self.n = Slider("Normal gain", 0, 200)
        self.n.set(1.0)
        tools.addWidget(self.n)
        self.luminance = Slider("Glow strength", 0, 300)
        self.luminance.set(1.0)
        tools.addWidget(self.luminance)
        opt, self.invert = switch_line("Flip green channel", "Convert OpenGL normals to DirectX", False)
        tools.addLayout(opt)
        tools.addStretch()
        self.stack.addWidget(surfacepage)
        box.addWidget(self.stack)
        line, self.dds = switch_line("Include DDS", "BC7 with full mipmaps and lossless PNGs.", True)
        self.dds_box = frame()
        self.dds_box.setLayout(line)
        box.addWidget(self.dds_box)
        box.addStretch()
        folder = row(space=7)
        self.out = QLineEdit(output)
        self.out.setPlaceholderText("Select a parent folder…")
        folder.addWidget(self.out, 1)
        folder.addWidget(btn("", self.pick_out, "folder", "line", 36, "Choose an output folder"))
        self.root.addLayout(folder)
        self.status = Elide("Results go in a new subfolder.", 12, MUTED)
        self.root.addWidget(self.status)
        self.footer("Process", btn("Open folder", self.open_result, "folder", "quiet", 34), self.start)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(75)
        self.packing.currentIndexChanged.connect(lambda *_: self.switch(self.stack.currentIndex()))
        self.switch(0)

    def toggle(self, k, path):
        self.values[k].setEnabled(not path)

    def switch(self, index):
        self.stack.setCurrentIndex(index)
        self.tabs.setIndex(index)
        istrue = self.packing.currentData() == "rmaos"
        self.res.setVisible(index != 0)
        self.dds_box.setVisible(index != 0)
        self.source.setVisible(index != 1)
        self.source.title.setText("Base color" if index == 2 else "Source map")
        self.desc.showtext(
            "R Roughness   ·   G Metallic   ·   B Occlusion   ·   A Specular"
            if istrue
            else "R Occlusion   ·   G Roughness   ·   B Metallic   ·   A Unused"
        )
        self.packed["specular"].setVisible(istrue)
        self.values["specular"].setVisible(istrue)
        for j, k in enumerate("RGBA"):
            w = self.legend.itemAt(j).widget()
            w.setVisible(istrue or j < 3)
            if j < 3:
                w.layout().itemAt(1).widget().setText(
                    LABELS[maptools.PACKINGS[self.packing.currentData()][j]]
                )
        self.area.verticalScrollBar().setValue(0)

    def pick_out(self):
        p = QFileDialog.getExistingDirectory(self, "Choose texture output folder", self.out.text())
        if p:
            self.out.setText(p)

    def open_result(self):
        if self.result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.result["directory"]))
        else:
            self.status.showtext("Open the output folder when processing finishes.")

    def parameters(self):
        i = self.stack.currentIndex()
        packing = self.packing.currentData()
        params = dict(
            action=["pbr_split", "pbr_pack", "pbr_surface"][i], output=self.out.text(), packing=packing
        )
        if i != 1:
            params["source"] = self.source.path
        if i != 0:
            params.update(resolution=self.res.currentData() or None, dds=self.dds.isChecked())
        if i == 1:
            params.update(
                maps={k: self.packed[k].path for k in maptools.PACKINGS[packing] if self.packed[k].path},
                values={
                    k: self.values[k].value() for k in maptools.PACKINGS[packing] if not self.packed[k].path
                },
            )
        elif i == 2:
            maps = {k: w.path for k, w in self.surface.items() if w.path}
            s = {
                "preset": self.preset.currentData(),
                "invert_y": self.invert.isChecked(),
                "normal_strength": self.n.value(),
            }
            if "glow" in maps:
                s["emission"] = self.luminance.value()
            params.update(maps=maps, style=s)
        return params

    def start(self):
        if self.busy:
            return
        params = self.parameters()
        self.cancel.clear()
        self.busy = True
        self.ok.setEnabled(False)
        self.area.setEnabled(False)
        self.tabs.setEnabled(False)
        self.status.showtext("Preparing channels…")

        def check():
            if self.cancel.is_set():
                raise Cancelled("Canceled")

        def work():
            try:
                self.pending.put(
                    (
                        "done",
                        maptools.process(
                            **params, check=check, log=lambda msg: self.pending.put(("log", msg))
                        ),
                    )
                )
            except Exception as exc:
                self.pending.put(("error", str(exc)))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def poll(self):
        while not self.pending.empty():
            kind, data = self.pending.get()
            if kind == "log":
                self.status.showtext(data)
                continue
            self.busy = False
            self.ok.setEnabled(True)
            self.area.setEnabled(True)
            self.tabs.setEnabled(True)
            if kind == "error":
                self.status.showtext(data)
                if not self.cancel.is_set():
                    message(self, "Failed to process textures", data)
            else:
                self.result = data
                self.status.showtext("Verified   ·   " + data["directory"])

    def reject(self):
        if self.busy:
            self.cancel.set()
            self.status.showtext("Stopping…")
            return
        super().reject()

    def closeEvent(self, e):
        if self.busy:
            self.cancel.set()
            e.ignore()
        else:
            super().closeEvent(e)
