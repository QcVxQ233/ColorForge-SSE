"""ColorForge SSE desktop front end. Qt widgets remain on the GUI thread."""

from pathlib import Path
import sys, os, threading, queue, json, traceback
from dataclasses import replace

if not getattr(sys, "frozen", False):
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here / "deps"), str(here / "qtenv")]
from PySide6.QtCore import Qt, QTimer, QRectF, QUrl
from PySide6.QtGui import QIcon, QPainter, QPen, QColor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QMenu,
    QFileDialog,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QProgressBar,
    QFrame,
)
from studio.project import Project, Config
from studio.bs import autodetect
from studio.files import tool_root, respath, Problem, Cancelled
from studio.build import export
from studio import __version__, looks
from qt_editor import Editor
from qt_materials import MapStudio
from qt_tools import selector
from copy import deepcopy
from qt_stage import Stage, Wardrobe
from qt_dialogs import message, note, edit_title, Settings, Mapping, Items, size_text, ALPHA
from ui_kit import (
    Logo,
    DropFrame,
    DropArt,
    Tick,
    Card,
    MainButton,
    Elide,
    Dot,
    col,
    row,
    text,
    btn,
    rule,
    scroll,
    glyph,
    frame,
    pic,
    qfont,
    style,
    INK,
    MUTED,
    ACCENT,
    LIGHT,
    GREEN,
    DARK,
    CENTER,
    LEFT,
    HAND,
)


class Steps(QWidget):
    def __init__(self):
        super().__init__()
        self.step = 0
        self.setFixedSize(360, 44)

    def paintEvent(self, event):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, s in enumerate(["Import", "Colors", "Export"]):
            x = 9 + i * 132
            active = i == self.step
            done = i < self.step
            circle = QRectF(x, 9, 26, 26)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor(ACCENT if active else LIGHT if done else "#F1F1F6"))
            q.drawEllipse(circle)
            if done:
                q.drawPixmap(x + 5, 14, pic("tick", ACCENT, 16))
            else:
                q.setFont(qfont(13, 600, "Segoe UI"))
                q.setPen(QColor("white" if active else "#9291A0"))
                q.drawText(circle, CENTER, str(i + 1))
            q.setFont(qfont(14, 600 if active else 400))
            q.setPen(QColor(DARK if active else "#656478" if done else "#858495"))
            q.drawText(QRectF(x + 34, 0, 58, 44), LEFT, s)
            if i < 2:
                q.setPen(QPen(QColor("#B9B1F4" if done else "#E4E3EB"), 1.5))
                q.drawLine(x + 88, 22, x + 119, 22)
        q.end()


def file_size(p):
    try:
        if p.is_dir():
            return "Folder"
        n = p.stat().st_size
        return f"{n / 1024**2:.1f} MB" if n >= 1024**2 else f"{max(1, n // 1024)} KB"
    except OSError:
        return "Check the path"


def icon_tile(name, fg=ACCENT, bg=LIGHT, sz=36):
    b = frame("emblem", bg, 11)
    b.setFixedSize(sz, sz)
    lay = col(b)
    lay.addWidget(glyph(name, fg, 19), 0, CENTER)
    return b


def centered(s, px=14, fg=INK, wt=400):
    t = text(s, px, fg, wt)
    t.setAlignment(CENTER)
    return t


def dropdown(b, pairs):
    m = QMenu(b)
    for label, fn in pairs:
        if label is None:
            m.addSeparator()
        else:
            m.addAction(label, fn)
    m.popup(b.mapToGlobal(b.rect().bottomLeft()))
    m.aboutToHide.connect(m.deleteLater)


