"""Çeviri: yerel LLM (Ollama, GPU) veya ücretsiz Google. Sonuçlar SQLite'ta önbelleklenir."""
from __future__ import annotations
import hashlib
import json
import re
import threading

import requests

LANG_CODES = {"turkish": "tr", "türkçe": "tr", "german": "de", "spanish": "es", "french": "fr"}

WORD_SCHEMA = {
    "type": "object",
    "properties": {
        "lemma": {"type": "string"},
        "phrase": {"type": "string"},
        "pos": {"type": "string"},
        "ipa": {"type": "string"},
        "in_context": {"type": "string"},
        "meanings": {"type": "array", "items": {"type": "string"}},
        "explanation": {"type": "string"},
        "context_tr": {"type": "string"},
    },
    "required": ["lemma", "pos", "in_context", "meanings", "explanation", "context_tr"],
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
        self.status = ""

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
        return getattr(self, "_model", None) or self.cfg["ollama_model"]

    def check_ollama(self) -> str:
        """Ollama çalışıyor mu, model yüklü mü? Ayarlardaki model yoksa yüklü olanlardan birini seçer."""
        self._model = None
        try:
            r = self._session().get(self.cfg["ollama_url"] + "/api/tags", timeout=3)
            r.raise_for_status()
            names = [m.get("name", "") for m in r.json().get("models", [])]
        except Exception:
            self.ollama_ok = False
            self.status = "Ollama çalışmıyor — Başlat menüsünden Ollama'yı aç."
            return self.status
        want = self.cfg["ollama_model"]
        match = [n for n in names if n == want or n == want + ":latest" or n.split(":")[0] == want]
        if match:
            self._model = match[0]
            self.ollama_ok = True
            self.status = f"Ollama hazır: {self._model}"
            return self.status
        usable = [n for n in names if not any(x in n.lower() for x in ("embed", "bge", "minilm", "nomic"))]
        if not usable:
            self.ollama_ok = False
            self.status = f"Ollama açık ama hiç model yok. cmd'de çalıştır: ollama pull {want}"
            return self.status
        family = want.split(":")[0]
        usable.sort(key=lambda n: (n.split(":")[0] != family, "gemma" not in n, n))
        self._model = usable[0]
        self.ollama_ok = True
        self.status = f"'{want}' bulunamadı, '{self._model}' kullanılıyor"
        return self.status

    def warmup(self):
        """Modeli GPU'ya önceden yükle (ilk çeviri gecikmesin)."""
        if self.cfg["translator"] != "ollama":
            return
        try:
            self._session().post(self.cfg["ollama_url"] + "/api/generate",
                                 json={"model": self.model, "prompt": "",
                                       "keep_alive": self.cfg["ollama_keep_alive"]}, timeout=120)
        except Exception:
            pass

    def _use_ollama(self) -> bool:
        if self.cfg["translator"] != "ollama":
            return False
        import time
        now = time.time()
        # Kapalıysa 15 sn'de bir tekrar dene (Ollama sonradan açılmış olabilir)
        if self.ollama_ok is None or (not self.ollama_ok and now - getattr(self, "_last_check", 0) > 15):
            self._last_check = now
            self.check_ollama()
        return bool(self.ollama_ok)

    def _ollama_chat(self, system: str, user: str, fmt=None, num_predict=400) -> str:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": self.cfg["ollama_keep_alive"],
            "options": {"temperature": 0.2, "num_predict": num_predict},
        }
        if fmt is not None:
            body["format"] = fmt
        try:
            r = self._session().post(self.cfg["ollama_url"] + "/api/chat", json=body, timeout=60)
            if r.status_code == 400 and isinstance(fmt, dict):  # eski Ollama: şema desteklemez
                body["format"] = "json"
                r = self._session().post(self.cfg["ollama_url"] + "/api/chat", json=body, timeout=60)
            r.raise_for_status()
            return r.json()["message"]["content"]
        except requests.RequestException as e:
            self.ollama_ok = None  # bir sonraki istekte tekrar kontrol et
            raise TranslatorError(f"Ollama hatası: {e}") from e

    def _both_failed(self, google_err: Exception) -> str:
        if self.cfg["translator"] == "ollama":
            ai = self.status or "Ollama kullanılamadı"
            return f"Çeviri yapılamadı.\nYapay zekâ: {ai}\nGoogle: {_short(google_err)}"
        return f"Google çeviri hatası: {_short(google_err)}"

    # ---------------- kelime ----------------
    def lookup_word(self, word: str, context: str) -> dict:
        word = word.strip()
        context = re.sub(r"\s+", " ", context or "").strip()
        engine = "ollama:" + self.model if self._use_ollama() else "google"
        key = f"w|{engine}|{self.target_code}|{word.lower()}|{_h(context)}"
        hit = self.vocab.cache_get(key)
        if hit:
            return hit
        res = None
        if engine != "google":
            try:
                res = self._lookup_ollama(word, context)
            except Exception as e:
                self.status = f"Ollama hatası: {_short(e)}"
                if not self.cfg["fallback_to_google"]:
                    raise
                print("Ollama başarısız, Google'a düşülüyor:", e)
        if res is None:
            res = self._lookup_google(word, context)
        res["word"] = word
        res["context"] = context
        self.vocab.cache_put(key, res)
        return res

    def _lookup_ollama(self, word: str, context: str) -> dict:
        t = self.target
        system = (
            f"You are an English→{t} dictionary inside a video-game overlay, helping a {t} gamer learn English. "
            "The context comes from OCR and may contain small recognition errors; silently correct them. "
            f"All explanations and meanings must be in {t}. Reply with JSON only."
        )
        user = (
            f'Word: "{word}"\nContext: "{context}"\n\n'
            "Return JSON with:\n"
            "- lemma: dictionary base form of the English word\n"
            "- phrase: if the word is part of a phrasal verb or idiom in this context (e.g. 'give up', "
            "'out of reach'), that English phrase; otherwise empty string\n"
            f"- pos: part of speech in {t} (e.g. isim, fiil, sıfat, zarf)\n"
            "- ipa: IPA pronunciation of the lemma\n"
            f"- in_context: the {t} meaning in THIS context, 1-5 words\n"
            f"- meanings: up to 4 other common {t} meanings (short)\n"
            f"- explanation: one short {t} sentence explaining the meaning/nuance here\n"
            f"- context_tr: natural {t} translation of the whole context"
        )
        raw = self._ollama_chat(system, user, fmt=WORD_SCHEMA)
        data = _parse_json(raw)
        if not data or not data.get("in_context"):
            raise TranslatorError("Model geçerli JSON döndürmedi")
        data["meanings"] = [m for m in data.get("meanings", []) if isinstance(m, str) and m.strip()][:4]
        data["source"] = "AI · " + self.model
        return data

    def _lookup_google(self, word: str, context: str) -> dict:
        from deep_translator import GoogleTranslator
        try:
            gt = GoogleTranslator(source="en", target=self.target_code)
            meaning = gt.translate(word) or ""
            ctx_tr = gt.translate(context) if context and context.lower() != word.lower() else ""
        except Exception as e:
            raise TranslatorError(self._both_failed(e)) from e
        return {"lemma": word.lower(), "phrase": "", "pos": "", "ipa": "", "in_context": meaning,
                "meanings": [], "explanation": "", "context_tr": ctx_tr or "", "source": "Google"}

    # ---------------- metin / altyazı ----------------
    def translate_text(self, text: str, previous: list[str] | None = None) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return ""
        engine = "ollama:" + self.model if self._use_ollama() else "google"
        key = f"t|{engine}|{self.target_code}|{_h(text)}"
        hit = self.vocab.cache_get(key)
        if hit:
            return hit
        out = None
        if engine != "google":
            try:
                t = self.target
                system = (f"You translate video game text (dialogue, subtitles, quests, UI) from English into "
                          f"natural, fluent {t}. Text comes from OCR: fix obvious recognition errors, ignore "
                          "stray symbols. Keep character names unchanged. Output ONLY the translation.")
                user = ""
                if previous:
                    user += "Previous lines (for context only, do not translate):\n" + "\n".join(previous[-3:]) + "\n\n"
                user += "Translate:\n" + text
                out = self._ollama_chat(system, user, num_predict=600).strip()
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


def _short(e: Exception) -> str:
    t = str(e)
    if "Max retries" in t or "ConnectionError" in type(e).__name__ or "connect" in t.lower():
        return "bağlantı kurulamadı (internet / güvenlik duvarı?)"
    if "429" in t or "Too Many" in t:
        return "çok fazla istek, biraz bekle"
    return t[:120]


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
