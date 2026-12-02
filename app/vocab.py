"""Kelime veritabanı (SQLite): bildiğin kelimeler, baktığın kelimeler, çeviri önbelleği + kelime zorluğu."""
from __future__ import annotations
import json
import os
import sqlite3
import threading
import time

from wordfreq import zipf_frequency

SCHEMA = """
CREATE TABLE IF NOT EXISTS known (word TEXT PRIMARY KEY, added REAL);
CREATE TABLE IF NOT EXISTS history (
    word TEXT PRIMARY KEY, lemma TEXT, meaning TEXT, context TEXT,
    count INTEGER DEFAULT 0, first REAL, last REAL);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, ts REAL);
"""


def variants(w: str) -> set[str]:
    """Basit kök varyantları: 'abandoned' -> abandon, 'cities' -> city ..."""
    w = w.lower()
    v = {w}
    for suf, rep in (("ies", "y"), ("es", ""), ("s", ""), ("ied", "y"), ("ed", ""), ("ed", "e"),
                     ("ing", ""), ("ing", "e"), ("ly", ""), ("er", ""), ("est", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            v.add(w[: len(w) - len(suf)] + rep)
    if len(w) > 4 and w[-1] == w[-2]:  # stopped -> stopp -> stop
        v.add(w[:-1])
    return v


class Vocab:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.db.commit()
        self.known: set[str] = {r[0] for r in self.db.execute("SELECT word FROM known")}
        self._zipf_cache: dict[str, float] = {}

    # ---- zorluk ----
    def zipf(self, w: str) -> float:
        w = w.lower()
        z = self._zipf_cache.get(w)
        if z is None:
            z = zipf_frequency(w, "en")
            self._zipf_cache[w] = z
        return z

    def is_known(self, w: str) -> bool:
        return any(v in self.known for v in variants(w))

    def is_hard(self, w: str, threshold: float, min_len: int = 3, line_start: bool = False) -> bool:
        if len(w) < min_len or not w.isascii():
            return False
        lw = w.lower()
        z = self.zipf(lw)
        if z <= 0:  # çekimli hâl sözlükte yoksa kökünü dene
            z = max(self.zipf(v) for v in variants(lw))
        else:       # 'paths' nadir ama 'path' yaygın -> kökün sıklığını kullan
            z = max([z] + [self.zipf(v) for v in variants(lw) if v != lw and len(v) >= 4])
        if z <= 0:  # sözlükte yok: büyük ihtimalle OCR hatası veya özel isim
            return False
        if z >= threshold:
            return False
        # Cümle ortasında Büyük Harfle başlayan nadir kelime -> muhtemelen isim (karakter/yer)
        if w[0].isupper() and not w.isupper() and not line_start and z < 2.5:
            return False
        return not self.is_known(lw)

    # ---- bildiklerim ----
    def mark_known(self, *words: str):
        with self._lock:
            for w in words:
                if not w:
                    continue
                w = w.lower().strip()
                self.known.add(w)
                self.db.execute("INSERT OR IGNORE INTO known VALUES (?, ?)", (w, time.time()))
            self.db.commit()

    def unmark_known(self, word: str):
        with self._lock:
            w = word.lower()
            self.known.discard(w)
            self.db.execute("DELETE FROM known WHERE word=?", (w,))
            self.db.commit()

    # ---- geçmiş ----
    def add_history(self, word: str, lemma: str, meaning: str, context: str):
        now = time.time()
        with self._lock:
            self.db.execute(
                """INSERT INTO history(word, lemma, meaning, context, count, first, last)
                   VALUES (?,?,?,?,1,?,?)
                   ON CONFLICT(word) DO UPDATE SET count=count+1, last=excluded.last,
                     meaning=excluded.meaning, context=excluded.context, lemma=excluded.lemma""",
                (word.lower(), lemma, meaning, context, now, now))
            self.db.commit()

    def history(self) -> list[tuple]:
        with self._lock:
            return list(self.db.execute(
                "SELECT word, lemma, meaning, context, count, last FROM history ORDER BY last DESC"))

    def delete_history(self, word: str):
        with self._lock:
            self.db.execute("DELETE FROM history WHERE word=?", (word,))
            self.db.commit()

    # ---- önbellek ----
    def cache_get(self, key: str):
        with self._lock:
            r = self.db.execute("SELECT value FROM cache WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def cache_put(self, key: str, value):
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)",
                            (key, json.dumps(value, ensure_ascii=False), time.time()))
            self.db.commit()
