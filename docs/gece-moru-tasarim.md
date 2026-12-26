# FRIDAY · Gece Moru tasarımı ve sistem denetimi

## Tasarım
Eski "Rose" (pembe/mor) tasarımı tamamen kaldırıldı. Yeni görünüm Iron Man'deki
film FRIDAY'ından esinlenen holografik bir HUD'dur:

- **Renkler:** derin uzay siyahı `#02070d`, buz camgöbeği ışık `#35d4ff`,
  uyarı ve "düşünüyor" durumu için kehribar `#ffb341`.
- **Çekirdek:** farklı hızlarda dönen bölümlü halkalar, ölçek halkası, sesle
  büyüyen dairesel spektrum ve ortada nefes alan ark reaktörü üçgeni. Masaüstünde
  `gui/reactor.py`, web'de `web/reactor.js` (ikisi aynı geometriyi çizer).
- **Web kabuğu:** `web/stark.js` köşe çerçeveleri, canlı saat/ağ/güç
  göstergeleri, açılı komut satırı ve 4 bölümlü gezinme (Konuş, Çalışma,
  Cihazlar, Denetim) kurar. Yalnız mevcut öğeleri taşır; `app.js` aynı kalır.
- Kayıtlı eski Rose vurgu rengi artık yeni temayı boyamaz (`ui_design`
  anahtarı `gece-moru-v1`).

## Sistem denetimi (`denetim.html`)
Web uygulamasında **04 DENETİM** düğmesi ya da doğrudan
`https://<kullanıcı>.github.io/FRIDAY/denetim.html` açılır. Sayfa kendini
otomatik dener:

1. Bütün dosyalar ve yayın sürümü
2. Her JavaScript modülünün sözdizimi, manifest, tema, çevrimdışı önbellek
3. Gerçek uygulamayı gizli bir çerçevede **boş, geçici bir profille**
   (`?selftest=1`) açar: modüller, kimlik, çekirdeğin çizimi, kontroller
4. Bütün panelleri tek tek açıp kapatır; satranç motoru, röle, durum geçişleri
5. Telefon, tablet, TV, projeksiyon ve saat görünümlerinde taşma/mikrofon/düzen
6. Bu tarayıcının yetenekleri (HTTPS, mikrofon izni, Türkçe ses, WebGL…)
7. Ağ servisleri (Gemini, GitHub, Open-Meteo, Frankfurter, ntfy)
8. Kişisel kurulum: Gemini anahtarı geçerli mi, beyin gerçekten cevap veriyor mu,
   ortak hafıza (gist) açılıyor mu — anahtarlar ekrana yazılmaz
9. Bilgisayardaki panelden (`/assets/denetim.html`) açılınca masaüstü FRIDAY'in
   12 Python bileşen denetimi de `POST /api/selftest` ile çalışır

Sonuç `window.FRIDAY_SELFTEST` nesnesinde de durur; **Raporu kopyala** düz
metin rapor verir. Denetim kayıtlı ayarlara hiçbir şey yazmaz.

## Masaüstü düzeni ve Sistem Denetimi (masaüstü)

- **Sol sütun:** karşılama, hızlı komutlar (Üretim, Kod asistanı, Görev merkezi,
  Üretimler, Kendini denetle) ve canlı telemetri (işlemci, bellek, disk, güç).
- **Orta:** holografik çekirdek ve altında komut satırı.
- **Sağ ray:** bütün modüller (Ana ekran, Çalışma alanı, Konuşmalar, Sistem kartı,
  Bağlantılar, Dünya, Holo masa, Satranç), **Sistem denetimi** ve Tercihler.
  Pencere daralınca ray yalnız simgelere iner, sol sütun gizlenir.
