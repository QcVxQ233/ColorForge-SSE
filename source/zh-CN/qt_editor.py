"""Per-component DIY editor. Edits are transactional until '应用方案'."""

from copy import copy, deepcopy
from pathlib import Path
import re, time, os, json
from PySide6.QtCore import Qt, QTimer, QSize, QSettings, QStandardPaths
from PySide6.QtGui import QColor, QIcon, QPixmap, QPainter, QPen, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QPushButton,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QAbstractItemView,
    QFileDialog,
    QStackedWidget,
    QSizePolicy,
    QApplication,
    QSpinBox,
)
from ui_kit import (
    row,
    col,
    text,
    frame,
    btn,
    rule,
    scroll,
    Elide,
    Toggle,
    Tick,
    ACCENT,
    DARK,
    INK,
    MUTED,
    CENTER,
    pic,
    pp,
    qfont,
    clear,
)
from studio import looks, patterns, fabric
from studio.paint import target_info
from studio.tex import rgba
from studio.files import Problem
from qt_dialogs import Combo, message, switch_line
from qt_tools import (
    section,
    selector,
    named_color,
    Slider,
    Spectrum,
    color_tile,
    SWATCHES,
    MaterialCard,
    grid,
    IMAGES,
    LABELS,
    motif,
)
from qt_materials import ChannelDialog, MapStudio
from qt_canvas import Viewport
from studio.focus import ORANGE


def paint_chip(color):
    pix = QPixmap(18, 18)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(24, 20, 40, 55), 1))
    p.setBrush(QColor(color))
    p.drawRoundedRect(1, 1, 15, 15, 5, 5)
    p.end()
    icon = QIcon(pix)
    icon.addPixmap(pix, QIcon.Mode.Selected)
    return icon


def mini(label, fn, hint=""):
    return btn(label, fn, kind="quiet", h=27, tooltip=hint)


def check_btn(label, fn, checked=False, tip=""):
    b = btn(label, None, kind="line", h=34, tooltip=tip)
    b.setCheckable(True)
    b.setChecked(checked)
    b.setStyleSheet(
        b.styleSheet() + " QPushButton:checked{color:#5B44CE;border-color:#D8D1FE;background:#EFEAFF;}"
    )
    b.toggled.connect(fn)
    return b


class Components(QTreeWidget):
    outlined = True

    def set_outline(self, active):
        self.outlined = active
        bg, fg = ("#FFEDE2", "#993008") if active else ("#EDE9FE", "#5D47CA")
        self.setStyleSheet(
            "QTreeWidget{background:white;border:0;outline:none;color:#47485B;font-size:12px;}"
            "QTreeWidget::item{height:33px;border:0;padding:0px 3px;border-radius:7px;}"
            "QTreeWidget::item:hover{background:#F7F6FC;}"
            f"QTreeWidget::item:selected{{background:{bg};color:{fg};}}"
        )
        self.viewport().update()

    def drawBranches(self, painter, rect, index):
        # Suppress Qt's default selection highlight under the branch gutter.
        painter.fillRect(rect, QColor("#FFFFFF"))
        if self.model().hasChildren(index):
            painter.drawPixmap(
                rect.right() - 13,
                rect.center().y() - 6,
                pic("down" if self.isExpanded(index) else "right", "#9091A6", 13),
            )
        elif self.selectionModel().isSelected(index):
            painter.drawPixmap(
                rect.right() - 19,
                rect.center().y() - 7,
                pic("tick", ORANGE if self.outlined else ACCENT, 14),
            )


