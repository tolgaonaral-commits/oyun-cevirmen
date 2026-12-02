"""Ana pencere: Ana Sayfa, Kelimelerim, Tekrar Et, Hızlı Çeviri, Ayarlar, Hakkında."""
from __future__ import annotations
import csv
import html
import os
import re
import threading
import webbrowser

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QColorDialog, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSlider, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from . import theme as T
from .config import DEFAULTS, LEVELS, data_dir, level_threshold, word_level
from .translator import RECOMMENDED_MODELS, TARGET_LANGS
from .updater import REPO, current_version
from .widgets import (Avatar, ClickableRow, GradientFrame, HeroBanner, KeyCaptureButton, Segmented, StatTile,
                      ToggleSwitch, button, card, clear_layout, hbox, key_label, label, level_chip, time_ago, vbox)


class Sig(QObject):
    """Arka plan thread'lerinden arayüze sinyal."""
    s = Signal(object)


def run_bg(fn, done):
    """fn'i arka planda çalıştır, sonucu (veya hatayı) arayüz thread'inde done(sonuç) ile ver."""
    sig = Sig()
    sig.s.connect(done)

    def job():
        try:
            res = fn()
        except Exception as e:
            res = e
        sig.s.emit(res)
    threading.Thread(target=job, daemon=True).start()
    return sig  # referansı tut


def section_title(text, link_text=None, link_cb=None):
    row = QHBoxLayout()
    row.setContentsMargins(2, 6, 2, 0)
    row.addWidget(label(text, "H2"))
    row.addStretch(1)
    if link_text:
        row.addWidget(button(link_text, "Ghost", link_cb))
    return row


