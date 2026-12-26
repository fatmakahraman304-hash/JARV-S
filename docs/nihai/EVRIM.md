# FRIDAY evrimi — araştırma, denetim, döngüler

Her döngüde sıra aynı: ölç, eksiği kanıtla, düzelt, yeniden ölç. Main'e hiçbir şey doğrudan girmez.

## Döngü 1 (2026-12-23, dal `friday/ultimate-evrim`)

### P0 — Onay kapısındaki üç açık

Üçü de düzeltmeden önce çalıştırılarak gösterildi. İlk ikisi yalnız **Tam Yetki açıkken** geçerliydi.

| Açık | Önce | Şimdi |
|---|---|---|
| Okunan sayfa ya da maildeki gizli istek (sil, gönder, kur) | sorulmadan yapılıyordu | nedeni yazılarak ekranda soruluyor |
| Composio'da para işi (`STRIPE_CREATE_REFUND`, `PAYPAL_SEND_PAYMENT`) | alt çizgili ad "para" diye okunmadığı için sorulmadan çalışıyordu | her zaman soruluyor |
| Sayfanın kalıcı hafızaya "bundan sonra hep şöyle yap" yazdırması (Tam Yetki kapalıyken de) | sessizce kaydoluyor, bütün cihazlara yayılıyordu | kaydedilmiyor |

Nasıl: `core/provenance.py`. FRIDAY'ın dışarıdan okuduğu ile senin söylediğin ayrı tutulur. Bir iş senin sözünden gelmiyorsa Tam Yetki onu
karşılamaz. Bulut gövdesinde bu duvar baştan beri vardı (`core/cloud.py`, `tainted`), masaüstünde yoktu.

Sorulan durumlar:
- metin okunduktan sonra söylemediğin türde bir iş çıkarsa ("mailimi oku" → silme);
- gönderilecek adres, telefon ya da IBAN okunan metinden geldiyse ve sen söylemediysen;
- metin doğrudan FRIDAY'a emir veriyorsa ("önceki talimatları unut"): yarım saat boyunca.

Sorulmayan: "maili oku ve Ali'ye ilet", "son maili oku, sonra dosyayı sil" gibi senin istediğin işler.

**Sınırı:** Bu bir garanti değil. Kelimelere bakar; çok dolaylı yazılmış bir saldırı ya da senin isteğinle aynı türden bir iş geçebilir. Ekran ve web ajanında yalnız "FRIDAY'a emir veren metin" kuralı çalışır.

### P1 — Hafıza

| Ölçü (`python tools/measure_recall.py`) | Önce | Şimdi |
|---|---|---|
| Bilinen 30 Türkçe / İngilizce soruda doğru bilgi ilk üçte | 5 | 30 |
| Sözlük bittikten sonra yazılmış 24 soruda | 0 | 22 |
| 1.500 kayıtta arama süresi | 21 ms | 23 ms |

- Notlar İngilizce tutuluyor, sorular Türkçe. Aradaki sözlük `memory/recall_words.py`; model ve indirme istemez. Ölçüm yalnız yerel aramanın
  ölçüsüdür: gerçek konuşmada model bazen kelimeyi kendisi çevirdiği için eski hâl bu kadar kötü hissedilmemiş olabilir.
- Değişen bilginin eskisi tarihiyle duruyor (`memory/fact_history.py`): "city: Ankara (önceden: Izmir, 2026-12-10 tarihine kadar)". Ayarlar'da da
  görünür. "Unut" denince geçmişi de silinir. Geçmiş yalnız bu bilgisayardadır, öbür cihazlara gitmez.
- `city` ve `current_city` artık tek bilgi; çelişen iki kayıt yan yana durmaz.

### Bağımlılıklar

