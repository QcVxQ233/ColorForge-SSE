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

ALPHA = {"original": "保留原 Mod 透明度", "auto": "按 GLB 透明模式", "glb": "完全使用 GLB"}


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
        actions.addWidget(btn("取消", d.reject, kind="line"))
    ok = btn(yes or "知道了", d.accept, kind="main")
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
    box.setPlainText(content or "暂时没有记录。")
    root.addWidget(box, 1)
    if end:
        box.moveCursor(box.textCursor().MoveOperation.End)
    actions = row(space=10)
    actions.addStretch()
    copy = btn("复制", None, "copy")

    def copy_all():
        QApplication.clipboard().setText(box.toPlainText())
        copy.setText(" 已复制")

    copy.clicked.connect(copy_all)
    actions.addWidget(copy)
    actions.addWidget(btn("关闭", d.accept, kind="main"))
    root.addLayout(actions)
    d.exec()
    d.deleteLater()


def edit_title(parent, value):
    d = modal(parent, "修改配色名称", 414, 195)
    pack = col(d, 23, 14)
    pack.addWidget(text("配色名称", 19, INK, 600))
    edit = QLineEdit(value)
    edit.setMaxLength(72)
    edit.selectAll()
    edit.setPlaceholderText("在游戏中显示的配色名称")
    pack.addWidget(edit)
    pack.addStretch()
    actions = row(space=9)
    actions.addStretch()
    cancel = btn("取消", d.reject)
    cancel.setAutoDefault(False)
    actions.addWidget(cancel)
    save = btn("保存", d.accept, kind="main")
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

    def footer(self, submit="保存", lead=None, save=None):
        self.root.addWidget(rule())
        bar = row(space=9)
        if lead:
            bar.addWidget(lead)
        bar.addStretch()
        bar.addWidget(btn("取消", self.reject))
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
            "项目设置",
            "重新分析可更换体型和透明规则。" if locked else "本次任务的所有配色共用同一套 BodySlide 工程。",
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
                fields.addWidget(btn("", pick, "folder", "line", 37, "浏览"))
            box.addLayout(fields)
            l.addLayout(box)
            return entry

        general = section("导出与贴图")
        self.out = path(general, "输出位置", cfg.output, "选择独立的输出目录", "dir")
        cols = row(space=14)
        res = col(space=6)
        res.addWidget(text("贴图最长边", 13, INK, 600))
        self.res = Combo()
        for n in [256, 512, 1024, 2048, 4096, 8192]:
            self.res.addItem(size_text(n), n)
        self.res.setCurrentIndex(self.res.findData(cfg.resolution))
        res.addWidget(self.res)
        cols.addLayout(res, 2)
        alpha = col(space=6)
        alpha.addWidget(text("透明通道", 13, INK, 600))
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
                "输出 BC7 DDS 和完整 mip 链。小尺寸底图会保留原有细节，不会强制放大。", 12, MUTED, 400, True
            )
        )
        general.addWidget(rule())
        lay, self.pbr = switch_line(
            "转换为 True PBR", "转换兼容的普通着色器。需要 Community Shaders。", cfg.pbr_mode == "convert"
        )
        general.addLayout(lay)
        lay, self.sam = switch_line("另存 SAM 分层染色包", "需要 Screen Archer Menu 和 RaceMenu。", cfg.sam)
        general.addLayout(lay)
        lay, self.archive = switch_line(
            "备份共用 BS 工程", "主包已含工程。开启后另存一份备份。", cfg.archive_bs
        )
        general.addLayout(lay)
        general.addStretch()
        body = section("BodySlide")
        self.bs = path(
            body,
            "BodySlide 程序",
            cfg.bodyslide,
            "选择可信的 BodySlide x64.exe",
            "BodySlide (BodySlide x64.exe *.exe)",
        )
        self.preset = path(body, "体型预设 XML", cfg.preset, "可留空，多预设文件读取第一项", "预设 (*.xml)")
        body.addWidget(rule())
        lay, self.bundle = switch_line(
            "打包预刷模型", "把本次生成的一套模型加入安装包。", cfg.bundle_meshes
        )
        body.addLayout(lay)
        lay, self.skip = switch_line("跳过重刷", "仅使用原包已有的穿戴模型。", cfg.no_build)
        body.addLayout(lay)
        body.addStretch()

        def update_skip():
            for obj in (self.bs, self.preset, self.bundle):
                obj.setEnabled(not self.skip.isChecked() and not locked)

        self.skip.toggled.connect(update_skip)
        update_skip()
        adv = section("高级")
        self.plugin = path(adv, "指定服装插件", cfg.plugin, "多个插件时填写文件名或相对路径")
        self.prefix = path(adv, "补丁标识", cfg.prefix, "默认根据插件名生成，仅支持英文、数字和下划线")
        self.prefix.setMaxLength(32)
        adv.addWidget(rule())
        lay, self.partial = switch_line(
            "未匹配的形状保留原材质", "开启后允许其余部件继续生成，请留意局部色差。", cfg.partial
        )
        adv.addLayout(lay)
        adv.addStretch()
        if locked:
            tabs.widget(1).setEnabled(False)
            self.plugin.setEnabled(False)
            self.prefix.setEnabled(False)
        tabs.setCurrentIndex(start)
        self.footer("应用设置", save=self.save)

    def save(self):
        import re

        def val(w):
            return w.text().strip().strip('"')

        if not val(self.out):
            message(self, "缺少输出目录", "请选择一个独立目录。")
            return
        if val(self.prefix) and not re.fullmatch(r"[A-Za-z0-9_]{1,32}", val(self.prefix)):
            message(self, "标识不可用", "补丁标识只支持英文、数字和下划线。")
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
            parent, "选择装备部件", "选中的部件将用于所有配色。原 Mod 和已有物品保持不变。", 662, 604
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
            entry.addWidget(text(str(len(f.slots)) + " 个形状", 12, MUTED))
            stack.addWidget(tile)
        stack.addStretch()
        self.footer(
            "应用部件",
            btn("全选", lambda: [w.setChecked(True) for w in self.boxes.values()], kind="quiet"),
            self.apply,
        )

    def apply(self):
        self.excluded = {k for k, c in self.boxes.items() if not c.isChecked()}
        if len(self.excluded) == len(self.boxes):
            message(self, "请选择部件", "至少保留一个装备部件。")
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
        super().__init__(parent, "核对材质", "待核对的网格排在最前。修改只应用于当前配色。", 960, 695)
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
        search.setPlaceholderText("搜索网格、部件或贴图…")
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
        for name in ("原 Mod 底色", "当前候选"):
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
        self.combo.addItem("保留原材质")
        for i, p in enumerate(v.prims):
            self.combo.addItem(f"{i:03}   {p.label}")
            self.combo.setItemData(i + 1, p.label, Qt.ItemDataRole.ToolTipRole)
        self.combo.currentIndexChanged.connect(self.preview)
        r.addWidget(self.combo)
        line, self.flip = switch_line("上下翻转贴图", "", False)
        self.flip.toggled.connect(self.preview)
        r.addLayout(line)
        self.apply_one = btn("应用到当前形状", self.apply, kind="main")
        r.addWidget(self.apply_one)
        self.apply_same = btn("应用到使用同一底图的形状", lambda: self.apply(True))
        r.addWidget(self.apply_same)
        r.addStretch()
        self.status = Elide("", 13, DARK)
        self.status.setMinimumWidth(295)
        self.footer("保存修改", self.status)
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
            ("手动", ACCENT)
            if c.manual and c.accepted
            else ("保留", MUTED)
            if c.manual
            else ("已匹配", GREEN)
            if c.accepted
            else ("待核对", "#A36317")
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
            self.status.showtext("选择材质后请点「应用」，再保存修改。")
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
                    "人工指定" if ix >= 0 else "保留原材质",
                    True,
                    True,
                )
                self.sync(u)
                count += 1
        self.why.showtext(self.local[uid].why)
        self.status.showtext(f"已应用到 {count} 个形状，保存后生效。")
