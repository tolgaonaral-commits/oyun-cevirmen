"""OCR motorları. Hepsi aynı çıktıyı verir: Line listesi, kelime kutuları EKRAN koordinatında (fiziksel px)."""
from __future__ import annotations
import re
import sys
import threading
import asyncio
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*[A-Za-z]|[A-Za-z]")


@dataclass
class Word:
    text: str
    x: float
    y: float
    w: float
    h: float
    line: "Line" = field(default=None, repr=False)

    def contains(self, px, py, pad=4) -> bool:
        return self.x - pad <= px <= self.x + self.w + pad and self.y - pad <= py <= self.y + self.h + pad

    def dist2(self, px, py) -> float:
        dx = max(self.x - px, 0, px - (self.x + self.w))
        dy = max(self.y - py, 0, py - (self.y + self.h))
        return dx * dx + dy * dy



@dataclass
class Line:
    text: str
    words: list[Word]
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0


def _bbox_from_words(line: Line):
    if line.words:
        line.x = min(w.x for w in line.words)
        line.y = min(w.y for w in line.words)
        line.w = max(w.x + w.w for w in line.words) - line.x
        line.h = max(w.y + w.h for w in line.words) - line.y


PAD = 24  # kenara yapışık yazıları algılayabilmek için görüntüye kenar boşluğu eklenir


def _prepare(img_bgra: np.ndarray, upscale: float) -> np.ndarray:
    if upscale and abs(upscale - 1.0) > 0.01:
        h, w = img_bgra.shape[:2]
        im = Image.fromarray(img_bgra, "RGBA")  # kanallar olduğu gibi taşınır
        im = im.resize((int(w * upscale), int(h * upscale)), Image.BICUBIC)
        img_bgra = np.asarray(im)
    img_bgra = np.pad(img_bgra, ((PAD, PAD), (PAD, PAD), (0, 0)), mode="edge")
    return np.ascontiguousarray(img_bgra)


def merge_rows(lines: list[Line]) -> list[Line]:
    """Aynı satırda parçalanmış OCR parçalarını soldan sağa tek satırda birleştir
    (aradaki boşluk çok büyükse ayrı sütun kabul edilir)."""
    rows: list[list[Line]] = []
    for ln in sorted(lines, key=lambda l: l.y + l.h / 2):
        for row in rows:
            top = min(r.y for r in row); bot = max(r.y + r.h for r in row)
            if min(bot, ln.y + ln.h) - max(top, ln.y) > 0.5 * min(bot - top, ln.h):
                row.append(ln)
                break
        else:
            rows.append([ln])
    out: list[Line] = []
    for row in rows:
        row.sort(key=lambda l: l.x)
        cur = row[0]
        for ln in row[1:]:
            if ln.x - (cur.x + cur.w) < 2.5 * max(cur.h, ln.h):
                cur.words = cur.words + ln.words
                cur.text = " ".join(wd.text for wd in cur.words)
                for wd in cur.words:
                    wd.line = cur
                _bbox_from_words(cur)
            else:
                out.append(cur)
                cur = ln
        out.append(cur)
    return sorted(out, key=lambda l: (l.y, l.x))


class OcrBackend:
    name = "base"

    def recognize(self, img_bgra: np.ndarray, offset=(0, 0), upscale: float = 1.0) -> list[Line]:
        raise NotImplementedError