def scroll(widget: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    widget.setObjectName("ScrollBody")
    sa.setWidget(widget)
    return sa


# ======================================================================= Ana Sayfa
class ModeCard(GradientFrame):
    def __init__(self, icon, title, desc, keys: list[str], c1, c2, glow, toggle_cb=None, action=None):
        super().__init__(c1, c2, glow=glow)
        self.setMinimumHeight(190)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(8)
        ic = QLabel(icon)
        ic.setFixedSize(46, 46)
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet("background: rgba(255,255,255,40); border-radius: 23px; font-size: 22px;")
        self.switch = None
        top = hbox(ic, None)
        if toggle_cb:
            self.switch = ToggleSwitch()
            self.switch.toggled.connect(lambda _on: toggle_cb())
            top.addWidget(self.switch, 0, Qt.AlignTop)
        if action:
            top.addWidget(button(action[0], "Primary", action[1]), 0, Qt.AlignTop)
        lay.addLayout(top)
        t = label(title)
        t.setStyleSheet("font-size:18px; font-weight:800;")
        lay.addWidget(t)
        d = label(desc, wrap=True)
        d.setStyleSheet("color: rgba(255,255,255,200); font-size:12px;")
        lay.addWidget(d)
        lay.addStretch(1)
        self.keys_row = QHBoxLayout()
        self.keys_row.setSpacing(6)
        lay.addLayout(self.keys_row)
        self.set_keys(keys)

    def set_keys(self, keys):
        clear_layout(self.keys_row)
        for k in keys:
            l = QLabel(k)
            l.setStyleSheet("background: rgba(0,0,0,90); border:1px solid rgba(255,255,255,50); border-radius:6px;"
                            "padding:2px 8px; font-family: Consolas; font-weight:700; font-size:11px;")
            self.keys_row.addWidget(l)
        self.keys_row.addStretch(1)

    def set_on(self, on: bool):
        if self.switch:
            self.switch.set_silent(on)
        self.set_active(on)


class HomePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.app = win, win.app
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- orta sütun
        mid = QWidget()
        m = QVBoxLayout(mid)
        m.setContentsMargins(28, 24, 28, 24)
        m.setSpacing(14)
        self.hero = HeroBanner("Oyunda İngilizce, anında Türkçe",
                               "Bilmediğin kelimenin üstüne gel, anlamı o cümleye göre çıksın. "
                               "Baktığın her kelime listene eklenir, sonra tekrar edip kalıcı öğrenirsin.")
        m.addWidget(self.hero)
        m.addLayout(section_title("Modlar", "Kısayolları değiştir", lambda: win.go("settings", "keys")))
        grid = QGridLayout()
        grid.setSpacing(14)
        self.card_inspect = ModeCard("🖱", "Basılı Tut & Bak",
                                     "Tuşu basılı tutup fareyi herhangi bir kelimeye getir. Anlamı, okunuşu ve "
                                     "cümledeki kullanımı anında açılır.", [], "#7b2650", "#3d0c27", T.ORANGE)
        self.card_scan = ModeCard("🔍", "Tarama Modu",
                                  "Ekranı sürekli okur, seviyene göre zor kelimelerin altını çizer. Üstüne "
                                  "gelmen yeterli — çeviri önceden hazır.", [], "#8a2a4f", "#43102c", T.GOLD,
                                  toggle_cb=self.app.toggle_scan)
        self.card_region = ModeCard("💬", "Altyazı Çevirisi",
                                    "Diyalog kutusunu veya altyazı satırını seç; yazı değiştikçe Türkçesi hemen "
                                    "altında belirir.", [], "#5d1e5c", "#2b0b2c", T.PINK,
                                    toggle_cb=self.app.toggle_region)
        self.card_area = ModeCard("📖", "Alan Analizi",
                                  "Bir alanı seç (diyalog, görev metni, mektup…). İçindeki yazının tamamı çevrilir, "
                                  "önemli kelime ve kalıplar o metindeki anlamıyla açıklanır.", [],
                                  "#7a3a1e", "#3a1210", T.ORANGE, action=("Alan seç", self._pick_area))
        grid.addWidget(self.card_inspect, 0, 0)
        grid.addWidget(self.card_scan, 0, 1)
        grid.addWidget(self.card_region, 1, 0)
        grid.addWidget(self.card_area, 1, 1)
        m.addLayout(grid)

        m.addLayout(section_title("Durum"))
        st = QHBoxLayout()
        st.setSpacing(14)
        self.ai_card, ai = card()
        self.ai_title = label("Yapay Zekâ", "H3")
        self.ai_dot = QLabel("●")
        self.ai_text = label("", wrap=True)
        self.ai_text.setObjectName("Muted")
        self.ai_btns = QHBoxLayout()
        ai.addLayout(hbox(self.ai_dot, self.ai_title, None, spacing=8))
        ai.addWidget(self.ai_text)
        ai.addLayout(self.ai_btns)
        self.ocr_card, oc = card()
        self.ocr_dot = QLabel("●")
        self.ocr_text = label("", wrap=True)
        self.ocr_text.setObjectName("Muted")
        oc.addLayout(hbox(self.ocr_dot, label("Ekran Okuma (OCR)", "H3"), None, spacing=8))
        oc.addWidget(self.ocr_text)
        oc.addLayout(hbox(button("Ayarlar", None, lambda: win.go("settings", "ocr")), None))
        st.addWidget(self.ai_card, 3)
        st.addWidget(self.ocr_card, 2)
        m.addLayout(st)
        m.addStretch(1)
        root.addWidget(scroll(mid), 1)

        # ---- sağ panel
        right = QWidget()
        right.setObjectName("RightPanel")
        right.setFixedWidth(310)
        r = QVBoxLayout(right)
        r.setContentsMargins(20, 24, 20, 20)
        r.setSpacing(12)
        r.addLayout(section_title("Bugün"))
        g = QGridLayout()
        g.setSpacing(10)
        self.t_today = StatTile("bakılan kelime", T.GOLD)
        self.t_new = StatTile("yeni kelime", T.PINK)
        self.t_due = StatTile("tekrar bekliyor", T.ORANGE)
        self.t_streak = StatTile("gün seri 🔥", T.GREEN)
        g.addWidget(self.t_today, 0, 0)
        g.addWidget(self.t_new, 0, 1)
        g.addWidget(self.t_due, 1, 0)
        g.addWidget(self.t_streak, 1, 1)
        r.addLayout(g)
        r.addLayout(section_title("Son baktıkların", "Tümü", lambda: win.go("vocab")))
        self.recent = QVBoxLayout()
        self.recent.setSpacing(8)
        r.addLayout(self.recent)
        r.addStretch(1)
        self.review_btn = button("🧠  Tekrar et", "Primary", lambda: win.go("review"))
        self.review_btn.setMinimumHeight(44)
        r.addWidget(self.review_btn)
        root.addWidget(right)

    def _pick_area(self):
        """Pencere oyunun önünü kapatmasın: önce gizle, sonra alan seçimini başlat."""
        self.win.hide()
        QTimer.singleShot(250, self.app.select_area)

    def refresh(self):
        app, cfg = self.app, self.app.cfg
        self.card_inspect.set_keys([key_label(cfg["key_inspect_hold"]) + " basılı"])
        self.card_scan.set_keys([key_label(cfg["key_scan_toggle"])])
        self.card_region.set_keys([key_label(cfg["key_region_select"]) + " bölge seç",
                                   key_label(cfg["key_region_toggle"]) + " aç/kapa"])
        self.card_area.set_keys([key_label(cfg["key_area"]) + " alan seç"])
        self.card_inspect.set_active(not app.paused)
        self.card_area.set_active(not app.paused)
        self.card_scan.set_on(app.scan_on)
        self.card_region.set_on(app.region_on)

        tr = app.tr
        clear_layout(self.ai_btns)
        if cfg["translator"] == "google":
            color, text = T.GOLD, "Google Çeviri kullanılıyor (internet gerekir, cümleye göre anlam yok)."
            self.ai_btns.addWidget(button("Yerel yapay zekâya geç", "Primary", lambda: self.win.go("settings", "ai")))
        elif tr.ollama_ok:
            color = T.GREEN
            text = f"<b>{tr.model}</b> çalışıyor · çeviriler bilgisayarında, ekran kartında yapılıyor."
            self.ai_btns.addWidget(button("Modeli değiştir", None, lambda: self.win.go("settings", "ai")))
        elif tr.ollama_running:
            color, text = T.ORANGE, "Ollama açık ama model yüklü değil. Tek tıkla indirebilirsin."
            self.ai_btns.addWidget(button("Model indir", "Primary", lambda: self.win.go("settings", "ai")))
        elif tr.ollama_ok is None:
            color, text = T.DIM, "Kontrol ediliyor…"
        else:
            color, text = T.RED, ("Ollama çalışmıyor. Açıksa birkaç saniye içinde bağlanır; kurulu değilse indir. "
                                  "Bu sırada Google Çeviri kullanılır.")
            self.ai_btns.addWidget(button("Ollama'yı indir", "Primary",
                                          lambda: webbrowser.open("https://ollama.com/download")))
        self.ai_btns.addStretch(1)
        self.ai_dot.setStyleSheet(f"color:{color}; font-size:16px;")
        self.ai_text.setText(text)
        self.ai_text.setTextFormat(Qt.RichText)

        ok = app.ocr is not None
        self.ocr_dot.setStyleSheet(f"color:{T.GREEN if ok else T.RED}; font-size:16px;")
        self.ocr_text.setText(app.ocr_status or "Başlatılıyor…")

        pills = [("Duraklatıldı", T.RED)] if app.paused else []
        pills.append((("AI: " + tr.model) if tr.ollama_ok and cfg["translator"] == "ollama" else "Google Çeviri",
                      T.GREEN if tr.ollama_ok else T.GOLD))
        pills.append((f"Seviye: {cfg['level']}", T.GOLD))
        if app.scan_on:
            pills.append(("Tarama açık", T.GOLD))
        if app.region_on:
            pills.append(("Altyazı açık", T.PINK))
        self.hero.set_pills(pills)
        self.refresh_stats()

    def refresh_stats(self):
        s = self.app.vocab.stats()
        self.t_today.set(s["today"])
        self.t_new.set(s["new_today"])
        self.t_due.set(s["due"])
        self.t_streak.set(s["streak"])
        self.review_btn.setText(f"🧠  Tekrar et  ·  {s['due']} kelime" if s["due"] else "🧠  Tekrar et")
        clear_layout(self.recent)
        rows = self.app.vocab.history(limit=6)
        if not rows:
            e = label("Henüz kelimeye bakmadın. Oyunda "
                      f"{key_label(self.app.cfg['key_inspect_hold'])} tuşunu basılı tutup bir kelimeye gel!",
                      "Muted", wrap=True)
            self.recent.addWidget(e)
        for h in rows:
            row = ClickableRow()
            lv = self.app.vocab.level(h["word"])
            known = self.app.vocab.is_known(h["word"])
            lay = QHBoxLayout(row)
            lay.setContentsMargins(10, 8, 12, 8)
            lay.setSpacing(10)
            lay.addWidget(Avatar(h["word"], T.LEVEL_COLORS.get(lv, T.DIM)))
            col = QVBoxLayout()
            col.setSpacing(0)
            w = label(("✓ " if known else "") + h["word"])
            w.setStyleSheet("font-weight:700; font-size:14px;")
            mn = label((h["meaning"] or "").split(" (")[0][:34], "Dim")
            col.addWidget(w)
            col.addWidget(mn)
            lay.addLayout(col, 1)
            lay.addWidget(label(time_ago(h["last"]), "Dim"), 0, Qt.AlignTop)
            row.clicked.connect(lambda word=h["word"]: self.win.go("vocab", word))
            self.recent.addWidget(row)


# ======================================================================= Kelimelerim
class VocabPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.app = win, win.app
        self.filter = "all"
        self.rows: list[dict] = []
        root = QHBoxLayout(self)
        root.setContentsMargins(28, 24, 20, 24)
        root.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(12)
        self.title_sub = label("", "Muted")
        left.addLayout(hbox(vbox(label("Kelimelerim", "H1"), self.title_sub, spacing=2), None,
                            button("⬇  CSV (Anki/Quizlet)", None, self.export)))
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔎  Kelime veya anlam ara…")
        self.search.setClearButtonEnabled(True)
        self.seg = Segmented([("all", "Hepsi"), ("learning", "Öğreniyorum"), ("known", "Biliyorum")], "all")
        self.seg.changed.connect(self._set_filter)
        left.addLayout(hbox(self.search, self.seg, spacing=12))
        self._debounce = QTimer(self, singleShot=True, interval=200, timeout=self.refresh)
        self.search.textChanged.connect(lambda _t: self._debounce.start())

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Kelime", "Anlam", "Seviye", "Kaç kez", "Son bakış"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.itemSelectionChanged.connect(self._show_detail)
        left.addWidget(self.table, 1)
        root.addLayout(left, 1)

        # detay paneli
        self.detail, d = card((22, 22, 22, 22), 10)
        self.detail.setFixedWidth(320)
        self.d_word = label("", wrap=True)
        self.d_word.setStyleSheet("font-size:28px; font-weight:800;")
        self.d_level = QHBoxLayout()
        self.d_meaning = label("", wrap=True)
        self.d_meaning.setStyleSheet(f"font-size:18px; font-weight:700; color:{T.GOLD};")
        self.d_ctx = label("", wrap=True, rich=True)
        self.d_ctx.setObjectName("Muted")
        self.d_info = label("", "Dim", wrap=True)
        self.b_speak = button("🔊  Dinle", None, lambda: self.app.speak(self._sel_word()))
        self.b_known = button("✓  Biliyorum", "Good", self._toggle_known)
        self.b_del = button("Sil", "Danger", self._delete)
        d.addWidget(self.d_word)
        d.addLayout(self.d_level)
        d.addWidget(self.d_meaning)
        d.addWidget(label("Geçtiği cümle", "Dim"))
        d.addWidget(self.d_ctx)
        d.addWidget(self.d_info)
        d.addStretch(1)
        d.addLayout(hbox(self.b_speak, self.b_known))
        d.addWidget(self.b_del)
        root.addWidget(self.detail)
        self.detail.setVisible(False)

    def _set_filter(self, f):
        self.filter = f
        self.refresh()

    def refresh(self, select_word: str | None = None):
        v = self.app.vocab
        rows = v.history(self.search.text().strip())
        if self.filter == "known":
            rows = [r for r in rows if v.is_known(r["word"])]
        elif self.filter == "learning":
            rows = [r for r in rows if not v.is_known(r["word"])]
        self.rows = rows
        s = v.stats()
        self.title_sub.setText(f"{s['words']} kelimeye baktın · {s['known']} kelimeyi biliyorsun · "
                               f"{s['due']} tekrar bekliyor")
        self.table.setRowCount(len(rows))
        for i, h in enumerate(rows):
            known = v.is_known(h["word"])
            lv = v.level(h["word"])
            vals = [("✓ " if known else "") + h["word"], (h["meaning"] or ""), lv, str(h["count"]),
                    time_ago(h["last"])]
            for j, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if j == 0:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if j == 2:
                    it.setForeground(QColor(T.LEVEL_COLORS.get(lv, T.DIM)))
                    it.setTextAlignment(Qt.AlignCenter)
                if known and j != 2:
                    it.setForeground(QColor(T.DIM))
                self.table.setItem(i, j, it)
        if select_word:
            for i, h in enumerate(rows):
                if h["word"] == select_word.lower():
                    self.table.selectRow(i)
                    self.table.scrollToItem(self.table.item(i, 0))
                    break
        self._show_detail()

    def _sel_rows(self) -> list[dict]:
        return [self.rows[i.row()] for i in self.table.selectionModel().selectedRows() if i.row() < len(self.rows)]

    def _sel_word(self) -> str:
        r = self._sel_rows()
        return r[0]["word"] if r else ""

    def _show_detail(self):
        rows = self._sel_rows()
        if not rows:
            self.detail.setVisible(False)
            return
        h = rows[0]
        v = self.app.vocab
        self.detail.setVisible(True)
        self.d_word.setText(h["word"])
        clear_layout(self.d_level)
        self.d_level.addWidget(level_chip(v.level(h["word"])))
        if h["lemma"] and h["lemma"].lower() != h["word"]:
            self.d_level.addWidget(label(f"kök: {h['lemma']}", "Dim"))
        self.d_level.addStretch(1)
        self.d_meaning.setText(h["meaning"] or "—")
        ctx = html.escape(h["context"] or "")
        if h["word"]:
            ctx = re.sub(r"(?i)\b(" + re.escape(html.escape(h["word"])) + r")\b",
                         rf"<b style='color:{T.GOLD}'>\1</b>", ctx)
        self.d_ctx.setText(ctx or "—")
        known = v.is_known(h["word"])
        box = h.get("box") or 0
        self.d_info.setText(f"{h['count']} kez baktın · ilk: {time_ago(h['first'])}"
                            + ("" if known else f" · tekrar kutusu {box}/6"))
        self.b_known.setText("↺  Öğreniyorum" if known else "✓  Biliyorum")
        self.b_known.setObjectName("Warn" if known else "Good")
        self.b_known.style().unpolish(self.b_known)
        self.b_known.style().polish(self.b_known)

    def _toggle_known(self):
        rows = self._sel_rows()
        if not rows:
            return
        v = self.app.vocab
        if v.is_known(rows[0]["word"]):
            v.unmark_known(*[r["word"] for r in rows])
        else:
            v.mark_known(*[r["word"] for r in rows])
        self.app.on_vocab_changed()
        self.refresh(rows[0]["word"])

    def _delete(self):
        rows = self._sel_rows()
        self.app.vocab.delete_history(*[r["word"] for r in rows])
        self.app.on_vocab_changed()
        self.refresh()

    def _menu(self, pos):
        if not self._sel_rows():
            return
        m = QMenu(self)
        m.addAction("🔊  Sesli oku", lambda: self.app.speak(self._sel_word()))
        m.addAction("✓  Biliyorum / Öğreniyorum", self._toggle_known)
        m.addAction("📋  Kopyala", lambda: QApplication.clipboard().setText(self._sel_word()))
        m.addSeparator()
        m.addAction("🗑  Sil", self._delete)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "CSV kaydet", "kelimelerim.csv", "CSV (*.csv)")
        if not path:
            return
        v = self.app.vocab
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            for h in v.history():
                if not v.is_known(h["word"]):
                    w.writerow([h["lemma"] or h["word"], h["meaning"] or "", h["context"] or ""])
        self.app.toast("✓ CSV kaydedildi")