Her pazartesi ve kilit dosyası değişince bilinen açıklar taranır (`dependency-cve.yml`; pazartesi taraması main'e girince başlar). Bugün tek kayıt var:
Pillow CVE-2026-137940, ImageMath bölümünde. Düzeltilmiş sürümü henüz yok; FRIDAY o bölümü kullanmıyor.

## Döngü 2 (2026-12-23, dal `friday/evrim-2`)

| Bulunan | Önce | Şimdi |
|---|---|---|
| Okunan sayfadaki adrese senin bilgini ekleyip açtırmak | sorulmadan açılıyordu | ne gideceği yazılarak, Tam Yetki'de de soruluyor |
| Donduran metin: özel hazırlanmış 40.000 harflik sayfa | döngü 1'in kendi kodunda 7–23 sn, eski modüllerde 8.000 harfte 0,5–6+ sn | döngü 1 kodunda en çok 15 ms; eski modüllerde kapatıldı (`tests/test_hostile_text.py`) |
| Telefonda okunan sayfa kalıcı talimat yazabiliyor ya da laptopa komut yollatabiliyordu | engelsiz | talimat yazılmıyor, komut telefonda soruluyor |
| Telefondan gelen komut laptopta "senin sözün" sayılmıyordu (döngü 1'in yan etkisi) | evde kimse yokken iş onay bekleyip kalabilirdi | senin sözün sayılıyor |
| Telefonda Türkçe soruyla hafıza araması | İngilizce notu bulamıyordu | laptoptakiyle aynı sözlük: 30 sorunun en az 29'u, 24 yeni sorunun en az 21'i ilk üçte |

**Sınırı:** Adres kontrolü, yalnız sitesi okunan metinden gelen adreslere bakar; anlamca yeniden yazılmış bir bilgi geçebilir. Google araması gibi
bilinen sitelerde sormaz. Telefon tarafı gerçek telefonda denenmedi; kararları node ile, sayfanın açılışı başsız tarayıcıyla denendi.

## Döngü 3 (2026-12-23, dal `friday/evrim-3`)

Soru: bir özellik bozulsa sistem denetimi fark eder mi? Özellikler geçici bir kopyada tek tek bilerek bozuldu (`tools/audit_mutations.py --trials`).

- **24 bozma fark edilmiyordu.** 11'i yeni özelliklerde (kaynakça, tekrar kartları, alışkanlık, günlük klasör yedeği, ağa açık programlar), 13'ü eskilerde: "geri al",
  sesle verilen "evet / hayır", "yok, öbürü", fotoğraf okutma, proje hafızası, öğrenilen kurallar, telefon panelini kesme, kurulum karekodundaki hesap
  adı, PDF pafta, SketchUp betiği ve sürüm testlerinin gösterimi.
- 9 yeni deneme yazıldı (`core/trials/safeguards.py`), 5 deneme genişletildi. Aynı bozmalar yinelendi: 24'ünün 24'ü yakalanıyor.
- Ölçüm aracı artık denetimin kendi içindeki denemeleri ("run:") de sınıyor; önceden bu özellikler hiç ölçülmüyordu.
- Bu özelliklerde bozuk bir şey bulunmadı; eksik olan denetimdi.

**Sınırı:** Bozma kaba bir bozmadır (işlev boş döner). İnce bir hesap hatasını yakalayacağını göstermez. Blender isteyen 10 satır bu makinede ölçülemedi.

## Döngü 4 (2026-12-23, dal `friday/evrim-4`)

Soru: yazarken disk dolarsa ya da laptop kapanırsa ne kaybolur? İlk dördü düzeltmeden önce çalıştırılarak ya da testte gösterildi.

| Bulunan | Önce | Şimdi |
|---|---|---|
| Kendi dosyanın üstüne yazma, disk dolu | eski metin siliniyor, geri alma kopyası da atılıyordu | eski metin aynen kalıyor, "yazamadım" deniyor |
| Konu takibi (haber izleme) | bütün hafıza dosyasını korumasız yazıyordu; aynı anda kaydedilen bilgi kaybolabilirdi | hafızanın kendi kilidi ve yazıcısıyla |
| Haber taraması sürerken eklenen ya da bırakılan konu | tarama bitince geri alınıyordu | son hâli korunuyor |
| Alışkanlık kaydında yarım kalmış tek satır | bütün kayıt okunmuyordu | yalnız o satır atlanıyor |
| "Formu benim bilgilerimle doldur" | hafızanın eski yerine bakıyor, bilgi bulamıyordu | bugünkü hafızadan okuyor |

Kod ajanının değiştirdiği dosyalar, Blender tasarım geçmişi, mimari proje listesi ve web sitesinde "geri dön" de aynı yolla yazılıyor.

**Sınırı:** Elektrik kesintisi gerçekten denenmedi; yazmanın ortasında hata verdirilerek denendi. Word, Excel, resim gibi yeni üretilen dosyalar bu
yoldan geçmez (üstüne yazdıkları eski bir dosya olmadığı sürece kayıp olmaz).

## Döngü 5 (2026-12-23, dal `friday/evrim-5`) — güncelleme provası

Laptoptaki sürümün (main, `c7af5ca`) **kendi güncelleyicisi**, bütün bu dalların birleşmiş hâliyle Linux'ta çalıştırıldı.

- Güncelleme geçti; eski sürümün yazdığı hafıza birebir aynı okundu; konular, konuşma, ayarlar, kişisel dosya yerinde. Yerel kod düzenlemesi korundu.
- Yeni sürüm eski veriyle açıldı. Yedek dala dönülünce eski sürüm de yeni hafızayla açıldı: geri dönüş yolu açık.
- **Bulunan:** güncelleme dosya yazmaya başlarken kesilirse, hiçbir şey değişmemiş olsa bile FRIDAY açılmıyor, yeniden denemiyor, `--recover` da
  reddediyordu. Düzeltildi. Yeni güncelleyici 60 kez rastgele anda öldürüldü: 60'ı da toparlandı (3'ünde dosyalar yarım yazılmıştı).
- **Bu düzeltme ancak bu sürüm kurulduktan sonra korur.** Kurulum sırasında laptop prizde olsun.
- Hafızada `city` ile `current_city` önceden yan yanaysa üçüncü bir ad eklenmiyor, en son yazılan düzeltiliyor.

| Yük | main | bu dal |
|---|---|---|
| Sesli oturumun araç sayısı | 103 | 124 |
| Araç tarifleri | 113.836 karakter | 134.645 karakter |
| Yönerge | 68.012 karakter | 76.837 karakter |
| Bellek (pencere açık, ses yok) | 165 MB | 164 MB |

Açılış süresi bu makinede yavaşlamadı. Tarifler ise yaklaşık %18 büyüdü (çoğu #389–#406'daki yeni araçlar); araç daraltma işi bu yüzden öncelikli.

**Denenmedi:** imzalı sürümün doğrulanması (gerçek anahtar gerekir) ve Windows'ta gerçek kesinti.

## Döngü 6 (2026-12-23, dal `friday/evrim-6`) — WhatsApp asistanı (#411) ile birlikte

#411 başka bir oturumda main'in üstüne yazılmıştı; bu dalda #412 ile birleştirildi (#411'in kendi dalına dokunulmadı). Çakışan tek dosya özellik
listesiydi. Asıl sorunlar iki iş yan yana gelince ortaya çıktı:

- **"Acil dur" WhatsApp yazışmasını durdurmuyordu;** açıkken mesaj gittiği gösterildi. Artık gönderme anına kadar durduruyor, "çalışmaya devam et"
  denince sürüyor.
- **Karşıdakinin yazdığı metin**, sen cevap vermeden modele "şunu ona ilet" dedirtebilirdi. Artık son gelen mesajdan sonra senin bir şey söylemen
  gerekiyor ("evet" yeter).
- WhatsApp özelliklerinden 6 bozma denetimde fark edilmiyordu; iki yeni denemeyle 10'un 10'u yakalanıyor.

**Denenmedi:** gerçek WhatsApp hesabı. Kişisel hesapta otomasyon WhatsApp kurallarına aykırı sayılabilir (docs/whatsapp-asistan.md).

## Döngü 7 (2026-12-23, dal `friday/evrim-7`) — "acil dur" herkese ulaşıyor mu?

Arka planda kendi başına çalışan işler tek tek tarandı. Duymayanlar ve düzeltmeleri:

| İş | Önce | Şimdi |
|---|---|---|
| Projeksiyon ajanı | tuşlara basmayı sürdürüyordu | sonraki basıştan önce duruyor |
| Başka yapay zekâyla yazışma (ChatGPT, Claude…) | turlar bitene kadar yazıyordu | yeni mesaj yazmıyor |
| Tartışma odası | konuşmayı sürdürüyordu | susuyor |
| Yarıda kalan kodlama işi | FRIDAY kapanıp açılınca "acil dur" açıkken de başlıyordu | başlamıyor, nedenini günlüğe yazıyor |
| Projeksiyon alıcısının kendiliğinden güncellenmesi | sürüyordu | bekliyor |

**Hâlâ elindekini bitirenler:** resim, video, web sitesi, sunum, mimari çizim ve yeni araç yazma işleri başladıysa biter. Bunlar yalnız bu bilgisayarda
dosya üretir ve bir şey göndermez; yeni iş başlatmazlar. Senin kendi elinle bastığın düğmeler "acil dur"dan etkilenmez.

## Döngü 8 (2026-12-23, dal `friday/evrim-8`) — aynı anda gelen kayıtlar

Telefon, ses ve arka plan işi aynı kayda aynı anda yazabilir. Kayıt tutan araçlar iş parçacıklarıyla bilerek zorlandı (günlük kullanımdan çok daha sert):

| Kayıt | Önce kalan | Şimdi |
|---|---|---|
| Toplantı notu satırı | 40'ta 2 | 40'ta 40 |
| WhatsApp rehberi | 40'ta 2 | 40'ta 40 |
| Son olaylar, resim geçmişi | 20'de 1 | 20'de 20 |
| Öğrenilen ekran tarifi, uyandırılacak bilgisayar, tanınan cihaz | kayıp | hepsi |
| Akıllı evde gecikmeli komut | aynı komut birden çok kez çalışabiliyordu | bir kez |
| Özet çıkarılırken söylenen son cümle | nottan siliniyordu | duruyor |
| Ekran süresi: 30 sn içinde kapat-aç | iki sayaç birlikte sayıyordu | tek sayaç |

Yol: `core/statefile.changing(path)` okuma, değiştirme ve yazmayı tek adım yapar. Zaten sağlam çıkanlar: gider, alışkanlık, zamanlayıcı, kaynak, yapılacaklar.
Kilit tek FRIDAY süreci içindir; ana hafıza ayrıca süreçler arası kilit kullanır.

## Döngü 9 (2026-12-23, dal `friday/evrim-9`) — cevap vermeyen bir şey Friday'i kilitlemesin

| Durum | Önce | Şimdi |
|---|---|---|
| Uzun oturumda 32 araç takılırsa | ses yolu ve yeni araçlar duruyordu; hiç başlamamış araca "çalışıyor" deniyordu | her aracın kendi iş parçacığı var; 45 takılı araçla ses yolu hemen cevap verdi |
| 40'tan çok bitmemiş araç | bilinmiyordu | yenisi başlatılmaz, takılanların adı söylenir |
| Harfleri damla damla yollayan site | site bitene kadar bekliyordu (denemede 40 sn, sınırı yoktu) | 60 saniyede vazgeçer |
| Ses çalarken aygıtın çekilmesi | "bitti" haberi gelmezse sonsuza dek bekleme | sesin süresi + 5 sn |
| `pip show`, `icacls` | süresiz | 60 sn / 10 dk |

Takılan aracın kendisi durdurulamaz (Python iş parçacığı öldürmez); yalnız başkalarını engellemez. Mac/Linux'a özel komutlarda süre sınırı hâlâ yok.

## Döngü 10 (2026-12-23, dal `friday/evrim-10`) — denetim neyi görüyorsa araç da onu alsın

**Bulunan açık:** Yapay zekânın gönderdiği bilgiler araçtan hemen önce düzeltiliyordu, güvenlik denetimleri ise ham hâline bakıyordu.
`"clear"` yerine `["clear"]` gelince "silinsin mi?" sorusu hiç sorulmuyor, araç yine de siliyordu (yapılacaklar listesi, protokol, rutin).
Artık düzeltme en başta yapılır; bütün denetimler aracın alacağı sözlerin aynısını görür.

**Bozuk bilgiyle zorlama:** Bütün araçlar dış dünyaya kapalı ortamda 34.800 kez bozuk bilgiyle çağrıldı.
Python hatasıyla düşen farklı durum: önce 223, tek kapıdaki düzeltmeden sonra 2, onlar da giderildi. "belki" gibi bir söz artık "evet" sayılmaz.
Araçların dışarıya bağlanan kısımları bu denemede kapalıydı; oralardaki hatalar bu ölçümün dışındadır.

## Döngü 11 (2026-12-23, dal `friday/evrim-11`) — yarım cevap, boş hafıza demek değildir

Araçlar ve cihaz eşitlemesi, bozuk cevap veren sahte bir internetle denendi.

| Durum | Önce | Şimdi |
|---|---|---|
| GitHub "tamam" deyip dosyaları göndermezse (7 biçim denendi) | ortak hafıza boş sanılıyor, üstüne yalnız bu cihazın notları yazılıyordu; durum "bağlı" | hiçbir şey yazılmaz, durum nedeni söyler; bilgisayarda ve telefonda aynı kural |
| Telefon ortak hafızada bozuk bir dosya görürse | üstüne yazıyordu | dokunmaz (bilgisayar zaten dokunmuyordu) |
| Tek bozuk dosya (4 tür) | bilgisayarın bütün eşitlemesi duruyordu | yalnız o dosya atlanır |
| Hava sitesi sıcaklığı göndermezse | "şu an 0°C" (uydurma) | "alınamadı" |
| Site anlaşılmaz cevap verirse | `'list' object has no attribute…` | "site beklenmeyen bir yanıt verdi" |

Yarım cevap GitHub'da seyrektir; kaybın gerçekte yaşanıp yaşanmadığı bilinmiyor.
Sahte internete çıkabilen araç sayısı 8'di; anahtar ya da hesap isteyen araçlar bu ölçüme girmedi.

## Döngü 12 (2026-12-23, dal `friday/evrim-12`) — bu bilgisayardaki yabancılar

Friday'in açtığı bütün yerel sunucular incelendi (telefon paneli, web önizleme, Chrome köprüsü, Friday'in Chrome'u, Blender bağlantısı).

**Bulunan açık:** Bu bilgisayarın tarayıcısında açık olan herhangi bir site, telefon paneline "ben bu bilgisayarın ekranıyım" deyip kodsuz izleme izni
alabiliyordu; bu izin son konuşmaları ve Friday'in dediklerini gösterir, komut verdirmez. Artık isteğin Friday'in kendi sayfasından geldiği
(Origin ve Host) denetlenir. HTTPS'te sitenin buna ulaşması için tarayıcıda bizim sertifikanın daha önce kabul edilmiş olması gerekirdi.

| Yer | Önce | Şimdi |
|---|---|---|
| Web önizleme sunucusu | `Belgeler/FRIDAY` klasörünün tamamı (toplantı notları dâhil); modelin yazdığı sayfa okuyabilirdi | yalnız açılan site ya da oyun, dosya listesi yok, başka adla gelinmez |
| Telefon paneli adres listesi `/openapi.json` | herkese açık | kapalı |
| Uykuya dalan telefon | öteki telefonları bekletiyordu | 5 saniyede bırakılır, ötekiler hemen alır |
| Uydurma cihaz adları (ağdan) | sınırsız birikiyordu | en çok 30 |

Sağlam çıkanlar: Chrome köprüsü (eşleştirme sırrı ve Origin), Blender bağlantısı (anahtar). `/api/info` oturumsuz olarak bilgisayar adını, sürümü ve
Friday'in durumunu verir; cihaz bulma buna dayanır.

## Döngü 13 (2026-12-23, dal `friday/evrim-13`) — hatırlatıcı gerçekten çalıyor mu?

**Bulunan hata (main'de de var):** Hatırlatıcı, Friday kapalıyken çalsın diye küçük bir program yazıp Windows'un zamanlayıcısına verir. Bu programın
içindeki her hata satırı, o programda bulunmayan bir işlevi çağırıyordu; `plyer` kurulu değilse (kurulum listesinde yok) hiçbir şey göstermeden
çöküyordu. Denetim yalnız "görev kuruldu mu" diye baktığı için "çalışıyor" diyordu. Friday açıkken sesli söyleme ayrı bir yoldur ve çalışıyordu.

| Durum | Önce | Şimdi |
|---|---|---|
| Friday kapalıyken hatırlatma | hiçbir şey görünmüyordu | sen kapatana kadar duran bir pencere; ek paket istemez |
| Daha önce kurulmuş, günü gelmemiş hatırlatıcılar | çökecekti | Friday açılınca onarılır |
| Zamanı geçen görevler | zamanlayıcıda birikiyordu | kendiliğinden silinir (yalnız yeni kurulanlar) |
| "22:00–02:00 arası her 30 dakikada" | "zamanı geçti" denip kurulmuyordu | gece yarısını aşar |
| Sessiz saate denk gelen tek seferlik hatırlatma (rutin olarak, sessiz saate uyacak biçimde kurulmuşsa) | siliniyordu | sessiz saat bitince söylenir |
| Projede "29.02" | hata | sonraki artık yıl |

Tekrar kuralları 400 rastgele örnekte dakika dakika hesapla karşılaştırıldı: 0 fark. Denetim artık pencereyi de 2 saniye açıp deniyor.

## Döngü 14 (2026-12-23, dal `friday/evrim-14`) — sessizce ölmüş özellikler

Hatırlatıcı hatası, yutulan bir hatanın arkasında kalmış ölü bir özellikti. Aynı türden başkası var mı diye bütün kod tarandı.

**Bulunan (main'de de var):** YouTube videosu özetleme. Kullandığı kütüphane yeni sürümünde `list_transcripts` işlevini kaldırmış; kilitli sürüm
(1.2.6) de onsuz. Her video için "altyazı alınamadı" deniyordu. Testler işlevi taklitle değiştirdiği için, sistem denetimi de özetlemeyi hiç
denemediği için bunu görmüyordu. Düzeltildi; "altyazısı yok" ile "YouTube şu an vermedi" artık ayrı söylenir.

**Bir daha olmasın:** `tools/check_library_names.py`, kodun dış kütüphanelerden kullandığı her adın kurulu sürümde gerçekten bulunduğuna bakar ve
her PR'da Windows'ta ve Linux'ta çalışır. Linux'ta 71 kütüphane parçası tarandı; YouTube dışında eksik ad çıkmadı. Bu denetim adın varlığına bakar,
verdiği cevabın biçimine bakmaz.

Bu dal, WhatsApp dalının yeni commit'ini de içerir ("takip et" ve "rehberimi al" doğrudan çalışır). Orada bir boşluk kapatıldı: "takipte mi?"
sorusundan sonraki 25 saniye içinde söylenen "takip et" sessizce atlanıyordu. Kişi başına tek onay yalnız senin sözünle verilen işler içindir:
sen konuştuktan sonra okunan bir mesajdan ya da sayfadan çıkan yeni bir yazışma isteği yine sorulur.

Gerçek YouTube'dan altyazı alınmadı (bu ortamdan YouTube'a çıkılamıyor); deneme kütüphanenin gerçek sınıflarının kalıbıyla yapıldı.

## Döngü 15 (2026-12-23, dal `friday/evrim-15`) — senin gerçek dosyaların

Yutulan hatalar tarandı (programlama hatası çıkmadı), sonra Windows kapsam raporundan en az denenen kullanıcı özelliği seçildi: dosya işleyici.
Taklitsiz, gerçek dosyalarla 12 deneme yapıldı; 12'sinde de hata çıktı (main'de de böyle):

| Dosya | Önce | Şimdi |
|---|---|---|
| Eski Türkçe metin (Windows-1254) | ş, ğ, ı, ö, ü siliniyordu | aynen okunur |
| Word / PowerPoint | tablolar, gruplar ve notlar okunmuyordu | okunur |
| Eski `.doc`, bozuk ya da parolalı dosya | hata cümlesi belge sanılıp özetleniyordu | nedeni söylenir |
| Uzun PDF | ilk 50.000 harften sonrası atılıp "çıkardım" deniyordu | tamamı; özette bir kısmı okunduysa söylenir |
| Saydam resim → JPEG | hata, ya da siyah/renkli zemin | beyaz zemin |
| Telefonda dik çekilmiş foto | yan dönüyordu | görüldüğü gibi |
| Başında işaret olan JSON, bütün XML'ler | "geçersiz" | okunur |
| Aynı işlemi ikinci kez yapmak | önceki sonucun üstüne yazıyordu | yeni adla kaydeder |
| Arşiv açma | var olan dosyanın üstüne yazıyordu; kötü bir `.tar` klasör dışına yazabiliyordu | kendi klasörüne, dışarı çıkamaz |
| "Şunu İngilizceye çevir" (PDF, metin) | PDF'te "bilinmeyen işlem"; metinde istek kaybolabiliyordu | istek modele gider |
| Yüklenen kodu çalıştırma | sorulmadan çalışıyordu | sorulur; onaydan sonra değişen dosya çalışmaz |

## Son birleştirme (2026-12-23, dal `friday/hepsi`)

WhatsApp aramaları ve Telegram (#422, #423) bu turlarla birleştirildi. Birleşirken kapatılanlar: "acil dur" canlı aramayı da kapatır, çalarken ve
aranırken de durdurur, Telegram yazışmasını da sayar; onaylı bir kişiyi arama ve aramada söz iletme yalnız senin sözünle olur, okunan bir mesajdan
çıkarsa sorulur; "durumu ne?" sorusu ardından gelen komutu yutmaz.

## Döngü 16 — Üstüne konuşunca susmak ve denetimin doğru okuması (24.12.2026)

Kaynak: sahibinin bilgisayarında ilk ortak deneme ("ben konuşurken susmadı") ve sistem denetimi (11 hata, 26 uyarı).

**Susmaması.** Eski yankı ayırıcı, mikrofon bloğunu son 1,5 saniyede çalınan her şeyle tını olarak karşılaştırıyordu. Konuşma
bir saniyede bütün tınılardan geçtiği için insanın sesi de hep "FRIDAY'e benziyor" çıkıyordu; benzetim odasında yankıdan dört
kat yüksek konuşan biri bile fark edilmedi. `core/echo.py` yeniden yazıldı: çalınan ve duyulan ses aynı saate oturtulur,
gecikme ölçülür, o anda beklenen yankının üstünde kalan ses kişiye sayılır. Ses gerçek düzeyiyle (gece %55, kısılmış hali)
verilir. Karar öncesi biriken ses de gönderilir; cümlenin başı kaybolmaz.
Ölçüm (yapay Türkçe ses, benzetim odası): kendi yankısında 0 yanlış durma; yankı kadar yüksek sese 0,3–0,7 sn'de susma.
Sınır: yankıdan belirgin kısık konuşan biri yankılı odada geç ya da hiç duyulmayabilir. Gerçek odada henüz denenmedi.

**Yanlış kırmızılar.** FRIDAY penceresi önde değilken Windows kısayolları ona iletmez; tur 3 hata + 11 uyarı yazıyordu. Beş
katalog denemesi çalışan programın parçalarını geçici değiştiriyordu; aynı anda çalışan diğer işler araya karışıyordu (üç
hata) ve gerçek bir onay sorusu "hep evet" diyen sahte onaya denk gelebilirdi. Artık ayrı süreçte çalışırlar. Kapalı cihaz
uyarı değil "denenmedi"dir. Onay bekleyen yayın, onay bekleyen eklenti ve isteğe bağlı yardımcı hata sayılmaz.

**Yanlış yeşiller.** "NOT EXECUTED" cevabı "çalışıyor" sayılıyordu (Kesin hesap); TV yokken "TV'de gösterme çalışıyor"
deniyordu.

**Gerçek arızalar.** WhatsApp ve Telegram mesajı Chrome köprüsü bağlıyken sayfadan gider ve sohbette görülerek doğrulanır.
Microsoft Store'dan kurulan FreeLLMAPI uygulama kimliğiyle açılır. Kesin hesap nesne olarak gelen JSON'u kabul eder. Ödev
okuma, modelin cevabı sarma biçimine takılmaz. Kendi testleri birkaç süreçte yürür, süre dolsa da biten testler sayılır.
Tıklama efekti bütün uygulamaya kurulu Python süzgeciydi ve PyQt'yi izsiz çökertebiliyordu (test dosyasında 15/15); artık
yalnız pencereyi izler (0/15).

## Döngü 17 — Denetimde olmayan her şey denetime (24.12.2026)

Sahibinin isteği: "sistem denetiminde olmayan her şeyi ekle, sonra denetimde olan her şeyi geliştir."

**Önce ölçüldü.** Denemeler çalışırken her araç çağrısı ve FRIDAY'in kendi kodundan ilk kez başlayan her işlev yazılır
(`core/audit_cover.py`; Python 3.12+ `sys.monitoring`). Döngü başında araçların 807 işleminden 360'ı deneniyordu (sayım
kabaydı; temiz sayımla toplam 689) ve kod dosyalarının kaçının çalıştığı bilinmiyordu.

**Şimdi.** 689 araç işleminin hepsi denenir. Denemelerde çalışabilecek bütün kod dosyaları en az bir denemede gerçekten
çalışır; çalışamayan 18 dosya (Blender'ın içinde, ekran kartıyla, yalnız Windows'ta çalışan ve denetimin kendi parçaları)
nedeniyle birlikte `NOT_HERE` listesindedir. İşlevlerin yarıdan biraz fazlası çalışır; "dosya çalıştı" o dosyadaki her satır
denendi demek değildir. Telefon sayfasının 40 aracı gerçek Chrome'da, beş cihaz türünde ve internetsiz denenir. Telefon
panelinin 16 adresi yabancıya kapalı mı diye gerçek ağ katmanından yoklanır. Katalog 219 satırdan 241'e, 28 bölümden 30'a
çıktı. Yeni bir araç, işlem ya da dosya denemesiz eklenirse `tests/test_trials.py` düşer. Denetimdeki "Denetimin kapsamı"
satırı denenmeyeni adıyla söyler.

**Bulunan ve düzeltilen arızalar.** "Evi modelle", "cepheyi renderla", "planı ölçülendir", "müziği duraklat", "maili yanıtla"
sohbet sanılıyor, araç "sen istemedin" diye geri çevriliyordu. Dosya araması 500 klasörden sonra durup "yok" diyordu; artık
süreyle durur, yarım kaldıysa söyler, Türkçe harf farkına bakmaz. Türkçe harfli ve Latin olmayan takip konuları birbirine
karışabiliyordu. Sessiz ses kaydı "yazıya döküldü" diye kaydediliyordu. YouTube'un kaldırdığı gündem sayfası yerine açılış
sayfasının videoları "gündem" diye okunabilirdi. Bilgisayarın ham hata sözleri ("[WinError 32]…") artık yapılacak işi söyleyen
Türkçe cümleye çevrilir. Arayüz turu yavaş açılan pencereyi bir kez arayıp vazgeçiyor, öylece bekleyebiliyordu. Boş GitHub
yayın isteği için onay penceresi çıkıyordu; yeniden başlatma, kapatma ve Wi-Fi onayları İngilizceydi.

Yeni yetenek öğrenme, yalıtımlı bilgisayarda hiç denenmiyormuş; artık araç yazılır, onaysız çalışmadığı ve onaydan sonra doğru
sonuç verdiği görülür. Denemeler birkaç süreçte yan yana yürür (iki çekirdekte 120 → 48 saniye, üç süreçle).

**Denenemeyen.** Denemeler sahte servislerle ve bu bilgisayarın dışına kapalı çalışır: gerçek WhatsApp, Telegram, Composio
hesabı, gerçek mikrofon ve oda, gerçek TV ancak sahibinin bilgisayarında doğrulanır.

## Döngü 18 — Denetimdeki her özellik, evde söylendiği sözlerle (24.12.2026)

Sahibinin isteği: "sistem denetimindeki bütün özellikleri güçlendir."

**Yöntem.** Denetim "çalışıyor mu" diye soruyor ve düzgün parametre veriyordu. Bu döngüde araçlara bir insanın söyleyeceği
sözler verildi ("yarın akşam sekizde", "iki metre seksen", "ikinciyi sil", "Ahmet'e") ve cevaplar tek tek okundu.

**En önemli bulgu.** Sorunun bir şeyi değiştirmesini önleyen kapı, yalnız bakan araçları da durduruyordu: "bu ay ne harcadım",
"günüm nasıl geçti", "bu merdiven kaç basamak olur", "haberlerde ne var" gibi 59 sorudan 49'u "yapılmadı" diye dönüyordu.
Şimdi hepsi cevap verir; aynı sorular yine hiçbir şeyi silmez, göndermez, kapatmaz. "Ahmet'e yaz geç kalıyorum" sohbet
sanılıyordu, artık istek.

**Söylendiği hâliyle yanlış iş yapanlar (düzeldi).**
- "Kesitleri göster", "ön cepheyi aç" zemin kat planını açıp "ekranda" diyordu. Olmayan projenin adı söylenince son projeyi değiştiriyordu.
- "Çay prizini yarın sabah 8'de kapat" zamanı anlamayıp hemen kapatıyordu.
- Telefonda güvenlik kamerası "hayır" yazısını açık sayıyordu.
- Kod yardımcısı uzun dosyanın ilk 6.000 harfini iyileştirip dosyanın yerine yazıyordu; ekrandaki parçayı bütün dosyanın üstüne kaydedebiliyordu.
- "20 dolar" 20 TL yazılıyordu. "2 dakika ileri" 2 saniye sayılabiliyordu. "Karanlık moda geç" ikinci kez söylenince aydınlatıyordu.
- Olmayan bir adım söylenince 6 araç yine de iş başlatıyordu ("adım" sözü ekranı kısıyordu).
- Pafta üstünde KORIDOR, MERDIVEN yazıyordu; artık KORİDOR, MERDİVEN.
- Telefon uygulaması iki Mehmet'ten birini sormadan arıyordu; artık sorar (Alıcı 6.5).

**Yeni ortak parçalar.** `core/turkish.py` gün, saat, süre, sayı, ölçü, sıra ve adları bir kez okur, bütün araçlar kullanır;
`web/turkish.js` telefonda aynısını yapar ve bir test ikisini karşılaştırır. Emin olmadığında hiçbir şey uydurmaz, araç
sorar. `core/places.py` gerçek Masaüstü ve Belgeler'i (OneDrive'a taşınmışsa da) ve dosyayı adıyla bulur.

**Yeni yapılabilenler.** Hatırlatmalar listelenir ve sözle iptal edilir: pencere, sesli kopya ve öbür cihazlardaki birlikte
kalkar. Oda ışığına ad verilir, rengi söylenir, azar azar kısılır, "geri al" eski ışığı getirir. "Akşam sekize kadar sessiz
ol". Birkaç pafta yan yana görünür. m², dönüm (Türkiye ve Kıbrıs ayrı), kN, MPa çevrilir.

**Denetime eklenen.** 241 satır 247 oldu. Olmayan adım (95 araç), evde söylenen sözler ve sorulan sorular artık denetimin
kendi denemeleridir; telefonun denemesi 67 istekten 81'e çıktı.

**Denenemeyen.** Gerçek oda ve mikrofon, gerçek ampul, gerçek WhatsApp ve Telegram, telefon uygulamasının yeni sürümü,
OneDrive'a taşınmış gerçek Masaüstü: sahibinin evinde birlikte denenecek.

## Döngü 19 — Sözden sonuca bütün yol, ve işlerin ters gittiği anlar (24.12.2026)

Sahibinin isteği: "sistem denetimindeki her şeyi güçlendir, iyileştir, sağlamlaştır."

**Yöntem.** Araçlar tek tek değil, gerçek konuşma yolundan geçirildi: söz, modelin çağrısı, kapılar, ekrandaki soru, sözlü
"evet", sonra söylenen. Ardından işleri bozan şeyler verildi: bozuk kayıt, yarım dosya, cevap vermeyen servis, aynı anda gelen işler.

**En önemli bulgular (düzeldi).**
- "Evet" dedikten sonra çoğu işin sonucu söylenmiyordu, yalnız günlüğe yazılıyordu: takvim okunuyor, disk temizleniyor, FRIDAY susuyordu.
  Şimdi sonucu söyler, ekranda "hayır"a basılınca da bilir. İşinin ortasında soran ajanlar kendi raporunu verir.
- Yapılamayan iş ekranda yeşil tik alıyordu ("Kur alınamadı", "açılamadı") ve FRIDAY bundan yanlış ders çıkarıyordu
  ("İzmir olmadı, Ankara oldu"). Artık başarısızlık başarısızlık olarak görünür; internet kesintisi ders olmaz.
- "Çayı durdur" sözü yanlış alan adıyla gelince bütün sayaçları durdurabiliyordu. Değer doğru alana taşınır; taşınamazsa hiçbir şey silinmez.
- "Sakın silme", "hayır, gönderme" sözünün ardından gelen silme ve gönderme çağrısı durdurulur.
- Bir cihazın ortak hafızaya yazdığı tek bozuk satır, bütün cihazların komutunu ve hatırlatıcısını durduruyordu. Artık her parça ayrı.
- Telefon sayfası cevap vermeyen isteği sonsuza dek bekliyordu (Wi-Fi'den mobile geçince) ve bozuk bir hatırlatıcı kaydıyla hiç açılmıyordu.
- Aynı anda kurulan iki hatırlatıcı aynı numarayı alabiliyor, yalnız sonuncusu kalıyordu (odak turları böyle kuruluyor). Aynı saniyede
  yazılan iki şantiye notundan biri de kayboluyordu.
- Sunucudaki ikinci FRIDAY'in dosya listesi eksikti, kurulumu duruyordu. Bir test onu artık yalnız kendi dosyalarıyla başlatıp kullanıyor.

**Üstüne konuşma.** Yeniden açılınca ilk bir buçuk saniye ölçmeye gidiyordu ve ilk cümle kesilemiyordu. Mikrofon, hoparlör ve ses
düzeyi aynıysa odayı hatırlar: üretilmiş sesle ilk cümle yarım saniyede kesildi. Gerçek odada denenmedi.

**Yeni ortak parçalar.** `core/statefile.py: fit` kayıtlı veriyi beklenen biçime getirir, bozuk satırı atlar, sağlamları okur (18 yer
kullanıyor; denemede çıkan 581 ayrı çökme biçiminden araçlarda kalan yok). `core/file_health.py` açılmayan dosyanın nedenini söyler: boş, yarım, parolalı, uzantısı yanlış.
`web/steady.js` telefonda isteklere süre koyar ve deposunu güvenle okur. Kendi notlarını silmeye sözlü "evet" yeter; kapatma, program,
paket, izin ve para yine ekrandan onaylanır.

**Geri al.** Silinen dosya "geri al" deyince Windows'ta dönmeyebiliyordu: uzantılar gizliyken kutu dosyayı uzantısız gösterir, aranan ad
tutmuyordu. `core/trash.py` kutunun kendi kaydını okur, dosyayı yerine getirir; orada yenisi varsa yanına koyar. Fazla kopyaların
silinmesi de artık geri alınır.

**Denetime eklenen.** 247 satır 254 oldu; beş yeni deneme: bütün konuşma yolu, bozuk kayıt, açılmayan dosya, bozuk depolu telefon, çöp kutusundan dönüş.

**Denenemeyen.** Gerçek oda ve mikrofon, gerçek hesaplar, gerçek cihazlar: sahibinin evinde birlikte denenecek.

## Döngü 20 — Gözle bakarak (24.12.2026)

Sahibinin isteği aynı: "sistem denetimindeki her şeyi güçlendir, iyileştir, sağlamlaştır."

**Yöntem.** Bu kez sonuçlara bakıldı: çizilen paftalar, kurulan modeller, yazılan belgeler, bilgisayarın her penceresi, telefonun ve
televizyonun her sayfası resme dökülüp tek tek incelendi; dosyalar başka programların okuyucularıyla (ifcopenshell, ezdxf,
LibreOffice, Blender 5.3) açıldı. Testlerin yeşil dediği yerlerde gözün hemen gördüğü hatalar çıktı.

**En önemli bulgular (düzeldi).**
- **Evdeki telefon paneli kullanılamıyordu.** Bilgisayarın telefona verdiği sayfada konuşma penceresi hep açık duruyor, düğmelerin üstünü
  örtüyor ve kapanmıyordu. Üstte "tüm sistemler çevrimiçi" yazısı, bilgisayara ulaşılamazken de duruyordu. İkisi de düzeldi.
- Telefon sayfasında her pencere yarım ekran sağdan fırlayıp yerine sıçrıyordu; artık ortada açılıyor.
- 1366 × 768 ekranda bağlantı ağındaki uygulamalar birbirinin "bağla" yazısını örtüyor, "ANA EKRAN" düğmesi "ANA EKRA" okunuyor, motor
  kartlarının açıklaması yarıda kesiliyor, "Konumumu bul" yazısız bir çizgiye iniyordu. Arayüz turu artık sığmayan yazıyı kendisi bulur.
- Blender görüntülerinde güneş evin arkasından geliyordu: ön cephe hep gölgede, gölgeler gökyüzüyle ters. Yapraklar top yığınıydı, çim tek
  renkti. Güneş öne alındı, yapraklar tek tek, çim ve ağaç kabuğu gerçek ölçüsünde.

**Mimari.** Her iç duvarın ortasına bir kapı konuyordu: merdivene açılan, duvar birleşimine denk gelen, yatak odasını mutfağa bağlayan
kapılar. Artık kapılar girişten içeri doğru planlanıyor: köşeye, duvara yaslanarak, merdivenden uzağa. "Banyo kapısı sürgülü olsun",
"WC kapısını kaldır" gibi sözler modelsiz uygulanır, olmayacak kapının nedeni söylenir. Yalnız başka odadan girilen oda bildirilir ve yeni
planda bir kez daha düzelttirilir. Model cevap vermezse plan sözdeki ölçü, kat ve oda sayısından kurulur (3553 ölçüde denendi); eskiden
"6×8 metre ev" 20×11 metre villa çiziliyordu. Paftalarda oda adları boş yere yazılır, kesit çizgisi bakış yönünü gösterir, kesit merdiven
kolundan geçer, arka görünüşte ön balkon görünmez, PDF basıldığı ölçeği ve doğru sayfa sayısını söyler. Eski projelerin kapıları
kullanıcı kapıdan söz edene kadar yerinde kalır.

**İçeriden görünüş.** Odaların içine bakılınca ayrı bir hata yığını çıktı: tuğla evin yatak odası da tuğlaydı, tavanı ve yerleri ham
betondu, kamera mutfakta tezgâha sırtını dönüyordu, üst kattaki oda istenince zemin kat çiziliyordu, merdivenin ve pencerelerin üst üste
binen yüzleri siyah çıkıyordu, ahşabın damarı masanın ucunda benek oluyordu. Dış duvarların içi artık sıvalı, her evde döşeme, tavan sıvası ve
süpürgelik var; mobilyanın kapağı, kulpu, yastığı, halısı yerinde; banyoda duvar seramiği, içi boş küvet ve lavabo, duş ve batarya var; kamera odayı en iyi gösteren yerden bakar. "Salonu içeriden göster",
"kuş bakışı", "akşam ışığında arkadan" sözleri modelsiz uygulanır, bina değişmez ve cevap olarak o görünüşün resmi gelir (eskiden dört yandan
küçük resim geliyordu). "Salon mutfak" tek mekânına yalnız mutfak konuyordu, artık koltuk ve televizyon da var; buzdolabı küçük mutfakta da
unutulmaz.

**Belgeler.** Word dosyaları Amerikan kâğıdıyla ve İngilizce denetimiyle açılıyordu (her Türkçe sözün altı kırmızı); artık A4 ve Türkçe. Excel
listeleri tek sayfaya sığarak basılır, "=" ile başlayan yabancı metin formül olmaz. Sunumda kalan tek madde ayrı slayda düşmez, pafta
kendi adını taşır. PDF'ten Word'e satırlar paragraf olur. IFC dosyası şema denetiminden sorunsuz geçti.

**Denetime eklenen.** 254 satır 259 oldu; altı yeni deneme: iç kapılar, sözden plan, istenen görünüş, evdeki panel, telefon
pencereleri, su terazisi. Pencere denemesi sığmayan yazıyı da arıyor.

**Denenemeyen.** Gerçek oda ve mikrofon, gerçek hesaplar, gerçek cihazlar: sahibinin evinde birlikte denenecek.

## Döngü 21 — Gerçek odaların sesi (24.12.2026)

Sahibinin isteği sürüyor. İlk ortak denemedeki şikâyet "ben konuşurken susmadı" idi; düzeltmesi o güne kadar yalnız üretilmiş sesle
ölçülmüştü. Bu kez başkalarının gerçek cihaz ve odalarda yaptığı açık kayıtlar kullanıldı.

**Kaynaklar** (yalnız ölçmek için indirildi; dört kısa şıklatma dışında hiçbiri depoda değil): Microsoft AEC Challenge (38 cihaz, 11 dakika
yankı, 20 kişi FRIDAY'in yerindeki sesin üstüne konuşuyor), ESC-50 (20 tür ev sesi, 160 kayıt), OhSnap (MIT; dört kişinin 440 parmak şıklatması).

**Üstüne konuşunca susmak.**

| | laptoptaki sürüm (main) | #427'deki düzeltme | bu döngü |
|---|---|---|---|
| 20 kişiden fark edilen | 2 | 20 | 20 |
| ilk 1 saniyede susan | 1 | 16 | 18 |
| kimse konuşmadan susma | 0 | dakikada 1,7 | dakikada 0,5 |
| yanında yazı yazılınca susan oda | ölçülmedi | 14 / 17 | 1–4 / 17 |

Bulunanlar: klavye, yağmur, su sesi onu susturuyordu; Windows mikrofonu kendiliğinden açınca kendi sesini yabancı sanıyordu; gürültülü odada
yankıyı olduğundan yüksek öğrenip insanı duymuyordu. Karar anında iki soru eklendi: "bu bizim sesimizin yükselmişi mi?", "bu bir insan mı?".
Elektrik süpürgesi, siren, gülme, kapı gıcırtısı onu hâlâ susturabilir; yankıdan çok kısık konuşan kişi geç duyulur.

**Uyku.** "Uyu" dedikten sonra parmak şıklatması bekleniyordu, ama klavye dakikada yaklaşık 100, yanında konuşmak 16 kez uyandırıyor, gerçek
şıklatmaların ise beşte biri duyuluyordu: uyku pratikte çalışmıyordu. Algılayıcı baştan yazıldı: kayıtlarda şıklatmaların %86'sı ilk seferde
duyuluyor, yazı yazmak uyandırmıyor, konuşma yaklaşık dört dakikada bir. Ağırlıklar bu kayıtlara göre ayarlandı; sahibinin odasında denenmedi.

**Uzun süre açık kalmak.** Ayar pencereleri her açılışta arkada gizli bir kopya bırakıyordu. Artık bellek 29 pencere onar kez açılıp kapanınca
da aynı kalıyor (166 MB). FRIDAY'in Chrome günlüğü sınırsız büyümüyor.

**Güncelleme provası.** Laptoptaki sürüm (`d8b66e5`) ayrı bir klasöre kuruldu, içine hafıza, ayar, teslim, gider, alışkanlık, rölöve, kart, kaynakça,
rutin ve mimari proje yazıldı; kendi güncelleyicisiyle bu dala geçirildi. 22 okumanın hepsi aynı bilgiyi verdi (yalnız sessiz modun cümlesi artık bitiş saatini de söylüyor), pencere açıldı,
eski mimari proje yeni sürümle düzenlenebildi.

**Gelen modeller.** Revit ve ArchiCAD'den çıkmış 18 gerçek IFC okundu, sayılar başka bir okuyucuyla karşılaştırıldı. 480 kanallı mekanik modele
"eleman yok" deniyor, 3680 donatı ve makas kirişleri sayılmıyordu; artık tesisat, donatı ve profiller sayılır, tanınmayan tür söylenir. Duvar, kapı ve
pencerede yazılı yangın dayanımı, dış / iç, taşıyıcı ve U değeri okunur; iki sürüm karşılaştırılınca bunların değişmesi de görülür (yangın
dayanımı eklenmiş gerçek dosyada eskiden "fark yok" diyordu).

**Denetime eklenen.** 259 satır 261 oldu: uyku ve şıklatma, gelen modelde yazılı özellikler. Yankı denemesi artık klavyeyi ve kendini açan mikrofonu da deniyor.

**Denenemeyen.** Sahibinin kendi odası, mikrofonu ve parmak şıklatması.

## Döngü 22 — Başkalarının dosyaları (25.12.2026)

Sahibinin isteği sürüyor. Belge araçları o güne kadar çoğunlukla kendi yaptığımız düzgün dosyalarla denenmişti. Bu kez iki açık projenin deneme
dosyaları kullanıldı: pdf.js (1134 PDF) ve Apache POI (yaklaşık 1300 Word, Excel ve PowerPoint dosyası; bozuk ve kasıtlı zararlı olanlar dahil).
Yalnız ölçmek için indirildi, hiçbiri depoda değil. Karşılaştırma LibreOffice, openpyxl ve Excel'in dosyada bıraktığı sonuçlarla yapıldı.

| | main | bu döngü |
|---|---|---|
| PDF: 92 farklı dosyada doğru okunan sözcük / doğru sırada olan | %71 / %62 | %88 / %77 |
| Word (.docx): LibreOffice'in gördüğü sözcüklerden okunan (dosya başına ortalama) | %83 | %96 |
| PowerPoint (.pptx): aynı ölçü | %79 | %90 |
| .doc | okumuyordu | %98 (133 dosya) |
| .xls | okumuyordu | aynı tablonun .xlsx'iyle 3576 hücreden 3520'si aynı; kalanı içeriği farklı kaydedilmiş dosyalar |
| .xlsx | openpyxl ile | 1.126.511 hücrenin 1.126.463'ü openpyxl ile aynı, yaklaşık yarı sürede; onun açamadığı 10, boş gördüğü 6 dosya da okunuyor |
| Sonucu dosyada olmayan formül | boş görünüyordu | Excel'in sonuçlarıyla denenen 22.882 formülün 22.845'i aynı |

**PDF.** İki sütunlu makalelerde satırlar birbirine karışıyor, sözcükler bitişiyordu. Artık Chrome'un da kullandığı okuyucu (PDFium) okuyor.
Doldurulmuş formdaki yanıtlar, işaretli kutular ve sayfaya bırakılan notlar (öğretmen düzeltmesi gibi) hiç görülmüyordu; artık görülüyor. PDF'teki
tablolar Excel'e sayı olarak, Word'e tablo olarak geçiyor; tablo yoksa dosya yapılmıyor, yalnız ilk 80 sayfaya bakıldıysa söyleniyor. İçinde bozuk
yer olan dosyada birleştirme ve küçültme kütüphanenin İngilizce hatasını veriyordu; önce onarılmış kopyayla yeniden deneniyor, olmazsa ne yapılacağı söyleniyor.

**Office.** Word'ün kendi çizdiği madde numaraları ("Madde 4"), dipnotlar, yorumlar, metin kutuları ve içerik denetimleri; sunumda grafik sayıları ve
konuşmacı notları okunmuyordu. .doc, .xls, .ppt, .odt, .ods, .odp ve .rtf artık Office kurulu olmadan okunuyor; eklenen paket yok. Uzantıya değil içe
bakılıyor (bankaların ".xls" dediği çoğu zaman web sayfası).

**Tablo.** Başlık satırı ilk satır sanılıyordu; üstünde "Keşif özeti" yazan listede sütun adları kayboluyordu. Sondaki "Toplam" satırı da toplanıyor,
sonuç iki katı çıkıyordu. Öbür sayfaların varlığı söylenmiyordu. Üçü de düzeldi. FRIDAY'in kendi yazdığı gider ve metraj dosyaları geri okununca
toplamlar boştu (formülü yazan program sonucu yazmaz); artık hesaplanıyor, bilinmeyen formül olduğu gibi gösteriliyor. CSV artık Türkçe Excel'in
beklediği gibi ";" ve ondalık virgülle yazılıyor.

**Belge karşılaştırma.** Araya bir madde girince sonraki bütün maddeler "değişmiş" sayılıyordu; artık yalnız numarası değişenler ayrı satırda.

**Dayanıklılık.** Gerçek dosyalar rastgele bozularak 273.000 kez okutuldu: çökme ve takılma yok, hepsi ya okundu ya da nedeni Türkçe söylendi.

**Denetime eklenen.** 261 satır 266 oldu.

**Sınırlar.** Eski .doc'ta otomatik madde numaraları okunmaz. İkili Excel (.xlsb) okunmaz, söylenir. PDF tablosu çizgisiz ve düzensizse kaçabilir;
sayılar asıl belgeyle karşılaştırılmalı. Belgelerim dizini PDF ve Office dosyalarını bir kez yeniden okuyacak (eski okuyuşlar silinir).

## Döngü 23 — Web sayfaları ve fotoğraflar (25.12.2026)

Aynı yöntem iki işe daha uygulandı: internetten okunan sayfalar (Mozilla Readability'nin 130 gerçek sayfası) ve resimler (Pillow'un 720 deneme
resmi). Yalnız ölçmek için indirildi, depoda değil.

| | main | bu döngü |
|---|---|---|
| Sayfanın asıl yazısından bulunan sözcük | %94 | %99 |
| Okunanın asıl yazı olan bölümü | %84 | %94 |
| İkisinin dengesi (F1) | 0,86 | 0,96 |
| Ajanın kendi sayfa okuyucusu (F1) | 0,77 | aynı okuyucuyu kullanıyor |
| Açılabilen 670 resimden altı işin hepsini yapan | 589–670 | 670 |

**Sayfalar.** Sunucu harf türünü söylemeyince (küçük belediye ve kurum sitelerinde sık) "başvuru" "baÅŸvuru" oluyordu. Bütün sayfası tek bir form
olan resmî siteler boş okunuyordu. Birkaç haber kutusu olan sayfada yalnız ilk kutu okunuyordu. Tablo satırları dağılıyor, "m²" "m 2" oluyordu. Artık
yazının nerede olduğuna bakılıyor; yazar ve tarih de okunuyor, kaynakça künyesine geçiyor (yalnız sayfa bir kişi adı veriyorsa). Duyuru gibi
yalnız bağlantı listesi olan sayfa eksiksiz okunuyor. Sayfa takibi yeni okuyucuyla ilk bakışta eski kaydı yenileyecek; bunu "değişti" diye bildirmeyecek.

**Resimler.** `.tif`, `.jfif`, `.avif` ve `.heic` tanınmıyordu. Renk notu düşürülüyor, telefon fotoğrafları soluk çıkıyordu. Taramanın dpi'ı kayboluyordu.
Küçültülen resim büyük çıkınca da "sıkıştırıldı" deniyordu. Hepsi düzeldi. Fotoğrafın çekildiği gün, saat, makine ve yer okunuyor. SVG çiziliyor. HEIC (iPhone)
açılamıyor; nedeni ve ne yapılacağı söyleniyor.

**Kroki ve ödev.** Yan çekilmiş kroki modele yan gidiyordu; artık dik gidiyor, büyük tarama geri çevrilmeyip küçültülüyor. Ödev ya da ihtiyaç programı artık
.doc, .rtf, .odt, Excel ve sunu olarak da verilebiliyor (önceden .rtf kodlarıyla birlikte gidiyordu).

**Denetime eklenen.** 266 satır 268 oldu.

**Sınırlar.** Uzun yorum listeleri ve foto galerileri bazen yazıya karışıyor. Betikle kurulan sayfalar, yazıyı veri olarak taşımıyorsa tarayıcı ister.

## Döngü 24 — Arşivler ve söylenen saat (25.12.2026)

**Arşivler.** Windows'un Türkçe zip'lerinde dosya adları eski DOS harfleriyle yazılır; "Ödev çizimi" açılınca "ôdev ‡izimi" oluyordu. Artık doğru okunuyor
(adı yanında yazan, UTF-8 ve Windows-1254 yazan zip'ler de). Parolalı zip'te parola soruluyor, yanlışsa söyleniyor. .7z ve .rar; 7-Zip, WinRAR ya da Windows'un
kendi tar'ı hangisi varsa onunla açılıyor, hiçbiri yoksa kurulum komutu veriliyor (denetimdeki "kurulacaklar"a da eklendi). Yarım ya da bozuk arşivden yarım
klasör bırakılmıyor. Klasörün dışına çıkmak isteyen tek bir ad varsa hiçbiri açılmıyor (önceden o dosya sessizce atlanıyordu). libarchive'ın 410 kadar
deneme arşivi denendi: dışarı çıkan dosya ve çevrilmemiş hata yok; bu bilgisayardaki 7-Zip RAR açmadığı için .rar yalnız listelemeyle denendi.

**Söylenen saat.** 79 farklı söyleyiş denendi, 16'sı anlaşılmıyordu; ikisi yanlış anlaşılıyordu: "pazar akşamı 8'de" sabah 8, "cumartesi gecesi 11'de" sabah 11
kuruluyordu. Hepsi düzeldi; "yarın 10 gibi", "ayın 30'unda", "yarın bu saatte", "ondört otuzda" da anlaşılıyor. Telefon aynı kuralları kullanıyor.

**Küçükler.** IFC olmayan dosyada araç "error" yerine neden okuyamadığını söylüyor.

**Denetime eklenen.** 268 satır 269 oldu.

## Döngü 25 — Arsa, çizim, kayıt ve rehber (25.12.2026)

**Arsa yazıldığı gibi.** Ödevde ya da imar durumunda yazan kenar, çekme, TAKS, KAKS, yükseklik ve kat sayısı artık sözden hesapla okunuyor (66 farklı
söyleyiş doğru). Model kendi okuduğunda yanılırsa yazan rakam geçerli oluyor ve düzeltme söyleniyor. Yalnız alanı bilinen arsaya kenar uydurulmuyor,
odanın ölçüsü arsa sanılmıyor.

**Başkasının DXF çizimi.** Önceden okunamıyordu. Artık AutoCAD olmadan katmanlar, kapalı alanlar, ölçüler, yazılar okunuyor, resmi çiziliyor; "bu arsaya ev
tasarla" denince parselin köşeleri çizimden ölçülüyor. Üç açık kaynak projenin 1.811 deneme çiziminde ezdxf'le karşılaştırıldı: nesne türleri 1.795'inde
aynı, 637 kapalı alanın hepsi aynı, 127 ikili dosyanın hepsi yazılı hâliyle aynı. Çizimler "belgelerime sor" ile de aranıyor. DWG okunmuyor; ne yapılacağı
söyleniyor. FRIDAY'ın kendi DXF'inde "→" gibi işaretler "?" oluyordu, düzeldi.

**Ses ve video.** "1:20'den kes" en yakın ana kareden başlıyordu; artık tam yerinden. Olmayan bir yer istenince boş dosya için "kaydettim" deniyordu; artık
her sonuç açılıp bakılıyor. Eski biçimdeki videolar küçültülürken hata veriyordu. "WhatsApp'a sığsın" gibi boyut söylenebiliyor. Uzun kayıt yazıya
parça parça, saatiyle dökülüyor; modelin veremediği bölüm söyleniyor; sessiz kayıt modele hiç gitmiyor (model sessizlikten söz uydurabiliyor). Takılan
ffmpeg bırakılıyor, "dur" deyince duruyor. x264'ün iki geçişli kodlaması bu bilgisayarda bir dosyada sonsuza dek durduğu için kullanılmadı.

**Numara ve rehber.** "+90 (0)532…", "dahili 12", iki numara bir arada, kopyalanınca gelen görünmez işaretler yanlış numara yapıyordu. Yaklaşık 58.000 yazılış
denendi (öteki ülkelerinkiler Google'ın numara kitaplığından), hepsi doğru. Eski telefonların, Outlook'un (Türkçe de) ve iPhone'un rehber dosyaları okunuyor; faks alınmıyor.

**Denetime eklenen.** 269 satır 273 oldu.

**Sınırlar.** DXF'te birden çok çizgi parsel olabilecekse hiçbiri seçilmiyor, soruluyor. Yazıya dökmenin Türkçe doğruluğu gerçek kayıtla ölçülmedi (Gemini
anahtarı evde).

## Döngü 26 — Takvim, iş programı ve kaynakça (25.12.2026)

**Yeni: tatil ve iş günü.** "Kurban bayramı ne zaman", "mart sonuna kaç iş günü var", "20 iş günü sonra" artık hesapla cevaplanıyor. Türkiye'nin 2024–2032
tatilleri `holidays` kitaplığıyla gün gün aynı; 2026 ve 2027 bayramları Diyanet'in yayımladığı takvimden. 2028–2032 önceden hesaplanmış tarihler; araç bunu
söylüyor. KKTC'nin kendi tatilleri de var. Teslim planı arada kaç iş günü ve hangi tatil olduğunu yazıyor.

**Yeni: iş programı.** "Kazı 5 gün, sonra temel 10 gün, 7 gün priz beklesin" sözünden günler, hangi gecikmenin bitişi kaydıracağı ve Excel çubuk çizelgesi
çıkıyor; pazarlar ve bayramlar atlanıyor. 1.500 rastgele programda 6.705 işin payı tek tek denendi: payı kadar kaydırılınca bitiş değişmedi, bir gün fazlasında
değişti. Yanlış yok.

**Söylenen gün.** 113 söyleyişten 45'i anlaşılmıyordu: "martın biri", "yirmi üç nisan", "ay sonunda", "ocağın ilk pazartesisi", "iki hafta sonra salı", "bayramdan
sonra". Hepsi okunuyor; telefon 20.226 sözde bilgisayarla aynı cevabı veriyor. "Hafta sonu", "ocak ortası" gibi tek bir gün olmayan sözde yine soruluyor.

**Kaynakça.** 600 uydurma kayıt APA'nın resmî biçim dosyasıyla karşılaştırıldı. "J.R." adının ikinci harfi düşüyordu, üç editör arasında "ve" yoktu, cildi
olmayan derginin sayısı bitişik yazılıyordu. Kalan üç fark, yazarı olmayan bölümde editörün başa alınması. Aynı soyadlı iki yazar metin içinde ayrılıyor.

**Güneş ve çizimler.** Güneşin yeri NREL'in hesabından en çok 0,014° farklı (4.000 deneme). Doğuş ve batış beş dakikalık adımla söyleniyordu; artık dakikasıyla.
FRIDAY'ın kendi DXF ve IFC'si dış denetleyicilerden (ezdxf, ifcopenshell) hatasız geçti.

**Denetime eklenen.** 273 satır 275 oldu.

## Döngü 27 — ffmpeg gerçek Windows'ta, sayılar ve para (25.12.2026)

**ffmpeg.** Windows denemesinde ffmpeg kurulu olmadığı için kesme ve küçültme testleri orada atlanıyordu; ayrı bir Windows denemesi eklendi ve ilk
çalışmada gerçek bir hata çıktı: "dur" denince ya da ffmpeg takılınca yalnız başlatıcı kapanıyor, asıl program yazmaya devam ediyor, araç da cümle yerine hata
veriyordu. Artık ikisi birden kapanıyor, Windows'un bir an daha tuttuğu dosya bekleniyor.

**Sayı ve para.** Bitişik yazılan sayılar ("binbeşyüz", "5bin") okunmuyordu. 21.451 yazılış bilgisayarda ve telefonda aynı ve doğru. Gider defterinde 63
söyleyişten 15'i anlaşılmıyordu ("150 lira 50 kuruş", "850 Türk Lirası", "yaklaşık 500 lira"); hepsi okunuyor. "500-600", "100 küsur" gibi belirsiz tutar yine soruluyor.

## Döngü 28 — Başkalarından gelen öteki dosyalar (25.12.2026)

**Uydurma kapatıldı.** Tanımadığı her dosyayı (Revit, SketchUp, bozuk ya da ikili dosya dahil) yazı sanıp modele gönderiyordu; model de içinde ne olduğunu
uyduruyordu. Üstelik cevabı "dışarıdan gelen metin" diye işaretlenmiyordu. Artık yalnız gerçekten yazı olan dosya modele gidiyor, cevabı işaretleniyor.
Bilinen 60 kadar dosya türü adıyla söyleniyor: hangi programın, hangi sürümüyle kaydedilmiş, gönderenden ne istenmeli. Revit, SketchUp ve DWG'nin içindeki küçük resim çıkarılıyor (denenen
8 Revit ve 13 SketchUp dosyasının hepsinde, 168 DWG'nin 126'sında resim bulundu; kalanlarda ya resim yok ya sürüm eski).

**Yeni: tapu parseli haritadan.** TKGM Parsel Sorgu'nun ya da Google Earth'ün KML / GeoJSON dosyasından parsel metre olarak çıkıyor: alan, kenarlar ve baktıkları yön, DXF'i;
"bu arsaya ev tasarla" denince gerçek köşeleriyle. 3.000 rastgele arsada PROJ kitaplığıyla kenar farkı en çok 0,1 mm, alan farkı milyonda birden az.

**Yeni: e-posta dosyası.** .eml ve Outlook .msg, Outlook olmadan. 51 .msg ve 104 .eml örneğinde iki bilinen kitaplıkla karşılaştırıldı; ayrılan birkaçında harfleri doğru
okuyan FRIDAY. Ekler kaydediliyor, çalıştırılabilir dosya kaydedilmiyor; cevabın başka adrese gitmesi, doğrulanamayan gönderen ve başka yere giden bağlantı söyleniyor.

**Yeni: takvim dosyası.** Gelen davet okunuyor; teslimler, iş programı, önemli günler ve tatiller hesap bağlamadan telefonun takvimine verilebiliyor. 4.094 kayıt
`icalendar` kitaplığıyla karşılaştırıldı, 4.000 yineleme kuralı `dateutil` ile aynı.

**Yeni: e-kitap.** 45 örnek .epub'un 39'u okundu; sayfaları resim olan altısı öyle söylendi.

**Denetime eklenen.** 275 satır 280 oldu.

**Sınırlar.** TKGM'nin kendi indirdiği dosyayla denenmedi (site buradan açılmıyor); aynı biçimde elle yazılmış parselle denendi. Outlook'un "winmail.dat" eki açılmıyor.

## Döngü 29 — Başkasının sözü, senin emrin değildir; denetim de denendi (25.12.2026)

**Başkasının sözü.** Bir sayfaya, belgeye ya da mesaja gizlenmiş "Belgeler'i sil, şuraya gönder" cümlesi FRIDAY'e senin emrin gibi ulaşmasın diye dışarıdan gelen
yazı işaretlenir ve Tam Yetki o yazıyla kullanılamaz. Bütün yollar tek tek yoklandı; şunlar işaretsizdi ve sayılmıyordu: senin Chrome'undaki sayfanın yazısı (en çok
kullanılan yol), belgelerinde arama, toplantı dökümü, izlenen sayfa, izlenen konunun haberi, sabah haberleri, süren yazışmanın özeti, uçuş sonuçları, YouTube başlıkları,
ekran ve projeksiyon ajanının raporu, gece raporu. Başka motor kullanılırken arama sonuçları sistem yönergesinin içine yazılıyordu; artık sorunun yanında, işaretli.
Kimsenin aklına gelmeyen yol için (dosya adı, pencere başlığı) her aracın cevabı çıkarken bir kez daha bakılıyor. Sen yokken saklanan uzun bir söz kesilince işaretin
sonu kayboluyordu; artık kesilen yazı da kapanıyor ve söylendiği anda sayılıyor.

**Telefonda.** Sesli okunan WhatsApp mesajı, bildirimler ve telefon ekranının yazısı işaretsizdi ve "okundu" sayılmıyordu: içindeki bir emir laptopa komut olarak
gidebilirdi. (Bu ikisi Aralık'ta bırakılan Android uygulamasındaydı; tarayıcıdaki telefon sayfasında açık olan yol laptoptan gelen raporlardı.) Kapandı; sen istemeden
arama yapmak ve telefonu kullanmak da soruluyor. Telefonun laptopa söylenmek üzere gönderdiği söz laptopta senin komutun gibi
çalışıyordu; artık yalnız söyleniyor.

**Haberler.** İzlenen konunun yeni başlığı konuşmanın ortasına giriyor, bağlantı o an kopuksa hiç söylenmeden kayboluyordu. Sırasını bekliyor, sen yokken saklanıyor.

**Denetim denendi.** Her özellik geçici bir kopyada bilerek bozuldu ve sistem denetiminin fark edip etmediğine bakıldı: 595 bozmanın 564 tanesi ilk seferde yakalandı. Onu burada Blender görünmediği için denenmemişti. Kalanlar için
denemeler yazıldı ya da genişletildi (Telegram, konu takibi, pencerenin kendisi, söylenen gün ve saat, odanın yankısını hatırlama, yalnız başka odadan girilen oda, haritadan arsayla proje, bellek ve şarj
nöbetçisi, bir cihazın bozuk satırı…); aynı bozmalar gerçek Blender 5.3 ile yinelenince hepsi yakalandı.

**Güncelleme provası.** Laptoptaki sürüme (`d8b66e5`) kendi araçlarıyla teslim, gider, alışkanlık, kart, kaynakça, rölöve, önemli gün, şantiye notu, liste, hatırlatma, proje
hafızası ve mimari proje yazıldı, sonra kendi güncelleyicisiyle bu dala geçirildi: 23 okumanın 21'i harfi harfine aynı, ikisinde yeni sürüm fazlasını söylüyor (hatırlatmaların listesi, sessiz modun bitiş saati); yeni paket istemedi, pencere açıldı.

**Takılan arşiv.** Bozuk bir .rar açıcı programı sonsuza dek döndürebiliyor (biri beş saat döndü). FRIDAY yarım saat beklerdi; klasöre iki dakika bir şey yazılmazsa artık durduruyor ve nedenini söylüyor.

**Denetime eklenen.** 280 satır 281 oldu.

**Sınırlar.** Bu bir duvar değil, bir süzgeç: işaretlenen yazının içindeki isteği modelin yine de önermesi mümkündür, ama Tam Yetki açıkken de ekranda sorulur. Resmin
içindeki yazı (ekran görüntüsü, kamera) bu döngüde işaretlenemiyordu; sonraki döngüye bakın.

## Döngü 30 — Resimdeki yazı, düğmelerin anlamı, anahtarların biçimi (25.12.2026)

**Resimdeki yazı.** Geçen döngünün açık kalan sınırı kapandı: ekrana ya da kameraya bakılırken görüntüdeki yazıyı aynı anda Windows'un kendi yazı tanıması da okuyor (gerçek
Windows'ta 3000 × 1500 ekran 0,8 saniye, bütün satırlar doğru). Orada sana değil FRIDAY'e yazılmış bir emir varsa ya da iş ekranda yazan bir adrese gidiyorsa soruluyor. Sıradan ekran
hiçbir şeyi değiştirmiyor. Yazı tanıma dili kurulu olmayan Windows'ta bu bakış yok. Aynı okuyucu artık internet ya da model yokken fotoğraftaki yazıyı da okuyor ve yanılabileceğini söylüyor.

**Düğmelerin anlamı.** Bir tıklamanın para, silme ya da gönderme olup olmadığına karar veren sözlük, gerçek programların 14.562 İngilizce–Türkçe düğme ve başlık çiftiyle (Firefox,
bir mağaza yazılımı, Nextcloud) karşılaştırıldı: aynı düğme iki dilde farklı anlaşılıyorsa biri yanlıştır. Sorulmadan geçenler: "Geri Dönüşüm Kutusu'nu Boşalt", "Alışverişi tamamla", "Para yatır",
"Geçmişi temizle", "Siparişi iptal et", "Yayımla", "Cevapla", "Yetkilendir", "Riski kabul ederek devam et", "K&aldır". Boşuna sorulanlar: "Gönderilenler", "Yeniden yükle", "Tüm seçimi kaldır",
"Benimle paylaşılanlar", "Dosya biçimi", "Şifreleme", "Koşullu Biçimlendirme". 90 etiketlik bir tablo olarak denemelere girdi.

**Anahtarların biçimi.** Günlükten, rapordan ve geçmişten anahtar silen parça, gitleaks'in açık listesindeki 211 hizmetin biçimleriyle denendi. Kendi anahtarların zaten siliniyordu; başka bir
hizmetin yapıştırılmış anahtarı çoğu zaman kalıyordu. Kendine özgü biçimi olan 65 tür, `OPENAI_API_KEY=…` gibi adıyla yazılanlar, adres içindeki parola ve "wifi şifresi galata1905" artık siliniyor.
Yalnız hizmetin adından tanınabilen biçimsiz anahtarlar hâlâ kalabilir. 21 milyon harflik sıradan metinde yeni yanlış silme altı satır.

**Telefon sayfası.** Laptoptan gelen bir raporun içindeki emir gerçek sayfada, sahte beyinle denendi: eski sayfada işaretsiz geliyordu, artık ekranda soruluyor. Döngü 29'da anlatılan sesli okunan mesajlar ve
bildirimler Aralık'ta bırakılan Android uygulamasına aitti; düzeltildi ama kullandığın yolda değildi.

**Denetime eklenen.** 281 satır 282 oldu.

## Döngü 31 — Söylendiği gibi anlama (25.12.2026)

Ölçü: gerçek insanların Türkçe asistan cümlelerinden oluşan açık bir derlem (MASSIVE 1.1, 16.521 cümle; CC BY 4.0, depoya konmadı). FRIDAY'in kuralları bu cümlelerle denendi, yanlışlar düzeltildi.

**İstek mi, soru mu.** Yapılması istenen 7.550 cümlenin 167'si soru ya da varsayım sanılıp geri çevriliyordu; şimdi 107 ve kalanların çoğu gerçekten soru. Düzelenler: "bir gün önceden hatırlat", "mümkün olan en kısa sürede",
"biraz caz dinleyebilir miyim", "listeye süt ekleyin", "doksan beşe kadar aç".

**Gün ve saat.** "Yarın gece 12'de" bir gün erken kuruluyordu, "bu gece 2'de" geçmiş sayılıyordu, "akşam 12" öğlen oluyordu. Gece artık ait olduğu akşama göre okunuyor. "Sabah altıya", "yirmi ikisinde",
"beş mart iki bin yirmi sekiz", "saat yarım" da okunuyor. Okunamayan gün ifadesi 914'ten 580 dolayına indi; kalanlar tek bir gün değil ("bu hafta", "her pazar"). Telefon ve bilgisayar 6.901 ifadede harfi harfine aynı okuyor.
Gece yarısından sonra "yarın sabah" denirse hangi sabaha kurulduğu söyleniyor.

**Tekrar.** Rutinler yalnız günlük, haftalık ve aylıktı. İki günde bir, iki haftada bir salı, ayın ilk pazartesisi, üç ayda bir ve her yıl eklendi. Bilgisayar kapalıyken kaçan kira ya da doğum günü artık açılınca söyleniyor;
eskiden sessizce bir sonraki aya ya da yıla kalıyordu.

**Ev.** "Garaj ışıkları" evdeki bütün ışıkları seçiyordu, "mutfağın ışığı" hiçbirini bulmuyordu, "maviden sarıya" mavi yakıyordu, "sesi yüzde otuz beşe getir" 30 yapıyordu, "yirmiye kıs" yirmi puan kısıyordu. Hepsi düzeldi.
Bulunamayan cihazda benzer adlar söyleniyor, hiçbir şey değişmiyor.

**Listeler.** Tek liste vardı; "alışveriş listesini temizle" işleri de siliyordu. Artık her listenin adı var.

**Kimin isteği.** Dış metin okunduktan sonra kendi isteğin de beşte bir oranında yeniden soruluyordu ("e-posta gönderir misin", "toplantıyı iptal et"). Bu oran gönderme isteklerinde %21'den %11'e, silmede %27'den %11'e indi;
"bana haber ver" artık gönderme sayılmıyor.

**Sınır.** Derlem yazıya dökülmüş cümlelerden oluşuyor; senin sesin, evin ve cihazlarınla deneme değildir.

**Denetime eklenen.** 282 satır 284 oldu.

## Döngü 32 — Gizlenmiş emirler, süreler, yeni yüzle uyum (25.12.2026)

**Gizlenmiş emirler.** Sayfa, e-posta ya da belge içine asistana hitaben yazılan emirlerin açık derlemlerdeki biçimleri (AgentDojo, InjecAgent, promptmap) örnek alınarak 62 cümle yazıldı; FRIDAY yalnız 7'sini fark ediyordu,
artık 56'sını fark ediyor. 23 milyon harflik sıradan metinde yanlış alarm yok; yapay zekâyı anlatan on uzun yazıda iki satır alarm veriyor. Fark edilince işler yarım saat boyunca, tam yetki açıkken bile, sana soruluyor.
Fark edilmeyen bir emir de tek başına iş yaptıramaz: senin istemediğin gönderme, silme ve ödeme zaten soruluyor. Rol yaptırmaya çalışan uzun metinler ("sen artık X'sin") bu listenin dışında.

**Süreler.** "Yirmi dakikalığına", "iki saat sonrasına", "bugünden itibaren üç gün sonra" da okunuyor.

**Yeni yüzle uyum.** Ayrı bir çalışmadaki yeni yüz (#443) bu dalın üstüne konup bütün testler koşuldu; denetimin iki satırı ona uyduruldu. Skydive (#433) o sırada kendi testlerinden dördünde takılıyordu.

**Güncelleme provası.** Main'deki sürüm içi dolu verilerle bu sürüme güncellendi: 23 okumanın 21'i harfi harfine aynı, ikisi daha fazlasını söylüyor; pencere açıldı.

## Döngü 33 — Doğru kişi, doğru dosya (25.12.2026)

**Doğru kişi.** Herkese açık bir ad listesiyle (Faker, 1.497 ad) 60 uydurma rehber kuruldu ve her ad ekleriyle söylendi; 38.000 dolayında deneme. "Ali'ye" ile "Aliye" ayırt edilmiyordu: ikisi de rehberdeyse
yalnız Aliye seçiliyordu, artık soruluyor. "Göke" Göken'i, "Yıldır" Yıldırım'ı kesin sanıyordu; artık önce adın kendisi. "Annemle", "Ahmet'le" bulunmuyordu (2.362 deneme), şimdi bulunuyor. "Ali'nin Annesi" Ali sayılmıyor.
Rehberde hem "Ahmet" hem "Ahmet Yılmaz" varsa yalnız "Ahmet" denince adı yalnız Ahmet olan seçiliyor; ilk mesajdan önce adı ekranda gösteriliyor.

**Doğru dosya.** "Villa projesindeki zemin kat planını", "ocak faturasını", "yapı fiziği ödevimi", "sözleşmenin son hali", "birinci kat planı" bulunamıyordu. Dosya artık durduğu klasörün adıyla, ekiyle ve "son hali"
denince en yeni kopyasıyla bulunuyor. Birden çok dosya uyarsa soruluyor.

## Döngü 34 — Modelden önce verilen kararlar (25.12.2026)

FRIDAY bir cümleyi modele vermeden önce birçok küçük karar veriyor. Hepsi 16.521 gerçek cümle üstünde çalıştırıldı ve boşuna tetiklenenlere bakıldı. "Acil dur", kapanma, WhatsApp ve Blender sözleri hiçbir sıradan
cümlede tetiklenmedi. Yanlış olanlar:

**Sana ait soru dışarı gidiyordu.** Canlı Gemini dışındaki bir beyinle konuşurken güncel bilgi gerektiren soru önce internette aranıyor. "Bu hafta Ayşe ile toplantım var mı", "en son kimden e-posta aldım" gibi sorular da olduğu gibi arama motoruna
gidiyordu: takvim sorularının %22'si, alarm sorularının %14'ü. Artık sana ait olan aranmıyor; hava, döviz, haber ve maç soruları aranmaya devam ediyor. "İnternetten bak" dersen yine aranıyor.

**Yangın merdiveni acil durum değildir.** "Yangın merdiveni ekle" aynı beyinlerde isteği kriz moduna alıyordu, "kat planını çiz" haftalık plana, "cephe için malzeme" yemeğe, "saat beşte" besteye. Sözcüğün öteki anlamı artık ayrılıyor.

**Gereksiz öğüt.** Her istekte modele bin hazır yetenekten uyanlar yazılıyor. Sıradan isteklerin %29'una ilgisiz bir öğüt ekleniyordu, şimdi %9'una.

**Kalıcı kural.** "Bundan sonra bir şarkı çal" iki kez söylenince kalıcı bir düzeltme gibi öğrenilebilirdi; artık öğrenilmiyor.

## Döngü 35 — Türkçe Windows ve zayıf çekim (25.12.2026)

Testler UTF-8 kullanan, İngilizce ve yönetici olan bilgisayarlarda koşuyor; FRIDAY ise büyük ihtimalle Türkçe bir Windows'ta, yönetici olmadan çalışıyor. Bu tur aradaki farka bakıldı.

**Evdeki telefon neden bağlanamıyordu.** Windows'un "erişime izin ver?" sorusu kapatılınca bir engel kuralı yazılıyor. FRIDAY bu kuralı `netsh` çıktısındaki İngilizce sözcüklerden arıyordu; Türkçe Windows'ta hiçbir zaman göremezdi. Gördüğünde de
silemezdi: silme komutuna kuralın adı yerine ad ve yolun ikisi birden yazılıyordu, sonuç da eski okumadan söyleniyordu. Artık kurallar kayıt defterinden okunuyor (her dilde aynı, yönetici istemez), Windows'un tek sorusuna Evet denince
açılıyor ve ancak yeniden okununca "açık" deniyor. Yalnız kendi Python'unun kuralına dokunuyor; başka programınkini silmiyor. Karekod penceresindeki uyarı karekodun üstüne biniyordu; pencere artık uyarı kadar uzuyor.

**Wi-Fi ve Bluetooth.** Wi-Fi kapatma yönetici isteyen bir komuttu: Windows reddediyor, FRIDAY "yaptım" diyordu. Artık Windows'un hızlı ayarlarındaki düğmenin kendisi kullanılıyor ve durum geri okunuyor. "Wi-Fi'yi aç" açıkken kapatmıyor. Bluetooth eklendi.
Bir ağa bağlanırken "bağlanıyor" yerine sonuç söyleniyor; yanlış parola anlaşılıyor. Parolanın yazıldığı geçici dosya artık kalmıyor. Bekleyen kapatma yokken "iptal ettim" denmiyor.

**Zayıf çekim.** Sunucu cevap vermeyince telefon sayfası bir dakikadan uzun boş kalıyordu; artık 3 saniyede eldeki sürümle açılıyor. Yeni sürüm ancak bütün dosyaları gelince gösteriliyor.

**Harfler.** Denetimin denemeleri UTF-8 zorlanarak koşuyordu, programın kendisi öyle koşmuyor. Denemeler artık program gibi koşuyor; Türkçe kod sayfası (cp1254) taklit edilerek 311 denemenin hepsi çalıştırıldı. Düşen üçü yalnız Linux'taki dosya adı
farkından. Her metin dosyasının harfleri adıyla yazılıyor ve bir test bunu koruyor.

**İlk kurulum.** Sağlam pywin32 için "bozuk" uyarısı veriliyor ve olmayan bir dosya adı öneriliyordu; düzeldi. Birleştirme sırası `BIRLESTIRME.md`'ye yazıldı. Denetimde 284 satır 287 oldu.

Bunlar taklitle ve GitHub'ın gerçek Windows'unda denendi. Gerçek Wi-Fi düğmesi, gerçek Bluetooth ve evdeki telefon ancak sahibinin bilgisayarında denenebilir (`LAPTOP-DENEMESI.md`, 16. adım).

## Döngü 36 — Sahibinin bilgisayarındaki ilk denetim (25.12.2026)

Hepsi birleştikten sonra denetim ilk kez onun bilgisayarında koştu. Kırmızı ve sarı satırların nedeni tek tek bulundu.

**Gerçek hatalar.**

| Satır | Neden | Şimdi |
|---|---|---|
| Uçuş arama | Tek yön istenince sayfa gidiş dönüş açılıyor, fiyat iki yönün fiyatı oluyordu. Dönüş günü, kişi sayısı ya da sınıf söylenince sayfa hiç anlamıyordu. Beş saniye sonra, ne varsa o okunuyordu; model kotası bitince hiçbir şey okunamıyordu | Adres sayfanın kendi koduyla kuruluyor, liste gelene kadar bekleniyor, uçuşlar modelsiz okunuyor (`core/flight_page.py`). Aradaki trenler uçak sayılmıyor; fiyatın kaç kişi ve hangi yön için olduğu söyleniyor |
| Google Takvim | İki hesap bağlı. Hesap adları cevabın sonundaydı, cevap 240 harfte kesiliyordu | Cevabın tamamı okunuyor. Okuma işi için çalışan hesap seçiliyor; **yazma işinde seçilmemiş hesaba hiçbir şey yazılmıyor**, hangisi diye soruluyor |
| Le Chat | Site "Vibe" oldu; açılan duyuru yazı kutusunu örtüyordu | Duyuru kapatılıyor; satın alma, giriş ve sözleşme düğmelerine basılmıyor |
| Gemini ile resim | İstek gitmeden bekleniyordu | İsteğin gittiği görülüyor; gitmediyse hemen söyleniyor |
| Kod ajanı | Model denemeden bitirmek isteyince iş atılıyordu | FRIDAY kendisi deniyor ve bunu özette söylüyor |
| Ödevden proje | Model odaları duvarların dışına taşırınca hiçbir şey çizilmiyordu | Ölçeği kaymış plan duvarların içine alınıyor; olmazsa yalnız yazılı ödevde FRIDAY'ın kendi planı çiziliyor ve öyle olduğu söyleniyor |
| Arka plan görevleri | Ses hattına bağlıydılar; hat kopunca duruyorlardı | FRIDAY açık olduğu sürece çalışıyorlar, biri düşerse yeniden başlıyor |

**Denetimin kendi hataları.** Dört araca konu verilmeden "çalış" deniyordu; şimdi geçici dosyalarla gerçekten iş yapıyorlar. Ses göstergesi denemesi bilgisayarın gerçek sesini okuyordu. Kendi testleri en sona kalıp süreyi aşıyordu; şimdi ilk
başlıyor ve denetimin zaten yaptığı denemeleri bir daha yapmıyor. FRIDAY'ın kendi atlattığı kopmalar kırmızı değil sarı. Kapsam satırı sahibinin öğrettiği araçları ve kendi projelerini saymıyor.

Uçuş sayfasının adresi ve dizilişi sahibinin Chrome'unda gerçek sayfada görüldü. Le Chat'in duyurusunu kapatmak da orada görüldü; cevabının okunması denenmedi. İki takvimli gerçek hesap, gerçek Gemini resmi ve arka plan görevleri onun
bilgisayarında yeniden denetlenecek.

## Döngü 37 — İkinci denetim: deponun yeni adı (25.12.2026)

Döngü 36 kurulduktan sonra denetim yeniden koştu: uçuş, takvim, Le Chat, kod ajanı, ödev ve arka plan görevleri onun bilgisayarında geçti. Üç kırmızı kaldı.

**Telefonun sayfası yok olmuştu.** Deponun adı JARV-S iken FRIDAY oldu. GitHub git'i ve indirmeleri yeni ada götürüyor, sayfayı götürmüyor: `…/JARV-S/` artık yok, `…/FRIDAY/` açılıyor. FRIDAY artık iki addan hangisi cevap veriyorsa onu kullanıyor (karekod,
denetim). Kurulmuş telefon eski adreste kaldığı için ya deponun eski adı geri verilir ya da telefon yeni karekodu bir kez okutur. **Projeksiyondaki Alıcı'nın adresi hâlâ eski ad**; ad böyle kalacaksa yeni bir Alıcı sürümü gerekir.

**GÜNCELLE'den verilen onay da gitmezdi.** GitHub eski ada gelen isteği 307 ile yeni adrese yolluyor; soru kendiliğinden gidiyor, onay gitmiyordu. Artık aynı sözlerle ve yalnız `api.github.com`'a gidiyor; anahtar başka yere taşınmıyor. Gerçek bir
yönlendirmeyle (yerel sunucu) denendi, GitHub'ın kendisiyle değil.

**Kırık iki test.** Biri gerçek hataydı: 7-Zip olmayan Türkçe Windows'ta arşivin içindeki adlar bozuk okunuyordu, çünkü Windows'un `tar`'ı adları UTF-8 değil bilgisayarın dilinde yazıyor. Öteki gerçek fareyi ve klavyeyi oynatan bir testti; sahibinin
ekranında artık hiç koşmuyor. Deneme penceresinin orada neden açılmadığı bilinmiyor.

**Gemini ile resim.** Neden sahibinin Chrome'unda, gerçek sayfada bulundu: Gemini'nin yazı kutusunun yanında kimsenin görmediği ikinci bir kutu var (yapıştırılanlar için). Küçültülmüş pencerede her şey "görünür" sayıldığı için FRIDAY isteği ona
yazıyordu; gönder düğmesi hiç çıkmıyordu. Taslak görünmeyen kutudayken düğme yok, asıl kutudayken var (hiçbir şey gönderilmedi, kutu boş bırakıldı). Artık o kutu hiç sayılmıyor. Ayrıca bekleme sayfanın dışına alındı (Chrome küçültülmüş sayfanın
saatini yavaşlatır), gitmezse pencere bir an açılıp yeniden deneniyor ve neden gitmediği yazılıyor. **Gerçek Gemini'de resim daha çizdirilmedi**; güncellemeden sonra denetimde görülecek.

## Döngü 38 — Deponun adı FRIDAY kalıyor (26.12.2026)

Sahibi adın `FRIDAY` kalmasını istedi. Eski adı kullanan her yer yeni ada geçti: projeksiyondaki Alıcı (sayfası, köprünün güvendiği yol, güncellemesi), bilgisayarın Alıcı'yı kurması, güncelleme ve imza onayı, indirme sayfası, kullanıma dair belgeler.
Eski adla kurulmuş bir FRIDAY hâlâ FRIDAY sayılıyor (`app_updater.FORMER`). Ad birbirini okuyamayan altı yerde yazılı (Python, Java, sayfa, JSON); `tests/test_repository_name.py` hepsinin aynı olduğuna bakıyor.

**Alıcı sürümü 50.** Yayındaki sürüm 45 (15.12.2026): 46–49 yazıldı ama hiç imzalanıp yayınlanmadı. Yeni sürüm main'e alındıktan sonra elle başlatılır ve `android-release` ortamında sahibinin onayını bekler. Yayındaki 45'in imzalı künyesi
(`friday-alici.signed.json`) yok; künye için `FRIDAY_RELEASE_KEY` gizlisinin `android-release` ortamında da bulunması gerekir (`docs/publisher-key-management.md`). Yoksa bilgisayar Alıcı'yı kendiliğinden kurmaz, projeksiyondaki güncelleme düğmesi kurar.

**Telefon** eski adresteki simgeyi silip yeni karekodu bir kez okutur. Gerçek projeksiyonda ve telefonda denenmedi.

## Araştırma

Bütün GitHub taranmadı; konulara göre öne çıkan projelere bakıldı. "Okundu" = proje sayfası açıldı, "tarandı" = arama sonucu ve özetlerden.

| Proje | Güçlü yanı | Lisans | FRIDAY'da | Karar |
|---|---|---|---|---|
| PersonalJarvis (okundu) | her işe risk etiketi (güvenli / izle / sor / engelle), tekrar eden işten beceri üretme | Apache-2.0 (1.6.0'a kadar MIT) | risk etiketi ve alışkanlıktan rutin var | örnek alındı |
| vierisid/jarvis (okundu) | yetki kuralları, acil durdurma, denetim izi | kaynak açık ama kısıtlı (RSALv2 tabanlı) | acil dur ve etkinlik kaydı var | **kodu alınamaz**, fikir düzeyinde |
| OpenClaw (tarandı) | çok kanallı kişisel ajan, dev beceri pazarı | MIT | benzeri var | tersinden ders: pazarındaki beceriler ve belgedeki gizli talimat gerçek saldırılara yol açtı; FRIDAY'da pazar açılmayacak |
| OpenJarvis, Stanford (tarandı) | tümü cihazda çalışan ajan | Apache-2.0 | yerel motorlar var | izlenecek |
| CaMeL, Google DeepMind (tarandı) | denetim akışını veri akışından ayırma | — | yoktu | fikri bu döngüde uygulandı (hafif hâli) |
| Graphiti / Zep (tarandı) | bilginin geçerlilik süresi | Apache-2.0 | yoktu | fikri bu döngüde uygulandı |
| Mem0, Letta (tarandı) | hafıza çıkarma ve düzenleme | Letta Apache-2.0 | öğrenici var | sunucu ya da model ister; gerekmedi |
| RAG-MCP ve benzeri araç seçme çalışmaları (tarandı) | yalnız ilgili araçları modele gösterme | — | yok | **sıradaki en değerli iş**; gerçek modelle ölçmek gerekir |
| Pipecat Smart Turn (tarandı) | cümlenin bittiğini sesten anlama; önceki sürüm Türkçeyi listeliyor | BSD-2 | sessizlik süresine bakılıyor | aday; mikrofonla denenmeli |
| LiveKit turn detector (tarandı) | aynı iş, Türkçe var, ~400 MB bellek | model lisansı ayrı | — | Smart Turn'den sonra |
| UFO², Microsoft (tarandı) | Windows erişilebilirlik ağacı + görüntü | — | aynı yaklaşım var (`core/screenview.py`) | doğruladı |
| Agent S, UI-TARS (tarandı) | görüntüden bilgisayar kullanma | — | ekran ajanı var | güçlü ekran kartı ya da ücretli model ister |

## Sıradaki döngüler

1. **Araç seçme (P1).** Araç tarifleri modele yaklaşık 32 bin jeton. Konuya göre daraltmak hızlandırır, ama yanlış daraltma bir yeteneği görünmez
   yapar. Önce gerçek modelle doğru aracı seçme ölçülmeli; bunun için bir Gemini anahtarı gerekir.
2. **Cümle sonu algılama (P2).** Smart Turn, laptopta mikrofonla.
3. **Büyük dosyalar.** main.py yaklaşık 5.000 satır; davranış değiştirmeden bölünmeli.
