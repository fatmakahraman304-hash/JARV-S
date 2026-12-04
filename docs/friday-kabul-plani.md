# FRIDAY — gerçek kabul ölçütleri

Hazırlık puanı bir çalışma garantisi değildir. Bu liste; kodda bulunan bir
özelliğin, kurulu olduğu cihazda doğrulanmış kabulden ayrılmasını sağlar.
Geçen bir CI kontrolü fiziksel cihaz veya canlı hesap kabulünü kapatmaz.

## Sağlık ve kurulum ekranı

Laptop veya eşleştirilmiş telefon Komuta Merkezi içinde **Sağlık ve kurulum**
sekmesini aç. Aynı kontrol sesli `friday_workspace(action=health)` aracından da
erişilebilir. Kontrol dosya, modül, workflow ve çalışan kuyruk/zamanlayıcı
durumunu okur. Model çağırmaz, ağa bağlanmaz, paket veya model indirmez,
ayar değiştirmez. Anahtar ve özel model dosya yollarını yanıta yazmaz.

**Yapılandırılmış** etiketi servis bağlantısının veya modelin çalıştığı anlamına
gelmez. Örneğin XTTS/LoRA modüllerinin bulunması, model dosyasının indirilmiş
olduğunu kanıtlamaz. YouTube token dosyasının bulunması yetkinin hâlâ geçerli
olduğunu kanıtlamaz. Eksik/bozuk bir kontrol diğer bileşenlerin gösterilmesini
engellemez. Kurulum sayacı yüzde hazırlık veya başarı oranı değildir.

Çalışma durumu, kuyruk tarayıcısının ve zamanlayıcının son kalp atışını,
yaşam durumunu ve hata sayısını gösterir. Geçici okuma/sıralama hatalarında
kuyruk tarayıcısı sınırlı beklemeyle tekrar dener; başarısız bir kayıt kalan
işlerin sıralanmasını durdurmaz. Bu yalnızca sıraya verme adımıdır; sonucu
belirsiz bir dış işlemi otomatik yeniden yürütme yetkisi vermez. Tamamlanan
işlerin geçici aşama kayıtları bellekten bırakılır.

## Otomatik kontrollü kanıt

```sh
python -m unittest -v tests.test_workspace_health tests.test_workspace_media
python tools/soak_workspace.py --seconds 120 --max-jobs 128 --out build/soak-120s.json
```

Medya testi gerçek FFmpeg/FFprobe ile sentetik video ve ses üretir; gerçek
kurgu hattında uzun video, kapak ve dikey kısa video oluşturur. Çıktıları
yeniden decode eder; süre, ses akışı ve kısa video boyutunu kontrol eder.
FFmpeg yoksa bu test atlanır; ortak komut CI işi FFmpeg kurar ve testi çalıştırır.
Bu, ComfyUI/Wan/müzik modelinin çalıştığını veya sanatsal kaliteyi kanıtlamaz.

Dayanıklılık aracı yalnız yeni geçici veri klasöründe gerçek HTTP, SQLite ve
TaskEngine kullanır. İş gövdeleri kontrollü fixture'lardır; model çağrısı,
kişisel dosya/hesap işlemi veya cihaz bildirimi yapılmaz. Aynı isteği yeniden
gönderir; tek iş/tek yürütme, tamamlanma, veritabanı bütünlüğü ve aşama temizliği
aranır. Gözlenen süre, HTTP gecikmesi ve varsa RSS belleği JSON'a kaydedilir.
Mevcut raporun üzerine yazılmaz. Bellek sayısı tek başına sızıntı veya kabul
sonucu değildir. 120 saniye sonucu 24 saat sonucu olarak sunulmaz.

Uzun kontrollü çalışma aynı araçla başlatılabilir:

```sh
python tools/soak_workspace.py --seconds 86400 --max-jobs 1024 --out build/soak-24h.json
```

İş sayısı dolduğunda kalan sürede durum/kalp atışı gözlenir. Bu sınırlı fixture
koşusu, gerçek ses+model+medya birleşik yük testi yerine geçmez.

## Açık saha kabulü

| Alan | Kabul için gereken kanıt | Mevcut sınır |
| --- | --- | --- |
| Laptop ve telefon | Kurulu sürüm kimliği, eşleştirme, tek ortak görev ve karşı cihazda aynı sonuç | Kullanıcının fiziksel cihazı doğrulanmadı |
| Ses | Türkçe gerçek mikrofon, söz kesme, yankı, hoparlör ve uyku/uyanma | Canlı ses kalitesi ölçülmedi |
| Modeller | Her seçili hesapta metin/araç/görsel çağrısı, kota/timeout/fallback | Anahtar veya model kalitesi CI başarısından çıkarılamaz |
| Medya | Kurulu video+müzik motoruyla kısa gerçek proje, decode ve kullanıcı kalite kabulü | Sentetik FFmpeg testi model üretimi değildir |
| YouTube | Doğru kanala gizli deneme yayını ve hesapta doğrulanmış sonuç | Token varlığı veya fixture yükleme yeterli değil |
| Eğitim/klonlama | Gerçek örnekle üretim ve eğitim öncesi/sonrası ölçüm | Betiğin bulunması kazanım kanıtı değildir |
| Borsa | Sandbox emir kimliği, kesin teslim, belirsiz sonuçta tekrar önleme | Kod testi kârlılık veya canlı işlem kabulü değildir |
| Süreklilik | 24–72 saat gerçek birleşik yük, RAM/VRAM, görev kaybı, ağ kesme ve toparlanma kayıtları | Kontrollü kısa test ile kapatılamaz |
| Dağıtım | İmzalı paket, veri koruyan yükseltme/geri alma, gerçek cihaz geçişi | Kaynak ZIP imzalı EXE/APK değildir |

Bu sütunlar gerçek kanıt gelmeden “tamamlandı” olarak işaretlenmez. Geliştirme
tek başına mutlak kesintisizlik veya her uygulamada sınırsız yetenek sağlamaz.