- **Sistem denetimi** (`gui/audit_page.py`, `core/system_audit.py`): sağ raydaki
  kalkan düğmesi, soldaki "Kendini denetle" ya da sesle "bütün özelliklerini
  denetle". Dört grup:
  1. *İsteklerin* — Composio uygulamaları, ortak hafıza, web sürümü, tek ses,
     iPhone düzeni, bilgisayar kontrolü, kod motoru, HY320 projeksiyon, Holo Masa,
     gerçekçi 3D (Hugging Face), Blender, "tasarımcı sensin", görev/sohbet ayrımı
  2. *Çalışma ortamı* — model, internet, mikrofon/hoparlör, disk, hafıza, paketler,
     hata günlüğü, arka plan görevleri
  3. *Bileşenler* — 12 bileşen testi, geçici kopyada
  4. *Kod sağlığı* — bütün Python dosyaları derleniyor mu, 80 araç yükleniyor ve
     iki model ailesinin biçimine çevriliyor mu
  Her kırmızı satırın altında ne yapılacağı yazar; **Raporu kopyala** düz metin verir.

## Gerçekçi 3D hologram (Hugging Face)

Holo Masa'da **Kameradakini 3D yap** (ya da **Fotoğraftan 3D**): o anki kare, yalnız
bu düğmeye basınca, kendi Hugging Face anahtarınla görüntüden-3D motoruna
(TRELLIS, sonra TripoSR) gider. Dokulu GLB `holo-desk/models` klasörüne kaydedilir
(Blender için), hafifletilmiş kopyası Holo Masa'da ellerle döndürülür, taşınır,
büyütülür. Anahtar **Hugging Face anahtarı** düğmesiyle girilir; daha önce başka bir
adla kaydedilmiş `hf_…` anahtarı da bulunur. Sesle: "kameradakini 3D model yap".

## Tek beyin: bütün cihazlar bir FRIDAY

- **Konuşma her yerde aynı:** bir cihazda söylenen her satır ortak beyne (gist)
  yazılır; açık olan diğer cihazlar onu birkaç saniye içinde **yanıt vermeden
  bağlam** olarak alır. Telefonda başlayan konuşma bilgisayarda kaldığı yerden sürer.
- **Tek çıkış:** her cihaz anlar, yalnız biri konuşur (önce telefon, sonra
  bilgisayar, sonra diğerleri; az önce dokunduğun cihaz öne geçer). Web cihazları
  artık kullanımdayken 30 sn'de bir kalp atışı yazar — önceden 2 dakikada bir
  yazdıkları için masaüstü telefonu çoğu zaman "yok" sayıp kendisi konuşuyordu.
- **Görev her yerden:** bilgisayar işi bilgisayara, ekran/link işi TV'ye gider
  (mevcut gelen kutusu); her cihaz yapabildiklerini kalp atışına yazar.
- **Yeni cihaz anında:** ilk kalp atışında bilgisayar ve diğer cihazlar onu görür,
  sesli yanıt veren cihaz "Yeni cihaz bağlandı: … yapabildikleri: …" der.
- **Cihaz denetimi:** Sistem Denetimi'nde **BAĞLI CİHAZLAR** grubu her cihazı türüne
  ve yeteneklerine göre dener; açık cihazlardan canlı öz-denetim ister (mikrofon
  izni, anahtar, ortak hafıza, yapay zekâ bağlantısı…). Sayfa açıkken yeni bir
  cihaz bağlanırsa hemen listeye eklenip denetlenir.

## Çalışma alanı (sade sürüm) ve ajanlar

- **Tek komut kutusu:** en üstte "FRIDAY'a bir iş ver" — ne istediğini yaz, FRIDAY
  68 uzman ajandan uygun olanı seçer ve işi arka planda yürütür.
- **5 mod ve 37 sekme yerine 4 bölüm:** SOHBET · ÜRET · AJANLAR · SİSTEM. Her bölümde
  yalnız sık kullanılan sayfalar görünür, gerisi "Diğer" altında.
- **Ajanlar sayfası:** iki dev sütun yerine taranabilir kompakt ızgara.
- **Ajan seçimi:** 7 kurallık eşleştirme yerine 60'tan fazla uzman için anahtar
  ifadeler (en uzun eşleşme kazanır), sonra ad/görev benzerliği. Hangi ajanın
  seçildiği görev günlüğüne yazılır.
