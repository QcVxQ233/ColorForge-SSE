"""Native controls for the local material editor."""

from functools import lru_cache
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, Signal, QRectF, QPointF, QSize
from PySide6.QtGui import QPainter, QColor, QPen, QLinearGradient, QIcon
from PySide6.QtWidgets import (
    QWidget,
    QPushButton,
    QSlider,
    QSpinBox,
    QColorDialog,
    QGridLayout,
    QSizePolicy,
)
from ui_kit import row, frame, text, qfont, pp, INK, ACCENT, HAND, CENTER
from studio.looks import PRESETS
from studio.patterns import symbol

IMAGES = "Texture images (*.png *.dds *.tga *.webp *.jpg *.jpeg *.bmp *.tiff *.tif)"
LABELS = {
    "base": "Base color",
    "normal": "Normal",
    "roughness": "Roughness",
    "metallic": "Metallic",
    "ao": "Occlusion",
    "specular": "Specular",
    "glow": "Emission",
    "mask": "Tint mask",
    "rmaos": "RMAOS",
    "orm": "ORM",
}
SWATCHES = [
    "#FFFFFF",
    "#E6E6EB",
    "#C4C6D4",
    "#888C9E",
    "#515365",
    "#2B2B39",
    "#171822",
    "#09090F",
    "#FFD8D5",
    "#F28795",
    "#CA465E",
    "#922945",
    "#711E35",
    "#F6A555",
    "#DEA74F",
    "#F9DA8D",
    "#E0F4C3",
    "#99CB8E",
    "#227E60",
    "#155653",
    "#71DAD9",
    "#2B9EB5",
    "#4588E1",
    "#223D79",
    "#DBD3FF",
    "#A58DF1",
    "#7153C7",
    "#4F327E",
    "#873580",
    "#E679BB",
    "#FFDDEB",
    "#F5E8D1",
]


def section(label, action=None):
    layout = row(space=6)
    layout.addWidget(text(label, 14, INK, 600))
    layout.addStretch()
    if action:
        layout.addWidget(action)
    return layout


def selector(labels, fn, value=0):
    panel = frame("switch", "#F0F0F6", 11)
    bar = row(panel, 3, 3)
    panel.buttons = []

    def sync(i):
        for j, b in enumerate(panel.buttons):
            b.setChecked(i == j)

    panel.setIndex = sync

    def pick(i):
        sync(i)
        fn(i)

    for i, label in enumerate(labels):
        b = QPushButton(label)
        b.setCursor(HAND)
        b.setCheckable(True)
        b.setAutoDefault(False)
        b.setFixedHeight(31)
        b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        b.setStyleSheet(
            "QPushButton{background:transparent;color:#6B6B82;border:0px;border-radius:8px;font-size:13px;font-weight:500;} QPushButton:hover{color:#644BD3;} QPushButton:checked{background:white;color:#5C46CF;font-weight:600;} QPushButton:disabled{color:#B2B1C3;}"
        )
        b.clicked.connect(lambda checked=False, i=i: pick(i))
        bar.addWidget(b, 1)
        panel.buttons.append(b)
    sync(value)
    return panel


def named_color(parent, current, title="Select color"):
    c = QColorDialog.getColor(
        QColor(current), parent, title, QColorDialog.ColorDialogOption.DontUseNativeDialog
    )
    return c.name().upper() if c.isValid() else None


