# Saha Servis

Açık kaynak bir **saha servis yönetimi (Field Service Management)** ürünü. Üç parçadan oluşur:

| Parça | Kim kullanır | Teknoloji |
|---|---|---|
| **Web paneli** (`sunucu/`) | Planlamacı, servis yöneticisi | Python, Flask, SQLite, Bootstrap 5, Leaflet |
| **REST API** (`sunucu/api.py`) | Mobil uygulama ve ERP / CRM / çağrı merkezi | Flask Blueprint, JSON |
| **Mobil uygulama** (`mobil/`) | Sahadaki teknisyen | React Native (Expo), çevrimdışı çalışır |

Dynamics 365 Field Service gibi ürünlerin temel iş akışını uygular: müşteriden gelen talep **iş emrine** dönüşür.
İş emri **planlama panosunda** uygun teknisyene atanır. Teknisyen işi **mobil uygulamada** yürütür: yola çıkar, işe başlar,
görevleri işaretler, parça kullanır, fotoğraf ekler ve müşteriye imza attırır. Planlamacı tamamlanan işi kontrol edip kapatır.

```
 ERP / CRM / çağrı merkezi ──(X-API-Key)──┐
                                          ▼
 Planlamacı ── Web paneli ──► Flask sunucu + SQLite ◄──(Bearer token)── Teknisyen mobil uygulaması
                                          │
                     Zamanlayıcı: bakım anlaşmalarından periyodik iş emri
```

---

## Özellikler

### İş emirleri
- Müşteri, varlık (cihaz), **olay türü**, öncelik, tahmini süre, gerekli yetkinlik, müşterinin tercih ettiği gün
- **Olay türü (iş şablonu):** iş emri açılınca görev listesi, tahmini süre, gerekli yetkinlik ve tahmini parçalar kendiliğinden gelir
- **SLA:** son tarih önceliğe göre hesaplanır (acil 4 sa, yüksek 24 sa, normal 72 sa, düşük 7 gün; ayarlanabilir). Aşan ve yaklaşan işler işaretlenir
- Yaşam döngüsü: `planlanmadi → planlandi → devam → tamamlandi → kapandi` (ayrıca `iptal`). Durum, randevulardan otomatik türetilir
- Birden fazla ziyaret (randevu) gerektiren işler desteklenir
- Görevler, parça/hizmet satırları (tahmini ve kullanılan), notlar, fotoğraflar, müşteri imzası, işlem geçmişi
- Yazdırılabilir, imzalı **servis formu**
- **Harici kod (idempotency):** ERP'den aynı talep iki kez gelirse ikinci iş emri açılmaz

### Planlama panosu (Schedule Board)
- Satırlar teknisyenler, sütunlar saatler. Planlanmamış işler soldaki listeden **sürükle-bırak** ile atanır
- Planlanmış randevu sürüklenerek başka saate veya başka teknisyene taşınır
- Mesai dışı saatler, çalışılmayan günler ve izinler panoda taralı görünür. Teknisyenin anlık durumu (yolda / işte / bitti) renkle gösterilir
- **Çakışma denetimi:** dolu saate atama engellenir. Planlamacı onaylarsa çakışmaya rağmen kaydedilir
- **Uygun teknisyen önerisi (Schedule Assistant):** seçilen gün için her teknisyenin ilk uygun boşluğu hesaplanır. Hesapta
  mesai, çalışma günleri, mevcut randevular, izinler, gerekli yetkinlik ve seviye, SLA ile **bir önceki işin konumundan yol süresi** kullanılır.
  Sonuçlar yetkinliğe, SLA'ya, en erken başlangıca ve mesafeye göre sıralanır. Tek tıkla atanır
- Mobilden gelen durum değişikliklerini görmek için pano her dakika yenilenir

### Teknisyenler ve kaynaklar
- Teknisyen kartı: mesai saatleri, çalışma günleri, pano rengi, güne başlama noktası (harita üzerinden), araç deposu
- **Yetkinlikler** ve seviyeleri (temel / orta / uzman)
- İzin ve müsait olmama kayıtları
- **Harita:** teknisyenlerin son konumu ve günün işleri (OpenStreetMap)

### Müşteriler ve varlıklar
- Müşteri kartı, konum (haritaya tıklayarak), teknisyenin göreceği notlar
- **Varlık (Customer Asset):** seri no, model, sahadaki yeri, kurulum ve garanti tarihi. Varlığın tüm servis geçmişi ve kullanılan parçalar

### Bakım anlaşmaları (Agreement)
- Müşteri + (isteğe bağlı) varlık + olay türü + periyot (gün). Sonraki bakım tarihine belirli gün kala **otomatik iş emri** açılır
- Uygulama kapalıyken kaçırılan dönemler sonraki çalıştırmada tamamlanır, aynı dönem iki kez açılmaz

### Stok
- Merkez ve **araç depoları**. Teknisyenin mobilde kullandığı parça kendi araç deposundan düşülür
- Stok girişi, sayım (miktarı eşitle), depolar arası transfer, hareket geçmişi, eksi stok uyarısı

