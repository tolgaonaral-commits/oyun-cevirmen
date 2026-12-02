"""Oyunun üstünde duran şeffaf, tıklanamaz katman (kelime kartı, vurgular, altyazı) + bölge seçici."""
from __future__ import annotations
import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import QWidget

from . import theme as T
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


def _font(size, weight=QFont.Normal, italic=False, family=T.FONT) -> QFont:
    f = QFont(family)
    f.setPointSizeF(size)
    f.setWeight(weight)
    f.setItalic(italic)
    return f


def _text_h(font: QFont, width: int, text: str) -> int:
    return QFontMetrics(font).boundingRect(QRect(0, 0, int(width), 10000), Qt.TextWordWrap, text).height()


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
        self.capture_excluded = False

        self.highlights: list[tuple] = []      # ((x, y, w, h), level) fiziksel
        self.hover_box: tuple | None = None
        self.card: dict | None = None           # {"anchor", "data", "busy", "error"}
        self.card_alpha = 1.0
        self.region: tuple | None = None
        self.region_active = False
        self.sub_text = ""
        self.sub_src = ""
        self.sub_busy = False
        self.toast_text = ""
        self.toast_until = 0.0
        self.paused = False
        self.frame_until = 0.0                  # bölge çerçevesinin kısa süre görüneceği an
        self._frame_timer = QTimer(self, interval=40, timeout=self._frame_tick)
        self.area: dict | None = None           # alan analizi paneli {"rect", "data", "busy", "error"}
        self.area_alpha = 1.0
        self._area_timer = QTimer(self, interval=120, timeout=self.update)
        self._area_fade = QVariantAnimation(self)
        self._area_fade.setDuration(160)
        self._area_fade.valueChanged.connect(self._set_area_alpha)
        self._toast_timer = QTimer(self, singleShot=True, timeout=self.update)
        self._busy_timer = QTimer(self, interval=120, timeout=self.update)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(140)
        self._fade.valueChanged.connect(self._set_alpha)
        # Oyunların üstünde kalması için periyodik olarak en üste al
        self._topmost = QTimer(self, interval=2000, timeout=self.raise_)
        self._topmost.start()

    def _set_alpha(self, v):
        self.card_alpha = float(v)
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        try:
            self.capture_excluded = winapi.make_overlay(int(self.winId()), click_through=True, exclude_capture=True)
        except Exception:
            self.capture_excluded = False

    # ---------- durum güncelleme ----------
    def set_highlights(self, items):
        self.highlights = items
        self.update()

    def set_hover(self, box):
        if box != self.hover_box:
            self.hover_box = box
            self.update()

    def show_card(self, anchor, data: dict, busy=False, error: str | None = None):
        new = self.card is None or self.card["data"].get("word") != data.get("word") or self.card["anchor"] != anchor
        self.card = {"anchor": anchor, "data": data, "busy": busy, "error": error}
        if busy:
            self._busy_timer.start()
        else:
            self._busy_timer.stop()
        if new:
            self._fade.stop()
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()
        self.update()

    def hide_card(self):
        if self.card:
            self.card = None
            self.hover_box = None
            self._busy_timer.stop()
            self.update()

    # ---------- alan analizi ----------
    def _set_area_alpha(self, v):
        self.area_alpha = float(v)
        self.update()

    def show_area(self, rect, data: dict, busy=False, error: str | None = None):
        new = self.area is None or self.area["rect"] != rect
        self.area = {"rect": rect, "data": data, "busy": busy, "error": error}
        if busy:
            self._area_timer.start()
        else:
            self._area_timer.stop()
        if new:
            self._area_fade.stop()
            self._area_fade.setStartValue(0.0)
            self._area_fade.setEndValue(1.0)
            self._area_fade.start()
        self.update()

    def hide_area(self):
        if self.area:
            self.area = None
            self._area_timer.stop()
            self.update()

    def set_region(self, region, active):
        self.region, self.region_active = region, active
        if active and region:
            self.flash_region()
        else:
            self.sub_text = self.sub_src = ""
            self.frame_until = 0.0
            self._frame_timer.stop()
        self.update()

    def flash_region(self, seconds=2.5):
        """Altyazı bölgesini kısa süre gösterip yavaşça kaybeder."""
        self.frame_until = time.time() + seconds
        self._frame_timer.start()
        self.update()

    def _frame_tick(self):
        if time.time() >= self.frame_until:
            self._frame_timer.stop()
        self.update()

    def _region_frame_alpha(self) -> float:
        if not (self.region and self.region_active):
            return 0.0
        left = self.frame_until - time.time()
        if left > 0:
            return min(1.0, left / 0.6)  # son 0,6 sn'de yavaşça kaybolur
        return 0.45 if self.cfg["region_show_frame"] else 0.0

    def set_subtitle(self, text, src="", busy=False):
        self.sub_text, self.sub_busy = text, busy
        if src:
            self.sub_src = src
        self.update()

    def toast(self, text, ms=2400):
        self.toast_text = text
        self.toast_until = time.time() + ms / 1000
        self._toast_timer.start(ms + 50)
        self.update()

    # ---------- çizim ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        if not self.paused:
            self._paint_highlights(p)
            if self.hover_box:
                r = self.smap.rect_to_logical(*self.hover_box).adjusted(-4, -3, 4, 3)
                p.setPen(QPen(QColor(T.GOLD), 2))
                p.setBrush(QColor(255, 181, 71, 30))
                p.drawRoundedRect(r, 6, 6)
            if self.region and self.region_active:
                r = self.smap.rect_to_logical(*self.region)
                a = self._region_frame_alpha()
                if a > 0:
                    self._paint_region_frame(p, r, a, "💬 Altyazı bölgesi" if time.time() < self.frame_until else None)
                if self.sub_text or self.sub_busy:
                    self._paint_subtitle(p, r)
            if self.area:
                p.save()
                p.setOpacity(self.area_alpha)
                self._paint_area(p)
                p.restore()
            if self.card:
                p.setOpacity(self.card_alpha)
                self._paint_card(p)
                p.setOpacity(1)
        if self.toast_text and time.time() < self.toast_until:
            self._paint_toast(p)
        p.end()

    def _hl_color(self, level) -> QColor:
        if self.cfg["highlight_by_level"] and level in T.LEVEL_COLORS:
            return QColor(T.LEVEL_COLORS[level])
        return QColor(self.cfg["highlight_color"])

    def _paint_highlights(self, p: QPainter):
        style = self.cfg["highlight_style"]
        for box, level in self.highlights:
            r = self.smap.rect_to_logical(*box)
            c = self._hl_color(level)
            if style == "box":
                fill = QColor(c)
                fill.setAlpha(45)
                p.setPen(QPen(c, 1.5))
                p.setBrush(fill)
                p.drawRoundedRect(r.adjusted(-3, -2, 3, 2), 5, 5)
            elif style == "glow":
                p.setPen(Qt.NoPen)
                for i, a in enumerate((22, 34, 50)):
                    g = QColor(c)
                    g.setAlpha(a)
                    p.setBrush(g)
                    pad = 6 - i * 2
                    p.drawRoundedRect(r.adjusted(-pad, -pad / 2, pad, pad / 2), 8, 8)
            else:  # underline
                fill = QColor(c)
                fill.setAlpha(30)
                p.fillRect(r.adjusted(-1, -1, 1, 1), fill)
                p.setPen(QPen(c, 2.5, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(r.left(), r.bottom() + 2), QPointF(r.right(), r.bottom() + 2))

    def _paint_region_frame(self, p: QPainter, r: QRectF, alpha: float, label: str | None, color=T.PINK):
        """Kesik çizgili kutu yerine sade köşe işaretleri (ve kısa süre küçük bir etiket)."""
        p.save()
        p.setOpacity(p.opacity() * alpha)
        p.setPen(Qt.NoPen)
        fill = QColor(color)
        fill.setAlpha(16)
        p.setBrush(fill)
        p.drawRoundedRect(r, 8, 8)
        pen = QPen(QColor(color), 3, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        L = max(8.0, min(24.0, r.width() / 4, r.height() / 3))
        for cx, cy, dx, dy in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1),
                               (r.left(), r.bottom(), 1, -1), (r.right(), r.bottom(), -1, -1)):
            p.drawLine(QPointF(cx, cy), QPointF(cx + dx * L, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * L))
        if label:
            f = _font(9, QFont.DemiBold)
            p.setFont(f)
            text = label
            tw = QFontMetrics(f).horizontalAdvance(text) + 18
            th = QFontMetrics(f).height() + 6
            y = r.top() - th - 6 if r.top() - th - 6 > 0 else r.top() + 6
            lr = QRectF(r.left(), y, tw, th)
            p.setPen(Qt.NoPen)
            p.setBrush(T.accent_gradient(lr))
            p.drawRoundedRect(lr, th / 2, th / 2)
            p.setPen(QColor("#ffffff"))
            p.drawText(lr, Qt.AlignCenter, text)
        p.restore()

    def _paint_toast(self, p: QPainter):
        f = _font(11.5, QFont.DemiBold)
        p.setFont(f)
        fm = QFontMetrics(f)
        lines = self.toast_text.split("\n")
        tw = max(fm.horizontalAdvance(l) for l in lines) + 40
        th = fm.height() * len(lines) + 18
        r = QRectF((self.width() - tw) / 2, 22, tw, th)
        p.setPen(QPen(QColor(255, 181, 71, 160), 1.2))
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(61, 15, 44, 240))
        g.setColorAt(1, QColor(29, 8, 20, 240))
        p.setBrush(g)
        p.drawRoundedRect(r, th / 2 if len(lines) == 1 else 14, th / 2 if len(lines) == 1 else 14)
        p.setPen(QColor(T.TEXT))
        p.drawText(r, Qt.AlignCenter, self.toast_text)

    def _paint_subtitle(self, p: QPainter, region: QRectF):
        fsz = self.cfg["subtitle_font_size"]
        f = _font(fsz, QFont.DemiBold)
        fsrc = _font(max(9, fsz * 0.62), QFont.Normal, italic=True)
        w = max(region.width(), 460)
        inner = w - 32
        text = self.sub_text or "…"
        if self.sub_busy and self.sub_text:
            text += "  " + "•" * (1 + int(time.time() * 4) % 3)
        show_src = self.cfg["subtitle_show_original"] and self.sub_src
        h = _text_h(f, inner, text) + 22
        hs = _text_h(fsrc, inner, self.sub_src) + 6 if show_src else 0
        h += hs
        x = region.left() + (region.width() - w) / 2
        y = region.top() - h - 8 if self.cfg["region_box_position"] == "above" else region.bottom() + 8
        if y + h > self.height():
            y = region.top() - h - 8
        y = max(4, y)
        x = min(max(4, x), self.width() - w - 4)
        box = QRectF(x, y, w, h)
        g = QLinearGradient(box.topLeft(), box.bottomLeft())
        g.setColorAt(0, QColor(45, 11, 32, 228))
        g.setColorAt(1, QColor(22, 6, 16, 228))
        p.setPen(QPen(QColor(255, 255, 255, 35), 1))
        p.setBrush(g)
        p.drawRoundedRect(box, 14, 14)
        bar = QRectF(x + 14, y, w - 28, 3)
        p.fillRect(bar, T.accent_gradient(bar))
        cy = y + 11
        if show_src:
            p.setFont(fsrc)
            p.setPen(QColor(T.MUTED))
            p.drawText(QRectF(x + 16, cy, inner, hs), Qt.TextWordWrap | Qt.AlignHCenter, self.sub_src)
            cy += hs
        p.setFont(f)
        p.setPen(QColor("#fff7ea"))
        p.drawText(QRectF(x + 16, cy, inner, h), Qt.TextWordWrap | Qt.AlignHCenter, text)

    # ---------- alan analizi paneli ----------
    def _area_layout(self, base: float, W: float):
        a = self.area
        d = a["data"]
        pad = 18
        inner = W - 2 * pad
        F = {
            "head": _font(base + 2, QFont.Bold),
            "stat": _font(base - 2.5),
            "orig": _font(base - 2, italic=True),
            "trans": _font(base + 1, QFont.DemiBold),
            "label": _font(base - 3, QFont.Bold),
            "en": _font(base - 0.5, QFont.Bold),
            "tr": _font(base - 0.5, QFont.DemiBold),
            "note": _font(base - 2.5, italic=True),
            "notes": _font(base - 1.5),
            "foot": _font(base - 3.5),
        }
        blocks = [("head", QFontMetrics(F["head"]).height() + 8, None)]
        if self.cfg["area_show_original"] and d.get("text"):
            blocks.append(("orig", _text_h(F["orig"], inner - 12, d["text"]) + 10, d["text"]))
        if a.get("error"):
            blocks.append(("error", _text_h(F["trans"], inner, a["error"]) + 8, a["error"]))
        elif d.get("translation"):
            blocks.append(("trans", _text_h(F["trans"], inner, d["translation"]) + 8, d["translation"]))
        else:
            blocks.append(("wait", QFontMetrics(F["trans"]).height() + 8, d.get("stage") or "çevriliyor"))
        words = d.get("words") or []
        if words:
            fm_en = QFontMetrics(F["en"])
            colw = min(max(fm_en.horizontalAdvance(w["en"]) for w in words) + 26, inner * 0.42)
            blocks.append(("label", QFontMetrics(F["label"]).height() + 14, "ÖĞRENİLECEKLER"))
            for w in words:
                lh = _text_h(F["en"], colw - 14, w["en"])
                rh = _text_h(F["tr"], inner - colw, w["tr"])
                nh = _text_h(F["note"], inner - colw, w["note"]) if w.get("note") else 0
                blocks.append(("word", max(lh, rh + nh) + 8, (w, colw, rh)))
        if d.get("notes"):
            t = "💡 " + d["notes"]
            blocks.append(("notes", _text_h(F["notes"], inner - 12, t) + 16, t))
        blocks.append(("foot", QFontMetrics(F["foot"]).height() + 12, None))
        H = sum(b[1] for b in blocks) + 2 * pad - 6
        return F, blocks, H, pad, inner

    def _paint_area(self, p: QPainter):
        a = self.area
        d = a["data"]
        ar = self.smap.rect_to_logical(*a["rect"])
        self._paint_region_frame(p, ar, 0.9, None, T.GOLD)
        m, gap = 8, 14
        W = min(680.0, max(460.0, ar.width() * 0.9), self.width() - 2 * m)
        max_h = self.height() - 2 * m
        base = float(self.cfg["card_font_size"])
        while True:  # sığmıyorsa yazıyı biraz küçült
            F, blocks, H, pad, inner = self._area_layout(base, W)
            if H <= max_h or base <= 9:
                break
            base -= 1
        H = min(H, max_h)

        # konum: alanın sağı > solu > altı > üstü > sağ üst köşe (metni kapatmasın)
        if ar.right() + gap + W <= self.width() - m:
            x, y = ar.right() + gap, ar.top()
        elif ar.left() - gap - W >= m:
            x, y = ar.left() - gap - W, ar.top()
        elif ar.bottom() + gap + H <= self.height() - m:
            x, y = ar.left(), ar.bottom() + gap
        elif ar.top() - gap - H >= m:
            x, y = ar.left(), ar.top() - gap - H
        else:
            x, y = self.width() - W - m - 12, m + 60
        x = min(max(m, x), self.width() - W - m)
        y = min(max(m, y), self.height() - H - m)
        box = QRectF(x, y, W, H)

        p.setPen(Qt.NoPen)
        for i, al in enumerate((40, 25, 12)):
            p.setBrush(QColor(0, 0, 0, al))
            p.drawRoundedRect(box.adjusted(-i - 1, -i + 2, i + 1, i + 4), 18 + i, 18 + i)
        op = int(255 * max(0.88, self.cfg["card_opacity"]))
        g = QLinearGradient(box.topLeft(), box.bottomRight())
        g.setColorAt(0, QColor(70, 18, 50, op))
        g.setColorAt(1, QColor(26, 7, 18, op))
        p.setBrush(g)
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        p.drawRoundedRect(box, 16, 16)
        bar = QRectF(x + 16, y, W - 32, 3)
        p.fillRect(bar, T.accent_gradient(bar, T.GOLD, T.PINK))

        dots = "•" * (1 + int(time.time() * 6) % 3)
        p.save()
        p.setClipRect(box.adjusted(0, 0, 0, -2))
        cx, cy = x + pad, y + pad - 4
        for kind, h, val in blocks:
            r = QRectF(cx, cy, inner, h)
            if kind == "head":
                p.setFont(F["head"])
                p.setPen(QColor("#ffffff"))
                p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, "📖 Alan analizi")
                if a.get("busy"):
                    stat = "analiz ediliyor " + dots
                elif d.get("words"):
                    stat = f"{len(d['words'])} kelime / kalıp"
                else:
                    stat = ""
                p.setFont(F["stat"])
                p.setPen(QColor(T.DIM))
                p.drawText(r, Qt.AlignRight | Qt.AlignVCenter, stat)
            elif kind == "orig":
                p.fillRect(QRectF(cx, cy + 2, 3, h - 12), QColor(255, 255, 255, 50))
                p.setFont(F["orig"])
                p.setPen(QColor(T.DIM))
                p.drawText(QRectF(cx + 12, cy, inner - 12, h), Qt.TextWordWrap, val)
            elif kind == "trans":
                p.setFont(F["trans"])
                p.setPen(QColor("#fff7ea"))
                p.drawText(r, Qt.TextWordWrap, val)
            elif kind == "error":
                p.setFont(F["trans"])
                p.setPen(QColor("#ff9aa0"))
                p.drawText(r, Qt.TextWordWrap, val)
            elif kind == "wait":
                p.setFont(F["trans"])
                p.setPen(QColor(T.MUTED))
                p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, val + " " + dots)
            elif kind == "label":
                p.setPen(QPen(QColor(255, 255, 255, 25), 1))
                p.drawLine(QPointF(cx, cy + 4), QPointF(cx + inner, cy + 4))
                p.setFont(F["label"])
                p.setPen(QColor(T.GOLD))
                p.drawText(QRectF(cx, cy + 8, inner, h - 8), Qt.AlignLeft | Qt.AlignVCenter, val)
            elif kind == "word":
                w, colw, rh = val
                lvl = w.get("level")
                dot = QColor(T.LEVEL_COLORS.get(lvl, T.DIM)) if lvl else QColor("#c8a0ff")  # mor: kalıp/deyim
                fm = QFontMetrics(F["en"])
                p.setPen(Qt.NoPen)
                p.setBrush(dot)
                p.drawEllipse(QPointF(cx + 4, cy + fm.height() / 2 + 1), 3.5, 3.5)
                p.setFont(F["en"])
                p.setPen(QColor("#ffffff"))
                p.drawText(QRectF(cx + 14, cy, colw - 14, h), Qt.TextWordWrap, w["en"])
                p.setFont(F["tr"])
                p.setPen(QColor(T.GOLD))
                p.drawText(QRectF(cx + colw, cy, inner - colw, rh), Qt.TextWordWrap, w["tr"])
                if w.get("note"):
                    p.setFont(F["note"])
                    p.setPen(QColor(T.MUTED))
                    p.drawText(QRectF(cx + colw, cy + rh, inner - colw, h - rh), Qt.TextWordWrap, w["note"])
            elif kind == "notes":
                p.fillRect(QRectF(cx, cy + 8, 3, h - 14), QColor(255, 79, 139, 140))
                p.setFont(F["notes"])
                p.setPen(QColor("#f6cfe0"))
                p.drawText(QRectF(cx + 12, cy + 7, inner - 12, h - 7), Qt.TextWordWrap, val)
            elif kind == "foot":
                p.setPen(QPen(QColor(255, 255, 255, 25), 1))
                p.drawLine(QPointF(cx, cy + 4), QPointF(cx + inner, cy + 4))
                p.setFont(F["foot"])
                keys = [f"{self.cfg['key_hide_card']} kapat"]
                if self.cfg["tts_enabled"]:
                    keys.append(f"{self.cfg['key_speak']} dinle")
                keys.append(f"{self.cfg['key_area']} yeni alan")
                p.setPen(QColor(T.DIM))
                fr = QRectF(cx, cy + 7, inner, h - 7)
                p.drawText(fr, Qt.AlignLeft | Qt.AlignVCenter, "   ".join(keys))
                if not a.get("busy") and d.get("source"):
                    info = d["source"] + (f" · {d['ms']} ms" if d.get("ms") else " · önbellekten")
                    p.drawText(fr, Qt.AlignRight | Qt.AlignVCenter, info)
            cy += h
        p.restore()

    def _paint_card(self, p: QPainter):
        c = self.card
        d = c["data"]
        W = self.cfg["card_width"]
        base = self.cfg["card_font_size"]
        pad = 18
        inner = W - 2 * pad - 4
        word = d.get("word", "")
        level = d.get("level", "")
        f_word = _font(base + 6, QFont.Bold)
        f_sub = _font(base - 2)
        f_main = _font(base + 4, QFont.Bold)
        f_body = _font(base - 0.5)
        f_expl = _font(base - 1, italic=True)
        f_chip = _font(base - 2.5, QFont.DemiBold)
        f_foot = _font(base - 3.5)

        # --- içerik ölçümleri
        blocks = []  # (tür, yükseklik, veri)
        blocks.append(("head", QFontMetrics(f_word).height() + 2, None))
        lemma = d.get("lemma") or ""
        sub = "  ·  ".join(x for x in [
            d.get("ipa") and "/" + d["ipa"].strip("/") + "/",
            d.get("pos", ""),
            ("kök: " + lemma) if lemma and lemma.lower() != word.lower() else ""] if x)
        if sub:
            blocks.append(("sub", _text_h(f_sub, inner, sub) + 8, sub))
        if d.get("phrase"):
            blocks.append(("phrase", QFontMetrics(f_chip).height() + 10, "kalıp:  " + d["phrase"]))
        if c.get("error"):
            blocks.append(("error", _text_h(f_body, inner, c["error"]) + 6, c["error"]))
        elif d.get("in_context"):
            blocks.append(("main", _text_h(f_main, inner, d["in_context"]) + 8, d["in_context"]))
        else:
            blocks.append(("wait", QFontMetrics(f_body).height() + 6, "çevriliyor"))
        chips = d.get("meanings") or []
        if chips:
            fm = QFontMetrics(f_chip)
            rows, xw = 1, 0
            for m in chips:
                cw = fm.horizontalAdvance(m) + 18
                if xw and xw + cw > inner:
                    rows, xw = rows + 1, 0
                xw += cw + 6
            blocks.append(("chips", rows * (fm.height() + 10) + 4, chips))
        if d.get("explanation"):
            blocks.append(("expl", _text_h(f_expl, inner, d["explanation"]) + 8, d["explanation"]))
        if d.get("context_tr"):
            blocks.append(("ctx", _text_h(f_body, inner - 12, d["context_tr"]) + 10, d["context_tr"]))
        blocks.append(("foot", QFontMetrics(f_foot).height() + 10, None))
        H = sum(b[1] for b in blocks) + 2 * pad - 4

        # --- konum
        if self.cfg["card_position"] == "corner":
            x, y = self.width() - W - 28, 80
        else:
            ax, ay, aw, ah = c["anchor"]
            a = self.smap.rect_to_logical(ax, ay, aw, ah)
            x = a.left() + a.width() / 2 - W / 2
            # ekranın alt yarısındaki kelimelerde (altyazı/diyalog) kartı yukarı aç, metni kapatmasın
            below = a.center().y() < self.height() * 0.5
            y = a.bottom() + 12 if below else a.top() - H - 12
            if below and y + H > self.height() - 6:
                y = a.top() - H - 12
            elif not below and y < 6:
                y = a.bottom() + 12
        x = min(max(6, x), self.width() - W - 6)
        y = min(max(6, y), self.height() - H - 6)
        y += (1 - self.card_alpha) * 8  # açılırken hafif yukarı kayma
        box = QRectF(x, y, W, H)

        # --- arka plan
        p.setPen(Qt.NoPen)
        for i, a in enumerate((40, 25, 12)):
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(box.adjusted(-i - 1, -i + 2, i + 1, i + 4), 18 + i, 18 + i)
        g = QLinearGradient(box.topLeft(), box.bottomRight())
        g.setColorAt(0, QColor(70, 18, 50, int(255 * self.cfg["card_opacity"])))
        g.setColorAt(1, QColor(26, 7, 18, int(255 * self.cfg["card_opacity"])))
        p.setBrush(g)
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        p.drawRoundedRect(box, 16, 16)
        bar = QRectF(x + 1.5, y + 14, 4, H - 28)
        bp = QPainterPath()
        bp.addRoundedRect(bar, 2, 2)
        p.fillPath(bp, T.accent_gradient(bar, T.GOLD, T.PINK))

        cx, cy = x + pad + 4, y + pad - 4
        for kind, h, val in blocks:
            r = QRectF(cx, cy, inner, h)
            if kind == "head":
                p.setFont(f_word)
                p.setPen(QColor("#ffffff"))
                p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, word)
                if level:
                    fc = f_chip
                    fm = QFontMetrics(fc)
                    cw = fm.horizontalAdvance(level) + 18
                    chip = QRectF(cx + inner - cw, cy + (h - fm.height() - 6) / 2, cw, fm.height() + 6)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(T.LEVEL_COLORS.get(level, T.DIM)))
                    p.drawRoundedRect(chip, chip.height() / 2, chip.height() / 2)
                    p.setFont(fc)
                    p.setPen(QColor(T.BG_DEEP))
                    p.drawText(chip, Qt.AlignCenter, level)
            elif kind == "sub":
                p.setFont(f_sub)
                p.setPen(QColor(T.DIM))
                p.drawText(r, Qt.TextWordWrap, val)
            elif kind == "phrase":
                p.setFont(f_chip)
                fm = QFontMetrics(f_chip)
                cr = QRectF(cx, cy, fm.horizontalAdvance(val) + 18, fm.height() + 4)
                p.setPen(QPen(QColor(200, 160, 255, 160), 1))
                p.setBrush(QColor(140, 90, 220, 60))
                p.drawRoundedRect(cr, cr.height() / 2, cr.height() / 2)
                p.setPen(QColor("#e4d2ff"))
                p.drawText(cr, Qt.AlignCenter, val)
            elif kind == "main":
                p.setFont(f_main)
                p.setPen(QColor(T.GOLD))
                p.drawText(r, Qt.TextWordWrap, val)
            elif kind == "error":
                p.setFont(f_body)
                p.setPen(QColor("#ff9aa0"))
                p.drawText(r, Qt.TextWordWrap, val)
            elif kind == "wait":
                p.setFont(f_body)
                p.setPen(QColor(T.MUTED))
                p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, val + " " + "•" * (1 + int(time.time() * 6) % 3))
            elif kind == "chips":
                p.setFont(f_chip)
                fm = QFontMetrics(f_chip)
                xx, yy = cx, cy
                for m in val:
                    cw = fm.horizontalAdvance(m) + 18
                    if xx > cx and xx + cw > cx + inner:
                        xx, yy = cx, yy + fm.height() + 10
                    cr = QRectF(xx, yy, cw, fm.height() + 6)
                    p.setPen(QPen(QColor(255, 255, 255, 45), 1))
                    p.setBrush(QColor(255, 255, 255, 22))
                    p.drawRoundedRect(cr, cr.height() / 2, cr.height() / 2)
                    p.setPen(QColor(T.TEXT))
                    p.drawText(cr, Qt.AlignCenter, m)
                    xx += cw + 6
            elif kind == "expl":
                p.setFont(f_expl)
                p.setPen(QColor(T.MUTED))
                p.drawText(r, Qt.TextWordWrap, val)
            elif kind == "ctx":
                q = QRectF(cx, cy + 2, 3, h - 10)
                p.fillRect(q, QColor(255, 79, 139, 140))
                p.setFont(f_body)
                p.setPen(QColor("#f6cfe0"))
                p.drawText(QRectF(cx + 12, cy + 1, inner - 12, h), Qt.TextWordWrap, val)
            elif kind == "foot":
                p.setPen(QPen(QColor(255, 255, 255, 25), 1))
                p.drawLine(QPointF(cx, cy + 3), QPointF(cx + inner, cy + 3))
                p.setFont(f_foot)
                keys = [f"{self.cfg['key_mark_known']} biliyorum", f"{self.cfg['key_hide_card']} kapat"]
                if self.cfg["tts_enabled"]:
                    keys.insert(1, f"{self.cfg['key_speak']} dinle")
                p.setPen(QColor(T.DIM))
                fr = QRectF(cx, cy + 6, inner, h - 6)
                p.drawText(fr, Qt.AlignLeft | Qt.AlignVCenter, "   ".join(keys))
                info = []
                if d.get("count", 0) > 1:
                    info.append(f"{d['count']}. bakış")
                if c.get("busy"):
                    info.append("•" * (1 + int(time.time() * 6) % 3))
                elif d.get("source"):
                    info.append(d["source"] + (f" · {d['ms']} ms" if d.get("ms") else ""))
                p.drawText(fr, Qt.AlignRight | Qt.AlignVCenter, "  ·  ".join(info))
            cy += h


