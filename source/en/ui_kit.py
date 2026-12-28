"""Native Qt widgets for ColorForge. All artwork is drawn locally."""

from pathlib import Path
import os
from functools import lru_cache
from PySide6.QtCore import Qt, QRectF, QSize, QPointF, Signal, QByteArray
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QPixmap, QIcon, QImage, QLinearGradient
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QFrame,
    QSizePolicy,
    QDialog,
    QScrollArea,
    QCheckBox,
)
from PySide6.QtSvg import QSvgRenderer

INK = "#21212D"
MUTED = "#767786"
FAINT = "#9696A4"
ACCENT = "#6752D9"
DARK = "#5240C4"
LIGHT = "#F1EFFF"
STROKE = "#E5E4EB"
GREEN = "#26806A"
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
HAND = Qt.CursorShape.PointingHandCursor
PATH = {
    "sun": "M16.5 12a4.5 4.5 0 1 0-9 0 4.5 4.5 0 1 0 9 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5",
    "moon": "M20.9 13A9 9 0 0 1 11 3.1 9 9 0 1 0 20.9 13Z",
    "copy": "M9 9h12v12H9zM5 16H3V3h13v2",
    "minus": "M5 12h14",
    "swap": "M3 8h17l-4-4M21 16H4l4 4",
    "folder": "M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18",
    "upload": "M12 15V3m-5 5 5-5 5 5M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
    "down": "m6 9 6 6 6-6",
    "up": "m6 15 6-6 6 6",
    "right": "m9 6 6 6-6 6",
    "left": "m15 6-6 6 6 6",
    "arrow": "M4 12h16m-6-6 6 6-6 6",
    "back": "M20 12H4m6-6-6 6 6 6",
    "layers": "M2 8 12 3l10 5-10 5zM3 12.5l9 4.5 9-4.5M3 17l9 4.5 9-4.5",
    "box": "M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5",
    "plus": "M5 12h14M12 5v14",
    "close": "M6 6l12 12M18 6 6 18",
    "settings": "M3 6h5m4 0h9M3 12h11m4 0h3M3 18h3m4 0h11M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m6 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m-8 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    "help": "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 5 2.2q-2 1-2 3M12 17h.01",
    "tick": "m4 12 5 5 11-11",
    "done": "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0m-15 0 3.5 3.5L17 9",
    "shield": "M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5zM8.5 12l2.5 2.5L16 9",
    "expand": "M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5",
    "rotate": "M3 10a9 9 0 0 1 15-5l3 3V3m0 5h-5M21 14a9 9 0 0 1-15 5l-3-3v5m0-5h5",
    "image": "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 17l6-6 5 5 3-3 4 4M15 8a1 1 0 1 1-.01 0",
    "zip": "M4 4h16l1 4H3zM4 8v12h16V8m-10 4h4",
    "log": "M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h4",
    "pen": "m15 5 4 4M4 20l5-1L21 7a2 2 0 0 0 0-3l-1-1a2 2 0 0 0-3 0L5 15Z",
    "dots": "M4 12h.01M12 12h.01M20 12h.01",
    "save": "M4 3h13l4 4v14H3V3zM7 3v6h9V3M7 21v-8h10v8",
    "refresh": "M20 11a8 8 0 1 0-2 6M20 4v7h-7",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6",
    "palette": "M12 3a9 9 0 0 0 0 18c2 0 3-1 2-3s0-3 2-3h2c2 0 3-2 3-4 0-4-4-8-9-8ZM7 12h.2M9 8h.2M14 7h.2m3 3h.2",
    "shirt": "m8 3-6 4 3 5 2-1v10h10V11l2 1 3-5-6-4a4 4 0 0 1-8 0Z",
    "export": "M4 14v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5M12 3v12M7 10l5 5 5-5",
    "clock": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
    "grid": "M3 3h7v7H3zM14 3h7v7h-7ZM3 14h7v7H3zM14 14h7v7h-7Z",
}