def color_tile(color, fn, diameter=26):
    b = QPushButton()
    b.setFixedSize(diameter, diameter)
    b.setCursor(HAND)
    b.setAutoDefault(False)

    def change(hexcolor):
        b.hexcolor = hexcolor
        b.setToolTip(hexcolor)
        b.setAccessibleName(hexcolor)
        b.setStyleSheet(
            "QPushButton{background:"
            + hexcolor
            + ";border-radius:"
            + str(diameter // 2)
            + "px;border:1px solid rgba(40,32,60,32);} QPushButton:hover{border:2px solid #A194E4;} QPushButton:pressed{border:3px solid white;}"
        )

    b.setColor = change
    change(color)
    b.clicked.connect(lambda flag=False: fn(b.hexcolor))
    return b


def grid(box, space=7):
    g = QGridLayout()
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(space)
    g.setVerticalSpacing(space)
    box.addLayout(g)
    return g


class Track(QSlider):
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        w = self.width()
        f = (self.value() - self.minimum()) / max(1, self.maximum() - self.minimum())
        x = 8 + f * (w - 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#EAE8F4"))
        p.drawRoundedRect(QRectF(5, y - 2.25, w - 10, 4.5), 2.2, 2.2)
        tint = "#7762E4" if self.isEnabled() else "#C3C1D2"
        p.setBrush(QColor(tint))
        p.drawRoundedRect(QRectF(5, y - 2.25, max(3, x - 4), 4.5), 2.2, 2.2)
        if self.isSliderDown() or self.hasFocus():
            p.setBrush(QColor(118, 87, 226, 45))
            p.drawEllipse(QPointF(x, y), 9, 9)
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor(tint), 2.0))
        p.drawEllipse(QPointF(x, y), 5.5, 5.5)
        p.end()

    def adjust_to(self, e):
        f = min(1.0, max(0.0, (e.position().x() - 8) / max(1.0, self.width() - 16)))
        self.setValue(round(self.minimum() + f * (self.maximum() - self.minimum())))
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.adjust_to(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.adjust_to(e)

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.adjust_to(e)
            self.setSliderDown(False)
            self.update()

    def wheelEvent(self, e):
        e.ignore()


class Slider(QWidget):
    changed = Signal(float)

    def __init__(self, label, lo=0, hi=100, suffix="%", factor=100, parent=None):
        super().__init__(parent)
        self.factor = factor
        bar = row(self, 0, 7)
        self.name = text(label, 12, "#55566B", 500)
        self.name.setMinimumWidth(55)
        bar.addWidget(self.name)
        self.line = Track(Qt.Orientation.Horizontal)
        self.line.setRange(lo, hi)
        self.line.setCursor(HAND)
        self.line.setAccessibleName(label)
        self.line.setMinimumHeight(22)
        bar.addWidget(self.line, 1)
        self.spin = QSpinBox()
        self.spin.setRange(lo, hi)
        self.spin.setSuffix(suffix)
        self.spin.setFixedSize(58, 27)
        self.spin.setKeyboardTracking(False)
        self.spin.setAccessibleName(label)
        self.spin.setAlignment(CENTER)
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setStyleSheet(
            "QSpinBox{background:#F4F3F9;border:1px solid #EDEBF4;color:#403F58;border-radius:7px;font-size:12px;}QSpinBox:focus{border-color:#9F86EA;}"
        )
        bar.addWidget(self.spin)
        self.line.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self.receive)

    def receive(self, i):
        self.line.setValue(i)
        self.changed.emit(i / self.factor)

    def set(self, v):
        self.spin.blockSignals(True)
        self.line.blockSignals(True)
        self.spin.setValue(round(v * self.factor))
        self.line.setValue(self.spin.value())
        self.spin.blockSignals(False)
        self.line.blockSignals(False)

    def value(self):
        return self.spin.value() / self.factor


class Spectrum(QWidget):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.h = 0.71
        self.s = 0.51
        self.v = 0.91
        self.setMinimumHeight(130)
        self.setFixedHeight(154)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.track = None
        self.setAccessibleName("Saturation, value and hue")

    def set(self, color):
        c = QColor(color)
        if c.hsvHueF() >= 0:
            self.h = c.hsvHueF()
        self.s = c.hsvSaturationF()
        self.v = c.valueF()
        self.update()

    def rects(self):
        return QRectF(4, 4, self.width() - 8, self.height() - 36), QRectF(
            5, self.height() - 21, self.width() - 10, 12
        )

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, hue = self.rects()
        p.setPen(Qt.PenStyle.NoPen)
        sat = QLinearGradient(rect.topLeft(), rect.topRight())
        sat.setColorAt(0, QColor("white"))
        sat.setColorAt(1, QColor.fromHsvF(self.h, 1.0, 1.0))
        dark = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        dark.setColorAt(0, QColor(0, 0, 0, 0))
        dark.setColorAt(1, QColor(0, 0, 0))
        for g in (sat, dark):
            p.setBrush(g)
            p.drawRoundedRect(rect, 10, 10)
        rainbow = QLinearGradient(hue.topLeft(), hue.topRight())
        for i in range(7):
            rainbow.setColorAt(i / 6, QColor.fromHsvF(i / 6, 1.0, 1.0))
        p.setBrush(rainbow)
        p.drawRoundedRect(hue, 6, 6)
        for x, y in [
            (rect.left() + self.s * rect.width(), rect.top() + (1 - self.v) * rect.height()),
            (hue.left() + hue.width() * self.h, hue.center().y()),
        ]:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(23, 18, 38, 138), 4))
            p.drawEllipse(QPointF(x, y), 6, 6)
            p.setPen(QPen(QColor("white"), 2.25))
            p.drawEllipse(QPointF(x, y), 6, 6)
        p.end()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        rect, hue = self.rects()
        self.track = "h" if e.position().y() > rect.bottom() + 5 else "sv"
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if not self.track:
            return
        a, b = self.rects()
        pos = e.position()

        def f(v):
            return max(0.0, min(1.0, v))

        if self.track == "h":
            self.h = f((pos.x() - b.left()) / b.width())
        else:
            self.s = f((pos.x() - a.left()) / a.width())
            self.v = f(1 - (pos.y() - a.top()) / a.height())
        self.update()
        self.changed.emit(QColor.fromHsvF(self.h, self.s, self.v).name().upper())

    def mouseReleaseEvent(self, e):
        self.track = None


