# 🎮 Oyun Çevirmen

Oyun oynarken ekranı okuyup İngilizce kelimeleri **anında Türkçeye çeviren** bir masaüstü uygulaması.
Ekranı okumak (OCR) ve çeviri **tamamen senin bilgisayarında** yapılır. Çeviri ekran kartında çalışan
yerel bir yapay zekâ ile olur. Ücretsizdir ve internet gerektirmez.

## Ne yapıyor?

| Özellik | Nasıl kullanılır |
|---|---|
| **Kelimeye bak** | **ALT** tuşunu basılı tut ve fareyi bir kelimenin üstüne getir. Bir kart açılır: o cümledeki anlamı, diğer anlamları, okunuşu, kısa açıklaması ve cümlenin Türkçesi. |
| **Tarama modu** | **F8** ile açılır. Ekran sürekli taranır ve senin için **zor olabilecek kelimelerin** altı sarıyla çizilir. Fareyle üstüne gelince anlamı açılır. Bu kelimelerin anlamları önceden hazırlandığı için kart anında görünür. |
| **Altyazı / diyalog çevirisi** | **F9** ile ekranda bir bölge seç (altyazı satırı, diyalog kutusu, görev metni). O bölgedeki yazı değiştikçe Türkçesi hemen altında çıkar. **F10** ile açıp kapatılır. |
| **Biliyorum** | Kart açıkken **F3**'e bas. O kelime bir daha işaretlenmez. Uygulama zamanla senin seviyeni öğrenir. |
| **Kartı kapat** | **F4** |
| **Kelime listem** | Saatin yanındaki sarı **Ç** simgesine sağ tıkla → *Kelime listem*. Baktığın bütün kelimeler, kaç kez baktığın ve geçtikleri cümleler burada. Listeyi **CSV olarak dışa aktarıp Anki veya Quizlet'e** yükleyebilirsin. |

Bütün tuşlar ve ayarlar: **Ç simgesi → Ayarlar**.

---

## En kolay yol: hazır exe
**Releases → Son sürüm** sayfasından `OyunCevirmen-windows.zip` dosyasını indir, aç ve `OyunCevirmen\OyunCevirmen.exe`'yi çalıştır.
Kodda her değişiklik olduğunda GitHub bu exe'yi kendisi yeniden oluşturur. Python kurmana gerek yok
(yine de aşağıdaki **Ollama** ve **İngilizce OCR paketi** adımları geçerli).

## Kaynak koddan çalıştırma ve güncelleme
Bir kere indir:
```
git clone https://github.com/tolgaonaral-commits/oyun-cevirmen
```
Sonra klasördeki `install.bat` → `run.bat`. Güncelleme olduğunda sadece **`update.bat`**'a çift tıkla.

## Kurulum (yaklaşık 10 dakika)

### 1) Python 3.12
https://www.python.org/downloads/ adresinden indir. Kurarken **"Add python.exe to PATH"** kutusunu işaretle.

### 2) Uygulamayı kur
Bu klasördeki **`install.bat`** dosyasına çift tıkla. Gerekli her şeyi `.venv` klasörüne kurar.

### 3) Yerel yapay zekâ: Ollama (önerilir)
1. https://ollama.com/download adresinden Ollama'yı kur. Arka planda kendiliğinden çalışır.
2. Bir komut satırı (cmd) aç ve modeli indir:
   ```
   ollama pull gemma3:12b
   ```

**Hangi modeli seçmeli?** i9-12950HX bir dizüstü işlemcisi. Dizüstü RTX 3080 Ti'lerde genellikle **16 GB VRAM** olur.
Bunu Görev Yöneticisi → Performans → GPU → "Ayrılmış GPU belleği" satırından kontrol edebilirsin.
Oyun da VRAM kullandığı için:

| Model | VRAM | Ne zaman? |
|---|---|---|
| `gemma3:12b` (varsayılan) | ~8–9 GB | **Oyunla birlikte en iyi denge.** Türkçesi çok iyi, cevap süresi yaklaşık 0,5–1 saniye. |
| `gemma3:4b` | ~3–4 GB | Ağır oyunlarda VRAM yetmezse. |
| `gemma3:27b` | ~17 GB | En yüksek kalite, ama oyunla birlikte yer kalmayabilir. Hafif oyunlarda veya gerçekten 24 GB varsa. |
| `qwen3:14b`, `qwen3:8b` | 9 / 5 GB | Alternatif. Hangisini daha çok beğenirsen. |

