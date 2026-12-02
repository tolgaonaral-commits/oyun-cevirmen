"""Çeviri: yerel LLM (Ollama, GPU) veya ücretsiz Google. Sonuçlar SQLite'ta önbelleklenir.

Hız için:
  * Cevap akış (stream) hâlinde gelir; kartta anlam, model yazdıkça görünür.
  * JSON şemasında 'in_context' ilk alandır -> en önemli bilgi ilk ~100 ms'de gelir.
  * Aynı kelime+bağlam bir kez çevrilir (SQLite önbellek); farklı bağlamda bile önceki anlam anında gösterilir.
"""
from __future__ import annotations
import hashlib
import json
import re
import threading
import time

import requests

# Görünen ad -> (LLM'e söylenen ad, Google kodu)
TARGET_LANGS = {
    "Türkçe": ("Turkish", "tr"),
    "Azərbaycanca": ("Azerbaijani", "az"),
    "Deutsch": ("German", "de"),
    "Español": ("Spanish", "es"),
    "Français": ("French", "fr"),
    "Русский": ("Russian", "ru"),
    "العربية": ("Arabic", "ar"),
}
LANG_CODES = {v[0].lower(): v[1] for v in TARGET_LANGS.values()}

# Önerilen modeller: (ad, etiket, açıklama, yaklaşık boyut GB)
RECOMMENDED_MODELS = [
    ("gemma3:4b", "Hızlı", "Çok hızlı, az VRAM (~4 GB). Ağır oyunlarda ideal.", 3.3),
    ("gemma3:12b", "Dengeli", "Türkçesi çok iyi, oyunla birlikte rahat çalışır (~9 GB).", 8.1),
    ("qwen3:14b", "Alternatif", "Güçlü çok dilli model (~10 GB).", 9.3),
    ("gemma3:27b", "En kaliteli", "En iyi anlam/açıklama; ~17 GB VRAM ister.", 17.0),
]


def word_schema(with_context: bool) -> dict:
    props = {
        "in_context": {"type": "string"},
        "lemma": {"type": "string"},
        "pos": {"type": "string"},
        "meanings": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "ipa": {"type": "string"},
        "phrase": {"type": "string"},
        "explanation": {"type": "string"},
    }
    if with_context:
        props["context_tr"] = {"type": "string"}
    return {"type": "object", "properties": props, "required": list(props)}


AREA_SCHEMA = {
    "type": "object",
    "properties": {
        "translation": {"type": "string"},
        "words": {"type": "array", "maxItems": 8, "items": {
            "type": "object",
            "properties": {"en": {"type": "string"}, "tr": {"type": "string"}, "note": {"type": "string"}},
            "required": ["en", "tr", "note"]}},
        "notes": {"type": "string"},
    },
    "required": ["translation", "words", "notes"],
}


