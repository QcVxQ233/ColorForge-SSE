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
        self.field = Elide("未指定", 12, MUTED, 500, True)
        line.addWidget(self.field, 1)
        self.pick_button = btn("", self.pick, "folder", "line", 31, "选择" + self.title.text(), 15)
        self.clear_button = btn("", lambda: self.assign(""), "close", "clean", 27, "清除", 14)
        line.addWidget(self.pick_button)
        line.addWidget(self.clear_button)
        self.assign("", False)

    def pick(self):
        fn = QFileDialog.getOpenFileName(self, "选择" + self.title.text(), self.path, IMAGES)[0]
        if fn:
            self.assign(fn)

    def assign(self, path, emit=True):
        if path and emit:
            try:
                looks.image_path(path)
                rgba(Path(path))
            except Exception as e:
                message(self, "无法读取贴图", str(e))
                return
        self.path = path
        self.field.showtext(Path(path).name if path else "未指定")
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
            "导入材质纹理" if tiles else "替换 UV 贴图",
            "成套纹理使用同一缩放与旋转。底色保留服装的透明边界。"
            if tiles
            else "整张贴图使用原服装 UV。蒙版白色生效，黑色保留原样。",
            540,
            678,
        )
        self.tiles = tiles
        self.fields = {}
        line = row(space=8)
        line.addWidget(btn("批量导入", self.batch, "upload", "accent", 35))
        line.addStretch()
        line.addWidget(btn("全部清空", self.clear_all, kind="quiet", h=34))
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
        self.hint = Elide("双击通道行可单独指定文件", 12, MUTED)
        self.root.addWidget(self.hint)
        self.footer("应用纹理" if tiles else "应用贴图", save=self.confirm)

    def set_channel(self, k, path):
        if k in ("rmaos", "orm") and path and self.tiles:
            self.fields["orm" if k == "rmaos" else "rmaos"].assign("", False)

    def clear_all(self):
        for w in self.fields.values():
            w.assign("", False)

    def batch(self):
        names = QFileDialog.getOpenFileNames(self, "选择一张或一组材质贴图", "", IMAGES)[0]
        if names:
            self.load(names)

    def load(self, names):
        try:
            assigned = fabric.classify(names)
            if not self.tiles and "orm" in assigned:
                raise Problem("这里使用 RMAOS，可先在 PBR 工具拆分 ORM 后导入。")
            for p in assigned.values():
                rgba(Path(p))
            for k, p in assigned.items():
                self.fields[k].assign(p, False)
                self.set_channel(k, p)
            self.hint.showtext("已匹配 " + str(len(assigned)) + " 张，可单独更换。")
        except Exception as exc:
            message(self, "请检查材质文件", str(exc))

    def confirm(self):
        self.mapping = {k: w.path for k, w in self.fields.items() if w.path}
        self.accept()


class MapStudio(Panel):
    def __init__(self, parent, output):
        super().__init__(
            parent, "PBR 贴图工具", "可独立处理图片。通道图按线性数据读取，保留独立的高光通道。", 668, 790
        )
        self.setMinimumSize(550, 556)
        self.busy = False
        self.result = None
        self.pending = queue.Queue()
        self.cancel = threading.Event()
        self.tabs = selector(["拆分贴图", "合并通道", "生成材质"], self.switch)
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
            self.res.addItem(size_text(n) if n else "跟随输入尺寸", n)
        common.addWidget(self.res, 1)
        box.addLayout(common)
        self.desc = Elide("", 12, DARK)
        box.addWidget(self.desc)
        self.source = MapRow("源贴图")
        box.addWidget(self.source)
        self.surface = {}
        self.stack = QStackedWidget()
        blank = QWidget()
        empty = col(blank, 0, 9)
        for chan, color, name in [
            ("R", "#C74865", "粗糙度"),
            ("G", "#28886F", "金属度"),
            ("B", "#467CDC", "环境遮蔽"),
            ("A", "#7357C6", "介电高光"),
        ]:
            panel = frame("mapkey", "#F8F7FC", 12)
            line = row(panel, (15, 11, 16, 11), 14)
            line.addWidget(text(chan, 18, color, 700))
            line.addWidget(text(name, 13, INK, 600))
            line.addStretch()
            line.addWidget(text("PNG    /    灰度", 12, MUTED))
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
            l = Slider("常数")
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
        self.n = Slider("法线强度", 0, 200)
        self.n.set(1.0)
        tools.addWidget(self.n)
        self.luminance = Slider("发光亮度", 0, 300)
        self.luminance.set(1.0)
        tools.addWidget(self.luminance)
        opt, self.invert = switch_line("反转法线绿色通道", "OpenGL 法线转为 DirectX 方向", False)
        tools.addLayout(opt)
        tools.addStretch()
        self.stack.addWidget(surfacepage)
        box.addWidget(self.stack)
        line, self.dds = switch_line("同时输出 DDS", "BC7 及完整 mip 链，另附无损 PNG。", True)
        self.dds_box = frame()
        self.dds_box.setLayout(line)
        box.addWidget(self.dds_box)
        box.addStretch()
        folder = row(space=7)
        self.out = QLineEdit(output)
        self.out.setPlaceholderText("选择输出父目录…")
        folder.addWidget(self.out, 1)
        folder.addWidget(btn("", self.pick_out, "folder", "line", 36, "选择输出位置"))
        self.root.addLayout(folder)
        self.status = Elide("会在输出位置新建独立目录。", 12, MUTED)
        self.root.addWidget(self.status)
        self.footer("开始处理", btn("打开结果", self.open_result, "folder", "quiet", 34), self.start)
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
        self.source.title.setText("底色" if index == 2 else "源贴图")
        self.desc.showtext(
            "R 粗糙度   ·   G 金属度   ·   B 环境遮蔽   ·   A 介电高光"
            if istrue
            else "R 环境遮蔽   ·   G 粗糙度   ·   B 金属度   ·   A 不使用"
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
        p = QFileDialog.getExistingDirectory(self, "选择贴图输出位置", self.out.text())
        if p:
            self.out.setText(p)

    def open_result(self):
        if self.result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.result["directory"]))
        else:
            self.status.showtext("处理完成后可以打开输出文件夹。")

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
        self.status.showtext("准备通道数据…")

        def check():
            if self.cancel.is_set():
                raise Cancelled("操作已取消")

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
                    message(self, "贴图处理失败", data)
            else:
                self.result = data
                self.status.showtext("校验通过   ·   " + data["directory"])

    def reject(self):
        if self.busy:
            self.cancel.set()
            self.status.showtext("正在停止…")
            return
        super().reject()

    def closeEvent(self, e):
        if self.busy:
            self.cancel.set()
            e.ignore()
        else:
            super().closeEvent(e)
