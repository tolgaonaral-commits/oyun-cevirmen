"""Renk paleti, stil (QSS), simge ve Windows koyu başlık çubuğu."""
from __future__ import annotations
import ctypes
import os
import sys

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap

# --- Palet (bordo / mürdüm, turuncu-pembe vurgular) ---
BG_DEEP = "#1d0814"
BG = "#2b0b1f"
BG_2 = "#3a0f2a"
WINE = "#4a1033"
WINE_LIGHT = "#5e1a42"
MAUVE = "#7a4566"
MAUVE_LIGHT = "#8f5a7b"
ORANGE = "#ff8a3d"
GOLD = "#ffb547"
PINK = "#ff4f8b"
RED = "#ff5a5f"
GREEN = "#4cd6a0"
TEXT = "#fff3f8"
MUTED = "#dcb8ca"
DIM = "#a7859a"

LEVEL_COLORS = {"A1": "#4cd6a0", "A2": "#7bd88f", "B1": "#c6dd6b", "B2": "#ffb547",
                "C1": "#ff8a3d", "C2": "#ff4f8b", "?": "#a7859a"}

FONT = "Segoe UI"


def resource_path(*parts) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def accent_gradient(rect: QRectF, a=ORANGE, b=PINK) -> QLinearGradient:
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0, QColor(a))
    g.setColorAt(1, QColor(b))
    return g


def make_icon_pixmap(size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(size * 0.04, size * 0.04, size * 0.92, size * 0.92)
    path = QPainterPath()
    path.addRoundedRect(r, size * 0.24, size * 0.24)
    p.fillPath(path, accent_gradient(r))
    p.setPen(QColor("#ffffff"))
    f = QFont(FONT, 1, QFont.Black)
    f.setPixelSize(int(size * 0.62))
    p.setFont(f)
    p.drawText(r.adjusted(0, -size * 0.04, 0, 0), Qt.AlignCenter, "Ç")
    p.end()
    return pm


def app_icon() -> QIcon:
    ico = resource_path("assets", "icon.ico")
    if os.path.exists(ico):
        return QIcon(ico)
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(make_icon_pixmap(s))
    return icon


def dark_titlebar(widget, caption: str = BG_DEEP):
    """Windows 10/11 başlık çubuğunu koyu ve uygulama rengine boyar."""
    if sys.platform != "win32":
        return
    try:
        hwnd = ctypes.c_void_p(int(widget.winId()))
        dwm = ctypes.windll.dwmapi
        on = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)  # DWMWA_USE_IMMERSIVE_DARK_MODE
        c = QColor(caption)
        ref = ctypes.c_int(c.red() | (c.green() << 8) | (c.blue() << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ref), 4)  # DWMWA_CAPTION_COLOR (Win11)
    except Exception:
        pass


