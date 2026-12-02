"""Oyun Çevirmen — ana kontrolcü: kısayollar, tarama, çeviri işleri, sistem tepsisi."""
from __future__ import annotations
import itertools
import os
import queue
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QMessageBox

from . import winapi, capture
from .config import Config, data_dir
from .ocr import create_backend, english_tokens, word_at, sentence_context
from .overlay import Overlay, RegionSelector, ScreenMap
from .translator import Translator
from .vocab import Vocab
from .windows import VocabWindow, SettingsDialog
from .updater import Updater, current_version, is_frozen


class Bus(QObject):
    """Arka plan thread'lerinden arayüze sinyal köprüsü."""
    inspect_done = Signal(object)    # (token, word_dict | None)
    lookup_done = Signal(object)     # (key, result | Exception)
    scan_done = Signal(object)       # list[hard word dict]
    region_done = Signal(object)     # (state, text)
    status = Signal(str)


class LookupQueue:
    """Öncelikli çeviri kuyruğu: kullanıcının baktığı kelime (0) önceden-getirme işlerinden (5) önce."""

    def __init__(self, fn, workers=2):
        self.q: queue.PriorityQueue = queue.PriorityQueue()
        self.fn = fn
        self.seq = itertools.count()
        for _ in range(workers):
            threading.Thread(target=self._run, daemon=True).start()

    def put(self, prio, *args):
        self.q.put((prio, next(self.seq), args))

    def _run(self):
        while True:
            _, _, args = self.q.get()
            try:
                self.fn(*args)
            except Exception:
                traceback.print_exc()


def wkey(word: str, ctx: str) -> str:
    return word.lower() + "|" + ctx


