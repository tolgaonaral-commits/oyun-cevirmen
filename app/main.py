"""Oyun Çevirmen — ana kontrolcü: kısayollar, tarama, çeviri kuyrukları, sistem tepsisi, ana pencere."""
from __future__ import annotations
import os
import queue
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QLocale, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import capture, winapi
from . import theme as T
from .config import Config, data_dir, level_threshold
from .ocr import area_text, create_backend, english_tokens, sentence_context, word_at
from .overlay import Overlay, RegionSelector, ScreenMap
from .translator import Translator
from .selfupdate import UPDATED_FLAG, cleanup_downloads
from .updater import Updater, current_version, is_frozen
from .vocab import Vocab


class Bus(QObject):
    """Arka plan thread'lerinden arayüze sinyal köprüsü."""
    inspect_done = Signal(object)    # (token, word_dict | None)
    lookup_done = Signal(object)     # (key, result | Exception)
    lookup_partial = Signal(object)  # (key, yarım sonuç)
    scan_done = Signal(object)
    region_done = Signal(object)     # (state, text)
    area_done = Signal(object)       # (token, state, veri)
    status = Signal(str)
    state = Signal()                 # mod/durum değişti -> pencereyi yenile
    history = Signal()               # kelime listesi değişti


class LookupWorkers:
    """İki ayrı kuyruk:
       * kullanıcı: en son bakılan kelime önce (LIFO), eskiler atılır -> fareyi gezdirince bekleme birikmez
       * önceden-getirme: sadece kullanıcı isteği yokken çalışır
    """

    def __init__(self, fn):
        self.fn = fn
        self.user: list = []
        self.cv = threading.Condition()
        self.user_idle = threading.Event()
        self.user_idle.set()
        self.pre: queue.Queue = queue.Queue()
        threading.Thread(target=self._user_loop, daemon=True, name="lookup-user").start()
        threading.Thread(target=self._pre_loop, daemon=True, name="lookup-prefetch").start()

    def put_user(self, *args):
        with self.cv:
            self.user.append(args)
            del self.user[:-3]
            self.user_idle.clear()
            self.cv.notify()

    def put_prefetch(self, *args):
        self.pre.put(args)

    def clear_prefetch(self):
        try:
            while True:
                self.pre.get_nowait()
        except queue.Empty:
            pass

    def _user_loop(self):
        while True:
            with self.cv:
                while not self.user:
                    self.user_idle.set()
                    self.cv.wait()
                args = self.user.pop()
            try:
                self.fn(*args, True)
            except Exception:
                traceback.print_exc()

    def _pre_loop(self):
        while True:
            args = self.pre.get()
            self.user_idle.wait()
            try:
                self.fn(*args, False)
            except Exception:
                traceback.print_exc()


def wkey(word: str, ctx: str) -> str:
    return word.lower() + "|" + ctx


