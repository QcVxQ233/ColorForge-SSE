"""Selectable software viewport and synchronized UV view for ColorForge."""

import math
from types import SimpleNamespace
from collections import OrderedDict
from PySide6.QtWidgets import QWidget, QSizePolicy, QApplication
from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QPainter, QPen, QColor, QPainterPath, QRadialGradient, QLinearGradient
import numpy as np
from PIL import Image, ImageDraw
from studio.focus import ORANGE, highlight, widths
from studio.preview import visible
from studio.lighting import Projection
from ui_kit import pp, HAND, qfont, CENTER


def uv_mask(a, uid, size):
    items, _ = visible(a, SimpleNamespace(items=[]), only=[uid])
    if not items:
        return None
    _, _, uv, faces = items[0]
    mask = Image.new("L", (size, size))
    draw = ImageDraw.Draw(mask)
    xy = uv[faces] * size
    xy -= np.floor(xy.mean(1) / size)[:, None, :] * size
    for pts in xy.reshape(-1, 6).astype("i4").tolist():
        draw.polygon(pts, fill=255)
    return mask


class Viewport(QWidget):
    hit = Signal(str, object)
    sampled = Signal(str)

    def __init__(self, editor):
        super().__init__()
        self.ui = editor
        self.setMouseTracking(True)
        self.setMinimumSize(268, 290)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.a = editor.a
        self.projection = editor.wardrobe.projection
        self.main = self.projection
        self.atlas = False
        self.solo = False
        self.side = 0
        self.uv = False
        self.original = False
        self.rotation = 0.0
        self.strength = 1.0
        self.mode = "lit"
        self.dark = False
        self.outline = True
        self.eyedrop = False
        self.placing = False
        self.drag = None
        self.point = None
        self.img = None
        self.target = QRectF()
        self.zoom = 1.0
        self.offset = QPointF()
        self.uv_masks = OrderedDict()
        self.projections = OrderedDict()
        self.isolated = ()
        self.image_size = 512
        self.stroke_widths = None

    def isolate(self, uids):
        self.solo = bool(uids)
        key = tuple(sorted(uids))
        if key == self.isolated:
            return
        if key:
            p = self.projections.pop(key, None)
            if p is None:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    p = Projection(self.a, self.main.w, self.main.h, only=list(key), size=512)
                finally:
                    QApplication.restoreOverrideCursor()
            self.projections[key] = p
            while len(self.projections) > 3:
                self.projections.popitem(last=False)[1].release()
            self.projection = p
        else:
            self.projection = self.main
        self.isolated = key
        self.fit()

    def dispose(self):
        for p in self.projections.values():
            p.release()
        self.projections.clear()
        self.uv_masks.clear()

    def position(self, u):
        return self.projection.center(u, self.side)

    def fit(self):
        self.zoom = 1.0
        self.offset = QPointF()
        self.watch_scale()
        self.update()

    def uv_picture(self, v, u):
        size = 768
        atlas = self.a.artist.surface(v, u, size)
        key = "base" if self.mode in ("lit", "base") else self.mode
        im = atlas.get(key, Image.new("RGBA", (size, size), (0, 0, 0, 255))).copy()
        if key != "base":
            im.putalpha(255)
        if self.outline:
            if u not in self.uv_masks:
                self.uv_masks[u] = uv_mask(self.a, u, size)
            while len(self.uv_masks) > 20:
                self.uv_masks.popitem(last=False)
            if self.uv_masks[u]:
                im = highlight(im, self.uv_masks[u], self.image_scale(*im.size))
        return im

    def image_scale(self, w, h):
        return min((self.width() - 17) / w, (self.height() - 36) / h) * self.zoom

    def watch_scale(self):
        if self.img is not None and self.outline and self.ui.ready:
            scale = self.image_scale(self.img.width(), self.img.height())
            if widths(scale) != self.stroke_widths:
                self.ui.schedule(12)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.watch_scale()

    def refresh(self):
        v = None if self.original else self.ui.v
        self.atlas = self.uv or not self.projection.views
        if self.atlas:
            im = self.uv_picture(v, self.ui.uid)
        else:
            im = self.projection.draw(
                v,
                self.side,
                self.ui.selection if self.outline else (),
                self.rotation,
                self.strength,
                self.mode,
                size=self.image_size,
                outline_scale=self.image_scale(self.projection.w, self.projection.h),
            )
        self.stroke_widths = widths(self.image_scale(*im.size))
        self.img = pp(im)
        self.update()

    def paintEvent(self, e):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 19, 19)
        p.setClipPath(path)
        g = QLinearGradient(0, 0, w * 0.88, h)
        if self.dark:
            g.setColorAt(0, QColor("#252635"))
            g.setColorAt(1, QColor("#171726"))
            fg = "#DCD8F5"
        else:
            g.setColorAt(0, QColor("#DFE3F6"))
            g.setColorAt(0.48, QColor("#EFEAF9"))
            g.setColorAt(1, QColor("#E9E3F2"))
            fg = "#6D6687"
        p.fillRect(self.rect(), g)

        def spot(x, y, r, colour, am):
            g = QRadialGradient(QPointF(x, y), r)
            c = QColor(colour)
            c.setAlpha(am)
            g.setColorAt(0, c)
            c.setAlpha(0)
            g.setColorAt(1, c)
            p.fillRect(self.rect(), g)

        spot(
            w * 0.55,
            h * 0.45,
            max(w, h) * 0.57,
            "#C2ACFF" if self.dark else "#FFFFFF",
            66 if self.dark else 220,
        )
        spot(0.12 * w, h * 0.91, w * 0.73, "#7164D9" if self.dark else "#FFE1C1", 26 if self.dark else 114)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if not self.atlas:
            for f in (0.39, 0.453, 0.534):
                p.setPen(QPen(QColor(255, 255, 255, 30 if self.dark else 143), 1))
                p.drawEllipse(QPointF(w / 2, h * 0.493), w * f, w * f)
            p.setPen(Qt.PenStyle.NoPen)
            p.save()
            p.translate(w * 0.5, h - 33)
            p.scale(1, 0.14)
            sh = QRadialGradient(QPointF(0, 0), w * 0.31)
            sh.setColorAt(0, QColor(43, 29, 85, 60))
            sh.setColorAt(1, QColor(43, 29, 85, 0))
            p.setBrush(sh)
            p.drawEllipse(QRectF(-w * 0.32, -w * 0.32, w * 0.64, w * 0.64))
            p.restore()
        if self.img is not None:
            s = self.image_scale(self.img.width(), self.img.height())
            iw = self.img.width() * s
            ih = self.img.height() * s
            b = QRectF((w - iw) * 0.5 + self.offset.x(), (h - ih) * 0.5 + self.offset.y(), iw, ih)
            self.target = b
            if self.atlas:
                p.save()
                p.setClipRect(b, Qt.ClipOperation.IntersectClip)
                p.fillRect(b, QColor("#DBDBE6"))
                for y in range(0, h, 14):
                    for x in range((y // 14 % 2) * 14, w, 28):
                        p.fillRect(x, y, 14, 14, QColor("#F3F2F8"))
                p.restore()
            p.drawPixmap(b, self.img, QRectF(self.img.rect()))
            if self.atlas and self.placing and self.ui.layer():
                layer = self.ui.layer()
                pt = QPointF(
                    b.left() + b.width() * layer.get("x", 0.5), b.top() + b.height() * layer.get("y", 0.5)
                )
                p.setBrush(Qt.BrushStyle.NoBrush)
                for col, d in [("#291754", 4), ("white", 2)]:
                    p.setPen(QPen(QColor(col), d))
                    p.drawEllipse(pt, 8, 8)
                    p.drawLine(pt + QPointF(-14, 0), pt + QPointF(14, 0))
                    p.drawLine(pt + QPointF(0, -14), pt + QPointF(0, 14))
        label = (
            "Original"
            if self.original
            else "Pick color"
            if self.eyedrop
            else "Place pattern"
            if self.placing
            else "UV map"
            if self.atlas
            else "Solo view"
            if self.solo
            else "Selection"
            if self.outline
            else "Full outfit"
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(29, 27, 51, 168) if self.dark else QColor(255, 255, 255, 199))
        marker = 18 if self.outline else 0
        p.setFont(qfont(12, 500))
        badge_width = max(76, p.fontMetrics().horizontalAdvance(label) + 25)
        p.drawRoundedRect(QRectF(13, 13, badge_width + marker, 28), 14, 14)
        if marker:
            p.setBrush(QColor(ORANGE))
            p.drawEllipse(QPointF(30, 27), 4.5, 4.5)
        p.setFont(qfont(12, 500))
        p.setPen(QColor(fg))
        p.drawText(QRectF(13 + marker, 13, badge_width, 28), CENTER, label)
        p.setFont(qfont(12, 600, "Segoe UI"))
        p.drawText(
            QRectF(w - 81, 11, 66, 28),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{round(self.zoom * 100)}%",
        )
        p.end()

    def at(self, point):
        r = self.target
        if not r.contains(point) or r.width() <= 0:
            return None
        x = (point.x() - r.left()) / r.width()
        y = (point.y() - r.top()) / r.height()
        if self.atlas:
            return self.ui.uid, (max(0.0, min(1.0, x)), max(0.0, min(1.0, y)))
        return self.projection.locate(x * self.projection.w, y * self.projection.h, self.side)

    def pick(self, pos):
        hit = self.at(pos)
        if not hit:
            return
        uid, uv = hit
        if self.eyedrop:
            im = self.a.artist.surface(None if self.original else self.ui.v, uid, 512)["base"]
            rgb = im.getpixel((int(uv[0] * im.width) % im.width, int(uv[1] * im.height) % im.height))
            self.eyedrop = False
            self.sampled.emit("#%02X%02X%02X" % rgb[:3])
            return
        self.hit.emit(uid, uv)

    def wheelEvent(self, e):
        z = self.zoom
        self.zoom = max(1.0, min(9.0, z * math.pow(1.16, e.angleDelta().y() / 120)))
        anchor = e.position() - QPointF(self.width() / 2, self.height() / 2)
        self.offset = anchor + (self.offset - anchor) * (self.zoom / z)
        self.clamp()
        self.watch_scale()
        self.update()
        e.accept()

    def clamp(self):
        if self.zoom <= 1:
            self.offset = QPointF()
        else:
            dx = self.width() * (self.zoom - 1) * 0.5
            dy = self.height() * (self.zoom - 1) * 0.5
            self.offset = QPointF(max(-dx, min(dx, self.offset.x())), max(-dy, min(dy, self.offset.y())))

    def mousePressEvent(self, e):
        if e.button() not in (
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.RightButton,
        ):
            return
        self.point = e.position()
        self.drag = self.offset
        self.isLeft = e.button() == Qt.MouseButton.LeftButton
        self.moving = bool(self.isLeft and self.placing and not self.eyedrop and self.atlas)
        if self.moving:
            self.pick(e.position())

    def mouseMoveEvent(self, e):
        if self.point is not None:
            if self.moving:
                self.pick(e.position())
            elif self.zoom > 1:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.offset = self.drag + e.position() - self.point
                self.clamp()
                self.update()
        else:
            hit = self.at(e.position())
            if self.eyedrop or self.placing:
                self.setCursor(Qt.CursorShape.CrossCursor)
            else:
                self.setCursor(
                    HAND
                    if hit
                    else Qt.CursorShape.OpenHandCursor
                    if self.zoom > 1
                    else Qt.CursorShape.ArrowCursor
                )
            if hit:
                t = self.a.slots[hit[0]]
                self.setToolTip(t.label + "  /  " + t.sh.name)
            else:
                self.setToolTip("Scroll to zoom, drag to pan, double-click to reset")

    def mouseDoubleClickEvent(self, e):
        self.point = None
        self.fit()

    def mouseReleaseEvent(self, e):
        if (
            self.point is not None
            and self.isLeft
            and not self.moving
            and (self.point - e.position()).manhattanLength() < 5
        ):
            self.pick(e.position())
        self.point = None
        self.drag = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
