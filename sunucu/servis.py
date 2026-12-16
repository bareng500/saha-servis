"""İş kuralları: iş emri yaşam döngüsü, randevu planlama, uygun teknisyen önerisi,
mobil işlemler (durum, görev, parça, imza), stok ve bakım anlaşmaları.

Tüm fonksiyonlar açık bir SQLite bağlantısı (`con`) alır ve işlemi kendisi commit eder.
İş kuralına aykırı durumlarda `KuralHatasi` fırlatılır; web ve API katmanı bunu kullanıcıya gösterir.

Tarih-saat değerleri veritabanında ISO 8601 biçiminde, dakika hassasiyetinde tutulur: 2026-12-08T14:30
"""
import hashlib
import logging
import math
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta

import db
from ayarlar import AYAR

log = logging.getLogger("servis")

ONCELIKLER = {"acil": ("Acil", "danger"), "yuksek": ("Yüksek", "warning"),
              "normal": ("Normal", "primary"), "dusuk": ("Düşük", "secondary")}

IS_EMRI_DURUMLARI = {
    "planlanmadi": ("Planlanmadı", "warning"),
    "planlandi": ("Planlandı", "info"),
    "devam": ("Devam ediyor", "primary"),
    "tamamlandi": ("Tamamlandı", "success"),
    "kapandi": ("Kapandı", "dark"),
    "iptal": ("İptal", "secondary"),
}

RANDEVU_DURUMLARI = {
    "planlandi": ("Planlandı", "info"),
    "yolda": ("Yolda", "warning"),
    "iste": ("İşte", "primary"),
    "tamamlandi": ("Tamamlandı", "success"),
    "iptal": ("İptal", "secondary"),
}

# Randevu durum geçişleri. Teknisyen "yolda" adımını atlayıp doğrudan işe başlayabilir.
GECISLER = {
    "planlandi": {"yolda", "iste", "iptal"},
    "yolda": {"iste", "planlandi", "iptal"},
    "iste": {"tamamlandi"},
    "tamamlandi": set(),
    "iptal": set(),
}

ACIK_IS_EMRI = ("planlanmadi", "planlandi", "devam")
ORTALAMA_HIZ_KMS = 40  # yol süresi tahmini için şehir içi ortalama hız (km/sa)

# İmza: yalnızca SVG path komutları ve sayılar (XSS'e kapalı)
IMZA_DESENI = re.compile(r"^[MLQCmlqcZz0-9.,\s\-]{1,200000}$")


class KuralHatasi(Exception):
    """İş kuralı ihlali (kullanıcıya gösterilir)."""


# ============================================================ Zaman yardımcıları

def zaman_yaz(dt: datetime) -> str:
    return dt.replace(second=0, microsecond=0).isoformat(timespec="minutes")


def simdi() -> str:
    return zaman_yaz(datetime.now())


def zaman_coz(deger) -> datetime:
    """'2026-12-08T14:30', '2026-12-08 14:30:00' veya '2026-12-08' kabul eder."""
    if isinstance(deger, datetime):
        return deger.replace(second=0, microsecond=0)
    if not deger:
        raise KuralHatasi("Tarih/saat boş olamaz")
    metin = str(deger).strip()[:19]
    try:
        dt = datetime.fromisoformat(metin)
    except ValueError:
        raise KuralHatasi(f"Geçersiz tarih/saat: {deger}")
    return dt.replace(second=0, microsecond=0, tzinfo=None)


def saat_coz(gun: date, saat: str) -> datetime:
    s, d = (int(x) for x in (saat or "00:00").split(":")[:2])
    return datetime(gun.year, gun.month, gun.day, s, d)


def saat_normalle(deger, alan: str = "Saat") -> str:
    """'8:00', '08:00' veya '08:00:00' değerini 'SS:DD' biçimine çevirir; geçersizse KuralHatasi.

    Mesai saatleri bu biçimde saklanmalıdır: saat_coz() planlamada bunları ayrıştırır ve
    metin karşılaştırması ('08:00' < '18:00') yalnızca iki haneli saatlerde doğru sonuç verir.
    """
    for bicim in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(str(deger).strip(), bicim).strftime("%H:%M")
        except ValueError:
            continue
    raise KuralHatasi(f"{alan} SS:DD biçiminde olmalıdır (ör. 08:30)")


def istemci_zamani(deger) -> str:
    """Mobilden gelen işlem zamanı (çevrimdışı kuyrukta beklemiş olabilir).
    Geçersizse, gelecekteyse veya bir haftadan eskiyse sunucu saati kullanılır."""
    if not deger:
        return simdi()
    try:
        dt = zaman_coz(deger)
    except KuralHatasi:
        return simdi()
    if dt > datetime.now() + timedelta(minutes=5) or dt < datetime.now() - timedelta(days=7):
        return simdi()
    return zaman_yaz(dt)


