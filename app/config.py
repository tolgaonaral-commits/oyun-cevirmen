"""Ayarlar: settings.json dosyasından okunur/yazılır."""
import json
import os
import sys
import copy

APP_NAME = "OyunCevirmen"


def data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


DEFAULTS = {
    # --- Tuşlar (F1-F12, ALT, CTRL, SHIFT, CAPSLOCK, MOUSE4, MOUSE5, MMB, harf/rakam) ---
    "key_inspect_hold": "ALT",      # basılı tut: imlecin altındaki kelimeyi çevir
    "key_scan_toggle": "F8",        # tarama modunu aç/kapa (zor kelimeleri işaretle)
    "key_region_select": "F9",      # altyazı/diyalog bölgesi seç
    "key_region_toggle": "F10",     # seçili bölgeyi canlı çevirmeyi aç/kapa
    "key_mark_known": "F3",         # açık karttaki kelimeyi "biliyorum" yap
    "key_hide_card": "F4",          # kartı kapat
    "key_speak": "F5",              # açık karttaki kelimeyi sesli oku
    "key_pause": "F7",              # her şeyi duraklat / devam
    "key_area": "F6",               # bir alan seç, içindeki metni komple çevir ve analiz et

    # --- OCR ---
    "ocr_engine": "windows",        # "windows" (hızlı, kurulum yok) veya "rapidocr" (GPU/DirectML)
    "ocr_language": "en-US",
    "inspect_box_w": 1000,          # imleç çevresinde taranan alan (fiziksel piksel)
    "inspect_box_h": 260,
    "inspect_upscale": 2.0,         # küçük oyun yazıları için büyütme
    "scan_upscale": 1.0,

    # --- Tarama modu ---
    "scan_interval_ms": 700,
    "level": "B2",                  # İngilizce seviyem: bunun üstündeki kelimeler işaretlenir (A1..C2)
    "min_word_len": 3,
    "hover_dwell_ms": 200,
    "prefetch": True,               # zor kelimelerin anlamını önceden hazırla (hover anında açılır)
    "highlight_color": "#ffb547",
    "highlight_style": "underline", # underline / box / glow
    "highlight_by_level": True,     # zor kelimeleri seviyeye göre renklendir

    # --- Bölge (altyazı) modu ---
    "region": None,                 # [x, y, w, h] fiziksel piksel
    "region_interval_ms": 500,
    "region_box_position": "below", # "below" / "above"
    "subtitle_font_size": 17,
    "subtitle_show_original": False,
    "region_show_frame": False,     # False: çerçeve sadece altyazı modu açılınca birkaç saniye görünür

    # --- Alan analizi ---
    "area_show_original": False,    # panelde okunan İngilizce metni de göster
    "area_save_words": True,        # analizdeki zor kelimeleri Kelimelerim'e (tekrar listesine) ekle

    # --- Çeviri ---
    "translator": "ollama",         # "ollama" (yerel LLM, en iyi) veya "google" (ücretsiz, internet)
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "gemma3:12b",
    "ollama_keep_alive": "30m",
    "fallback_to_google": True,     # Ollama çalışmıyorsa Google'a düş
    "target_lang": "Turkish",
    "show_context_translation": True,  # kartta cümlenin çevirisi de olsun (kapatınca daha hızlı)
    "num_ctx": 2048,

    # --- Görünüm ---
    "card_font_size": 13,
    "card_width": 380,
    "card_opacity": 0.93,
    "card_autohide_ms": 8000,
    "card_position": "word",        # word (kelimenin yanında) / corner (sağ üst köşe)

    # --- Ses ---
    "tts_enabled": True,
    "tts_auto": False,              # kart açılınca kelimeyi otomatik oku

    # --- Genel ---
    "show_window_on_start": True,
    "autostart": False,
}

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
# Zipf sıklığı eşikleri: kelime bu değerin üstündeyse o seviyede bilinir sayılır
LEVEL_ZIPF = {"A1": 5.6, "A2": 5.1, "B1": 4.6, "B2": 4.1, "C1": 3.6, "C2": 3.0}


def word_level(zipf: float) -> str:
    for lv in LEVELS:
        if zipf >= LEVEL_ZIPF[lv]:
            return lv
    return "C2"


def level_threshold(level: str) -> float:
    return LEVEL_ZIPF.get(level, 4.1)


class Config:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "settings.json")
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    user = json.load(f)
                self.data.update({k: v for k, v in user.items() if k in DEFAULTS})
            except Exception as e:  # bozuk dosya -> varsayılanlar
                print("settings.json okunamadı:", e, file=sys.stderr)
        self.save()

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v
