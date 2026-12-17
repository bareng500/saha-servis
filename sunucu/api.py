"""REST API (v1). İki tür istemciye hizmet verir:

1. Mobil uygulama (/api/v1/mobil/...): teknisyen kullanıcı adı ve şifresiyle giriş yapar,
   dönen token her istekte `Authorization: Bearer <token>` başlığıyla gönderilir.
   Değişiklik yapan istekler `X-Islem-Id` başlığı taşıyabilir. Çevrimdışı kuyruktan ikinci kez
   gelen aynı işlem yeniden uygulanmaz, ilk yanıt tekrar döndürülür.

2. ERP / CRM / çağrı merkezi entegrasyonu (/api/v1/...): `X-API-Key` başlığı.
   Anahtarlar Yönetim sayfasında oluşturulur; veritabanında yalnızca SHA-256 özeti saklanır.
"""
import base64
import hashlib
import json
import os
import uuid
from datetime import date, timedelta
from functools import wraps

from flask import Blueprint, g, jsonify, request
from werkzeug.security import check_password_hash

import db
import servis
from ayarlar import AYAR
from servis import KuralHatasi

api = Blueprint("api", __name__, url_prefix="/api/v1")

FOTO_SINIRI = 6 * 1024 * 1024


def anahtar_ozet(anahtar: str) -> str:
    return hashlib.sha256(anahtar.encode()).hexdigest()


def hata(kod, mesaj, detay=None):
    govde = {"hata": mesaj}
    if detay:
        govde["detay"] = detay
    return jsonify(govde), kod


def govde() -> dict:
    veri = request.get_json(silent=True)
    return veri if isinstance(veri, dict) else {}


@api.errorhandler(KuralHatasi)
def kural_hatasi(e):
    return hata(422, str(e))


@api.errorhandler(404)
def bulunamadi(_e):
    return hata(404, "Kayıt bulunamadı")


@api.errorhandler(413)
def cok_buyuk(_e):
    return hata(413, "İstek çok büyük")


# ============================================================ Kimlik doğrulama

def mobil_gerekli(f):
    @wraps(f)
    def sarici(*a, **kw):
        baslik = request.headers.get("Authorization", "")
        token = baslik[7:].strip() if baslik.lower().startswith("bearer ") else ""
        k = servis.mobil_oturum_dogrula(db.baglan(), token)
        if not k:
            return hata(401, "Oturum geçersiz veya süresi dolmuş. Yeniden giriş yapın")
        g.mobil_kullanici = k
        g.teknisyen = db.sorgu("SELECT * FROM teknisyenler WHERE kullanici_id = ? AND aktif = 1", (k["id"],), tek=True)
        if not g.teknisyen:
            return hata(403, "Bu kullanıcı için tanımlı aktif bir teknisyen kaydı yok")
        g.ku = k["kullanici_adi"]
        return f(*a, **kw)
    return sarici


def tekil_islem(f):
    """X-Islem-Id başlığı olan istek daha önce başarıyla işlendiyse kaydedilen yanıtı döndürür."""
    @wraps(f)
    def sarici(*a, **kw):
        islem_id = (request.headers.get("X-Islem-Id") or "").strip()[:64]
        if islem_id:
            onceki = db.sorgu("SELECT yanit FROM mobil_islemler WHERE islem_id = ? AND kullanici_id = ?",
                              (islem_id, g.mobil_kullanici["id"]), tek=True)
            if onceki:
                return jsonify(json.loads(onceki["yanit"] or "{}"))
        yanit = f(*a, **kw)
        if islem_id and isinstance(yanit, dict):
            db.calistir("INSERT OR IGNORE INTO mobil_islemler(islem_id, kullanici_id, yanit) VALUES (?,?,?)",
                        (islem_id, g.mobil_kullanici["id"], json.dumps(yanit, ensure_ascii=False)))
        return jsonify(yanit) if isinstance(yanit, dict) else yanit
    return sarici


def api_anahtari_gerekli(f):
    @wraps(f)
    def sarici(*a, **kw):
        anahtar = request.headers.get("X-API-Key", "")
        kayit = db.sorgu("SELECT * FROM api_anahtarlari WHERE anahtar_ozet = ? AND aktif = 1",
                         (anahtar_ozet(anahtar),), tek=True) if anahtar else None
        if not kayit:
            return hata(401, "Geçersiz veya eksik API anahtarı (X-API-Key)")
        g.ku = f"api:{kayit['ad']}"
        return f(*a, **kw)
    return sarici


