# Güncelleme güvenliği (Update Security)

FRIDAY'e yeni kod giren her yolun denetimi, bugünkü güven modeli ve açık kalan konular.
Kod: `core/update_security.py` (doğrulama), `core/app_updater.py` (kurulum), `core/adb_control.py`
(Alıcı APK), `tools/publisher_keys.py` (anahtar aracı), `.github/workflows/release-sign.yml` (imzalama).
Testler: `tests/test_update_security.py` (42 saldırı/sağlamlık testi).

## 1. Durum özeti (dürüst)

| Konu | Durum |
|---|---|
| Manifest v2 + anahtar listesi + kök anahtar doğrulaması (kod) | UYGULANDI VE DOĞRULANDI (Linux yerel + CI Linux/Windows) |
| Git ve ZIP güncellemesinde zorunlu doğrulama | UYGULANDI — **yalnız güven kökü kurulmuş bilgisayarlarda** zorunlu |
| Güven kökü kurulmamış bilgisayar | DOĞRULANMAMIŞ: güncelleme yapılabilir ama ekranda ve günlükte açıkça "DOĞRULANMAMIŞ" yazar; **otomatik (gözetimsiz) güncelleme yapılmaz** |
| Gerçek yayıncı anahtarları, imzalı yayınlar | ENGELLİ — sahibin bootstrap'ı gerekli (docs/publisher-key-management.md) |
| Alıcı APK (ADB kurulumu) | UYGULANDI: kök kuruluysa imzalı manifest + SHA-256 + imzacı sertifikası zorunlu; imzası farklı yüklü uygulama doğrulanmamış APK için asla silinmez |
| Android uygulama içi güncelleme (Alıcı kendini günceller) | KISMEN: Android'in kendi imza sürekliliğine dayanır; Ed25519 manifesti henüz Java tarafında yok |
| Web FRIDAY (GitHub Pages) | UYGULANMADI: tarayıcı kodu imzalanamıyor; HTTPS + GitHub hesabı güvenliğine dayanır |
| GitHub Actions SHA sabitleme, en az yetki | UYGULANDI (test: test_40, test_41) |
| SBOM, provenance (OIDC attestation) | UYGULANDI (release-sign.yml) — ilk gerçek çalıştırma bootstrap sonrası |
| macOS | DOĞRULANMADI (CI'da macOS koşucusu çalışmadı) |

Eski (v1) tek-anahtar sabitlemesi (`core/update_trust.py`, `core/release_signatures.py`) geriye uyum için
duruyor; v2 kökü kurulduğunda v1 yolu hiç kullanılmaz.

## 2. Güncelleme/indirme/kurulum yollarının denetimi

Her yol için: (1) ne iner, (2) nereden, (3) nasıl doğrulanır, (4) kim imzalayabilir, (5) eski sürüme
düşürmeye karşı koruma, (6) tekrar oynatmaya karşı koruma, (7) hata olunca ne olur, (8) kalan risk.

### A. Kaynak güncellemesi — Git kurulumu (`app_updater.update`, `.git` var)
1. `main` dalının yeni commit'i. 2. `https://github.com/fatmakahraman304-hash/FRIDAY.git` (sabit depo).
3. Kök kuruluysa: `friday-keyring.json` (kökle imzalı) → `friday-release.signed.json` (sürüm anahtarıyla
imzalı, commit/kanal/ürün/platform bağlı) → `friday-source.zip` boyut+SHA-256 → içerik manifesti →
**Git ağacındaki her dosyanın blob kimliği imzalı baytlarla birebir aynı mı** (fazla/eksik dosya, bağlantı,
alt modül reddedilir). Sonra `merge --ff-only`. 4. Yalnız anahtar listesindeki geçerli, iptal edilmemiş
sürüm anahtarı. 5. `--ff-only` + manifest sürümü > kurulu sürüm. 6. Zaman damgası geri gidemez; anahtar
listesi sürümü geri gidemez. 7. Hiçbir dosya değişmez, sebep ekranda ve `update_security.jsonl`'de.
8. Kök kurulmamışsa yalnız HTTPS'e güvenilir (uyarılı).

### B. Kaynak güncellemesi — ZIP kurulumu
1–2. GitHub API'den commit kimliği, sonra imzalı yayın varlıkları (kök kuruluysa) ya da
`codeload.github.com` ZIP'i (kurulu değilse, uyarılı). 3. A'daki zincir + `verified_files` (ZIP slip,
`..`, mutlak yol, Windows aygıt adları, bağlantı, büyük/çift dosya, özel dosya, gizli anahtar deseni
reddedilir). Kurulum yedekli ve kilit günlüklü (`.aether-update.lock`, `.aether-backups`), açılışta
yarım işlem doğrulanarak kurtarılır. 5. Sürüm numarası yalnız artar; geri dönüş yalnız kökle imzalı
kurtarma manifestiyle. 6–8. A ile aynı.

### C. Hazırlanmış kurulum (`tools/update_prepared_install.py`)
Yalnız FRIDAY'in kendi `.venv`'inden ve kendi `requirements.txt` satırlarından; URL/yerel arşiv/editable
paket reddedilir; asıl kod A/B yoluyla gelir.

### D. Alıcı APK — dizüstünden ADB ile (`adb_control.install_receiver`)
1. `friday-alici.apk` (yoksa eski adlı kopya). 2. `releases/download/alici/`. 3. Kök kuruluysa:
anahtar listesi + `friday-alici.signed.json` (kanal `alici`, platform `android`) + boyut + SHA-256 +
APK imza bloğundaki imzacı sertifikasının SHA-256'sı manifesttekiyle aynı. Android kurulumda imzayı
kendisi doğrular. 5. Android `install -r` eski versionCode'u reddeder. 7. Kurulum yapılmaz.
**Değişiklik:** eskiden imza uyuşmazlığında yüklü uygulama silinip yenisi kuruluyordu; artık bu yalnız
kullanıcı istediğinde **ve** APK doğrulanmışsa olur; otomatik güncelleme asla silmez.

### E. Alıcı'nın kendi kendini güncellemesi (Android, `MainActivity.downloadUpdate`)
Android paket yöneticisi yalnız aynı sertifikayla imzalı güncellemeyi kabul eder (paket kimliği
`com.aether.alici` değiştirilmedi). Ed25519 manifesti Java tarafında yok → KISMEN.

### F. Python paketleri (`core/installer.py`, `plugins/install_package.py`)
Yalnız FRIDAY'in kendi bağımlılık listesindeki paketler; PyPI'nin kendi HTTPS'i. Hash sabitleme yok → KISMEN.

### G. Kullanıcı eklentileri ve öğrenilen araçlar
Güncelleme yolu değil; kullanıcı onayı + işletim sistemi sandbox'ı (docs/eklenti-sandbox.md).

### H. Web FRIDAY (GitHub Pages) ve indirilenler sayfası
Pages: HTTPS + depo hesabı. İndirilenler: FRIDAY yalnız bağlantı ve `.cmd` metni yazar, çalıştırmaz.

## 3. Güven modeli (kısa)

Kök anahtar (çevrimdışı, sahipte) → anahtar listesi → sürüm anahtarı (GitHub ortam gizlisi) → sürüm
manifesti → dosya. Güncellemeyle gelen hiçbir açık anahtar kendiliğinden güvenilir olmaz; tek kaynak bu
bilgisayara sahibinin parmak iziyle kaydedilmiş kök(ler). Biçim ve imza alanı: `core/update_security.py`
başındaki açıklama.

## 4. Saldırı testleri

`tests/test_update_security.py` — her test bir saldırıdır, sonu ret ve değişmemiş dosyalardır:
değiştirilmiş/kısaltılmış dosya, değiştirilmiş manifest, bilinmeyen anahtar, saldırgan kök, kendi
anahtarını getiren güncelleme, iptal edilmiş anahtar, süresi dolmuş anahtar/liste/manifest, anahtar
listesi geri sarma, sürüm düşürme, aynı sürüm tekrarı, eski tarih tekrarı, gelecek tarihli manifest,
yanlış kanal/ürün/platform/mimari/commit, yinelenen JSON alanı, ondalık/NaN, sürüm anahtarıyla
kurtarma, kökle kurtarma (yalnız en düşük güvenli sürüme kadar), en düşük güvenli sürüm, kök
döndürme, bozuk güven deposu, yanlış parmak izi, eksik/bozuk imza, belge türü karışıklığı, araç
gidiş-dönüşü, depo içine anahtar yazmayı reddetme, APK sertifika okuma, sahte/eksik APK, ZIP
güncellemesinde gerçek kurulum ve reddetme, ZIP slip/bağlantı girdileri, Git ağacı ≠ imzalı paket,
doğrulanmamış uyarısı, iş akışlarında SHA sabitleme, en az yetki, PR'dan imzalamaya ulaşılamaması.

## 5. Ölçümler (Linux, bu depo)

| İş | Süre |
|---|---|
| Anahtar listesi + manifest doğrulama | ~0,4 ms |
| 3,2 MB kaynak arşivinin SHA-256'sı | ~2 ms |
| Arşiv içerik doğrulaması (`verified_files`) | ~80 ms |
| Git ağacı karşılaştırması | tek `git ls-tree` çağrısı |

## 6. Kalan riskler

- Bootstrap yapılana kadar güncellemeler doğrulanmamıştır (uyarılı).
- Web sürümü ve Android uygulama içi güncelleme Ed25519 ile bağlı değil.
- Python bağımlılıkları hash sabitli değil.
- Sürüm anahtarı GitHub'da çevrimiçi; çalınırsa: iptal + yeni anahtar listesi (docs/update-recovery.md).

## Approving a release from GÜNCELLE (core/release_approval.py)

The `friday-release` environment still needs the owner's approval for every
release. The owner can give it on GitHub ("Review deployments") or from
FRIDAY: GÜNCELLE finds that the newest version is not signed yet, shows the
commits it would bring, and only after "Onayla ve güncelle" approves the
waiting signing run, waits for the signature, verifies it and installs.

- The approval uses a fine-grained token of the owner (a required reviewer),
  limited to this repository with **Actions: Read** and **Deployments: Read
  and write**. It cannot push code or read secrets, so it cannot make a
  release on its own. It is typed into FRIDAY once and kept encrypted
  (`github_release_token`, Windows DPAPI).
- Nothing approves without the click: not the phone, not a voice command, not
  a schedule. A request from another device only opens the dialog on the
  computer.
- A run that is already approved is just waited for; a failed or missing
  signing run stops the update and the current version stays.
