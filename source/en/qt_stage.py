"""Outfit stage. Rasterize each view only once, then sample the selected material set."""

import math, re
from functools import lru_cache
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QVariantAnimation, QEasingCurve
from PySide6.QtGui import (
    QPainter,
    QPainterPath,
    QColor,
    QPen,
    QLinearGradient,
    QRadialGradient,
    QFontMetrics,
)
from PySide6.QtWidgets import QWidget, QDialog, QSizePolicy
from studio.files import respath, Cancelled
from studio.lighting import Projection
from studio.tex import pixels, Textures
from ui_kit import pic, pp, qfont, col, CENTER, LEFT, HAND, ACCENT

SAMPLES = [
    ("Purple", "Iris", ("#67477A", "#F4EFF7")),
    ("Blue", "Midnight", ("#25335E", "#F5F5FE")),
    ("Wine", "Burgundy", ("#711F30", "#372733")),
    ("Black", "Obsidian", ("#222331", "#4B4B55")),
    ("White", "Moonlight", ("#FAF8F3", "#BABCDB")),
]


def rgb(x):
    return "#%02X%02X%02X" % tuple(int(a) for a in np.clip(x, 0, 255))


def blend(fg, bg, amount):
    a = QColor(fg)
    b = QColor(bg)
    return QColor.fromRgbF(
        *[f * amount + (1.0 - amount) * g for f, g in zip(a.getRgbF()[:3], b.getRgbF()[:3])]
    )