# ============================================================ JSON dönüştürücüler

def satir(r, *alanlar):
    return {a: r[a] for a in alanlar} if r else None


def is_emri_json(ie, ayrintili=False):
    sonuc = {
        "id": ie["id"], "no": ie["no"], "harici_id": ie["harici_id"], "durum": ie["durum"],
        "oncelik": ie["oncelik"], "ozet": ie["ozet"], "aciklama": ie["aciklama"],
        "musteri_id": ie["musteri_id"], "varlik_id": ie["varlik_id"], "olay_turu_id": ie["olay_turu_id"],
        "tahmini_sure_dk": ie["tahmini_sure_dk"], "tercih_tarihi": ie["tercih_tarihi"],
        "son_tarih": ie["son_tarih"], "sla": servis.sla_durumu(ie["son_tarih"], ie["durum"]),
        "adres": ie["adres"], "enlem": ie["enlem"], "boylam": ie["boylam"],
        "tamamlanma": ie["tamamlanma"], "kapanis_notu": ie["kapanis_notu"],
        "imza_var": bool(ie["imza_svg"]), "imza_adi": ie["imza_adi"],
        "olusturma": ie["olusturma"], "guncelleme": ie["guncelleme"],
    }
    if ayrintili:
        con = db.baglan()
        sonuc["gorevler"] = [dict(x) for x in con.execute(
            "SELECT id, sira, ad, tamamlandi, tamamlayan, zaman, sonuc FROM is_gorevleri WHERE is_emri_id = ? ORDER BY sira",
            (ie["id"],))]
        sonuc["urunler"] = [dict(x) for x in con.execute(
            """SELECT iu.id, iu.urun_id, u.kod, u.ad, u.birim, u.tur, iu.miktar, iu.birim_fiyat, iu.durum
               FROM is_urunleri iu JOIN urunler u ON u.id = iu.urun_id WHERE iu.is_emri_id = ? ORDER BY iu.id""",
            (ie["id"],))]
        sonuc["randevular"] = [dict(x) for x in con.execute(
            """SELECT r.id, r.teknisyen_id, k.ad teknisyen, r.baslangic, r.bitis, r.durum,
                      r.yola_cikis, r.ise_baslama, r.bitirme
               FROM randevular r JOIN teknisyenler t ON t.id = r.teknisyen_id
               JOIN kullanicilar k ON k.id = t.kullanici_id WHERE r.is_emri_id = ? ORDER BY r.baslangic""",
            (ie["id"],))]
        sonuc["tutar"] = servis.is_emri_tutari(con, ie["id"])
    return sonuc


def mobil_randevu_json(r):
    """Mobil uygulamanın bir randevu için ihtiyaç duyduğu her şey tek yanıtta (çevrimdışı çalışma için)."""
    con = db.baglan()
    ie = con.execute("SELECT * FROM is_emirleri WHERE id = ?", (r["is_emri_id"],)).fetchone()
    m = con.execute("SELECT * FROM musteriler WHERE id = ?", (ie["musteri_id"],)).fetchone()
    v = con.execute("SELECT * FROM varliklar WHERE id = ?", (ie["varlik_id"],)).fetchone() if ie["varlik_id"] else None
    olay = con.execute("SELECT ad FROM olay_turleri WHERE id = ?", (ie["olay_turu_id"],)).fetchone() \
        if ie["olay_turu_id"] else None
    gecmis = []
    if v:
        gecmis = [dict(x) for x in con.execute(
            """SELECT no, ozet, durum, tamamlanma, kapanis_notu FROM is_emirleri
               WHERE varlik_id = ? AND id <> ? AND durum IN ('tamamlandi','kapandi')
               ORDER BY tamamlanma DESC LIMIT 5""", (v["id"], ie["id"]))]
    notlar = [dict(x) for x in con.execute(
        """SELECT id, yazan, metin, foto IS NOT NULL foto_var, kaynak, zaman FROM is_notlari
           WHERE is_emri_id = ? ORDER BY id DESC LIMIT 30""", (ie["id"],))]
    ie_json = is_emri_json(ie, ayrintili=True)
    ie_json.pop("randevular", None)
    ie_json["olay_turu"] = olay["ad"] if olay else None
    ie_json["notlar"] = notlar
    return {
        "id": r["id"], "durum": r["durum"], "baslangic": r["baslangic"], "bitis": r["bitis"],
        "yola_cikis": r["yola_cikis"], "ise_baslama": r["ise_baslama"], "bitirme": r["bitirme"],
        "is_emri": ie_json,
        "musteri": satir(m, "id", "ad", "yetkili", "telefon", "eposta", "adres", "sehir", "enlem", "boylam", "notlar"),
        "varlik": satir(v, "id", "ad", "marka_model", "seri_no", "konum", "kurulum_tarihi", "garanti_bitis", "notlar"),
        "varlik_gecmisi": gecmis,
    }


