"""Ortak arayüz parçaları: anahtar (toggle), segment seçici, tuş yakalayıcı, kartlar, banner."""
from __future__ import annotations
import time

from PySide6.QtCore import QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from . import theme as T


def label(text="", obj: str | None = None, wrap=False, rich=False) -> QLabel:
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    if wrap:
        l.setWordWrap(True)
    if rich:
        l.setTextFormat(Qt.RichText)
        l.setOpenExternalLinks(True)
    return l


def hbox(*items, spacing=10, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, int):
            lay.addSpacing(it)
        elif isinstance(it, QWidget):
            lay.addWidget(it)
        else:
            lay.addLayout(it)
    return lay


def vbox(*items, spacing=10, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, int):
            lay.addSpacing(it)
        elif isinstance(it, QWidget):
            lay.addWidget(it)
        else:
            lay.addLayout(it)
    return lay


def button(text, obj=None, cb=None, tip=None) -> QPushButton:
    b = QPushButton(text)
    if obj:
        b.setObjectName(obj)
    if cb:
        b.clicked.connect(cb)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def card(margins=(20, 18, 20, 18), spacing=10) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return f, lay


def level_chip(level: str) -> QLabel:
    c = T.LEVEL_COLORS.get(level, T.DIM)
    l = QLabel(level)
    l.setAlignment(Qt.AlignCenter)
    l.setStyleSheet(f"background:{c}; color:{T.BG_DEEP}; border-radius:9px; padding:2px 8px;"
                    "font-weight:800; font-size:11px;")
    return l


def time_ago(ts: float) -> str:
    d = time.time() - (ts or 0)
    if d < 60:
        return "az önce"
    if d < 3600:
        return f"{int(d // 60)} dk önce"
    if d < 86400:
        return f"{int(d // 3600)} sa önce"
    if d < 2 * 86400:
        return "dün"
    return f"{int(d // 86400)} gün önce"


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(46, 26)
        self._pos = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.valueChanged.connect(self._set_pos)
        self.toggled.connect(self._animate)

    def _set_pos(self, v):
        self._pos = float(v)
        self.update()

    def _animate(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def set_silent(self, on: bool):
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self._pos = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawRoundedRect(r, h / 2, h / 2)
        if self._pos > 0:
            p.setOpacity(self._pos)
            p.setPen(Qt.NoPen)
            p.setBrush(T.accent_gradient(r))
            p.drawRoundedRect(r, h / 2, h / 2)
            p.setOpacity(1)
        d = h - 6
        x = 3 + self._pos * (w - d - 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, 3, d, d))
        p.end()


class Segmented(QWidget):
    changed = Signal(object)

    def __init__(self, options: list[tuple], current=None):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.values = []
        for i, (val, text) in enumerate(options):
            b = QPushButton(text)
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.group.addButton(b, i)
            self.values.append(val)
            lay.addWidget(b)
            if val == current:
                b.setChecked(True)
        lay.addStretch(1)
        self.group.idClicked.connect(lambda i: self.changed.emit(self.values[i]))

    def set_value(self, val):
        if val in self.values:
            self.group.button(self.values.index(val)).setChecked(True)


# Qt tuşu -> uygulamanın tuş adı
def _qt_key_name(e) -> str | None:
    k = e.key()
    if Qt.Key_F1 <= k <= Qt.Key_F24:
        return f"F{k - Qt.Key_F1 + 1}"
    if e.modifiers() & Qt.KeypadModifier and Qt.Key_0 <= k <= Qt.Key_9:
        return f"NUMPAD{k - Qt.Key_0}"
    if Qt.Key_A <= k <= Qt.Key_Z or Qt.Key_0 <= k <= Qt.Key_9:
        return chr(k)
    return {Qt.Key_Alt: "ALT", Qt.Key_AltGr: "RALT", Qt.Key_Control: "CTRL", Qt.Key_Shift: "SHIFT",
            Qt.Key_CapsLock: "CAPSLOCK", Qt.Key_Insert: "INSERT", Qt.Key_Delete: "DELETE", Qt.Key_Home: "HOME",
            Qt.Key_End: "END", Qt.Key_PageUp: "PAGEUP", Qt.Key_PageDown: "PAGEDOWN", Qt.Key_Pause: "PAUSE",
            Qt.Key_Space: "SPACE", Qt.Key_Tab: "TAB", Qt.Key_Backspace: "BACKSPACE"}.get(k)


KEY_LABELS = {"MOUSE4": "Fare Yan 1", "MOUSE5": "Fare Yan 2", "MMB": "Fare Orta", "CAPSLOCK": "Caps Lock",
              "PAGEUP": "Page Up", "PAGEDOWN": "Page Down", "SPACE": "Boşluk"}


def key_label(name: str) -> str:
    return KEY_LABELS.get(name, name or "—")