def palette(raw):
    """Prominent swatches from the visible cloth, ignoring transparent and shadow pixels."""
    if not len(raw):
        return ("#908FA6", "#D4D4E2")
    raw = raw[:: max(len(raw) // 5000, 1)]
    ok = raw[:, 3] > 100
    if ok.any():
        raw = raw[ok]
    x = raw[:, :3].astype("f4")
    chroma = x.max(1) - x.min(1)
    weights = 1.0 + np.minimum(chroma / 40, 1.7)
    if (chroma > 23).sum() > 0.115 * len(x):
        weights[chroma < 16] *= 0.26
    keys = (x // 32).astype(int) @ [64, 8, 1]

    def pick(w):
        k = int(np.argmax(np.bincount(keys, weights=w)))
        return np.median(x[keys == k], axis=0)

    first = pick(weights)
    dist = np.linalg.norm(x - first, axis=1)
    if np.sum(dist > 84) > len(x) * 0.055:
        second = pick((dist > 84) * (1 + np.minimum(dist, 260) / 150))
    else:
        second = pick(np.minimum(1.0, (dist / 50) ** 2) + 0.01)
    return rgb(first), rgb(second)


class Wardrobe:
    """Full project preview. The editor reuses its exact UV and mesh hit tests."""

    def __init__(self, a):
        self.a = a
        self.display = Textures(a.assets, 384, 60)
        a.log("Preparing front and back views with material lighting")
        try:
            self.projection = Projection(a, 710, 1080)
        except Cancelled:
            raise
        except Exception as e:
            a.warn("Mesh preview unavailable. Showing textures." + str(e))
            self.projection = Projection(a, 710, 1080, only=[])
        self.views = self.projection.views
        self.omitted = self.projection.omitted
        self.picture = lru_cache(maxsize=9)(self._picture)
        self.swatches = []
        self.reset()
        if a.variants:
            i = next((j for j, v in enumerate(a.variants) if a.chosen[v.uid]), 0)
            self.picture(i, 0)

    def swatch(self, v):
        if v.design:
            values = []
            for u, ix, at in self.views[0] if self.views else [(u, [0], None) for u in self.a.slots]:
                from studio.looks import expanded

                st = expanded(v.design["styles"][u])
                if "color" in st:
                    values.append((len(ix), st["color"]))
            if values:
                colors = list(dict.fromkeys(s for _, s in sorted(values, reverse=True)))
                return (colors[0], colors[1] if len(colors) > 1 else colors[0])
        if self.views:
            stride = max(1, sum(len(ix) for u, ix, at in self.views[0]) // 4600)
            samples = [self.sample(v, u, at[::stride]) for u, ix, at in self.views[0]]
        else:
            samples = [pixels(self.a.preview(v, u), t.sh)[::8] for u, t in self.a.slots.items()]
        return palette(np.concatenate(samples)) if samples else ("#9184C4", "#E4E0F7")

    def sample(self, v, uid, attr):
        t = self.a.slots[uid]
        if v.design is not None:
            im = self.a.artist.surface(v, uid, 256)["base"]
        else:
            mat = self.a.material(v, uid)
            im = (
                self.display.preview(
                    mat, t.base, self.a.choice(v, uid).flip, self.a.cfg.alpha, t.sh.transform
                )
                if mat
                else self.display.small(t.base)
            )
        uv = np.floor(attr[:, 1:3] * im.size).astype("i4") % im.size
        return np.asarray(im)[uv[:, 1], uv[:, 0]]

    def _picture(self, index, side):
        v = self.a.variants[index] if index >= 0 else None
        im = self.projection.draw(v, side)
        bb = im.getbbox()
        return im.crop(bb) if bb else im

    def reset(self):
        self.picture.cache_clear()
        self.projection.parts.clear()
        self.swatches = [self.swatch(v) for v in self.a.variants]

    def release(self):
        self.picture.cache_clear()
        self.projection.release()
        self.display.clear_cache()
        self.a = None


@lru_cache(maxsize=6)
def sample_image(name):
    with Image.open(respath("gallery/" + name + ".png")) as im:
        return pp(im.crop(im.getbbox()))


def title_for(filename):
    name = re.sub(r"\.(esp|esl|esm)$", "", filename, flags=re.I)
    name = re.sub(r"^\[[^\]]{1,15}\]\s*", "", name).strip() or name
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name.replace("_", " "))


class Stage(QWidget):
    picked = Signal(int)

    def __init__(self, expanded=False):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(330, 352)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.expanded = expanded
        self.night = False
        self.drag = None
        self.offset = QPointF()
        self.zoom = 1.0
        self.flip = 0
        self.hits = []
        self.current = 0
        self.wardrobe = None
        self.prev = None
        self.amount = 1.0
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(180)
        self.fade.setStartValue(0.0)
        self.fade.setEndValue(1.0)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.valueChanged.connect(self.animate)
        self.sample()

    def animate(self, f):
        self.amount = f
        self.update()
        if f >= 0.999:
            self.prev = None

    def sample(self, index=0):
        self.wardrobe = None
        self.flip = 0
        self.indices = list(range(len(SAMPLES)))
        self.title = "Velour Eclipse"
        self.colors = [s[2] for s in SAMPLES]
        self.names = [s[1] for s in SAMPLES]
        self.label = "Sample outfit"
        self.select(index, False)

    def live(self, wardrobe, index=0, flip=0, indices=None):
        self.wardrobe = wardrobe
        self.flip = flip if len(wardrobe.views) == 2 else 0
        a = wardrobe.a
        self.title = title_for(a.src.name)
        self.indices = indices if indices is not None else list(range(len(a.variants)))
        self.colors = [wardrobe.swatches[i] for i in self.indices]
        self.names = [a.labels[a.variants[i].uid] for i in self.indices]
        index = self.indices.index(index) if index in self.indices else 0
        self.label = "Outfit preview" if wardrobe.views else "Base texture"
        self.select(index, False)

    def select(self, index, tween=True, original=False):
        self.original = original
        self.fade.stop()
        self.prev = getattr(self, "photo", None) if tween else None
        self.current = index % len(self.colors)
        if self.wardrobe:
            self.photo = pp(
                self.wardrobe.picture(-1 if self.original else self.indices[self.current], self.flip)
            )
        else:
            self.photo = sample_image(SAMPLES[self.current][0])
        if self.prev is not None:
            self.amount = 0.0
            self.fade.start()
        else:
            self.amount = 1.0
        self.update()

    def change(self, i):
        if i % len(self.colors) != self.current or self.original:
            self.select(i)
            self.picked.emit(self.current)

    def compare(self):
        if self.wardrobe:
            self.select(self.current, True, not self.original)

    def reverse(self):
        if self.wardrobe and len(self.wardrobe.views) > 1:
            self.flip = 1 - self.flip
            self.fit()
            self.select(self.current, True, self.original)

    def theme(self):
        self.night = not self.night
        self.update()

    def fit(self):
        self.zoom = 1.0
        self.offset = QPointF()
        self.update()

    def enlarge(self):
        if self.expanded:
            self.window().accept()
            return
        d = QDialog(self.window())
        d.setWindowTitle(self.title + " · Outfit preview")
        d.setStyleSheet("QDialog {background:#F5F5F9;}")
        box = col(d, 10)
        big = Stage(True)
        big.night = self.night
        if self.wardrobe:
            big.live(self.wardrobe, self.indices[self.current], self.flip, self.indices)
            if self.original:
                big.select(big.current, False, True)
        else:
            big.sample(self.current)
        box.addWidget(big)
        geom = self.screen().availableGeometry()
        d.resize(min(1420, int(geom.width() * 0.92)), min(1240, int(geom.height() * 0.90)))
        d.exec()
        self.night = big.night
        self.flip = big.flip
        self.select(big.current, False, big.original)
        self.picked.emit(self.current)
        d.deleteLater()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Left:
            self.change(self.current - 1)
        elif e.key() == Qt.Key.Key_Right:
            self.change(self.current + 1)
        elif e.key() == Qt.Key.Key_Space:
            self.reverse()
        elif e.key() == Qt.Key.Key_O:
            self.compare()
        elif e.key() == Qt.Key.Key_0:
            self.fit()
        else:
            super().keyPressEvent(e)

    def limit(self):
        self.offset = QPointF(
            max(-1, min(1, self.offset.x() / (self.width() * self.zoom * 0.35)))
            * self.width()
            * self.zoom
            * 0.35,
            max(-1, min(1, self.offset.y() / (self.height() * self.zoom * 0.4)))
            * self.height()
            * self.zoom
            * 0.4,
        )

    def wheelEvent(self, e):
        z = self.zoom
        self.zoom = max(1.0, min(4.5, self.zoom * math.pow(1.15, e.angleDelta().y() / 120)))
        anchor = e.position() - QPointF(self.width() / 2, self.height() / 2 - 26)
        self.offset = anchor + (self.offset - anchor) * (self.zoom / z)
        if self.zoom <= 1:
            self.fit()
        self.limit()
        self.update()
        e.accept()

    def mouseDoubleClickEvent(self, e):
        if any(r.contains(e.position()) for r, _, _ in self.hits):
            return
        if self.zoom > 1.0:
            self.fit()
        else:
            self.enlarge()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        for r, fn, hint in self.hits:
            if r.contains(e.position()):
                fn()
                return
        if self.zoom > 1.0:
            self.drag = e.position() - self.offset
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseReleaseEvent(self, e):
        self.drag = None

    def mouseMoveEvent(self, e):
        if self.drag is not None:
            self.offset = e.position() - self.drag
            self.limit()
            self.update()
            return
        for r, fn, hint in self.hits:
            if r.contains(e.position()):
                self.setCursor(HAND)
                self.setToolTip(hint)
                return
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.zoom > 1 else Qt.CursorShape.ArrowCursor)
        self.setToolTip(
            "Scroll to zoom, drag for details, double-click to reset"
            if self.zoom > 1
            else "Scroll to zoom, double-click to enlarge, arrow keys to switch colors"
        )

    def paintEvent(self, event):
        w = self.width()
        h = self.height()
        self.hits = []
        q = QPainter(self)
        q.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 22, 22)
        q.setClipPath(path)
        maincol = self.colors[self.current][0]
        night = self.night
        paper = "#262635" if night else "#ECEAFA"
        ink = "#FCFBFF" if night else "#29263D"
        dim = "#C9C9DC" if night else "#716F83"
        glass = QColor(20, 19, 33, 148) if night else QColor(255, 255, 255, 191)
        bright = QColor(maincol)
        if bright.saturationF() < 0.17:
            bright = QColor("#A89FC4")
        pastel = QColor.fromHsvF(bright.hueF(), 0.29, 0.94)
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, blend(pastel, paper, 0.10 if night else 0.23))
        g.setColorAt(0.68, blend(pastel, paper, 0.07 if night else 0.35))
        g.setColorAt(1, blend(pastel, paper, 0.12 if night else 0.18))
        q.fillRect(self.rect(), g)
        q.setPen(Qt.PenStyle.NoPen)

        def light(x, y, r, c, a):
            v = QRadialGradient(x, y, r)
            col = QColor(c)
            col.setAlpha(a)
            v.setColorAt(0, col)
            col.setAlpha(0)
            v.setColorAt(1, col)
            q.setBrush(v)
            q.drawEllipse(QPointF(x, y), r, r)

        light(w * 0.46, h * 0.40, max(w, h) * 0.63, "#FDFBFF", 44 if night else 240)
        light(w * 0.03, h * 0.85, w * 0.60, "#FFDFC8", 15 if night else 123)
        light(w * 0.98, h * 0.15, w * 0.70, "#B6C8FF", 20 if night else 155)
        # Etched concentric rings frame the garment and fade at the edges.
        cx = w * 0.5
        cy = h * 0.465
        radius = min(w * 0.396, h * 0.394)
        q.setBrush(Qt.BrushStyle.NoBrush)
        for scale, opacity in [(1.0, 138), (1.15, 100), (1.36, 68)]:
            q.setPen(QPen(QColor(255, 255, 255, int(opacity * (0.17 if night else 1))), 1.0))
            q.drawEllipse(QPointF(cx, cy), radius * scale, radius * scale)
        q.setPen(Qt.PenStyle.NoPen)
        parts = [
            (cx + radius * 0.85, cy - radius * 0.52, 5),
            (cx - radius * 0.948, cy + radius * 0.32, 4),
            (cx + radius * 1.12, cy + radius * 0.26, 3),
        ]
        for x, y, r in parts:
            q.setBrush(QColor(255, 255, 255, 80 if night else 225))
            q.drawEllipse(QPointF(x, y), r, r)
        foot = 84 if h > 540 else 72
        top = 28 if w >= 510 else 44
        ih = h - foot - top - 19
        maxw = w - 76 if w >= 460 else w - 46
        self.box = QRectF(max(0, cx - maxw * 0.5), top, maxw, ih)
        mid = self.box.center() + self.offset
        shadow_width = min(w * 0.30, ih * 0.38)
        if self.zoom <= 1.03:
            q.save()
            q.translate(cx, top + ih + 4)
            q.scale(1, 0.087)
            for s, a in [(1.15, 55), (0.58, 65)]:
                light(0, 0, shadow_width * s, "#312247" if not night else "#070712", a)
            q.restore()

        def draw_photo(photo, op):
            if op <= 0 or not photo or photo.isNull():
                return
            q.save()
            q.setOpacity(op)
            scale = min(ih / photo.height(), maxw / photo.width()) * self.zoom
            ww = scale * photo.width()
            hh = scale * photo.height()
            target = QRectF(mid.x() - ww / 2, mid.y() - hh / 2, ww, hh)
            q.drawPixmap(target, photo, QRectF(photo.rect()))
            q.restore()

        draw_photo(self.prev, 1.0 - self.amount)
        draw_photo(self.photo, self.amount)
        if self.zoom > 1.0:
            veil = QLinearGradient(0, h - foot - 54, 0, h)
            a = QColor(paper)
            a.setAlpha(0)
            veil.setColorAt(0, a)
            a.setAlpha(242)
            veil.setColorAt(0.54, a)
            veil.setColorAt(1, QColor(paper))
            q.fillRect(QRectF(0, h - foot - 54, w, foot + 54), veil)

        def capsule(r, rad=None):
            q.setPen(QPen(QColor(255, 255, 255, 22 if night else 142), 0.8))
            q.setBrush(glass)
            v = rad or r.height() / 2
            q.drawRoundedRect(r, v, v)

        def put(x, y, icon, fn, hint, size=36):
            r = QRectF(x, y, size, size)
            capsule(r)
            q.drawPixmap(round(x + (size - 18) / 2), round(y + (size - 18) / 2), pic(icon, ink, 18))
            self.hits.append((r, fn, hint))

        gap = 24 if w > 510 else 16
        badge_width = max(106, QFontMetrics(qfont(13, 500)).horizontalAdvance(self.label) + 51)
        badge = QRectF(gap, gap, badge_width, 34)
        capsule(badge)
        q.drawPixmap(gap + 13, gap + 9, pic("shirt" if not self.wardrobe else "box", ink, 16))
        q.setFont(qfont(13, 500))
        q.setPen(QColor(ink))
        q.drawText(badge.adjusted(36, 0, 0, 0), LEFT, self.label)
        put(
            w - gap - 36,
            gap,
            "close" if self.expanded else "expand",
            self.enlarge,
            "Exit full view" if self.expanded else "Enlarge",
        )
        put(
            w - gap - 79,
            gap,
            "sun" if night else "moon",
            self.theme,
            "Light background" if night else "Dark background",
        )
        if self.wardrobe:
            cp = QRectF(gap, gap + 42, 141 if self.original else 106, 33)
            if self.original:
                q.setBrush(QColor("#6752D9"))
                q.setPen(Qt.PenStyle.NoPen)
                q.drawRoundedRect(cp, 16, 16)
            else:
                capsule(cp)
            fg = "#FFFFFF" if self.original else ink
            q.drawPixmap(gap + 13, gap + 51, pic("swap", fg, 16))
            q.setPen(QColor(fg))
            q.setFont(qfont(13, 500))
            q.drawText(cp.adjusted(36, 0, 0, 0), LEFT, "Back to colors" if self.original else "Original")
            self.hits.append((cp, self.compare, "Compare original material (O)"))
        if self.zoom > 1.0:
            put(w - gap - 36, gap + 44, "refresh", self.fit, "Reset zoom")
        if self.wardrobe and len(self.wardrobe.views) > 1:
            b = QRectF(cx - 68, h - foot - 32, 136, 34)
            # Keep the switch against the right edge, clear of the model's shoes.
            b.moveLeft(w - gap - 136)
            b.moveTop(h - foot - 58)
            capsule(b)
            fill = QRectF(b.left() + 3 + self.flip * 65, b.top() + 3, 65, 28)
            q.setBrush(QColor("#7163CB" if night else "#343147"))
            q.setPen(Qt.PenStyle.NoPen)
            q.drawRoundedRect(fill, 14, 14)
            for k, lab in enumerate(("Front", "Back")):
                r = fill.translated((k - self.flip) * 65, 0)
                q.setPen(QColor("#FFFFFF" if k == self.flip else dim))
                q.setFont(qfont(13, 500))
                q.drawText(r, CENTER, lab)
                self.hits.append((r, self.reverse if k != self.flip else lambda: None, "Switch to " + lab))
        if len(self.colors) > 1:
            put(gap - 1, cy - 18, "left", lambda: self.change(self.current - 1), "Previous color", 36)
            put(w - gap - 35, cy - 18, "right", lambda: self.change(self.current + 1), "Next color", 36)
        # A rolling window of swatches — independent of the number of discovered variants.
        n = len(self.colors)
        dot_size = 33 if w > 492 and n <= 9 else 28
        available = w - min(
            265, max(205, QFontMetrics(qfont(23, 600, "Segoe UI")).horizontalAdvance(self.title) + 85)
        )
        count = min(max(1, int(available / (dot_size + 5))), n)
        start = min(max(0, self.current - count // 2), n - count)
        bw = (dot_size + 5) * count + 15
        bh = dot_size + 16
        r = QRectF(w - gap - bw, h - foot / 2 - bh / 2 - 6, bw, bh)
        capsule(r)
        for j in range(count):
            i = start + j
            xx = r.left() + 10 + j * (dot_size + 5)
            yy = r.center().y() - dot_size * 0.5
            tile = QRectF(xx, yy, dot_size, dot_size)
            self.hits.append((tile, lambda i=i: self.change(i), self.names[i]))
            if i == self.current and not self.original:
                q.setBrush(Qt.BrushStyle.NoBrush)
                q.setPen(QPen(QColor("#FFFFFF" if night else ACCENT), 1.8))
                q.drawEllipse(tile.adjusted(0.7, 0.7, -0.7, -0.7))
            tile.adjust(4.4, 4.4, -4.4, -4.4)
            g = QLinearGradient(tile.topLeft(), tile.bottomRight())
            ca, cb = self.colors[i]
            g.setColorAt(0, QColor(ca).lighter(120))
            g.setColorAt(0.60, QColor(ca))
            g.setColorAt(0.61, QColor(cb))
            g.setColorAt(1, QColor(cb))
            q.setBrush(g)
            q.setPen(QPen(QColor(40, 30, 66, 32), 1.0))
            q.drawEllipse(tile)
        ty = r.center().y()
        for s, sz, fgtext, wt, off in [
            (self.title, 23 if w > 545 else 19, ink, 600, -14),
            (
                "Original material"
                if self.original
                else (self.names[self.current] + "   ·   " + str(self.current + 1) + " / " + str(n))
                if self.wardrobe
                else ("Velour Eclipse   ·   " + self.names[self.current]),
                13,
                dim,
                400,
                14,
            ),
        ]:
            f = qfont(sz, wt, "Segoe UI")
            q.setFont(f)
            q.setPen(QColor(fgtext))
            region = QRectF(gap + 4, ty + off - 15, r.left() - gap - 17, 30)
            q.drawText(
                region,
                LEFT,
                QFontMetrics(f).elidedText(s, Qt.TextElideMode.ElideRight, int(region.width())),
            )
        q.end()