- **Ajan çalışma yöntemi:** plan → uygula → doğrula → "Yapılanlar / Doğrulama /
  Kalanlar". Kod işi hiçbir komut çalıştırmadan "bitti" derse bir kez testleri
  çalıştırması istenir. Adım sınırı (30) dolunca iş kaybolmaz; yapılanların ve
  kalanların özeti çıkar.
- **FRIDAY hepsini bilir:** sesli `friday_workspace` aracı bölümleri, sayfaları ve
  ajanları tanır: "çalışma alanında video üret sayfasını aç", "şu sözleşmeyi bir
  ajana incelet", "görevler ne durumda", "hangi ajanlar var".


## Etkileşim efektleri

- **Tıklama nabzı** (`gui/click_fx.py`): uygulamaya bir kez kurulan olay
  süzgeci, her düğmeye basıldığında iki halka ve kıvılcımlar çizer; düğmenin
  davranışını değiştirmez. Devre dışı düğmede çıkmaz.
- **Hologram açılışı**: orta alanda sayfa değişince (çalışma alanı, harita,
  denetim…) köşe çerçeveleri merkezden açılır ve bir tarama ışığı geçer.
- **Telefon / web** (`web/stark.js`, `friday-theme.css`): aynı nabız her
  dokunuşta, `.sheet` paneller açılırken hologram açılışı.
  `prefers-reduced-motion` açıksa efektler kapanır.

## HUD kartları

FRIDAY bir iş yaparken HUD'un sağında küçük hologram kartlar çıkar
(`core/hud_cards.py` neyin kart olacağını seçer, `gui/hud_cards.py` çizer):

- **İşlem kartı** — web araması, uygulama açma, mesaj, YouTube, tarayıcı,
  dosyalar, kod ajanı, görsel üretimi, rota, akıllı ev, cihaza gönderme…
  Çalışırken dönen halka, bitince ✓ / ✕; arka planda sürüyorsa "…".
- **Gösterge** — ses ve parlaklık ayarlandığında (değer bilgisayardan geri
  okunur), pil düzeyi.
- **Bilgi kartı** — hava durumu (sıcaklık + durum), kurulan ve çalan
  hatırlatma, bağlanan / ayrılan cihaz.

Bellek kaydı, iç kontroller gibi altyapı işleri kart göstermez. En fazla dört
kart görünür; tıklanan kart kapanır. Tek giriş noktası `main._execute_tool`:
her araç çağrısı başta ve sonda `core.hud_cards.card_for` ile değerlendirilir;
ekranda bir hata hiçbir zaman aracın sonucunu etkilemez.

### Sistem olayları ve telefon

- **Günlükten HUD'a** (`core/hud_cards.log_cards`, `FridayUI.write_log`):
  bağlantı yeniden kuruluyor / hazır / kurulamadı, mikrofon sustu / geri geldi,
  hoparlör, sessiz mod, yeni sürüm, telefon bağlandı, sabah brifingi, "siz
  yokken" özeti, arka plan görevleri (başladı / bitti / hata / kota bekliyor) ve
  işlemci, RAM, sıcaklık, ekran kartı uyarıları (kırmızı gösterge). Bu satırları
  yazan onlarca yer değişmedi; kartlar tek noktada okunur.
- **Geri sayım kartı** (`timer`): odak modu başlayınca kalan süreyi gösteren
  boşalan halka; son %15'te turuncu. Hareket yokken saniyede bir çizilir.
- **Telefon** (`web/stark.js` → `window.FRIDAY_HUD.card`, `web/app.js`
  `hudCard`): telefonda çalışan araçlar (bilgisayara komut, bağlantı, uygulama,
  kamera, görsel, cihaza gönderme, harita, arka plan görevi, döviz,
  projeksiyon…) aynı kartlarla; hava durumu ve hatırlatma bilgi kartı olarak.