def _h(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


class TranslatorError(Exception):
    pass


class Translator:
    def __init__(self, cfg, vocab):
        self.cfg = cfg
        self.vocab = vocab
        self._http = threading.local()
        self.ollama_ok: bool | None = None
        self.ollama_running = False
        self.installed: list[dict] = []
        self.status = ""
        self._model = None
        self._last_check = 0.0

    # ---------------- genel ----------------
    def _session(self) -> requests.Session:
        if not hasattr(self._http, "s"):
            s = requests.Session()
            s.trust_env = False  # yerel Ollama'ya proxy üzerinden gitme
            self._http.s = s
        return self._http.s

    @property
    def target(self) -> str:
        return self.cfg["target_lang"]

    @property
    def target_code(self) -> str:
        return LANG_CODES.get(self.target.lower(), "tr")

    @property
    def model(self) -> str:
        return self._model or self.cfg["ollama_model"]

    @property
    def engine_name(self) -> str:
        return ("ollama:" + self.model) if self._use_ollama() else "google"

    def list_models(self) -> list[dict]:
        """Ollama'da yüklü modeller: [{'name':..., 'size_gb':...}]. Ollama kapalıysa RuntimeError."""
        r = self._session().get(self.cfg["ollama_url"] + "/api/tags", timeout=3)
        r.raise_for_status()
        out = []
        for m in r.json().get("models", []):
            n = m.get("name", "")
            if any(x in n.lower() for x in ("embed", "bge", "minilm", "nomic")):
                continue
            out.append({"name": n, "size_gb": round(m.get("size", 0) / 1e9, 1)})
        return out

    def check_ollama(self) -> str:
        """Ollama çalışıyor mu, model yüklü mü? Ayarlardaki model yoksa yüklü olanlardan birini seçer."""
        self._model = None
        self._last_check = time.time()
        try:
            self.installed = self.list_models()
            self.ollama_running = True
        except Exception:
            self.installed = []
            self.ollama_running = False
            self.ollama_ok = False
            self.status = "Ollama çalışmıyor"
            return self.status
        names = [m["name"] for m in self.installed]
        want = self.cfg["ollama_model"]
        match = [n for n in names if n == want or n == want + ":latest" or n.split(":")[0] == want]
        if match:
            self._model = match[0]
            self.ollama_ok = True
            self.status = f"Hazır · {self._model}"
            return self.status
        if not names:
            self.ollama_ok = False
            self.status = "Ollama açık ama model yok"
            return self.status
        family = want.split(":")[0]
        names.sort(key=lambda n: (n.split(":")[0] != family, "gemma" not in n, n))
        self._model = names[0]
        self.ollama_ok = True
        self.status = f"Hazır · {self._model} ('{want}' yok)"
        return self.status

    def warmup(self):
        """Modeli GPU'ya önceden yükle (ilk çeviri gecikmesin)."""
        if self.cfg["translator"] != "ollama" or not self.ollama_ok:
            return
        try:
            self._session().post(self.cfg["ollama_url"] + "/api/generate",
                                 json={"model": self.model, "prompt": "", "keep_alive": self.cfg["ollama_keep_alive"],
                                       "options": {"num_ctx": self.cfg["num_ctx"]}}, timeout=180)
        except Exception:
            pass

    def pull_model(self, name: str, progress=None):
        """Modeli Ollama'ya indir. progress(yüzde: float, durum: str) çağrılır."""
        with self._session().post(self.cfg["ollama_url"] + "/api/pull", json={"model": name, "stream": True},
                                  stream=True, timeout=(5, 600)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise TranslatorError(d["error"])
                total, done = d.get("total") or 0, d.get("completed") or 0
                if progress:
                    progress(100.0 * done / total if total else -1, d.get("status", ""))
        self.ollama_ok = None

    def _use_ollama(self) -> bool:
        if self.cfg["translator"] != "ollama":
            return False
        # Kapalıysa 15 sn'de bir tekrar dene (Ollama sonradan açılmış olabilir)
        if self.ollama_ok is None or (not self.ollama_ok and time.time() - self._last_check > 15):
            self.check_ollama()
        return bool(self.ollama_ok)

    def _ollama_chat(self, system: str, user: str, fmt=None, num_predict=400, on_text=None, num_ctx=None) -> str:
        """Ollama sohbet isteği. on_text verilirse cevap akış hâlinde gelir ve biriken metinle çağrılır."""
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": on_text is not None,
            "keep_alive": self.cfg["ollama_keep_alive"],
            "options": {"temperature": 0.2, "num_predict": num_predict,
                        "num_ctx": num_ctx or self.cfg["num_ctx"]},
        }
        if fmt is not None:
            body["format"] = fmt
        url = self.cfg["ollama_url"] + "/api/chat"
        try:
            r = self._session().post(url, json=body, timeout=(3, 90), stream=on_text is not None)
            if r.status_code == 400 and isinstance(fmt, dict):  # eski Ollama: şema desteklemez
                r.close()
                body["format"] = "json"
                r = self._session().post(url, json=body, timeout=(3, 90), stream=on_text is not None)
            r.raise_for_status()
            if on_text is None:
                return r.json()["message"]["content"]
            acc, last = "", 0.0
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                acc += d.get("message", {}).get("content", "")
                now = time.time()
                if now - last > 0.05 or d.get("done"):
                    last = now
                    try:
                        on_text(acc)
                    except Exception:
                        pass
                if d.get("done"):
                    break
            r.close()
            return acc
        except requests.RequestException as e:
            self.ollama_ok = None  # bir sonraki istekte tekrar kontrol et
            raise TranslatorError(f"Ollama hatası: {e}") from e

    def _both_failed(self, google_err: Exception) -> str:
        if self.cfg["translator"] == "ollama":
            ai = self.status or "Ollama kullanılamadı"
            return f"Çeviri yapılamadı.\nYapay zekâ: {ai}\nGoogle: {_short(google_err)}"
        return f"Google çeviri hatası: {_short(google_err)}"

    # ---------------- kelime ----------------
    def _key(self, engine, word, context):
        ctx = "1" if self.cfg["show_context_translation"] else "0"
        return f"w|{engine}|{self.target_code}|{ctx}|{word.lower()}|{_h(context)}"

    def cached_word(self, word: str, context: str) -> dict | None:
        """Ağ isteği yapmadan önbellekte varsa döndür."""
        return self.vocab.cache_get(self._key(self.engine_name, word, context))

    def peek_word(self, word: str) -> dict | None:
        """Bu kelimenin (başka bir bağlamdaki) en son çevirisi — beklerken anında göstermek için."""
        return self.vocab.cache_get(f"wl|{self.target_code}|{word.lower()}")

    def lookup_word(self, word: str, context: str, on_partial=None) -> dict:
        word = word.strip()
        context = re.sub(r"\s+", " ", context or "").strip()
        engine = self.engine_name
        key = self._key(engine, word, context)
        hit = self.vocab.cache_get(key)
        if hit:
            return hit
        res = None
        t0 = time.time()
        if engine != "google":
            try:
                res = self._lookup_ollama(word, context, on_partial)
            except Exception as e:
                self.status = f"Ollama hatası: {_short(e)}"
                if not self.cfg["fallback_to_google"]:
                    raise
                print("Ollama başarısız, Google'a düşülüyor:", e)
        if res is None:
            res = self._lookup_google(word, context)
        res["word"] = word
        res["context"] = context
        res["ms"] = int((time.time() - t0) * 1000)
        self.vocab.cache_put(key, res)
        self.vocab.cache_put(f"wl|{self.target_code}|{word.lower()}", res)
        return res

    def _lookup_ollama(self, word: str, context: str, on_partial=None) -> dict:
        t = self.target
        with_ctx = bool(self.cfg["show_context_translation"]) and context and context.lower() != word.lower()
        system = (
            f"You are an English→{t} dictionary inside a video-game overlay, helping a {t} gamer learn English. "
            "The context comes from OCR and may contain small recognition errors; silently correct them. "
            f"All meanings and explanations must be in {t}. Be concise. Reply with JSON only."
        )
        user = (
            f'Word: "{word}"\nContext: "{context}"\n\n'
            "JSON fields:\n"
            f"- in_context: the {t} meaning in THIS context (1-5 words)\n"
            "- lemma: English dictionary base form\n"
            f"- pos: part of speech, in {t}\n"
            f"- meanings: up to 3 other common {t} meanings (short)\n"
            "- ipa: IPA pronunciation of the lemma\n"
            "- phrase: the English phrasal verb/idiom this word belongs to here (e.g. 'give up'), else empty\n"
            f"- explanation: one short {t} sentence on the meaning/nuance here"
            + (f"\n- context_tr: natural {t} translation of the whole context" if with_ctx else "")
        )
        def cb(acc):
            part = partial_json(acc)
            if part.get("in_context"):
                on_partial(part)
        raw = self._ollama_chat(system, user, fmt=word_schema(with_ctx), num_predict=350 if with_ctx else 200,
                                on_text=cb if on_partial else None)
        data = _parse_json(raw) or partial_json(raw)
        if not data or not data.get("in_context"):
            raise TranslatorError("Model geçerli cevap vermedi")
        data["meanings"] = [m for m in data.get("meanings", []) if isinstance(m, str) and m.strip()
                            and m.strip().lower() != data["in_context"].strip().lower()][:4]
        data["source"] = self.model
        return data

    def _lookup_google(self, word: str, context: str) -> dict:
        from deep_translator import GoogleTranslator
        try:
            gt = GoogleTranslator(source="en", target=self.target_code)
            meaning = gt.translate(word) or ""
            ctx_tr = ""
            if self.cfg["show_context_translation"] and context and context.lower() != word.lower():
                ctx_tr = gt.translate(context) or ""
        except Exception as e:
            raise TranslatorError(self._both_failed(e)) from e
        return {"lemma": word.lower(), "phrase": "", "pos": "", "ipa": "", "in_context": meaning,
                "meanings": [], "explanation": "", "context_tr": ctx_tr, "source": "Google"}

    # ---------------- metin / altyazı ----------------
    def translate_text(self, text: str, previous: list[str] | None = None, on_partial=None) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return ""
        engine = self.engine_name
        key = f"t|{engine}|{self.target_code}|{_h(text)}"
        hit = self.vocab.cache_get(key)
        if hit:
            return hit
        out = None
        if engine != "google":
            try:
                t = self.target
                system = (f"You translate video game text (dialogue, subtitles, quests, UI) from English into "
                          f"natural, fluent {t}. Text may come from OCR: fix obvious recognition errors, ignore "
                          "stray symbols. Keep character and place names unchanged. Output ONLY the translation.")
                user = ""
                if previous:
                    user += "Previous lines (context only, do not translate):\n" + "\n".join(previous[-3:]) + "\n\n"
                user += "Translate:\n" + text
                cb = (lambda acc: on_partial(acc.strip())) if on_partial else None
                out = self._ollama_chat(system, user, num_predict=800, on_text=cb).strip()
            except Exception as e:
                self.status = f"Ollama hatası: {_short(e)}"
                if not self.cfg["fallback_to_google"]:
                    raise
                print("Ollama başarısız, Google'a düşülüyor:", e)
        if out is None:
            from deep_translator import GoogleTranslator
            try:
                out = GoogleTranslator(source="en", target=self.target_code).translate(text[:4900]) or ""
            except Exception as e:
                raise TranslatorError(self._both_failed(e)) from e
        self.vocab.cache_put(key, out)
        return out

    # ---------------- alan analizi ----------------
    def analyze_text(self, text: str, hard_words=(), level: str = "B2", on_partial=None) -> dict:
        """Seçilen alandaki metnin tamamı: çeviri + öğrenilecek kelime/kalıplar + incelikler.
        {'translation', 'words': [{'en','tr','note'}], 'notes', 'source', 'ms', 'text'} döner."""
        text = text.strip()
        if not text:
            raise TranslatorError("Bu alanda okunabilen bir yazı bulunamadı.")
        hard_words = list(hard_words)
        engine = self.engine_name
        key = f"a|{engine}|{self.target_code}|{level}|{_h(text)}"
        hit = self.vocab.cache_get(key)
        if hit:
            return {**hit, "ms": 0}
        res = None
        t0 = time.time()
        if engine != "google":
            try:
                res = self._analyze_ollama(text, hard_words, level, on_partial)
            except Exception as e:
                self.status = f"Ollama hatası: {_short(e)}"
                if not self.cfg["fallback_to_google"]:
                    raise
                print("Ollama başarısız, Google'a düşülüyor:", e)
        if res is None:
            res = self._analyze_google(text, hard_words)
        res["text"] = text
        res["ms"] = int((time.time() - t0) * 1000)
        self.vocab.cache_put(key, res)
        return res

    def _analyze_ollama(self, text: str, hard_words: list, level: str, on_partial=None) -> dict:
        t = self.target
        system = (
            f"You are a translator and English tutor inside a video-game overlay. The player is a {t} speaker "
            f"learning English (level {level}). The text was read from a screen area with OCR (dialogue, quest log, "
            "item description, menu, letter...). Silently fix obvious OCR errors and ignore stray symbols or UI "
            "noise. Keep names of characters, places and items unchanged. "
            f"Write everything meant for the player in {t}. Reply with JSON only."
        )
        hints = ", ".join(hard_words[:12])
        user = (
            f'Text:\n"""\n{text}\n"""\n\n'
            + (f"Words the player probably doesn't know: {hints}\n\n" if hints else "")
            + "JSON fields:\n"
            f"- translation: natural, fluent {t} translation of the whole text "
            "(keep line breaks between separate items/paragraphs)\n"
            "- words: up to 8 of the most useful things to learn from this text. Prioritize the words listed above, "
            "idioms, phrasal verbs and slang; skip names and very easy words. Each item:\n"
            "    en: dictionary form of the word or phrase (e.g. 'give up', 'reckon')\n"
            f"    tr: its {t} meaning in THIS text (1-4 words)\n"
            f"    note: a very short {t} note on nuance or usage, or empty\n"
            f"- notes: 1-2 short {t} sentences about anything tricky (slang, wordplay, cultural reference, tone, "
            "archaic language); empty if nothing"
        )
        n = len(text)
        num_predict = min(3000, 500 + int(n * 0.9))
        need = 500 + n // 3 + num_predict
        num_ctx = None
        if need > self.cfg["num_ctx"]:  # uzun metin: bu istek için bağlamı büyüt
            num_ctx = 4096 if need <= 4096 else 8192

        def cb(acc):
            part = partial_area(acc)
            if part.get("translation") or part.get("words"):
                on_partial(part)
        raw = self._ollama_chat(system, user, fmt=AREA_SCHEMA, num_predict=num_predict,
                                on_text=cb if on_partial else None, num_ctx=num_ctx)
        data = _parse_json(raw) or partial_area(raw)
        if not data or not str(data.get("translation", "")).strip():
            raise TranslatorError("Model geçerli cevap vermedi")
        words = []
        for w in data.get("words") or []:
            if isinstance(w, dict) and str(w.get("en", "")).strip() and str(w.get("tr", "")).strip():
                words.append({"en": str(w["en"]).strip(), "tr": str(w["tr"]).strip(),
                              "note": str(w.get("note") or "").strip()})
        return {"translation": str(data["translation"]).strip(), "words": words[:8],
                "notes": str(data.get("notes") or "").strip(), "source": self.model}

    def _analyze_google(self, text: str, hard_words: list) -> dict:
        from deep_translator import GoogleTranslator
        try:
            gt = GoogleTranslator(source="en", target=self.target_code)
            out = gt.translate(text[:4900]) or ""
        except Exception as e:
            raise TranslatorError(self._both_failed(e)) from e
        words = []
        for w in hard_words[:6]:
            try:
                m = gt.translate(w) or ""
            except Exception:
                continue
            if m and m.strip().lower() != w.lower():
                words.append({"en": w, "tr": m.strip(), "note": ""})
        return {"translation": out.strip(), "words": words, "notes": "", "source": "Google"}


def partial_area(s: str) -> dict:
    """Alan analizinin yarım gelmiş JSON'undan hazır kısımları çıkar (akış sırasında paneli doldurmak için)."""
    out: dict = {}
    for f in ("translation", "notes"):
        m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)(")?' % f, s)
        if m:
            out[f] = _unescape(m.group(1)) + ("" if m.group(2) else "…")
    m = re.search(r'"words"\s*:\s*\[', s)
    if m:
        words = []
        for om in re.finditer(r"\{[^{}]*\}", s[m.end():]):
            try:
                d = json.loads(om.group())
            except Exception:
                continue
            if isinstance(d, dict) and d.get("en") and d.get("tr"):
                words.append({"en": str(d["en"]), "tr": str(d["tr"]), "note": str(d.get("note") or "")})
        out["words"] = words
    return out


def _short(e: Exception) -> str:
    t = str(e)
    if "Max retries" in t or "ConnectionError" in type(e).__name__ or "connect" in t.lower():
        return "bağlantı kurulamadı (internet / güvenlik duvarı?)"
    if "429" in t or "Too Many" in t:
        return "çok fazla istek, biraz bekle"
    return t[:120]


_STR = r'"((?:[^"\\]|\\.)*)"'


def _unescape(s: str) -> str:
    try:
        return json.loads('"' + s + '"')
    except Exception:
        return s.replace('\\"', '"')


def partial_json(s: str) -> dict:
    """Yarım gelmiş JSON'dan tamamlanmış alanları çıkar (akış sırasında kartı güncellemek için)."""
    out: dict = {}
    for m in re.finditer(r'"(\w+)"\s*:\s*' + _STR, s):
        out[m.group(1)] = _unescape(m.group(2))
    m = re.search(r'"meanings"\s*:\s*\[(.*?)(\]|$)', s, re.S)
    if m:
        out["meanings"] = [_unescape(x) for x in re.findall(_STR, m.group(1))]
    # henüz kapanmamış son metin alanını da (yazılırken) göster
    m = re.search(r'"(in_context|explanation|context_tr)"\s*:\s*"((?:[^"\\]|\\.)*)$', s)
    if m:
        out[m.group(1)] = _unescape(m.group(2)) + "…"
    return out


def _parse_json(raw: str):
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                return None
    return None
