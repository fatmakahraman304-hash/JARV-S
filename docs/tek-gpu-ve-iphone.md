# FRIDAY — tek GPU ve iPhone kullanım kabulü

## 8 GB VRAM sınıfı için başlangıç politikası

Çalışma alanının ComfyUI, uzun video hattı, ses klonlama, model profili oluşturma
ve eğitim işleri `local_gpu` kaynağını paylaşır. Aynı TaskEngine bu kaynağı
kullanan ikinci işi sırada tutar; GPU gerektirmeyen işleri kalan işçi kapasitesi
elverdiğinde çalıştırabilir. Eski sıradaki çalışma alanı işleri kaynak etiketi
eklenerek aynı kimlikle kullanılır; yeni iş oluşturulmaz.

Gerçek üretim adımında ayrıca iptal edilebilir, aynı iş parçacığında
yeniden alınabilir bir kaynak kilidi vardır. Video hattı kilidi her Comfy
üretim adımında, eğitim ise kullanıcı onayından sonra alır; planlama veya
onay beklenirken yerel model çağrısı engellenmez. Otomatik yönlendirmenin
sonradan seçtiği üretim işleri de bu kontrollerden geçer. Çalışma alanından mevcut sağlayıcı
kayıtlarında yerel olarak işaretli modellere yapılan çağrılar aynı kilidi
kullanır. Bulut çağrıları bu yerel GPU kilidini beklemez. Elle seçilen sağlayıcı
ve yalnız yerel kullanım tercihi değiştirilmez.

Bu, **tek FRIDAY sürecinin belirtilen çalışma alanı isteklerine** uygulanan
eşzamanlılık sınırıdır. Diğer uygulamaların, ayrı FRIDAY süreçlerinin, harici
ComfyUI/Ollama servislerinin bellek yönetimini veya tüm ses sağlayıcılarının
çağrılarını kontrol etmez. Bitmiş bir Ollama isteğinin modelinin VRAM'de kalması
mümkündür. Model boyutu, quantization, bağlam uzunluğu ve workflow gerçek boş
RAM/VRAM'e uygun seçilmelidir. Tek sıra, her modelin 8 GB'a sığacağı garantisi
değildir. Model boşaltma, sürücü kurma ve güç/ısı sınırını değiştirme yapılmaz.

24 GB RAM ve 512 GB SSD gibi kapasite bilgileri gerçek boş belleği veya diski
göstermez. Büyük model dosyaları otomatik indirilmez. Önce kurulu servislerle
kısa üretim kabulü yapılmalı, sonra ağır işlere geçilmelidir. Sağlık ve kurulum
ekranı uygulanan kaynak sırasını ve kapsamını gösterir; fiziksel uygunluk
doğrulanmış sayılmaz.

RTX 50/Blackwell sınıfında kullanılan motorun uygun GPU desteği ayrıca
doğrulanmalıdır. [PyTorch 2.7 duyurusu](https://pytorch.org/blog/pytorch-2-7/)
Blackwell ve CUDA 12.8 desteğinin eklendiğini açıklar; bu eski bir sürüm
duyurusudur, bugün kurulacak sürüm önerisi değildir. Kurulum komutu için
[güncel resmi seçici](https://pytorch.org/get-started/locally/) ve kullanılan
motorun uyumluluk gereksinimleri esas alınmalıdır. Bu değişiklik PyTorch veya
CUDA kurulumunu değiştirmez.

## iPhone bağlantısı

1. FRIDAY web sürümünü Safari'de aç. Paylaş → Ana Ekrana Ekle yoluyla uygulama
   olarak açılabilir. Safari ve ana ekran oturumunun aynı ayar deposunu
   kullanacağını varsayma; mevcut özel kurulum/eşleştirme akışını kullan.
2. Laptopta FRIDAY açıkken mevcut özel cihaz eşitlemesini veya eşleştirilmiş
   HTTPS panelini kullan. Sıradan bir HTTP sayfası mikrofon ve diğer güvenli
   tarayıcı API'leri için yeterli sayılmaz. Özel eşleştirme bağlantısını veya
   API anahtarlarını herkese açık paylaşma.
3. Komuta Merkezi → Sağlık ve kurulum içinde iPhone/iPad bölümünü kontrol et.
   Mikrofon ve bildirim API'sinin bulunması izin verilmiş olduğu anlamına
   gelmez. [WebKit](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)
   iOS/iPadOS 16.4'ten itibaren ana ekran web uygulamalarında, kullanıcı
   etkileşimiyle istenen Web Push iznini belgeliyor. FRIDAY'in mevcut bildirim
   bağlantısının da yapılandırılmış olması gerekir.
4. Uzun üretim işleri laptopta yürür. iOS arka plandaki web oturumunu
   duraklatabilir; kilitli ekranda sürekli mikrofon/Siri eşdeğeri çalışma
   garantisi verilmez. İşlemler için uygulamayı önde tutarak kabul testi yap.

Komuta Merkezi görünür duruma geldiğinde veya tarayıcı önbelleğinden geri
döndüğünde yalnız durum sorgularını yeniler. Sayfadaki gönderilmemiş taslak
alanları canlı oturum boyunca korunur. Başarıyla gönderilmiş aynı görev metni
temizlenir; kullanıcı bu sırada yeni metin yazdıysa yeni taslak korunur.
İşletim sistemi sayfayı tamamen sonlandırıp yeniden yüklerse gönderilmemiş
taslak için kalıcı saklama garantisi yoktur. Onaylanmış bekleyen komut kaydı
mevcut yerel saklama mekanizmasını kullanır ve etkili komut otomatik
tekrarlanmaz. Son kontrol zamanı eski sonucu güncel sonuçtan ayırır.
Panel kenarları tarayıcının bildirdiği ekran çentiği ve alt hareket alanı
boşluklarını kullanır; giriş alanlarının yazı boyutu 16 pikseldir. Düzen testleri
390×844, 430×932 ve yatay karşılıklarında çalışır; gerçek ekran çentiği ve
Safari klavyesi yine cihazda kabul edilmelidir.

## Kabul senaryoları

| Senaryo | Beklenen |
| --- | --- |
| İki ağır üretim ve bir CPU işi | İkinci GPU işi sırada; CPU işi serbest kapasiteyi kullanır |
| GPU kilidinde bekleyen işin iptali | Gövde başlamaz, kaynak kilidi sızmaz |
| Üretim içinde yerel model çağrısı | Aynı iş parçacığında kilit yeniden alınır; deadlock oluşmaz |
| GPU işi sırasında bulut model çağrısı | Yerel kilit yüzünden beklemez |
| iPhone'da yazarken arka plana geçip dönme | Canlı oturumda taslak korunur; durum yeniden okunur |
| Yanıt kaybolduktan sonra telefona dönme | Yeni görev otomatik gönderilmez; mevcut kimlikle kontrol gerekir |
| Kullanıcının gerçek laptopu | Sürücü, boş RAM/VRAM, üretim kalitesi ve termal davranış ayrıca ölçülür |

Otomatik testler eşzamanlılık, iptal ve Qt WebEngine'de iPhone istemci koşullarını
kontrol eder. iPhone kullanıcı aracısı veya ekran boyutu emülasyonu fiziksel
iPhone/Safari kabul testi değildir. Kullanıcının gerçek işletim sistemi, iOS
sürümü, sürücüsü ve model/servis kurulumu doğrulanmadan kurulum tamamlandı veya
tüm özellikler sorunsuz çalışıyor denmez.
