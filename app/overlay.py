"""Oyunun üstünde duran şeffaf, tıklanamaz katman + bölge seçici."""
from __future__ import annotations
import time

from PySide6.QtCore import Qt, QRect, QRectF, QPointF, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QBrush, QGuiApplication
from PySide6.QtWidgets import QWidget

from . import winapi


class ScreenMap:
    """Fiziksel piksel (OCR/yakalama) <-> Qt mantıksal koordinat dönüşümü (Windows ölçeklendirme %125/%150 vs.)."""

    def __init__(self, screen, mon: dict):
        self.screen = screen
        self.mon = mon
        self.geo = screen.geometry()
        self.dpr = screen.devicePixelRatio() or 1.0

    def to_logical(self, x, y):
        return (x - self.mon["left"]) / self.dpr, (y - self.mon["top"]) / self.dpr

    def rect_to_logical(self, x, y, w, h) -> QRectF:
        lx, ly = self.to_logical(x, y)
        return QRectF(lx, ly, w / self.dpr, h / self.dpr)

    def to_physical(self, lx, ly):
        return lx * self.dpr + self.mon["left"], ly * self.dpr + self.mon["top"]


class Overlay(QWidget):
    def __init__(self, cfg, smap: ScreenMap):
        super().__init__(None)
        self.cfg = cfg
        self.smap = smap
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(smap.geo)

        self.highlights: list[tuple] = []     # (x, y, w, h) fiziksel
        self.hover_box: tuple | None = None
        self.card: dict | None = None          # {"state": loading/ok/error, "data":..., "anchor": (x,y,w,h)}
        self.region: tuple | None = None
        self.region_active = False
        self.sub_text = ""
        self.sub_busy = False
        self.toast_text = ""
        self.toast_until = 0.0
        self._toast_timer = QTimer(self, singleShot=True, timeout=self.update)

        # Oyunların üstünde kalması için periyodik olarak en üste al
        self._topmost = QTimer(self, interval=2000, timeout=self.raise_)
        self._topmost.start()

    def showEvent(self, e):
        super().showEvent(e)
        try:
            ok = winapi.make_overlay(int(self.winId()), click_through=True, exclude_capture=True)
            self.capture_excluded = ok
        except Exception:
            self.capture_excluded = False

    # ---------- durum güncelleme ----------
    def set_highlights(self, boxes):
        self.highlights = boxes
        self.update()

    def set_hover(self, box):
        if box != self.hover_box:
            self.hover_box = box
            self.update()

    def show_card(self, anchor, state, data=None):
        self.card = {"anchor": anchor, "state": state, "data": data or {}, "t": time.time()}
        self.update()

    def hide_card(self):
        if self.card:
            self.card = None
            self.hover_box = None
            self.update()

    def set_region(self, region, active):
        self.region, self.region_active = region, active
        if not active:
            self.sub_text = ""
        self.update()

    def set_subtitle(self, text, busy=False):
        self.sub_text, self.sub_busy = text, busy
        self.update()

    def toast(self, text, ms=2200):
        self.toast_text = text
        self.toast_until = time.time() + ms / 1000
        self._toast_timer.start(ms + 50)
        self.update()

    # ---------- çizim ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        hl = QColor(self.cfg["highlight_color"])

        for (x, y, w, h) in self.highlights:
            r = self.smap.rect_to_logical(x, y, w, h)
            fill = QColor(hl); fill.setAlpha(40)
            p.fillRect(r.adjusted(-1, -1, 1, 1), fill)
            pen = QPen(hl, 2); p.setPen(pen)
            p.drawLine(QPointF(r.left(), r.bottom() + 1), QPointF(r.right(), r.bottom() + 1))

        if self.hover_box:
            r = self.smap.rect_to_logical(*self.hover_box).adjusted(-3, -2, 3, 2)
            p.setPen(QPen(QColor("#4fc3f7"), 2)); p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 4, 4)

        if self.region:
            r = self.smap.rect_to_logical(*self.region)
            pen = QPen(QColor(79, 195, 247, 150 if self.region_active else 70), 1, Qt.DashLine)
            p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawRect(r)
            if self.region_active and (self.sub_text or self.sub_busy):
                self._paint_subtitle(p, r)

        if self.card:
            self._paint_card(p)

        if self.toast_text and time.time() < self.toast_until:
            f = QFont("Segoe UI", 12, QFont.DemiBold); p.setFont(f)
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(self.toast_text) + 32
            r = QRectF((self.width() - tw) / 2, 24, tw, fm.height() + 16)
            p.setPen(Qt.NoPen); p.setBrush(QColor(20, 22, 28, 225)); p.drawRoundedRect(r, 10, 10)
            p.setPen(QColor("#ffffff")); p.drawText(r, Qt.AlignCenter, self.toast_text)
        p.end()

    def _paint_subtitle(self, p: QPainter, region: QRectF):
        fsz = self.cfg["card_font_size"] + 4
        f = QFont("Segoe UI", fsz, QFont.DemiBold)
        fm = QFontMetrics(f)
        w = max(region.width(), 420)
        text = self.sub_text or "…"
        if self.sub_busy and self.sub_text:
            text += "  ⏳"
        br = fm.boundingRect(QRect(0, 0, int(w - 28), 4000), Qt.TextWordWrap, text)
        h = br.height() + 20
        x = region.left() + (region.width() - w) / 2
        if self.cfg["region_box_position"] == "above":
            y = region.top() - h - 6
        else:
            y = region.bottom() + 6
        if y + h > self.height():
            y = region.top() - h - 6
        y = max(4, y)
        x = min(max(4, x), self.width() - w - 4)
        box = QRectF(x, y, w, h)
        p.setPen(Qt.NoPen); p.setBrush(QColor(10, 12, 16, 215)); p.drawRoundedRect(box, 10, 10)
        p.setFont(f); p.setPen(QColor("#fff7d6"))
        p.drawText(box.adjusted(14, 10, -14, -10), Qt.TextWordWrap | Qt.AlignHCenter, text)

    def _paint_card(self, p: QPainter):
        c = self.card
        d = c["data"]
        W = self.cfg["card_width"]
        base = self.cfg["card_font_size"]
        pad = 14
        inner = W - 2 * pad
        sections = []  # (text, font, color, spacing_after)

        def add(text, size, color, bold=False, italic=False, gap=6):
            if text:
                f = QFont("Segoe UI", size, QFont.Bold if bold else QFont.Normal)
                f.setItalic(italic)
                sections.append((text, f, QColor(color), gap))

        word = d.get("word", "")
        if c["state"] == "loading":
            add(word, base + 5, "#ffffff", bold=True)
            add("çevriliyor…", base, "#9aa4b2", italic=True, gap=0)
        elif c["state"] == "error":
            add(word, base + 5, "#ffffff", bold=True)
            add(d.get("error", "Hata"), base, "#ff8a80", gap=0)
        else:
            lemma = d.get("lemma") or word
            title = word if lemma.lower() == word.lower() else f"{word}  →  {lemma}"
            add(title, base + 5, "#ffffff", bold=True, gap=2)
            sub = "  ·  ".join(x for x in [d.get("ipa", "") and f"/{d['ipa'].strip('/')}/", d.get("pos", "")] if x)
            add(sub, base - 1, "#9aa4b2", gap=8)
            if d.get("phrase"):
                add(f"kalıp: {d['phrase']}", base, "#b39ddb", bold=True, gap=4)
            add(d.get("in_context", ""), base + 4, "#ffd54f", bold=True, gap=8)
            if d.get("meanings"):
                add("Diğer anlamlar: " + ", ".join(d["meanings"]), base, "#e0e6ee", gap=8)
            add(d.get("explanation", ""), base - 1, "#c5cbd3", italic=True, gap=8)
            add(d.get("context_tr", ""), base - 1, "#8fd3a8", gap=8)
            keys = f"{self.cfg['key_mark_known']}: biliyorum   {self.cfg['key_hide_card']}: kapat"
            add(f"{keys}   ·   {d.get('source', '')}", base - 3, "#6b7480", gap=0)

        heights = []
        for text, f, _col, gap in sections:
            fm = QFontMetrics(f)
            heights.append(fm.boundingRect(QRect(0, 0, inner, 4000), Qt.TextWordWrap, text).height())
        H = sum(heights) + sum(s[3] for s in sections) + 2 * pad

        ax, ay, aw, ah = c["anchor"]
        a = self.smap.rect_to_logical(ax, ay, aw, ah)
        x = a.left() + a.width() / 2 - W / 2
        y = a.bottom() + 10
        if y + H > self.height() - 4:
            y = a.top() - H - 10
        x = min(max(4, x), self.width() - W - 4)
        y = min(max(4, y), self.height() - H - 4)

        box = QRectF(x, y, W, H)
        bg = QColor(18, 21, 27); bg.setAlphaF(self.cfg["card_opacity"])
        p.setPen(QPen(QColor(255, 255, 255, 40), 1)); p.setBrush(bg)
        p.drawRoundedRect(box, 12, 12)
        p.fillRect(QRectF(x + 1, y + 10, 3, H - 20), QColor("#ffd54f"))
        cy = y + pad
        for (text, f, col, gap), h in zip(sections, heights):
            p.setFont(f); p.setPen(col)
            p.drawText(QRectF(x + pad, cy, inner, h + 2), Qt.TextWordWrap, text)
            cy += h + gap