# ======================================================================= Tekrar Et
class ReviewPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.app = win, win.app
        self.queue: list[dict] = []
        self.cur: dict | None = None
        self.revealed = False
        self.setFocusPolicy(Qt.StrongFocus)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        self.sub = label("", "Muted")
        root.addLayout(hbox(vbox(label("Tekrar Et", "H1"), self.sub, spacing=2), None))
        center = QHBoxLayout()
        center.addStretch(1)
        self.box = GradientFrame("#5e1a42", "#2b0b1f", radius=26, glow=T.PINK)
        self.box.setMinimumSize(620, 400)
        self.box.setMaximumWidth(760)
        b = QVBoxLayout(self.box)
        b.setContentsMargins(40, 34, 40, 30)
        b.setSpacing(12)
        self.lv_row = QHBoxLayout()
        b.addLayout(self.lv_row)
        self.word = label("", wrap=True)
        self.word.setAlignment(Qt.AlignCenter)
        self.word.setStyleSheet("font-size:44px; font-weight:800;")
        self.ctx = label("", wrap=True, rich=True)
        self.ctx.setAlignment(Qt.AlignCenter)
        self.ctx.setStyleSheet("font-size:15px; color: rgba(255,255,255,190);")
        self.answer = label("", wrap=True)
        self.answer.setAlignment(Qt.AlignCenter)
        self.answer.setStyleSheet(f"font-size:24px; font-weight:800; color:{T.GOLD};")
        b.addStretch(1)
        b.addWidget(self.word)
        b.addWidget(self.ctx)
        b.addSpacing(8)
        b.addWidget(self.answer)
        b.addStretch(1)
        self.b_show = button("Cevabı göster  (Boşluk)", "Primary", self.reveal)
        self.b_show.setMinimumHeight(46)
        self.b_again = button("Bilemedim  (1)", "Danger", lambda: self.grade("again"))
        self.b_hard = button("Zor  (2)", "Warn", lambda: self.grade("hard"))
        self.b_good = button("Bildim  (3)", "Good", lambda: self.grade("good"))
        for x in (self.b_again, self.b_hard, self.b_good):
            x.setMinimumHeight(46)
        self.grade_row = hbox(self.b_again, self.b_hard, self.b_good, spacing=12)
        b.addWidget(self.b_show)
        b.addLayout(self.grade_row)
        center.addWidget(self.box, 3)
        center.addStretch(1)
        root.addLayout(center, 1)
        self.empty = label("", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("font-size:16px; color: rgba(255,255,255,190);")
        root.addWidget(self.empty)
        root.addStretch(0)
        for key, fn in (("Space", self.reveal), ("1", lambda: self.grade("again")), ("2", lambda: self.grade("hard")),
                        ("3", lambda: self.grade("good")), ("S", lambda: self.cur and self.app.speak(self.cur["word"]))):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    def refresh(self):
        self.queue = self.app.vocab.due_words(100)
        self.next()
        self.setFocus()

    def next(self):
        s = self.app.vocab.stats()
        self.sub.setText(f"Bugün {s['reviews_today']} tekrar yaptın · {len(self.queue)} kelime bekliyor · "
                         "Bildikçe aralık uzar: 10 dk → 1 gün → 3 gün → 1 hafta → 16 gün → 35 gün")
        if not self.queue:
            self.cur = None
            self.box.setVisible(False)
            self.empty.setVisible(True)
            self.empty.setText("🎉  Şu an tekrar edilecek kelime yok.\n\nOyunda kelimelere baktıkça burası dolar; "
                               "her kelime doğru zamanda tekrar karşına çıkar.")
            return
        self.empty.setVisible(False)
        self.box.setVisible(True)
        self.cur = self.queue.pop(0)
        self.revealed = False
        w = self.cur["word"]
        clear_layout(self.lv_row)
        self.lv_row.addStretch(1)
        self.lv_row.addWidget(level_chip(self.app.vocab.level(w)))
        self.lv_row.addWidget(label(f"kutu {self.cur.get('box') or 0}/6", "Dim"))
        self.lv_row.addStretch(1)
        self.word.setText(w)
        ctx = html.escape(self.cur["context"] or "")
        ctx = re.sub(r"(?i)\b(" + re.escape(html.escape(w)) + r")\b", rf"<b style='color:{T.GOLD}'>\1</b>", ctx)
        self.ctx.setText(f"“{ctx}”" if ctx else "")
        self.answer.setText("")
        self.b_show.setVisible(True)
        for x in (self.b_again, self.b_hard, self.b_good):
            x.setVisible(False)
        if self.app.cfg["tts_auto"]:
            self.app.speak(w)

    def reveal(self):
        if not self.cur or self.revealed:
            return
        self.revealed = True
        self.answer.setText(self.cur["meaning"] or "—")
        self.b_show.setVisible(False)
        for x in (self.b_again, self.b_hard, self.b_good):
            x.setVisible(True)

    def grade(self, g):
        if not self.cur or not self.revealed:
            return
        box = self.app.vocab.review(self.cur["word"], g)
        if g == "again":
            self.queue.insert(min(3, len(self.queue)), self.cur)
        if box >= 6:
            self.app.toast(f"🏆 '{self.cur['word']}' artık kalıcı — bildiklerine eklendi")
        self.app.on_vocab_changed()
        self.next()


# ======================================================================= Hızlı Çeviri
class QuickPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.app = win, win.app
        self._sig = None
        self._partial = Sig()
        self._partial.s.connect(self._show_partial)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        root.addWidget(label("Hızlı Çeviri", "H1"))
        root.addWidget(label("Bir kelime yaz → sözlük kartı. Cümle/paragraf yapıştır → doğal çeviri. "
                             "Oyun dışı her yerde işe yarar.", "Muted"))
        self.inp = QPlainTextEdit()
        self.inp.setPlaceholderText("Örn: treacherous   ya da   The ancient fortress was abandoned centuries ago.")
        self.inp.setFixedHeight(130)
        root.addWidget(self.inp)
        self.go_btn = button("Çevir  (Ctrl+Enter)", "Primary", self.translate)
        root.addLayout(hbox(self.go_btn, button("Panodan yapıştır", None, self._paste),
                            button("Temizle", "Ghost", lambda: (self.inp.clear(), self.out.setText(""))), None))
        sc = QShortcut(QKeySequence("Ctrl+Return"), self)
        sc.activated.connect(self.translate)
        self.out_card, oc = card((24, 20, 24, 20))
        self.out = label("", wrap=True, rich=True)
        self.out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.out.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        oc.addWidget(self.out)
        oc.addStretch(1)
        root.addWidget(self.out_card, 1)

    def refresh(self):
        self.inp.setFocus()

    def _paste(self):
        self.inp.setPlainText(QApplication.clipboard().text())
        self.translate()

    def translate(self):
        text = self.inp.toPlainText().strip()
        if not text:
            return
        self.go_btn.setEnabled(False)
        self.out.setText(f"<span style='color:{T.DIM}'>çevriliyor…</span>")
        tr = self.app.tr
        if re.fullmatch(r"[A-Za-z][A-Za-z'\-]*", text):
            def fn():
                return ("word", tr.lookup_word(text, "", on_partial=lambda p: self._partial.s.emit(("word", p))))
        else:
            def fn():
                return ("text", tr.translate_text(text, on_partial=lambda p: self._partial.s.emit(("text", p))))
        self._sig = run_bg(fn, self._done)

    def _show_partial(self, payload):
        kind, data = payload
        self.out.setText(self._word_html(data) if kind == "word" else self._text_html(data))

    def _done(self, res):
        self.go_btn.setEnabled(True)
        if isinstance(res, Exception):
            self.out.setText(f"<span style='color:{T.RED}'>{html.escape(str(res))}</span>")
            return
        kind, data = res
        if kind == "word":
            self.out.setText(self._word_html(data))
            self.app.remember(data)
        else:
            self.out.setText(self._text_html(data))

    def _text_html(self, t):
        return f"<div style='font-size:17px; line-height:150%'>{html.escape(t).replace(chr(10), '<br>')}</div>"

    def _word_html(self, d):
        w = html.escape(d.get("word") or self.inp.toPlainText().strip())
        lv = self.app.vocab.level(w)
        c = T.LEVEL_COLORS.get(lv, T.DIM)
        sub = " · ".join(x for x in [d.get("ipa") and "/" + html.escape(d["ipa"].strip("/")) + "/",
                                      html.escape(d.get("pos") or "")] if x)
        out = (f"<div style='font-size:30px; font-weight:800'>{w} "
               f"<span style='font-size:13px; background:{c}; color:{T.BG_DEEP}'>&nbsp;{lv}&nbsp;</span></div>"
               f"<div style='color:{T.DIM}'>{sub}</div>"
               f"<div style='font-size:22px; font-weight:800; color:{T.GOLD}; margin-top:10px'>"
               f"{html.escape(d.get('in_context', ''))}</div>")
        if d.get("meanings"):
            out += f"<div style='margin-top:8px'>Diğer anlamlar: {html.escape(', '.join(d['meanings']))}</div>"
        if d.get("explanation"):
            out += f"<div style='margin-top:8px; color:{T.MUTED}; font-style:italic'>{html.escape(d['explanation'])}</div>"
        return out


# ======================================================================= Ayarlar
SAMPLE_WORDS = ["house", "water", "journey", "ancient", "abandon", "fortress", "beware", "relic", "treacherous",
                "ominous", "wield", "ephemeral", "obsidian", "vanquish"]
LEVEL_DESC = {
    "A1": "Başlangıç — neredeyse her kelime işaretlenir.",
    "A2": "Temel — günlük kelimeler dışındakiler işaretlenir.",
    "B1": "Orta — sık kullanılmayan kelimeler işaretlenir.",
    "B2": "Orta üstü — ileri seviye kelimeler işaretlenir. (önerilen)",
    "C1": "İleri — sadece gerçekten nadir kelimeler işaretlenir.",
    "C2": "Uzman — sadece çok nadir/edebi kelimeler işaretlenir.",
}
KEEP_ALIVE = [("5m", "5 dakika"), ("30m", "30 dakika"), ("2h", "2 saat"), (-1, "Uygulama açık oldukça")]


class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.app, self.cfg = win, win.app, win.app.cfg
        self._sigs = []
        self.anchors: dict[str, QWidget] = {}
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(28, 24, 28, 30)
        self.body.setSpacing(16)
        self.body.addWidget(label("Ayarlar", "H1"))
        self.body.addWidget(label("Değişiklikler anında kaydedilir.", "Muted"))
        self._build_ai()
        self._build_level()
        self._build_ocr()
        self._build_keys()
        self._build_look()
        self._build_general()
        self.body.addStretch(1)
        self.sa = scroll(body)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.sa)

    # ---- yardımcılar
    def set(self, key, value):
        self.cfg[key] = value
        self.cfg.save()
        self.app.on_setting_changed(key)

    def section(self, anchor, icon, title, desc=None):
        f, lay = card((24, 20, 24, 22), 14)
        head = hbox(label(icon), label(title, "H2"), None, spacing=10)
        lay.addLayout(head)
        if desc:
            lay.addWidget(label(desc, "Muted", wrap=True))
        self.body.addWidget(f)
        self.anchors[anchor] = f
        return lay

    def row(self, lay, title, desc, control, stretch_control=False):
        left = vbox(label(title, "H3"), spacing=2)
        if desc:
            left.addWidget(label(desc, "Dim", wrap=True))
        r = QHBoxLayout()
        r.setSpacing(16)
        r.addLayout(left, 1)
        if isinstance(control, QWidget):
            r.addWidget(control, 1 if stretch_control else 0, Qt.AlignVCenter)
        else:
            r.addLayout(control, 1 if stretch_control else 0)
        lay.addLayout(r)
        return r

    def toggle(self, lay, key, title, desc=None):
        sw = ToggleSwitch(bool(self.cfg[key]))
        sw.toggled.connect(lambda on: self.set(key, on))
        self.row(lay, title, desc, sw)
        return sw

    def slider(self, lay, key, title, desc, lo, hi, step, fmt, scale=1):
        s = QSlider(Qt.Horizontal)
        s.setRange(int(lo * scale), int(hi * scale))
        s.setSingleStep(int(step * scale))
        s.setPageStep(int(step * scale))
        s.setValue(int(self.cfg[key] * scale))
        s.setFixedWidth(220)
        val = label(fmt(self.cfg[key]), "H3")
        val.setFixedWidth(70)

        def changed(v):
            x = v / scale if scale != 1 else v
            val.setText(fmt(x))
            self.set(key, x)
        s.valueChanged.connect(changed)
        self.row(lay, title, desc, hbox(s, val))
        return s

    def scroll_to(self, anchor):
        w = self.anchors.get(anchor)
        if w:
            QTimer.singleShot(50, lambda: self.sa.verticalScrollBar().setValue(w.y() - 10))

    # ---- Yapay zekâ
    def _build_ai(self):
        lay = self.section("ai", "🤖", "Yapay Zekâ (Çeviri)",
                           "Yerel yapay zekâ (Ollama) bilgisayarında, ekran kartında çalışır: ücretsiz, internetsiz ve "
                           "kelimenin o cümledeki anlamını bilir.")
        seg = Segmented([("ollama", "Yerel Yapay Zekâ"), ("google", "Google Çeviri")], self.cfg["translator"])
        seg.changed.connect(lambda v: (self.set("translator", v), self.refresh()))
        self.row(lay, "Çeviri motoru", None, seg)

        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(240)
        self.model_combo.activated.connect(self._model_chosen)
        refresh_btn = button("↻", None, self.refresh_models, "Listeyi yenile")
        self.model_status = label("", "Dim", wrap=True)
        self.row(lay, "Kullanılan model", None, hbox(self.model_combo, refresh_btn))
        lay.addWidget(self.model_status)

        lay.addWidget(label("Önerilen modeller", "H3"))
        self.model_rows = {}
        for name, tag, desc, gb in RECOMMENDED_MODELS:
            row = QFrame()
            row.setObjectName("Row")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 10, 14, 10)
            t = label(name)
            t.setStyleSheet("font-weight:800; font-size:14px;")
            chip = label(tag, "Chip")
            info = vbox(hbox(t, chip, None, spacing=8), label(f"{desc}  ·  {gb:g} GB indirme", "Dim", wrap=True),
                        spacing=2)
            rl.addLayout(info, 1)
            bar = QProgressBar()
            bar.setFixedWidth(150)
            bar.setVisible(False)
            btn = button("İndir", "Primary")
            btn.clicked.connect(lambda _=False, n=name: self._pull(n))
            rl.addWidget(bar)
            rl.addWidget(btn)
            lay.addWidget(row)
            self.model_rows[name] = (btn, bar)

        langs = QComboBox()
        names = list(TARGET_LANGS)
        langs.addItems(names)
        cur = next((k for k, v in TARGET_LANGS.items() if v[0] == self.cfg["target_lang"]), "Türkçe")
        langs.setCurrentText(cur)
        langs.currentTextChanged.connect(lambda t: self.set("target_lang", TARGET_LANGS[t][0]))
        self.row(lay, "Hedef dil", "Çevirilerin ve açıklamaların dili.", langs)
        self.toggle(lay, "show_context_translation", "Kartta cümlenin çevirisini de göster",
                    "Kapatırsan kart yaklaşık iki kat hızlı dolar.")
        ka = QComboBox()
        for v, t in KEEP_ALIVE:
            ka.addItem(t, v)
        ka.setCurrentIndex(next((i for i, (v, _) in enumerate(KEEP_ALIVE) if v == self.cfg["ollama_keep_alive"]), 1))
        ka.currentIndexChanged.connect(lambda i: self.set("ollama_keep_alive", KEEP_ALIVE[i][0]))
        self.row(lay, "Modeli ekran kartında tut",
                 "Kullanılmadığında ne kadar süre VRAM'de kalsın. Uzun = ilk çeviri beklemesiz, kısa = oyuna daha "
                 "çok VRAM.", ka)
        self.toggle(lay, "fallback_to_google", "Ollama çalışmazsa Google kullan")
        self.row(lay, "Çeviri önbelleği", "Aynı kelimeler tekrar çevrilmez. Model değiştirdiysen temizleyebilirsin.",
                 button("Temizle", None, lambda: (self.app.vocab.clear_cache(), self.app.toast("Önbellek temizlendi"))))

    def refresh_models(self):
        self.model_status.setText("Ollama kontrol ediliyor…")

        def fn():
            self.app.tr.check_ollama()
            return self.app.tr.installed
        self._sigs.append(run_bg(fn, self._models_loaded))

    def _models_loaded(self, res):
        tr = self.app.tr
        self.model_combo.clear()
        installed = [] if isinstance(res, Exception) else res
        names = [m["name"] for m in installed]
        for m in installed:
            self.model_combo.addItem(f"{m['name']}   ({m['size_gb']:g} GB)", m["name"])
        if tr.model in names:
            self.model_combo.setCurrentIndex(names.index(tr.model))
        if not tr.ollama_running:
            self.model_status.setText("⚠ Ollama çalışmıyor. Kurulu değilse: ollama.com/download — kurduktan sonra ↻")
        elif not names:
            self.model_status.setText("Hiç model yok. Aşağıdan birini indir (önerilen: gemma3:12b).")
        else:
            self.model_status.setText(f"✓ {tr.status}")
        for name, (btn, bar) in self.model_rows.items():
            have = any(n == name or n == name + ":latest" for n in names)
            if bar.isVisible():
                continue
            btn.setText("Kullan" if have else "İndir")
            btn.setObjectName("" if have else "Primary")
            btn.setEnabled(tr.ollama_running and not (have and name == tr.model))
            if have and name == tr.model:
                btn.setText("✓ Kullanılıyor")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.app.bus.state.emit()

    def _model_chosen(self, i):
        name = self.model_combo.itemData(i)
        if name:
            self.set("ollama_model", name)
            self.refresh_models()

    def _pull(self, name):
        if any(m["name"] in (name, name + ":latest") for m in self.app.tr.installed):
            self.set("ollama_model", name)
            self.refresh_models()
            return
        btn, bar = self.model_rows[name]
        btn.setEnabled(False)
        btn.setText("İndiriliyor…")
        bar.setVisible(True)
        bar.setValue(0)
        prog = Sig()
        prog.s.connect(lambda p: bar.setValue(int(p)) if p >= 0 else None)
        self._sigs.append(prog)

        def done(res):
            bar.setVisible(False)
            if isinstance(res, Exception):
                btn.setEnabled(True)
                btn.setText("Tekrar dene")
                self.app.toast(f"İndirme başarısız: {res}")
                return
            self.app.toast(f"✓ {name} indirildi ve seçildi")
            self.set("ollama_model", name)
            self.refresh_models()
        self._sigs.append(run_bg(lambda: self.app.tr.pull_model(name, lambda p, s: prog.s.emit(p)), done))

    # ---- Seviye
    def _build_level(self):
        lay = self.section("level", "🎯", "İngilizce Seviyem",
                           "Tarama modunda hangi kelimelerin işaretleneceğini belirler. Bildiğin kelimeler "
                           f"({key_label(self.cfg['key_mark_known'])} ile işaretlediklerin) zaten hiç işaretlenmez.")
        s = QSlider(Qt.Horizontal)
        s.setRange(0, len(LEVELS) - 1)
        s.setPageStep(1)
        s.setValue(LEVELS.index(self.cfg["level"]) if self.cfg["level"] in LEVELS else 3)
        ticks = QHBoxLayout()
        for lv in LEVELS:
            l = label(lv, "Dim")
            l.setAlignment(Qt.AlignCenter)
            ticks.addWidget(l)
        self.level_desc = label("", "H3")
        self.level_preview = label("", wrap=True, rich=True)
        lay.addWidget(s)
        lay.addLayout(ticks)
        lay.addWidget(self.level_desc)
        lay.addWidget(label("Örnek: renkli olanlar işaretlenir", "Dim"))
        lay.addWidget(self.level_preview)

        def changed(i):
            self.set("level", LEVELS[i])
            self._level_preview()
        s.valueChanged.connect(changed)
        self._level_preview()

    def _level_preview(self):
        lv = self.cfg["level"]
        self.level_desc.setText(f"{lv}  —  {LEVEL_DESC.get(lv, '')}")
        thr = level_threshold(lv)
        parts = []
        for w in SAMPLE_WORDS:
            z = self.app.vocab.word_zipf(w)
            if 0 < z < thr:
                c = T.LEVEL_COLORS[word_level(z)]
                parts.append(f"<span style='background:{c}; color:{T.BG_DEEP}; font-weight:700'>&nbsp;{w}&nbsp;</span>")
            else:
                parts.append(f"<span style='color:{T.DIM}'>{w}</span>")
        self.level_preview.setText("&nbsp;&nbsp; ".join(parts))

    # ---- OCR
    def _build_ocr(self):
        lay = self.section("ocr", "👁", "Ekran Okuma",
                           "Ekrandaki yazıyı okuyan motor. Windows'un kendi motoru çok hızlıdır ve önerilir.")
        seg = Segmented([("windows", "Windows OCR (önerilen)"), ("rapidocr", "RapidOCR (süslü fontlar)")],
                        self.cfg["ocr_engine"])
        seg.changed.connect(lambda v: self.set("ocr_engine", v))
        self.row(lay, "Motor", None, seg)
        self.slider(lay, "inspect_upscale", "Küçük yazı büyütme",
                    "Yazılar küçükse veya yanlış okunuyorsa artır.", 1.0, 3.0, 0.25, lambda v: f"{v:.2f}×", 100)
        self.slider(lay, "scan_interval_ms", "Tarama sıklığı",
                    "Tarama modu ekranı ne sıklıkla okusun. FPS düşerse artır.", 300, 2000, 100,
                    lambda v: f"{int(v)} ms")
        self.toggle(lay, "prefetch", "Zor kelimeleri önceden çevir",
                    "Tarama modunda işaretlenen kelimeler arka planda çevrilir; üstüne gelince kart anında açılır.")

    # ---- Kısayollar
    def _build_keys(self):
        lay = self.section("keys", "⌨", "Kısayollar",
                           "Değiştirmek için tuşa tıkla, sonra klavyede (veya farenin yan tuşlarında) istediğin tuşa "
                           "bas. ESC iptal.")
        self.key_btns = {}
        items = [("key_inspect_hold", "Basılı tut: kelimeye bak", "Basılıyken fareyi kelimeye götür"),
                 ("key_scan_toggle", "Tarama modu aç/kapa", None),
                 ("key_region_select", "Altyazı bölgesi seç", None),
                 ("key_region_toggle", "Altyazı çevirisi aç/kapa", None),
                 ("key_area", "Alan analizi", "Bir alan seç: içindeki metnin tamamı çevrilir ve açıklanır"),
                 ("key_mark_known", "Kart açıkken: Biliyorum", "Kelime bir daha işaretlenmez"),
                 ("key_speak", "Kart açıkken: Sesli oku", None),
                 ("key_hide_card", "Kartı kapat", None),
                 ("key_pause", "Her şeyi duraklat / devam", None)]
        for key, title, desc in items:
            b = KeyCaptureButton(self.cfg[key], self._capture_state)
            b.captured.connect(lambda name, k=key: self.set(k, name))
            self.key_btns[key] = b
            self.row(lay, title, desc, b)

        def reset():
            for k, b in self.key_btns.items():
                self.set(k, DEFAULTS[k])
                b.set_value(DEFAULTS[k])
        lay.addLayout(hbox(None, button("Varsayılanlara dön", "Ghost", reset)))

    def _capture_state(self, on):
        self.app.hotkeys_suspended = on

    # ---- Görünüm
    def _build_look(self):
        lay = self.section("look", "🎨", "Görünüm")
        seg = Segmented([("underline", "Altı çizili"), ("box", "Kutu"), ("glow", "Parlama")],
                        self.cfg["highlight_style"])
        seg.changed.connect(lambda v: self.set("highlight_style", v))
        self.row(lay, "Zor kelime vurgusu", None, seg)
        self.toggle(lay, "highlight_by_level", "Seviyeye göre renklendir",
                    "B2 sarı, C1 turuncu, C2 pembe. Kapalıysa hepsi aşağıdaki renkte.")
        self.color_btn = button("", None, self._pick_color)
        self.color_btn.setFixedSize(70, 32)
        self._paint_color_btn()
        self.row(lay, "Vurgu rengi", None, self.color_btn)
        seg2 = Segmented([("word", "Kelimenin yanında"), ("corner", "Sağ üst köşede")], self.cfg["card_position"])
        seg2.changed.connect(lambda v: self.set("card_position", v))
        self.row(lay, "Kart konumu", None, seg2)
        self.slider(lay, "card_font_size", "Kart yazı boyutu", None, 10, 20, 1, lambda v: f"{int(v)} pt")
        self.slider(lay, "subtitle_font_size", "Altyazı yazı boyutu", None, 12, 32, 1, lambda v: f"{int(v)} pt")
        seg3 = Segmented([("below", "Bölgenin altında"), ("above", "Bölgenin üstünde")],
                         self.cfg["region_box_position"])
        seg3.changed.connect(lambda v: self.set("region_box_position", v))
        self.row(lay, "Altyazı çevirisinin yeri", None, seg3)
        self.toggle(lay, "subtitle_show_original", "Altyazıda orijinal İngilizceyi de göster")
        self.toggle(lay, "region_show_frame", "Altyazı bölgesinin çerçevesini hep göster",
                    "Kapalıyken çerçeve sadece altyazı çevirisini açınca birkaç saniye görünür.")
        self.toggle(lay, "area_show_original", "Alan analizinde orijinal İngilizceyi de göster")
        self.toggle(lay, "area_save_words", "Alan analizindeki zor kelimeleri Kelimelerim'e ekle",
                    "Böylece Tekrar Et bölümünde karşına gelirler.")

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(self.cfg["highlight_color"]), self, "Vurgu rengi")
        if c.isValid():
            self.set("highlight_color", c.name())
            self._paint_color_btn()

    def _paint_color_btn(self):
        self.color_btn.setStyleSheet(f"background:{self.cfg['highlight_color']}; border-radius:8px;")

    # ---- Genel
    def _build_general(self):
        lay = self.section("general", "⚙", "Ses ve Genel")
        self.toggle(lay, "tts_enabled", "Sesli telaffuz",
                    f"Kart açıkken {key_label(self.cfg['key_speak'])} ile kelimeyi dinle.")
        self.toggle(lay, "tts_auto", "Kart açılınca otomatik oku")
        self.toggle(lay, "autostart", "Windows ile birlikte başlat")
        self.toggle(lay, "show_window_on_start", "Açılışta bu pencereyi göster",
                    "Kapalıysa uygulama sessizce sistem tepsisinde başlar.")

    def refresh(self):
        self.refresh_models()
        for k, b in self.key_btns.items():
            b.set_value(self.cfg[k])


