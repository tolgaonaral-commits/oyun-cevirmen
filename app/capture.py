"""Ekran görüntüsü (mss, thread başına bir örnek). Görüntüler BGRA numpy dizisi olarak döner."""
import threading
import numpy as np
import mss

_tls = threading.local()


def _sct():
    if not hasattr(_tls, "sct"):
        _tls.sct = getattr(mss, "MSS", mss.mss)()
    return _tls.sct


def primary_monitor() -> dict:
    mons = _sct().monitors
    return dict(mons[1] if len(mons) > 1 else mons[0])


def grab(x: int, y: int, w: int, h: int) -> np.ndarray:
    """Fiziksel piksel bölgesini BGRA olarak yakala (ekran dışına taşan kısım kırpılır)."""
    mon = _sct().monitors[0]  # tüm sanal masaüstü
    x0 = max(int(x), mon["left"])
    y0 = max(int(y), mon["top"])
    x1 = min(int(x + w), mon["left"] + mon["width"])
    y1 = min(int(y + h), mon["top"] + mon["height"])
    if x1 <= x0 or y1 <= y0:
        return np.zeros((0, 0, 4), np.uint8), (x0, y0)
    shot = _sct().grab({"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0})
    arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4).copy()
    arr[:, :, 3] = 255  # GDI alfa kanalı 0 gelebilir; ölçeklemede/OCR'da siyah görüntüyü önle
    return arr, (x0, y0)


def frame_signature(img: np.ndarray) -> np.ndarray:
    """Değişiklik tespiti için küçük gri özet."""
    if img.size == 0:
        return np.zeros((1,), np.float32)
    small = img[::16, ::16, :3].astype(np.float32)
    return small.mean(axis=2)


def changed(a: np.ndarray | None, b: np.ndarray, thresh: float = 2.0) -> bool:
    if a is None or a.shape != b.shape:
        return True
    return float(np.abs(a - b).mean()) > thresh