class RegionSelector(QWidget):
    """Fareyle sürükleyerek altyazı/diyalog bölgesi seç. ESC iptal."""
    selected = Signal(object)  # (x, y, w, h) fiziksel veya None

    def __init__(self, smap: ScreenMap):
        super().__init__(None)
        self.smap = smap
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setGeometry(smap.geo)
        self.setCursor(Qt.CrossCursor)
        self.a = self.b = None

    def start(self):
        self.a = self.b = None
        self.show()
        self.raise_(); self.activateWindow(); self.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close(); self.selected.emit(None)

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.close(); self.selected.emit(None); return
        self.a = self.b = e.position(); self.update()

    def mouseMoveEvent(self, e):
        if self.a is not None:
            self.b = e.position(); self.update()

    def mouseReleaseEvent(self, e):
        if self.a is None:
            return
        self.b = e.position()
        r = QRectF(self.a, self.b).normalized()
        self.close()
        if r.width() < 20 or r.height() < 10:
            self.selected.emit(None); return
        x, y = self.smap.to_physical(r.left(), r.top())
        d = self.smap.dpr
        self.selected.emit((int(x), int(y), int(r.width() * d), int(r.height() * d)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        p.setPen(QColor("#ffffff")); p.setFont(QFont("Segoe UI", 16, QFont.DemiBold))
        p.drawText(QRectF(0, 40, self.width(), 40), Qt.AlignCenter,
                   "Çevrilecek bölgeyi (altyazı / diyalog kutusu) fareyle seç  ·  ESC: iptal")
        if self.a is not None and self.b is not None:
            r = QRectF(self.a, self.b).normalized()
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(r, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setPen(QPen(QColor("#4fc3f7"), 2)); p.drawRect(r)
        p.end()
