"""Kelime veritabanı (SQLite): bildiğin kelimeler, baktığın kelimeler, tekrar kutuları, çeviri önbelleği."""
from __future__ import annotations
import datetime
import json
import sqlite3
import threading
import time

from wordfreq import zipf_frequency

from .config import word_level

SCHEMA = """
CREATE TABLE IF NOT EXISTS known (word TEXT PRIMARY KEY, added REAL);
CREATE TABLE IF NOT EXISTS history (
    word TEXT PRIMARY KEY, lemma TEXT, meaning TEXT, context TEXT,
    count INTEGER DEFAULT 0, first REAL, last REAL);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, lookups INTEGER DEFAULT 0, reviews INTEGER DEFAULT 0);
"""

# Leitner kutuları: kutu -> bir sonraki tekrar (saniye)
BOX_INTERVALS = [10 * 60, 24 * 3600, 3 * 24 * 3600, 7 * 24 * 3600, 16 * 24 * 3600, 35 * 24 * 3600]
MASTERED_BOX = len(BOX_INTERVALS)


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


def _today() -> str:
    return datetime.date.today().isoformat()


class Vocab:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(history)")}
        for col, ddl in (("box", "INTEGER DEFAULT 0"), ("due", "REAL DEFAULT 0")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE history ADD COLUMN {col} {ddl}")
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

    def word_zipf(self, w: str) -> float:
        """Kökü de hesaba katan sıklık: 'paths' nadir ama 'path' yaygın."""
        lw = w.lower()
        z = self.zipf(lw)
        if z <= 0:
            return max(self.zipf(v) for v in variants(lw))
        return max([z] + [self.zipf(v) for v in variants(lw) if v != lw and len(v) >= 4])

    def level(self, w: str) -> str:
        z = self.word_zipf(w)
        return word_level(z) if z > 0 else "?"

    def is_known(self, w: str) -> bool:
        return any(v in self.known for v in variants(w))

    def hard_level(self, w: str, threshold: float, min_len: int = 3, line_start: bool = False) -> str | None:
        """Kelime kullanıcı için zorsa seviyesini ('B2', 'C1'...) döndürür, değilse None."""
        if len(w) < min_len or not w.isascii():
            return None
        z = self.word_zipf(w)
        if z <= 0 or z >= threshold:  # sözlükte yok (OCR hatası / isim) veya yeterince yaygın
            return None
        # Cümle ortasında Büyük Harfle başlayan nadir kelime -> muhtemelen isim (karakter/yer)
        if w[0].isupper() and not w.isupper() and not line_start and z < 2.5:
            return None
        if self.is_known(w):
            return None
        return word_level(z)

    def is_hard(self, w, threshold, min_len=3, line_start=False) -> bool:
        return self.hard_level(w, threshold, min_len, line_start) is not None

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

    def unmark_known(self, *words: str):
        with self._lock:
            for w in words:
                w = w.lower()
                for v in variants(w):
                    self.known.discard(v)
                    self.db.execute("DELETE FROM known WHERE word=?", (v,))
                self.db.execute("UPDATE history SET box=0, due=? WHERE word=?", (time.time(), w))
            self.db.commit()

    # ---- geçmiş ----
    def add_history(self, word: str, lemma: str, meaning: str, context: str) -> int:
        """Kaydeder ve bu kelimeye toplam kaç kez bakıldığını döndürür."""
        now = time.time()
        with self._lock:
            self.db.execute(
                """INSERT INTO history(word, lemma, meaning, context, count, first, last, box, due)
                   VALUES (?,?,?,?,1,?,?,0,?)
                   ON CONFLICT(word) DO UPDATE SET count=count+1, last=excluded.last,
                     meaning=excluded.meaning, context=excluded.context, lemma=excluded.lemma""",
                (word.lower(), lemma, meaning, context, now, now, now + BOX_INTERVALS[0]))
            self.db.execute("""INSERT INTO daily(day, lookups) VALUES (?, 1)
                               ON CONFLICT(day) DO UPDATE SET lookups=lookups+1""", (_today(),))
            self.db.commit()
            r = self.db.execute("SELECT count FROM history WHERE word=?", (word.lower(),)).fetchone()
        return r[0] if r else 1

    def lookup_count(self, word: str) -> int:
        with self._lock:
            r = self.db.execute("SELECT count FROM history WHERE word=?", (word.lower(),)).fetchone()
        return r[0] if r else 0

    def history(self, search: str = "", limit: int | None = None) -> list[dict]:
        q = "SELECT word, lemma, meaning, context, count, first, last, box, due FROM history"
        args: list = []
        if search:
            q += " WHERE word LIKE ? OR meaning LIKE ? OR lemma LIKE ?"
            args = [f"%{search}%"] * 3
        q += " ORDER BY last DESC"
        if limit:
            q += f" LIMIT {int(limit)}"
        with self._lock:
            rows = list(self.db.execute(q, args))
        keys = ("word", "lemma", "meaning", "context", "count", "first", "last", "box", "due")
        return [dict(zip(keys, r)) for r in rows]

    def delete_history(self, *words: str):
        with self._lock:
            for w in words:
                self.db.execute("DELETE FROM history WHERE word=?", (w.lower(),))
            self.db.commit()

    # ---- tekrar (Leitner) ----
    def due_words(self, limit: int = 50) -> list[dict]:
        now = time.time()
        return [h for h in self.history() if not self.is_known(h["word"]) and (h["due"] or 0) <= now][:limit]

    def review(self, word: str, grade: str):
        """grade: 'again' (bilemedim), 'hard' (zor), 'good' (bildim)."""
        w = word.lower()
        now = time.time()
        with self._lock:
            r = self.db.execute("SELECT box FROM history WHERE word=?", (w,)).fetchone()
            box = (r[0] or 0) if r else 0
            if grade == "again":
                box, due = 0, now + 60
            elif grade == "hard":
                due = now + max(BOX_INTERVALS[min(box, MASTERED_BOX - 1)] / 2, 5 * 60)
            else:
                box += 1
                due = now + BOX_INTERVALS[min(box, MASTERED_BOX - 1)]
            self.db.execute("UPDATE history SET box=?, due=? WHERE word=?", (box, due, w))
            self.db.execute("""INSERT INTO daily(day, reviews) VALUES (?, 1)
                               ON CONFLICT(day) DO UPDATE SET reviews=reviews+1""", (_today(),))
            self.db.commit()
        if box >= MASTERED_BOX:
            self.mark_known(w)
        return box

    # ---- istatistik ----
    def stats(self) -> dict:
        now = time.time()
        midnight = datetime.datetime.combine(datetime.date.today(), datetime.time()).timestamp()
        with self._lock:
            total = self.db.execute("SELECT COUNT(*), COALESCE(SUM(count),0) FROM history").fetchone()
            today = self.db.execute("SELECT COUNT(*) FROM history WHERE last >= ?", (midnight,)).fetchone()[0]
            new_today = self.db.execute("SELECT COUNT(*) FROM history WHERE first >= ?", (midnight,)).fetchone()[0]
            d = self.db.execute("SELECT lookups, reviews FROM daily WHERE day=?", (_today(),)).fetchone()
            days = [r[0] for r in self.db.execute("SELECT day FROM daily ORDER BY day DESC LIMIT 400")]
            words = [r[0] for r in self.db.execute("SELECT word FROM history WHERE due <= ?", (now,))]
        due = sum(1 for w in words if not self.is_known(w))
        streak, day = 0, datetime.date.today()
        dayset = set(days)
        while day.isoformat() in dayset:
            streak += 1
            day -= datetime.timedelta(days=1)
        return {"words": total[0], "lookups": total[1], "today": today, "new_today": new_today,
                "known": len(self.known), "due": due, "streak": streak,
                "lookups_today": d[0] if d else 0, "reviews_today": d[1] if d else 0}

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

    def clear_cache(self):
        with self._lock:
            self.db.execute("DELETE FROM cache")
            self.db.commit()