class App:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.cfg = Config()
        self.vocab = Vocab(os.path.join(data_dir(), "vocab.db"))
        self.tr = Translator(self.cfg, self.vocab)
        self.bus = Bus()
        self.ocr = None

        screen = QGuiApplication.primaryScreen()
        self.mon = capture.primary_monitor()
        self.smap = ScreenMap(screen, self.mon)
        self.overlay = Overlay(self.cfg, self.smap)
        self.overlay.show()
        self.selector = RegionSelector(self.smap)
        self.selector.selected.connect(self.on_region_selected)

        # durum
        self.results: dict[str, dict] = {}       # wkey -> sonuç
        self.pending: set[str] = set()
        self.card_key: str | None = None
        self.card_word: dict | None = None
        self.card_from_hover = False
        self.scan_on = False
        self.scan_busy = False
        self.scan_sig = None
        self.scan_lines = []
        self.hard_words: list[dict] = []
        self.hover_cand = None
        self.hover_since = 0.0
        self.inspect_busy = False
        self.inspect_token = 0
        self.last_inspect_pos = None
        self.last_inspect_t = 0.0
        self.region = tuple(self.cfg["region"]) if self.cfg["region"] else None
        self.region_on = False
        self.region_busy = False
        self.region_sig = None
        self.region_last_raw = ""
        self.region_shown_src = ""
        self.region_history: list[str] = []
        self.keys_prev: dict[str, bool] = {}

        self.exec_inspect = ThreadPoolExecutor(1, thread_name_prefix="inspect")
        self.exec_scan = ThreadPoolExecutor(1, thread_name_prefix="scan")
        self.exec_region = ThreadPoolExecutor(1, thread_name_prefix="region")
        self.lookups = LookupQueue(self._do_lookup, workers=2)

        b = self.bus
        b.inspect_done.connect(self.on_inspect_done)
        b.lookup_done.connect(self.on_lookup_done)
        b.scan_done.connect(self.on_scan_done)
        b.region_done.connect(self.on_region_done)
        b.status.connect(self.on_status)

        self.overlay.set_region(self.region, False)
        self.updater = Updater(self.overlay.toast)
        self._build_tray()
        if is_frozen():
            QTimer.singleShot(8000, lambda: self.updater.check(silent=True))

        self.poll = QTimer(interval=25, timeout=self.tick)
        self.poll.start()
        self.scan_timer = QTimer(interval=self.cfg["scan_interval_ms"], timeout=self.scan_tick)
        self.region_timer = QTimer(interval=self.cfg["region_interval_ms"], timeout=self.region_tick)

        threading.Thread(target=self._startup, daemon=True).start()

    # ------------------------------------------------------------------ başlangıç
    def _startup(self):
        try:
            self.ocr = create_backend(self.cfg["ocr_engine"], self.cfg["ocr_language"])
            msg = f"OCR: {self.ocr.name}"
            if getattr(self.ocr, "lang_ok", True) is False:
                msg += " (İngilizce OCR paketi yok! README'ye bak)"
        except Exception as e:
            traceback.print_exc()
            msg = f"OCR açılamadı: {e}"
        self.bus.status.emit(msg)
        if self.cfg["translator"] == "ollama":
            self.bus.status.emit(self.tr.check_ollama())
            if self.tr.ollama_ok:
                self.tr.warmup()
        else:
            self.bus.status.emit("Çeviri: Google (ücretsiz)")
        k = self.cfg
        self.bus.status.emit(f"Hazır!  {k['key_inspect_hold']} basılı: kelime  ·  {k['key_scan_toggle']}: tarama  ·  "
                             f"{k['key_region_select']}/{k['key_region_toggle']}: altyazı bölgesi")

    def on_status(self, msg):
        print(msg)
        self.overlay.toast(msg, 3500)
        self.tray.setToolTip("Oyun Çevirmen\n" + msg[:120])

    # ------------------------------------------------------------------ tepsi
    def _build_tray(self):
        pm = QPixmap(64, 64); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#ffb300")); p.setPen(Qt.NoPen); p.drawRoundedRect(2, 2, 60, 60, 14, 14)
        p.setPen(QColor("#1b1f27")); p.setFont(QFont("Segoe UI", 30, QFont.Black))
        p.drawText(pm.rect(), Qt.AlignCenter, "Ç"); p.end()
        self.icon = QIcon(pm)
        self.qapp.setWindowIcon(self.icon)
        self.tray = QSystemTrayIcon(self.icon)
        m = QMenu()
        self.act_scan = QAction("Tarama modu", m, checkable=True, triggered=lambda: self.toggle_scan())
        self.act_region = QAction("Bölge çevirisi", m, checkable=True, triggered=lambda: self.toggle_region())
        m.addAction(self.act_scan)
        m.addAction(self.act_region)
        m.addAction("Bölge seç…", self.select_region)
        m.addSeparator()
        m.addAction("Kelime listem", self.open_vocab)
        m.addAction("Ayarlar", self.open_settings)
        m.addAction(f"Güncellemeleri kontrol et  (sürüm {current_version()})",
                    lambda: self.updater.check(silent=False))
        m.addAction("Ayar klasörünü aç", lambda: os.startfile(data_dir()) if hasattr(os, "startfile") else None)
        m.addSeparator()
        m.addAction("Çıkış", self.quit)
        self.tray.setContextMenu(m)
        self.tray.setToolTip("Oyun Çevirmen")
        self.tray.show()
        self._menu = m

    def open_vocab(self):
        self._vw = VocabWindow(self.vocab)
        self._vw.show(); self._vw.raise_(); self._vw.activateWindow()

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self.tr.status)
        old_ocr = self.cfg["ocr_engine"]
        if dlg.exec():
            dlg.apply()
            self.scan_timer.setInterval(self.cfg["scan_interval_ms"])
            self.tr.ollama_ok = None
            self.results.clear()
            if self.cfg["ocr_engine"] != old_ocr:
                self.ocr = None
            threading.Thread(target=self._startup, daemon=True).start()
            self.scan_sig = None

    def quit(self):
        self.tray.hide()
        self.qapp.quit()
        os._exit(0)

    # ------------------------------------------------------------------ kısayollar
    def pressed(self, name_key: str) -> bool:
        """Kenar tespiti: tuşa yeni basıldıysa True."""
        try:
            vk = winapi.vk_code(self.cfg[name_key])
        except ValueError:
            return False
        down = winapi.key_down(vk)
        prev = self.keys_prev.get(name_key, False)
        self.keys_prev[name_key] = down
        return down and not prev

    def held(self, name_key: str) -> bool:
        try:
            return winapi.key_down(winapi.vk_code(self.cfg[name_key]))
        except ValueError:
            return False

    def tick(self):
        if self.pressed("key_scan_toggle"):
            self.toggle_scan()
        if self.pressed("key_region_select"):
            self.select_region()
        if self.pressed("key_region_toggle"):
            self.toggle_region()
        if self.pressed("key_mark_known"):
            self.mark_card_known()
        if self.pressed("key_hide_card"):
            self.hide_card()

        cx, cy = winapi.cursor_pos()
        now = time.time()

        # 1) Basılı tut -> imlecin altındaki herhangi bir kelime
        if self.held("key_inspect_hold"):
            moved = self.last_inspect_pos is None or \
                abs(cx - self.last_inspect_pos[0]) + abs(cy - self.last_inspect_pos[1]) > 12
            if moved and not self.inspect_busy and now - self.last_inspect_t > 0.12:
                # Önce tarama sonuçlarında ara (anında), yoksa imleç çevresini OCR'la
                hit = self._hit_scan(cx, cy, any_word=True)
                if hit:
                    self.show_word(hit, from_hover=False)
                    self.last_inspect_pos = (cx, cy)
                else:
                    self.start_inspect(cx, cy)
        else:
            self.last_inspect_pos = None

        # 2) Tarama modunda zor kelimenin üstünde bekle -> kart
        if self.scan_on and not self.held("key_inspect_hold"):
            hit = self._hit_scan(cx, cy, any_word=False)
            if hit:
                k = wkey(hit["word"], hit["context"])
                if self.hover_cand != k:
                    self.hover_cand, self.hover_since = k, now
                    self.overlay.set_hover(hit["box"])
                elif now - self.hover_since >= self.cfg["hover_dwell_ms"] / 1000 and self.card_key != k:
                    self.show_word(hit, from_hover=True)
            else:
                if self.hover_cand is not None:
                    self.hover_cand = None
                    if not self.card:
                        self.overlay.set_hover(None)

        # 3) Kartı otomatik kapat
        if self.card:
            ax, ay, aw, ah = self.card_word["box"]
            far = not (ax - 160 <= cx <= ax + aw + 160 and ay - 120 <= cy <= ay + ah + 120)
            expired = (now - self.card_t) * 1000 > self.cfg["card_autohide_ms"]
            if (self.card_from_hover and far) or (expired and far and not self.held("key_inspect_hold")):
                self.hide_card()

    @property
    def card(self):
        return self.overlay.card is not None

    # ------------------------------------------------------------------ kart / kelime çevirisi
    def show_word(self, wd: dict, from_hover: bool):
        k = wkey(wd["word"], wd["context"])
        self.card_key, self.card_word, self.card_from_hover = k, wd, from_hover
        self.card_t = time.time()
        self.overlay.set_hover(wd["box"])
        res = self.results.get(k)
        if isinstance(res, dict):
            self.overlay.show_card(wd["box"], "ok", res)
            self._remember(res)
        else:
            self.overlay.show_card(wd["box"], "loading", {"word": wd["word"]})
            self.request_lookup(wd["word"], wd["context"], prio=0)

    def request_lookup(self, word, ctx, prio):
        k = wkey(word, ctx)
        if k in self.pending or isinstance(self.results.get(k), dict):
            return
        self.pending.add(k)
        self.lookups.put(prio, k, word, ctx)

    def _do_lookup(self, k, word, ctx):
        try:
            res = self.tr.lookup_word(word, ctx)
        except Exception as e:
            res = e
        self.bus.lookup_done.emit((k, res))

    def on_lookup_done(self, payload):
        k, res = payload
        self.pending.discard(k)
        if isinstance(res, Exception):
            if k == self.card_key:
                self.overlay.show_card(self.card_word["box"], "error",
                                       {"word": self.card_word["word"], "error": str(res)})
            return
        self.results[k] = res
        if k == self.card_key:
            self.overlay.show_card(self.card_word["box"], "ok", res)
            self._remember(res)

    def _remember(self, res):
        if getattr(self, "_last_remembered", None) == id(res):
            return
        self._last_remembered = id(res)
        meaning = res.get("in_context", "")
        if res.get("meanings"):
            meaning += " (" + ", ".join(res["meanings"][:3]) + ")"
        threading.Thread(target=self.vocab.add_history, daemon=True,
                         args=(res.get("word", ""), res.get("lemma", ""), meaning, res.get("context", ""))).start()

    def hide_card(self):
        self.card_key = None
        self.card_word = None
        self.overlay.hide_card()

    def mark_card_known(self):
        if not self.card_word:
            return
        w = self.card_word["word"]
        res = self.results.get(self.card_key) or {}
        self.vocab.mark_known(w, res.get("lemma", ""))
        self.hard_words = [h for h in self.hard_words if not self.vocab.is_known(h["word"])]
        self.overlay.set_highlights([h["box"] for h in self.hard_words])
        self.hide_card()
        self.overlay.toast(f"✓ '{w}' artık biliniyor — bir daha işaretlenmeyecek")

    # ------------------------------------------------------------------ basılı-tut OCR
    def start_inspect(self, cx, cy):
        if self.ocr is None:
            return
        self.inspect_busy = True
        self.last_inspect_t = time.time()
        self.last_inspect_pos = (cx, cy)
        self.inspect_token += 1
        self.exec_inspect.submit(self._inspect_job, self.inspect_token, cx, cy)

    def _inspect_job(self, token, cx, cy):
        result = None
        try:
            bw, bh = self.cfg["inspect_box_w"], self.cfg["inspect_box_h"]
            img, off = capture.grab(cx - bw // 2, cy - bh // 2, bw, bh)
            lines = self.ocr.recognize(img, off, self.cfg["inspect_upscale"])
            wd = word_at(lines, cx, cy)
            if wd is not None:
                tok = english_tokens(wd)
                if tok:
                    result = {"word": tok, "context": sentence_context(lines, wd.line),
                              "box": (wd.x, wd.y, wd.w, wd.h)}
        except Exception:
            traceback.print_exc()
        self.bus.inspect_done.emit((token, result))

    def on_inspect_done(self, payload):
        token, result = payload
        self.inspect_busy = False
        if token != self.inspect_token:
            return
        if result:
            if wkey(result["word"], result["context"]) != self.card_key:
                self.show_word(result, from_hover=False)

    # ------------------------------------------------------------------ tarama modu
    def toggle_scan(self):
        self.scan_on = not self.scan_on
        self.act_scan.setChecked(self.scan_on)
        if self.scan_on:
            self.scan_sig = None
            self.scan_timer.start()
            self.scan_tick()
            self.overlay.toast("🔍 Tarama modu AÇIK — zor kelimelerin üstüne gel")
        else:
            self.scan_timer.stop()
            self.hard_words = []
            self.scan_lines = []
            self.overlay.set_highlights([])
            self.overlay.set_hover(None)
            self.overlay.toast("Tarama modu kapalı")

    def scan_tick(self):
        if self.scan_busy or self.ocr is None:
            return
        self.scan_busy = True
        self.exec_scan.submit(self._scan_job)

    def _scan_job(self):
        out = None
        try:
            m = self.mon
            img, off = capture.grab(m["left"], m["top"], m["width"], m["height"])
            sig = capture.frame_signature(img)
            if not capture.changed(self.scan_sig, sig, 1.5):
                self.bus.scan_done.emit(None)
                return
            self.scan_sig = sig
            lines = self.ocr.recognize(img, off, self.cfg["scan_upscale"])
            out = {"lines": lines, "words": []}
            thr, mlen = self.cfg["rarity_threshold"], self.cfg["min_word_len"]
            for ln in lines:
                ctx = None
                for i, wd in enumerate(ln.words):
                    tok = english_tokens(wd)
                    if not tok:
                        continue
                    hard = self.vocab.is_hard(tok, thr, mlen, line_start=(i == 0))
                    if ctx is None:
                        ctx = sentence_context(lines, ln)
                    out["words"].append({"word": tok, "context": ctx, "box": (wd.x, wd.y, wd.w, wd.h),
                                         "hard": hard})
        except Exception:
            traceback.print_exc()
        self.bus.scan_done.emit(out)

    def on_scan_done(self, out):
        self.scan_busy = False
        if out is None or not self.scan_on:
            return
        self.scan_lines = out["words"]
        self.hard_words = [w for w in out["words"] if w["hard"]]
        self.overlay.set_highlights([w["box"] for w in self.hard_words])
        if self.cfg["prefetch"]:
            for w in self.hard_words[:12]:
                self.request_lookup(w["word"], w["context"], prio=5)

    def _hit_scan(self, cx, cy, any_word: bool):
        src = self.scan_lines if any_word else self.hard_words
        for w in src:
            x, y, ww, hh = w["box"]
            if x - 3 <= cx <= x + ww + 3 and y - 3 <= cy <= y + hh + 3:
                return w
        return None

    # ------------------------------------------------------------------ bölge (altyazı) modu
    def select_region(self):
        self.selector.start()

    def on_region_selected(self, rect):
        if rect is None:
            self.overlay.toast("Bölge seçimi iptal")
            return
        self.region = rect
        self.cfg["region"] = list(rect)
        self.cfg.save()
        self.overlay.set_region(rect, self.region_on)
        if not self.region_on:
            self.toggle_region()
        else:
            self.region_sig = None

    def toggle_region(self):
        if not self.region:
            self.overlay.toast(f"Önce {self.cfg['key_region_select']} ile bölge seç")
            self.act_region.setChecked(False)
            return
        self.region_on = not self.region_on
        self.act_region.setChecked(self.region_on)
        self.overlay.set_region(self.region, self.region_on)
        if self.region_on:
            self.region_sig = None
            self.region_last_raw = ""
            self.region_shown_src = ""
            self.region_timer.start()
            self.overlay.toast("💬 Bölge çevirisi AÇIK")
        else:
            self.region_timer.stop()
            self.overlay.toast("Bölge çevirisi kapalı")

    def region_tick(self):
        if self.region_busy or self.ocr is None or not self.region_on:
            return
        self.region_busy = True
        self.exec_region.submit(self._region_job, self.region)

    def _region_job(self, region):
        try:
            img, off = capture.grab(*region)
            sig = capture.frame_signature(img)
            if not capture.changed(self.region_sig, sig, 1.0):
                self.bus.region_done.emit(("same", None)); return
            self.region_sig = sig
            lines = self.ocr.recognize(img, off, 1.5)
            text = " ".join(l.text.strip() for l in sorted(lines, key=lambda l: (round(l.y / 8), l.x)))
            text = " ".join(text.split())
            # Daktilo efekti için: aynı metin iki kez üst üste görülünce çevir
            if text != self.region_last_raw:
                self.region_last_raw = text
                self.region_sig = None  # bir sonraki karede tekrar oku
                self.bus.region_done.emit(("same", None)); return
            if not text or sum(c.isalpha() for c in text) < 3 or text == self.region_shown_src:
                self.bus.region_done.emit(("same", None)); return
            self.region_shown_src = text
            self.bus.region_done.emit(("busy", None))
            out = self.tr.translate_text(text, self.region_history)
            self.region_history = (self.region_history + [text])[-3:]
            self.bus.region_done.emit(("ok", out))
        except Exception as e:
            traceback.print_exc()
            self.bus.region_done.emit(("err", str(e)))

    def on_region_done(self, payload):
        state, text = payload
        if state == "busy":
            self.overlay.set_subtitle(self.overlay.sub_text, busy=True)
            return
        self.region_busy = False
        if not self.region_on:
            return
        if state == "ok":
            self.overlay.set_subtitle(text, busy=False)
        elif state == "err":
            self.overlay.set_subtitle("⚠ " + text, busy=False)


def setup_logging():
    log = os.path.join(data_dir(), "log.txt")
    if getattr(sys, "frozen", False) or sys.stdout is None:
        f = open(log, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    print("\n===", time.strftime("%Y-%m-%d %H:%M:%S"), "başladı ===")


def main():
    setup_logging()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName("Oyun Çevirmen")
    try:
        app = App(qapp)
    except Exception as e:
        traceback.print_exc()
        QMessageBox.critical(None, "Oyun Çevirmen", f"Başlatılamadı:\n{e}")
        return 1
    qapp._app = app
    return qapp.exec()