# ======================================================================= Hakkında
class AboutPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.app = win.app
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        root.addWidget(label("Hakkında", "H1"))
        c, lay = card((28, 26, 28, 26), 12)
        logo = QLabel()
        logo.setPixmap(T.make_icon_pixmap(84))
        title = label("Oyun Çevirmen")
        title.setStyleSheet("font-size:26px; font-weight:800;")
        lay.addLayout(hbox(logo, vbox(title, label(f"Sürüm {current_version()}", "Muted"), spacing=2), None,
                           spacing=18))
        lay.addWidget(label("Oyun oynarken ekrandaki İngilizce kelimeleri okur, yerel yapay zekâ ile cümleye göre "
                            "çevirir ve baktığın kelimeleri aralıklı tekrar ile kalıcı öğrenmeni sağlar.",
                            "Muted", wrap=True))
        lay.addLayout(hbox(button("⟳  Güncellemeleri kontrol et", "Primary",
                                  lambda: self.app.updater.check(silent=False)),
                           button("GitHub sayfası", None, lambda: webbrowser.open(f"https://github.com/{REPO}")),
                           None))
        lay.addLayout(hbox(button("📁  Ayar klasörü", None, lambda: _open(data_dir())),
                           button("📄  Günlük (log)", None, lambda: _open(os.path.join(data_dir(), "log.txt"))),
                           None))
        root.addWidget(c)
        c2, l2 = card()
        l2.addWidget(label("Nasıl çalışıyor?", "H3"))
        l2.addWidget(label("• Ekran okuma: Windows OCR / RapidOCR — ekran görüntüsünden yazıyı ve kelimelerin yerini "
                           "bulur.<br>• Çeviri: Ollama ile bilgisayarında çalışan yapay zekâ (ya da Google).<br>"
                           "• Kelime zorluğu: wordfreq sıklık verisi + senin 'biliyorum' dediklerin.<br>"
                           "• Oyunun belleğine/dosyalarına dokunmaz; sadece ekran görüntüsü alır.",
                           "Muted", wrap=True, rich=True))
        root.addWidget(c2)
        root.addStretch(1)

    def refresh(self):
        pass