# ============================================================ Mobil: oturum

@api.post("/mobil/giris")
def mobil_giris():
    veri = govde()
    k = db.sorgu("SELECT * FROM kullanicilar WHERE kullanici_adi = ? AND aktif = 1",
                 ((veri.get("kullanici_adi") or "").strip(),), tek=True)
    if not k or not check_password_hash(k["sifre_ozet"], veri.get("sifre") or ""):
        return hata(401, "Kullanıcı adı veya şifre hatalı")
    tek = db.sorgu("SELECT id FROM teknisyenler WHERE kullanici_id = ? AND aktif = 1", (k["id"],), tek=True)
    if not tek:
        return hata(403, "Mobil uygulamayı yalnızca teknisyenler kullanabilir")
    token = servis.mobil_oturum_ac(db.baglan(), k["id"], veri.get("cihaz"))
    db.gunluk("mobil_giris", "kullanici", k["id"], veri.get("cihaz"), k["kullanici_adi"])
    return jsonify({"token": token, "kullanici": {"id": k["id"], "kullanici_adi": k["kullanici_adi"], "ad": k["ad"]},
                    "oturum_gun": AYAR["mobil_oturum_gun"]})


@api.post("/mobil/cikis")
@mobil_gerekli
def mobil_cikis():
    servis.mobil_oturum_kapat(db.baglan(), request.headers.get("Authorization", "")[7:].strip())
    return jsonify({"tamam": True})


@api.get("/mobil/ben")
@mobil_gerekli
def mobil_ben():
    t = g.teknisyen
    depo = db.sorgu("SELECT id, ad FROM depolar WHERE id = ?", (t["depo_id"],), tek=True) if t["depo_id"] else None
    return jsonify({
        "kullanici": {"id": g.mobil_kullanici["id"], "kullanici_adi": g.ku, "ad": g.mobil_kullanici["ad"]},
        "teknisyen": {"id": t["id"], "telefon": t["telefon"], "mesai_baslangic": t["mesai_baslangic"],
                      "mesai_bitis": t["mesai_bitis"], "renk": t["renk"]},
        "depo": dict(depo) if depo else None,
        "para_birimi": AYAR["para_birimi"],
    })


# ============================================================ Mobil: randevular ve iş emirleri

def _gun(deger, varsayilan: date) -> date:
    if not deger:
        return varsayilan
    return servis.zaman_coz(deger).date()


@api.get("/mobil/randevular")
@mobil_gerekli
def mobil_randevular():
    bugun = date.today()
    bas = _gun(request.args.get("baslangic"), bugun - timedelta(days=1))
    bit = _gun(request.args.get("bitis"), bugun + timedelta(days=7))
    liste = db.sorgu(
        """SELECT r.* FROM randevular r
           WHERE r.teknisyen_id = ? AND r.durum <> 'iptal'
             AND ((substr(r.baslangic, 1, 10) BETWEEN ? AND ?) OR r.durum IN ('yolda','iste'))
           ORDER BY r.baslangic""", (g.teknisyen["id"], bas.isoformat(), bit.isoformat()))
    return jsonify({"randevular": [mobil_randevu_json(r) for r in liste], "sunucu_zamani": servis.simdi()})


def _randevum(randevu_id):
    r = db.sorgu("SELECT * FROM randevular WHERE id = ? AND teknisyen_id = ?", (randevu_id, g.teknisyen["id"]), tek=True)
    if not r:
        raise KuralHatasi("Randevu bulunamadı")
    return r


