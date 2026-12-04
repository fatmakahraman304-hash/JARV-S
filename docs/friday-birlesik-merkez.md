# FRIDAY — birleşik komuta merkezi

Bu sürümde uygulama kimliği yalnızca FRIDAY’dir. Eski ayrı çalışma alanının yetenekleri FRIDAY’in içine alınmıştır. Önceki özellik denetleyicisi başlangıçta çalışmaz. Beyin düğmesi FRIDAY’in ajan, kod, üretim ve görev ekranlarını açar.

## Neler birbirine bağlandı?

| Alan | Bağlantı |
| --- | --- |
| Laptop arayüzü | Mevcut MainWindow içinde gömülü çalışma ekranları ve ortak Komuta Merkezi |
| Sesli FRIDAY | `friday_workspace` aracıyla ajan listesi, görev başlatma, durum, sonuç ve iptal |
| Etkin araçlar ve eklentiler | Mevcut FRIDAY kayıtlarından keşfedilir; ajanlar gerçek şemaları okuyup onayla çağırır |
| Görevler | Aynı `core/tasks` işçi kapasitesi ve aynı kalıcı iş kayıtları |
| Model dağılımı | Mevcut sağlayıcılar, görev rolleri ve güncel model isteği yükü |
| Hafıza | Mevcut `memory_manager` kalıcı hafızasına ortak okuma ve yazma |
| Telefon web/PWA | Görevler, 68 ajan profili, etkin araçlar, üretimler, modeller ve hafıza |
| Eşleştirilmiş yerel telefon paneli | HTTPS ve geçerli Bearer oturumuyla aynı komut API’si |
| Mevcut cihaz eşitlemesi | Özel ortak posta kutusundan yapılandırılmış komut ve sonuç aktarımı |
| Üretimler | Ortak çıktı klasörü, küçük dosya önizlemeleri, HTTPS panelinde dosya indirme |

Ajan profilleri görev talimatlarıdır. 68 ayrı modelin kurulu veya çalışır olduğu anlamına gelmez.

## Kullanım

1. Kaynak paketini yeni bir klasöre çıkar veya verilen yama dosyasını uyumlu Git çalışma kopyana uygula. Mevcut `config` ve kişisel kayıtlarını yedekle. API anahtarları ve model dosyaları pakete dahil değildir.
2. Mevcut `FRIDAY_BASLAT.cmd` ile FRIDAY’i aç. Alt çubuktaki beyin düğmesi çalışma merkezine geçer.
3. Motor ve Sağlayıcılar ekranında mevcut model ayarlarını kullan. Her rol için otomatik dağılım veya belirli sağlayıcı seçebilirsin.
4. Komuta Merkezi düğmesinden ortak görevleri, ajanları, araçları ve hafızayı aç.
5. Yeni telefon web sürümünde aynı Komuta Merkezi düğmesi bulunur. Mevcut ortak cihaz eşitlemesi yapılandırılmış ve laptop açık olmalıdır. Yerel telefon panelinde eşleştirilmiş HTTPS oturumu gerekir.
6. Telefon panelindeki Bu cihazı güncelle düğmesi mevcut web güncelleme akışını kullanır. GitHub Pages dağıtımı yeni modülü sürüm etiketleriyle yayımlar, servis çalışanı çevrimdışı önbelleğini yeniler.

Telefon güncellemesi web/PWA kaynaklarını kapsar. Fiziksel telefona veya laptopa bu geliştirme ortamından kurulum yapılmadı. Kaynak değişiklikleri henüz GitHub’a gönderilmediği için mevcut çevrimiçi telefon sürümünün güncellendiği iddia edilmez.

## Tek görev ve tek sonuç

Komutlar `core/workspace_commands.py` üzerinden aynı çalışma alanına ulaşır. Yerel web ekranının eski uçları da aynı sunucu ve kaydı kullanır. Model araçları FRIDAY’in etkin action/plugin kayıtlarından gelir. Devre dışı veya tekrar kendisini çağıran komuta merkezi aracı yürütülmez.