### Mobil uygulama (teknisyen)
- Bugün / yarın / 7 gün / biten işler listesi
- İş detayı: müşteri, adres, **arama ve yol tarifi**, açıklama, müşteri notu, cihazın önceki servisleri
- Tek düğmeyle durum: **Yola çık → İşe başla → İşi bitir**. Her adımda zaman ve konum kaydedilir
- Görev listesi (basılı tutunca ölçüm değeri / not), tahmini parçayı "kullanıldı" yapma, katalogdan parça/hizmet ekleme (araç stoku görünür)
- Not ve **fotoğraf** (kamera), parmakla **müşteri imzası**
- İşi bitirirken eksik görev veya imza varsa uyarır
- **Çevrimdışı çalışma:** son liste cihazda saklanır. Bağlantı yokken yapılan her işlem kalıcı bir kuyruğa yazılır ve bağlantı gelince sırayla gönderilir.
  Her işlemin benzersiz kimliği (`X-Islem-Id`) olduğu için aynı işlem sunucuda iki kez uygulanmaz
- Aktif iş varken 5 dakikada bir konum bildirimi (yalnızca uygulama açıkken)

### Entegrasyon ve güvenlik
- REST API `/api/v1`. Uygulama içinde API dokümanı sayfası var
- Mobil oturum: kullanıcı adı/şifre ile alınan token (varsayılan 30 gün). Veritabanında yalnızca SHA-256 özeti tutulur. Teknisyen pasifleştirilince oturumları kapanır
- Entegrasyon: `X-API-Key`. Anahtar yalnızca bir kez gösterilir, SHA-256 özeti saklanır
- Roller: **Yönetici**, **Planlamacı** (web) ve **Teknisyen** (yalnızca mobil)
- Parola özetleri (Werkzeug), tüm formlarda ve JSON isteklerinde **CSRF** koruması, işlem günlüğü
- Teknisyen yalnızca kendisine atanmış işlerde işlem yapabilir
- İmza yalnızca SVG path komutları olarak kabul edilir, fotoğraflar JPEG/PNG imzası denetlenerek rastgele adla saklanır

---

## Kurulum

### 1. Sunucu (web paneli + API)

```bash
git clone https://github.com/bareng500/saha-servis.git
cd saha-servis/sunucu
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp config.ornek.json config.json   # Windows: copy config.ornek.json config.json
python app.py
```

Tarayıcıda `http://localhost:5000` adresini açın. İlk giriş: **admin / admin**. Girişten hemen sonra şifreyi değiştirin.

Sunucu varsayılan olarak ağdaki tüm arayüzlerden (`0.0.0.0`) dinler, böylece aynı ağdaki telefonlar bağlanabilir.

### 2. İlk tanımlar (web paneli)

1. **Ayarlar → Olay türleri ve yetkinlikler:** yetkinlikleri (Elektrik, Soğutma, Doğalgaz…) ve olay türlerini (görev listesi, süre, parçalar) tanımlayın
2. **Stok → Ürün ve hizmetler:** parça ve işçilik kalemlerini ekleyin. Merkez depoya stok girin
3. **Teknisyenler → Yeni teknisyen:** kullanıcı adı ve şifre verin. Yetkinlik, mesai ve başlangıç noktasını girin. "Yeni araç deposu aç" seçeneğini işaretleyin. Stok ekranından araca parça transfer edin
4. **Müşteriler:** müşteri ve varlıklarını ekleyin. Haritaya tıklayarak konumu işaretleyin (yol süresi hesabı için)
5. **İş emirleri → Yeni iş emri**, ardından **Planlama** panosunda teknisyene sürükleyin veya **Öner** düğmesini kullanın

### 3. Mobil uygulama

Gereksinim: Node.js 18+, telefonda **Expo Go** uygulaması (geliştirme için).

```bash
cd saha-servis/mobil
npm install
npx expo install --fix     # bağımlılık sürümlerini kurulu Expo SDK'sına göre hizalar
npx expo start
```

Terminalde çıkan QR kodu Expo Go ile okutun. Giriş ekranında **sunucu adresi** olarak bilgisayarın ağ adresini yazın
(ör. `http://192.168.1.20:5000`, `localhost` telefonda çalışmaz). Teknisyen kullanıcı adı ve şifresiyle giriş yapın.