def _is_emrim(ie_id):
    """Teknisyen yalnızca kendisine atanmış (iptal edilmemiş randevusu olan) iş emirlerinde işlem yapabilir."""
    if not db.sorgu("SELECT 1 FROM randevular WHERE is_emri_id = ? AND teknisyen_id = ? AND durum <> 'iptal'",
                    (ie_id, g.teknisyen["id"]), tek=True):
        raise KuralHatasi("Bu iş emri size atanmamış")


def _aktif_randevu(ie_id):
    return db.sorgu("""SELECT * FROM randevular WHERE is_emri_id = ? AND teknisyen_id = ? AND durum <> 'iptal'
                       ORDER BY CASE durum WHEN 'iste' THEN 0 WHEN 'yolda' THEN 1 WHEN 'planlandi' THEN 2 ELSE 3 END,
                       baslangic DESC LIMIT 1""", (ie_id, g.teknisyen["id"]), tek=True)


@api.get("/mobil/randevular/<int:randevu_id>")
@mobil_gerekli
def mobil_randevu(randevu_id):
    return jsonify(mobil_randevu_json(_randevum(randevu_id)))


@api.post("/mobil/randevular/<int:randevu_id>/durum")
@mobil_gerekli
@tekil_islem
def mobil_randevu_durum(randevu_id):
    veri = govde()
    _randevum(randevu_id)
    r = servis.randevu_durum(db.baglan(), randevu_id, veri.get("durum"), g.ku, tek_id=g.teknisyen["id"],
                             zaman=veri.get("zaman"), enlem=veri.get("enlem"), boylam=veri.get("boylam"))
    return mobil_randevu_json(r)


@api.post("/mobil/is-emirleri/<int:ie_id>/gorevler/<int:gorev_id>")
@mobil_gerekli
@tekil_islem
def mobil_gorev(ie_id, gorev_id):
    _is_emrim(ie_id)
    veri = govde()
    servis.gorev_isaretle(db.baglan(), ie_id, gorev_id, bool(veri.get("tamamlandi")), g.ku, veri.get("sonuc"))
    return mobil_randevu_json(_aktif_randevu(ie_id))


@api.post("/mobil/is-emirleri/<int:ie_id>/urunler")
@mobil_gerekli
@tekil_islem
def mobil_urun(ie_id):
    _is_emrim(ie_id)
    veri = govde()
    servis.urun_kullan(db.baglan(), ie_id, veri.get("urun_id"), veri.get("miktar"), g.ku,
                       depo_id=g.teknisyen["depo_id"], is_urun_id=veri.get("is_urun_id"))
    return mobil_randevu_json(_aktif_randevu(ie_id))


def foto_kaydet(b64: str) -> str:
    """Base64 fotoğrafı doğrular (JPEG/PNG imzası) ve yükleme klasörüne rastgele adla kaydeder."""
    try:
        ham = base64.b64decode(b64.split(",", 1)[-1], validate=False)
    except (ValueError, TypeError):
        raise KuralHatasi("Fotoğraf çözülemedi")
    if len(ham) > FOTO_SINIRI:
        raise KuralHatasi("Fotoğraf 6 MB'tan büyük olamaz")
    if ham[:3] == b"\xff\xd8\xff":
        uzanti = "jpg"
    elif ham[:8] == b"\x89PNG\r\n\x1a\n":
        uzanti = "png"
    else:
        raise KuralHatasi("Yalnızca JPEG veya PNG fotoğraf yüklenebilir")
    ad = f"{uuid.uuid4().hex}.{uzanti}"
    with open(os.path.join(AYAR["yukleme_klasoru"], ad), "wb") as f:
        f.write(ham)
    return ad


@api.post("/mobil/is-emirleri/<int:ie_id>/notlar")
@mobil_gerekli
@tekil_islem
def mobil_not(ie_id):
    _is_emrim(ie_id)
    veri = govde()
    foto = foto_kaydet(veri["foto_base64"]) if veri.get("foto_base64") else None
    servis.not_ekle(db.baglan(), ie_id, g.ku, veri.get("metin"), foto, kaynak="mobil")
    return mobil_randevu_json(_aktif_randevu(ie_id))


@api.post("/mobil/is-emirleri/<int:ie_id>/imza")
@mobil_gerekli
@tekil_islem
def mobil_imza(ie_id):
    _is_emrim(ie_id)
    veri = govde()
    servis.imza_kaydet(db.baglan(), ie_id, veri.get("svg"), veri.get("ad"), g.ku)
    return mobil_randevu_json(_aktif_randevu(ie_id))