class Editor(QDialog):
    def __init__(self, parent, a, v, wardrobe):
        super().__init__(parent)
        self.a = a
        self.wardrobe = wardrobe
        self.base = v
        self.v = copy(v)
        self.v.design = deepcopy(v.design)
        self.title = a.labels[v.uid]
        self.original_mode = a.cfg.pbr_mode
        self.syncing = True
        self.selection = []
        self.selected_layer = 0
        self.history = []
        self.future = []
        self.stage_err = ""
        self.last = (None, 0)
        self.page = 0
        self.route = {}
        self.row_map = {}
        self.ready = False
        self.setWindowTitle("自定义方案    ·    ColorForge")
        self.setModal(True)
        self.setAcceptDrops(True)
        self.setStyleSheet("QDialog#Editor {background:#F6F6FA;}")
        self.setObjectName("Editor")
        geom = parent.screen().availableGeometry()
        self.setMinimumSize(min(942, geom.width() - 14), min(585, geom.height() - 44))
        self.resize(min(1370, geom.width() - 36), min(876, geom.height() - 60))
        root = col(self, 0, 0)
        self.header(root)
        body = row(margin=(14, 14, 14, 14), space=12)
        root.addLayout(body, 1)
        self.available = [u for f in a.families if f.id not in a.exclude for u in f.slots]
        self.list_panel(body)
        self.viewer(body)
        self.fields(body)
        self.paint_timer = QTimer(self)
        self.paint_timer.setSingleShot(True)
        self.paint_timer.timeout.connect(self.paint_now)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.recent)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.undo_key = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.undo_key.activated.connect(self.undo)
        self.redo_key = QShortcut(QKeySequence.StandardKey.Redo, self)
        self.redo_key.activated.connect(self.redo)
        self.alt_redo = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        self.alt_redo.activated.connect(self.redo)
        self.syncing = False
        self.selection = [self.main_uid()]
        self.uid = self.selection[0]
        self.ready = True
        self.choose(self.selection, first=True)
        self.change_page(0)
        self.paint_now()
        self.move(geom.center() - self.rect().center())

    def main_uid(self):
        allv = self.wardrobe.views
        return (
            max(
                (item for item in allv[0] if item[0] in self.available),
                key=lambda r: len(r[1]),
                default=(self.available[0],),
            )[0]
            if allv
            else self.available[0]
        )

    def header(self, root):
        top = frame("titlebar", "#FFFFFF")
        bar = row(top, (21, 12, 18, 12), 10)
        bar.addWidget(text("自定义配色", 20, INK, 600))
        bar.addSpacing(8)
        self.name = QLineEdit(self.title)
        self.name.setMaxLength(100)
        self.name.setMaximumWidth(265)
        self.name.setMinimumWidth(105)
        self.name.setAccessibleName("方案名称")
        self.name.setPlaceholderText("方案名称")
        bar.addWidget(self.name, 1)
        bar.addStretch()
        self.undo_button = btn("", self.undo, "rotate", "clean", 35, "撤销  Ctrl+Z", 19)
        self.redo_button = btn("", self.redo, "refresh", "clean", 35, "重做  Ctrl+Y", 19)
        bar.addWidget(self.undo_button)
        bar.addWidget(self.redo_button)
        self.pbr = Combo()
        self.pbr.addItem("跟随原材质", "auto")
        self.pbr.addItem("转为 True PBR", "convert")
        self.pbr.setToolTip("应用于所有配色。转换后需要 Community Shaders 和 True PBR。")
        self.pbr.setCurrentIndex(self.pbr.findData(self.original_mode))
        self.pbr.setFixedWidth(154)
        self.pbr.currentIndexChanged.connect(self.mode_changed)
        bar.addWidget(self.pbr)
        bar.addSpacing(5)
        bar.addWidget(btn("取消", self.reject, kind="line", h=37))
        self.commit = btn("应用方案", self.apply, "tick", "main", 38)
        bar.addWidget(self.commit)
        root.addWidget(top)
        root.addWidget(rule())

    def list_panel(self, body):
        pane = frame("parts", "#FFFFFF", 17, "#EAE9F1")
        self.left = pane
        pane.setMinimumWidth(186)
        pane.setMaximumWidth(268)
        pane.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        body.addWidget(pane, 20)
        l = col(pane, (13, 15, 11, 12), 10)
        top = row(space=3)
        top.addWidget(text("服装组件", 16, INK, 600))
        top.addStretch()
        top.addWidget(mini("全选", lambda: self.choose(self.available)))
        l.addLayout(top)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("查找部件或网格")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self.search)
        l.addWidget(self.filter_edit)
        self.tree = Components()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIconSize(QSize(17, 17))
        self.tree.setFrameShape(QTreeWidget.Shape.NoFrame)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.set_outline(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        l.addWidget(self.tree, 1)
        for f in self.a.families:
            if f.id in self.a.exclude:
                continue
            name = re.sub(r"^\[[^\]]+\]\s*", "", f.label).strip() or f.label
            label = name.rsplit("·", 1)[-1] or name
            h = QTreeWidgetItem(self.tree, [label + "   " + str(len(f.slots))])
            h.setFont(0, qfont(13, 600))
            h.setToolTip(0, f.label + " · 选中整个部件")
            h.setData(0, Qt.ItemDataRole.UserRole, list(f.slots))
            split = any(self.a.slots[u].alternate_body for u in f.slots)
            counts = {}
            for u in f.slots:
                t = self.a.slots[u]
                title = (t.body + " · " if split and t.body else "") + t.sh.name
                counts[title] = counts.get(title, 0) + 1
                if counts[title] > 1:
                    title += f" ({counts[title]})"
                n = QTreeWidgetItem(h, [title])
                n.setData(0, Qt.ItemDataRole.UserRole, [u])
                n.setToolTip(0, title + "   /   " + f.label + "\n" + t.path + "\n" + t.base + "\n" + u)
                self.route[u] = n
                self.row_map[u] = f
        self.refresh_chips(self.available)
        self.tree.itemSelectionChanged.connect(self.tree_change)
        self.tree.itemDoubleClicked.connect(lambda node, *_: self.solo.toggle() if node.parent() else None)
        l.addWidget(rule())
        bar = row(space=6)
        self.solo = check_btn("独显", self.isolate, False, "只显示已选组件，双击列表也可切换")
        self.border = check_btn(
            "描边", self.set_border, True, "亮橙描边标出选区，其他组件变灰并淡出。关闭可恢复整套原有显示。"
        )
        self.border.setStyleSheet(
            self.border.styleSheet()
            + " QPushButton:checked{background:#FFF0E7;color:#993008;border-color:#FFB68C;}"
            " QPushButton:checked:hover{background:#FFE4D2;}"
        )
        bar.addWidget(self.solo, 1)
        bar.addWidget(self.border, 1)
        l.addLayout(bar)
        self.selcount = Elide("", 12, MUTED)
        l.addWidget(self.selcount)

    def viewer(self, body):
        pane = frame()
        pane.setMinimumWidth(308)
        pane.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        body.addWidget(pane, 50)
        mid = col(pane, 0, 9)
        top = row(space=6)
        self.views = selector(["正面", "背面", "UV"], self.view)
        top.addWidget(self.views, 1)
        self.before = check_btn("原色", self.compare, False, "切换原 Mod 表面")
        top.addWidget(self.before)
        top.addWidget(btn("", self.theme, "moon", "line", 35, "切换明暗背景"))
        top.addWidget(btn("", lambda: self.canvas.fit(), "expand", "line", 35, "复位缩放"))
        mid.addLayout(top)
        self.canvas = Viewport(self)
        self.canvas.hit.connect(self.on_hit)
        self.canvas.sampled.connect(self.apply_sample)
        mid.addWidget(self.canvas, 1)
        bar = row(space=7)
        self.channel = Combo()
        for k, v in [
            ("lit", "材质光照"),
            ("base", "底色"),
            ("normal", "法线"),
            ("rmaos", "RMAOS"),
            ("glow", "发光"),
        ]:
            self.channel.addItem(v, k)
        self.channel.currentIndexChanged.connect(self.light_changed)
        self.channel.setFixedWidth(111)
        bar.addWidget(self.channel)
        self.light = Slider("灯光角度", -180, 180, "°", 1)
        self.light.set(0)
        self.light.changed.connect(self.light_changed)
        bar.addWidget(self.light, 1)
        mid.addLayout(bar)
        self.hint = Elide("单击选中  ·  按 Ctrl 多选  ·  滚轮放大  ·  双击复位", 12, MUTED)
        mid.addWidget(self.hint)

    def fields(self, body):
        pane = frame("fields", "#FFFFFF", 17, "#EAE9F1")
        pane.setMinimumWidth(321)
        pane.setMaximumWidth(405)
        pane.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        body.addWidget(pane, 30)
        self.right = pane
        box = col(pane, (16, 15, 13, 13), 10)
        self.current = Elide("", 16, INK, 600, True)
        box.addWidget(self.current)
        self.caption = Elide("", 12, MUTED, 400, True)
        box.addWidget(self.caption)
        self.tabs = selector(["颜色", "材质", "纹理", "图案"], self.change_page)
        box.addWidget(self.tabs)
        self.stack = QStackedWidget()
        box.addWidget(self.stack, 1)
        self.sliders = {}
        self.pattern_sliders = {}
        for fn in (self.colors, self.materials, self.textures, self.motifs):
            area = scroll()
            self.stack.addWidget(area)
            inside = frame()
            area.setWidget(inside)
            b = col(inside, (1, 2, 9, 5), 10)
            fn(b)
            b.addStretch()
        box.addWidget(rule())
        bar = row(space=4)
        self.copy_btn = mini("复制", self.copy_style, "复制当前网格的完整配色、材质与图案")
        self.paste_btn = mini("粘贴", self.paste_style, "粘贴到所选网格")
        self.paste_btn.setEnabled(False)
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.paste_btn)
        bar.addStretch()
        bar.addWidget(
            btn(
                "恢复原样",
                self.reset_selection,
                "refresh",
                "line",
                32,
                "还原所选部件的底色、材质和图案",
                14,
            )
        )
        box.addLayout(bar)

    def slider(self, layout, k, label, lo=0, hi=100, suffix="%", factor=100, pat=False):
        thing = Slider(label, lo, hi, suffix, factor)
        if pat:
            thing.changed.connect(lambda x: self.change_layer(k, x))
            self.pattern_sliders[k] = thing
        else:
            thing.changed.connect(lambda x: self.mutate({k: x}, k))
            self.sliders[k] = thing
        layout.addWidget(thing)
        return thing

    def colors(self, b):
        line = row(space=6)
        self.preview_chip = color_tile("#FFFFFF", lambda c: self.color_dialog("color", c), 30)
        line.addWidget(self.preview_chip)
        self.hex = QLineEdit("#FFFFFF")
        self.hex.setMaxLength(7)
        self.hex.setMinimumWidth(78)
        self.hex.setAccessibleName("HEX 颜色")
        self.hex.editingFinished.connect(self.on_hex)
        line.addWidget(self.hex, 1)
        self.pick_btn = check_btn("吸色", self.pick_mode, False, "在模型或 UV 图上单击取色")
        line.addWidget(self.pick_btn)
        line.addWidget(btn("", self.keep, "plus", "accent", 33, "收藏颜色", 17))
        b.addLayout(line)
        self.spectrum = Spectrum()
        self.spectrum.changed.connect(lambda c: self.color(c, True))
        b.addWidget(self.spectrum)
        rgb = row(space=6)
        self.rgb = []
        for k in ("R", "G", "B"):
            rgb.addWidget(text(k, 12, MUTED, 600))
            s = QSpinBox()
            s.setRange(0, 255)
            s.setKeyboardTracking(False)
            s.setAccessibleName(k)
            s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            s.setAlignment(CENTER)
            s.setStyleSheet(
                "QSpinBox{background:#F6F6FB;border:1px solid #E9E8F1;border-radius:7px;color:#3D3D54;height:28px;}"
            )
            s.valueChanged.connect(self.on_rgb)
            rgb.addWidget(s, 1)
            self.rgb.append(s)
        b.addLayout(rgb)
        self.slider(b, "strength", "染色强度")
        self.slider(b, "detail", "原图明暗")
        b.addWidget(rule())
        b.addLayout(
            section(
                "精选色板",
                mini("取消染色", lambda: self.mutate({"color": None, "strength": 0.0}, sync=True)),
            )
        )
        sw = grid(b, 7)
        self.swatch_buttons = []
        for j, c in enumerate(SWATCHES):
            tile = color_tile(c, self.color, 25)
            sw.addWidget(tile, j // 8, j % 8, CENTER)
            self.swatch_buttons.append(tile)
        settings_root = Path(
            os.environ.get("COLORFORGE_SETTINGS_DIR")
            or (
                Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
                / "ColorForge"
            )
        )
        self.prefs = QSettings(str(settings_root / "palette.ini"), QSettings.Format.IniFormat)
        raw = self.prefs.value("favorites", "[]")
        try:
            self.favs = [x for x in json.loads(raw) if re.fullmatch("#[0-9a-fA-F]{6}", x)][:24]
        except Exception:
            self.favs = []
        self.history_colors = []
        b.addLayout(section("我的收藏", mini("移除当前色", self.forget)))
        self.star_box = col(space=6)
        b.addLayout(self.star_box)
        b.addLayout(section("最近使用"))
        self.used_box = col(space=6)
        b.addLayout(self.used_box)
        self.palette_lists()

    def materials(self, b):
        b.addLayout(section("材质预设", mini("清除微调", self.reset_material)))
        table = grid(b, 5)
        self.mat_tiles = {}
        for i, k in enumerate(looks.PRESETS):
            t = MaterialCard(k, self.preset)
            table.addWidget(t, i // 4, i % 4)
            self.mat_tiles[k] = t
        b.addWidget(rule())
        b.addLayout(section("反射与高光"))
        self.slider(b, "metallic", "金属度")
        self.slider(b, "roughness", "粗糙度")
        self.slider(b, "specular", "高光亮度", 0, 200)
        self.slider(b, "reflection", "反射强度", 0, 200)
        line = row(space=6)
        line.addWidget(text("高光颜色", 12, "#55566B"))
        line.addStretch()
        self.spec_text = Elide("", 12, DARK)
        line.addWidget(self.spec_text, 1)
        self.spec = color_tile("#FFFFFF", lambda c: self.color_dialog("specular_color", c), 26)
        line.addWidget(self.spec)
        line.addWidget(mini("更换", lambda: self.color_dialog("specular_color", self.spec.hexcolor)))
        b.addLayout(line)
        b.addWidget(text("金属的高光与底色联动。普通着色器使用法线 Alpha 模拟高光。", 12, MUTED, 400, True))
        b.addWidget(rule())
        b.addLayout(section("表面细节"))
        self.slider(b, "grain", "纹理细节")
        self.slider(b, "normal_strength", "法线强度", 0, 200)
        self.slider(b, "ao", "遮蔽强度")
        self.slider(b, "emission", "发光亮度", 0, 300)
        line = row(space=6)
        line.addWidget(text("发光颜色", 12, "#55566B"))
        line.addStretch()
        self.glow = color_tile("#FFFFFF", lambda c: self.color_dialog("glow_color", c), 26)
        line.addWidget(self.glow)
        line.addWidget(
            mini("清除发光", lambda: self.mutate({"glow_color": None, "emission": None}, sync=True))
        )
        b.addLayout(line)
        b.addWidget(
            text(
                "新增发光会使用独立的共用模型。只有转换兼容的普通材质时才需要切换为 True PBR。",
                12,
                MUTED,
                400,
                True,
            )
        )

    def textures(self, b):
        b.addLayout(
            section(
                "平铺材质纹理",
                mini("移除", lambda: self.mutate({"texture": None, "tile_original": None}, sync=True)),
            )
        )
        deck = frame("tPreview", "#F7F6FB", 12)
        line = row(deck, (10, 10, 10, 10), 9)
        self.preview_tile = QLabel()
        self.preview_tile.setFixedSize(62, 62)
        self.preview_tile.setAlignment(CENTER)
        self.preview_tile.setStyleSheet("background:#ECE8FC;border-radius:9px;")
        line.addWidget(self.preview_tile)
        txt = col(space=3)
        self.tile_name = Elide("尚未导入纹理", 13, INK, 600, True)
        txt.addWidget(self.tile_name)
        self.tile_info = Elide("导入单图或一组 PBR 文件", 12, MUTED)
        txt.addWidget(self.tile_info)
        line.addLayout(txt, 1)
        b.addWidget(deck)
        controls = row(space=6)
        self.import_texture = btn("导入纹理", self.pick_texture, "upload", "main", 36)
        controls.addWidget(self.import_texture, 1)
        controls.addWidget(btn("配置通道", lambda: self.channels(True), "layers", "line", 36), 1)
        b.addLayout(controls)
        b.addWidget(
            text("拖入单张底色，或多选成套的底色、法线、粗糙度和金属度等贴图。", 12, MUTED, 400, True)
        )
        use, self.tile_original = switch_line("平铺服装原图", "会重复整张原图，保留透明边界。", False)
        self.tile_original.toggled.connect(self.original_texture)
        b.addLayout(use)
        b.addLayout(
            section(
                "纹理尺寸",
                mini(
                    "复位",
                    lambda: self.mutate(
                        {"texture_scale": 1.0, "texture_angle": 0.0, "texture_strength": 1.0}, sync=True
                    ),
                ),
            )
        )
        self.slider(b, "texture_scale", "纹理缩放", 5, 800)
        self.slider(b, "texture_angle", "旋转", -180, 180, "°", 1)
        self.slider(b, "texture_strength", "纹理强度")
        steps = row(space=4)
        self.zoom_steps = []
        for label, m in [("½ 倍", 0.5), ("原尺寸", 0), ("2 倍", 2)]:
            button = btn(label, lambda m=m: self.zoom_texture(m), kind="accent", h=32)
            steps.addWidget(button, 1)
            self.zoom_steps.append(button)
        b.addLayout(steps)
        b.addWidget(
            text(
                "数值越大，纹样越大、重复越少。所有导入的纹理同步变化，图案和原服装 UV 保持原位。",
                12,
                MUTED,
                400,
                True,
            )
        )
        inv, self.tex_gl = switch_line("纹理使用 OpenGL 法线", "导入前翻转绿色通道", False)
        self.tex_gl.toggled.connect(lambda state: self.mutate({"texture_gl": state}))
        b.addLayout(inv)
        b.addWidget(rule())
        b.addLayout(section("整张 UV 贴图", mini("清空", lambda: self.mutate({"maps": None}, sync=True))))
        self.map_info = Elide("", 12, MUTED)
        b.addWidget(self.map_info)
        b.addWidget(btn("替换贴图与局部蒙版", lambda: self.channels(False), "image", "line", 37))
        line, self.invert = switch_line("反转法线 Y", "对合成法线生效", False)
        self.invert.toggled.connect(lambda state: self.mutate({"invert_y": state}))
        b.addLayout(line)
        b.addWidget(btn("PBR 贴图工具", self.map_tools, "layers", "accent", 36))

    def motifs(self, b):
        b.addLayout(section("添加图案", mini("导入图片", self.import_picture)))
        tiles = grid(b, 5)
        for j, (k, v) in enumerate(patterns.KINDS.items()):
            if k == "image":
                continue
            button = motif(k, self.add_layer)
            button.setToolTip("添加" + v)
            button.setAccessibleName("添加" + v)
            tiles.addWidget(button, j // 6, j % 6)
        b.addWidget(
            text(
                "支持透明 PNG。先选图案，再点模型定位或在 UV 图上拖动。镜像或共用 UV 的位置会同步显示。",
                12,
                MUTED,
                400,
                True,
            )
        )
        b.addWidget(rule())
        self.layer_title = Elide("图案图层", 13, INK, 600)
        toolbox = row(space=2)
        toolbox.addWidget(self.layer_title, 1)
        self.layer_actions = []
        for k, fn, name in [
            ("up", lambda: self.layer_action(1), "上移一层"),
            ("down", lambda: self.layer_action(-1), "下移一层"),
            ("copy", lambda: self.layer_action("clone"), "复制图层"),
            ("close", lambda: self.layer_action("remove"), "删除图层"),
        ]:
            bt = btn("", fn, k, "clean", 28, name, 16)
            toolbox.addWidget(bt)
            self.layer_actions.append(bt)
        b.addLayout(toolbox)
        self.layer_combo = Combo()
        self.layer_combo.currentIndexChanged.connect(self.switch_layer)
        b.addWidget(self.layer_combo)
        self.layer_box = frame()
        inputs = col(self.layer_box, 0, 9)
        b.addWidget(self.layer_box)
        l = row(space=7)
        self.pattern_effect = Combo()
        for k, name in patterns.EFFECTS.items():
            self.pattern_effect.addItem(name, k)
        self.pattern_effect.currentIndexChanged.connect(
            lambda *_: self.change_layer("effect", self.pattern_effect.currentData())
        )
        l.addWidget(self.pattern_effect, 1)
        self.ink = color_tile("#F5C374", lambda c: self.color_dialog("ink", c), 28)
        l.addWidget(self.ink)
        l.addWidget(mini("颜色", lambda: self.color_dialog("ink", self.ink.hexcolor)))
        self.raw_ink = mini("原色", lambda: self.change_layer("color", None, True))
        l.addWidget(self.raw_ink)
        inputs.addLayout(l)
        l = row(space=8)
        self.show_layer = Tick(True)
        self.show_layer.toggled.connect(lambda v: self.change_layer("enabled", v))
        l.addWidget(self.show_layer)
        l.addWidget(text("显示", 12, MUTED))
        l.addStretch()
        self.repeat = Toggle(False)
        self.repeat.toggled.connect(lambda v: self.change_layer("tile", v))
        l.addWidget(text("平铺", 12, MUTED))
        l.addWidget(self.repeat)
        inputs.addLayout(l)
        self.place = check_btn(
            "在模型上定位", self.start_placing, True, "开启后，单击选中形状把当前图案移到该处。"
        )
        inputs.addWidget(self.place)
        self.slider(inputs, "size", "图案大小", 1, 200, pat=True)
        self.slider(inputs, "rotation", "旋转", -360, 360, "°", 1, True)
        self.slider(inputs, "opacity", "不透明度", pat=True)
        self.slider(inputs, "x", "水平位置", 0, 1000, "", 1000, True)
        self.slider(inputs, "y", "垂直位置", 0, 1000, "", 1000, True)
        self.slider(inputs, "aspect", "纵向比例", 10, 500, pat=True)
        inputs.addWidget(btn("移到当前组件中心", self.recenter, "grid", "line", 34))
        self.pattern_help = text(
            "点击上方图标添加第一层图案。不同组件可以使用不同图层。", 12, MUTED, 400, True
        )
        b.addWidget(self.pattern_help)

    def main_style(self):
        return self.v.design["styles"][self.uid]

    def layers(self):
        return self.main_style().get("patterns", [])

    def layer(self):
        layers = self.layers()
        return layers[self.selected_layer] if 0 <= self.selected_layer < len(layers) else None

    def schedule(self, ms=52):
        if self.ready:
            self.paint_timer.start(ms)

    def paint_now(self):
        self.paint_timer.stop()
        try:
            self.canvas.refresh()
            self.stage_err = ""
            self.update_hint()
        except Exception as e:
            self.stage_err = str(e)
            self.hint.showtext("预览失败 · " + str(e))

    def update_hint(self):
        if self.canvas.eyedrop:
            msg = "单击吸取真实底色，忽略描边和灰显效果。"
        elif self.canvas.original:
            msg = "正在对照原 Mod 材质。"
        elif self.canvas.placing:
            msg = "在选中网格上单击定位  ·  切到 UV 可拖动图案"
        elif self.canvas.uv:
            msg = (
                "橙线标出当前组件的 UV 区域  ·  滚轮缩放，拖动查看"
                if self.canvas.outline
                else "滚轮缩放，拖动查看 UV 贴图"
            )
        elif self.canvas.solo:
            msg = "独显当前组件  ·  双击左侧网格可切换"
        else:
            msg = "单击选中  ·  按 Ctrl 多选  ·  滚轮放大  ·  双击复位"
        self.hint.showtext(msg)

    def change_page(self, index):
        if index == 2 and self.ready:
            self.sync()
        self.tabs.setIndex(index)
        self.stack.setCurrentIndex(index)
        self.page = index
        self.canvas.placing = index == 3 and self.place.isChecked() and bool(self.layer())
        if index != 0:
            self.pick_btn.setChecked(False)
        self.canvas.update()
        self.update_hint()

    def mode_changed(self, *args):
        if self.syncing:
            return
        self.push("mode")
        self.a.cfg.pbr_mode = self.pbr.currentData()
        self.sync()
        self.schedule(0)

    def view(self, i):
        self.views.setIndex(i)
        self.canvas.side = i if i < 2 else self.canvas.side
        self.canvas.uv = i == 2
        self.canvas.fit()
        self.light.setEnabled(i != 2 and self.canvas.mode == "lit")
        self.schedule(0)

    def light_changed(self, *args):
        if self.syncing:
            return
        self.canvas.rotation = self.light.value()
        self.canvas.mode = self.channel.currentData()
        self.light.setEnabled(not self.canvas.uv and self.canvas.mode == "lit")
        self.schedule()

    def compare(self, val):
        self.canvas.original = val
        self.schedule(0)

    def theme(self):
        self.canvas.dark = not self.canvas.dark
        self.canvas.update()

    def pick_mode(self, val):
        self.canvas.eyedrop = val
        self.canvas.update()
        self.update_hint()

    def apply_sample(self, c):
        self.pick_btn.setChecked(False)
        self.color(c)
        self.before.setChecked(False)

    def on_hit(self, uid, uv):
        if self.canvas.placing and uid in self.selection and self.layer():
            self.set_position(*uv)
            return
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier:
            ids = list(self.selection)
            if uid in ids and len(ids) > 1:
                ids.remove(uid)
            elif uid not in ids:
                ids.append(uid)
            self.choose(ids)
        else:
            self.choose([uid])

    def search(self, value):
        value = value.casefold().strip()
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            found = False
            for j in range(parent.childCount()):
                child = parent.child(j)
                v = value in (child.toolTip(0) + " " + parent.text(0)).casefold()
                child.setHidden(not v)
                found = found or v
            parent.setHidden(not found)
            if value and found:
                parent.setExpanded(True)

    def tree_change(self):
        if self.syncing or not self.ready:
            return
        ids = list(
            dict.fromkeys(
                uid for n in self.tree.selectedItems() for uid in n.data(0, Qt.ItemDataRole.UserRole)
            )
        )
        if ids:
            self.choose(ids, tree=False)
        elif self.selection:
            # Never leave an invisible stale edit target after Ctrl-clicking the final row.
            self.syncing = True
            try:
                for uid in self.selection:
                    self.route[uid].setSelected(True)
            finally:
                self.syncing = False

    def choose(self, ids, tree=True, first=False):
        ids = list(dict.fromkeys(u for u in ids if u in self.route))
        if not ids:
            return
        self.syncing = True
        try:
            self.uid = ids[0]
            self.selection = ids
            self.selected_layer = max(0, len(self.layers()) - 1)
            self.last = (None, 0)
            if tree:
                self.filter_edit.clear()
                self.tree.clearSelection()
                for u in ids:
                    node = self.route[u]
                    node.setSelected(True)
                    if len(ids) <= 6:
                        node.parent().setExpanded(True)
                self.tree.scrollToItem(self.route[self.uid])
            hidden = not any(u in self.wardrobe.projection.visible for u in ids)
            if hidden and not self.solo.isChecked() and self.wardrobe.views:
                self.solo.setChecked(True)
            self.canvas.isolate(ids if self.solo.isChecked() else [])
            if not self.canvas.uv and self.canvas.projection.views:
                hits = [sum(len(ix) for u, ix, _ in v if u in ids) for v in self.canvas.projection.views]
                if hits[self.canvas.side] == 0 and max(hits) > 0:
                    self.canvas.side = hits.index(max(hits))
                    self.views.setIndex(self.canvas.side)
        finally:
            self.syncing = False
        self.sync()
        self.schedule(0)

    def isolate(self, val):
        if self.syncing:
            return
        self.canvas.isolate(self.selection if val else [])
        self.schedule(0)

    def set_border(self, val):
        self.canvas.outline = val
        self.tree.set_outline(val)
        self.schedule(0)

    def refresh_chips(self, ids):
        for u in ids:
            s = looks.expanded(self.v.design["styles"][u])
            self.route[u].setIcon(0, paint_chip(s.get("color", "#DCD9E9") if s["strength"] else "#DCD9E9"))

    def sync(self):
        self.syncing = True
        try:
            s = self.main_style()
            st = looks.expanded(s)
            t = self.a.slots[self.uid]
            count = len(self.selection)
            name = self.route[self.uid].text(0) if count == 1 else f"已选 {count} 个网格"
            self.current.showtext(name)
            self.caption.showtext(
                (t.label if count == 1 else "批量编辑")
                + "   ·   "
                + target_info(t, self.a.cfg.pbr_mode)
                + "   ·   "
                + looks.PRESETS[st["preset"]][0]
            )
            self.selcount.showtext(f"选中 {count} / {len(self.available)}   ·   Ctrl 多选")
            self.undo_button.setEnabled(bool(self.history))
            self.redo_button.setEnabled(bool(self.future))
            self.pbr.setCurrentIndex(self.pbr.findData(self.a.cfg.pbr_mode))
            c = st.get("color", "#FFFFFF")
            self.set_color_widgets(c)
            self.spec.setColor(st["specular_color"])
            self.spec_text.showtext(st["specular_color"])
            self.glow.setColor(st["glow_color"])
            for k, v in self.mat_tiles.items():
                v.setChecked(st["preset"] == k)
            for k, sl in self.sliders.items():
                val = st.get(k)
                if (
                    k == "emission"
                    and k not in s
                    and not (t.sh.shader == 2 or any("glow" in st[cat] for cat in ("maps", "texture")))
                ):
                    val = 0.0
                if val is None:
                    val = 0.55 if k == "roughness" else 0.0
                sl.set(val)
                sl.setToolTip("跟随原贴图。移动滑块后覆盖原值。" if st.get(k) is None else "")
            tex = st["texture"]
            self.tex_gl.setChecked(st.get("texture_gl", False))
            self.invert.setChecked(st["invert_y"])
            self.map_info.showtext("、".join(LABELS[k] for k in st["maps"]) or "当前使用服装原图")
            self.tile_original.setChecked(st.get("tile_original", False))
            self.tile_original.setEnabled(not tex)
            self.tile_original.setToolTip(
                "先移除导入纹理即可平铺原图。" if tex else "原图可能包含多个 UV 区域，缩放后请检查接缝。"
            )
            active = bool(tex or st.get("tile_original") or st["grain"])
            for k in ("texture_scale", "texture_angle"):
                self.sliders[k].setEnabled(active)
            self.sliders["texture_strength"].setEnabled(bool(tex or st.get("tile_original")))
            for button in self.zoom_steps:
                button.setEnabled(active)
            if tex:
                path = Path(tex.get("base") or next(iter(tex.values())))
                self.tile_name.showtext(path.name)
                self.tile_info.showtext("  ·  ".join(LABELS[k] for k in tex))
                try:
                    self.preview_tile.setPixmap(pp(self.a.artist.read(path, (62, 62), True)))
                except Exception:
                    self.preview_tile.setPixmap(pic("image", ACCENT, 24))
            else:
                if st.get("tile_original"):
                    self.preview_tile.setPixmap(
                        pp(self.a.artist.read(self.a.assets.texture(t.base), (62, 62)))
                    )
                    self.tile_name.showtext(Path(t.base).name)
                    self.tile_info.showtext("原图平铺  ·  注意 UV 接缝")
                else:
                    self.preview_tile.setPixmap(pic("grid", ACCENT, 24))
                    self.tile_name.showtext(
                        looks.PRESETS[st["preset"]][0] + " · 内置纹理" if st["grain"] else "尚未导入纹理"
                    )
                    self.tile_info.showtext(
                        "可调纹理尺寸和角度" if st["grain"] else "可导入纹理或开启原图平铺"
                    )
            self.sync_layers()
        finally:
            self.syncing = False
        self.update_hint()

    def sync_layers(self):
        old = self.syncing
        self.syncing = True
        try:
            stack = self.layers()
            n = len(stack)
            self.selected_layer = max(0, min(n - 1, self.selected_layer))
            self.layer_combo.clear()
            for j, x in reversed(list(enumerate(stack))):
                label = Path(x["image"]).name if x["kind"] == "image" else patterns.KINDS[x["kind"]]
                self.layer_combo.addItem(
                    f"{j + 1:02d}   {label}" + ("  ·  隐藏" if not x.get("enabled", True) else ""), j
                )
            self.layer_title.showtext(f"图案图层   {n}")
            self.layer_combo.setVisible(bool(n))
            self.layer_box.setVisible(bool(n))
            self.pattern_help.setVisible(not n)
            for j, but in enumerate(self.layer_actions):
                but.setEnabled(
                    n > 0
                    and (j != 0 or self.selected_layer + 1 < n)
                    and (j != 1 or self.selected_layer > 0)
                )
            self.canvas.placing = self.page == 3 and self.place.isChecked() and n > 0
            if n:
                self.layer_combo.setCurrentIndex(self.layer_combo.findData(self.selected_layer))
                info = {**patterns.DEFAULT, **self.layer()}
                for k, sl in self.pattern_sliders.items():
                    sl.set(info[k])
                self.ink.setColor(info.get("color", "#FFFFFF"))
                self.pattern_effect.setCurrentIndex(self.pattern_effect.findData(info["effect"]))
                self.repeat.setChecked(info["tile"])
                self.show_layer.setChecked(info["enabled"])
        finally:
            self.syncing = old
        self.canvas.update()

    def snapshot(self):
        return (deepcopy(self.v.design), self.a.cfg.pbr_mode, list(self.selection), self.selected_layer)

    def push(self, key=None):
        now = time.monotonic()
        marker = (key, tuple(self.selection), self.selected_layer) if key else None
        if not marker or self.last[0] != marker or now - self.last[1] > 0.65:
            self.history.append(self.snapshot())
            self.history = self.history[-55:]
        self.last = (marker, now)
        self.future.clear()
        self.undo_button.setEnabled(True)
        self.redo_button.setEnabled(False)

    def restore(self, source, dest):
        if not source:
            return
        dest.append(self.snapshot())
        self.v.design, self.a.cfg.pbr_mode, selection, layer = source.pop()
        self.refresh_chips(self.available)
        self.choose(selection)
        self.selected_layer = layer
        self.sync()
        self.schedule(0)

    def undo(self):
        self.restore(self.history, self.future)

    def redo(self):
        self.restore(self.future, self.history)

    def mutate(self, changes, key=None, sync=False):
        if self.syncing or not self.ready:
            return
        self.push(key)
        for u in self.selection:
            s = self.v.design["styles"][u]
            for k, x in changes.items():
                if x is None:
                    s.pop(k, None)
                else:
                    s[k] = deepcopy(x)
        if set(changes) & {"color", "strength", "preset"}:
            self.refresh_chips(self.selection)
        if self.before.isChecked():
            self.before.setChecked(False)
        if sync:
            self.sync()
        self.schedule()

    def copy_style(self):
        self.clip = deepcopy(self.main_style())
        self.paste_btn.setEnabled(True)
        self.hint.showtext("已复制当前网格的颜色、材质、纹理与图案。")

    def set_styles(self, style):
        self.push()
        for u in self.selection:
            self.v.design["styles"][u] = deepcopy(style)
        self.refresh_chips(self.selection)
        self.sync()
        self.schedule()

    def paste_style(self):
        self.set_styles(self.clip)

    def reset_selection(self):
        self.set_styles({})

    def palette_lists(self):
        for box, colors, empty in [
            (self.star_box, self.favs, "点色值旁的 ＋ 收藏当前色。"),
            (self.used_box, self.history_colors, "最近使用的颜色会显示在这里。"),
        ]:
            clear(box)
            if not colors:
                box.addWidget(text(empty, 12, MUTED))
                continue
            gridbox = grid(box, 6)
            for i, c in enumerate(colors[:24]):
                bt = color_tile(c, self.color, 25)
                gridbox.addWidget(bt, i // 8, i % 8, CENTER)
            for j in range(8):
                gridbox.setColumnStretch(j, 1)

    def recent(self):
        c = self.preview_chip.hexcolor
        self.history_colors = ([c] + [x for x in self.history_colors if x != c])[:8]
        self.palette_lists()

    def save_favs(self):
        self.prefs.setValue("favorites", json.dumps(self.favs))
        self.prefs.sync()
        self.palette_lists()
        if self.prefs.status() != QSettings.Status.NoError:
            self.hint.showtext("色板暂时只在本次编辑可用，请检查本机设置目录。")

    def keep(self):
        c = self.preview_chip.hexcolor
        self.favs = ([c] + [x for x in self.favs if x != c])[:24]
        self.save_favs()
        self.hint.showtext("已收藏 " + c)

    def forget(self):
        c = self.preview_chip.hexcolor
        self.favs = [x for x in self.favs if x != c]
        self.save_favs()

    def set_color_widgets(self, c, from_spectrum=False):
        old = self.syncing
        self.syncing = True
        self.hex.setText(c)
        self.preview_chip.setColor(c)
        if not from_spectrum:
            self.spectrum.set(c)
        for spin, num in zip(self.rgb, QColor(c).getRgb()):
            spin.setValue(num)
        self.syncing = old

    def color(self, c, from_spectrum=False):
        if self.syncing:
            return
        self.set_color_widgets(c, from_spectrum)
        change = {"color": c}
        if not self.sliders["strength"].value():
            change["strength"] = 1.0
            self.sliders["strength"].set(1.0)
        self.mutate(change, "color")
        self.save_timer.start(550)

    def on_hex(self):
        if self.syncing:
            return
        s = "#" + self.hex.text().lstrip("#").upper()
        if re.fullmatch("#[0-9A-F]{6}", s):
            if s != self.preview_chip.hexcolor or self.main_style().get("color") != s:
                self.color(s)
        else:
            self.hex.setText(self.preview_chip.hexcolor)
            self.hint.showtext("请填写 6 位十六进制颜色，例如 #5F489C。")

    def on_rgb(self, *args):
        if not self.syncing:
            self.color("#%02X%02X%02X" % tuple(entry.value() for entry in self.rgb))

    def color_dialog(self, k, c):
        value = named_color(self, c)
        if value:
            if k == "ink":
                self.change_layer("color", value, True)
            elif k == "color":
                self.color(value)
            else:
                self.mutate({k: value}, sync=True)

    def reset_material(self):
        self.mutate(
            {
                k: None
                for k in [
                    "roughness",
                    "metallic",
                    "specular",
                    "reflection",
                    "specular_color",
                    "ao",
                    "normal_strength",
                    "grain",
                ]
            },
            sync=True,
        )

    def preset(self, k):
        if self.syncing:
            return
        changes = {
            k: None
            for k in [
                "roughness",
                "metallic",
                "specular",
                "reflection",
                "ao",
                "normal_strength",
                "grain",
                "specular_color",
            ]
        }
        changes["preset"] = k
        if k in ("gold", "silver", "rose_gold", "bronze", "steel", "mirror"):
            changes.update(color=looks.PRESETS[k][5], strength=1.0)
        self.mutate(changes, sync=True)

    def original_texture(self, val):
        if not self.syncing:
            self.mutate({"tile_original": bool(val), "texture": None}, sync=True)

    def zoom_texture(self, factor):
        old = self.sliders["texture_scale"].value()
        self.mutate(
            {"texture_scale": round(min(8.0, max(0.05, factor * old)), 2) if factor else 1.0}, sync=True
        )

    def channels(self, tiles):
        k = "texture" if tiles else "maps"
        d = ChannelDialog(self, self.main_style().get(k, {}), tiles)
        if d.exec():
            if tiles:
                self.set_texture(d.mapping)
            else:
                self.mutate({"maps": d.mapping or None}, sync=True)
        d.deleteLater()

    def map_tools(self):
        dialog = MapStudio(self, self.a.cfg.output)
        dialog.exec()
        dialog.deleteLater()

    def pick_texture(self):
        paths = QFileDialog.getOpenFileNames(self, "导入一张或成套材质纹理", "", IMAGES)[0]
        if paths:
            self.load_texture(paths)

    def load_texture(self, paths):
        try:
            files = fabric.classify(paths)
            for p in files.values():
                rgba(Path(p))
            self.set_texture(files)
        except Exception as e:
            message(self, "请检查纹理文件", str(e))

    def set_texture(self, files):
        changes = {"texture": files or None, "tile_original": None}
        if "base" in files and files.get("base") != self.main_style().get("texture", {}).get("base"):
            changes.update(strength=0.0)
        if "normal" in files:
            changes["texture_gl"] = bool(
                re.search(r"(nor|normal)[_-]?gl", Path(files["normal"]).stem, re.I)
            )
        self.mutate(changes, sync=True)
        self.change_page(2)
        if "base" in files:
            self.hint.showtext("已导入纹理。需要再染色时，可在颜色页调整染色强度。")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(
            Path(x.toLocalFile()).suffix.lower() in looks.EXT for x in e.mimeData().urls()
        ):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [
            x.toLocalFile()
            for x in e.mimeData().urls()
            if x.isLocalFile() and Path(x.toLocalFile()).suffix.lower() in looks.EXT
        ]
        if self.page == 3:
            for path in paths:
                self.add_layer("image", path)
        elif paths:
            self.load_texture(paths)
        e.acceptProposedAction()

    def set_position(self, x, y):
        self.change_patterns({"x": round(float(x), 5), "y": round(float(y), 5)}, "position")
        self.pattern_sliders["x"].set(x)
        self.pattern_sliders["y"].set(y)

    def start_placing(self, state):
        self.canvas.placing = state and self.page == 3 and bool(self.layer())
        self.canvas.update()
        self.update_hint()

    def switch_layer(self, index):
        if self.syncing or index < 0:
            return
        self.selected_layer = self.layer_combo.itemData(index)
        self.sync_layers()

    def change_patterns(self, updates, key=None):
        if self.syncing or not self.layer():
            return
        self.push(key)
        i = self.selected_layer
        depth = len(self.layers()) - 1 - i
        for u in self.selection:
            s = self.v.design["styles"][u]
            seq = s.get("patterns", [])
            index = len(seq) - 1 - depth
            if index < 0:
                continue
            for k, x in updates.items():
                if x is None:
                    seq[index].pop(k, None)
                else:
                    seq[index][k] = x
        self.before.setChecked(False)
        self.schedule()

    def change_layer(self, key, value, sync=False):
        if self.syncing or not self.layer():
            return
        self.change_patterns({key: value}, "pattern_" + key)
        if sync or key == "enabled":
            self.sync_layers()

    def recenter(self):
        self.set_position(*self.canvas.position(self.uid))

    def import_picture(self):
        name = QFileDialog.getOpenFileName(self, "选择图案图片，建议透明 PNG", "", IMAGES)[0]
        if name:
            self.add_layer("image", name)

    def add_layer(self, k, path=None):
        if any(len(self.v.design["styles"][u].get("patterns", [])) >= 32 for u in self.selection):
            message(self, "图层已满", "每个组件最多可叠加 32 层图案。")
            return
        layer = dict(kind=k, size=0.155, opacity=1.0, tile=False, effect="ink")
        if path:
            try:
                layer["image"] = looks.image_path(path)
                rgba(Path(layer["image"]))
            except Exception as e:
                message(self, "图案无法导入", str(e))
                return
        else:
            layer["color"] = "#DCA957"
            if k in ("stripe", "dots", "diamond", "check"):
                layer.update(tile=True, size=0.075)
        self.push()
        # Align selected components by depth from the top of each layer stack.
        self.selected_layer = len(self.layers())
        for u in self.selection:
            seq = self.v.design["styles"][u].setdefault("patterns", [])
            x, y = self.canvas.position(u)
            seq.append(dict(layer, x=x, y=y))
        self.place.setChecked(True)
        self.before.setChecked(False)
        self.sync_layers()
        self.change_page(3)
        self.schedule(0)

    def layer_action(self, op):
        if not self.layer():
            return
        i = self.selected_layer
        if op == "clone" and any(
            len(self.v.design["styles"][u].get("patterns", [])) >= 32 for u in self.selection
        ):
            message(self, "图层已满", "每个组件最多支持 32 层。")
            return
        self.push()
        depth = len(self.layers()) - 1 - i
        for u in self.selection:
            s = self.v.design["styles"][u]
            seq = s.get("patterns", [])
            i = len(seq) - 1 - depth
            if i < 0:
                continue
            if op == "remove":
                seq.pop(i)
                if not seq:
                    s.pop("patterns")
            elif op == "clone":
                dup = deepcopy(seq[i])
                dup["x"] = (dup.get("x", 0.5) + 0.025) % 1.0
                seq.insert(i + 1, dup)
            elif 0 <= i + op < len(seq):
                seq[i], seq[i + op] = seq[i + op], seq[i]
        if op == "clone":
            self.selected_layer += 1
        elif isinstance(op, int):
            self.selected_layer += op
        self.sync_layers()
        self.schedule(0)
        self.update_hint()

    def apply(self):
        name = self.name.text().strip()
        if not name or any(self.a.labels[v.uid] == name for v in self.a.variants if v.uid != self.base.uid):
            message(self, "方案名称不可用", "请填写一个与其他方案不同的名称。")
            return
        try:
            row = {"name": name, **self.v.design}
            compiled = looks.compile_look(self.a, row)
            from studio.paint import glowing

            for u, s in compiled["styles"].items():
                if u not in self.route:
                    continue
                sh = self.a.slots[u].sh
                if (
                    glowing(s)
                    and sh.shader not in (0, 2)
                    and not (sh.can_convert and self.a.cfg.pbr_mode == "convert")
                ):
                    raise Problem(
                        "网格 " + sh.name + " 无法在当前模式新增发光。请清除发光或选择转换兼容的 True PBR。"
                    )
        except Exception as e:
            message(self, "请检查方案", str(e))
            return
        self.base.design = compiled
        self.a.labels[self.base.uid] = name
        self.base.key = name
        self.base.name = name
        looks.refresh(self.a, self.base)
        self.finish()
        self.accept()

    def finish(self):
        self.paint_timer.stop()
        self.save_timer.stop()
        self.canvas.dispose()

    def reject(self):
        self.a.cfg.pbr_mode = self.original_mode
        self.finish()
        super().reject()