Mağazaya yüklenebilir paket için [EAS Build](https://docs.expo.dev/build/introduction/) kullanın (`npx eas build -p android` / `-p ios`).
`app.json` içindeki `bundleIdentifier` ve `package` değerlerini kendi alan adınıza göre değiştirin.

> Canlı ortamda sunucuyu bir WSGI sunucusu (ör. `waitress`, `gunicorn`) ve TLS sonlandıran bir ters vekil arkasında **HTTPS** ile yayınlayın.
> HTTPS kullandığınızda `app.json` içindeki `usesCleartextTraffic` ve `NSAllowsArbitraryLoads` ayarlarını kaldırın.

### Ayarlar (`sunucu/config.json`)

| Anahtar | Açıklama | Varsayılan |
|---|---|---|
| `veritabani` | SQLite dosya yolu | `saha_servis.db` |
| `yukleme_klasoru` | Mobilden gelen fotoğrafların klasörü | `yuklemeler` |
| `gizli_anahtar` | Oturum imzası için uzun rastgele değer | Boşsa her açılışta üretilir (web oturumları düşer) |
| `ilk_yonetici_sifresi` | Yalnızca ilk kurulumda `admin` kullanıcısına verilir | `admin` |
| `dinle_adres` / `port` | Sunucunun dinlediği adres ve port | `0.0.0.0` / `5000` |
| `zamanlayici_saniye` | Bakım anlaşması kontrol aralığı (`0` = kapalı) | `300` |
| `anlasma_on_gun` | Periyodik iş emri, bakım tarihinden kaç gün önce açılsın | `7` |
| `mobil_oturum_gun` | Mobil oturum süresi | `30` |
| `sla_saat` | Önceliğe göre SLA süreleri (saat) | `acil 4, yuksek 24, normal 72, dusuk 168` |
| `para_birimi` / `kdv_orani` | Servis formu ve tutar hesabı | `TL` / `20` |

---

## API örnekleri

```bash
# Çağrı merkezinden iş emri açma (aynı harici_id ikinci kez gelirse yeni kayıt açılmaz)
curl -X POST http://localhost:5000/api/v1/is-emirleri \
  -H "X-API-Key: fsa_..." -H "Content-Type: application/json" \
  -d '{"musteri_id": 12, "varlik_id": 40, "olay_turu_id": 3, "oncelik": "yuksek",
       "aciklama": "Kombi su akıtıyor", "harici_id": "CRM-CASE-88123"}'

# Durum sorgulama (no, harici_id veya id ile)
curl http://localhost:5000/api/v1/is-emirleri/CRM-CASE-88123 -H "X-API-Key: fsa_..."

# ERP'den müşteri aktarımı (harici_id ile upsert)
curl -X POST http://localhost:5000/api/v1/musteriler \
  -H "X-API-Key: fsa_..." -H "Content-Type: application/json" \
  -d '{"harici_id": "C-1001", "ad": "Örnek Site Yönetimi", "telefon": "0212 000 00 00",
       "adres": "Örnek Mah. 1. Sok. No:1", "sehir": "İstanbul", "enlem": 41.01, "boylam": 28.97}'

# Mobil: giriş ve günün işleri
curl -X POST http://localhost:5000/api/v1/mobil/giris -H "Content-Type: application/json" \
  -d '{"kullanici_adi": "ahmet", "sifre": "********"}'
curl http://localhost:5000/api/v1/mobil/randevular -H "Authorization: Bearer fsm_..."
```

Tüm uç noktalar web panelindeki **Ayarlar → API dokümanı** sayfasında listelenir.

---

## Proje yapısı

```
saha-servis/
├── sunucu/
│   ├── app.py              # Web paneli (Flask): oturum, yetki, CSRF, planlama panosu uç noktaları
│   ├── api.py              # REST API v1: mobil uç noktalar (Bearer) + entegrasyon (X-API-Key)
│   ├── servis.py           # İş kuralları: iş emri, randevu, uygun teknisyen önerisi, stok, anlaşmalar
│   ├── db.py               # SQLite şeması ve yardımcılar
│   ├── ayarlar.py          # config.json okuyucu
│   ├── static/planlama.js  # Sürükle-bırak planlama panosu
│   └── templates/          # Bootstrap 5 arayüzü
└── mobil/
    ├── App.js              # Oturum, ekran yığını, arka plan senkronizasyonu, konum
    └── src/
        ├── api.js          # Sunucu istemcisi
        ├── veri.js         # Yerel veri + çevrimdışı işlem kuyruğu
        ├── konum.js        # expo-location
        ├── ekranlar/       # Giriş, Liste, Detay, Parça seçimi, İmza
        └── bilesenler/     # Ortak bileşenler
```

---

## Sınırlar ve notlar

- Yol süresi bir harita servisine bağlanmadan **kuş uçuşu mesafe × 1,3** ve ortalama 40 km/sa hızla tahmin edilir. Daha hassas sonuç için
  `servis.yol_suresi_dk` fonksiyonunu bir rota servisine (OSRM, Google Distance Matrix vb.) bağlayabilirsiniz.
- Konum yalnızca uygulama açıkken alınır; arka planda sürekli takip yapılmaz.
- Sunucu ile telefonların saat dilimi aynı kabul edilir. Çevrimdışı kuyruktaki işlemler gerçekleştiği zamanla kaydedilir (en fazla 7 gün geriye).
- SQLite küçük ve orta ölçekli ekipler için yeterlidir. Çok sayıda eş zamanlı kullanıcı için veritabanı katmanı PostgreSQL'e taşınabilir.
- Bu proje bir **başlangıç noktası ve referans uygulamadır**. Canlı ortamda kullanmadan önce kendi ortamınızda test edin ve güvenlik incelemesi yaptırın.
- Dynamics 365 ve Field Service, Microsoft'un ticari markalarıdır. Bu proje Microsoft ile bağlantılı değildir.

## Lisans

[MIT](LICENSE)