@api.post("/mobil/konum")
@mobil_gerekli
def mobil_konum():
    veri = govde()
    servis.konum_kaydet(db.baglan(), g.teknisyen["id"], veri.get("enlem"), veri.get("boylam"),
                        servis.istemci_zamani(veri.get("zaman")))
    return jsonify({"tamam": True})


@api.get("/mobil/urunler")
@mobil_gerekli
def mobil_urunler():
    depo_id = g.teknisyen["depo_id"] or 0
    liste = db.sorgu(
        """SELECT u.id, u.kod, u.ad, u.tur, u.birim, u.fiyat, COALESCE(s.miktar, 0) arac_stok
           FROM urunler u LEFT JOIN stok s ON s.urun_id = u.id AND s.depo_id = ?
           WHERE u.aktif = 1 ORDER BY u.tur, u.ad""", (depo_id,))
    return jsonify({"urunler": [dict(x) for x in liste]})


# ============================================================ Entegrasyon: müşteriler ve varlıklar

MUSTERI_ALANLARI = ("ad", "vkn_tckn", "yetkili", "telefon", "eposta", "adres", "sehir", "enlem", "boylam", "notlar")


def _koordinat(deger, alan: str, sinir: float):
    """ERP'den gelen enlem/boylamı web formundaki gibi sayıya çevirir ("41,01" da kabul edilir).

    Ham metin olarak saklanırsa ("41,01") SQLite REAL sütununda metin kalır; bu konum iş emrine
    kopyalanınca uygun teknisyen önerisindeki mesafe hesabı TypeError ile 500 döndürür.
    """
    deger = servis.sayi(deger)
    if deger is not None and not -sinir <= deger <= sinir:
        raise KuralHatasi(f"{alan} -{sinir:g} ile {sinir:g} arasında olmalıdır")
    return deger


@api.get("/musteriler")
@api_anahtari_gerekli
def musteri_listesi():
    ara = f"%{request.args.get('ara', '').strip()}%"
    liste = db.sorgu("""SELECT * FROM musteriler WHERE ad LIKE ? OR IFNULL(vkn_tckn,'') LIKE ? OR IFNULL(harici_id,'') LIKE ?
                        ORDER BY ad LIMIT 500""", (ara, ara, ara))
    return jsonify({"musteriler": [dict(x) for x in liste]})


@api.post("/musteriler")
@api_anahtari_gerekli
def musteri_kaydet():
    """harici_id verilirse varsa günceller, yoksa ekler (upsert)."""
    veri = govde()
    if not (veri.get("ad") or "").strip():
        return hata(422, "Müşteri adı zorunludur")
    alanlar = {a: veri.get(a) for a in MUSTERI_ALANLARI}
    alanlar["enlem"] = _koordinat(veri.get("enlem"), "Enlem", 90)
    alanlar["boylam"] = _koordinat(veri.get("boylam"), "Boylam", 180)
    degerler = list(alanlar.values())
    harici = (veri.get("harici_id") or "").strip() or None
    var = db.sorgu("SELECT id FROM musteriler WHERE harici_id = ?", (harici,), tek=True) if harici else None
    if var:
        db.calistir(f"UPDATE musteriler SET {', '.join(a + ' = ?' for a in MUSTERI_ALANLARI)} WHERE id = ?",
                    (*degerler, var["id"]))
        mid, kod = var["id"], 200
    else:
        mid = db.calistir(f"INSERT INTO musteriler({', '.join(MUSTERI_ALANLARI)}, harici_id) "
                          f"VALUES ({', '.join('?' * (len(MUSTERI_ALANLARI) + 1))})", (*degerler, harici))
        kod = 201
    return jsonify(dict(db.sorgu("SELECT * FROM musteriler WHERE id = ?", (mid,), tek=True))), kod


@api.get("/musteriler/<int:musteri_id>/varliklar")
@api_anahtari_gerekli
def varlik_listesi(musteri_id):
    return jsonify({"varliklar": [dict(x) for x in db.sorgu(
        "SELECT * FROM varliklar WHERE musteri_id = ? ORDER BY ad", (musteri_id,))]})


