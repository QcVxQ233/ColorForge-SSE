"""Secondary editing surfaces for the desktop application."""

from pathlib import Path
from dataclasses import replace
from PIL import Image, ImageDraw
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QDialog,
    QComboBox,
    QLineEdit,
    QFileDialog,
    QPlainTextEdit,
    QTabWidget,
    QPushButton,
    QLabel,
    QApplication,
)
from studio.match import Choice
from studio.files import key
from ui_kit import (
    row,
    col,
    text,
    frame,
    btn,
    rule,
    scroll,
    Elide,
    Card,
    Tick,
    Toggle,
    glyph,
    pic,
    pp,
    modal,
    CENTER,
    HAND,
    INK,
    MUTED,
    GREEN,
    ACCENT,
    DARK,
)

ALPHA = {"original": "Keep mod alpha", "auto": "Follow GLB alpha mode", "glb": "Use GLB alpha only"}


def size_text(n):
    return (str(n // 1024) + "K") if n >= 1024 else str(n) + " px"


def message(parent, title, s, yes="", icon="help"):
    d = modal(parent, title, 462, 248)
    root = col(d, (24, 24, 24, 20), 16)
    header = row(space=10)
    header.addWidget(glyph(icon, ACCENT, 24))
    header.addWidget(text(title, 19, INK, 600))
    header.addStretch()
    root.addLayout(header)
    if len(s) > 180 or s.count("\n") > 4:
        info = QPlainTextEdit()
        info.setReadOnly(True)
        info.setPlainText(s)
        info.setMaximumHeight(245)
        root.addWidget(info)
    else:
        info = text(s, 14, "#555468", 400, True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(info, 1)
    actions = row(space=8)
    actions.addStretch()
    if yes:
        actions.addWidget(btn("Cancel", d.reject, kind="line"))
    ok = btn(yes or "OK", d.accept, kind="main")
    ok.setDefault(True)
    actions.addWidget(ok)
    root.addLayout(actions)
    result = d.exec()
    d.deleteLater()
    return bool(result)


def note(parent, title, content, end=False):
    d = modal(parent, title, 792, 628)
    root = col(d, 24, 16)
    head = row(space=10)
    head.addWidget(glyph("log" if end else "help", ACCENT, 23))
    head.addWidget(text(title, 20, INK, 600))
    head.addStretch()
    root.addLayout(head)
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setPlainText(content or "No entries yet.")
    root.addWidget(box, 1)
    if end:
        box.moveCursor(box.textCursor().MoveOperation.End)
    actions = row(space=10)
    actions.addStretch()
    copy = btn("Copy", None, "copy")

    def copy_all():
        QApplication.clipboard().setText(box.toPlainText())
        copy.setText(" copied")

    copy.clicked.connect(copy_all)
    actions.addWidget(copy)
    actions.addWidget(btn("Close", d.accept, kind="main"))
    root.addLayout(actions)
    d.exec()
    d.deleteLater()


def edit_title(parent, value):
    d = modal(parent, "Rename color", 414, 195)
    pack = col(d, 23, 14)
    pack.addWidget(text("Color name", 19, INK, 600))
    edit = QLineEdit(value)
    edit.setMaxLength(72)
    edit.selectAll()
    edit.setPlaceholderText("In-game color name")
    pack.addWidget(edit)
    pack.addStretch()
    actions = row(space=9)
    actions.addStretch()
    cancel = btn("Cancel", d.reject)
    cancel.setAutoDefault(False)
    actions.addWidget(cancel)
    save = btn("Save", d.accept, kind="main")
    save.setDefault(True)
    actions.addWidget(save)
    pack.addLayout(actions)
    edit.setFocus()
    answer = edit.text().strip() if d.exec() else ""
    d.deleteLater()
    return answer or value


class Combo(QComboBox):
    def __init__(self):
        super().__init__()
        self.setCursor(HAND)
        self.setMinimumHeight(38)
        self.setMaxVisibleItems(12)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.view().setTextElideMode(Qt.TextElideMode.ElideMiddle)

    def paintEvent(self, event):
        super().paintEvent(event)
        q = QPainter(self)
        q.drawPixmap(self.width() - 24, (self.height() - 15) // 2, pic("down", MUTED, 15))
        q.end()


class Panel(QDialog):
    def __init__(self, parent, title, subtitle, w, h):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        screen = parent.screen().availableGeometry()
        self.resize(min(w, screen.width() - 36), min(h, screen.height() - 52))
        self.setStyleSheet("QDialog {background:white;}")
        self.root = col(self, (25, 21, 25, 19), 13)
        header = col(space=5)
        header.addWidget(text(title, 22, INK, 600))
        header.addWidget(Elide(subtitle, 13, MUTED))
        self.root.addLayout(header)

    def footer(self, submit="Save", lead=None, save=None):
        self.root.addWidget(rule())
        bar = row(space=9)
        if lead:
            bar.addWidget(lead)
        bar.addStretch()
        bar.addWidget(btn("Cancel", self.reject))
        self.ok = btn(submit, save or self.accept, kind="main")
        self.ok.setDefault(True)
        bar.addWidget(self.ok)
        self.root.addLayout(bar)
        for b in self.findChildren(QPushButton):
            if b != self.ok:
                b.setAutoDefault(False)


def switch_line(lab, desc, checked):
    line = row(space=12)
    copy = col(space=3)
    copy.addWidget(text(lab, 14, INK, 600))
    if desc:
        copy.addWidget(Elide(desc, 12, MUTED))
    line.addLayout(copy, 1)
    sw = Toggle(checked)
    sw.setAccessibleName(lab)
    line.addWidget(sw)
    return line, sw


class Settings(Panel):
    def __init__(self, parent, cfg, start=0, locked=False):
        super().__init__(
            parent,
            "Project settings",
            "Scan again to change the preset or alpha settings."
            if locked
            else "All colors share a single set of BodySlide projects.",
            614,
            606,
        )
        self.cfg = cfg
        tabs = QTabWidget()
        self.tabs = tabs
        tabs.setStyleSheet("""
          QTabWidget::pane {border:0;border-top:1px solid #ECEBF3;margin-top:-1px;}
          QTabBar::tab {height:40px;color:#79798B;padding:0px 20px;border-bottom:2px solid transparent;font-size:14px;}
          QTabBar::tab:selected {color:#6046D5;border-bottom:2px solid #7256E0;font-weight:600;}
          QTabBar::tab:hover {background:#F7F5FF;}
        """)
        self.root.addWidget(tabs, 1)

        def section(name):
            area = scroll()
            tabs.addTab(area, name)
            pan = frame()
            area.setWidget(pan)
            layout = col(pan, (1, 19, 8, 10), 14)
            return layout

        def path(l, title, value, hint, kind=None):
            box = col(space=6)
            box.addWidget(text(title, 13, INK, 600))
            fields = row(space=7)
            entry = QLineEdit(value)
            entry.setPlaceholderText(hint)
            entry.setMinimumHeight(37)
            fields.addWidget(entry, 1)

            def pick():
                if kind == "dir":
                    s = QFileDialog.getExistingDirectory(self, title, entry.text())
                else:
                    s = QFileDialog.getOpenFileName(self, title, entry.text(), kind)[0]
                if s:
                    entry.setText(str(Path(s)))

            if kind:
                fields.addWidget(btn("", pick, "folder", "line", 37, "Browse"))
            box.addLayout(fields)
            l.addLayout(box)
            return entry

        general = section("Export and maps")
        self.out = path(general, "Output folder", cfg.output, "Choose a separate output folder", "dir")
        cols = row(space=14)
        res = col(space=6)
        res.addWidget(text("Max texture size", 13, INK, 600))
        self.res = Combo()
        for n in [256, 512, 1024, 2048, 4096, 8192]:
            self.res.addItem(size_text(n), n)
        self.res.setCurrentIndex(self.res.findData(cfg.resolution))
        res.addWidget(self.res)
        cols.addLayout(res, 2)
        alpha = col(space=6)
        alpha.addWidget(text("Alpha channel", 13, INK, 600))
        self.alpha = Combo()
        for k, x in ALPHA.items():
            self.alpha.addItem(x, k)
        self.alpha.setCurrentIndex(self.alpha.findData(cfg.alpha))
        self.alpha.setEnabled(not locked)
        alpha.addWidget(self.alpha)
        cols.addLayout(alpha, 3)
        general.addLayout(cols)
        general.addWidget(
            text(
                "BC7 DDS with full mipmaps. Smaller source maps retain their original resolution.",
                12,
                MUTED,
                400,
                True,
            )
        )
        general.addWidget(rule())
        lay, self.pbr = switch_line(
            "Convert to True PBR",
            "Convert compatible shaders. Requires Community Shaders.",
            cfg.pbr_mode == "convert",
        )
        general.addLayout(lay)
        lay, self.sam = switch_line(
            "Export SAM dye layers", "Requires Screen Archer Menu and RaceMenu.", cfg.sam
        )
        general.addLayout(lay)
        lay, self.archive = switch_line(
            "Back up BS projects", "The main ZIP already includes the projects.", cfg.archive_bs
        )
        general.addLayout(lay)
        general.addStretch()
        body = section("BodySlide")
        self.bs = path(
            body,
            "BodySlide",
            cfg.bodyslide,
            "Choose a trusted BodySlide x64.exe",
            "BodySlide (BodySlide x64.exe *.exe)",
        )
        self.preset = path(
            body, "Preset XML", cfg.preset, "Optional. Uses the first preset in a file.", "Preset (*.xml)"
        )
        body.addWidget(rule())
        lay, self.bundle = switch_line(
            "Include built meshes", "Bundle one set of meshes built with this preset.", cfg.bundle_meshes
        )
        body.addLayout(lay)
        lay, self.skip = switch_line(
            "Skip rebuild", "Use the wearable meshes included in the source mod.", cfg.no_build
        )
        body.addLayout(lay)
        body.addStretch()

        def update_skip():
            for obj in (self.bs, self.preset, self.bundle):
                obj.setEnabled(not self.skip.isChecked() and not locked)

        self.skip.toggled.connect(update_skip)
        update_skip()
        adv = section("Advanced")
        self.plugin = path(
            adv, "Outfit plugin", cfg.plugin, "For multiple plugins, enter a filename or relative path"
        )
        self.prefix = path(adv, "Patch prefix", cfg.prefix, "Optional. Use A–Z, 0–9 and underscores")
        self.prefix.setMaxLength(32)
        adv.addWidget(rule())
        lay, self.partial = switch_line(
            "Keep unmatched materials",
            "Export the remaining parts. Check for color differences where the original material was kept.",
            cfg.partial,
        )
        adv.addLayout(lay)
        adv.addStretch()
        if locked:
            tabs.widget(1).setEnabled(False)
            self.plugin.setEnabled(False)
            self.prefix.setEnabled(False)
        tabs.setCurrentIndex(start)
        self.footer("Apply settings", save=self.save)

    def save(self):
        import re

        def val(w):
            return w.text().strip().strip('"')

        if not val(self.out):
            message(self, "Missing output folder", "Choose a separate folder.")
            return
        if val(self.prefix) and not re.fullmatch(r"[A-Za-z0-9_]{1,32}", val(self.prefix)):
            message(
                self,
                "Invalid prefix",
                "Use only letters A–Z, numbers and underscores for the patch prefix.",
            )
            return
        skip = self.skip.isChecked()
        self.new = replace(
            self.cfg,
            output=val(self.out),
            bodyslide=val(self.bs),
            preset="" if skip else val(self.preset),
            bundle_meshes=self.bundle.isChecked() and not skip,
            archive_bs=self.archive.isChecked(),
            sam=self.sam.isChecked(),
            pbr_mode="convert" if self.pbr.isChecked() else "auto",
            no_build=skip,
            resolution=self.res.currentData(),
            alpha=self.alpha.currentData(),
            prefix=val(self.prefix),
            plugin=val(self.plugin),
            partial=self.partial.isChecked(),
        )
        self.accept()


class Items(Panel):
    def __init__(self, parent, a):
        super().__init__(
            parent,
            "Choose parts",
            "Selected parts apply to every color. Original items remain unchanged.",
            662,
            604,
        )
        self.boxes = {}
        self.a = a
        area = scroll()
        box = frame()
        area.setWidget(box)
        stack = col(box, (0, 0, 8, 0), 6)
        self.root.addWidget(area, 1)
        for f in a.families:
            tile = Card()
            tile.setFixedHeight(65)
            entry = row(tile, (13, 5, 15, 5), 12)
            ck = Tick(f.id not in a.exclude)
            self.boxes[f.id] = ck
            ck.setAccessibleName(f.label)
            tile.pressed.connect(ck.toggle)
            entry.addWidget(ck)
            desc = col(space=1)
            desc.addWidget(Elide(f.label, 14, INK, 600))
            desc.addWidget(Elide(" / ".join(f.paths), 12, MUTED, 400, True))
            entry.addLayout(desc, 1)
            entry.addWidget(text(str(len(f.slots)) + " shapes", 12, MUTED))
            stack.addWidget(tile)
        stack.addStretch()
        self.footer(
            "Apply",
            btn("Select all", lambda: [w.setChecked(True) for w in self.boxes.values()], kind="quiet"),
            self.apply,
        )

    def apply(self):
        self.excluded = {k for k, c in self.boxes.items() if not c.isChecked()}
        if len(self.excluded) == len(self.boxes):
            message(self, "Choose a part", "Keep at least one outfit part.")
            return
        self.accept()


def thumb(im, side):
    tile = Image.new("RGB", (side, side), "#E6E7EE")
    g = ImageDraw.Draw(tile)
    for y in range(0, side, 10):
        for x in range((y // 10 % 2) * 10, side, 20):
            g.rectangle((x, y, x + 9, y + 9), fill="#F8F8FB")
    img = im.convert("RGBA").resize((side, side), Image.Resampling.LANCZOS)
    tile.paste(img, (0, 0), img)
    return pp(tile)


class Mapping(Panel):
    def __init__(self, parent, a, v):
        super().__init__(
            parent,
            "Materials",
            "Unconfirmed meshes appear first. Changes apply to the current color only.",
            960,
            695,
        )
        self.a = a
        self.v = v
        self.local = {u: replace(c) for u, c in a.matches[v.uid].items()}
        self.tiles = {}
        self.uid = None
        self.current = None
        main = row(space=22)
        self.root.addLayout(main, 1)
        l = col(space=12)
        search = QLineEdit()
        search.setPlaceholderText("Search meshes, parts or textures…")
        self.search = search
        l.addWidget(search)
        self.area = scroll()
        box = frame()
        self.area.setWidget(box)
        stack = col(box, (0, 0, 8, 0), 6)
        l.addWidget(self.area, 1)
        main.addLayout(l, 1)
        self.listing = sorted(self.local, key=lambda u: self.local[u].accepted or self.local[u].manual)
        for uid in self.listing:
            t = a.slots[uid]
            tile = Card()
            tile.setFixedHeight(65)
            entry = row(tile, (12, 5, 12, 5), 9)
            tile.pressed.connect(lambda u=uid: self.choose(u))
            desc = col(space=1)
            desc.addWidget(Elide(t.sh.name + "    #" + str(t.sh.index), 14, INK, 600))
            desc.addWidget(Elide(t.label, 12, MUTED))
            entry.addLayout(desc, 1)
            state = text("", 12, MUTED)
            entry.addWidget(state)
            self.tiles[uid] = tile, state
            stack.addWidget(tile)
            self.sync(uid)
        stack.addStretch()
        search.textChanged.connect(self.filter)
        rarea = scroll()
        rbox = frame()
        rarea.setWidget(rbox)
        r = col(rbox, (0, 0, 10, 0), 9)
        main.addWidget(rarea, 1)
        self.desc = Elide("", 16, INK, 600)
        self.path = Elide("", 12, MUTED, 400, True)
        self.why = Elide("", 12, DARK)
        r.addWidget(self.desc)
        r.addWidget(self.path)
        pics = row(space=12)
        self.pics = []
        for name in ("Original base", "Candidate"):
            t = col(space=6)
            img = QLabel()
            img.setAlignment(CENTER)
            img.setFixedSize(150, 150)
            t.addWidget(img, 0, CENTER)
            self.pics.append(img)
            cap = text(name, 12, MUTED)
            cap.setAlignment(CENTER)
            t.addWidget(cap)
            pics.addLayout(t, 1)
        r.addLayout(pics)
        r.addWidget(self.why)
        self.combo = Combo()
        self.combo.addItem("Keep original material")
        for i, p in enumerate(v.prims):
            self.combo.addItem(f"{i:03}   {p.label}")
            self.combo.setItemData(i + 1, p.label, Qt.ItemDataRole.ToolTipRole)
        self.combo.currentIndexChanged.connect(self.preview)
        r.addWidget(self.combo)
        line, self.flip = switch_line("Flip texture vertically", "", False)
        self.flip.toggled.connect(self.preview)
        r.addLayout(line)
        self.apply_one = btn("Apply to this shape", self.apply, kind="main")
        r.addWidget(self.apply_one)
        self.apply_same = btn("Apply to shapes using this base", lambda: self.apply(True))
        r.addWidget(self.apply_same)
        r.addStretch()
        self.status = Elide("", 13, DARK)
        self.status.setMinimumWidth(295)
        self.footer("Save changes", self.status)
        self.choose(self.listing[0])

    def filter(self, s):
        k = s.strip().lower()
        for uid, (tile, _) in self.tiles.items():
            t = self.a.slots[uid]
            tile.setVisible(k in (t.sh.name + " " + t.base + " " + t.label).lower())
        if self.uid and self.tiles[self.uid][0].isHidden():
            for uid, (tile, _) in self.tiles.items():
                if not tile.isHidden():
                    self.choose(uid)
                    return

    def sync(self, u):
        tile, status = self.tiles[u]
        c = self.local[u]
        lab, fg = (
            ("Manual", ACCENT)
            if c.manual and c.accepted
            else ("Keep", MUTED)
            if c.manual
            else ("Matched", GREEN)
            if c.accepted
            else ("Review", "#A36317")
        )
        status.setText(lab)
        status.setStyleSheet("background:transparent;color:" + fg + ";")
        tile.setToolTip(self.a.slots[u].path + "\n" + c.why)

    def choose(self, u):
        if self.uid:
            old = self.tiles[self.uid][0]
            old.on = False
            old.update()
        self.uid = u
        card = self.tiles[u][0]
        card.on = True
        card.update()
        t = self.a.slots[u]
        c = self.local[u]
        self.desc.showtext(self.a.labels[self.v.uid] + "   /   " + t.sh.name)
        self.path.showtext(t.base)
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(c.ix + 1)
        self.combo.blockSignals(False)
        self.flip.blockSignals(True)
        self.flip.setChecked(c.flip)
        self.flip.blockSignals(False)
        self.preview()

    def preview(self, *args):
        if not self.uid:
            return
        u = self.uid
        t = self.a.slots[u]
        i = self.combo.currentIndex() - 1
        tex = self.a.tex
        self.flip.setEnabled(i >= 0)
        self.combo.setToolTip(self.combo.currentText())
        try:
            im = tex.small(t.base)
            alt = (
                tex.preview(
                    self.v.prims[i].material,
                    t.base,
                    self.flip.isChecked(),
                    self.a.cfg.alpha,
                    t.sh.transform,
                )
                if i >= 0
                else im
            )
            for w, p in zip(self.pics, (im, alt)):
                w.setPixmap(thumb(p, 150))
            self.why.showtext(self.local[u].why)
            self.status.showtext("Apply the material before saving your changes.")
            self.apply_one.setEnabled(True)
            self.apply_same.setEnabled(True)
        except Exception as e:
            self.why.showtext(str(e))
            self.pics[1].clear()
            self.apply_one.setEnabled(False)
            self.apply_same.setEnabled(False)

    def apply(self, shared=False):
        ix = self.combo.currentIndex() - 1
        uid = self.uid
        count = 0
        for u in self.local:
            if u == uid or shared and key(self.a.slots[u].base) == key(self.a.slots[uid].base):
                self.local[u] = Choice(
                    ix,
                    1,
                    self.flip.isChecked() and ix >= 0,
                    "Manual assignment" if ix >= 0 else "Keep original material",
                    True,
                    True,
                )
                self.sync(u)
                count += 1
        self.why.showtext(self.local[uid].why)
        self.status.showtext(f"Applied to {count} shapes. Save to confirm.")