Değişiklik yapan komutların benzersiz istek kimliği ve kalıcı sonuç makbuzu vardır. Aynı kimlikle tekrar edilen görev ikinci kez başlatılmaz. Yanıt kaybolursa mevcut görev bulunur. İşlemin sonucunun bilinmediği durumda uygulama otomatik tekrar yapmaz. Bekleyen telefon isteği seçildiği bilgisayara bağlı kalır.

Eski kuyruktaki işler yeni merkeze uyarlanır. Aynı işin iki işçi tarafından yürütülmesi atomik sahiplenmeyle engellenir. Çalışırken kesilmiş dış işlemler yeniden başlatılmadan önce incelenir. Görev sonucu kaydedildikten sonraki bildirim hatası görevi başarısız saymaz veya işlemi tekrar etmez.

## Anahtarlar ve hafıza

Komuta Merkezi model anahtarlarını FRIDAY’in mevcut `config_manager` ayarlarından kullanır. Anahtarlar komuta merkezi yanıtlarına veya cihaz komutlarına kopyalanmaz. Rol atamaları yalnızca sağlayıcı kimlikleriyle kaydedilir. Elle seçilen rol başka sağlayıcıya geçirilmez. Yerel kullanım tercihi bulut modellerini dışarıda tutar.

Çalışma alanının Hatırla işlemi ve belge aramasındaki kişisel bağlam mevcut FRIDAY hafızasını kullanır. Yeni notlar mevcut cihaz hafızası eşitlemesine katılır. Eski tercih ve çalışma kayıtları uyumluluk amacıyla okunabilir. Eski veriler kendiliğinden silinmez.

Etkili araç çağrıları onay günlüğüne girer. Telefon ekranında onay veya ret verilebilir. Telefon komut API’si genel tam yetki açma işlemi sunmaz. Mevcut masaüstü yetki kontrolleri korunur. Ekran ve mikrofon izinleri kullanıcının cihazında seçilir.

## Üretim motorları

Sohbet, otonom ajanlar, kod, tartışma, kod arenası, projeler, belge arama, üretim galerisi, YouTube, müzik/video/ses ve ekran kaydı aynı FRIDAY altında bulunur.

ComfyUI, Ollama ve medya motorlarının çalışır servisleri, model dosyaları ve uygun workflow’ları gerekir. YouTube ve borsa bağlantıları kendi hesap yetkilendirmelerini ister. İsteğe bağlı model eğitimi ve ses klonlama motorları standart kurulumla hazır sayılmaz. Sağlayıcıların gerçek kota ve ücret koşulları geçerlidir.

## Doğrulama ve sınırlar

Depodaki bütün izlenen Python kaynakları sözdizimi denetiminden geçirildi. Yeni araç şemaları kurulu Gemini SDK’sıyla doğrulandı. JavaScript kaynaklarında sözdizimi kontrolü yapıldı.

Entegrasyon testleri gerçek yerel HTTP sunucusu, TaskEngine ve HTTPS doğrulaması yapan telefon API’siyle çalışır. Model cevapları kontrollüdür. Rol dağılımı, hata geçişi, anahtarların yanıta eklenmemesi, görev kimliği, tekrarsız işlem, kuyruk geçişi, araç izinleri ve ortak hafıza kapsanır.

Gerçek Qt WebEngine ile laptop düzeni 1366×768 ve 1280×720, ortak telefon ekranı 390×844 ve 844×390 boyutlarında sınanır. Telefon ekranında kaybolan yanıtın aynı görevle kurtarılması ayrıca test edilir.

Windows’ta gerçek donanım, mikrofon, ekran kaydı, canlı sağlayıcı anahtarları, YouTube yayını, borsa ve büyük model üretimi bu ortamda denenmedi. Windows EXE veya telefon APK’sı derlenmedi. Bu kontroller bütün uygulama davranışlarının veya fiziksel cihazların eksiksiz kabul testi değildir.

```sh
python -m unittest tests.test_workspace_integration tests.test_workspace_commands tests.test_workspace_memory tests.test_dashboard_task_status
python -m unittest tests.test_second_brain_ui tests.test_workspace_mobile_ui
```

Başsız Linux Qt testinde yazılabilir `TMPDIR` ve `QT_QPA_PLATFORM=offscreen` gerekir. Test ortamında Chromium sandbox’ının kapatılması uygulamanın normal güvenlik ayarı değildir.