class App:
    def __init__(self, qapp: QApplication, start_hidden=False):
        self.qapp = qapp
        self.just_updated = UPDATED_FLAG in sys.argv
        self.cfg = Config()
        self.vocab = Vocab(os.path.join(data_dir(), "vocab.db"))
        self.tr = Translator(self.cfg, self.vocab)
        self.bus = Bus()
        self.ocr = None
        self.ocr_status = ""
        self.icon = T.app_icon()
        self._tts = None

        screen = QGuiApplication.primaryScreen()
        self.mon = capture.primary_monitor()
        self.smap = ScreenMap(screen, self.mon)
        self.overlay = Overlay(self.cfg, self.smap)
        self.overlay.show()
        self.selector = RegionSelector(self.smap)
        self.selector.selected.connect(self.on_region_selected)
        self.area_selector = RegionSelector(
            self.smap, "Analiz edilecek alanı fareyle seç (diyalog, görev metni, mektup, menü…)   ·   ESC: iptal",
            T.GOLD)
        self.area_selector.selected.connect(self.on_area_selected)

        # durum
        self.paused = False
        self.hotkeys_suspended = False
        self.results: dict[str, dict] = {}
        self.pending: set[str] = set()
        self.card_key: str | None = None
        self.card_word: dict | None = None
        self.card_from_hover = False
        self.card_t = 0.0
        self.scan_on = False
        self.scan_busy = False
        self.scan_sig = None
        self.scan_lines: list[dict] = []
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
        self.area_rect = None
        self.area_token = 0
        self.area_visible = False
        self.area_data: dict = {}
        self.area_hard: set[str] = set()
        self.keys_prev: dict[str, bool] = {}

        self.exec_inspect = ThreadPoolExecutor(1, thread_name_prefix="inspect")
        self.exec_scan = ThreadPoolExecutor(1, thread_name_prefix="scan")
        self.exec_region = ThreadPoolExecutor(1, thread_name_prefix="region")
        self.exec_area = ThreadPoolExecutor(1, thread_name_prefix="area")
        self.lookups = LookupWorkers(self._do_lookup)

        b = self.bus
        b.inspect_done.connect(self.on_inspect_done)
        b.lookup_done.connect(self.on_lookup_done)
        b.lookup_partial.connect(self.on_lookup_partial)
        b.scan_done.connect(self.on_scan_done)
        b.region_done.connect(self.on_region_done)
        b.area_done.connect(self.on_area_done)
        b.status.connect(self.on_status)

        self.overlay.set_region(self.region, False)
        self.updater = Updater(self.toast, on_exit=self.quit)
        self._build_tray()

        from .dashboard import MainWindow
        self.window = MainWindow(self)
        if self.just_updated:
            self.window.go("about")
        elif self.cfg["show_window_on_start"] and not start_hidden:
            self.window.show()
        if is_frozen():
            QTimer.singleShot(8000, lambda: self.updater.check(silent=True))
        threading.Thread(target=cleanup_downloads, kwargs={"busy": lambda: self.updater.busy},
                         daemon=True).start()
        if self.cfg["autostart"]:
            self.set_autostart(True)

        self.poll = QTimer(interval=25, timeout=self.tick)
        self.poll.start()
        self.scan_timer = QTimer(interval=self.cfg["scan_interval_ms"], timeout=self.scan_tick)
        self.region_timer = QTimer(interval=self.cfg["region_interval_ms"], timeout=self.region_tick)
        self._ollama_timer = QTimer(interval=20000, timeout=self._recheck_ollama)
        self._ollama_timer.start()

        threading.Thread(target=self._startup, daemon=True).start()

    # ------------------------------------------------------------------ başlangıç
    def _init_ocr(self):
        try:
            self.ocr = create_backend(self.cfg["ocr_engine"], self.cfg["ocr_language"])
            names = {"windows": "Windows OCR", "rapidocr": "RapidOCR"}
            self.ocr_status = f"{names.get(self.ocr.name, self.ocr.name)} hazır."
            if getattr(self.ocr, "lang_ok", True) is False:
                self.ocr_status += (" ⚠ İngilizce OCR dil paketi yok — okuma kalitesi düşük olabilir. "
                                    "Klasördeki install_english_ocr.bat ile kur.")
        except Exception as e:
            traceback.print_exc()
            self.ocr = None
            self.ocr_status = f"OCR açılamadı: {e}"

    def _startup(self):
        self._init_ocr()
        if self.cfg["translator"] == "ollama":
            self.tr.check_ollama()
        self.bus.state.emit()
        k = self.cfg
        ai = f"AI: {self.tr.model}" if self.tr.ollama_ok else (
            "Google Çeviri" if k["translator"] == "google" else "Yapay zekâ kapalı → Google")
        if self.just_updated:
            self.bus.status.emit(f"✓ Güncelleme tamamlandı (sürüm {current_version()})  ·  {ai}")
        else:
            self.bus.status.emit(f"✓ Hazır  ·  {ai}  ·  {k['key_inspect_hold']} basılı: kelime  ·  "
                                 f"{k['key_scan_toggle']}: tarama")
        if self.tr.ollama_ok:
            self.tr.warmup()

    def _recheck_ollama(self):
        """Ollama sonradan açılırsa/kapanırsa durumu güncel tut."""
        if self.cfg["translator"] != "ollama" or self.tr.ollama_ok:
            return
        before = self.tr.ollama_ok

        def job():
            self.tr.check_ollama()
            if self.tr.ollama_ok != before:
                self.bus.state.emit()
                if self.tr.ollama_ok:
                    self.bus.status.emit(f"✓ Yapay zekâ bağlandı: {self.tr.model}")
                    self.tr.warmup()
        threading.Thread(target=job, daemon=True).start()

    def on_status(self, msg):
        print(msg)
        self.toast(msg, 3500)
        self.tray.setToolTip("Oyun Çevirmen\n" + msg[:120])

    def toast(self, msg, ms=2400):
        self.overlay.toast(msg, ms)

    # ------------------------------------------------------------------ tepsi
    def _build_tray(self):
        self.qapp.setWindowIcon(self.icon)
        self.tray = QSystemTrayIcon(self.icon)
        m = QMenu()
        m.addAction("Oyun Çevirmen'i aç", lambda: self.window.go("home"))
        m.addSeparator()
        self.act_scan = QAction("Tarama modu", m, checkable=True)
        self.act_scan.triggered.connect(lambda: self.toggle_scan())
        self.act_region = QAction("Altyazı çevirisi", m, checkable=True)
        self.act_region.triggered.connect(lambda: self.toggle_region())
        self.act_pause = QAction("Duraklat", m, checkable=True)
        self.act_pause.triggered.connect(lambda: self.toggle_pause())
        m.addAction(self.act_scan)
        m.addAction(self.act_region)
        m.addAction("Altyazı bölgesi seç…", self.select_region)
        m.addAction("Alan analizi (bir alan seç)…", self.select_area)
        m.addAction(self.act_pause)
        m.addSeparator()
        m.addAction("Kelimelerim", lambda: self.window.go("vocab"))
        m.addAction("Tekrar et", lambda: self.window.go("review"))
        m.addAction("Ayarlar", lambda: self.window.go("settings"))
        m.addAction("Güncellemeleri kontrol et", lambda: self.updater.check(silent=False))
        m.addSeparator()
        m.addAction("Çıkış", self.quit)
        self.tray.setContextMenu(m)
        self.tray.setToolTip("Oyun Çevirmen")
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()
        self._menu = m

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.window.isVisible() and not self.window.isMinimized():
                self.window.hide()
            else:
                self.window.show_front()

    def quit(self):
        self.tray.hide()
        self.qapp.quit()
        os._exit(0)

    def _sync_actions(self):
        self.act_scan.setChecked(self.scan_on)
        self.act_region.setChecked(self.region_on)
        self.act_pause.setChecked(self.paused)
        self.bus.state.emit()

    # ------------------------------------------------------------------ ayarlar
    def on_setting_changed(self, key):
        if key == "scan_interval_ms":
            self.scan_timer.setInterval(int(self.cfg[key]))
        elif key == "ocr_engine":
            self.ocr = None
            self.ocr_status = "Yeniden başlatılıyor…"

            def job():
                self._init_ocr()
                self.bus.state.emit()
            threading.Thread(target=job, daemon=True).start()
        elif key in ("translator", "ollama_model", "target_lang", "show_context_translation"):
            self.results.clear()
            self.tr.ollama_ok = None
            self.lookups.clear_prefetch()

            def job():
                if self.cfg["translator"] == "ollama":
                    self.tr.check_ollama()
                    self.tr.warmup()
                self.bus.state.emit()
            threading.Thread(target=job, daemon=True).start()
        elif key in ("level",):
            self.scan_sig = None
        elif key == "autostart":
            self.set_autostart(bool(self.cfg[key]))
        self.overlay.update()
        self.bus.state.emit()

    def set_autostart(self, on: bool):
        if sys.platform != "win32":
            return
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                               winreg.KEY_SET_VALUE)
            if on:
                if is_frozen():
                    cmd = f'"{sys.executable}" --tray'
                else:
                    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    run = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")
                    cmd = f'"{pyw}" "{run}" --tray'
                winreg.SetValueEx(k, "OyunCevirmen", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "OyunCevirmen")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(k)
        except Exception as e:
            print("autostart hatası:", e)

    def on_vocab_changed(self):
        self.hard_words = [h for h in self.hard_words if not self.vocab.is_known(h["word"])]
        self._update_highlights()
        self.scan_sig = None
        self.bus.history.emit()

    # ------------------------------------------------------------------ ses
    def speak(self, text: str):
        if not text or not self.cfg["tts_enabled"]:
            return
        try:
            if self._tts is None:
                from PySide6.QtTextToSpeech import QTextToSpeech
                self._tts = QTextToSpeech()
                locs = [l for l in self._tts.availableLocales() if l.language() == QLocale.English]
                us = [l for l in locs if l.territory() == QLocale.UnitedStates]
                if us or locs:
                    self._tts.setLocale((us or locs)[0])
                else:
                    self.toast("İngilizce ses bulunamadı — Windows Ayarlar › Saat ve dil › Konuşma'dan ekleyebilirsin",
                               4500)
                self._tts.setRate(-0.1)
            self._tts.stop()
            self._tts.say(text)
        except Exception as e:
            print("TTS hatası:", e)
            self.toast("Sesli okuma kullanılamıyor")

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

    KEYS = ("key_pause", "key_scan_toggle", "key_region_select", "key_region_toggle", "key_mark_known",
            "key_hide_card", "key_speak", "key_area")

    def tick(self):
        if self.hotkeys_suspended:
            for k in self.KEYS:
                self.pressed(k)  # durumu güncelle, tetikleme
            return
        if self.pressed("key_pause"):
            self.toggle_pause()
        if self.paused:
            return
        if self.pressed("key_scan_toggle"):
            self.toggle_scan()
        if self.pressed("key_region_select"):
            self.select_region()
        if self.pressed("key_region_toggle"):
            self.toggle_region()
        if self.pressed("key_area"):
            self.select_area()
        if self.pressed("key_mark_known"):
            self.mark_card_known()
        if self.pressed("key_hide_card"):
            if self.overlay.card or not self.area_visible:
                self.hide_card()
            else:
                self.hide_area()
        if self.pressed("key_speak"):
            if self.card_word:
                self.speak(self.card_word["word"])
            elif self.area_visible and self.area_data.get("text"):
                self.speak(self.area_data["text"])

        cx, cy = winapi.cursor_pos()
        now = time.time()
        inspect_held = self.held("key_inspect_hold")

        # 1) Basılı tut -> imlecin altındaki herhangi bir kelime
        if inspect_held:
            moved = self.last_inspect_pos is None or \
                abs(cx - self.last_inspect_pos[0]) + abs(cy - self.last_inspect_pos[1]) > 12
            if moved and not self.inspect_busy and now - self.last_inspect_t > 0.1:
                hit = self._hit_scan(cx, cy, any_word=True)  # tarama sonuçlarında varsa OCR'a gerek yok
                if hit:
                    if wkey(hit["word"], hit["context"]) != self.card_key:
                        self.show_word(hit, from_hover=False)
                    self.last_inspect_pos = (cx, cy)
                else:
                    self.start_inspect(cx, cy)
        else:
            self.last_inspect_pos = None

        # 2) Tarama modunda zor kelimenin üstünde bekle -> kart
        if self.scan_on and not inspect_held:
            hit = self._hit_scan(cx, cy, any_word=False)
            if hit:
                k = wkey(hit["word"], hit["context"])
                if self.hover_cand != k:
                    self.hover_cand, self.hover_since = k, now
                    self.overlay.set_hover(hit["box"])
                elif now - self.hover_since >= self.cfg["hover_dwell_ms"] / 1000 and self.card_key != k:
                    self.show_word(hit, from_hover=True)
            elif self.hover_cand is not None:
                self.hover_cand = None
                if not self.overlay.card:
                    self.overlay.set_hover(None)

        # 3) Kartı otomatik kapat
        if self.overlay.card and self.card_word:
            ax, ay, aw, ah = self.card_word["box"]
            far = not (ax - 160 <= cx <= ax + aw + 160 and ay - 120 <= cy <= ay + ah + 120)
            expired = (now - self.card_t) * 1000 > self.cfg["card_autohide_ms"]
            if (self.card_from_hover and far) or (expired and far and not inspect_held):
                self.hide_card()

    # ------------------------------------------------------------------ modlar
    def toggle_pause(self):
        self.paused = not self.paused
        self.overlay.paused = self.paused
        if self.paused:
            self.hide_card()
            self.toast(f"⏸ Duraklatıldı — devam için {self.cfg['key_pause']}")
        else:
            self.scan_sig = None
            self.toast("▶ Devam ediyor")
        self.overlay.update()
        self._sync_actions()

    def toggle_scan(self):
        self.scan_on = not self.scan_on
        if self.scan_on:
            self.scan_sig = None
            self.scan_timer.start()
            self.scan_tick()
            self.toast(f"🔍 Tarama modu AÇIK — seviyen {self.cfg['level']}, zor kelimelerin üstüne gel")
        else:
            self.scan_timer.stop()
            self.hard_words = []
            self.scan_lines = []
            self.lookups.clear_prefetch()
            self._update_highlights()
            self.overlay.set_hover(None)
            self.toast("Tarama modu kapalı")
        self._sync_actions()

    def select_region(self):
        self.selector.start()

    def on_region_selected(self, rect):
        if rect is None:
            self.toast("Bölge seçimi iptal")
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
            self.toast(f"Önce {self.cfg['key_region_select']} ile altyazı bölgesini seç")
            self.select_region()
            self._sync_actions()
            return
        self.region_on = not self.region_on
        self.overlay.set_region(self.region, self.region_on)
        if self.region_on:
            self.region_sig = None
            self.region_last_raw = ""
            self.region_shown_src = ""
            self.region_timer.start()
            self.toast("💬 Altyazı çevirisi AÇIK")
        else:
            self.region_timer.stop()
            self.toast("Altyazı çevirisi kapalı")
        self._sync_actions()

    # ------------------------------------------------------------------ kart / kelime çevirisi
    def show_word(self, wd: dict, from_hover: bool):
        k = wkey(wd["word"], wd["context"])
        self.card_key, self.card_word, self.card_from_hover = k, wd, from_hover
        self.card_t = time.time()
        self.overlay.set_hover(wd["box"])
        base = {"word": wd["word"], "level": self.vocab.level(wd["word"]),
                "count": self.vocab.lookup_count(wd["word"])}
        res = self.results.get(k) or self.tr.cached_word(wd["word"], wd["context"])
        if res:
            self.results[k] = res
            self._show_result(res)
            return
        peek = self.tr.peek_word(wd["word"])
        if peek:  # başka bir cümledeki anlamını hemen göster, doğrusu gelince güncellenir
            data = {**base, **{f: peek.get(f) for f in ("in_context", "lemma", "pos", "ipa", "meanings")}}
            self.overlay.show_card(wd["box"], data, busy=True)
        else:
            self.overlay.show_card(wd["box"], base, busy=True)
        self.request_lookup(wd["word"], wd["context"], user=True)

    def _show_result(self, res):
        count = self._remember(res)
        data = {**res, "level": self.vocab.level(res.get("word", "")), "count": count}
        self.overlay.show_card(self.card_word["box"], data, busy=False)
        if self.cfg["tts_auto"]:
            self.speak(res.get("word", ""))

    def request_lookup(self, word, ctx, user: bool):
        k = wkey(word, ctx)
        if k in self.results:
            return
        if user:
            self.lookups.put_user(k, word, ctx)
        elif k not in self.pending:
            self.pending.add(k)
            self.lookups.put_prefetch(k, word, ctx)

    def _do_lookup(self, k, word, ctx, interactive):
        if k in self.results:
            if interactive:
                self.bus.lookup_done.emit((k, self.results[k]))
            return
        try:
            cb = (lambda part: self.bus.lookup_partial.emit((k, part))) if interactive else None
            res = self.tr.lookup_word(word, ctx, on_partial=cb)
        except Exception as e:
            res = e
        self.bus.lookup_done.emit((k, res))

    def on_lookup_partial(self, payload):
        k, part = payload
        if k == self.card_key and self.card_word:
            data = {"word": self.card_word["word"], "level": self.vocab.level(self.card_word["word"]),
                    "count": self.vocab.lookup_count(self.card_word["word"]), **part}
            self.overlay.show_card(self.card_word["box"], data, busy=True)

    def on_lookup_done(self, payload):
        k, res = payload
        self.pending.discard(k)
        if isinstance(res, Exception):
            if k == self.card_key and self.card_word:
                self.overlay.show_card(self.card_word["box"], {"word": self.card_word["word"]}, error=str(res))
            return
        self.results[k] = res
        if k == self.card_key and self.card_word:
            self._show_result(res)

    def remember(self, res) -> int:
        """Kelimeyi geçmişe ekle (dışarıdan, örn. Hızlı Çeviri)."""
        self._last_remembered = None
        return self._remember(res)

    def _remember(self, res) -> int:
        word = res.get("word", "")
        if not word:
            return 0
        key = (word.lower(), res.get("context", ""))
        if getattr(self, "_last_remembered", None) == key:
            return self.vocab.lookup_count(word)
        self._last_remembered = key
        meaning = res.get("in_context", "")
        if res.get("meanings"):
            meaning += " (" + ", ".join(res["meanings"][:3]) + ")"
        count = self.vocab.add_history(word, res.get("lemma", ""), meaning, res.get("context", ""))
        self.bus.history.emit()
        return count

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
        self.hide_card()
        self.on_vocab_changed()
        self.toast(f"✓ '{w}' artık biliniyor — bir daha işaretlenmeyecek")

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
        if token != self.inspect_token or not result:
            return
        if wkey(result["word"], result["context"]) != self.card_key:
            self.show_word(result, from_hover=False)

    # ------------------------------------------------------------------ tarama modu
    def scan_tick(self):
        if self.scan_busy or self.ocr is None or self.paused:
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
            out = []
            thr, mlen = level_threshold(self.cfg["level"]), self.cfg["min_word_len"]
            for ln in lines:
                ctx = None
                for i, wd in enumerate(ln.words):
                    tok = english_tokens(wd)
                    if not tok:
                        continue
                    lvl = self.vocab.hard_level(tok, thr, mlen, line_start=(i == 0))
                    if ctx is None:
                        ctx = sentence_context(lines, ln)
                    out.append({"word": tok, "context": ctx, "box": (wd.x, wd.y, wd.w, wd.h), "level": lvl})
        except Exception:
            traceback.print_exc()
        self.bus.scan_done.emit(out)

    def on_scan_done(self, out):
        self.scan_busy = False
        if out is None or not self.scan_on:
            return
        self.scan_lines = out
        self.hard_words = [w for w in out if w["level"]]
        self._update_highlights()
        if self.cfg["prefetch"]:
            cx, cy = winapi.cursor_pos()

            def dist(w):
                x, y, ww, hh = w["box"]
                return (x + ww / 2 - cx) ** 2 + (y + hh / 2 - cy) ** 2
            for w in sorted(self.hard_words, key=dist)[:12]:
                self.request_lookup(w["word"], w["context"], user=False)

    def _update_highlights(self):
        self.overlay.set_highlights([(w["box"], w["level"]) for w in self.hard_words])

    def _hit_scan(self, cx, cy, any_word: bool):
        src = self.scan_lines if any_word else self.hard_words
        for w in src:
            x, y, ww, hh = w["box"]
            if x - 3 <= cx <= x + ww + 3 and y - 3 <= cy <= y + hh + 3:
                return w
        return None

    # ------------------------------------------------------------------ bölge (altyazı) modu
    def region_tick(self):
        if self.region_busy or self.ocr is None or not self.region_on or self.paused:
            return
        self.region_busy = True
        self.exec_region.submit(self._region_job, self.region)

    def _region_job(self, region):
        try:
            img, off = capture.grab(*region)
            sig = capture.frame_signature(img)
            if not capture.changed(self.region_sig, sig, 1.0):
                self.bus.region_done.emit(("same", None))
                return
            self.region_sig = sig
            lines = self.ocr.recognize(img, off, 1.5)
            text = " ".join(" ".join(l.text.split()) for l in lines)
            # Daktilo efekti için: aynı metin iki kez üst üste görülünce çevir
            if text != self.region_last_raw:
                self.region_last_raw = text
                self.region_sig = None
                self.bus.region_done.emit(("same", None))
                return
            if not text or sum(c.isalpha() for c in text) < 3 or text == self.region_shown_src:
                self.bus.region_done.emit(("same", None))
                return
            self.region_shown_src = text
            self.bus.region_done.emit(("busy", text))
            out = self.tr.translate_text(text, self.region_history,
                                         on_partial=lambda t: self.bus.region_done.emit(("partial", t)))
            self.region_history = (self.region_history + [text])[-3:]
            self.bus.region_done.emit(("ok", out))
        except Exception as e:
            traceback.print_exc()
            self.bus.region_done.emit(("err", str(e)))

    def on_region_done(self, payload):
        state, text = payload
        if state == "busy":
            self.overlay.set_subtitle(self.overlay.sub_text, src=text, busy=True)
            return
        if state == "partial":
            if self.region_on:
                self.overlay.set_subtitle(text, busy=True)
            return
        self.region_busy = False
        if not self.region_on:
            return
        if state == "ok":
            self.overlay.set_subtitle(text, busy=False)
        elif state == "err":
            self.overlay.set_subtitle("⚠ " + text, busy=False)

    # ------------------------------------------------------------------ alan analizi
    def select_area(self):
        if self.ocr is None:
            self.toast("OCR henüz hazır değil, birkaç saniye sonra tekrar dene")
            return
        self.hide_card()
        self.area_selector.start()

    def on_area_selected(self, rect):
        if rect is None:
            self.toast("Alan seçimi iptal")
            return
        self.area_rect = rect
        self.area_token += 1
        self.area_visible = True
        self.area_data = {"stage": "okunuyor"}
        self.area_hard = set()
        self.overlay.show_area(rect, self.area_data, busy=True)
        self.exec_area.submit(self._area_job, self.area_token, rect)

    def hide_area(self):
        self.area_visible = False
        self.area_token += 1  # devam eden analizin sonucu paneli tekrar açmasın
        self.overlay.hide_area()

    def _area_hard_words(self, lines) -> list[str]:
        thr, mlen = level_threshold(self.cfg["level"]), self.cfg["min_word_len"]
        seen: dict[str, float] = {}
        for ln in lines:
            for i, wd in enumerate(ln.words):
                tok = english_tokens(wd)
                if tok and tok.lower() not in seen and self.vocab.hard_level(tok, thr, mlen, line_start=(i == 0)):
                    seen[tok.lower()] = self.vocab.word_zipf(tok)
        return sorted(seen, key=seen.get)[:12]  # en nadirler önce

    def _area_job(self, token, rect):
        emit = lambda state, val: self.bus.area_done.emit((token, state, val))
        try:
            time.sleep(0.15)  # seçim penceresi ekrandan tamamen kalksın
            img, off = capture.grab(*rect)
            big = max(rect[2], rect[3])
            up = self.cfg["inspect_upscale"] if big <= 1400 else (1.5 if big <= 2200 else 1.0)
            lines = self.ocr.recognize(img, off, up)
            text = area_text(lines)
            if sum(c.isalpha() for c in text) < 2:
                emit("err", "Bu alanda okunabilen bir yazı bulunamadı. Biraz daha geniş bir alan seçmeyi dene.")
                return
            hard = self._area_hard_words(lines)
            emit("text", {"text": text, "hard": hard})
            res = self.tr.analyze_text(text, hard, self.cfg["level"],
                                       on_partial=lambda part: emit("partial", part))
            emit("ok", res)
        except Exception as e:
            traceback.print_exc()
            emit("err", str(e))

    def _decorate_words(self, words):
        out = []
        for w in words or []:
            en = w.get("en", "").strip()
            single = en and " " not in en
            out.append({**w, "level": self.vocab.level(en) if single else None})
        return out

    def on_area_done(self, payload):
        token, state, val = payload
        if token != self.area_token or not self.area_visible:
            return
        rect = self.area_rect
        if state == "text":
            self.area_hard = set(val["hard"])
            self.area_data = {"text": val["text"], "stage": "çevriliyor"}
            self.overlay.show_area(rect, self.area_data, busy=True)
        elif state == "partial":
            data = {**self.area_data, **val, "words": self._decorate_words(val.get("words"))}
            self.overlay.show_area(rect, data, busy=True)
        elif state == "ok":
            self.area_data = {**self.area_data, **val, "words": self._decorate_words(val.get("words"))}
            self.area_data.pop("stage", None)
            self.overlay.show_area(rect, self.area_data, busy=False)
            if self.cfg["area_save_words"]:
                self._save_area_words(self.area_data)
        elif state == "err":
            self.overlay.show_area(rect, self.area_data, busy=False, error="⚠ " + str(val))

    def _save_area_words(self, data):
        """Analizdeki zor kelimeleri ve kalıpları Kelimelerim'e ekler (tekrar listesine girerler)."""
        text = data.get("text", "")
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
        thr = level_threshold(self.cfg["level"])
        saved = 0
        for w in data.get("words") or []:
            en = w["en"].strip()
            phrase = " " in en
            if not phrase and en.lower() not in self.area_hard and not self.vocab.hard_level(en, thr, 1):
                continue  # kullanıcının seviyesine göre kolay kelime
            if not phrase and self.vocab.is_known(en):
                continue
            first = en.split()[0].lower()
            ctx = next((s for s in sentences if first in s.lower()), text[:200])
            meaning = w["tr"] + (f" — {w['note']}" if w.get("note") else "")
            self.vocab.add_history(en, "", meaning, ctx[:300])
            saved += 1
        if saved:
            self.bus.history.emit()
            self.toast(f"📚 {saved} kelime/kalıp Kelimelerim'e eklendi", 2200)


def setup_logging():
    log = os.path.join(data_dir(), "log.txt")
    try:
        if os.path.exists(log) and os.path.getsize(log) > 2_000_000:
            os.replace(log, log + ".old")
    except Exception:
        pass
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
    qapp.setStyleSheet(T.QSS)
    try:
        app = App(qapp, start_hidden="--tray" in sys.argv)
    except Exception as e:
        traceback.print_exc()
        QMessageBox.critical(None, "Oyun Çevirmen", f"Başlatılamadı:\n{e}")
        return 1
    qapp._app = app
    return qapp.exec()