class RegionSelector(QWidget):
    """Fareyle sürükleyerek altyazı/diyalog bölgesi seç. ESC iptal."""
    selected = Signal(object)  # (x, y, w, h) fiziksel veya None

    def __init__(self, smap: ScreenMap,
                 message="Çevrilecek bölgeyi (altyazı / diyalog kutusu) fareyle seç   ·   ESC: iptal",
                 color=T.PINK):
        super().__init__(None)
        self.smap = smap
        self.message = message
        self.color = color
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setGeometry(smap.geo)
        self.setCursor(Qt.CrossCursor)
        self.a = self.b = None

    def start(self):
        self.a = self.b = None
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
            self.selected.emit(None)

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.close()
            self.selected.emit(None)
            return
        self.a = self.b = e.position()
        self.update()

    def mouseMoveEvent(self, e):
        if self.a is not None:
            self.b = e.position()
            self.update()

    def mouseReleaseEvent(self, e):
        if self.a is None:
            return
        self.b = e.position()
        r = QRectF(self.a, self.b).normalized()
        self.close()
        if r.width() < 20 or r.height() < 10:
            self.selected.emit(None)
            return
        x, y = self.smap.to_physical(r.left(), r.top())
        d = self.smap.dpr
        self.selected.emit((int(x), int(y), int(r.width() * d), int(r.height() * d)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(20, 4, 14, 120))
        f = _font(15, QFont.DemiBold)
        p.setFont(f)
        msg = self.message
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(msg) + 48
        pill = QRectF((self.width() - tw) / 2, 36, tw, fm.height() + 20)
        p.setPen(QPen(QColor(255, 181, 71, 180), 1.2))
        p.setBrush(QColor(45, 11, 32, 235))
        p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        p.setPen(QColor("#ffffff"))
        p.drawText(pill, Qt.AlignCenter, msg)
        if self.a is not None and self.b is not None:
            r = QRectF(self.a, self.b).normalized()
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(r, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(self.color), 2))
            p.drawRoundedRect(r, 4, 4)
            p.setFont(_font(10, QFont.DemiBold))
            p.setPen(QColor(T.GOLD))
            p.drawText(QPointF(r.left(), r.top() - 6), f"{int(r.width() * self.smap.dpr)} × "
                                                         f"{int(r.height() * self.smap.dpr)}")
        p.end()