@api.post("/musteriler/<int:musteri_id>/varliklar")
@api_anahtari_gerekli
def varlik_ekle(musteri_id):
    veri = govde()
    if not db.sorgu("SELECT 1 FROM musteriler WHERE id = ?", (musteri_id,), tek=True):
        return hata(404, "Müşteri bulunamadı")
    if not (veri.get("ad") or "").strip():
        return hata(422, "Varlık adı zorunludur")
    vid = db.calistir("""INSERT INTO varliklar(musteri_id, ad, marka_model, seri_no, konum, kurulum_tarihi, garanti_bitis, notlar)
                         VALUES (?,?,?,?,?,?,?,?)""",
                      (musteri_id, veri["ad"].strip(), veri.get("marka_model"), veri.get("seri_no"), veri.get("konum"),
                       veri.get("kurulum_tarihi"), veri.get("garanti_bitis"), veri.get("notlar")))
    return jsonify(dict(db.sorgu("SELECT * FROM varliklar WHERE id = ?", (vid,), tek=True))), 201


# ============================================================ Entegrasyon: iş emirleri

def _is_emri_bul(ref):
    return db.sorgu("SELECT * FROM is_emirleri WHERE no = ? OR harici_id = ? OR CAST(id AS TEXT) = ?",
                    (ref, ref, ref), tek=True)


@api.get("/is-emirleri")
@api_anahtari_gerekli
def is_emri_listesi():
    kosul, prm = [], []
    if request.args.get("durum"):
        kosul.append("durum = ?")
        prm.append(request.args["durum"])
    if request.args.get("musteri_id"):
        kosul.append("musteri_id = ?")
        prm.append(request.args["musteri_id"])
    if request.args.get("guncelleme_sonra"):
        kosul.append("guncelleme > ?")
        prm.append(request.args["guncelleme_sonra"].replace("T", " "))
    sql = "SELECT * FROM is_emirleri" + (" WHERE " + " AND ".join(kosul) if kosul else "") + " ORDER BY id DESC LIMIT 500"
    return jsonify({"is_emirleri": [is_emri_json(x) for x in db.sorgu(sql, prm)]})


@api.post("/is-emirleri")
@api_anahtari_gerekli
def is_emri_ac():
    ie_id, yeni = servis.is_emri_olustur(db.baglan(), govde(), g.ku, kaynak="api")
    ie = db.sorgu("SELECT * FROM is_emirleri WHERE id = ?", (ie_id,), tek=True)
    return jsonify(is_emri_json(ie, ayrintili=True)), 201 if yeni else 200


@api.get("/is-emirleri/<ref>")
@api_anahtari_gerekli
def is_emri_getir(ref):
    ie = _is_emri_bul(ref)
    if not ie:
        return hata(404, "İş emri bulunamadı")
    return jsonify(is_emri_json(ie, ayrintili=True))


@api.post("/is-emirleri/<ref>/iptal")
@api_anahtari_gerekli
def is_emri_iptal_et(ref):
    ie = _is_emri_bul(ref)
    if not ie:
        return hata(404, "İş emri bulunamadı")
    servis.is_emri_iptal(db.baglan(), ie["id"], g.ku, govde().get("neden", ""))
    return jsonify(is_emri_json(db.sorgu("SELECT * FROM is_emirleri WHERE id = ?", (ie["id"],), tek=True)))


# ============================================================ Entegrasyon: tanımlar

@api.get("/teknisyenler")
@api_anahtari_gerekli
def teknisyen_listesi():
    liste = db.sorgu("""SELECT t.id, k.ad, k.kullanici_adi, t.telefon, t.aktif, t.son_enlem, t.son_boylam,
                               t.son_konum_zamani FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id
                        ORDER BY k.ad""")
    return jsonify({"teknisyenler": [dict(x) for x in liste]})


@api.get("/olay-turleri")
@api_anahtari_gerekli
def olay_turu_listesi():
    return jsonify({"olay_turleri": [dict(x) for x in db.sorgu(
        "SELECT id, ad, aciklama, tahmini_sure_dk, yetkinlik_id FROM olay_turleri WHERE aktif = 1 ORDER BY ad")]})


@api.get("/urunler")
@api_anahtari_gerekli
def urun_listesi():
    return jsonify({"urunler": [dict(x) for x in db.sorgu("SELECT * FROM urunler WHERE aktif = 1 ORDER BY ad")]})