Ollama kütüphanesinde daha yeni bir model çıkarsa (https://ollama.com/library) `ollama pull <ad>` ile indir
ve adını Ayarlar'daki "Ollama modeli" kutusuna yaz. Hepsi bu.

> Ollama kurulu değilse veya kapalıysa uygulama **ücretsiz Google Çeviri'ye** geçer (internet gerekir).

### 4) İngilizce OCR paketi (Türkçe Windows'ta gerekebilir)
Uygulama açılışta *"İngilizce OCR paketi yok"* derse **`install_english_ocr.bat`** dosyasını çalıştır.
Yönetici izni ister. Ya da: Ayarlar → Saat ve dil → Dil → **English (United States)** ekle.

### 5) Başlat
**`run.bat`** → saatin yanında sarı **Ç** simgesi çıkar. Ekranın üstünde "Hazır!" yazısı görünür.

---

## Kendi .exe dosyanı yapmak
`install.bat` çalıştıktan sonra **`build_exe.bat`** dosyasına çift tıkla. Sonuç:
```
dist\OyunCevirmen\OyunCevirmen.exe
```
`dist\OyunCevirmen` klasörünün tamamını istediğin yere taşıyabilir, exe dosyasının masaüstüne kısayolunu oluşturabilirsin.
Windows'la birlikte açılmasını istersen: `Win+R` → `shell:startup` yaz, açılan klasöre exe'nin kısayolunu koy.

---

## Oyunlarda dikkat edilecekler

* **Oyunu "Kenarlıksız pencere" (Borderless Windowed) modunda çalıştır.** "Tam ekran (Exclusive Fullscreen)"
  modunda Windows hiçbir pencerenin oyunun üstünde görünmesine izin vermez. Bu, bütün çeviri uygulamaları için geçerli.
* Uygulama sadece **ekran görüntüsü alır ve tuşları okur**. Oyunun içine girmez, belleğini okumaz.
  Yine de çok sıkı anti-hile sistemi olan rekabetçi oyunlarda (Valorant, FACEIT vb.) kapalı tutmak en güvenlisi.
* Oyun **yönetici olarak** çalışıyorsa ve tuşlar tepki vermiyorsa uygulamayı da yönetici olarak çalıştır.
* ALT tuşu oyunda bir işe yarıyorsa Ayarlar'dan değiştir. Mesela **MOUSE4** (farenin yan tuşu) çok rahattır.
* Tarama modu her 0,7 saniyede ekranı okur. Ekran değişmediyse işlemciyi hiç yormaz.
  FPS düşerse Ayarlar'dan "Tarama aralığı" değerini yükselt.

## Ayarlar hakkında
* **Zorluk eşiği:** Sayı yükseldikçe daha çok kelime işaretlenir. 3.5 seçersen sadece gerçekten zor kelimeler,
  5 seçersen orta seviye kelimeler de işaretlenir. F3 ile "biliyorum" dedikçe işaretlenen kelimeler zaten azalır.
* **OCR motoru:**
  * `windows`: Windows'un kendi motoru. Çok hızlı ve kelime konumlarını tam verir. **Önerilir.**
  * `rapidocr`: Süslü veya çok küçük oyun fontlarında daha iyi okuyabilir. Ekran kartıyla çalıştırmak için:
    `.venv\Scripts\pip uninstall -y onnxruntime` ve ardından `.venv\Scripts\pip install onnxruntime-directml`.
* Ayarların tamamı: `%APPDATA%\OyunCevirmen\settings.json`. Tuşlar, renkler, kart boyutu ve altyazı kutusunun konumu
  buradan değiştirilir. Kelime veritabanın (`vocab.db`) ve hata kaydı (`log.txt`) da aynı klasörde.

## Sorun giderme
* **Hiçbir şey olmuyor:** `run_debug.bat` dosyasını çalıştır. Hatalar siyah pencerede görünür.
  Ayrıca `%APPDATA%\OyunCevirmen\log.txt` dosyasına bak.
* **Kart açılıyor ama "çevriliyor…" yazısında kalıyor:** Ollama çalışıyor mu? cmd'ye `ollama list` yaz.
  İlk çeviri modeli ekran kartına yüklediği için 5–10 saniye sürebilir.
* **Yanlış kelimeyi okuyor veya hiç okumuyor:** Ayarlar'dan OCR motorunu değiştirmeyi dene. Ya da `settings.json`
  dosyasında `inspect_upscale` değerini 2.5–3 yap (küçük yazıları büyüterek okur).
* **Kart yanlış yerde çıkıyor:** Birden fazla monitör varsa oyunu **ana monitörde** çalıştır.

## Dosyalar
```
app/main.py        kontrol: tuşlar, tarama, kuyruklar, sistem tepsisi
app/ocr.py         Windows OCR + RapidOCR, satır ve kelime kutuları
app/translator.py  Ollama (yerel yapay zekâ) + Google yedeği, önbellek
app/vocab.py       kelime zorluğu (wordfreq), bildiklerim, geçmiş (SQLite)
app/overlay.py     oyunun üstündeki şeffaf katman, kart, altyazı kutusu, bölge seçici
app/windows.py     Kelime listem ve Ayarlar pencereleri
```
