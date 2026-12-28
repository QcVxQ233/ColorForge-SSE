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
        self.setFixedSize(354, 44)

    def paintEvent(self, event):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, s in enumerate(["导入", "配色", "导出"]):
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
            q.drawText(QRectF(x + 35, 0, 47, 44), LEFT, s)
            if i < 2:
                q.setPen(QPen(QColor("#B9B1F4" if done else "#E4E3EB"), 1.5))
                q.drawLine(x + 79, 22, x + 116, 22)
        q.end()


def file_size(p):
    try:
        if p.is_dir():
            return "文件夹"
        n = p.stat().st_size
        return f"{n / 1024**2:.1f} MB" if n >= 1024**2 else f"{max(1, n // 1024)} KB"
    except OSError:
        return "请检查路径"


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
        self.setWindowTitle("ColorForge   ·   服装补色助手")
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
            "", [], str(Path.home() / "Documents" / "ColorForge 输出"), bodyslide=autodetect()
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
        self.gear = btn("", self.settings, "settings", "clean", 39, "项目设置", 20)
        self.map_button = btn(
            "PBR 贴图", self.map_studio, "layers", "accent", 35, "拆分、合并或生成 PBR 材质", 16
        )
        right.addWidget(self.map_button)
        right.addWidget(self.gear)
        right.addWidget(btn("", self.log_dialog, "log", "clean", 39, "运行日志", 20))
        right.addWidget(btn("", self.help, "help", "clean", 39, "使用说明", 20))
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
        heading.addWidget(text("导入服装", 26, INK, 600))
        heading.addWidget(Elide("导入 Mod 即可定制颜色、纹理与图案，也可添加同款 GLB。", 14, MUTED))
        main.addLayout(heading)
        self.drop = DropFrame()
        self.drop.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.drop_layout = col(self.drop, (14, 12, 14, 12), 10)
        box = self.drop_layout
        self.file_hint = centered("支持压缩包或文件夹   ·   GLB 可选", 13, MUTED)
        self.art = DropArt()
        if not self.cfg.mod and not self.cfg.inputs:
            box.addStretch()
            box.addWidget(self.art, 0, CENTER)
            box.addWidget(centered("将完整服装 Mod 拖到这里", 17, INK, 600))
            box.addWidget(self.file_hint)
            box.addSpacing(5)
        else:
            self.art.setParent(self.drop)
            self.art.hide()
            self.file_hint.setText(
                "分析后从全白方案开始设计，所有配色共用一套 BS"
                if self.cfg.mod and not self.cfg.inputs
                else "可继续拖入同款 GLB 或 glTF 文件"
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
            "更换 Mod" if self.cfg.mod else "选择 Mod",
            None,
            "zip",
            "main" if not self.cfg.mod else "line",
            40,
        )
        mod.clicked.connect(
            lambda: dropdown(
                mod,
                [("压缩包或插件文件", self.pick_mod), ("已安装的 Mod 文件夹", lambda: self.pick_mod(True))],
            )
        )
        self.mod_button = mod
        buttons.addWidget(mod)
        buttons.addWidget(
            btn("添加 GLB", self.pick_glb, "plus", "line" if not self.cfg.mod else "accent", 40)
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
            "输出位置",
            "folder",
            "#8160DC",
            "#F2EEFF",
            Path(c.output).name or c.output,
            self.pick_out,
            c.output,
        )
        field(
            "贴图设置",
            "image",
            "#347FA8",
            "#EAF6FB",
            size_text(c.resolution) + "   ·   " + ALPHA[c.alpha] + ("   ·   SAM" if c.sam else ""),
            self.settings,
            "设置分辨率、透明度与 SAM 染色包",
        )
        bs_summary = (
            "使用原包预刷"
            if c.no_build
            else (Path(c.preset).stem if c.preset else ("已就绪" if c.bodyslide else "自动检测"))
        )
        field(
            "BodySlide",
            "layers",
            "#2C8B79",
            "#E5F7F2",
            "共用一套   ·   " + bs_summary,
            lambda: self.settings(1),
            c.bodyslide or "指定 BodySlide 程序和体型预设",
        )
        main.addLayout(details)
        self.primary = MainButton(
            "分析并自定义" if self.cfg.mod and not self.cfg.inputs else "开始分析", self.scan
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
            Elide(("原始 Mod" if is_mod else "配色模型") + "    ·    " + file_size(p), 12, MUTED)
        )
        l.addLayout(fields, 1)

        def remove():
            if is_mod:
                self.cfg.mod = ""
            else:
                self.cfg.inputs.remove(s)
            self.show_import()

        l.addWidget(btn("", remove, "close", "clean", 30, "移除文件", 16))
        return w

    def pick_mod(self, folder=False):
        s = (
            QFileDialog.getExistingDirectory(self, "选择服装 Mod 文件夹")
            if folder
            else QFileDialog.getOpenFileName(
                self, "选择完整 Mod", "", "Skyrim Mod (*.zip *.7z *.rar *.esp *.esm *.esl)"
            )[0]
        )
        if s:
            self.cfg.mod = str(Path(s))
            self.show_import()

    def pick_glb(self):
        files = QFileDialog.getOpenFileNames(self, "添加同款配色文件", "", "glTF 2.0 (*.glb *.gltf)")[0]
        if files:
            self.receive(files)

    def pick_out(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出位置", self.cfg.output)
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
                self, "已选择第一份 Mod", "每次只处理一份完整 Mod。需要更多配色时，可同时添加多个同款 GLB。"
            )
        self.cfg.inputs = list({os.path.normcase(x): x for x in self.cfg.inputs + glbs}.values())
        if not (glbs or mods or other):
            message(self, "没有可读的文件", "请拖入服装 Mod、GLB、glTF 或体型预设 XML。")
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
        first.addWidget(btn("", self.back, "back", "clean", 33, "返回导入", 21))
        first.addWidget(text("选择配色", 24, INK, 600))
        first.addStretch()
        choose = btn("批量选择", None, "tick", "quiet", 34)
        choose.clicked.connect(
            lambda: dropdown(
                choose,
                [
                    ("仅新增与待核对", lambda: self.choose_set("new")),
                    ("全选可用方案", lambda: self.choose_set("all")),
                    ("取消全选", lambda: self.choose_set("none")),
                ],
            )
        )
        self.new_button = btn("新建", self.new_design, "plus", "accent", 34, "新建全白自定义方案", 15)
        first.addWidget(self.new_button)
        first.addWidget(choose)
        more = btn("", None, "dots", "clean", 33, "保存或读取映射", 20)
        more.clicked.connect(
            lambda: dropdown(
                more,
                [
                    ("从当前配色创建副本", self.clone_design),
                    ("从原 Mod 新建", lambda: self.new_design(original=True)),
                    ("删除当前自定义方案", self.remove_design),
                    (None, None),
                    ("保存配色与映射…", self.save_profile),
                    ("另存项目（含外部纹理）…", self.portable_profile),
                    ("读取映射或 AI 配方…", self.load_profile),
                    (None, None),
                    ("导出选项…", self.settings),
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
            ck.setEnabled(state != "无可用匹配")
            ck.setAccessibleName("导出 " + a.labels[v.uid])
            ck.toggled.connect(lambda checked, u=v.uid: self.toggle(u, checked))
            ln.addWidget(ck)
            dot = Dot(self.wardrobe.swatches[i], False, None, 29)
            ln.addWidget(dot)
            n = Elide(a.labels[v.uid], 15, INK, 600)
            n.setToolTip(v.origin + "  /  " + v.key)
            ln.addWidget(n, 1)
            fg, bg, lab = (
                (DARK, LIGHT, "自定义")
                if v.design is not None
                else ("#23826C", "#E5F6EE", "新增")
                if state == "新增"
                else ("#A05B18", "#FFF0D9", state)
                if state in ("疑似已有", "需核对", "无可用匹配")
                else ("#777887", "#EDEDF3", state)
            )
            state_label = centered(lab, 12, fg, 500)
            state_label.setFixedHeight(24)
            state_label.setStyleSheet(
                "color:" + fg + ";background:" + bg + ";border-radius:7px;padding:0 9px;"
            )
            state_label.setToolTip(f"匹配 {st['matched']} / {st['total']} 个形状  ·  " + v.origin)
            ln.addWidget(state_label)
            rename = btn("", lambda i=i: self.rename(i), "pen", "clean", 30, "修改游戏内配色名称", 15)
            ln.addWidget(rename)
            contents.addWidget(tile)
            self.cards.append((tile, ck, n, dot))
        contents.addStretch()
        if len(self.cards) > 9:
            self.search = QLineEdit()
            self.search.setPlaceholderText("搜索配色名称或状态…")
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
        self.material_button = btn("核对材质", self.mapping, "layers", "line", 38, "逐个检查材质和贴图")
        strip.addWidget(self.material_button, 1)
        self.duplicate = btn(
            "复制配色", self.clone_design, "copy", "line", 38, "在当前颜色的基础上创建 DIY 配色"
        )
        strip.addWidget(self.duplicate, 1)
        self.items_button = btn("选择部件", self.item_dialog, "shirt", "line", 38, "统一选择装备部件")
        strip.addWidget(self.items_button, 1)
        bottom.addLayout(strip)
        self.detail = Elide("", 12, MUTED)
        bottom.addWidget(self.detail)
        choices = col(space=6)
        self.plugin_choice = selector(["独立补丁", "合并到原插件副本"], self.set_plugin_mode)
        self.plugin_choice.buttons[0].setToolTip("另外导出一个 ESP，加载到原插件之后。")
        choices.addWidget(self.plugin_choice)
        self.plugin_note = Elide("", 12, MUTED)
        choices.addWidget(self.plugin_note)
        bottom.addLayout(choices)
        self.primary = MainButton("生成并校验", self.build, "export")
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
        self.material_button.setText(" 编辑配色" if is_diy else " 核对材质")
        self.material_button.setToolTip(
            "编辑颜色、金属、材质纹理与图案" if is_diy else "核对 GLB 网格和材质"
        )
        self.material_button.setIcon(
            QIcon(pic("palette" if is_diy else "layers", DARK if is_diy else INK, 17))
        )
        active = [uid for f in self.a.families if f.id not in self.a.exclude for uid in f.slots]
        review = len(set(active) & set(st["review"]))
        matched = sum(self.a.choice(v, uid).accepted for uid in active)
        s = f"当前匹配 {matched} / {len(active)} 个形状"
        if review:
            s += f"    ·    待核对 {review} 个"
            if self.cfg.partial:
                s += "，未匹配处保留原图"
        else:
            s += "    ·    点击配色预览，勾选后导出"
        if is_diy and not review:
            s = f"自定义  ·  {len(active)} 个网格  ·  " + (
                "转换为 True PBR" if self.cfg.pbr_mode == "convert" else "跟随原材质"
            )
        self.detail.showtext(s)
        self.detail.setStyleSheet("color:" + ("#A05B18" if review else MUTED) + ";background:transparent;")
        if self.wardrobe.omitted:
            self.detail.setToolTip(s + "\n预览隐藏了同槽位备选件  " + "、".join(self.wardrobe.omitted))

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
            f"导出与 {a.src.name} 同名的副本，保留原记录和依赖。只写入输出目录，不增加插件位。"
            if enabled
            else info["reason"]
        )
        self.plugin_choice.buttons[1].setToolTip(tooltip)
        if not active:
            caption = "未选配色，仅整理 BodySlide 工程，不输出插件"
        elif not enabled:
            caption = "合并不可用 · " + info["reason"]
        elif merged:
            free = f"可用 {info['remaining']:,} 个编号" if a.src.light else "保留原编号"
            caption = f"不新增插件  ·  {free}  ·  {a.src.name}"
        else:
            caption = "新增一个 ESP  ·  根据记录数自动设置 ESL 标记"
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
        self.counts.showtext(f"共 {total} 套    ·    已选 {n} 套    ·    {nf} 个部件共用一套 BS")
        merged = self.update_plugin_choice(bool(n))
        self.primary.label = "生成合并副本并校验" if merged else "生成并校验" if n else "仅导出共用 BS"
        self.primary.setAccessibleName(self.primary.label)
        self.primary.update()
        self.detail_text()

    def choose_set(self, mode):
        for i, v in enumerate(self.a.variants):
            state = self.a.status[v.uid]["state"]
            value = (
                mode == "all"
                and state != "无可用匹配"
                or mode == "new"
                and state in ("新增", "需核对", "自定义")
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
            self.cards[i][1].setAccessibleName("导出 " + value)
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
                "name": self.unique_label("原色" if original else "全白"),
                "default": {} if original else {"color": "#FFFFFF"},
            },
        )
        self.design(v, True)

    def clone_design(self):
        if self.busy or self.page != 1:
            return
        old = self.a.variants[self.index]
        spec = deepcopy(old.design) if old.design is not None else {"base": old.uid}
        v = looks.add(self.a, {"name": self.unique_label(self.a.labels[old.uid] + " 副本"), **spec})
        self.design(v, True)

    def remove_design(self):
        v = self.a.variants[self.index]
        if v.design is None:
            message(self, "保留 GLB 原方案", "取消勾选即可不导出该配色。")
            return
        if len(self.a.variants) == 1:
            message(self, "至少保留一个方案", "请先新建其他方案，或直接编辑本方案。")
            return
        if message(
            self,
            "删除自定义方案",
            "移除「" + self.a.labels[v.uid] + "」及其调色设置？原文件不会改变。",
            "删除方案",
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
                if self.a.status[v.uid]["state"] == "无可用匹配":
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
                    raise Problem("至少保留一个装备部件。")
                for v in a.variants:
                    if a.status[v.uid]["state"] == "无可用匹配":
                        a.chosen[v.uid] = False
                if reproject or old[1] != a.exclude:
                    return Wardrobe(a), saved
                a.log("更新配色预览")
                self.wardrobe.reset()
                return self.wardrobe, saved
            except Exception:
                a.matches, a.exclude, a.status, a.labels, a.chosen, a.variants, a.cfg.pbr_mode = old
                raise

        self.start("edit", job)

    def save_profile(self):
        s = QFileDialog.getSaveFileName(
            self, "保存配色与材质映射", self.a.tag + "_映射.json", "JSON (*.json)"
        )[0]
        if s:
            try:
                looks.save_profile(self.a, s)
            except (Problem, OSError, ValueError, TypeError) as exc:
                message(self, "无法保存映射", str(exc))
                return
            self.dirty = False
            self.detail.showtext("映射已保存到 " + s)

    def portable_profile(self):
        path = QFileDialog.getExistingDirectory(self, "另存项目到新子目录", self.cfg.output)
        if not path:
            return

        def job():
            return looks.archive_profile(self.a, path)

        self.start("save", job)

    def load_profile(self):
        s = QFileDialog.getOpenFileName(self, "读取映射或 AI 配方", "", "JSON (*.json)")[0]
        if s:
            try:
                profile = json.loads(Path(s).read_text(encoding="utf-8-sig"))
            except Exception as exc:
                message(self, "无法读取映射", str(exc))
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
            a.chosen[v.uid] and a.status[v.uid]["state"] in ("原包已有", "疑似已有", "与输入重复")
            for v in a.variants
        ):
            if not message(
                self,
                "确认重复配色",
                "勾选中包含原包已有、疑似已有或与其他输入重复的配色。继续会为它们再生成一套装备。",
                "继续生成",
            ):
                return
        if not any(a.chosen.values()) and not message(
            self,
            "仅导出共用 BS",
            "没有勾选任何配色。继续后会整理共用 BodySlide 数据，不新增装备。",
            "继续导出",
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
                        "有材质需要核对",
                        f"「{a.labels[v.uid]}」还有 {len(review)} 个形状未确认。可逐个指定材质，或在项目设置的高级选项中允许未匹配处使用原图。",
                        "核对材质",
                    ):
                        self.mapping(looks.parent_of(a, v) if v.design is not None else v)
                    return
        self.start("build", lambda: export(a))

    def show_done(self):
        main = self.page_layout(2)
        self.stage.setEnabled(True)
        info = json.loads((self.result / "生成与校验.json").read_text(encoding="utf-8"))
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
        title.addWidget(text("导出完成", 24, INK, 600))
        title.addWidget(Elide("已回读校验安装包，游戏和 MO2 保持原样。", 13, MUTED))
        header.addLayout(title, 1)
        main.addLayout(header)
        metrics = frame("metrics", "#F7F6FD", 14)
        lines = row(metrics, (8, 10, 8, 12), 7)
        for k, t in (
            ("colors", "新增配色"),
            ("items", "新增装备"),
            ("sharedBS", "共用 BS 项"),
            ("dds", "贴图 DDS"),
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
        prefix = "同名合并副本" if merged else "独立补丁" if info["plugin"] else "工程安装包"
        doc.addWidget(text(prefix + "   ·   " + (info["patchFormat"] or "仅共用 BS"), 16, INK, 600))
        doc.addWidget(Elide(info["install"], 13, DARK, 500, True))
        doc.addWidget(
            text(
                (
                    f"保留原 Mod 和依赖。合并包在 MO2 左侧排在原包后，右侧仍只用 {info['plugin']}，加载位置不变。"
                    f"新增 {info['merge']['addedRecords']} 条记录，原记录已逐字节核对。请勿同时启用同一套独立补丁。"
                )
                if merged
                else "保留 "
                + info["required"]
                + " 和原依赖，原 FormID 不变。"
                + ("新插件排在原插件之后。" if info["plugin"] else "本次没有新增插件。"),
                13,
                MUTED,
                400,
                True,
            )
        )
        doc.addSpacing(5)
        doc.addWidget(text("BodySlide 批量生成一次", 16, INK, 600))
        grouprow = row(space=5)
        grouprow.addWidget(Elide(info["group"], 13, DARK), 1)
        copy = btn("", None, "copy", "accent", 29, "复制共用组名", 15)

        def copy_group():
            QApplication.clipboard().setText(info["group"])
            copy.setIcon(QIcon(pic("tick", DARK, 15)))

        copy.clicked.connect(copy_group)
        grouprow.addWidget(copy)
        doc.addLayout(grouprow)
        doc.addWidget(
            text(
                "主包已含工程，无需安装备份。从 MO2 启动 BodySlide，按上方组名过滤，选择自己的预设。",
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
            msg = f"SMP 物理 · 主包已校验 {count} 份 XML。请保留原 Mod 的模型、贴图和 FSMP 依赖。"
            if missing:
                msg += f" 另有 {missing} 项未打包，请查看提醒并核对依赖。"
            doc.addWidget(text(msg, 13, "#AF4D13" if missing else MUTED, 500, True))
        if info["warnings"]:
            doc.addWidget(
                btn(
                    "查看提醒  ·  " + str(len(info["warnings"])),
                    lambda: note(self, "生成提醒", "\n\n".join(info["warnings"])),
                    "log",
                    "line",
                    36,
                )
            )
        doc.addStretch()
        actions = row(space=8)
        actions.addWidget(btn("新项目", lambda: self.back(True), kind="line"), 1)
        actions.addWidget(btn("返回配色", self.show_review, kind="line"), 1)
        if st.get("previews"):
            actions.addWidget(
                btn("配色图", lambda: self.open_file(self.result / st["previews"][0]), "image", "accent"), 1
            )
        main.addLayout(actions)
        self.primary = MainButton("打开结果目录", lambda: self.open_file(self.result), "folder")
        main.addWidget(self.primary)

    def open_file(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            message(self, "未能打开文件", str(path))

    def log_dialog(self):
        note(self, "运行日志", "\n".join(self.logs + ([] if not self.a else self.a.warnings)), True)

    def help(self):
        p = tool_root() / "使用说明.txt"
        note(
            self,
            "使用说明    ·    ColorForge " + __version__,
            p.read_text(encoding="utf-8-sig")
            if p.is_file()
            else "选择服装 Mod，直接自定义配色或添加同款 GLB，核对后生成安装包。",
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
            self, "返回导入", "当前配色调整还没有保存。返回后需要重新分析。", "返回导入"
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
            message(self, "还缺少文件", "请选择完整的服装 Mod 并设置输出目录。GLB 为可选项。")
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
            raise Cancelled("操作已停止。原文件保持不变。")

    def stop(self):
        self.cancel.set()
        self.stop_btn.setEnabled(False)
        self.busy_label.showtext("正在停止，等待当前步骤结束…")

    def start(self, action, job):
        if self.busy:
            return
        self.busy = True
        self.cancel.clear()
        self.stage.setEnabled(False)
        main = self.page_layout(self.page)
        title = {
            "scan": "正在分析服装",
            "edit": "正在更新预览",
            "build": "正在生成并校验",
            "save": "正在保存项目与纹理",
        }[action]
        main.addSpacing(4)
        main.addWidget(icon_tile("box" if action != "build" else "export", ACCENT, LIGHT, 44))
        main.addWidget(text(title, 24, INK, 600))
        self.busy_label = Elide("准备中…", 14, DARK)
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
        foot.addWidget(Elide("本地处理，原文件保持不变", 13, MUTED), 1)
        self.stop_btn = btn("停止", self.stop, kind="line")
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
                self.detail.showtext("项目已保存至 " + str(data))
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
                    message(self, "未能完成", str(exc)[:1800] or "请查看运行日志。")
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
            and not message(self, "关闭项目", "当前配色调整还没有保存。要关闭窗口吗？", "关闭窗口")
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
        raise RuntimeError("界面资源加载失败")
    win.stage.select(1, False)
    win.stage.theme()
    q.processEvents()
    if win.stage.photo.isNull() or snap.toImage() == win.grab().toImage():
        raise RuntimeError("示例配色未能切换")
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
        message(win, "界面错误", str(val) or "请查看运行日志。")

    sys.excepthook = error
    provided = [s for s in sys.argv[1:] if Path(s).exists()]
    if provided:
        win.receive(provided)
    win.show()
    q.exec()


if __name__ == "__main__":
    main()
