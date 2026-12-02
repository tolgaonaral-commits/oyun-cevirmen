"""Windows'a özel küçük yardımcılar (ctypes). Linux'ta zararsız sahte değerler döner."""
import sys
import ctypes

IS_WIN = sys.platform == "win32"

VK = {
    "LBUTTON": 0x01, "RBUTTON": 0x02, "MMB": 0x04, "MOUSE4": 0x05, "MOUSE5": 0x06,
    "BACKSPACE": 0x08, "TAB": 0x09, "ENTER": 0x0D, "SHIFT": 0x10, "CTRL": 0x11, "ALT": 0x12,
    "PAUSE": 0x13, "CAPSLOCK": 0x14, "ESC": 0x1B, "SPACE": 0x20, "INSERT": 0x2D, "DELETE": 0x2E,
    "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "LSHIFT": 0xA0, "RSHIFT": 0xA1, "LCTRL": 0xA2, "RCTRL": 0xA3, "LALT": 0xA4, "RALT": 0xA5,
    "NUMPAD0": 0x60, "NUMPAD1": 0x61, "NUMPAD2": 0x62, "NUMPAD3": 0x63, "NUMPAD4": 0x64,
    "NUMPAD5": 0x65, "NUMPAD6": 0x66, "NUMPAD7": 0x67, "NUMPAD8": 0x68, "NUMPAD9": 0x69,
}
for i in range(1, 25):
    VK[f"F{i}"] = 0x6F + i
for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK[c] = ord(c)


def vk_code(name: str) -> int:
    name = (name or "").strip().upper()
    if name not in VK:
        raise ValueError(f"Bilinmeyen tuş: {name}")
    return VK[name]


if IS_WIN:
    user32 = ctypes.windll.user32
    try:  # fiziksel piksel koordinatları için
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

    class _POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    def key_down(vk: int) -> bool:
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def cursor_pos() -> tuple[int, int]:
        p = _POINT()
        user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_NOACTIVATE = 0x08000000
    WDA_EXCLUDEFROMCAPTURE = 0x11

    def make_overlay(hwnd: int, click_through: bool = True, exclude_capture: bool = True) -> bool:
        """Pencereyi tıklanamaz yapar ve ekran yakalamadan gizler (kendi yazımızı OCR'lamayalım)."""
        get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        setf = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get.restype = ctypes.c_ssize_t
        setf.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        style = get(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            style |= WS_EX_TRANSPARENT
        setf(ctypes.c_void_p(hwnd), GWL_EXSTYLE, style)
        ok = True
        if exclude_capture:
            ok = bool(user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), WDA_EXCLUDEFROMCAPTURE))
        return ok
else:
    _fake_keys: set[int] = set()
    _fake_cursor = [0, 0]

    def key_down(vk: int) -> bool:
        return vk in _fake_keys

    def cursor_pos() -> tuple[int, int]:
        return tuple(_fake_cursor)

    def make_overlay(hwnd: int, click_through: bool = True, exclude_capture: bool = True) -> bool:
        return False