class KeyCaptureButton(QPushButton):
    """Tıkla -> 'Bir tuşa bas…' -> basılan klavye/fare tuşunu kaydeder. ESC iptal."""
    captured = Signal(str)

    def __init__(self, value: str, on_capture_state=None):
        super().__init__(key_label(value))
        self.setObjectName("KeyCap")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.value = value
        self.on_capture_state = on_capture_state
        self.clicked.connect(self._start)

    def _start(self):
        if self.isChecked():
            self.setText("Bir tuşa bas…")
            self.setFocus()
            self.grabKeyboard()
            if self.on_capture_state:
                self.on_capture_state(True)
        else:
            self._finish(None)

    def _finish(self, name):
        self.releaseKeyboard()
        self.setChecked(False)
        if name:
            self.value = name
            self.captured.emit(name)
        self.setText(key_label(self.value))
        if self.on_capture_state:
            self.on_capture_state(False)

    def set_value(self, v):
        self.value = v
        self.setText(key_label(v))

    def keyPressEvent(self, e):
        if not self.isChecked():
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Escape:
            self._finish(None)
            return
        name = _qt_key_name(e)
        if name:
            self._finish(name)

    def mousePressEvent(self, e):
        if self.isChecked():
            m = {Qt.BackButton: "MOUSE4", Qt.ForwardButton: "MOUSE5", Qt.MiddleButton: "MMB"}.get(e.button())
            if m:
                self._finish(m)
                return
            if e.button() == Qt.RightButton:
                self._finish(None)
                return
        super().mousePressEvent(e)

    def focusOutEvent(self, e):
        if self.isChecked():
            self._finish(None)
        super().focusOutEvent(e)


class GradientFrame(QFrame):
    """Degrade arka planlı, yuvarlak köşeli kart (mod kartları için)."""

    def __init__(self, c1: str, c2: str, radius=18, glow: str | None = None):
        super().__init__()
        self.c1, self.c2, self.radius, self.glow = c1, c2, radius, glow
        self.active = False

    def set_active(self, on: bool):
        self.active = on
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(self.c1))
        g.setColorAt(1, QColor(self.c2))
        p.fillPath(path, g)
        if self.glow:
            rg = QRadialGradient(r.topRight(), r.width() * 0.8)
            c = QColor(self.glow)
            c.setAlpha(90 if self.active else 45)
            rg.setColorAt(0, c)
            c2 = QColor(self.glow)
            c2.setAlpha(0)
            rg.setColorAt(1, c2)
            p.fillPath(path, rg)
        pen = QPen(QColor(T.GOLD) if self.active else QColor(255, 255, 255, 35), 2 if self.active else 1)
        p.setPen(pen)
        p.drawPath(path)
        p.end()


class HeroBanner(QWidget):
    def __init__(self, title: str, subtitle: str):
        super().__init__()
        self.setMinimumHeight(170)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 26, 34, 24)
        lay.setSpacing(6)
        self.title = QLabel(title)
        self.title.setStyleSheet("font-size:28px; font-weight:800; color:#ffffff;")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setWordWrap(True)
        self.subtitle.setStyleSheet("font-size:14px; color:rgba(255,255,255,215);")
        self.pills = QHBoxLayout()
        self.pills.setSpacing(8)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addStretch(1)
        lay.addLayout(self.pills)

    def set_pills(self, pills: list[tuple[str, str]]):
        while self.pills.count():
            it = self.pills.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for text, color in pills:
            l = QLabel(f"●  {text}")
            l.setStyleSheet(f"background: rgba(20,4,14,140); color:#fff; border-radius: 12px; padding: 5px 12px;"
                            f"font-weight:600; font-size:12px; border:1px solid {color};")
            self.pills.addWidget(l)
        self.pills.addStretch(1)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 22, 22)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor("#ff5a4e"))
        g.setColorAt(0.45, QColor("#e0245e"))
        g.setColorAt(1, QColor("#5c0f38"))
        p.fillPath(path, g)
        p.setClipPath(path)
        # dekoratif ışık halkaları
        for cx, cy, rad, a in ((0.86, 0.1, 0.42, 60), (0.98, 0.9, 0.3, 45), (0.62, 1.2, 0.35, 35)):
            rg = QRadialGradient(r.left() + r.width() * cx, r.top() + r.height() * cy, r.width() * rad)
            c = QColor(255, 220, 180, a)
            rg.setColorAt(0, c)
            c2 = QColor(255, 220, 180, 0)
            rg.setColorAt(1, c2)
            p.fillRect(r, rg)
        p.setPen(QPen(QColor(255, 255, 255, 40), 26))
        p.drawLine(int(r.width() * 0.70), int(r.bottom() + 20), int(r.width() * 0.92), int(r.top() - 20))
        p.setPen(QPen(QColor(255, 255, 255, 22), 10))
        p.drawLine(int(r.width() * 0.78), int(r.bottom() + 20), int(r.width() * 1.0), int(r.top() - 20))
        p.end()


class StatTile(QFrame):
    def __init__(self, title: str, color: str = T.GOLD):
        super().__init__()
        self.setObjectName("Row")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)
        self.value = QLabel("0")
        self.value.setStyleSheet(f"font-size:24px; font-weight:800; color:{color};")
        t = QLabel(title)
        t.setObjectName("Dim")
        lay.addWidget(self.value)
        lay.addWidget(t)

    def set(self, v):
        self.value.setText(str(v))


class ClickableRow(QFrame):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Row")
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class Avatar(QLabel):
    """Kelimenin baş harfi, seviye renginde daire."""

    def __init__(self, letter: str, color: str, size=38):
        super().__init__()
        self.letter, self.color = letter.upper()[:1], color
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(self.color))
        c = QColor(self.color).darker(170)
        g.setColorAt(1, c)
        p.setPen(QPen(QColor(255, 255, 255, 120), 2))
        p.setBrush(g)
        p.drawEllipse(r)
        p.setPen(QColor(T.BG_DEEP))
        f = QFont(T.FONT, 1, QFont.Black)
        f.setPixelSize(int(self.height() * 0.45))
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, self.letter)
        p.end()


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout():
            clear_layout(it.layout())


def expanding(w: QWidget) -> QWidget:
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return w
