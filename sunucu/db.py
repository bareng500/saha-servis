"""SQLite veritabanı katmanı."""
import os
import sqlite3

from flask import g
from werkzeug.security import generate_password_hash

from ayarlar import AYAR

DB_YOLU = AYAR["veritabani"]

SEMA = """
CREATE TABLE IF NOT EXISTS kullanicilar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kullanici_adi TEXT NOT NULL UNIQUE,
    ad TEXT NOT NULL DEFAULT '',
    sifre_ozet TEXT NOT NULL,
    rol TEXT NOT NULL DEFAULT 'planlamaci',   -- yonetici | planlamaci | teknisyen
    aktif INTEGER NOT NULL DEFAULT 1,
    olusturma TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Mobil uygulama oturumları (Bearer token). Token'ın kendisi değil SHA-256 özeti saklanır.
CREATE TABLE IF NOT EXISTS mobil_oturumlar (
    token_ozet TEXT PRIMARY KEY,
    kullanici_id INTEGER NOT NULL REFERENCES kullanicilar(id),
    cihaz TEXT,
    olusturma TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    son_kullanim TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    bitis TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_anahtarlari (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad TEXT NOT NULL,
    anahtar_ozet TEXT NOT NULL UNIQUE,
    on_ek TEXT NOT NULL,
    aktif INTEGER NOT NULL DEFAULT 1,
    olusturma TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS depolar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad TEXT NOT NULL UNIQUE,
    tur TEXT NOT NULL DEFAULT 'merkez',       -- merkez | arac
    aktif INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS yetkinlikler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad TEXT NOT NULL UNIQUE,
    aciklama TEXT
);

CREATE TABLE IF NOT EXISTS teknisyenler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kullanici_id INTEGER NOT NULL UNIQUE REFERENCES kullanicilar(id),
    telefon TEXT,
    renk TEXT NOT NULL DEFAULT '#0d6efd',
    mesai_baslangic TEXT NOT NULL DEFAULT '08:00',
    mesai_bitis TEXT NOT NULL DEFAULT '18:00',
    calisma_gunleri TEXT NOT NULL DEFAULT '1,2,3,4,5',  -- ISO hafta günü: 1=Pzt ... 7=Paz
    baslangic_adresi TEXT,
    baslangic_enlem REAL,
    baslangic_boylam REAL,
    depo_id INTEGER REFERENCES depolar(id),             -- araç deposu
    son_enlem REAL,
    son_boylam REAL,
    son_konum_zamani TEXT,
    aktif INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS teknisyen_yetkinlikleri (
    teknisyen_id INTEGER NOT NULL REFERENCES teknisyenler(id) ON DELETE CASCADE,
    yetkinlik_id INTEGER NOT NULL REFERENCES yetkinlikler(id) ON DELETE CASCADE,
    seviye INTEGER NOT NULL DEFAULT 1,       -- 1 temel, 2 orta, 3 uzman
    PRIMARY KEY (teknisyen_id, yetkinlik_id)
);

-- Teknisyenin çalışamadığı zaman aralıkları (izin, eğitim vb.)
CREATE TABLE IF NOT EXISTS izinler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    teknisyen_id INTEGER NOT NULL REFERENCES teknisyenler(id) ON DELETE CASCADE,
    baslangic TEXT NOT NULL,                 -- YYYY-MM-DDTHH:MM
    bitis TEXT NOT NULL,
    neden TEXT
);

CREATE TABLE IF NOT EXISTS musteriler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad TEXT NOT NULL,
    vkn_tckn TEXT,
    yetkili TEXT,
    telefon TEXT,
    eposta TEXT,
    adres TEXT,
    sehir TEXT,
    enlem REAL,
    boylam REAL,
    notlar TEXT,
    harici_id TEXT UNIQUE,
    olusturma TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Müşteri sahasındaki cihaz / ekipmanlar (Customer Asset)
CREATE TABLE IF NOT EXISTS varliklar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    musteri_id INTEGER NOT NULL REFERENCES musteriler(id),
    ad TEXT NOT NULL,
    marka_model TEXT,
    seri_no TEXT,
    konum TEXT,                              -- ör. "Bodrum kat kazan dairesi"
    kurulum_tarihi TEXT,
    garanti_bitis TEXT,
    notlar TEXT
);

CREATE TABLE IF NOT EXISTS urunler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kod TEXT NOT NULL UNIQUE,
    ad TEXT NOT NULL,
    tur TEXT NOT NULL DEFAULT 'parca',       -- parca | hizmet
    birim TEXT NOT NULL DEFAULT 'Adet',
    fiyat REAL NOT NULL DEFAULT 0,
    aktif INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS stok (
    depo_id INTEGER NOT NULL REFERENCES depolar(id),
    urun_id INTEGER NOT NULL REFERENCES urunler(id),
    miktar REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (depo_id, urun_id)
);

CREATE TABLE IF NOT EXISTS stok_hareketleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    depo_id INTEGER NOT NULL REFERENCES depolar(id),
    urun_id INTEGER NOT NULL REFERENCES urunler(id),
    miktar REAL NOT NULL,                    -- giriş +, çıkış -
    tur TEXT NOT NULL,                       -- giris | cikis | transfer | sarf | sayim
    is_emri_id INTEGER REFERENCES is_emirleri(id),
    aciklama TEXT,
    kullanici TEXT,
    zaman TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Olay türü (Incident Type): iş emri şablonu. Süre, gerekli yetkinlik, görev listesi ve tahmini parçalar
CREATE TABLE IF NOT EXISTS olay_turleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad TEXT NOT NULL UNIQUE,
    aciklama TEXT,
    tahmini_sure_dk INTEGER NOT NULL DEFAULT 60,
    yetkinlik_id INTEGER REFERENCES yetkinlikler(id),
    aktif INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS olay_turu_gorevleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    olay_turu_id INTEGER NOT NULL REFERENCES olay_turleri(id) ON DELETE CASCADE,
    sira INTEGER NOT NULL,
    ad TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS olay_turu_urunleri (
    olay_turu_id INTEGER NOT NULL REFERENCES olay_turleri(id) ON DELETE CASCADE,
    urun_id INTEGER NOT NULL REFERENCES urunler(id),
    miktar REAL NOT NULL DEFAULT 1,
    PRIMARY KEY (olay_turu_id, urun_id)
);

-- Bakım anlaşması (Agreement): belirli aralıklarla otomatik iş emri üretir
CREATE TABLE IF NOT EXISTS anlasmalar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ad TEXT NOT NULL,
    musteri_id INTEGER NOT NULL REFERENCES musteriler(id),
    varlik_id INTEGER REFERENCES varliklar(id),
    olay_turu_id INTEGER NOT NULL REFERENCES olay_turleri(id),
    oncelik TEXT NOT NULL DEFAULT 'normal',
    baslangic TEXT NOT NULL,
    bitis TEXT,
    periyot_gun INTEGER NOT NULL DEFAULT 90,
    sonraki_tarih TEXT NOT NULL,
    aktif INTEGER NOT NULL DEFAULT 1,
    notlar TEXT
);

CREATE TABLE IF NOT EXISTS is_emirleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    no TEXT NOT NULL UNIQUE,                 -- IE-2026-000001
    musteri_id INTEGER NOT NULL REFERENCES musteriler(id),
    varlik_id INTEGER REFERENCES varliklar(id),
    olay_turu_id INTEGER REFERENCES olay_turleri(id),
    anlasma_id INTEGER REFERENCES anlasmalar(id),
    ozet TEXT NOT NULL,
    aciklama TEXT,
    oncelik TEXT NOT NULL DEFAULT 'normal',  -- dusuk | normal | yuksek | acil
    durum TEXT NOT NULL DEFAULT 'planlanmadi',
        -- planlanmadi | planlandi | devam | tamamlandi | kapandi | iptal
    tahmini_sure_dk INTEGER NOT NULL DEFAULT 60,
    yetkinlik_id INTEGER REFERENCES yetkinlikler(id),
    tercih_tarihi TEXT,                      -- müşterinin istediği gün
    son_tarih TEXT,                          -- SLA: YYYY-MM-DDTHH:MM
    adres TEXT,
    enlem REAL,
    boylam REAL,
    harici_id TEXT UNIQUE,
    tamamlanma TEXT,
    kapanis_notu TEXT,
    imza_svg TEXT,                           -- müşterinin mobilde attığı imza (SVG path)
    imza_adi TEXT,
    imza_zamani TEXT,
    olusturan TEXT,
    olusturma TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    guncelleme TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_is_emri_durum ON is_emirleri(durum);

CREATE TABLE IF NOT EXISTS is_gorevleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    is_emri_id INTEGER NOT NULL REFERENCES is_emirleri(id) ON DELETE CASCADE,
    sira INTEGER NOT NULL,
    ad TEXT NOT NULL,
    tamamlandi INTEGER NOT NULL DEFAULT 0,
    tamamlayan TEXT,
    zaman TEXT,
    sonuc TEXT                               -- teknisyenin kısa notu / ölçüm değeri
);

CREATE TABLE IF NOT EXISTS is_urunleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    is_emri_id INTEGER NOT NULL REFERENCES is_emirleri(id) ON DELETE CASCADE,
    urun_id INTEGER NOT NULL REFERENCES urunler(id),
    miktar REAL NOT NULL,
    birim_fiyat REAL NOT NULL DEFAULT 0,
    durum TEXT NOT NULL DEFAULT 'tahmini',   -- tahmini | kullanildi
    depo_id INTEGER REFERENCES depolar(id),
    ekleyen TEXT,
    zaman TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Randevu (Booking): iş emrinin bir teknisyene belirli bir zaman aralığında atanması
CREATE TABLE IF NOT EXISTS randevular (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    is_emri_id INTEGER NOT NULL REFERENCES is_emirleri(id),
    teknisyen_id INTEGER NOT NULL REFERENCES teknisyenler(id),
    baslangic TEXT NOT NULL,                 -- YYYY-MM-DDTHH:MM
    bitis TEXT NOT NULL,
    durum TEXT NOT NULL DEFAULT 'planlandi', -- planlandi | yolda | iste | tamamlandi | iptal
    yola_cikis TEXT,
    ise_baslama TEXT,
    bitirme TEXT,
    olusturan TEXT,
    olusturma TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_randevu_tek ON randevular(teknisyen_id, baslangic);

CREATE TABLE IF NOT EXISTS is_notlari (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    is_emri_id INTEGER NOT NULL REFERENCES is_emirleri(id) ON DELETE CASCADE,
    yazan TEXT,
    metin TEXT,
    foto TEXT,                               -- yükleme klasöründeki dosya adı
    kaynak TEXT NOT NULL DEFAULT 'web',      -- web | mobil
    zaman TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Mobil uygulamanın çevrimdışı kuyruğundan gelen işlemler: aynı işlem iki kez uygulanmasın
CREATE TABLE IF NOT EXISTS mobil_islemler (
    islem_id TEXT PRIMARY KEY,
    kullanici_id INTEGER NOT NULL,
    yanit TEXT,
    zaman TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS islem_gunlugu (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zaman TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    kullanici TEXT,
    olay TEXT NOT NULL,
    nesne TEXT,
    nesne_id INTEGER,
    detay TEXT
);
"""