def _open(path):
    if hasattr(os, "startfile") and os.path.exists(path):
        os.startfile(path)


# ======================================================================= Pencere
NAV = [("home", "🏠", "Ana Sayfa"), ("vocab", "📚", "Kelimelerim"), ("review", "🧠", "Tekrar Et"),
       ("quick", "⚡", "Hızlı Çeviri"), ("settings", "⚙", "Ayarlar"), ("about", "ℹ", "Hakkında")]


class MainWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("Central")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle("Oyun Çevirmen")
        self.setWindowIcon(T.app_icon())
        self.resize(1320, 840)
        self.setMinimumSize(1100, 700)
        self._told_tray = False
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QWidget()
        side.setObjectName("Sidebar")
        side.setAttribute(Qt.WA_StyledBackground, True)
        side.setFixedWidth(240)
        s = QVBoxLayout(side)
        s.setContentsMargins(16, 22, 16, 18)
        s.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(T.make_icon_pixmap(40))
        name = label("Oyun Çevirmen")
        name.setStyleSheet("font-size:17px; font-weight:800;")
        s.addLayout(hbox(logo, vbox(name, label("anında öğren", "Dim"), spacing=0), None, spacing=10))
        s.addSpacing(18)
        self.nav = {}
        for key, icon, text in NAV:
            b = QPushButton(f"  {icon}    {text}")
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav[key] = b
            s.addWidget(b)
        s.addStretch(1)
        # alt durum kutusu
        self.status_box = QFrame()
        self.status_box.setObjectName("StatusBox")
        self.status_box.setStyleSheet("QFrame#StatusBox { background: rgba(29,8,20,120); border-radius: 14px; }")
        sb = QVBoxLayout(self.status_box)
        sb.setContentsMargins(14, 12, 14, 12)
        sb.setSpacing(8)
        self.status_lbl = label("", wrap=True)
        self.status_lbl.setStyleSheet("font-size:12px;")
        self.pause_btn = button("⏸  Duraklat", None, self.app.toggle_pause)
        sb.addWidget(self.status_lbl)
        sb.addWidget(self.pause_btn)
        s.addWidget(self.status_box)
        root.addWidget(side)

        self.stack = QStackedWidget()
        self.pages = {"home": HomePage(self), "vocab": VocabPage(self), "review": ReviewPage(self),
                      "quick": QuickPage(self), "settings": SettingsPage(self), "about": AboutPage(self)}
        for p in self.pages.values():
            self.stack.addWidget(p)
        root.addWidget(self.stack, 1)
        self.current = "home"
        self.nav["home"].setChecked(True)

        app.bus.state.connect(self.refresh_status)
        app.bus.history.connect(self.on_history)
        self._timer = QTimer(self, interval=30000, timeout=self.on_history)  # "x dk önce" yazıları için
        self._timer.start()

    def showEvent(self, e):
        super().showEvent(e)
        T.dark_titlebar(self)
        self.refresh_status()
        self.pages[self.current].refresh()

    def go(self, key, arg=None):
        self.current = key
        for k, b in self.nav.items():
            b.setChecked(k == key)
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        if key == "vocab":
            page.refresh(arg)
        else:
            page.refresh()
        if key == "settings" and arg:
            page.scroll_to(arg)
        if not self.isVisible():
            self.show_front()

    def show_front(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def refresh_status(self):
        app = self.app
        tr = app.tr
        if app.paused:
            txt = f"<span style='color:{T.RED}'>●</span> <b>Duraklatıldı</b>"
        elif app.cfg["translator"] == "ollama" and tr.ollama_ok:
            txt = f"<span style='color:{T.GREEN}'>●</span> <b>{tr.model}</b> hazır"
        elif app.cfg["translator"] == "google":
            txt = f"<span style='color:{T.GOLD}'>●</span> Google Çeviri"
        else:
            txt = f"<span style='color:{T.RED}'>●</span> Yapay zekâ kapalı"
        self.status_lbl.setText(txt)
        self.pause_btn.setText("▶  Devam et" if app.paused else "⏸  Duraklat")
        if self.isVisible() and self.current == "home":
            self.pages["home"].refresh()

    def on_history(self):
        if not self.isVisible():
            return
        if self.current == "home":
            self.pages["home"].refresh_stats()
        elif self.current == "vocab":
            self.pages["vocab"].refresh(self.pages["vocab"]._sel_word() or None)

    def closeEvent(self, e):
        e.ignore()
        self.hide()
        if not self._told_tray:
            self._told_tray = True
            self.app.tray.showMessage("Oyun Çevirmen arka planda çalışıyor",
                                      "Kısayollar aktif. Pencereyi açmak için saatin yanındaki Ç simgesine tıkla.",
                                      self.app.icon, 4000)