def mesafe_km(e1, b1, e2, b2):
    """İki koordinat arası kuş uçuşu mesafe (Haversine). Koordinat eksikse None."""
    if None in (e1, b1, e2, b2):
        return None
    r = 6371.0
    p1, p2 = math.radians(e1), math.radians(e2)
    dp, dl = math.radians(e2 - e1), math.radians(b2 - b1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def yol_suresi_dk(km):
    """Kuş uçuşu mesafeyi yol mesafesine yaklaştırmak için 1,3 katsayısı; 5 dakikaya yuvarlanır."""
    if km is None:
        return 0
    return int(math.ceil(km * 1.3 / ORTALAMA_HIZ_KMS * 60 / 5.0) * 5)


def sla_durumu(son_tarih, durum) -> str:
    """'asildi' | 'riskli' (4 saatten az kaldı) | 'normal' | '' (kapalı iş)"""
    if not son_tarih or durum not in ACIK_IS_EMRI:
        return ""
    try:
        kalan = zaman_coz(son_tarih) - datetime.now()
    except KuralHatasi:
        return ""
    if kalan.total_seconds() < 0:
        return "asildi"
    if kalan < timedelta(hours=4):
        return "riskli"
    return "normal"


def sayi(deger, varsayilan=None, tam=False):
    if deger in (None, ""):
        return varsayilan
    try:
        x = float(str(deger).replace(",", "."))
    except ValueError:
        raise KuralHatasi(f"Geçersiz sayı: {deger}")
    return int(x) if tam else x


def sure_dogrula(sure: int) -> int:
    """Tahmini süre (dk) planlamada randevu bitişini belirler; 1-1440 dışı değerler panoyu bozar."""
    if sure <= 0 or sure > 24 * 60:
        raise KuralHatasi("Tahmini süre 1 ile 1440 dakika arasında olmalıdır")
    return sure


# ============================================================ İş emirleri

def is_emri_no_uret(con) -> str:
    on_ek = f"IE-{date.today().year}-"
    son = con.execute("SELECT MAX(CAST(substr(no, 9) AS INTEGER)) FROM is_emirleri WHERE substr(no, 1, 8) = ?",
                      (on_ek,)).fetchone()[0] or 0
    return f"{on_ek}{son + 1:06d}"


def is_emri_olustur(con, veri: dict, kullanici: str, kaynak="web"):
    """Yeni iş emri açar. Olay türü seçildiyse görevleri ve tahmini parçaları kopyalar.
    Dönüş: (is_emri_id, yeni_mi). Aynı harici_id ile ikinci istek yeni kayıt açmaz."""
    harici_id = (veri.get("harici_id") or "").strip() or None
    if harici_id:
        var = con.execute("SELECT id FROM is_emirleri WHERE harici_id = ?", (harici_id,)).fetchone()
        if var:
            return var["id"], False

    musteri = con.execute("SELECT * FROM musteriler WHERE id = ?",
                          (sayi(veri.get("musteri_id"), tam=True),)).fetchone()
    if not musteri:
        raise KuralHatasi("Müşteri bulunamadı")

    varlik_id = sayi(veri.get("varlik_id"), tam=True)
    if varlik_id:
        v = con.execute("SELECT musteri_id FROM varliklar WHERE id = ?", (varlik_id,)).fetchone()
        if not v or v["musteri_id"] != musteri["id"]:
            raise KuralHatasi("Seçilen varlık bu müşteriye ait değil")

    olay = None
    olay_turu_id = sayi(veri.get("olay_turu_id"), tam=True)
    if olay_turu_id:
        olay = con.execute("SELECT * FROM olay_turleri WHERE id = ?", (olay_turu_id,)).fetchone()
        if not olay:
            raise KuralHatasi("Olay türü bulunamadı")

    ozet = (veri.get("ozet") or "").strip() or (olay["ad"] if olay else "")
    if not ozet:
        raise KuralHatasi("İş emri özeti zorunludur")

    oncelik = veri.get("oncelik") or "normal"
    if oncelik not in ONCELIKLER:
        raise KuralHatasi("Öncelik acil, yuksek, normal veya dusuk olmalıdır")

    sure = sure_dogrula(sayi(veri.get("tahmini_sure_dk"), tam=True) or (olay["tahmini_sure_dk"] if olay else 60))
    yetkinlik_id = sayi(veri.get("yetkinlik_id"), tam=True) or (olay["yetkinlik_id"] if olay else None)

    if veri.get("son_tarih"):
        son_tarih = zaman_yaz(zaman_coz(veri["son_tarih"]))
    else:
        saat = AYAR["sla_saat"].get(oncelik, 72)
        son_tarih = zaman_yaz(datetime.now() + timedelta(hours=saat))

    tercih = zaman_coz(veri["tercih_tarihi"]).date().isoformat() if veri.get("tercih_tarihi") else None

    adres = (veri.get("adres") or "").strip() or musteri["adres"]
    enlem, boylam = sayi(veri.get("enlem")), sayi(veri.get("boylam"))
    if enlem is None or boylam is None:
        enlem, boylam = musteri["enlem"], musteri["boylam"]

    cur = con.execute(
        """INSERT INTO is_emirleri(no, musteri_id, varlik_id, olay_turu_id, anlasma_id, ozet, aciklama, oncelik,
               tahmini_sure_dk, yetkinlik_id, tercih_tarihi, son_tarih, adres, enlem, boylam, harici_id, olusturan)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (is_emri_no_uret(con), musteri["id"], varlik_id, olay_turu_id, veri.get("anlasma_id"), ozet,
         (veri.get("aciklama") or "").strip(), oncelik, sure, yetkinlik_id, tercih, son_tarih, adres, enlem, boylam,
         harici_id, kullanici))
    ie_id = cur.lastrowid

    if olay:
        con.execute("""INSERT INTO is_gorevleri(is_emri_id, sira, ad)
                       SELECT ?, sira, ad FROM olay_turu_gorevleri WHERE olay_turu_id = ? ORDER BY sira""",
                    (ie_id, olay["id"]))
        con.execute("""INSERT INTO is_urunleri(is_emri_id, urun_id, miktar, birim_fiyat, durum, ekleyen)
                       SELECT ?, u.id, ou.miktar, u.fiyat, 'tahmini', ? FROM olay_turu_urunleri ou
                       JOIN urunler u ON u.id = ou.urun_id WHERE ou.olay_turu_id = ?""",
                    (ie_id, kullanici, olay["id"]))
    con.commit()
    db.gunluk("is_emri_olustur", "is_emri", ie_id, kaynak, kullanici, con=con)
    return ie_id, True


def is_emri_guncelle(con, ie_id, veri: dict, kullanici: str):
    ie = _is_emri(con, ie_id)
    if ie["durum"] not in ACIK_IS_EMRI:
        raise KuralHatasi("Kapanmış veya iptal edilmiş iş emri değiştirilemez")
    oncelik = veri.get("oncelik") or ie["oncelik"]
    if oncelik not in ONCELIKLER:
        raise KuralHatasi("Geçersiz öncelik")
    varlik_id = sayi(veri.get("varlik_id"), tam=True)
    if varlik_id:
        v = con.execute("SELECT musteri_id FROM varliklar WHERE id = ?", (varlik_id,)).fetchone()
        if not v or v["musteri_id"] != ie["musteri_id"]:
            raise KuralHatasi("Seçilen varlık bu müşteriye ait değil")
    sure = sure_dogrula(sayi(veri.get("tahmini_sure_dk"), tam=True) or ie["tahmini_sure_dk"])
    son_tarih = zaman_yaz(zaman_coz(veri["son_tarih"])) if veri.get("son_tarih") else ie["son_tarih"]
    tercih = zaman_coz(veri["tercih_tarihi"]).date().isoformat() if veri.get("tercih_tarihi") else None
    # Oluşturmadaki gibi: boş adres/konum müşteri kartından alınır (formdaki "Boşsa müşteri ..." ipucu).
    # Aksi halde konumsuz iş emri yol süresi hesabına giremez, teknisyen de boş adres görür.
    musteri = con.execute("SELECT adres, enlem, boylam FROM musteriler WHERE id = ?", (ie["musteri_id"],)).fetchone()
    adres = (veri.get("adres") or "").strip() or musteri["adres"]
    enlem, boylam = sayi(veri.get("enlem")), sayi(veri.get("boylam"))
    if enlem is None or boylam is None:
        enlem, boylam = musteri["enlem"], musteri["boylam"]
    con.execute(
        """UPDATE is_emirleri SET ozet = ?, aciklama = ?, oncelik = ?, tahmini_sure_dk = ?, yetkinlik_id = ?,
               tercih_tarihi = ?, son_tarih = ?, adres = ?, enlem = ?, boylam = ?, varlik_id = ?,
               guncelleme = datetime('now','localtime') WHERE id = ?""",
        ((veri.get("ozet") or ie["ozet"]).strip(), (veri.get("aciklama") or "").strip(), oncelik, sure,
         sayi(veri.get("yetkinlik_id"), tam=True), tercih, son_tarih, adres,
         enlem, boylam, varlik_id, ie_id))
    con.commit()
    db.gunluk("is_emri_guncelle", "is_emri", ie_id, None, kullanici, con=con)


def _is_emri(con, ie_id):
    ie = con.execute("SELECT * FROM is_emirleri WHERE id = ?", (ie_id,)).fetchone()
    if not ie:
        raise KuralHatasi("İş emri bulunamadı")
    return ie


def is_emri_durumunu_hesapla(con, ie_id):
    """İş emrinin durumunu randevularından türetir (kapandı / iptal elle verilir, dokunulmaz)."""
    ie = _is_emri(con, ie_id)
    if ie["durum"] in ("kapandi", "iptal"):
        return ie["durum"]
    durumlar = [r["durum"] for r in con.execute(
        "SELECT durum FROM randevular WHERE is_emri_id = ? AND durum <> 'iptal'", (ie_id,))]
    if any(d in ("yolda", "iste") for d in durumlar):
        yeni = "devam"
    elif "planlandi" in durumlar:
        yeni = "devam" if "tamamlandi" in durumlar else "planlandi"
    elif "tamamlandi" in durumlar:
        yeni = "tamamlandi"
    else:
        yeni = "planlanmadi"
    if yeni != ie["durum"]:
        tamamlanma = simdi() if yeni == "tamamlandi" else None
        con.execute("""UPDATE is_emirleri SET durum = ?, tamamlanma = ?, guncelleme = datetime('now','localtime')
                       WHERE id = ?""", (yeni, tamamlanma, ie_id))
    return yeni


def is_emri_kapat(con, ie_id, kullanici, kapanis_notu=""):
    ie = _is_emri(con, ie_id)
    if ie["durum"] != "tamamlandi":
        raise KuralHatasi("Yalnızca tamamlanmış iş emirleri kapatılabilir")
    con.execute("""UPDATE is_emirleri SET durum = 'kapandi', kapanis_notu = ?, guncelleme = datetime('now','localtime')
                   WHERE id = ?""", ((kapanis_notu or "").strip(), ie_id))
    con.commit()
    db.gunluk("is_emri_kapat", "is_emri", ie_id, None, kullanici, con=con)


def is_emri_iptal(con, ie_id, kullanici, neden=""):
    ie = _is_emri(con, ie_id)
    if ie["durum"] not in ACIK_IS_EMRI:
        raise KuralHatasi("Bu iş emri iptal edilemez")
    if con.execute("SELECT 1 FROM randevular WHERE is_emri_id = ? AND durum = 'iste'", (ie_id,)).fetchone():
        raise KuralHatasi("Teknisyen şu anda bu işte. Önce randevunun bitmesi gerekir")
    con.execute("UPDATE randevular SET durum = 'iptal' WHERE is_emri_id = ? AND durum IN ('planlandi','yolda')",
                (ie_id,))
    con.execute("""UPDATE is_emirleri SET durum = 'iptal', kapanis_notu = ?, guncelleme = datetime('now','localtime')
                   WHERE id = ?""", ((neden or "").strip(), ie_id))
    con.commit()
    db.gunluk("is_emri_iptal", "is_emri", ie_id, neden, kullanici, con=con)


def is_emri_tutari(con, ie_id) -> dict:
    satir = con.execute("""SELECT COALESCE(SUM(miktar * birim_fiyat), 0) FROM is_urunleri
                           WHERE is_emri_id = ? AND durum = 'kullanildi'""", (ie_id,)).fetchone()[0]
    kdv = round(satir * AYAR["kdv_orani"] / 100, 2)
    return {"ara_toplam": round(satir, 2), "kdv": kdv, "toplam": round(satir + kdv, 2)}


# ============================================================ Randevular

def _teknisyen(con, tek_id):
    t = con.execute("""SELECT t.*, k.ad, k.kullanici_adi FROM teknisyenler t
                       JOIN kullanicilar k ON k.id = t.kullanici_id WHERE t.id = ?""", (tek_id,)).fetchone()
    if not t:
        raise KuralHatasi("Teknisyen bulunamadı")
    return t


def calisma_gunleri(tek) -> set:
    return {int(x) for x in (tek["calisma_gunleri"] or "").split(",") if x.strip().isdigit()}


def cakisan_randevular(con, tek_id, bas: str, bit: str, haric_id=None):
    return con.execute(
        """SELECT r.*, i.no FROM randevular r JOIN is_emirleri i ON i.id = r.is_emri_id
           WHERE r.teknisyen_id = ? AND r.durum <> 'iptal' AND r.baslangic < ? AND r.bitis > ? AND r.id <> ?""",
        (tek_id, bit, bas, haric_id or 0)).fetchall()


def _uyarilar(con, tek, ie, bas_dt: datetime, bit_dt: datetime):
    uyarilar = []
    if bas_dt.isoweekday() not in calisma_gunleri(tek):
        uyarilar.append("Teknisyenin çalışma günü değil")
    if bas_dt < saat_coz(bas_dt.date(), tek["mesai_baslangic"]) or \
            bit_dt > saat_coz(bas_dt.date(), tek["mesai_bitis"]):
        uyarilar.append("Randevu mesai saatleri dışına taşıyor")
    if ie["yetkinlik_id"] and not con.execute(
            "SELECT 1 FROM teknisyen_yetkinlikleri WHERE teknisyen_id = ? AND yetkinlik_id = ?",
            (tek["id"], ie["yetkinlik_id"])).fetchone():
        uyarilar.append("Teknisyen bu iş için gereken yetkinliğe sahip değil")
    if con.execute("SELECT 1 FROM izinler WHERE teknisyen_id = ? AND baslangic < ? AND bitis > ?",
                   (tek["id"], zaman_yaz(bit_dt), zaman_yaz(bas_dt))).fetchone():
        uyarilar.append("Teknisyen bu saatlerde izinli")
    if ie["son_tarih"] and bit_dt > zaman_coz(ie["son_tarih"]):
        uyarilar.append("Randevu SLA son tarihinden sonra bitiyor")
    return uyarilar


def randevu_olustur(con, ie_id, tek_id, baslangic, kullanici, sure_dk=None, zorla=False):
    """İş emrini teknisyene atar. Çakışma varsa hata verir (zorla=True ile yine de kaydeder).
    Dönüş: (randevu_id, uyarilar)"""
    ie = _is_emri(con, ie_id)
    if ie["durum"] not in ACIK_IS_EMRI:
        raise KuralHatasi("Kapanmış, tamamlanmış veya iptal edilmiş iş emri planlanamaz")
    tek = _teknisyen(con, tek_id)
    if not tek["aktif"]:
        raise KuralHatasi("Teknisyen pasif")
    sure = sayi(sure_dk, tam=True) or ie["tahmini_sure_dk"]
    if sure <= 0:
        raise KuralHatasi("Süre sıfırdan büyük olmalıdır")
    bas_dt = zaman_coz(baslangic)
    bit_dt = bas_dt + timedelta(minutes=sure)
    bas, bit = zaman_yaz(bas_dt), zaman_yaz(bit_dt)
    cakisma = cakisan_randevular(con, tek_id, bas, bit)
    if cakisma and not zorla:
        raise KuralHatasi(f"{tek['ad']} bu saatte dolu: " + ", ".join(
            f"{c['no']} ({c['baslangic'][11:]}-{c['bitis'][11:]})" for c in cakisma))
    uyarilar = _uyarilar(con, tek, ie, bas_dt, bit_dt)
    cur = con.execute("""INSERT INTO randevular(is_emri_id, teknisyen_id, baslangic, bitis, olusturan)
                         VALUES (?,?,?,?,?)""", (ie_id, tek_id, bas, bit, kullanici))
    is_emri_durumunu_hesapla(con, ie_id)
    con.commit()
    db.gunluk("randevu_olustur", "randevu", cur.lastrowid, f"{ie['no']} → {tek['ad']} {bas}", kullanici, con=con)
    return cur.lastrowid, uyarilar


def randevu_tasi(con, randevu_id, kullanici, baslangic=None, tek_id=None, sure_dk=None, zorla=False):
    """Planlama panosunda sürükle-bırak: saat, teknisyen veya süre değişikliği."""
    r = con.execute("SELECT * FROM randevular WHERE id = ?", (randevu_id,)).fetchone()
    if not r:
        raise KuralHatasi("Randevu bulunamadı")
    if r["durum"] != "planlandi":
        raise KuralHatasi("Yalnızca 'Planlandı' durumundaki randevular taşınabilir")
    ie = _is_emri(con, r["is_emri_id"])
    tek = _teknisyen(con, tek_id or r["teknisyen_id"])
    eski_bas, eski_bit = zaman_coz(r["baslangic"]), zaman_coz(r["bitis"])
    sure = sayi(sure_dk, tam=True) or int((eski_bit - eski_bas).total_seconds() // 60)
    bas_dt = zaman_coz(baslangic) if baslangic else eski_bas
    bit_dt = bas_dt + timedelta(minutes=sure)
    bas, bit = zaman_yaz(bas_dt), zaman_yaz(bit_dt)
    cakisma = cakisan_randevular(con, tek["id"], bas, bit, haric_id=randevu_id)
    if cakisma and not zorla:
        raise KuralHatasi(f"{tek['ad']} bu saatte dolu: " + ", ".join(c["no"] for c in cakisma))
    uyarilar = _uyarilar(con, tek, ie, bas_dt, bit_dt)
    con.execute("UPDATE randevular SET teknisyen_id = ?, baslangic = ?, bitis = ? WHERE id = ?",
                (tek["id"], bas, bit, randevu_id))
    con.commit()
    db.gunluk("randevu_tasi", "randevu", randevu_id, f"{tek['ad']} {bas}-{bit[11:]}", kullanici, con=con)
    return uyarilar


def randevu_iptal(con, randevu_id, kullanici):
    r = con.execute("SELECT * FROM randevular WHERE id = ?", (randevu_id,)).fetchone()
    if not r:
        raise KuralHatasi("Randevu bulunamadı")
    if r["durum"] not in ("planlandi", "yolda"):
        raise KuralHatasi("Başlamış veya bitmiş randevu iptal edilemez")
    con.execute("UPDATE randevular SET durum = 'iptal' WHERE id = ?", (randevu_id,))
    is_emri_durumunu_hesapla(con, r["is_emri_id"])
    con.commit()
    db.gunluk("randevu_iptal", "randevu", randevu_id, None, kullanici, con=con)


ZAMAN_ALANI = {"yolda": "yola_cikis", "iste": "ise_baslama", "tamamlandi": "bitirme"}


def randevu_durum(con, randevu_id, yeni, kullanici, tek_id=None, zaman=None, enlem=None, boylam=None):
    """Mobil uygulamadan durum değişikliği: planlandi → yolda → iste → tamamlandi."""
    r = con.execute("SELECT * FROM randevular WHERE id = ?", (randevu_id,)).fetchone()
    if not r or (tek_id and r["teknisyen_id"] != tek_id):
        raise KuralHatasi("Randevu bulunamadı")
    if yeni == r["durum"]:
        return r  # tekrar gelen istek: sessizce kabul et
    if yeni not in GECISLER.get(r["durum"], set()):
        raise KuralHatasi(f"'{RANDEVU_DURUMLARI[r['durum']][0]}' durumundan "
                          f"'{RANDEVU_DURUMLARI.get(yeni, (yeni,))[0]}' durumuna geçilemez")
    if yeni in ("yolda", "iste"):
        diger = con.execute(
            """SELECT i.no FROM randevular r JOIN is_emirleri i ON i.id = r.is_emri_id
               WHERE r.teknisyen_id = ? AND r.durum IN ('yolda','iste') AND r.id <> ?""",
            (r["teknisyen_id"], randevu_id)).fetchone()
        if diger:
            raise KuralHatasi(f"Önce {diger['no']} numaralı işi tamamlayın veya geri alın")
    ie = _is_emri(con, r["is_emri_id"])
    if ie["durum"] in ("kapandi", "iptal"):
        raise KuralHatasi("İş emri kapatılmış veya iptal edilmiş")

    an = istemci_zamani(zaman)
    if yeni in ZAMAN_ALANI:
        # Sütun adı sabit sözlükten gelir, kullanıcı girdisi değildir
        con.execute(f"UPDATE randevular SET durum = ?, {ZAMAN_ALANI[yeni]} = ? WHERE id = ?", (yeni, an, randevu_id))
    elif yeni == "planlandi":
        con.execute("UPDATE randevular SET durum = ?, yola_cikis = NULL WHERE id = ?", (yeni, randevu_id))
    else:
        con.execute("UPDATE randevular SET durum = ? WHERE id = ?", (yeni, randevu_id))
    if enlem is not None and boylam is not None:
        try:
            konum_kaydet(con, r["teknisyen_id"], enlem, boylam, an, commit=False)
        except KuralHatasi:
            pass  # konum isteğe bağlı; hatalı konum durum değişikliğini engellemesin
    is_emri_durumunu_hesapla(con, r["is_emri_id"])
    con.commit()
    db.gunluk("randevu_durum", "randevu", randevu_id, f"{ie['no']}: {r['durum']} → {yeni}", kullanici, con=con)
    return con.execute("SELECT * FROM randevular WHERE id = ?", (randevu_id,)).fetchone()


def konum_kaydet(con, tek_id, enlem, boylam, zaman=None, commit=True):
    enlem, boylam = sayi(enlem), sayi(boylam)
    if enlem is None or boylam is None or not (-90 <= enlem <= 90 and -180 <= boylam <= 180):
        raise KuralHatasi("Geçersiz konum")
    con.execute("UPDATE teknisyenler SET son_enlem = ?, son_boylam = ?, son_konum_zamani = ? WHERE id = ?",
                (enlem, boylam, zaman or simdi(), tek_id))
    if commit:
        con.commit()


# ============================================================ Uygun teknisyen önerisi (Schedule Assistant)

def _ceyrege_yuvarla(dt: datetime) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    fazla = dt.minute % 15
    return dt + timedelta(minutes=15 - fazla) if fazla else dt


def uygun_teknisyenler(con, ie_id, gun: str, sure_dk=None):
    """Seçilen gün için her teknisyenin ilk uygun boşluğunu bulur ve sıralar.

    Dikkate alınanlar: çalışma günü ve mesai saatleri, mevcut randevular, izinler,
    gerekli yetkinlik, bir önceki işin konumundan bu işe yol süresi (kuş uçuşu × 1,3; 40 km/sa).
    Sıralama: yetkinliği olanlar → SLA'ya yetişenler → en erken başlayabilen → en yakın → en deneyimli.
    """
    ie = _is_emri(con, ie_id)
    sure = sayi(sure_dk, tam=True) or ie["tahmini_sure_dk"]
    gun_d = zaman_coz(gun).date()
    simdi_dt = datetime.now()
    sonuc = []
    teknisyenler = con.execute(
        """SELECT t.*, k.ad FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id
           WHERE t.aktif = 1 AND k.aktif = 1 ORDER BY k.ad""").fetchall()
    for tek in teknisyenler:
        if gun_d.isoweekday() not in calisma_gunleri(tek):
            continue
        mesai_bas, mesai_bit = saat_coz(gun_d, tek["mesai_baslangic"]), saat_coz(gun_d, tek["mesai_bitis"])
        if mesai_bit <= simdi_dt:
            continue
        seviye = None
        if ie["yetkinlik_id"]:
            s = con.execute("SELECT seviye FROM teknisyen_yetkinlikleri WHERE teknisyen_id = ? AND yetkinlik_id = ?",
                            (tek["id"], ie["yetkinlik_id"])).fetchone()
            seviye = s["seviye"] if s else None

        # Dolu aralıklar: randevular (iş konumuyla birlikte) + izinler
        dolu = []
        for r in con.execute(
                """SELECT r.baslangic, r.bitis, i.enlem, i.boylam FROM randevular r
                   JOIN is_emirleri i ON i.id = r.is_emri_id
                   WHERE r.teknisyen_id = ? AND r.durum <> 'iptal' AND r.is_emri_id <> ?
                     AND r.baslangic < ? AND r.bitis > ?""",
                (tek["id"], ie_id, zaman_yaz(mesai_bit), zaman_yaz(mesai_bas))):
            dolu.append((zaman_coz(r["baslangic"]), zaman_coz(r["bitis"]), r["enlem"], r["boylam"]))
        for iz in con.execute(
                "SELECT baslangic, bitis FROM izinler WHERE teknisyen_id = ? AND baslangic < ? AND bitis > ?",
                (tek["id"], zaman_yaz(mesai_bit), zaman_yaz(mesai_bas))):
            dolu.append((zaman_coz(iz["baslangic"]), zaman_coz(iz["bitis"]), None, None))
        dolu.sort(key=lambda x: x[0])
        dolu_dk = sum(max(0.0, (min(b, mesai_bit) - max(a, mesai_bas)).total_seconds() / 60) for a, b, _, _ in dolu)

        # Boşlukları sırayla dene: önceki işin bitişi + yol süresi ≤ başlangıç, başlangıç + süre ≤ sonraki iş
        en_erken = simdi_dt if gun_d == simdi_dt.date() else mesai_bas
        onceki_bitis = mesai_bas
        onceki_konum = (tek["baslangic_enlem"], tek["baslangic_boylam"])
        aday = None
        for bas, bit, en, bo in dolu + [(mesai_bit, mesai_bit, None, None)]:
            km = mesafe_km(onceki_konum[0], onceki_konum[1], ie["enlem"], ie["boylam"])
            yol = yol_suresi_dk(km)
            baslama = _ceyrege_yuvarla(max(onceki_bitis + timedelta(minutes=yol), en_erken))
            if baslama + timedelta(minutes=sure) <= min(bas, mesai_bit):
                aday = (baslama, km, yol)
                break
            if bit > onceki_bitis:
                onceki_bitis = bit
                if en is not None and bo is not None:
                    onceki_konum = (en, bo)
        if not aday:
            continue
        baslama, km, yol = aday
        bitis = baslama + timedelta(minutes=sure)
        mesai_dk = max(1.0, (mesai_bit - mesai_bas).total_seconds() / 60)
        sonuc.append({
            "teknisyen_id": tek["id"], "ad": tek["ad"], "renk": tek["renk"],
            "baslangic": zaman_yaz(baslama), "bitis": zaman_yaz(bitis),
            "mesafe_km": round(km, 1) if km is not None else None, "yol_dk": yol,
            "yetkinlik_uygun": (seviye is not None) if ie["yetkinlik_id"] else True, "seviye": seviye,
            "doluluk": int(round(dolu_dk / mesai_dk * 100)),
            "sla_uygun": not ie["son_tarih"] or bitis <= zaman_coz(ie["son_tarih"]),
        })
    sonuc.sort(key=lambda x: (not x["yetkinlik_uygun"], not x["sla_uygun"], x["baslangic"],
                              x["mesafe_km"] if x["mesafe_km"] is not None else 9999, -(x["seviye"] or 0)))
    return sonuc


# ============================================================ Görevler, parçalar, notlar, imza

def _acik_is_emri(con, ie_id):
    ie = _is_emri(con, ie_id)
    if ie["durum"] in ("kapandi", "iptal"):
        raise KuralHatasi("İş emri kapatılmış veya iptal edilmiş")
    return ie


def gorev_isaretle(con, ie_id, gorev_id, tamamlandi: bool, kullanici, sonuc=None):
    _acik_is_emri(con, ie_id)
    g = con.execute("SELECT * FROM is_gorevleri WHERE id = ? AND is_emri_id = ?", (gorev_id, ie_id)).fetchone()
    if not g:
        raise KuralHatasi("Görev bulunamadı")
    con.execute("""UPDATE is_gorevleri SET tamamlandi = ?, tamamlayan = ?, zaman = ?, sonuc = COALESCE(?, sonuc)
                   WHERE id = ?""",
                (1 if tamamlandi else 0, kullanici if tamamlandi else None, simdi() if tamamlandi else None,
                 (sonuc or "").strip() or None, gorev_id))
    con.commit()


def gorev_ekle(con, ie_id, ad, kullanici):
    _acik_is_emri(con, ie_id)
    if not (ad or "").strip():
        raise KuralHatasi("Görev adı boş olamaz")
    sira = con.execute("SELECT COALESCE(MAX(sira), 0) + 1 FROM is_gorevleri WHERE is_emri_id = ?",
                       (ie_id,)).fetchone()[0]
    cur = con.execute("INSERT INTO is_gorevleri(is_emri_id, sira, ad) VALUES (?,?,?)", (ie_id, sira, ad.strip()))
    con.commit()
    return cur.lastrowid


def gorev_sil(con, ie_id, gorev_id):
    _acik_is_emri(con, ie_id)
    con.execute("DELETE FROM is_gorevleri WHERE id = ? AND is_emri_id = ?", (gorev_id, ie_id))
    con.commit()


def stok_degistir(con, depo_id, urun_id, miktar, tur, kullanici, aciklama=None, ie_id=None):
    """Stok miktarını değiştirir ve hareketi kaydeder (commit etmez)."""
    con.execute("""INSERT INTO stok(depo_id, urun_id, miktar) VALUES (?,?,?)
                   ON CONFLICT(depo_id, urun_id) DO UPDATE SET miktar = miktar + excluded.miktar""",
                (depo_id, urun_id, miktar))
    con.execute("""INSERT INTO stok_hareketleri(depo_id, urun_id, miktar, tur, is_emri_id, aciklama, kullanici)
                   VALUES (?,?,?,?,?,?,?)""", (depo_id, urun_id, miktar, tur, ie_id, aciklama, kullanici))


def stok_transfer(con, kaynak_id, hedef_id, urun_id, miktar, kullanici):
    miktar = sayi(miktar)
    if not miktar or miktar <= 0:
        raise KuralHatasi("Miktar sıfırdan büyük olmalıdır")
    if kaynak_id == hedef_id:
        raise KuralHatasi("Kaynak ve hedef depo aynı olamaz")
    mevcut = con.execute("SELECT miktar FROM stok WHERE depo_id = ? AND urun_id = ?",
                         (kaynak_id, urun_id)).fetchone()
    if not mevcut or mevcut["miktar"] < miktar:
        raise KuralHatasi("Kaynak depoda yeterli stok yok")
    stok_degistir(con, kaynak_id, urun_id, -miktar, "transfer", kullanici, f"Transfer → depo #{hedef_id}")
    stok_degistir(con, hedef_id, urun_id, miktar, "transfer", kullanici, f"Transfer ← depo #{kaynak_id}")
    con.commit()


def urun_kullan(con, ie_id, urun_id, miktar, kullanici, depo_id=None, is_urun_id=None):
    """Kullanılan parça/hizmeti iş emrine işler. Parçalar verilen depodan (genelde teknisyenin
    araç deposu) düşülür. Stok eksiye düşebilir; sayım farkı olarak stok ekranında görünür."""
    ie = _acik_is_emri(con, ie_id)
    miktar = sayi(miktar)
    if not miktar or miktar <= 0:
        raise KuralHatasi("Miktar sıfırdan büyük olmalıdır")
    if is_urun_id:
        satir = con.execute("SELECT * FROM is_urunleri WHERE id = ? AND is_emri_id = ?",
                            (is_urun_id, ie_id)).fetchone()
        if not satir:
            raise KuralHatasi("Ürün satırı bulunamadı")
        if satir["durum"] == "kullanildi":
            return satir["id"]  # tekrar gelen istek
        urun_id = satir["urun_id"]
    urun = con.execute("SELECT * FROM urunler WHERE id = ?", (urun_id,)).fetchone()
    if not urun:
        raise KuralHatasi("Ürün bulunamadı")
    if urun["tur"] != "parca":
        depo_id = None
    if is_urun_id:
        con.execute("""UPDATE is_urunleri SET miktar = ?, durum = 'kullanildi', depo_id = ?, ekleyen = ?,
                       zaman = datetime('now','localtime') WHERE id = ?""", (miktar, depo_id, kullanici, is_urun_id))
        satir_id = is_urun_id
    else:
        satir_id = con.execute(
            """INSERT INTO is_urunleri(is_emri_id, urun_id, miktar, birim_fiyat, durum, depo_id, ekleyen)
               VALUES (?,?,?,?, 'kullanildi', ?, ?)""",
            (ie_id, urun_id, miktar, urun["fiyat"], depo_id, kullanici)).lastrowid
    if depo_id:
        stok_degistir(con, depo_id, urun_id, -miktar, "sarf", kullanici, ie["no"], ie_id)
    con.commit()
    return satir_id


def urun_tahmini_ekle(con, ie_id, urun_id, miktar, kullanici):
    _acik_is_emri(con, ie_id)
    urun = con.execute("SELECT * FROM urunler WHERE id = ?", (urun_id,)).fetchone()
    if not urun:
        raise KuralHatasi("Ürün bulunamadı")
    miktar = sayi(miktar)
    if not miktar or miktar <= 0:
        raise KuralHatasi("Miktar sıfırdan büyük olmalıdır")
    con.execute("""INSERT INTO is_urunleri(is_emri_id, urun_id, miktar, birim_fiyat, durum, ekleyen)
                   VALUES (?,?,?,?, 'tahmini', ?)""", (ie_id, urun_id, miktar, urun["fiyat"], kullanici))
    con.commit()


def urun_satiri_sil(con, ie_id, is_urun_id, kullanici):
    ie = _acik_is_emri(con, ie_id)
    satir = con.execute("SELECT * FROM is_urunleri WHERE id = ? AND is_emri_id = ?", (is_urun_id, ie_id)).fetchone()
    if not satir:
        raise KuralHatasi("Ürün satırı bulunamadı")
    if satir["durum"] == "kullanildi" and satir["depo_id"]:
        stok_degistir(con, satir["depo_id"], satir["urun_id"], satir["miktar"], "giris", kullanici,
                      f"{ie['no']} iade", ie_id)
    con.execute("DELETE FROM is_urunleri WHERE id = ?", (is_urun_id,))
    con.commit()


def not_ekle(con, ie_id, yazan, metin=None, foto=None, kaynak="web"):
    _is_emri(con, ie_id)
    if not (metin or "").strip() and not foto:
        raise KuralHatasi("Not boş olamaz")
    cur = con.execute("INSERT INTO is_notlari(is_emri_id, yazan, metin, foto, kaynak) VALUES (?,?,?,?,?)",
                      (ie_id, yazan, (metin or "").strip(), foto, kaynak))
    con.commit()
    return cur.lastrowid


def imza_kaydet(con, ie_id, svg_yolu, imza_adi, kullanici):
    _acik_is_emri(con, ie_id)
    if not svg_yolu or not IMZA_DESENI.match(svg_yolu):
        raise KuralHatasi("Geçersiz imza verisi")
    if not (imza_adi or "").strip():
        raise KuralHatasi("İmzalayan kişinin adı zorunludur")
    con.execute("UPDATE is_emirleri SET imza_svg = ?, imza_adi = ?, imza_zamani = ? WHERE id = ?",
                (svg_yolu, imza_adi.strip(), simdi(), ie_id))
    con.commit()
    db.gunluk("imza", "is_emri", ie_id, imza_adi, kullanici, con=con)


# ============================================================ Bakım anlaşmaları

def anlasmalari_isle(con, kullanici="zamanlayici") -> int:
    """Zamanı gelen periyodik bakımlar için iş emri açar. Açılan iş emri sayısını döndürür.
    Her dönem için harici_id 'ANL-<anlaşma>-<tarih>' olduğundan aynı dönem iki kez açılmaz."""
    sinir = (date.today() + timedelta(days=int(AYAR["anlasma_on_gun"]))).isoformat()
    adet = 0
    for a in con.execute("SELECT * FROM anlasmalar WHERE aktif = 1 AND sonraki_tarih <= ?", (sinir,)).fetchall():
        sonraki = a["sonraki_tarih"]
        tur = 0
        while sonraki <= sinir and (not a["bitis"] or sonraki <= a["bitis"]) and tur < 24:
            _, yeni = is_emri_olustur(con, {
                "musteri_id": a["musteri_id"], "varlik_id": a["varlik_id"], "olay_turu_id": a["olay_turu_id"],
                "anlasma_id": a["id"], "oncelik": a["oncelik"], "tercih_tarihi": sonraki,
                "son_tarih": f"{sonraki}T18:00", "ozet": f"{a['ad']} – periyodik bakım ({sonraki})",
                "aciklama": a["notlar"] or "", "harici_id": f"ANL-{a['id']}-{sonraki}",
            }, kullanici, kaynak="anlasma")
            adet += 1 if yeni else 0
            sonraki = (date.fromisoformat(sonraki) + timedelta(days=max(1, a["periyot_gun"]))).isoformat()
            tur += 1
        aktif = 0 if a["bitis"] and sonraki > a["bitis"] else 1
        con.execute("UPDATE anlasmalar SET sonraki_tarih = ?, aktif = ? WHERE id = ?", (sonraki, aktif, a["id"]))
        con.commit()
    return adet


# ============================================================ Mobil oturumlar

def token_ozet(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def mobil_oturum_ac(con, kullanici_id, cihaz=None) -> str:
    token = "fsm_" + secrets.token_urlsafe(32)
    bitis = (datetime.now() + timedelta(days=int(AYAR["mobil_oturum_gun"]))).isoformat(sep=" ", timespec="seconds")
    con.execute("INSERT INTO mobil_oturumlar(token_ozet, kullanici_id, cihaz, bitis) VALUES (?,?,?,?)",
                (token_ozet(token), kullanici_id, (cihaz or "")[:120], bitis))
    con.execute("DELETE FROM mobil_oturumlar WHERE bitis < datetime('now','localtime')")
    con.commit()
    return token


def mobil_oturum_dogrula(con, token):
    if not token:
        return None
    satir = con.execute(
        """SELECT k.*, o.token_ozet FROM mobil_oturumlar o JOIN kullanicilar k ON k.id = o.kullanici_id
           WHERE o.token_ozet = ? AND o.bitis > datetime('now','localtime') AND k.aktif = 1""",
        (token_ozet(token),)).fetchone()
    if satir:
        con.execute("UPDATE mobil_oturumlar SET son_kullanim = datetime('now','localtime') WHERE token_ozet = ?",
                    (satir["token_ozet"],))
        con.commit()
    return satir


def mobil_oturum_kapat(con, token):
    con.execute("DELETE FROM mobil_oturumlar WHERE token_ozet = ?", (token_ozet(token),))
    con.commit()


# ============================================================ Zamanlayıcı

def zamanlayici_turu():
    con = db.ham_baglanti()
    try:
        adet = anlasmalari_isle(con)
        if adet:
            log.info("Bakım anlaşmalarından %s iş emri açıldı", adet)
        con.execute("DELETE FROM mobil_islemler WHERE zaman < datetime('now','localtime','-30 day')")
        con.commit()
    finally:
        con.close()


def zamanlayici_baslat():
    aralik = int(AYAR["zamanlayici_saniye"])
    if aralik <= 0:
        return

    def _dongu():
        while True:
            try:
                zamanlayici_turu()
            except Exception:  # zamanlayıcı hiçbir hatada durmamalı
                log.exception("Zamanlayıcı turunda hata")
            time.sleep(aralik)

    threading.Thread(target=_dongu, name="zamanlayici", daemon=True).start()