class WindowsOcr(OcrBackend):
    """Windows 10/11'in kendi OCR motoru: çok hızlı, kelime kutularını doğrudan verir."""
    name = "windows"

    def __init__(self, lang: str = "en-US"):
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
        self._tls = threading.local()
        eng = None
        try:
            lg = Language(lang)
            if OcrEngine.is_language_supported(lg):
                eng = OcrEngine.try_create_from_language(lg)
        except Exception:
            eng = None
        self.lang_ok = eng is not None
        if eng is None:
            eng = OcrEngine.try_create_from_user_profile_languages()
        if eng is None:
            raise RuntimeError("Windows OCR motoru oluşturulamadı. İngilizce OCR dil paketini kurun.")
        self.engine = eng
        self.max_dim = int(OcrEngine.max_image_dimension)

    def _loop(self):
        if not hasattr(self._tls, "loop"):
            self._tls.loop = asyncio.new_event_loop()
        return self._tls.loop

    def recognize(self, img_bgra, offset=(0, 0), upscale=1.0):
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
        if img_bgra.size == 0:
            return []
        h0, w0 = img_bgra.shape[:2]
        upscale = min(upscale or 1.0, self.max_dim / max(w0, h0))
        img = _prepare(img_bgra, upscale)
        h, w = img.shape[:2]
        data = img.tobytes()
        try:
            bmp = SoftwareBitmap.create_copy_from_buffer(data, BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.IGNORE)
        except TypeError:
            from winrt.windows.storage.streams import DataWriter
            dw = DataWriter()
            dw.write_bytes(data)
            bmp = SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.IGNORE)

        async def run():
            return await self.engine.recognize_async(bmp)

        res = self._loop().run_until_complete(run())
        ox, oy = offset
        s = 1.0 / upscale
        out = []
        for ln in res.lines:
            words = []
            for wd in ln.words:
                r = wd.bounding_rect
                words.append(Word(wd.text, ox + (r.x - PAD) * s, oy + (r.y - PAD) * s, r.width * s, r.height * s))
            line = Line(ln.text, words)
            for wd in words:
                wd.line = line
            _bbox_from_words(line)
            out.append(line)
        return merge_rows(out)


class RapidOcr(OcrBackend):
    """RapidOCR (PaddleOCR modelleri, ONNX). Hem eski 'rapidocr_onnxruntime' hem yeni 'rapidocr' paketiyle çalışır."""
    name = "rapidocr"

    def __init__(self):
        try:
            from rapidocr_onnxruntime import RapidOCR
            self.new_api = False
        except ImportError:
            try:
                from rapidocr import RapidOCR
                self.new_api = True
            except ImportError:
                raise RuntimeError("RapidOCR kurulu değil (isteğe bağlı). Windows OCR kullanılıyor olmalı.")
        try:
            self.engine = RapidOCR()
        except Exception as e:
            raise RuntimeError(f"RapidOCR başlatılamadı: {e}")
        self._lock = threading.Lock()

    def _run(self, rgb):
        """[(quad, text), ...] döndürür."""
        with self._lock:
            res = self.engine(rgb, use_cls=False)
        if not self.new_api:
            result = res[0] if isinstance(res, tuple) else res
            return [(q, t) for q, t, *_ in (result or [])]
        boxes = getattr(res, "boxes", None)
        txts = getattr(res, "txts", None)
        if boxes is None or txts is None:
            return []
        return list(zip(boxes, txts))

    def recognize(self, img_bgra, offset=(0, 0), upscale=1.0):
        if img_bgra.size == 0:
            return []
        img = _prepare(img_bgra, upscale)
        rgb = np.ascontiguousarray(img[:, :, [2, 1, 0]])
        ox, oy = offset
        s = 1.0 / (upscale or 1.0)
        out = []
        for quad, text in self._run(rgb):
            xs = [float(p[0]) for p in quad]
            ys = [float(p[1]) for p in quad]
            lx, ly, lw, lh = min(xs) - PAD, min(ys) - PAD, max(xs) - min(xs), max(ys) - min(ys)
            if text and text.strip():
                out.append(split_line(text, ox + lx * s, oy + ly * s, lw * s, lh * s))
        return merge_rows(out)


def split_line(text: str, x: float, y: float, w: float, h: float) -> Line:
    """Satır kutusunu karakter oranlarına göre kelime kutularına böl."""
    text = text.strip()
    n = max(len(text), 1)
    words = []
    for m in re.finditer(r"\S+", text):
        a, b = m.start(), m.end()
        words.append(Word(m.group(), x + w * a / n, y, w * (b - a) / n, h))
    line = Line(text, words, x, y, w, h)
    for wd in words:
        wd.line = line
    return line