class QPushField(QFrame):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.setObjectName("field")
        self.setCursor(HAND)
        self.setStyleSheet("QFrame#field:hover {background:#FAF9FE;border-radius:10px;}")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.fn()


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ColorForge   ·   Outfit Color Studio")
        if respath("logo.ico").is_file():
            self.setWindowIcon(QIcon(str(respath("logo.ico"))))
        self.setAcceptDrops(True)
        self.a = None
        self.wardrobe = None
        self.result = None
        self.page = -1
        self.index = 0
        self.busy = False
        self.worker = None
        self.cancel = threading.Event()
        self.events = queue.Queue()
        self.logs = []
        self.exit_after = False
        self.dirty = False
        self.cfg = Config(
            "", [], str(Path.home() / "Documents" / "ColorForge Output"), bodyslide=autodetect()
        )
        screen = self.screen().availableGeometry()
        self.setMinimumSize(min(970, screen.width() - 20), min(638, screen.height() - 46))
        self.resize(min(1236, screen.width() - 44), min(810, screen.height() - 67))
        self.center = QWidget()
        self.setCentralWidget(self.center)
        self.layout_root = col(self.center)
        self.header()
        self.body = row(margin=(26, 22, 26, 26), space=20)
        self.layout_root.addLayout(self.body, 1)
        pane = frame("panel", "#FFFFFF", 22, "#EAE9F1")
        self.pane = pane
        self.holder = col(pane)
        pane.setMinimumWidth(412)
        pane.setMaximumWidth(650)
        pane.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.body.addWidget(pane, 45)
        self.stage = Stage()
        self.stage.picked.connect(self.changed_view)
        self.body.addWidget(self.stage, 55)
        self.panel = None
        self.show_import()
        self.handler = QTimer(self)
        self.handler.timeout.connect(self.poll)
        self.handler.start(55)
        self.move(screen.center() - self.rect().center())

    def header(self):
        top = frame("top", "#FFFFFF")
        top.setFixedHeight(76)
        self.top = top
        bar = row(top, (28, 0, 28, 0), 9)
        left = row(space=9)
        left.addWidget(Logo())
        title = text("ColorForge", 24, INK, 700, False, "Segoe UI")
        left.addWidget(title)
        left.addWidget(text(__version__, 12, ACCENT, 600, False, "Segoe UI"))
        left.addStretch()
        bar.addLayout(left, 1)
        self.steps = Steps()
        bar.addWidget(self.steps)
        right = row(space=7)
        right.addStretch()
        self.gear = btn("", self.settings, "settings", "clean", 39, "Project settings", 20)
        self.map_button = btn(
            "PBR maps", self.map_studio, "layers", "accent", 35, "Split, pack or create PBR maps", 16
        )
        right.addWidget(self.map_button)
        right.addWidget(self.gear)
        right.addWidget(btn("", self.log_dialog, "log", "clean", 39, "Activity log", 20))
        right.addWidget(btn("", self.help, "help", "clean", 39, "User guide", 20))
        bar.addLayout(right, 1)
        self.layout_root.addWidget(top)
        self.layout_root.addWidget(rule())

    def page_layout(self, page):
        if self.panel:
            self.holder.removeWidget(self.panel)
            self.panel.hide()
            self.panel.deleteLater()
        self.page = page
        self.steps.step = page
        self.steps.update()
        self.gear.setEnabled(not self.busy and self.page != 2)
        self.map_button.setEnabled(not self.busy)
        self.panel = QWidget()
        self.holder.addWidget(self.panel)
        self.main = col(self.panel)
        self.set_spacing()
        return self.main

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "main"):
            self.set_spacing()

    def set_spacing(self):
        compact = self.height() < 726
        small = self.width() < 1100
        self.top.setFixedHeight(62 if compact else 76)
        self.body.setContentsMargins(
            16 if small else 26, 14 if compact else 22, 16 if small else 26, 16 if compact else 26
        )
        self.body.setSpacing(14 if small else 20)
        margin = 20 if compact or small else 29
        self.main.setContentsMargins(margin, 17 if compact else 26, margin, 18 if compact else 25)
        self.main.setSpacing(10 if compact else 16)
        if self.page == 1 and not self.busy and getattr(self, "reviewing", None) == self.panel:
            self.list_layout.setSpacing(4 if compact else 7)
            for tile, *_ in self.cards:
                tile.setFixedHeight(42 if compact else 52)
            QTimer.singleShot(0, self.see_focused)
        if self.page == 0 and not self.busy and getattr(self, "welcome", None) == self.panel:
            self.drop.setMinimumHeight(196 if compact else 224)
            self.art.setVisible(not (self.cfg.mod or self.cfg.inputs))
            self.file_hint.setVisible(not compact or not (self.cfg.mod or self.cfg.inputs))
            self.drop_layout.setSpacing(7 if compact else 10)
            for item in self.rows:
                item.setFixedHeight(45 if compact else 56)

    def head(self, title, description, action=None):
        h = row(space=6)
        h.addWidget(text(title, 25, INK, 600))
        h.addStretch()
        if action:
            h.addWidget(action)
        self.main.addLayout(h)
        self.sub = Elide(description, 14, MUTED)
        self.main.addWidget(self.sub)

    def show_import(self):
        main = self.page_layout(0)
        self.stage.setEnabled(True)
        if self.stage.wardrobe:
            self.stage.sample()
            self.stage.fit()
        heading = col(space=5)
        heading.addWidget(text("Import an outfit", 26, INK, 600))
        heading.addWidget(Elide("Customize the mod or import colors from a matching GLB.", 14, MUTED))
        main.addLayout(heading)
        self.drop = DropFrame()
        self.drop.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.drop_layout = col(self.drop, (14, 12, 14, 12), 10)
        box = self.drop_layout
        self.file_hint = centered("Archive or folder   ·   GLB optional", 13, MUTED)
        self.art = DropArt()
        if not self.cfg.mod and not self.cfg.inputs:
            box.addStretch()
            box.addWidget(self.art, 0, CENTER)
            box.addWidget(centered("Drop a complete outfit mod here", 17, INK, 600))
            box.addWidget(self.file_hint)
            box.addSpacing(5)
        else:
            self.art.setParent(self.drop)
            self.art.hide()
            self.file_hint.setText(
                "Start in white. All colors share one BodySlide set."
                if self.cfg.mod and not self.cfg.inputs
                else "You can also drop matching GLB or glTF files here."
            )
            self.files_area = scroll()
            file_group = frame()
            file_stack = col(file_group, (0, 0, 4, 0), 6)
            self.files_area.setWidget(file_group)
            if self.cfg.mod:
                file_stack.addWidget(self.file_row(self.cfg.mod, True))
            for s in self.cfg.inputs:
                file_stack.addWidget(self.file_row(s))
            file_stack.addStretch()
            box.addWidget(self.files_area, 1)
            box.addWidget(self.file_hint)
        buttons = row(space=10)
        buttons.addStretch()
        mod = btn(
            "Change mod" if self.cfg.mod else "Choose mod",
            None,
            "zip",
            "main" if not self.cfg.mod else "line",
            40,
        )
        mod.clicked.connect(
            lambda: dropdown(
                mod,
                [
                    ("Archive or plugin file", self.pick_mod),
                    ("Installed mod folder", lambda: self.pick_mod(True)),
                ],
            )
        )
        self.mod_button = mod
        buttons.addWidget(mod)
        buttons.addWidget(
            btn("Add GLB", self.pick_glb, "plus", "line" if not self.cfg.mod else "accent", 40)
        )
        buttons.addStretch()
        box.addLayout(buttons)
        if not self.cfg.inputs and not self.cfg.mod:
            box.addStretch()
        main.addWidget(self.drop, 1)
        details = col(space=0)
        self.rows = []

        def field(name, sym, tint, bg, value, fn, tooltip):
            item = QPushField(fn)
            item.setToolTip(tooltip)
            ln = row(item, (2, 0, 0, 0), 11)
            ln.addWidget(icon_tile(sym, tint, bg, 32))
            ln.addWidget(text(name, 14, INK, 500))
            val = Elide(value, 13, MUTED, 400, True)
            val.right = True
            ln.addWidget(val, 1)
            ln.addWidget(glyph("right", "#9795A7", 16))
            self.rows.append(item)
            if len(self.rows) > 1:
                details.addWidget(rule())
            details.addWidget(item)

        c = self.cfg
        field(
            "Output folder",
            "folder",
            "#8160DC",
            "#F2EEFF",
            Path(c.output).name or c.output,
            self.pick_out,
            c.output,
        )
        field(
            "Textures",
            "image",
            "#347FA8",
            "#EAF6FB",
            size_text(c.resolution) + "   ·   " + ALPHA[c.alpha] + ("   ·   SAM" if c.sam else ""),
            self.settings,
            "Set resolution, transparency and SAM options",
        )
        bs_summary = (
            "Use bundled meshes"
            if c.no_build
            else (Path(c.preset).stem if c.preset else ("Ready" if c.bodyslide else "Auto"))
        )
        field(
            "BodySlide",
            "layers",
            "#2C8B79",
            "#E5F7F2",
            "One set   ·   " + bs_summary,
            lambda: self.settings(1),
            c.bodyslide or "Select the BodySlide executable and body preset",
        )
        main.addLayout(details)
        self.primary = MainButton(
            "Customize" if self.cfg.mod and not self.cfg.inputs else "Analyze", self.scan
        )
        main.addWidget(self.primary)
        self.welcome = self.panel
        self.set_spacing()
        if self.cfg.mod or self.cfg.inputs:
            self.art.hide()

    def file_row(self, s, is_mod=False):
        p = Path(s)
        w = frame("file", "#FFFFFF", 11, "#EAE7F6")
        w.setFixedHeight(54)
        l = row(w, (10, 3, 7, 3), 10)
        l.addWidget(
            icon_tile(
                "folder" if p.is_dir() else "zip" if is_mod else "box",
                "#BA6345" if is_mod else ACCENT,
                "#FFF0EB" if is_mod else LIGHT,
                34,
            )
        )
        fields = col(space=0)
        title = Elide(p.name, 13, INK, 600, True)
        title.setToolTip(s)
        fields.addWidget(title)
        fields.addWidget(
            Elide(("Original mod" if is_mod else "Color source") + "    ·    " + file_size(p), 12, MUTED)
        )
        l.addLayout(fields, 1)

        def remove():
            if is_mod:
                self.cfg.mod = ""
            else:
                self.cfg.inputs.remove(s)
            self.show_import()

        l.addWidget(btn("", remove, "close", "clean", 30, "Remove file", 16))
        return w

    def pick_mod(self, folder=False):
        s = (
            QFileDialog.getExistingDirectory(self, "Choose an outfit mod folder")
            if folder
            else QFileDialog.getOpenFileName(
                self, "Choose a complete mod", "", "Skyrim Mod (*.zip *.7z *.rar *.esp *.esm *.esl)"
            )[0]
        )
        if s:
            self.cfg.mod = str(Path(s))
            self.show_import()

    def pick_glb(self):
        files = QFileDialog.getOpenFileNames(
            self, "Add matching color files", "", "glTF 2.0 (*.glb *.gltf)"
        )[0]
        if files:
            self.receive(files)

    def pick_out(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an output folder", self.cfg.output)
        if path:
            self.cfg.output = str(Path(path))
            self.show_import()

    def receive(self, files):
        mods = []
        glbs = []
        other = False
        for s in files:
            p = Path(s)
            ext = p.suffix.lower()
            if p.is_dir():
                kinds = {x.suffix.lower() for x in p.iterdir()}
                if kinds & {".glb", ".gltf"} and not kinds & {".esp", ".esl", ".esm"}:
                    glbs.extend(
                        sorted(str(t) for t in p.iterdir() if t.suffix.lower() in (".glb", ".gltf"))
                    )
                else:
                    mods.append(str(p))
            elif ext in (".glb", ".gltf"):
                glbs.append(str(p))
            elif ext in (".zip", ".rar", ".7z", ".esp", ".esm", ".esl"):
                mods.append(str(p))
            elif ext == ".xml":
                self.cfg.preset = str(p)
                other = True
        if mods:
            self.cfg.mod = mods[0]
        if len(mods) > 1:
            message(
                self,
                "Using the first mod",
                "Choose one complete mod at a time. You can add several matching GLB files for more colors.",
            )
        self.cfg.inputs = list({os.path.normcase(x): x for x in self.cfg.inputs + glbs}.values())
        if not (glbs or mods or other):
            message(
                self,
                "No supported files",
                "Drop an outfit mod, a GLB, a glTF file or a BodySlide preset XML here.",
            )
            return
        self.show_import()

    def dragEnterEvent(self, e):
        if self.page == 0 and not self.busy and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()
            self.drop.hover = True
            self.drop.update()

    def dragLeaveEvent(self, e):
        if self.page == 0 and not self.busy:
            self.drop.hover = False
            self.drop.update()
        e.accept()

    def dropEvent(self, e):
        if self.page != 0 or self.busy:
            return
        self.drop.hover = False
        self.drop.update()
        self.receive([s.toLocalFile() for s in e.mimeData().urls() if s.isLocalFile()])
        e.acceptProposedAction()

    def map_studio(self):
        if self.busy:
            return
        dialog = MapStudio(self, self.cfg.output)
        dialog.exec()
        dialog.deleteLater()

    def settings(self, start=0):
        if self.busy or self.page == 2:
            return
        d = Settings(self, self.cfg, start, self.page == 1)
        if d.exec():
            changed_mode = self.cfg.pbr_mode != d.new.pbr_mode
            self.cfg = d.new
            if self.page == 0:
                self.show_import()
            else:
                self.a.cfg = self.cfg
                if changed_mode:
                    self.wardrobe.reset()
                    self.stage.live(self.wardrobe, self.index, self.stage.flip)
                    self.dirty = True
                self.update_counts()
        d.deleteLater()

    def changed_view(self, i):
        if self.page == 1 and not self.busy:
            self.focus_row(i, False)
        elif self.page == 2:
            self.index = self.stage.indices[i]

    def show_review(self):
        a = self.a
        self.index = max(0, min(self.index, len(a.variants) - 1))
        main = self.page_layout(1)
        self.stage.setEnabled(True)
        head = col(space=4)
        first = row(space=8)
        first.addWidget(btn("", self.back, "back", "clean", 33, "Back to import", 21))
        first.addWidget(text("Colors", 24, INK, 600))
        first.addStretch()
        choose = btn("Select", None, "tick", "quiet", 34)
        choose.clicked.connect(
            lambda: dropdown(
                choose,
                [
                    ("New and review only", lambda: self.choose_set("new")),
                    ("All available colors", lambda: self.choose_set("all")),
                    ("Clear selection", lambda: self.choose_set("none")),
                ],
            )
        )
        self.new_button = btn("New", self.new_design, "plus", "accent", 34, "Start a white design", 15)
        first.addWidget(self.new_button)
        first.addWidget(choose)
        more = btn("", None, "dots", "clean", 33, "Save or load mappings", 20)
        more.clicked.connect(
            lambda: dropdown(
                more,
                [
                    ("Duplicate this color", self.clone_design),
                    ("Start from the original mod", lambda: self.new_design(original=True)),
                    ("Delete this custom design", self.remove_design),
                    (None, None),
                    ("Save colors and mappings…", self.save_profile),
                    ("Save project with imported files…", self.portable_profile),
                    ("Load mappings or an AI recipe…", self.load_profile),
                    (None, None),
                    ("Export options…", self.settings),
                ],
            )
        )
        first.addWidget(more)
        head.addLayout(first)
        self.counts = Elide("", 14, MUTED)
        head.addWidget(self.counts)
        main.addLayout(head)
        self.cardlist = scroll()
        main.addWidget(self.cardlist, 1)
        holder = frame()
        self.cardlist.setWidget(holder)
        contents = col(holder, (0, 1, 5, 1), 7)
        self.list_layout = contents
        self.cards = []
        for i, v in enumerate(a.variants):
            st = a.status[v.uid]
            state = st["state"]
            tile = Card()
            tile.setFixedHeight(52)
            tile.pressed.connect(lambda i=i: self.focus_row(i))
            ln = row(tile, (13, 4, 10, 4), 11)
            ck = Tick(a.chosen[v.uid])
            ck.setEnabled(state != "No match")
            ck.setAccessibleName("Export " + a.labels[v.uid])
            ck.toggled.connect(lambda checked, u=v.uid: self.toggle(u, checked))
            ln.addWidget(ck)
            dot = Dot(self.wardrobe.swatches[i], False, None, 29)
            ln.addWidget(dot)
            n = Elide(a.labels[v.uid], 15, INK, 600)
            n.setToolTip(v.origin + "  /  " + v.key)
            ln.addWidget(n, 1)
            fg, bg, lab = (
                (DARK, LIGHT, "Custom")
                if v.design is not None
                else ("#23826C", "#E5F6EE", "New")
                if state == "New"
                else ("#A05B18", "#FFF0D9", state)
                if state in ("Possible match", "Review", "No match")
                else ("#777887", "#EDEDF3", state)
            )
            state_label = centered(lab, 12, fg, 500)
            state_label.setFixedHeight(24)
            state_label.setStyleSheet(
                "color:" + fg + ";background:" + bg + ";border-radius:7px;padding:0 9px;"
            )
            state_label.setToolTip(f"Matched {st['matched']} / {st['total']} shapes  ·  " + v.origin)
            ln.addWidget(state_label)
            rename = btn(
                "", lambda i=i: self.rename(i), "pen", "clean", 30, "Edit the in-game color name", 15
            )
            ln.addWidget(rename)
            contents.addWidget(tile)
            self.cards.append((tile, ck, n, dot))
        contents.addStretch()
        if len(self.cards) > 9:
            self.search = QLineEdit()
            self.search.setPlaceholderText("Search by color or status…")
            self.search.setClearButtonEnabled(True)

            def filter_cards(value):
                key = value.strip().casefold()
                for (tile, ck, n, dot), v in zip(self.cards, a.variants):
                    tile.setVisible(
                        key
                        in (a.labels[v.uid] + " " + a.status[v.uid]["state"] + " " + v.origin).casefold()
                    )

            self.search.textChanged.connect(filter_cards)
            main.insertWidget(1, self.search)
        bottom = col(space=10)
        strip = row(space=9)
        self.material_button = btn(
            "Materials", self.mapping, "layers", "line", 38, "Check material assignments and textures"
        )
        strip.addWidget(self.material_button, 1)
        self.duplicate = btn(
            "Duplicate", self.clone_design, "copy", "line", 38, "Create an editable copy of this color"
        )
        strip.addWidget(self.duplicate, 1)
        self.items_button = btn(
            "Parts", self.item_dialog, "shirt", "line", 38, "Select which outfit parts to include"
        )
        strip.addWidget(self.items_button, 1)
        bottom.addLayout(strip)
        self.detail = Elide("", 12, MUTED)
        bottom.addWidget(self.detail)
        choices = col(space=6)
        self.plugin_choice = selector(["Separate patch", "Merge into a copy"], self.set_plugin_mode)
        self.plugin_choice.buttons[0].setToolTip(
            "Export a separate ESP and load it after the original plugin."
        )
        choices.addWidget(self.plugin_choice)
        self.plugin_note = Elide("", 12, MUTED)
        choices.addWidget(self.plugin_note)
        bottom.addLayout(choices)
        self.primary = MainButton("Build and verify", self.build, "export")
        bottom.addWidget(self.primary)
        main.addLayout(bottom)
        self.reviewing = self.panel
        self.set_spacing()
        self.update_counts()
        self.stage.live(self.wardrobe, self.index, self.stage.flip)
        self.focus_row(self.index, False)
        QTimer.singleShot(0, self.see_focused)

    def see_focused(self):
        if self.page == 1 and not self.busy and self.index < len(self.cards):
            self.cardlist.ensureWidgetVisible(self.cards[self.index][0], 0, 6)

    def focus_row(self, i, sync=True):
        self.index = i
        if self.cards[i][0].isHidden() and len(self.cards) > 9:
            self.search.clear()
        if sync and (self.stage.current != i or self.stage.original):
            self.stage.select(i)
        for j, (tile, ck, n, dot) in enumerate(self.cards):
            if tile.on != (j == i):
                tile.on = j == i
                tile.update()
        self.see_focused()
        self.detail_text()

    def detail_text(self):
        v = self.a.variants[self.index]
        st = self.a.status[v.uid]
        is_diy = v.design is not None
        self.material_button.setText(" Edit design" if is_diy else " Materials")
        self.material_button.setToolTip(
            "Edit colors, metals, textures and patterns" if is_diy else "Check GLB meshes and materials"
        )
        self.material_button.setIcon(
            QIcon(pic("palette" if is_diy else "layers", DARK if is_diy else INK, 17))
        )
        active = [uid for f in self.a.families if f.id not in self.a.exclude for uid in f.slots]
        review = len(set(active) & set(st["review"]))
        matched = sum(self.a.choice(v, uid).accepted for uid in active)
        s = f"Matched {matched} / {len(active)} shapes"
        if review:
            s += f"    ·    Review {review} more"
            if self.cfg.partial:
                s += ", keeping original textures for unmatched shapes"
        else:
            s += "    ·    Select a color to preview it. Check it to export."
        if is_diy and not review:
            s = f"Custom  ·  {len(active)} meshes  ·  " + (
                "Convert to True PBR" if self.cfg.pbr_mode == "convert" else "Original shaders"
            )
        self.detail.showtext(s)
        self.detail.setStyleSheet("color:" + ("#A05B18" if review else MUTED) + ";background:transparent;")
        if self.wardrobe.omitted:
            self.detail.setToolTip(
                s + "\nHidden alternatives in the same slot  " + ", ".join(self.wardrobe.omitted)
            )

    def set_plugin_mode(self, index):
        self.cfg.plugin_mode = "merge" if index else "patch"
        self.update_counts()

    def update_plugin_choice(self, active):
        a = self.a
        info = a.merge_info
        enabled = info["available"]
        if not enabled:
            self.cfg.plugin_mode = "patch"
        merged = active and self.cfg.plugin_mode == "merge"
        self.plugin_choice.setIndex(int(merged))
        self.plugin_choice.setEnabled(active)
        self.plugin_choice.buttons[1].setEnabled(active and enabled)
        tooltip = (
            f"Write a copy of {a.src.name} with the original records and masters. The copy stays in the output folder and uses the same plugin slot."
            if enabled
            else info["reason"]
        )
        self.plugin_choice.buttons[1].setToolTip(tooltip)
        if not active:
            caption = "BodySlide only. No colors selected, no plugin."
        elif not enabled:
            caption = "Merge unavailable · " + info["reason"]
        elif merged:
            free = f"{info['remaining']:,} free IDs" if a.src.light else "Keep original IDs"
            caption = f"Same slot  ·  {free}  ·  {a.src.name}"
        else:
            caption = "New ESP  ·  ESL flag set automatically when eligible"
        self.plugin_note.showtext(caption)
        self.plugin_note.setToolTip(caption + "\n" + tooltip)
        self.plugin_note.setStyleSheet(
            "background:transparent;color:"
            + (DARK if merged else "#A05B18" if active and not enabled else MUTED)
            + ";"
        )
        return merged

    def update_counts(self):
        a = self.a
        n = sum(a.chosen.values())
        total = len(a.variants)
        nf = len(a.families) - len(a.exclude)
        self.counts.showtext(f"{n} of {total} selected   ·   Parts: {nf}   ·   1 shared BS set")
        merged = self.update_plugin_choice(bool(n))
        self.primary.label = (
            "Build and verify merged copy"
            if merged
            else "Build and verify"
            if n
            else "Export shared BS only"
        )
        self.primary.setAccessibleName(self.primary.label)
        self.primary.update()
        self.detail_text()

    def choose_set(self, mode):
        for i, v in enumerate(self.a.variants):
            state = self.a.status[v.uid]["state"]
            value = (
                mode == "all"
                and state != "No match"
                or mode == "new"
                and state in ("New", "Review", "Custom")
            )
            ck = self.cards[i][1]
            ck.blockSignals(True)
            ck.setChecked(value)
            ck.blockSignals(False)
            self.a.chosen[v.uid] = value
        self.dirty = True
        self.update_counts()

    def toggle(self, u, checked):
        self.a.chosen[u] = checked
        self.dirty = True
        self.update_counts()

    def rename(self, i):
        self.focus_row(i)
        uid = self.a.variants[i].uid
        cur = self.a.labels[uid]
        value = edit_title(self, cur)
        if value != cur:
            self.dirty = True
            self.a.labels[uid] = value
            if self.a.variants[i].design is not None:
                self.a.variants[i].key = self.a.variants[i].name = value
            self.cards[i][2].showtext(value)
            self.cards[i][1].setAccessibleName("Export " + value)
            self.stage.names[i] = value
            self.stage.update()

    def item_dialog(self):
        d = Items(self, self.a)
        if d.exec() and self.a.exclude != d.excluded:
            excluded = d.excluded
            self.edit_review(lambda: setattr(self.a, "exclude", excluded), True)
        d.deleteLater()

    def unique_label(self, stem):
        stem = stem[:90]
        if stem not in self.a.labels.values():
            return stem
        n = 2
        while stem + " " + str(n) in self.a.labels.values():
            n += 1
        return stem + " " + str(n)

    def new_design(self, original=False):
        if self.busy or self.page != 1:
            return
        a = self.a
        v = looks.add(
            a,
            {
                "name": self.unique_label("Original" if original else "White"),
                "default": {} if original else {"color": "#FFFFFF"},
            },
        )
        self.design(v, True)

    def clone_design(self):
        if self.busy or self.page != 1:
            return
        old = self.a.variants[self.index]
        spec = deepcopy(old.design) if old.design is not None else {"base": old.uid}
        v = looks.add(self.a, {"name": self.unique_label(self.a.labels[old.uid] + " copy"), **spec})
        self.design(v, True)

    def remove_design(self):
        v = self.a.variants[self.index]
        if v.design is None:
            message(self, "Keep the GLB design", "Uncheck this color to leave it out of the export.")
            return
        if len(self.a.variants) == 1:
            message(self, "Keep at least one design", "Create another design first or edit this one.")
            return
        if message(
            self,
            "Delete custom design",
            "Remove “"
            + self.a.labels[v.uid]
            + "” and all its color settings? The source files will stay intact.",
            "Delete design",
        ):
            looks.remove(self.a, v)
            self.dirty = True
            self.wardrobe.reset()
            self.show_review()

    def edit_current(self):
        if self.busy or self.page != 1 or not self.a:
            return
        v = self.a.variants[self.index]
        if v.design is not None:
            self.design(v)

    def design(self, v, added=False):
        applied = False
        try:
            d = Editor(self, self.a, v, self.wardrobe)
            self.editor = d
            applied = bool(d.exec())
            d.deleteLater()
        finally:
            self.editor = None
            if added and not applied:
                looks.remove(self.a, v)
        if applied:
            self.dirty = True
            self.index = self.a.variants.index(v)
            self.a.chosen[v.uid] = True
            self.wardrobe.reset()
            self.show_review()

    def mapping(self, variant=None):
        v = variant or self.a.variants[self.index]
        if v.design is not None:
            self.design(v)
            return
        d = Mapping(self, self.a, v)
        if d.exec() and self.a.matches[v.uid] != d.local:
            local = d.local

            def apply():
                self.a.matches[v.uid] = local
                self.a.evaluate(False)
                if self.a.status[v.uid]["state"] == "No match":
                    self.a.chosen[v.uid] = False

            self.edit_review(apply)
        d.deleteLater()

    def edit_review(self, change, reproject=False, saved=False):
        a = self.a

        def job():
            old = (
                dict(a.matches),
                a.exclude.copy(),
                dict(a.status),
                dict(a.labels),
                dict(a.chosen),
                list(a.variants),
                a.cfg.pbr_mode,
            )
            a.matches = {u: dict(v) for u, v in a.matches.items()}
            try:
                change()
                if len(a.exclude) >= len(a.families):
                    raise Problem("Keep at least one outfit part.")
                for v in a.variants:
                    if a.status[v.uid]["state"] == "No match":
                        a.chosen[v.uid] = False
                if reproject or old[1] != a.exclude:
                    return Wardrobe(a), saved
                a.log("Update color preview")
                self.wardrobe.reset()
                return self.wardrobe, saved
            except Exception:
                a.matches, a.exclude, a.status, a.labels, a.chosen, a.variants, a.cfg.pbr_mode = old
                raise

        self.start("edit", job)

    def save_profile(self):
        s = QFileDialog.getSaveFileName(
            self, "Save colors and material mappings", self.a.tag + "_Mapping.json", "JSON (*.json)"
        )[0]
        if s:
            try:
                looks.save_profile(self.a, s)
            except (Problem, OSError, ValueError, TypeError) as exc:
                message(self, "Cannot save mappings", str(exc))
                return
            self.dirty = False
            self.detail.showtext("Mappings saved to " + s)

    def portable_profile(self):
        path = QFileDialog.getExistingDirectory(
            self, "Save the project in a new subfolder", self.cfg.output
        )
        if not path:
            return

        def job():
            return looks.archive_profile(self.a, path)

        self.start("save", job)

    def load_profile(self):
        s = QFileDialog.getOpenFileName(self, "Load mappings or an AI recipe", "", "JSON (*.json)")[0]
        if s:
            try:
                profile = json.loads(Path(s).read_text(encoding="utf-8-sig"))
            except Exception as exc:
                message(self, "Cannot load mappings", str(exc))
                return
            if isinstance(profile, dict) and "looks" in profile:
                self.edit_review(lambda: looks.recipe(self.a, profile, Path(s).parent))
            else:
                self.edit_review(lambda: self.a.apply_profile(profile, Path(s).parent), saved=True)

    def build(self):
        if self.busy:
            return
        a = self.a
        if any(a.chosen.values()) and any(
            a.chosen[v.uid] and a.status[v.uid]["state"] in ("In mod", "Possible match", "Duplicate")
            for v in a.variants
        ):
            if not message(
                self,
                "Export duplicates?",
                "Some selected colors may already exist in the mod or match another input. Continuing creates another set of items for these colors.",
                "Build anyway",
            ):
                return
        if not any(a.chosen.values()) and not message(
            self,
            "Export shared BS only",
            "No colors are checked. Continue to export shared BodySlide data without adding items?",
            "Continue",
        ):
            return
        if not a.cfg.partial:
            active = {u for f in a.families if f.id not in a.exclude for u in f.slots}
            for i, v in enumerate(a.variants):
                review = active & set(a.status[v.uid]["review"])
                if a.chosen[v.uid] and review:
                    self.focus_row(i)
                    if message(
                        self,
                        "Review materials",
                        f"“{a.labels[v.uid]}” has {len(review)} unconfirmed shapes. Assign their materials or enable original textures for unmatched shapes in Advanced settings.",
                        "Materials",
                    ):
                        self.mapping(looks.parent_of(a, v) if v.design is not None else v)
                    return
        self.start("build", lambda: export(a))

    def show_done(self):
        main = self.page_layout(2)
        self.stage.setEnabled(True)
        info = json.loads((self.result / "BuildReport.json").read_text(encoding="utf-8"))
        st = info["stats"]
        new = next((i for i, v in enumerate(self.a.variants) if self.a.chosen[v.uid]), 0)
        if not self.a.chosen[self.a.variants[self.index].uid]:
            self.index = new
        exported = {r["variant"] for r in info["items"]}
        indices = [i for i, v in enumerate(self.a.variants) if v.uid in exported]
        self.stage.live(self.wardrobe, self.index, self.stage.flip, indices if indices else None)
        if not indices:
            self.stage.compare()
        header = row(space=12)
        header.addWidget(icon_tile("done", GREEN, "#E5F7F1", 42))
        title = col(space=3)
        title.addWidget(text("Export complete", 24, INK, 600))
        title.addWidget(Elide("Package verified. MO2 and the game are unchanged.", 13, MUTED))
        header.addLayout(title, 1)
        main.addLayout(header)
        metrics = frame("metrics", "#F7F6FD", 14)
        lines = row(metrics, (8, 10, 8, 12), 7)
        for k, t in (
            ("colors", "New colors"),
            ("items", "New items"),
            ("sharedBS", "BS projects"),
            ("dds", "DDS files"),
        ):
            stack = col(space=2)
            num = text(str(st[k]), 23, DARK, 600, False, "Segoe UI")
            num.setAlignment(CENTER)
            stack.addWidget(num)
            stack.addWidget(centered(t, 12, MUTED))
            lines.addLayout(stack, 1)
        main.addWidget(metrics)
        area = scroll()
        box = frame()
        doc = col(box, (0, 0, 5, 0), 9)
        area.setWidget(box)
        main.addWidget(area, 1)
        merged = info.get("merged", False)
        prefix = "Merged copy" if merged else "Separate patch" if info["plugin"] else "Project package"
        doc.addWidget(text(prefix + "   ·   " + (info["patchFormat"] or "Shared BS only"), 16, INK, 600))
        doc.addWidget(Elide(info["install"], 13, DARK, 500, True))
        doc.addWidget(
            text(
                (
                    f"Keep the mod and its dependencies. Place the merged package after the mod in MO2’s left pane. Keep {info['plugin']} in its original load position. "
                    f"Added {info['merge']['addedRecords']} records. Original records verified byte for byte. Disable any separate patch for these colors."
                )
                if merged
                else "Keep "
                + info["required"]
                + " and its dependencies. Original FormIDs are unchanged. "
                + ("Load the new plugin after the original." if info["plugin"] else "No plugin was added."),
                13,
                MUTED,
                400,
                True,
            )
        )
        doc.addSpacing(5)
        doc.addWidget(text("Batch build once in BodySlide", 16, INK, 600))
        grouprow = row(space=5)
        grouprow.addWidget(Elide(info["group"], 13, DARK), 1)
        copy = btn("", None, "copy", "accent", 29, "Copy group name", 15)

        def copy_group():
            QApplication.clipboard().setText(info["group"])
            copy.setIcon(QIcon(pic("tick", DARK, 15)))

        copy.clicked.connect(copy_group)
        grouprow.addWidget(copy)
        doc.addLayout(grouprow)
        doc.addWidget(
            text(
                "The main ZIP includes the projects. Leave the backup uninstalled. Launch BodySlide through MO2, filter by the group above and choose your preset.",
                13,
                MUTED,
                400,
                True,
            )
        )
        physics = st.get("physics", {})
        if physics.get("packed") or physics.get("external"):
            count = len(physics["packed"])
            missing = len(physics["external"])
            msg = f"SMP · {count} XML files verified. Keep the original meshes, textures and FSMP installed."
            if missing:
                msg += f" {missing} references are not bundled. See Warnings for required files."
            doc.addWidget(text(msg, 13, "#AF4D13" if missing else MUTED, 500, True))
        if info["warnings"]:
            doc.addWidget(
                btn(
                    "Warnings  ·  " + str(len(info["warnings"])),
                    lambda: note(self, "Build notes", "\n\n".join(info["warnings"])),
                    "log",
                    "line",
                    36,
                )
            )
        doc.addStretch()
        actions = row(space=8)
        actions.addWidget(btn("New project", lambda: self.back(True), kind="line"), 1)
        actions.addWidget(btn("Back to colors", self.show_review, kind="line"), 1)
        if st.get("previews"):
            actions.addWidget(
                btn("Previews", lambda: self.open_file(self.result / st["previews"][0]), "image", "accent"),
                1,
            )
        main.addLayout(actions)
        self.primary = MainButton("Open output folder", lambda: self.open_file(self.result), "folder")
        main.addWidget(self.primary)

    def open_file(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            message(self, "Cannot open file", str(path))

    def log_dialog(self):
        note(self, "Activity log", "\n".join(self.logs + ([] if not self.a else self.a.warnings)), True)

    def help(self):
        p = tool_root() / "User Guide.txt"
        note(
            self,
            "User guide    ·    ColorForge " + __version__,
            p.read_text(encoding="utf-8-sig")
            if p.is_file()
            else "Choose an outfit mod, customize it or add a matching GLB, then review and build your package.",
        )

    def release(self):
        if self.wardrobe:
            self.wardrobe.release()
            self.wardrobe = None
        if self.a:
            self.a.close()
            self.a = None

    def back(self, new=False):
        if self.busy:
            return
        if self.dirty and not message(
            self,
            "Back to import",
            "You have unsaved changes. Going back requires a new scan.",
            "Back to import",
        ):
            return
        self.release()
        self.dirty = False
        self.index = 0
        if new:
            self.cfg = replace(self.cfg, mod="", inputs=[], prefix="", plugin="")
            self.logs = []
        self.show_import()

    def scan(self):
        if self.busy:
            return
        if not self.cfg.mod or not self.cfg.output:
            message(
                self,
                "Missing input",
                "Choose a complete outfit mod and an output folder. A GLB is optional.",
            )
            return
        cfg = replace(self.cfg, inputs=list(self.cfg.inputs), plugin_mode="patch")
        self.logs = []

        def job():
            a = Project(cfg, lambda x: self.events.put(("log", x)), self.ensure)
            try:
                a.analyze()
                return a, Wardrobe(a)
            except Exception:
                a.close()
                raise

        self.start("scan", job)

    def ensure(self):
        if self.cancel.is_set():
            raise Cancelled("Stopped. The original files are unchanged.")

    def stop(self):
        self.cancel.set()
        self.stop_btn.setEnabled(False)
        self.busy_label.showtext("Stopping after the current step…")

    def start(self, action, job):
        if self.busy:
            return
        self.busy = True
        self.cancel.clear()
        self.stage.setEnabled(False)
        main = self.page_layout(self.page)
        title = {
            "scan": "Analyzing outfit",
            "edit": "Updating preview",
            "build": "Building and verifying",
            "save": "Saving project and textures",
        }[action]
        main.addSpacing(4)
        main.addWidget(icon_tile("box" if action != "build" else "export", ACCENT, LIGHT, 44))
        main.addWidget(text(title, 24, INK, 600))
        self.busy_label = Elide("Preparing…", 14, DARK)
        main.addWidget(self.busy_label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(
            "QProgressBar{background:#EEECF6;border-radius:3px;border:none;} QProgressBar::chunk{background:#7661DF;border-radius:3px;}"
        )
        main.addWidget(self.bar)
        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        self.logbox.setMaximumBlockCount(260)
        self.logbox.setFont(qfont(13))
        main.addWidget(self.logbox, 1)
        foot = row(space=8)
        foot.addWidget(glyph("shield", GREEN, 17))
        foot.addWidget(Elide("Processed locally. Source files stay intact.", 13, MUTED), 1)
        self.stop_btn = btn("Stop", self.stop, kind="line")
        foot.addWidget(self.stop_btn)
        main.addLayout(foot)

        def run():
            try:
                self.events.put((action, job()))
            except Exception as e:
                self.events.put(("error", (e, traceback.format_exc())))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def poll(self):
        if not self.busy:
            return
        for _ in range(120):
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                return
            if kind == "log":
                self.logs.append(str(data))
                self.logbox.appendPlainText(str(data))
                if not self.cancel.is_set():
                    self.busy_label.showtext(str(data))
                continue
            self.busy = False
            self.cancel.clear()
            self.stage.setEnabled(True)
            if kind == "scan":
                self.release()
                self.a, self.wardrobe = data
                self.cfg = self.a.cfg
                self.dirty = False
                self.index = next((i for i, v in enumerate(self.a.variants) if self.a.chosen[v.uid]), 0)
                self.stage.fit()
                self.show_review()
                if not self.cfg.inputs and not self.exit_after:
                    QTimer.singleShot(0, self.edit_current)
            elif kind == "edit":
                wd, saved = data
                if self.wardrobe is not wd:
                    self.wardrobe.release()
                    self.wardrobe = wd
                    self.stage.fit()
                self.dirty = not saved
                self.show_review()
            elif kind == "save":
                self.dirty = False
                self.show_review()
                self.detail.showtext("Project saved to " + str(data))
                if not self.exit_after:
                    self.open_file(data)
            elif kind == "build":
                self.result = data
                self.dirty = False
                self.show_done()
            elif kind == "error":
                exc, stack = data
                if not isinstance(exc, (Cancelled, Problem)):
                    self.logs.append(stack)
                else:
                    self.logs.append(str(exc))
                if self.page == 0:
                    self.show_import()
                else:
                    self.show_review()
                if not self.exit_after and not isinstance(exc, Cancelled):
                    message(
                        self, "Could not finish", str(exc)[:1800] or "See the activity log for details."
                    )
            if self.exit_after:
                self.close()
            return

    def closeEvent(self, e):
        if self.busy:
            self.exit_after = True
            self.stop()
            e.ignore()
            return
        if (
            self.dirty
            and not self.exit_after
            and not message(
                self, "Close project", "You have unsaved changes. Close this window?", "Close window"
            )
        ):
            e.ignore()
            return
        self.release()
        self.handler.stop()
        e.accept()


def self_check():
    """Run the actual desktop widget tree with an offscreen Qt platform."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    q = QApplication(["ColorForge"])
    style(q)
    win = App()
    win.resize(1236, 810)
    win.show()
    q.processEvents()
    has_photo = win.stage.photo is not None and not win.stage.photo.isNull()
    snap = win.grab()
    if not has_photo or snap.isNull() or win.page != 0 or win.windowIcon().isNull():
        raise RuntimeError("Could not load interface resources")
    win.stage.select(1, False)
    win.stage.theme()
    q.processEvents()
    if win.stage.photo.isNull() or snap.toImage() == win.grab().toImage():
        raise RuntimeError("Could not switch sample colors")
    win.close()
    q.processEvents()
    return True


def main():
    if sys.argv[1:] == ["--check-ui"]:
        self_check()
        return
    q = QApplication(sys.argv)
    q.setApplicationName("ColorForge")
    style(q)
    win = App()

    def error(typ, val, tb):
        win.logs.append("".join(traceback.format_exception(typ, val, tb)))
        message(win, "Interface error", str(val) or "See the activity log for details.")

    sys.excepthook = error
    provided = [s for s in sys.argv[1:] if Path(s).exists()]
    if provided:
        win.receive(provided)
    win.show()
    q.exec()


if __name__ == "__main__":
    main()