def ham_baglanti():
    """Flask isteği dışında (zamanlayıcı iş parçacığı) kullanılacak bağlantı."""
    con = sqlite3.connect(DB_YOLU, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def baglan():
    if "db" not in g:
        g.db = ham_baglanti()
    return g.db


def kapat(_hata=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def hazirla():
    """Şemayı oluşturur; ilk kurulumda yönetici kullanıcıyı ve merkez depoyu ekler."""
    os.makedirs(AYAR["yukleme_klasoru"], exist_ok=True)
    con = sqlite3.connect(DB_YOLU)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SEMA)
    if con.execute("SELECT COUNT(*) FROM kullanicilar").fetchone()[0] == 0:
        con.execute(
            "INSERT INTO kullanicilar(kullanici_adi, ad, sifre_ozet, rol) VALUES (?,?,?,?)",
            ("admin", "Sistem Yöneticisi", generate_password_hash(AYAR["ilk_yonetici_sifresi"]), "yonetici"),
        )
    if con.execute("SELECT COUNT(*) FROM depolar").fetchone()[0] == 0:
        con.execute("INSERT INTO depolar(ad, tur) VALUES ('Merkez Depo', 'merkez')")
    con.commit()
    con.close()


def sorgu(sql, parametreler=(), tek=False, con=None):
    satirlar = (con or baglan()).execute(sql, parametreler).fetchall()
    return (satirlar[0] if satirlar else None) if tek else satirlar


def calistir(sql, parametreler=()):
    db = baglan()
    cur = db.execute(sql, parametreler)
    db.commit()
    return cur.lastrowid


def gunluk(olay, nesne=None, nesne_id=None, detay=None, kullanici=None, con=None):
    hedef = con or baglan()
    hedef.execute(
        "INSERT INTO islem_gunlugu(kullanici, olay, nesne, nesne_id, detay) VALUES (?,?,?,?,?)",
        (kullanici, olay, nesne, nesne_id, detay),
    )
    hedef.commit()