@lru_cache(maxsize=20)
def sphere(key):
    name, r, m, s, g, t = PRESETS[key]
    r = 0.58 if r is None else r
    m = m or 0
    c = QColor(t or ("#9888CD" if key == "original" else "#ABB8C9"))
    rgb = np.array([c.red(), c.green(), c.blue()], dtype="f4") / 255.0
    y, x = np.mgrid[-1:1:108j, -1:1:108j]
    z = np.sqrt(np.maximum(0, 1.0 - x * x - y * y))
    diffuse = np.clip(-0.42 * x - 0.68 * y + 0.66 * z, 0, 1)
    shine = np.clip(-0.22 * x - 0.39 * y + 0.897 * z, 0, 1) ** (6 + 110 * (1.0 - r) ** 3)
    reflection = (
        0.68 + 0.29 * np.cos(x * 4.3 + y * 6.0) + 0.24 * np.sin(y * 9 - x * 2.0) + 0.26 * np.cos(x * 7.0)
    )
    pixel = rgb * (0.45 + 0.58 * diffuse[:, :, None]) * ((1 - m) + m * reflection[:, :, None])
    pixel += shine[:, :, None] * (0.06 + 0.47 * (1 - r) * s)
    pixel += g * 0.11 * (np.sin(x * 78 + y * 4) * np.sin(y * 133 + x * 8))[:, :, None]
    alpha = (x * x + y * y < 0.966).astype("u1") * 255
    data = np.dstack([np.clip(pixel * 255, 0, 255).astype("u1"), alpha])
    return Image.fromarray(data).resize((64, 64), Image.Resampling.LANCZOS)


class MaterialCard(QPushButton):
    def __init__(self, k, fn):
        super().__init__()
        self.material = k
        self.setCheckable(True)
        self.setCursor(HAND)
        self.setAutoDefault(False)
        self.setFixedHeight(62)
        self.setMinimumWidth(58)
        self.kind = PRESETS[k][0]
        self.setAccessibleName(self.kind)
        self.setToolTip(self.kind)
        self.img = pp(sphere(k))
        self.clicked.connect(lambda flag=False: fn(k))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(
            QPen(
                QColor("#8972EF" if self.isChecked() else "#E8E6F2" if self.underMouse() else "#F5F4F9"),
                1.4,
            )
        )
        p.setBrush(QColor("#F1EEFF" if self.isChecked() else "#F8F7FC"))
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 10, 10)
        p.drawPixmap((self.width() - 31) // 2, 6, 31, 31, self.img)
        p.setPen(QColor(ACCENT if self.isChecked() else "#444254"))
        p.setFont(qfont(11 if len(self.kind) > 3 else 12, 600 if self.isChecked() else 400))
        if p.fontMetrics().horizontalAdvance(self.kind) + 6 > self.width() and " " in self.kind:
            p.setFont(qfont(10, 600 if self.isChecked() else 400))
            p.drawText(QRectF(0, 35, self.width(), 25), CENTER, self.kind.replace(" ", "\n", 1))
        else:
            p.drawText(QRectF(0, 37, self.width(), 21), CENTER, self.kind)
        p.end()


def motif(k, fn):
    b = QPushButton()
    b.setCursor(HAND)
    b.setToolTip("Add " + k)
    b.setAutoDefault(False)
    icon = Image.new("RGBA", (84, 84), "#615486")
    icon.putalpha(symbol(k, 84))
    b.setIcon(QIcon(pp(icon)))
    b.setIconSize(QSize(26, 26))
    b.setFixedHeight(40)
    b.setMinimumWidth(36)
    b.setStyleSheet(
        "QPushButton{border:1px solid #EFECF5;background:#F8F7FB;border-radius:9px;} QPushButton:hover{border-color:#9276E7;background:#F1EDFF;} QPushButton:pressed{background:#DED7FF;}"
    )
    b.clicked.connect(lambda flag=False: fn(k))
    return b