@lru_cache(maxsize=240)
def pic(name, col=MUTED, size=20):
    svg = f'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="{PATH[name]}" stroke="{col}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="none"/></svg>'
    pm = QPixmap(2 * size, 2 * size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pm.setDevicePixelRatio(2.0)
    return pm


def qfont(px, weight=400, family="Segoe UI"):
    ft = QFont(family)
    ft.setPixelSize(px)
    ft.setWeight(QFont.Weight(weight))
    return ft


def qimage(im):
    a = im.convert("RGBA")
    data = a.tobytes()
    return QImage(data, a.width, a.height, a.width * 4, QImage.Format.Format_RGBA8888).copy()


def pp(im):
    return QPixmap.fromImage(qimage(im))


def frame(name="", bg=None, radius=0, stroke=None):
    w = QFrame()
    w.setObjectName(name or "surface")
    if bg:
        w.setStyleSheet(
            "QFrame#"
            + w.objectName()
            + "{background:"
            + bg
            + ";border-radius:"
            + str(radius)
            + "px;border:"
            + (("1px solid " + stroke) if stroke else "none")
            + ";}"
        )
    return w


def layout(parent, cls, margin=0, space=0):
    b = cls(parent) if parent is not None else cls()
    if isinstance(margin, int):
        margin = (margin,) * 4
    b.setContentsMargins(*margin)
    b.setSpacing(space)
    return b


def row(parent=None, margin=0, space=0):
    return layout(parent, QHBoxLayout, margin, space)


def col(parent=None, margin=0, space=0):
    return layout(parent, QVBoxLayout, margin, space)


def text(s, px=14, color=INK, weight=400, wrap=False, family="Segoe UI"):
    w = QLabel(s)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setFont(qfont(px, weight, family))
    w.setStyleSheet("background:transparent;border:none;color:" + color + ";")
    w.setWordWrap(wrap)
    return w


def glyph(name, color=MUTED, px=18):
    w = QLabel()
    w.setPixmap(pic(name, color, px))
    w.setFixedSize(px, px)
    w.setStyleSheet("border:none;background:transparent;")
    return w


def rule():
    w = QFrame()
    w.setStyleSheet("background:#EBEAF0;border:none;")
    w.setFixedHeight(1)
    return w


def stretch(w):
    w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return w


class Elide(QLabel):
    def __init__(self, s, px=13, color=INK, weight=400, middle=False):
        super().__init__()
        self.middle = middle
        self.setFont(qfont(px, weight))
        self.setStyleSheet("background:transparent;border:none;color:" + color + ";")
        self.full = s
        self.setToolTip(s)
        stretch(self)
        self.setMinimumHeight(px + 8)

    def showtext(self, s):
        self.full = s
        self.setToolTip(s)
        self.update()

    def paintEvent(self, e):
        q = QPainter(self)
        q.setFont(self.font())
        q.setPen(self.palette().windowText().color())
        q.drawText(
            self.rect(),
            (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if getattr(self, "right", False)
            else LEFT,
            self.fontMetrics().elidedText(
                self.full,
                Qt.TextElideMode.ElideMiddle if self.middle else Qt.TextElideMode.ElideRight,
                self.width() - 1,
            ),
        )
        q.end()


def btn(label="", fn=None, icon=None, kind="line", h=38, tooltip="", size=17):
    b = QPushButton(label)
    b.setCursor(HAND)
    b.setFixedHeight(h)
    bg, fg, stroke, hover, active = {
        "line": ("#FFFFFF", "#343443", STROKE, "#F7F6FD", "#F0EEFD"),
        "main": ("#6854DC", "#FFFFFF", "#6854DC", "#5946CC", "#4836B7"),
        "clean": ("transparent", "#585A6D", "transparent", "#F1F0F7", "#E8E6F4"),
        "accent": (LIGHT, ACCENT, "transparent", "#E6E1FE", "#DED8FF"),
        "trans": ("rgba(255,255,255,175)", "#33323E", "rgba(255,255,255,155)", "#FFFFFF", "#F5F4FA"),
        "quiet": ("transparent", ACCENT, "transparent", LIGHT, "#E6E1FE"),
        "dark": (INK, "#FFFFFF", INK, "#353445", "#161520"),
    }[kind]
    if icon:
        b.setIcon(QIcon(pic(icon, fg, size)))
        b.setIconSize(QSize(size, size))
    if icon and label:
        b.setText(" " + label)
    if not label:
        b.setFixedWidth(h)
    if fn:
        b.clicked.connect(lambda flag=False: fn())
    if tooltip:
        b.setToolTip(tooltip)
        b.setAccessibleName(tooltip)
    rad = 12 if h >= 42 else (9 if label else h // 2)
    b.setStyleSheet(
        f"QPushButton{{padding:0 {9 if label else 0}px; background:{bg};color:{fg};border:1px solid {stroke};border-radius:{rad}px;font-size:{15 if h >= 44 else 13}px;font-weight:{600 if kind in ('main', 'dark') else 500};}} QPushButton:hover{{background:{hover};}} QPushButton:pressed{{background:{active};}} QPushButton:disabled{{color:#A09EB0;background:#EEEFF3;border-color:#EEEFF3;}}"
    )
    return b


class MainButton(QPushButton):
    def __init__(self, label, fn, icon="arrow"):
        super().__init__()
        self.label = label
        self.symbol = icon
        self.setFixedHeight(50)
        self.setCursor(HAND)
        self.clicked.connect(lambda flag=False: fn())
        self.setAccessibleName(label)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        hover = self.underMouse()
        grad.setColorAt(0, QColor("#6852EC" if hover else "#765FF0"))
        grad.setColorAt(1, QColor("#4E37C6" if hover else "#5A43D5"))
        p.setBrush(grad if self.isEnabled() else QColor("#DBD8E8"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(self.rect(), 13, 13)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(qfont(16, 600))
        p.drawText(self.rect().adjusted(0, 0, -24, 0), CENTER, self.label)
        x = int(self.width() / 2 + p.fontMetrics().horizontalAdvance(self.label) / 2 + (4 if hover else 1))
        p.drawPixmap(x, (self.height() - 20) // 2, pic(self.symbol, "#FFFFFF", 20))
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(40, 40)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for angle, c1, c2 in [
            (-38, "#F9A068", "#FF646F"),
            (-2, "#E68FE3", "#AE64EE"),
            (36, "#9E88FF", "#5A43D4"),
        ]:
            p.save()
            p.translate(20.3, 30)
            p.scale(0.96, 0.96)
            p.rotate(angle)
            grad = QLinearGradient(0, -29, 0, 8)
            grad.setColorAt(0, QColor(c1))
            grad.setColorAt(1, QColor(c2))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(-6.1, -27, 12.2, 33), 5, 5)
            p.restore()
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(20.3, 30), 2.5, 2.5)
        p.end()


class DropArt(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(136, 84)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for xx, yy, angle, c0, c1, icon in [
            (41, 45, -15, "#FFAB86", "#FF7863", "zip"),
            (90, 45, 15, "#6CDCCC", "#38ACA8", "layers"),
            (67, 39, 0, "#A18EFD", "#7259E6", "box"),
        ]:
            p.save()
            p.translate(xx, yy)
            p.rotate(angle)
            for k in range(5):
                p.setBrush(QColor(73, 53, 155, 6))
                p.drawRoundedRect(QRectF(-23 - k, -26, 46 + 2 * k, 59 + k), 9, 9)
            g = QLinearGradient(-17, -27, 16, 27)
            g.setColorAt(0, QColor(c0))
            g.setColorAt(1, QColor(c1))
            p.setBrush(g)
            p.setPen(QPen(QColor(255, 255, 255, 200), 1.3))
            p.drawRoundedRect(QRectF(-24, -29, 48, 58), 9, 9)
            p.drawPixmap(-14, -14, pic(icon, "#FFFFFF", 28))
            p.restore()
        p.end()


class DropFrame(QFrame):
    def __init__(self):
        super().__init__()
        self.hover = False
        self.setMinimumHeight(185)
        self.setObjectName("drop")

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(ACCENT if self.hover else "#C4BAEF"), 1.35)
        pen.setDashPattern([4.0, 3.5])
        p.setPen(pen)
        p.setBrush(QColor("#EDEAFF" if self.hover else "#F9F8FE"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 17, 17)
        p.end()


class Dot(QWidget):
    def __init__(self, color, checked=False, fn=None, sz=32):
        super().__init__()
        self.colors = color
        self.checked = checked
        self.fn = fn
        self.setFixedSize(sz, sz)
        if fn:
            self.setCursor(HAND)

    def mousePressEvent(self, e):
        if self.fn:
            self.fn()

    def paintEvent(self, e):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.checked:
            q.setBrush(QColor("#FFFFFF"))
            q.setPen(QPen(QColor(ACCENT), 2))
            q.drawEllipse(r)
            r.adjust(4, 4, -4, -4)
        elif self.fn:
            r.adjust(3, 3, -3, -3)
        q.setPen(Qt.PenStyle.NoPen)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        cs = self.colors
        if isinstance(cs, str):
            cs = [cs]
        g.setColorAt(0, QColor(cs[0]))
        if len(cs) > 1:
            g.setColorAt(0.49, QColor(cs[0]))
            g.setColorAt(0.51, QColor(cs[1]))
            g.setColorAt(1, QColor(cs[1]))
        else:
            g.setColorAt(1, QColor(cs[0]).darker(112))
        q.setBrush(g)
        q.drawEllipse(r)
        q.setPen(QPen(QColor(34, 24, 68, 23), 0.85))
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.drawEllipse(r)
        q.end()


class Toggle(QCheckBox):
    def __init__(self, checked=False):
        super().__init__()
        self.setChecked(checked)
        self.setFixedSize(39, 24)
        self.setCursor(HAND)

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT if self.isChecked() else "#D7D6E0"))
        p.drawRoundedRect(QRectF(0, 1, 39, 22), 11, 11)
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(28 if self.isChecked() else 11, 12), 8, 8)
        p.end()


class Tick(QCheckBox):
    def __init__(self, value=False):
        super().__init__()
        self.setChecked(value)
        self.setFixedSize(23, 24)
        self.setCursor(HAND)

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(ACCENT if self.isChecked() else "#C6C6D1"), 1.35))
        p.setBrush(QColor(ACCENT if self.isChecked() else "#FFFFFF"))
        p.drawRoundedRect(QRectF(2, 3, 18, 18), 5, 5)
        if self.isChecked():
            p.drawPixmap(3, 4, pic("tick", "#FFFFFF", 16))
        p.end()