def create_backend(name: str, lang: str = "en-US") -> OcrBackend:
    errors = []
    order = ["windows", "rapidocr"] if name != "rapidocr" else ["rapidocr", "windows"]
    for n in order:
        try:
            if n == "windows":
                if sys.platform != "win32":
                    continue
                return WindowsOcr(lang)
            return RapidOcr()
        except Exception as e:
            print(f"{n} OCR açılamadı:", e, file=sys.stderr)
            errors.append(f"{n}: {e}")
    raise RuntimeError(" | ".join(errors) or "OCR motoru yok")


# ---- Sonuç işleme yardımcıları ----

def english_tokens(word: Word) -> str | None:
    """OCR kelimesinden temiz İngilizce kelimeyi çıkar (noktalama vs. at)."""
    m = WORD_RE.search(word.text)
    if not m:
        return None
    t = m.group().replace("’", "'")
    t = re.sub(r"'(s|d|ll|re|ve|m|t)$", "", t, flags=re.I)
    return t.strip("'-")


def word_at(lines: list[Line], px: float, py: float, max_dist: float = 14) -> Word | None:
    best, bd = None, max_dist * max_dist
    for ln in lines:
        for wd in ln.words:
            if wd.contains(px, py, pad=2):
                return wd
            d = wd.dist2(px, py)
            if d < bd:
                best, bd = wd, d
    return best


def area_text(lines: list[Line]) -> str:
    """Bir alandaki satırları metne çevirir. Satır sonuna kadar dolu (sarılmış) satırlar aynı paragrafta
    birleşir. Kısa satırlar (menü, seçenek listesi) ve büyük boşluklar yeni satır olarak kalır."""
    lines = [ln for ln in lines if ln.text.strip()]
    if not lines:
        return ""
    maxw = max(ln.w for ln in lines) or 1
    out: list[str] = []
    prev = None
    for ln in lines:
        t = " ".join(ln.text.split())
        if prev is not None:
            gap = ln.y - (prev.y + prev.h)
            hmax = max(prev.h, ln.h) or 1
            wrapped = prev.w >= 0.6 * maxw and gap < 0.9 * hmax and abs(ln.h - prev.h) < 0.5 * hmax
            if wrapped:
                if out[-1].endswith("-") and not out[-1].endswith(" -") and t[:1].islower():
                    out[-1] = out[-1][:-1] + t  # satır sonunda bölünmüş kelime
                else:
                    out[-1] += " " + t
                prev = ln
                continue
            if gap > 1.4 * hmax:
                out.append("")  # paragraf boşluğu
        out.append(t)
        prev = ln
    return "\n".join(out).strip()


def sentence_context(lines: list[Line], line: Line, max_chars: int = 300) -> str:
    """Kelimenin satırını ve hemen üst/alt satırları (aynı paragraf gibi duranları) bağlam olarak birleştir."""
    if line is None:
        return ""
    ctx = [line]
    ordered = lines  # merge_rows zaten yukarıdan aşağı sıralı
    try:
        i = next(k for k, l in enumerate(ordered) if l is line)
    except StopIteration:
        return line.text
    def near(a: Line, b: Line):
        gap = abs((b.y) - (a.y + a.h)) if b.y >= a.y else abs(a.y - (b.y + b.h))
        overlap = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
        return gap < 1.2 * max(a.h, b.h) and overlap > -0.2 * max(a.w, b.w)
    j = i - 1
    while j >= 0 and near(ordered[j], ctx[0]) and len(" ".join(l.text for l in ctx)) < max_chars:
        ctx.insert(0, ordered[j]); j -= 1
    j = i + 1
    while j < len(ordered) and near(ctx[-1], ordered[j]) and len(" ".join(l.text for l in ctx)) < max_chars:
        ctx.append(ordered[j]); j += 1
    return " ".join(l.text.strip() for l in ctx)[:max_chars * 2]
