"""Normal pencereler: Kelime listem ve Ayarlar."""
from __future__ import annotations
import csv
import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem, QPushButton,
                               QFileDialog, QFormLayout, QComboBox, QLineEdit, QDoubleSpinBox, QSpinBox,
                               QCheckBox, QLabel, QDialogButtonBox, QHeaderView, QAbstractItemView)

KEY_CHOICES = ["ALT", "CTRL", "SHIFT", "CAPSLOCK", "MOUSE4", "MOUSE5", "MMB"] + [f"F{i}" for i in range(1, 13)] \
    + ["INSERT", "HOME", "END", "PAGEUP", "PAGEDOWN", "PAUSE", "NUMPAD0", "NUMPAD1", "NUMPAD2", "NUMPAD3"]


class VocabWindow(QDialog):
    def __init__(self, vocab):
        super().__init__()
        self.vocab = vocab
        self.setWindowTitle("Kelime Listem — Oyun Çevirmen")
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        self.info = QLabel()
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Kelime", "Kök", "Anlam", "Kaç kez", "Son", "Bağlam"])
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSortingEnabled(True)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        for text, fn in [("Biliyorum olarak işaretle", self.mark_known), ("Sil", self.delete),
                         ("CSV dışa aktar (Anki/Quizlet)", self.export), ("Yenile", self.refresh)]:
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        rows = self.vocab.history()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for i, (word, lemma, meaning, ctx, count, last) in enumerate(rows):
            vals = [word, lemma or "", meaning or "", count,
                    datetime.datetime.fromtimestamp(last).strftime("%d.%m.%Y %H:%M"), ctx or ""]
            for j, v in enumerate(vals):
                it = QTableWidgetItem()
                it.setData(Qt.DisplayRole, v)
                if self.vocab.is_known(word):
                    it.setForeground(Qt.gray)
                self.table.setItem(i, j, it)
        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()
        self.info.setText(f"{len(rows)} kelime baktın · {len(self.vocab.known)} kelimeyi biliyorsun (gri olanlar)")

    def _selected_words(self):
        return [self.table.item(r.row(), 0).text() for r in self.table.selectionModel().selectedRows()]

    def mark_known(self):
        for w in self._selected_words():
            self.vocab.mark_known(w)
        self.refresh()

    def delete(self):
        for w in self._selected_words():
            self.vocab.delete_history(w)
        self.refresh()

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "CSV kaydet", "kelimelerim.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            for word, lemma, meaning, ctx, count, last in self.vocab.history():
                if not self.vocab.is_known(word):
                    w.writerow([lemma or word, meaning or "", ctx or ""])


class SettingsDialog(QDialog):
    def __init__(self, cfg, status_text: str = ""):
        super().__init__()
        self.cfg = cfg
        self.setWindowTitle("Ayarlar — Oyun Çevirmen")
        lay = QVBoxLayout(self)
        if status_text:
            st = QLabel(status_text); st.setWordWrap(True); lay.addWidget(st)
        form = QFormLayout()
        lay.addLayout(form)
        self.w = {}

        def combo(key, items, label):
            c = QComboBox(); c.addItems(items)
            if str(cfg[key]) not in items:
                c.addItem(str(cfg[key]))
            c.setCurrentText(str(cfg[key])); form.addRow(label, c); self.w[key] = c

        combo("translator", ["ollama", "google"], "Çeviri motoru")
        e = QLineEdit(cfg["ollama_model"]); form.addRow("Ollama modeli", e); self.w["ollama_model"] = e
        cb = QCheckBox("Ollama çalışmazsa Google kullan"); cb.setChecked(cfg["fallback_to_google"])
        form.addRow("", cb); self.w["fallback_to_google"] = cb
        combo("ocr_engine", ["windows", "rapidocr"], "OCR motoru")

        s = QDoubleSpinBox(); s.setRange(1.0, 7.0); s.setSingleStep(0.1); s.setValue(cfg["rarity_threshold"])
        s.setToolTip("Yükselttikçe daha çok kelime işaretlenir. 3.5 = sadece zor kelimeler, 5 = orta seviye kelimeler de")
        form.addRow("Zorluk eşiği (3 az … 5.5 çok kelime)", s); self.w["rarity_threshold"] = s
        i = QSpinBox(); i.setRange(150, 5000); i.setSingleStep(50); i.setValue(cfg["scan_interval_ms"])
        form.addRow("Tarama aralığı (ms)", i); self.w["scan_interval_ms"] = i
        pf = QCheckBox("Zor kelimeleri önceden çevir (hover anında açılır)"); pf.setChecked(cfg["prefetch"])
        form.addRow("", pf); self.w["prefetch"] = pf

        combo("key_inspect_hold", KEY_CHOICES, "Basılı tut: kelimeyi çevir")
        combo("key_scan_toggle", KEY_CHOICES, "Tarama modu aç/kapa")
        combo("key_region_select", KEY_CHOICES, "Bölge seç")
        combo("key_region_toggle", KEY_CHOICES, "Bölge çevirisi aç/kapa")
        combo("key_mark_known", KEY_CHOICES, "Biliyorum")
        combo("key_hide_card", KEY_CHOICES, "Kartı kapat")
        fs = QSpinBox(); fs.setRange(8, 30); fs.setValue(cfg["card_font_size"])
        form.addRow("Yazı boyutu", fs); self.w["card_font_size"] = fs

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def apply(self):
        for k, wd in self.w.items():
            if isinstance(wd, QComboBox):
                self.cfg[k] = wd.currentText()
            elif isinstance(wd, QLineEdit):
                self.cfg[k] = wd.text().strip()
            elif isinstance(wd, QCheckBox):
                self.cfg[k] = wd.isChecked()
            else:
                self.cfg[k] = wd.value()
        self.cfg.save()
