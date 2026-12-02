# 🎮 Oyun Çevirmen

Oyun oynarken ekranı okuyup İngilizce kelimeleri **anında Türkçeye çeviren** bir masaüstü uygulaması.
Ekranı okumak (OCR) ve çeviri **tamamen senin bilgisayarında** yapılır. Çeviri ekran kartında çalışan
yerel bir yapay zekâ ile olur. Ücretsizdir ve internet gerektirmez.

## Ne yapıyor?

### Oyunun içinde
| Özellik | Nasıl kullanılır |
|---|---|
| **Basılı tut & bak** | **ALT**'ı basılı tut, fareyi bir kelimeye getir. Kartta o cümledeki anlamı, diğer anlamları, okunuşu, seviyesi (A1–C2), kısa açıklama ve cümlenin Türkçesi var. Yapay zekâ yazdıkça kart dolar, beklemezsin. |
| **Tarama modu** | **F8**. Ekranı okur, **senin seviyene göre** zor kelimeleri renkli işaretler (B2 sarı, C1 turuncu, C2 pembe). Üstüne gelince kart açılır; çeviriler önceden hazırlanır. |
| **Altyazı çevirisi** | **F9** ile diyalog kutusunu/altyazıyı seç, **F10** aç/kapa. Yazı değiştikçe Türkçesi altında akarak belirir. |
| **Alan analizi** | **F6**'ya bas ve fareyle bir alan seç (diyalog, görev metni, mektup, menü…). Alandaki yazının tamamı okunur. Yanında açılan panelde metnin akıcı Türkçesi, **senin seviyene göre** öğrenmen gereken kelime ve kalıplar (o metindeki anlamıyla) ve argo, espri, ton gibi incelikler yer alır. **F5** metni sesli okur, **F4** paneli kapatır. Zor kelimeler Kelimelerim'e eklenir. |
| **Biliyorum / Dinle / Kapat** | Kart açıkken **F3** biliyorum (bir daha işaretlenmez), **F5** sesli oku, **F4** kapat. |
| **Duraklat** | **F7** — her şeyi anında durdurur/devam ettirir. |

### Ana pencerede
* **Ana Sayfa** — modları aç/kapa, yapay zekâ ve OCR durumu, bugün kaç kelimeye baktığın, gün serisi 🔥, son baktıkların.
* **Kelimelerim** — arama, filtre (öğreniyorum / biliyorum), kelime detayı, sesli okuma, **CSV (Anki/Quizlet)**.
* **Tekrar Et** — baktığın kelimeler aralıklı tekrar ile karşına gelir (10 dk → 1 gün → 3 gün → 1 hafta → 16 gün → 35 gün). 6. kutuya ulaşan kelime "biliyorum"a geçer. Kısayollar: Boşluk, 1, 2, 3.
* **Hızlı Çeviri** — oyun dışında kelime ya da metin yapıştır, anında çevir.
* **Ayarlar** — her şey anında kaydedilir:
  * Yapay zekâ modelini **uygulamanın içinden indir** ve seç (cmd'ye gerek yok), hedef dil, hız/kalite.
  * **İngilizce seviyen** (A1–C2) — örnek kelimelerle canlı önizleme.
  * Tuşları **"tıkla → bas"** ile değiştir (farenin yan tuşları dahil).
  * Vurgu stili (altı çizili / kutu / parlama), renkler, kart konumu, yazı boyutları.
  * Sesli telaffuz, Windows ile başlat.
* **Hakkında** — tek tıkla güncelleme.

Pencereyi kapatınca uygulama saatin yanında (sistem tepsisinde) çalışmaya devam eder.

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
2. Uygulamada **Ayarlar → Yapay Zekâ → Önerilen modeller** bölümünden bir modele **İndir** de (ya da cmd'de
   `ollama pull gemma3:12b`).

**Hangi modeli seçmeli?** i9-12950HX bir dizüstü işlemcisi. Dizüstü RTX 3080 Ti'lerde genellikle **16 GB VRAM** olur.
Bunu Görev Yöneticisi → Performans → GPU → "Ayrılmış GPU belleği" satırından kontrol edebilirsin.
Oyun da VRAM kullandığı için:

| Model | VRAM | Ne zaman? |
|---|---|---|
| `gemma3:12b` (varsayılan) | ~8–9 GB | **Oyunla birlikte en iyi denge.** Türkçesi çok iyi, cevap süresi yaklaşık 0,5–1 saniye. |
| `gemma3:4b` | ~3–4 GB | Ağır oyunlarda VRAM yetmezse. |
| `gemma3:27b` | ~17 GB | En yüksek kalite, ama oyunla birlikte yer kalmayabilir. Hafif oyunlarda veya gerçekten 24 GB varsa. |
| `qwen3:14b`, `qwen3:8b` | 9 / 5 GB | Alternatif. Hangisini daha çok beğenirsen. |

Ollama kütüphanesinde daha yeni bir model çıkarsa (https://ollama.com/library) `ollama pull <ad>` ile indir;
Ayarlar'daki "Kullanılan model" listesinde görünür.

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
app/dashboard.py   ana pencere: Ana Sayfa, Kelimelerim, Tekrar Et, Hızlı Çeviri, Ayarlar, Hakkında
app/widgets.py     arayüz parçaları (anahtar, tuş yakalayıcı, kartlar)
app/theme.py       renkler, stil, simge
app/updater.py     güncellemeyi kontrol etme ve indirme
app/selfupdate.py  indirilen sürümü kurup uygulamayı yeniden açma (cmd penceresi açmaz)
```

## Güncelleme nasıl çalışıyor?
Hakkında → **Güncellemeleri kontrol et**: yeni sürüm indirilir, uygulama kapanır, yeni sürüm kendini eski klasörün
üstüne kopyalar ve uygulama birkaç saniye içinde yeniden açılır. Ayarların ve kelimelerin (`%APPDATA%\OyunCevirmen`)
olduğu gibi kalır. Bir sorun olursa ayrıntılar `log.txt` dosyasına `[güncelleme]` satırları olarak yazılır.