QSS = f"""
* {{ font-family: "{FONT}"; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QWidget#Central {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {BG_DEEP}, stop:0.55 {BG}, stop:1 {WINE});
}}
QWidget#Sidebar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {MAUVE_LIGHT}, stop:1 {MAUVE});
}}
QWidget#RightPanel {{ background: rgba(255,255,255,10); border-left: 1px solid rgba(255,255,255,18); }}
QScrollArea, QScrollArea > QWidget > QWidget#ScrollBody {{ background: transparent; border: none; }}
QLabel {{ background: transparent; }}
QLabel#H1 {{ font-size: 26px; font-weight: 700; }}
QLabel#H2 {{ font-size: 18px; font-weight: 700; }}
QLabel#H3 {{ font-size: 14px; font-weight: 600; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Dim {{ color: {DIM}; font-size: 12px; }}
QLabel#Link {{ color: {GOLD}; }}
QLabel#Big {{ font-size: 30px; font-weight: 800; }}
QLabel#Chip {{
    background: rgba(255,255,255,26); border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 600;
}}

QFrame#Card {{
    background: rgba(255,255,255,14); border: 1px solid rgba(255,255,255,22); border-radius: 18px;
}}
QFrame#Row {{
    background: rgba(255,255,255,18); border-radius: 12px;
}}
QFrame#Row:hover {{ background: rgba(255,255,255,30); }}

QPushButton {{
    background: rgba(255,255,255,22); border: 1px solid rgba(255,255,255,30); border-radius: 10px;
    padding: 8px 16px; font-weight: 600;
}}
QPushButton:hover {{ background: rgba(255,255,255,38); }}
QPushButton:pressed {{ background: rgba(255,255,255,15); }}
QPushButton:disabled {{ color: {DIM}; background: rgba(255,255,255,10); }}
QPushButton#Primary {{
    border: none; color: #ffffff;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ORANGE}, stop:1 {PINK});
}}
QPushButton#Primary:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ff9d5c, stop:1 #ff6b9f);
}}
QPushButton#Ghost {{ background: transparent; border: none; color: {GOLD}; padding: 4px 6px; }}
QPushButton#Ghost:hover {{ color: #ffd08a; }}
QPushButton#Nav {{
    background: transparent; border: none; border-radius: 12px; text-align: left;
    padding: 11px 16px; font-size: 14px; font-weight: 500;
}}
QPushButton#Nav:hover {{ background: rgba(255,255,255,26); }}
QPushButton#Nav:checked {{ background: rgba(29,8,20,150); font-weight: 700; }}
QPushButton#Seg {{
    background: rgba(0,0,0,50); border: 1px solid rgba(255,255,255,20); border-radius: 9px; padding: 7px 14px;
    font-weight: 500;
}}
QPushButton#Seg:checked {{
    border: none; color: #ffffff; font-weight: 700;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ORANGE}, stop:1 {PINK});
}}
QPushButton#Danger {{ background: rgba(255,90,95,40); border: 1px solid rgba(255,90,95,90); }}
QPushButton#Good {{ background: rgba(76,214,160,40); border: 1px solid rgba(76,214,160,110); }}
QPushButton#Warn {{ background: rgba(255,181,71,40); border: 1px solid rgba(255,181,71,110); }}
QPushButton#KeyCap {{
    background: rgba(0,0,0,70); border: 1px solid rgba(255,255,255,40); border-bottom: 3px solid rgba(255,255,255,40);
    border-radius: 8px; padding: 6px 14px; font-family: Consolas, "{FONT}"; font-weight: 700; min-width: 90px;
}}
QPushButton#KeyCap:checked {{ border-color: {GOLD}; color: {GOLD}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: rgba(0,0,0,60); border: 1px solid rgba(255,255,255,28); border-radius: 10px; padding: 7px 10px;
    selection-background-color: {PINK};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus {{ border: 1px solid {ORANGE}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{
    background: {BG_2}; border: 1px solid rgba(255,255,255,30); selection-background-color: {PINK}; outline: none;
    padding: 4px;
}}
QTextBrowser {{ background: transparent; border: none; }}

QSlider::groove:horizontal {{ height: 6px; background: rgba(0,0,0,70); border-radius: 3px; }}
QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ORANGE}, stop:1 {PINK}); border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: #ffffff; width: 18px; height: 18px; margin: -7px 0; border-radius: 9px;
}}

QProgressBar {{
    background: rgba(0,0,0,70); border: none; border-radius: 5px; height: 10px; text-align: center; font-size: 10px;
}}
QProgressBar::chunk {{
    border-radius: 5px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ORANGE}, stop:1 {PINK});
}}

QTableWidget {{
    background: transparent; border: none; gridline-color: transparent; outline: none;
    alternate-background-color: rgba(255,255,255,8); selection-background-color: rgba(255,79,139,90);
}}
QTableWidget::item {{ padding: 6px; border: none; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{
    background: transparent; color: {MUTED}; border: none; border-bottom: 1px solid rgba(255,255,255,25);
    padding: 8px 6px; font-weight: 600;
}}
QTableCornerButton::section {{ background: transparent; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,45); border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(255,255,255,80); }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none; height: 0; width: 0;
}}
QScrollBar:horizontal {{ height: 0; }}

QMenu {{
    background: {BG_2}; border: 1px solid rgba(255,255,255,30); border-radius: 10px; padding: 6px;
}}
QMenu::item {{ padding: 7px 22px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: rgba(255,79,139,110); }}
QMenu::separator {{ height: 1px; background: rgba(255,255,255,25); margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; }}

QToolTip {{ background: {BG_2}; color: {TEXT}; border: 1px solid rgba(255,255,255,40); padding: 6px; border-radius: 6px; }}
QMessageBox, QDialog, QProgressDialog {{ background: {BG}; }}
QMessageBox QLabel {{ font-size: 13px; }}
"""