class Card(QFrame):
    pressed = Signal()

    def __init__(self):
        super().__init__()
        self.on = False
        self.setCursor(HAND)

    def mousePressEvent(self, e):
        self.pressed.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#B8AFF4" if self.on else "#EBEAF1"), 1.2))
        p.setBrush(QColor("#F4F2FF" if self.on else "#FAFAFD" if self.underMouse() else "#FFFFFF"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        p.end()

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()


def scroll():
    x = QScrollArea()
    x.setFrameShape(QFrame.Shape.NoFrame)
    x.setWidgetResizable(True)
    x.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    x.setStyleSheet(
        "QScrollArea { background:transparent; border:none; } QScrollArea > QWidget > QWidget {background:transparent;}"
    )
    x.viewport().setAutoFillBackground(False)
    return x


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        if item.layout():
            clear(item.layout())


def modal(p, title, w=640, h=530):
    d = QDialog(p)
    d.setWindowTitle(title)
    d.setModal(True)
    d.resize(w, min(h, p.screen().availableGeometry().height() - 80))
    d.setStyleSheet("QDialog {background:#FFFFFF;}")
    return d


def style(app):
    from PySide6.QtGui import QFontDatabase, QPalette

    if not QFontDatabase.hasFamily("Segoe UI"):
        for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
            p = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / name
            if p.exists():
                QFontDatabase.addApplicationFont(str(p))
    app.setStyle("Fusion")
    app.setFont(qfont(14))
    pal = app.style().standardPalette()
    for role, value in (
        ("Window", "#F6F6FA"),
        ("WindowText", INK),
        ("Base", "#FFFFFF"),
        ("Text", INK),
        ("ButtonText", INK),
        ("Button", "#FFFFFF"),
        ("Highlight", ACCENT),
        ("HighlightedText", "#FFFFFF"),
        ("PlaceholderText", FAINT),
    ):
        pal.setColor(getattr(QPalette.ColorRole, role), QColor(value))
    app.setPalette(pal)
    app.setStyleSheet("""
        QMainWindow {background:#F6F6FA;}
        QLabel {background:transparent;color:#22212E;}
        QScrollBar:vertical {border:none;width:7px;background:transparent;margin:0;}
        QScrollBar::handle:vertical {background:#D4D3DE;min-height:30px;border-radius:3px;}
        QScrollBar::handle:vertical:hover {background:#B5ADDC;}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;}
        QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none;}
        QComboBox,QLineEdit {border:1px solid #E2E1EB; border-radius:9px; padding:7px 10px; color:#292938; background:#FAFAFD; selection-background-color:#6854DC;}
        QComboBox:focus,QLineEdit:focus {border-color:#8370E8;}
        QComboBox::drop-down { border:none;width:26px;}
        QPlainTextEdit { border:1px solid #E5E4EE; border-radius:12px; padding:12px; background:#FAFAFD; color:#414154; }
        QToolTip { border:1px solid #242333; padding:6px; background:#292836; color:white;}
        QMenu { background:white; padding:7px; border:1px solid #E2E1EA; border-radius:10px; }
        QMenu::item { color:#363642; padding:8px 22px; border-radius:6px; }
        QMenu::item:selected { background:#F1EEFF; color:#5441CA; }
    """)
