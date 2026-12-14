"""Saha Servis — web uygulaması (planlamacı ve yönetici ekranları) + REST API.

Çalıştırma:  python app.py   (http://localhost:5000, ilk giriş: admin / admin)
"""
import base64
import logging
import secrets
import sqlite3
from datetime import date, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_from_directory,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import db
import servis
from api import anahtar_ozet, api, foto_kaydet
from ayarlar import AYAR
from servis import KuralHatasi, sayi

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = Flask(__name__)
app.config.update(SECRET_KEY=AYAR["gizli_anahtar"], SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=12 * 1024 * 1024)
app.teardown_appcontext(db.kapat)
app.register_blueprint(api)

ROLLER = {"yonetici": "Yönetici", "planlamaci": "Planlamacı", "teknisyen": "Teknisyen"}
GUNLER = {1: "Pzt", 2: "Sal", 3: "Çar", 4: "Per", 5: "Cum", 6: "Cmt", 7: "Paz"}
HERKESE_ACIK = {"giris", "static"}


# ============================================================ Şablon yardımcıları

@app.template_filter("para")
def para(deger):
    try:
        return f"{float(deger):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return ""


@app.template_filter("miktar")
def miktar_filtre(deger):
    try:
        x = float(deger)
    except (TypeError, ValueError):
        return ""
    return str(int(x)) if x == int(x) else f"{x:.2f}".replace(".", ",")


@app.template_filter("tarih")
def tarih(deger):
    """2026-12-08T14:30 → 08.12.2026 14:30 ; 2026-12-08 → 08.12.2026"""
    if not deger:
        return ""
    m = str(deger).replace("T", " ")
    if len(m) >= 10 and m[4] == "-":
        gun = f"{m[8:10]}.{m[5:7]}.{m[0:4]}"
        return f"{gun} {m[11:16]}" if len(m) >= 16 else gun
    return m


@app.template_filter("saat")
def saat(deger):
    return str(deger)[11:16] if deger and len(str(deger)) >= 16 else ""


@app.template_filter("sure")
def sure(dk):
    try:
        dk = int(dk)
    except (TypeError, ValueError):
        return ""
    s, d = divmod(dk, 60)
    return f"{s} sa {d} dk" if s and d else (f"{s} sa" if s else f"{d} dk")


@app.context_processor
def sablon_degiskenleri():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return {"csrf_token": session["csrf"], "IE_DURUM": servis.IS_EMRI_DURUMLARI, "R_DURUM": servis.RANDEVU_DURUMLARI,
            "ONCELIK": servis.ONCELIKLER, "ROLLER": ROLLER, "GUNLER": GUNLER, "kullanici": g.get("kullanici"),
            "bugun": date.today().isoformat(), "sla": servis.sla_durumu, "PB": AYAR["para_birimi"]}


# ============================================================ Oturum, yetki, CSRF

@app.before_request
def oturum_kontrol():
    if request.blueprint == "api":
        return None
    g.kullanici = None
    if session.get("kid"):
        g.kullanici = db.sorgu("SELECT * FROM kullanicilar WHERE id = ? AND aktif = 1", (session["kid"],), tek=True)
    if request.endpoint in HERKESE_ACIK:
        return None
    if not g.kullanici:
        if request.is_json or request.path.startswith("/planlama/"):
            return jsonify({"hata": "Oturum sona erdi, sayfayı yenileyin"}), 401
        return redirect(url_for("giris", sonra=request.path))
    if request.method == "POST":
        gelen = request.form.get("csrf") or request.headers.get("X-CSRF")
        if not gelen or gelen != session.get("csrf"):
            abort(400, "Form süresi doldu, sayfayı yenileyip tekrar deneyin")
    return None


def rol_gerekli(*roller):
    def dekorator(f):
        @wraps(f)
        def sarici(*a, **kw):
            if g.kullanici["rol"] not in roller:
                flash("Bu işlem için yetkiniz yok.", "danger")
                return redirect(request.referrer or url_for("panel"))
            return f(*a, **kw)
        return sarici
    return dekorator


def ku():
    return g.kullanici["kullanici_adi"]


def kural(f):
    """Form işleyen uç noktalarda KuralHatasi'nı kullanıcıya mesaj olarak gösterir."""
    @wraps(f)
    def sarici(*a, **kw):
        try:
            return f(*a, **kw)
        except KuralHatasi as e:
            flash(str(e), "danger")
            return redirect(request.referrer or url_for("panel"))
    return sarici


@app.route("/giris", methods=["GET", "POST"])
def giris():
    if request.method == "POST":
        k = db.sorgu("SELECT * FROM kullanicilar WHERE kullanici_adi = ? AND aktif = 1",
                     (request.form.get("kullanici_adi", "").strip(),), tek=True)
        if k and check_password_hash(k["sifre_ozet"], request.form.get("sifre", "")):
            if k["rol"] == "teknisyen":
                flash("Teknisyenler sisteme mobil uygulamadan giriş yapar.", "warning")
                return render_template("giris.html")
            session.clear()
            session["kid"] = k["id"]
            db.gunluk("giris", "kullanici", k["id"], None, k["kullanici_adi"])
            sonra = request.args.get("sonra", "")
            return redirect(sonra if sonra.startswith("/") and not sonra.startswith("//") else url_for("panel"))
        flash("Kullanıcı adı veya şifre hatalı.", "danger")
    return render_template("giris.html")


@app.post("/cikis")
def cikis():
    session.clear()
    return redirect(url_for("giris"))


@app.route("/sifre", methods=["GET", "POST"])
def sifre_degistir():
    if request.method == "POST":
        if not check_password_hash(g.kullanici["sifre_ozet"], request.form.get("mevcut", "")):
            flash("Mevcut şifre hatalı.", "danger")
        elif len(request.form.get("yeni", "")) < 8:
            flash("Yeni şifre en az 8 karakter olmalıdır.", "danger")
        elif request.form["yeni"] != request.form.get("yeni2"):
            flash("Yeni şifreler eşleşmiyor.", "danger")
        else:
            db.calistir("UPDATE kullanicilar SET sifre_ozet = ? WHERE id = ?",
                        (generate_password_hash(request.form["yeni"]), g.kullanici["id"]))
            flash("Şifreniz değiştirildi.", "success")
            return redirect(url_for("panel"))
    return render_template("sifre.html")


# ============================================================ Genel form altyapısı

def form_degerleri(alanlar):
    """Alan tanımlarına göre formdan değerleri okur, türlerini dönüştürür ve zorunluları denetler."""
    degerler = {}
    for a in alanlar:
        if a.get("tur") == "checkbox":
            degerler[a["ad"]] = 1 if request.form.get(a["ad"]) else 0
            continue
        ham = (request.form.get(a["ad"]) or "").strip()
        if not ham and "varsayilan" in a:
            degerler[a["ad"]] = a["varsayilan"]
            continue
        if a.get("zorunlu") and not ham:
            raise KuralHatasi(f"'{a['etiket']}' alanı zorunludur")
        if a.get("tur") == "number":
            degerler[a["ad"]] = sayi(ham, tam=a.get("tam", False))
        elif a.get("tur") == "select" and a.get("tam_sayi"):
            degerler[a["ad"]] = int(ham) if ham.isdigit() else None
        else:
            degerler[a["ad"]] = ham or None
    return degerler


def kaydet(tablo, alanlar, kayit_id=None, ek=None):
    degerler = form_degerleri(alanlar)
    degerler.update(ek or {})
    try:
        if kayit_id:
            db.calistir(f"UPDATE {tablo} SET {', '.join(k + ' = ?' for k in degerler)} WHERE id = ?",
                        (*degerler.values(), kayit_id))
            return kayit_id
        return db.calistir(f"INSERT INTO {tablo}({', '.join(degerler)}) VALUES ({', '.join('?' * len(degerler))})",
                           tuple(degerler.values()))
    except sqlite3.IntegrityError:
        raise KuralHatasi("Bu kayıt zaten var (aynı ad, kod veya harici kod kullanılıyor)")


def secenekler(sql, parametreler=()):
    return [(str(r[0]), r[1]) for r in db.sorgu(sql, parametreler)]


def genel_form(baslik, alanlar, kayit=None, geri=None, aciklama=None):
    return render_template("form.html", baslik=baslik, alanlar=alanlar, kayit=dict(kayit) if kayit else {},
                           geri=geri or request.referrer, aciklama=aciklama)


# ============================================================ Panel

@app.route("/")
def panel():
    sayilar = {r["durum"]: r["adet"] for r in db.sorgu("SELECT durum, COUNT(*) adet FROM is_emirleri GROUP BY durum")}
    bugun = date.today().isoformat()
    randevu_bugun = {r["durum"]: r["adet"] for r in db.sorgu(
        "SELECT durum, COUNT(*) adet FROM randevular WHERE substr(baslangic, 1, 10) = ? GROUP BY durum", (bugun,))}
    sla_asan = db.sorgu(
        """SELECT i.*, m.ad musteri FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id
           WHERE i.durum IN ('planlanmadi','planlandi','devam') AND i.son_tarih < ? ORDER BY i.son_tarih LIMIT 15""",
        (servis.simdi(),))
    planlanmamis = db.sorgu(
        """SELECT i.*, m.ad musteri FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id
           WHERE i.durum = 'planlanmadi'
           ORDER BY CASE i.oncelik WHEN 'acil' THEN 0 WHEN 'yuksek' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, i.son_tarih
           LIMIT 10""")
    teknisyenler = db.sorgu(
        """SELECT t.id, t.renk, k.ad, t.son_konum_zamani,
                  (SELECT COUNT(*) FROM randevular r WHERE r.teknisyen_id = t.id AND r.durum <> 'iptal'
                     AND substr(r.baslangic, 1, 10) = ?) bugun_is,
                  (SELECT COUNT(*) FROM randevular r WHERE r.teknisyen_id = t.id AND r.durum = 'tamamlandi'
                     AND substr(r.baslangic, 1, 10) = ?) bugun_biten,
                  (SELECT r.durum || '|' || i.no || '|' || i.id FROM randevular r JOIN is_emirleri i ON i.id = r.is_emri_id
                     WHERE r.teknisyen_id = t.id AND r.durum IN ('yolda','iste') LIMIT 1) simdiki
           FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id WHERE t.aktif = 1 ORDER BY k.ad""",
        (bugun, bugun))
    gunluk_biten = db.sorgu(
        """SELECT substr(tamamlanma, 1, 10) gun, COUNT(*) adet FROM is_emirleri
           WHERE tamamlanma >= ? GROUP BY gun ORDER BY gun""", ((date.today() - timedelta(days=13)).isoformat(),))
    ilk_yanit = db.sorgu(
        """SELECT AVG((julianday(r.ise_baslama) - julianday(i.olusturma)) * 24) saat FROM is_emirleri i
           JOIN randevular r ON r.is_emri_id = i.id
           WHERE r.ise_baslama IS NOT NULL AND i.olusturma >= date('now','-30 day')""", tek=True)
    return render_template("panel.html", sayilar=sayilar, randevu_bugun=randevu_bugun, sla_asan=sla_asan,
                           planlanmamis=planlanmamis, teknisyenler=teknisyenler, gunluk_biten=gunluk_biten,
                           ilk_yanit=ilk_yanit["saat"] if ilk_yanit else None)


# ============================================================ Planlama panosu (Schedule Board)

@app.get("/planlama")
def planlama():
    gun = request.args.get("tarih") or date.today().isoformat()
    try:
        servis.zaman_coz(gun)
    except KuralHatasi:
        gun = date.today().isoformat()
    return render_template("planlama.html", gun=gun)


def _planlama_verisi(gun):
    teknisyenler = [dict(r) for r in db.sorgu(
        """SELECT t.id, k.ad, t.renk, t.mesai_baslangic, t.mesai_bitis, t.calisma_gunleri,
                  (SELECT group_concat(y.ad, ', ') FROM teknisyen_yetkinlikleri ty JOIN yetkinlikler y ON y.id = ty.yetkinlik_id
                    WHERE ty.teknisyen_id = t.id) yetkinlikler
           FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id
           WHERE t.aktif = 1 AND k.aktif = 1 ORDER BY k.ad""")]
    randevular = [dict(r) for r in db.sorgu(
        """SELECT r.id, r.teknisyen_id, r.baslangic, r.bitis, r.durum, i.id is_emri_id, i.no, i.ozet, i.oncelik,
                  m.ad musteri, i.adres
           FROM randevular r JOIN is_emirleri i ON i.id = r.is_emri_id JOIN musteriler m ON m.id = i.musteri_id
           WHERE r.durum <> 'iptal' AND substr(r.baslangic, 1, 10) = ? ORDER BY r.baslangic""", (gun,))]
    izinler = [dict(r) for r in db.sorgu(
        "SELECT teknisyen_id, baslangic, bitis, neden FROM izinler WHERE substr(baslangic, 1, 10) <= ? AND substr(bitis, 1, 10) >= ?",
        (gun, gun))]
    bekleyen = []
    for r in db.sorgu(
            """SELECT i.id, i.no, i.ozet, i.oncelik, i.durum, i.tahmini_sure_dk, i.son_tarih, i.tercih_tarihi, i.adres,
                      m.ad musteri, y.ad yetkinlik
               FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id
               LEFT JOIN yetkinlikler y ON y.id = i.yetkinlik_id
               WHERE i.durum = 'planlanmadi'
               ORDER BY CASE i.oncelik WHEN 'acil' THEN 0 WHEN 'yuksek' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
                        i.son_tarih LIMIT 300"""):
        d = dict(r)
        d["sla"] = servis.sla_durumu(r["son_tarih"], r["durum"])
        bekleyen.append(d)
    return {"gun": gun, "teknisyenler": teknisyenler, "randevular": randevular, "izinler": izinler,
            "bekleyen": bekleyen}


@app.get("/planlama/veri")
def planlama_veri():
    gun = request.args.get("tarih") or date.today().isoformat()
    return jsonify(_planlama_verisi(servis.zaman_coz(gun).date().isoformat()))


def _json_islem(fonksiyon):
    try:
        return jsonify({"tamam": True, **(fonksiyon() or {})})
    except KuralHatasi as e:
        return jsonify({"tamam": False, "hata": str(e)}), 422


@app.post("/planlama/randevu")
def planlama_randevu_ekle():
    v = request.get_json(silent=True) or {}

    def isle():
        rid, uyarilar = servis.randevu_olustur(db.baglan(), sayi(v.get("is_emri_id"), tam=True),
                                               sayi(v.get("teknisyen_id"), tam=True), v.get("baslangic"), ku(),
                                               sure_dk=v.get("sure_dk"), zorla=bool(v.get("zorla")))
        return {"randevu_id": rid, "uyarilar": uyarilar}
    return _json_islem(isle)


@app.post("/planlama/randevu/<int:randevu_id>/tasi")
def planlama_randevu_tasi(randevu_id):
    v = request.get_json(silent=True) or {}
    return _json_islem(lambda: {"uyarilar": servis.randevu_tasi(
        db.baglan(), randevu_id, ku(), baslangic=v.get("baslangic"), tek_id=sayi(v.get("teknisyen_id"), tam=True),
        sure_dk=v.get("sure_dk"), zorla=bool(v.get("zorla")))})


@app.post("/planlama/randevu/<int:randevu_id>/iptal")
def planlama_randevu_iptal(randevu_id):
    return _json_islem(lambda: servis.randevu_iptal(db.baglan(), randevu_id, ku()))


@app.get("/planlama/oner/<int:ie_id>")
def planlama_oner(ie_id):
    gun = request.args.get("tarih") or date.today().isoformat()
    try:
        return jsonify({"tamam": True, "oneriler": servis.uygun_teknisyenler(db.baglan(), ie_id, gun)})
    except KuralHatasi as e:
        return jsonify({"tamam": False, "hata": str(e)}), 422


# ============================================================ Harita

@app.get("/harita")
def harita():
    gun = request.args.get("tarih") or date.today().isoformat()
    teknisyenler = [dict(r) for r in db.sorgu(
        """SELECT t.id, k.ad, t.renk, t.son_enlem, t.son_boylam, t.son_konum_zamani FROM teknisyenler t
           JOIN kullanicilar k ON k.id = t.kullanici_id WHERE t.aktif = 1 AND t.son_enlem IS NOT NULL""")]
    isler = [dict(r) for r in db.sorgu(
        """SELECT i.id, i.no, i.ozet, i.durum, i.oncelik, i.enlem, i.boylam, m.ad musteri,
                  (SELECT k.ad FROM randevular r JOIN teknisyenler t ON t.id = r.teknisyen_id
                     JOIN kullanicilar k ON k.id = t.kullanici_id
                   WHERE r.is_emri_id = i.id AND r.durum <> 'iptal' ORDER BY r.baslangic DESC LIMIT 1) teknisyen,
                  (SELECT t.renk FROM randevular r JOIN teknisyenler t ON t.id = r.teknisyen_id
                   WHERE r.is_emri_id = i.id AND r.durum <> 'iptal' ORDER BY r.baslangic DESC LIMIT 1) renk
           FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id
           WHERE i.enlem IS NOT NULL AND (i.durum = 'planlanmadi' OR i.id IN
                 (SELECT is_emri_id FROM randevular WHERE durum <> 'iptal' AND substr(baslangic, 1, 10) = ?))""",
        (gun,))]
    return render_template("harita.html", gun=gun, teknisyenler=teknisyenler, isler=isler)


# ============================================================ İş emirleri

@app.get("/is-emirleri")
def is_emirleri():
    kosul, prm = [], []
    durum = request.args.get("durum", "acik")
    if durum == "acik":
        kosul.append("i.durum IN ('planlanmadi','planlandi','devam')")
    elif durum == "sla":
        kosul.append("i.durum IN ('planlanmadi','planlandi','devam') AND i.son_tarih < ?")
        prm.append(servis.simdi())
    elif durum in servis.IS_EMRI_DURUMLARI:
        kosul.append("i.durum = ?")
        prm.append(durum)
    if request.args.get("oncelik") in servis.ONCELIKLER:
        kosul.append("i.oncelik = ?")
        prm.append(request.args["oncelik"])
    if request.args.get("teknisyen", "").isdigit():
        kosul.append("i.id IN (SELECT is_emri_id FROM randevular WHERE teknisyen_id = ? AND durum <> 'iptal')")
        prm.append(int(request.args["teknisyen"]))
    if request.args.get("musteri", "").isdigit():
        kosul.append("i.musteri_id = ?")
        prm.append(int(request.args["musteri"]))
    ara = request.args.get("ara", "").strip()
    if ara:
        kosul.append("(i.no LIKE ? OR i.ozet LIKE ? OR m.ad LIKE ? OR IFNULL(i.harici_id,'') LIKE ?)")
        prm += [f"%{ara}%"] * 4
    liste = db.sorgu(
        f"""SELECT i.*, m.ad musteri, v.ad varlik,
                   (SELECT k.ad FROM randevular r JOIN teknisyenler t ON t.id = r.teknisyen_id
                      JOIN kullanicilar k ON k.id = t.kullanici_id
                    WHERE r.is_emri_id = i.id AND r.durum <> 'iptal' ORDER BY r.baslangic DESC LIMIT 1) teknisyen,
                   (SELECT r.baslangic FROM randevular r WHERE r.is_emri_id = i.id AND r.durum <> 'iptal'
                    ORDER BY r.baslangic DESC LIMIT 1) randevu
            FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id LEFT JOIN varliklar v ON v.id = i.varlik_id
            {'WHERE ' + ' AND '.join(kosul) if kosul else ''}
            ORDER BY i.id DESC LIMIT 1000""", prm)
    tekler = secenekler("SELECT t.id, k.ad FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id ORDER BY k.ad")
    return render_template("is_emirleri.html", liste=liste, durum=durum, tekler=tekler)


def _is_emri_form_verisi():
    musteriler = db.sorgu("SELECT id, ad, adres FROM musteriler ORDER BY ad")
    varliklar = [dict(r) for r in db.sorgu("SELECT id, musteri_id, ad, seri_no FROM varliklar ORDER BY ad")]
    olaylar = [dict(r) for r in db.sorgu(
        "SELECT id, ad, tahmini_sure_dk, yetkinlik_id FROM olay_turleri WHERE aktif = 1 ORDER BY ad")]
    yetkinlikler = db.sorgu("SELECT id, ad FROM yetkinlikler ORDER BY ad")
    return {"musteriler": musteriler, "varliklar": varliklar, "olaylar": olaylar, "yetkinlikler": yetkinlikler}


@app.route("/is-emirleri/yeni", methods=["GET", "POST"])
@kural
def is_emri_yeni():
    if request.method == "POST":
        ie_id, _ = servis.is_emri_olustur(db.baglan(), request.form.to_dict(), ku())
        flash("İş emri açıldı.", "success")
        if request.form.get("sonra") == "planla":
            return redirect(url_for("planlama", tarih=request.form.get("tercih_tarihi") or None))
        return redirect(url_for("is_emri_detay", ie_id=ie_id))
    on = {"musteri_id": request.args.get("musteri_id"), "varlik_id": request.args.get("varlik_id"), "oncelik": "normal"}
    return render_template("is_emri_form.html", ie=on, yeni=True, **_is_emri_form_verisi())


@app.route("/is-emirleri/<int:ie_id>/duzenle", methods=["GET", "POST"])
@kural
def is_emri_duzenle(ie_id):
    ie = db.sorgu("SELECT * FROM is_emirleri WHERE id = ?", (ie_id,), tek=True) or abort(404)
    if request.method == "POST":
        servis.is_emri_guncelle(db.baglan(), ie_id, request.form.to_dict(), ku())
        flash("İş emri güncellendi.", "success")
        return redirect(url_for("is_emri_detay", ie_id=ie_id))
    return render_template("is_emri_form.html", ie=dict(ie), yeni=False, **_is_emri_form_verisi())


@app.get("/is-emirleri/<int:ie_id>")
def is_emri_detay(ie_id):
    ie = db.sorgu(
        """SELECT i.*, m.ad musteri, m.telefon musteri_tel, m.yetkili, v.ad varlik, v.seri_no, o.ad olay_turu,
                  y.ad yetkinlik, a.ad anlasma
           FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id
           LEFT JOIN varliklar v ON v.id = i.varlik_id LEFT JOIN olay_turleri o ON o.id = i.olay_turu_id
           LEFT JOIN yetkinlikler y ON y.id = i.yetkinlik_id LEFT JOIN anlasmalar a ON a.id = i.anlasma_id
           WHERE i.id = ?""", (ie_id,), tek=True) or abort(404)
    gorevler = db.sorgu("SELECT * FROM is_gorevleri WHERE is_emri_id = ? ORDER BY sira", (ie_id,))
    urunler = db.sorgu("""SELECT iu.*, u.kod, u.ad, u.birim, u.tur, d.ad depo FROM is_urunleri iu
                          JOIN urunler u ON u.id = iu.urun_id LEFT JOIN depolar d ON d.id = iu.depo_id
                          WHERE iu.is_emri_id = ? ORDER BY iu.id""", (ie_id,))
    randevular = db.sorgu("""SELECT r.*, k.ad teknisyen, t.renk FROM randevular r
                             JOIN teknisyenler t ON t.id = r.teknisyen_id JOIN kullanicilar k ON k.id = t.kullanici_id
                             WHERE r.is_emri_id = ? ORDER BY r.baslangic""", (ie_id,))
    notlar = db.sorgu("SELECT * FROM is_notlari WHERE is_emri_id = ? ORDER BY id DESC", (ie_id,))
    gecmis = db.sorgu("""SELECT * FROM islem_gunlugu WHERE (nesne = 'is_emri' AND nesne_id = ?)
                         OR (nesne = 'randevu' AND nesne_id IN (SELECT id FROM randevular WHERE is_emri_id = ?))
                         ORDER BY id DESC LIMIT 100""", (ie_id, ie_id))
    tum_urunler = db.sorgu("SELECT id, kod, ad, birim, tur FROM urunler WHERE aktif = 1 ORDER BY ad")
    depolar = db.sorgu("SELECT id, ad FROM depolar WHERE aktif = 1 ORDER BY tur, ad")
    tekler = secenekler("""SELECT t.id, k.ad FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id
                           WHERE t.aktif = 1 ORDER BY k.ad""")
    return render_template("is_emri_detay.html", ie=ie, gorevler=gorevler, urunler=urunler, randevular=randevular,
                           notlar=notlar, gecmis=gecmis, tum_urunler=tum_urunler, depolar=depolar, tekler=tekler,
                           tutar=servis.is_emri_tutari(db.baglan(), ie_id))


@app.post("/is-emirleri/<int:ie_id>/islem")
@kural
def is_emri_islem(ie_id):
    """Detay sayfasındaki tüm küçük formlar tek uç noktaya gelir; `islem` alanı ne yapılacağını söyler."""
    con, f, islem = db.baglan(), request.form, request.form.get("islem")
    if islem == "gorev_ekle":
        servis.gorev_ekle(con, ie_id, f.get("ad"), ku())
    elif islem == "gorev_isaretle":
        servis.gorev_isaretle(con, ie_id, int(f["gorev_id"]), f.get("tamamlandi") == "1", ku(), f.get("sonuc"))
    elif islem == "gorev_sil":
        servis.gorev_sil(con, ie_id, int(f["gorev_id"]))
    elif islem == "urun_tahmini":
        servis.urun_tahmini_ekle(con, ie_id, sayi(f.get("urun_id"), tam=True), f.get("miktar"), ku())
    elif islem == "urun_kullan":
        servis.urun_kullan(con, ie_id, sayi(f.get("urun_id"), tam=True), f.get("miktar"), ku(),
                           depo_id=sayi(f.get("depo_id"), tam=True), is_urun_id=sayi(f.get("is_urun_id"), tam=True))
    elif islem == "urun_sil":
        servis.urun_satiri_sil(con, ie_id, int(f["is_urun_id"]), ku())
    elif islem == "not":
        foto = None
        dosya = request.files.get("foto")
        if dosya and dosya.filename:
            foto = foto_kaydet(base64.b64encode(dosya.read()).decode())
        servis.not_ekle(con, ie_id, ku(), f.get("metin"), foto)
    elif islem == "randevu":
        _, uyarilar = servis.randevu_olustur(con, ie_id, sayi(f.get("teknisyen_id"), tam=True), f.get("baslangic"),
                                             ku(), sure_dk=f.get("sure_dk"), zorla=bool(f.get("zorla")))
        for u in uyarilar:
            flash(u, "warning")
    elif islem == "randevu_iptal":
        servis.randevu_iptal(con, int(f["randevu_id"]), ku())
    elif islem == "randevu_durum":
        servis.randevu_durum(con, int(f["randevu_id"]), f.get("durum"), ku())
    elif islem == "kapat":
        servis.is_emri_kapat(con, ie_id, ku(), f.get("kapanis_notu"))
    elif islem == "iptal":
        servis.is_emri_iptal(con, ie_id, ku(), f.get("neden"))
    else:
        abort(400)
    flash("Kaydedildi.", "success")
    return redirect(url_for("is_emri_detay", ie_id=ie_id) + (f"#{f.get('bolum')}" if f.get("bolum") else ""))


@app.get("/yuklemeler/<path:ad>")
def yukleme(ad):
    if not db.sorgu("SELECT 1 FROM is_notlari WHERE foto = ?", (ad,), tek=True):
        abort(404)
    return send_from_directory(AYAR["yukleme_klasoru"], ad)


@app.get("/is-emirleri/<int:ie_id>/servis-formu")
def servis_formu(ie_id):
    """Müşteriye verilecek yazdırılabilir servis formu (imzalı)."""
    ie = db.sorgu("""SELECT i.*, m.ad musteri, m.adres musteri_adres, m.vkn_tckn, v.ad varlik, v.seri_no, v.marka_model
                     FROM is_emirleri i JOIN musteriler m ON m.id = i.musteri_id
                     LEFT JOIN varliklar v ON v.id = i.varlik_id WHERE i.id = ?""", (ie_id,), tek=True) or abort(404)
    return render_template(
        "servis_formu.html", ie=ie,
        gorevler=db.sorgu("SELECT * FROM is_gorevleri WHERE is_emri_id = ? ORDER BY sira", (ie_id,)),
        urunler=db.sorgu("""SELECT iu.*, u.kod, u.ad, u.birim FROM is_urunleri iu JOIN urunler u ON u.id = iu.urun_id
                            WHERE iu.is_emri_id = ? AND iu.durum = 'kullanildi'""", (ie_id,)),
        randevular=db.sorgu("""SELECT r.*, k.ad teknisyen FROM randevular r JOIN teknisyenler t ON t.id = r.teknisyen_id
                               JOIN kullanicilar k ON k.id = t.kullanici_id
                               WHERE r.is_emri_id = ? AND r.durum = 'tamamlandi'""", (ie_id,)),
        tutar=servis.is_emri_tutari(db.baglan(), ie_id), kdv_orani=AYAR["kdv_orani"])


# ============================================================ Müşteriler ve varlıklar

MUSTERI_FORM = [
    {"ad": "ad", "etiket": "Müşteri adı / unvan", "zorunlu": True, "gen": 6},
    {"ad": "vkn_tckn", "etiket": "VKN / TCKN", "gen": 3},
    {"ad": "harici_id", "etiket": "Harici kod (ERP)", "gen": 3},
    {"ad": "yetkili", "etiket": "Yetkili kişi", "gen": 4},
    {"ad": "telefon", "etiket": "Telefon", "gen": 4},
    {"ad": "eposta", "etiket": "E-posta", "tur": "email", "gen": 4},
    {"ad": "adres", "etiket": "Adres", "tur": "textarea", "gen": 8},
    {"ad": "sehir", "etiket": "Şehir", "gen": 4},
    {"ad": "enlem", "etiket": "Enlem", "tur": "number", "gen": 3},
    {"ad": "boylam", "etiket": "Boylam", "tur": "number", "gen": 3},
    {"ad": "notlar", "etiket": "Notlar (teknisyen görür)", "tur": "textarea", "gen": 12},
]

VARLIK_FORM = [
    {"ad": "ad", "etiket": "Varlık / cihaz adı", "zorunlu": True, "gen": 6},
    {"ad": "marka_model", "etiket": "Marka / model", "gen": 6},
    {"ad": "seri_no", "etiket": "Seri no", "gen": 4},
    {"ad": "konum", "etiket": "Sahadaki yeri", "gen": 8, "yardim": "Örn. Bodrum kat kazan dairesi"},
    {"ad": "kurulum_tarihi", "etiket": "Kurulum tarihi", "tur": "date", "gen": 4},
    {"ad": "garanti_bitis", "etiket": "Garanti bitişi", "tur": "date", "gen": 4},
    {"ad": "notlar", "etiket": "Notlar", "tur": "textarea", "gen": 12},
]


@app.get("/musteriler")
def musteriler():
    ara = request.args.get("ara", "").strip()
    liste = db.sorgu(
        """SELECT m.*, (SELECT COUNT(*) FROM varliklar v WHERE v.musteri_id = m.id) varlik_adet,
                  (SELECT COUNT(*) FROM is_emirleri i WHERE i.musteri_id = m.id
                     AND i.durum IN ('planlanmadi','planlandi','devam')) acik_is
           FROM musteriler m WHERE m.ad LIKE ? OR IFNULL(m.vkn_tckn,'') LIKE ? OR IFNULL(m.sehir,'') LIKE ?
           ORDER BY m.ad LIMIT 1000""", (f"%{ara}%",) * 3)
    return render_template("musteriler.html", liste=liste, ara=ara)


@app.route("/musteriler/yeni", methods=["GET", "POST"])
@app.route("/musteriler/<int:musteri_id>/duzenle", methods=["GET", "POST"])
@kural
def musteri_form(musteri_id=None):
    kayit = db.sorgu("SELECT * FROM musteriler WHERE id = ?", (musteri_id,), tek=True) if musteri_id else None
    if musteri_id and not kayit:
        abort(404)
    if request.method == "POST":
        mid = kaydet("musteriler", MUSTERI_FORM, musteri_id)
        flash("Müşteri kaydedildi.", "success")
        return redirect(url_for("musteri_detay", musteri_id=mid))
    return genel_form("Müşteri" if musteri_id else "Yeni müşteri", MUSTERI_FORM, kayit,
                      aciklama="Konumu haritaya tıklayarak işaretleyebilirsiniz. Konum, uygun teknisyen önerisinde "
                               "yol süresi hesabı için kullanılır.")


@app.get("/musteriler/<int:musteri_id>")
def musteri_detay(musteri_id):
    m = db.sorgu("SELECT * FROM musteriler WHERE id = ?", (musteri_id,), tek=True) or abort(404)
    varliklar = db.sorgu("""SELECT v.*, (SELECT COUNT(*) FROM is_emirleri i WHERE i.varlik_id = v.id) is_adet
                            FROM varliklar v WHERE v.musteri_id = ? ORDER BY v.ad""", (musteri_id,))
    isler = db.sorgu("""SELECT i.*, v.ad varlik FROM is_emirleri i LEFT JOIN varliklar v ON v.id = i.varlik_id
                        WHERE i.musteri_id = ? ORDER BY i.id DESC LIMIT 200""", (musteri_id,))
    anlasmalar = db.sorgu("""SELECT a.*, o.ad olay_turu FROM anlasmalar a JOIN olay_turleri o ON o.id = a.olay_turu_id
                             WHERE a.musteri_id = ? ORDER BY a.aktif DESC, a.sonraki_tarih""", (musteri_id,))
    return render_template("musteri_detay.html", m=m, varliklar=varliklar, isler=isler, anlasmalar=anlasmalar)


@app.route("/musteriler/<int:musteri_id>/varlik", methods=["GET", "POST"])
@app.route("/varliklar/<int:varlik_id>/duzenle", methods=["GET", "POST"])
@kural
def varlik_form(musteri_id=None, varlik_id=None):
    kayit = db.sorgu("SELECT * FROM varliklar WHERE id = ?", (varlik_id,), tek=True) if varlik_id else None
    if varlik_id and not kayit:
        abort(404)
    musteri_id = kayit["musteri_id"] if kayit else musteri_id
    if not db.sorgu("SELECT 1 FROM musteriler WHERE id = ?", (musteri_id,), tek=True):
        abort(404)
    if request.method == "POST":
        kaydet("varliklar", VARLIK_FORM, varlik_id, ek=None if varlik_id else {"musteri_id": musteri_id})
        flash("Varlık kaydedildi.", "success")
        return redirect(url_for("musteri_detay", musteri_id=musteri_id))
    return genel_form("Varlık" if varlik_id else "Yeni varlık", VARLIK_FORM, kayit,
                      geri=url_for("musteri_detay", musteri_id=musteri_id))


@app.get("/varliklar/<int:varlik_id>")
def varlik_detay(varlik_id):
    v = db.sorgu("""SELECT v.*, m.ad musteri FROM varliklar v JOIN musteriler m ON m.id = v.musteri_id
                    WHERE v.id = ?""", (varlik_id,), tek=True) or abort(404)
    isler = db.sorgu("""SELECT i.*, (SELECT group_concat(u.ad || ' x' || iu.miktar, ', ') FROM is_urunleri iu
                                     JOIN urunler u ON u.id = iu.urun_id
                                     WHERE iu.is_emri_id = i.id AND iu.durum = 'kullanildi') parcalar
                        FROM is_emirleri i WHERE i.varlik_id = ? ORDER BY i.id DESC""", (varlik_id,))
    return render_template("varlik_detay.html", v=v, isler=isler)


# ============================================================ Bakım anlaşmaları

def anlasma_formu():
    return [
        {"ad": "ad", "etiket": "Anlaşma adı", "zorunlu": True, "gen": 6},
        {"ad": "musteri_id", "etiket": "Müşteri", "tur": "select", "tam_sayi": True, "zorunlu": True, "gen": 6,
         "secenekler": secenekler("SELECT id, ad FROM musteriler ORDER BY ad")},
        {"ad": "varlik_id", "etiket": "Varlık (isteğe bağlı)", "tur": "select", "tam_sayi": True, "gen": 6,
         "secenekler": secenekler("""SELECT v.id, m.ad || ' / ' || v.ad || IFNULL(' (' || v.seri_no || ')', '')
                                     FROM varliklar v JOIN musteriler m ON m.id = v.musteri_id ORDER BY m.ad, v.ad"""),
         "yardim": "Seçilen varlık, seçilen müşteriye ait olmalıdır"},
        {"ad": "olay_turu_id", "etiket": "Olay türü (yapılacak iş)", "tur": "select", "tam_sayi": True,
         "zorunlu": True, "gen": 6, "secenekler": secenekler("SELECT id, ad FROM olay_turleri WHERE aktif = 1 ORDER BY ad")},
        {"ad": "oncelik", "etiket": "Öncelik", "tur": "select", "gen": 3,
         "secenekler": [(k, v[0]) for k, v in servis.ONCELIKLER.items()]},
        {"ad": "periyot_gun", "etiket": "Periyot (gün)", "tur": "number", "tam": True, "zorunlu": True, "gen": 3,
         "yardim": "Örn. 30 aylık, 90 üç aylık, 365 yıllık"},
        {"ad": "baslangic", "etiket": "Başlangıç", "tur": "date", "zorunlu": True, "gen": 3},
        {"ad": "bitis", "etiket": "Bitiş", "tur": "date", "gen": 3},
        {"ad": "sonraki_tarih", "etiket": "Sonraki bakım tarihi", "tur": "date", "gen": 3,
         "yardim": "Boş bırakılırsa başlangıç tarihi"},
        {"ad": "aktif", "etiket": "Aktif", "tur": "checkbox", "gen": 3},
        {"ad": "notlar", "etiket": "Notlar (iş emrine açıklama olarak geçer)", "tur": "textarea", "gen": 12},
    ]


@app.get("/anlasmalar")
def anlasmalar():
    liste = db.sorgu("""SELECT a.*, m.ad musteri, v.ad varlik, o.ad olay_turu,
                               (SELECT COUNT(*) FROM is_emirleri i WHERE i.anlasma_id = a.id) is_adet
                        FROM anlasmalar a JOIN musteriler m ON m.id = a.musteri_id
                        LEFT JOIN varliklar v ON v.id = a.varlik_id JOIN olay_turleri o ON o.id = a.olay_turu_id
                        ORDER BY a.aktif DESC, a.sonraki_tarih""")
    return render_template("anlasmalar.html", liste=liste, on_gun=AYAR["anlasma_on_gun"])


@app.route("/anlasmalar/yeni", methods=["GET", "POST"])
@app.route("/anlasmalar/<int:anlasma_id>", methods=["GET", "POST"])
@kural
def anlasma_form(anlasma_id=None):
    kayit = db.sorgu("SELECT * FROM anlasmalar WHERE id = ?", (anlasma_id,), tek=True) if anlasma_id else None
    if anlasma_id and not kayit:
        abort(404)
    alanlar = anlasma_formu()
    if request.method == "POST":
        degerler = form_degerleri(alanlar)
        if degerler["varlik_id"]:
            v = db.sorgu("SELECT musteri_id FROM varliklar WHERE id = ?", (degerler["varlik_id"],), tek=True)
            if not v or v["musteri_id"] != degerler["musteri_id"]:
                raise KuralHatasi("Seçilen varlık bu müşteriye ait değil")
        if not degerler["periyot_gun"] or degerler["periyot_gun"] < 1:
            raise KuralHatasi("Periyot en az 1 gün olmalıdır")
        ek = {"sonraki_tarih": degerler["sonraki_tarih"] or degerler["baslangic"],
              "oncelik": degerler["oncelik"] or "normal"}
        kaydet("anlasmalar", alanlar, anlasma_id, ek=ek)
        flash("Anlaşma kaydedildi.", "success")
        return redirect(url_for("anlasmalar"))
    on = dict(kayit) if kayit else {"aktif": 1, "periyot_gun": 90, "oncelik": "normal",
                                    "musteri_id": request.args.get("musteri_id"),
                                    "baslangic": date.today().isoformat()}
    return render_template("form.html", baslik="Bakım anlaşması", alanlar=alanlar, kayit=on,
                           geri=url_for("anlasmalar"),
                           aciklama=f"Sonraki bakım tarihine {AYAR['anlasma_on_gun']} gün kala otomatik iş emri açılır. "
                                    "İş emrinin görevleri ve parçaları seçilen olay türünden gelir.")


@app.post("/anlasmalar/isle")
@rol_gerekli("yonetici", "planlamaci")
def anlasma_isle():
    adet = servis.anlasmalari_isle(db.baglan(), ku())
    flash(f"{adet} periyodik iş emri açıldı." if adet else "Zamanı gelen bakım yok.", "success" if adet else "info")
    return redirect(url_for("anlasmalar"))


# ============================================================ Teknisyenler

@app.get("/teknisyenler")
def teknisyenler():
    liste = db.sorgu(
        """SELECT t.*, k.ad, k.kullanici_adi, k.aktif kullanici_aktif, d.ad depo,
                  (SELECT group_concat(y.ad || ' (' || ty.seviye || ')', ', ') FROM teknisyen_yetkinlikleri ty
                     JOIN yetkinlikler y ON y.id = ty.yetkinlik_id WHERE ty.teknisyen_id = t.id) yetkinlikler
           FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id LEFT JOIN depolar d ON d.id = t.depo_id
           ORDER BY t.aktif DESC, k.ad""")
    return render_template("teknisyenler.html", liste=liste)


@app.route("/teknisyenler/yeni", methods=["GET", "POST"])
@app.route("/teknisyenler/<int:tek_id>", methods=["GET", "POST"])
@rol_gerekli("yonetici", "planlamaci")
@kural
def teknisyen_form(tek_id=None):
    t = db.sorgu("""SELECT t.*, k.ad, k.kullanici_adi FROM teknisyenler t JOIN kullanicilar k ON k.id = t.kullanici_id
                    WHERE t.id = ?""", (tek_id,), tek=True) if tek_id else None
    if tek_id and not t:
        abort(404)
    con = db.baglan()
    if request.method == "POST":
        f = request.form
        ad, kadi, sifre = f.get("ad", "").strip(), f.get("kullanici_adi", "").strip(), f.get("sifre", "")
        if not ad or not kadi:
            raise KuralHatasi("Ad ve kullanıcı adı zorunludur")
        if not t and len(sifre) < 8:
            raise KuralHatasi("Şifre en az 8 karakter olmalıdır")
        if sifre and len(sifre) < 8:
            raise KuralHatasi("Şifre en az 8 karakter olmalıdır")
        gunler = ",".join(sorted(f.getlist("calisma_gunleri"))) or "1,2,3,4,5"
        mb = servis.saat_normalle(f.get("mesai_baslangic") or "08:00", "Mesai başlangıcı")
        mbt = servis.saat_normalle(f.get("mesai_bitis") or "18:00", "Mesai bitişi")
        if mb >= mbt:
            raise KuralHatasi("Mesai bitişi başlangıçtan sonra olmalıdır")
        depo_id = None if f.get("depo_id") == "yeni" else sayi(f.get("depo_id"), tam=True)
        try:
            if f.get("depo_id") == "yeni":
                depo_id = con.execute("INSERT INTO depolar(ad, tur) VALUES (?, 'arac')", (f"Araç – {ad}",)).lastrowid
            if t:
                con.execute("UPDATE kullanicilar SET ad = ?, kullanici_adi = ?, aktif = ? WHERE id = ?",
                            (ad, kadi, 1 if f.get("aktif") else 0, t["kullanici_id"]))
                if sifre:
                    con.execute("UPDATE kullanicilar SET sifre_ozet = ? WHERE id = ?",
                                (generate_password_hash(sifre), t["kullanici_id"]))
                kid = t["kullanici_id"]
            else:
                kid = con.execute("INSERT INTO kullanicilar(kullanici_adi, ad, sifre_ozet, rol) VALUES (?,?,?, 'teknisyen')",
                                  (kadi, ad, generate_password_hash(sifre))).lastrowid
            degerler = (f.get("telefon"), f.get("renk") or "#0d6efd", mb, mbt, gunler, f.get("baslangic_adresi"),
                        sayi(f.get("baslangic_enlem")), sayi(f.get("baslangic_boylam")), depo_id,
                        1 if f.get("aktif") else 0)
            if t:
                con.execute("""UPDATE teknisyenler SET telefon = ?, renk = ?, mesai_baslangic = ?, mesai_bitis = ?,
                               calisma_gunleri = ?, baslangic_adresi = ?, baslangic_enlem = ?, baslangic_boylam = ?,
                               depo_id = ?, aktif = ? WHERE id = ?""", (*degerler, tek_id))
            else:
                tek_id = con.execute("""INSERT INTO teknisyenler(telefon, renk, mesai_baslangic, mesai_bitis,
                                        calisma_gunleri, baslangic_adresi, baslangic_enlem, baslangic_boylam, depo_id,
                                        aktif, kullanici_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                                     (*degerler, kid)).lastrowid
            con.execute("DELETE FROM teknisyen_yetkinlikleri WHERE teknisyen_id = ?", (tek_id,))
            for y in db.sorgu("SELECT id FROM yetkinlikler"):
                seviye = f.get(f"yetkinlik_{y['id']}")
                if seviye in ("1", "2", "3"):
                    con.execute("INSERT INTO teknisyen_yetkinlikleri(teknisyen_id, yetkinlik_id, seviye) VALUES (?,?,?)",
                                (tek_id, y["id"], int(seviye)))
            if not (1 if f.get("aktif") else 0):
                con.execute("DELETE FROM mobil_oturumlar WHERE kullanici_id = ?", (kid,))
            con.commit()
        except sqlite3.IntegrityError:
            con.rollback()
            raise KuralHatasi("Bu kullanıcı adı veya depo adı zaten kullanılıyor")
        db.gunluk("teknisyen_kaydet", "teknisyen", tek_id, ad, ku())
        flash("Teknisyen kaydedildi.", "success")
        return redirect(url_for("teknisyen_form", tek_id=tek_id))
    yetkinlikler = db.sorgu("SELECT * FROM yetkinlikler ORDER BY ad")
    mevcut = {r["yetkinlik_id"]: r["seviye"] for r in db.sorgu(
        "SELECT * FROM teknisyen_yetkinlikleri WHERE teknisyen_id = ?", (tek_id or 0,))}
    depolar = db.sorgu("SELECT * FROM depolar WHERE aktif = 1 ORDER BY tur, ad")
    izinler = db.sorgu("SELECT * FROM izinler WHERE teknisyen_id = ? AND bitis >= ? ORDER BY baslangic",
                       (tek_id or 0, date.today().isoformat()))
    return render_template("teknisyen_form.html", t=dict(t) if t else {"aktif": 1, "calisma_gunleri": "1,2,3,4,5",
                                                                         "mesai_baslangic": "08:00",
                                                                         "mesai_bitis": "18:00", "renk": "#0d6efd"},
                           yetkinlikler=yetkinlikler, mevcut=mevcut, depolar=depolar, izinler=izinler)


@app.post("/teknisyenler/<int:tek_id>/izin")
@rol_gerekli("yonetici", "planlamaci")
@kural
def izin_ekle(tek_id):
    f = request.form
    if f.get("sil"):
        db.calistir("DELETE FROM izinler WHERE id = ? AND teknisyen_id = ?", (int(f["sil"]), tek_id))
    else:
        bas, bit = servis.zaman_coz(f.get("baslangic")), servis.zaman_coz(f.get("bitis"))
        if bit <= bas:
            raise KuralHatasi("İzin bitişi başlangıçtan sonra olmalıdır")
        db.calistir("INSERT INTO izinler(teknisyen_id, baslangic, bitis, neden) VALUES (?,?,?,?)",
                    (tek_id, servis.zaman_yaz(bas), servis.zaman_yaz(bit), f.get("neden")))
    flash("İzinler güncellendi.", "success")
    return redirect(url_for("teknisyen_form", tek_id=tek_id) + "#izinler")


# ============================================================ Ürünler ve stok

URUN_FORM = [
    {"ad": "kod", "etiket": "Kod", "zorunlu": True, "gen": 3},
    {"ad": "ad", "etiket": "Ad", "zorunlu": True, "gen": 6},
    {"ad": "tur", "etiket": "Tür", "tur": "select", "zorunlu": True, "gen": 3,
     "secenekler": [("parca", "Parça (stoklu)"), ("hizmet", "Hizmet / işçilik")]},
    {"ad": "birim", "etiket": "Birim", "gen": 3, "varsayilan": "Adet", "yardim": "Adet, Metre, Saat, Litre..."},
    {"ad": "fiyat", "etiket": "Birim fiyat (KDV hariç)", "tur": "number", "varsayilan": 0, "gen": 3},
    {"ad": "aktif", "etiket": "Aktif", "tur": "checkbox", "gen": 3},
]


@app.get("/urunler")
def urunler():
    depolar = db.sorgu("SELECT * FROM depolar WHERE aktif = 1 ORDER BY tur, ad")
    liste = db.sorgu("SELECT * FROM urunler ORDER BY aktif DESC, tur, ad")
    stok = {(r["urun_id"], r["depo_id"]): r["miktar"] for r in db.sorgu("SELECT * FROM stok")}
    return render_template("urunler.html", liste=liste, depolar=depolar, stok=stok)


@app.route("/urunler/yeni", methods=["GET", "POST"])
@app.route("/urunler/<int:urun_id>", methods=["GET", "POST"])
@rol_gerekli("yonetici", "planlamaci")
@kural
def urun_form(urun_id=None):
    kayit = db.sorgu("SELECT * FROM urunler WHERE id = ?", (urun_id,), tek=True) if urun_id else None
    if urun_id and not kayit:
        abort(404)
    if request.method == "POST":
        kaydet("urunler", URUN_FORM, urun_id)
        flash("Ürün kaydedildi.", "success")
        return redirect(url_for("urunler"))
    return genel_form("Ürün / hizmet", URUN_FORM, kayit or {"aktif": 1, "birim": "Adet", "tur": "parca", "fiyat": 0},
                      geri=url_for("urunler"))


@app.route("/stok", methods=["GET", "POST"])
@kural
def stok_islem():
    con = db.baglan()
    if request.method == "POST":
        f = request.form
        islem = f.get("islem")
        if islem == "depo":
            if not f.get("ad", "").strip():
                raise KuralHatasi("Depo adı zorunludur")
            try:
                db.calistir("INSERT INTO depolar(ad, tur) VALUES (?,?)",
                            (f["ad"].strip(), "arac" if f.get("tur") == "arac" else "merkez"))
            except sqlite3.IntegrityError:
                raise KuralHatasi("Bu adla bir depo zaten var")
        elif islem == "transfer":
            servis.stok_transfer(con, sayi(f.get("kaynak_id"), tam=True), sayi(f.get("hedef_id"), tam=True),
                                 sayi(f.get("urun_id"), tam=True), f.get("miktar"), ku())
        elif islem in ("giris", "sayim"):
            depo_id, urun_id, miktar = sayi(f.get("depo_id"), tam=True), sayi(f.get("urun_id"), tam=True), sayi(f.get("miktar"))
            if not depo_id or not urun_id or miktar is None:
                raise KuralHatasi("Depo, ürün ve miktar zorunludur")
            if islem == "sayim":
                mevcut = con.execute("SELECT miktar FROM stok WHERE depo_id = ? AND urun_id = ?",
                                     (depo_id, urun_id)).fetchone()
                miktar = miktar - (mevcut["miktar"] if mevcut else 0)
            elif miktar <= 0:
                raise KuralHatasi("Giriş miktarı sıfırdan büyük olmalıdır")
            servis.stok_degistir(con, depo_id, urun_id, miktar, islem, ku(), f.get("aciklama"))
            con.commit()
        flash("Stok işlemi kaydedildi.", "success")
        return redirect(url_for("stok_islem"))
    depolar = db.sorgu("SELECT * FROM depolar WHERE aktif = 1 ORDER BY tur, ad")
    parcalar = db.sorgu("SELECT * FROM urunler WHERE aktif = 1 AND tur = 'parca' ORDER BY ad")
    hareketler = db.sorgu("""SELECT h.*, d.ad depo, u.kod, u.ad urun, i.no FROM stok_hareketleri h
                             JOIN depolar d ON d.id = h.depo_id JOIN urunler u ON u.id = h.urun_id
                             LEFT JOIN is_emirleri i ON i.id = h.is_emri_id ORDER BY h.id DESC LIMIT 300""")
    eksi = db.sorgu("""SELECT s.*, d.ad depo, u.kod, u.ad urun FROM stok s JOIN depolar d ON d.id = s.depo_id
                       JOIN urunler u ON u.id = s.urun_id WHERE s.miktar < 0""")
    return render_template("stok.html", depolar=depolar, parcalar=parcalar, hareketler=hareketler, eksi=eksi)


# ============================================================ Tanımlar: yetkinlikler ve olay türleri

@app.route("/tanimlar", methods=["GET", "POST"])
@kural
def tanimlar():
    if request.method == "POST":
        if g.kullanici["rol"] not in ("yonetici", "planlamaci"):
            abort(403)
        f = request.form
        if f.get("sil_yetkinlik"):
            yid = int(f["sil_yetkinlik"])
            if db.sorgu("SELECT 1 FROM is_emirleri WHERE yetkinlik_id = ? UNION SELECT 1 FROM olay_turleri WHERE yetkinlik_id = ?",
                        (yid, yid), tek=True):
                raise KuralHatasi("Bu yetkinlik iş emri veya olay türlerinde kullanılıyor, silinemez")
            db.calistir("DELETE FROM yetkinlikler WHERE id = ?", (yid,))
        else:
            if not f.get("ad", "").strip():
                raise KuralHatasi("Yetkinlik adı zorunludur")
            try:
                db.calistir("INSERT INTO yetkinlikler(ad, aciklama) VALUES (?,?)", (f["ad"].strip(), f.get("aciklama")))
            except sqlite3.IntegrityError:
                raise KuralHatasi("Bu yetkinlik zaten var")
        flash("Kaydedildi.", "success")
        return redirect(url_for("tanimlar"))
    yetkinlikler = db.sorgu("""SELECT y.*, (SELECT COUNT(*) FROM teknisyen_yetkinlikleri ty WHERE ty.yetkinlik_id = y.id) tek_adet
                               FROM yetkinlikler y ORDER BY y.ad""")
    olaylar = db.sorgu("""SELECT o.*, y.ad yetkinlik,
                                 (SELECT COUNT(*) FROM olay_turu_gorevleri g WHERE g.olay_turu_id = o.id) gorev_adet,
                                 (SELECT COUNT(*) FROM olay_turu_urunleri u WHERE u.olay_turu_id = o.id) urun_adet
                          FROM olay_turleri o LEFT JOIN yetkinlikler y ON y.id = o.yetkinlik_id ORDER BY o.aktif DESC, o.ad""")
    return render_template("tanimlar.html", yetkinlikler=yetkinlikler, olaylar=olaylar)


@app.route("/olay-turleri/yeni", methods=["GET", "POST"])
@app.route("/olay-turleri/<int:olay_id>", methods=["GET", "POST"])
@rol_gerekli("yonetici", "planlamaci")
@kural
def olay_turu_form(olay_id=None):
    o = db.sorgu("SELECT * FROM olay_turleri WHERE id = ?", (olay_id,), tek=True) if olay_id else None
    if olay_id and not o:
        abort(404)
    con = db.baglan()
    if request.method == "POST":
        f = request.form
        ad = f.get("ad", "").strip()
        if not ad:
            raise KuralHatasi("Olay türü adı zorunludur")
        sure_dk = servis.sure_dogrula(sayi(f.get("tahmini_sure_dk"), tam=True) or 60)
        degerler = (ad, f.get("aciklama"), sure_dk, sayi(f.get("yetkinlik_id"), tam=True), 1 if f.get("aktif") else 0)
        try:
            if o:
                con.execute("UPDATE olay_turleri SET ad = ?, aciklama = ?, tahmini_sure_dk = ?, yetkinlik_id = ?, aktif = ? "
                            "WHERE id = ?", (*degerler, olay_id))
            else:
                olay_id = con.execute("INSERT INTO olay_turleri(ad, aciklama, tahmini_sure_dk, yetkinlik_id, aktif) "
                                      "VALUES (?,?,?,?,?)", degerler).lastrowid
        except sqlite3.IntegrityError:
            raise KuralHatasi("Bu adla bir olay türü zaten var")
        con.execute("DELETE FROM olay_turu_gorevleri WHERE olay_turu_id = ?", (olay_id,))
        gorevler = [s.strip() for s in f.get("gorevler", "").splitlines() if s.strip()]
        for i, gorev in enumerate(gorevler, 1):
            con.execute("INSERT INTO olay_turu_gorevleri(olay_turu_id, sira, ad) VALUES (?,?,?)", (olay_id, i, gorev))
        con.execute("DELETE FROM olay_turu_urunleri WHERE olay_turu_id = ?", (olay_id,))
        for urun_id, miktar in zip(f.getlist("urun_id"), f.getlist("urun_miktar")):
            if urun_id.isdigit() and sayi(miktar):
                con.execute("INSERT OR REPLACE INTO olay_turu_urunleri(olay_turu_id, urun_id, miktar) VALUES (?,?,?)",
                            (olay_id, int(urun_id), sayi(miktar)))
        con.commit()
        flash("Olay türü kaydedildi.", "success")
        return redirect(url_for("tanimlar"))
    gorevler = db.sorgu("SELECT ad FROM olay_turu_gorevleri WHERE olay_turu_id = ? ORDER BY sira", (olay_id or 0,))
    olay_urunleri = db.sorgu("SELECT * FROM olay_turu_urunleri WHERE olay_turu_id = ?", (olay_id or 0,))
    return render_template("olay_turu_form.html", o=dict(o) if o else {"aktif": 1, "tahmini_sure_dk": 60},
                           gorevler="\n".join(r["ad"] for r in gorevler), olay_urunleri=olay_urunleri,
                           yetkinlikler=db.sorgu("SELECT * FROM yetkinlikler ORDER BY ad"),
                           urunler=db.sorgu("SELECT * FROM urunler WHERE aktif = 1 ORDER BY ad"))


# ============================================================ Yönetim

@app.route("/yonetim", methods=["GET", "POST"])
@rol_gerekli("yonetici")
@kural
def yonetim():
    yeni_anahtar = None
    if request.method == "POST":
        f = request.form
        islem = f.get("islem")
        if islem == "kullanici":
            if f.get("rol") not in ("yonetici", "planlamaci"):
                raise KuralHatasi("Teknisyenler Teknisyenler sayfasından eklenir")
            if len(f.get("sifre", "")) < 8:
                raise KuralHatasi("Şifre en az 8 karakter olmalıdır")
            try:
                db.calistir("INSERT INTO kullanicilar(kullanici_adi, ad, sifre_ozet, rol) VALUES (?,?,?,?)",
                            (f["kullanici_adi"].strip(), f.get("ad", "").strip(),
                             generate_password_hash(f["sifre"]), f["rol"]))
            except sqlite3.IntegrityError:
                raise KuralHatasi("Bu kullanıcı adı zaten var")
            flash("Kullanıcı eklendi.", "success")
        elif islem == "kullanici_durum":
            kid = int(f["kullanici_id"])
            if kid == g.kullanici["id"]:
                raise KuralHatasi("Kendi hesabınızı pasifleştiremezsiniz")
            db.calistir("UPDATE kullanicilar SET aktif = 1 - aktif WHERE id = ?", (kid,))
            db.calistir("DELETE FROM mobil_oturumlar WHERE kullanici_id = ?", (kid,))
        elif islem == "sifre_sifirla":
            if len(f.get("sifre", "")) < 8:
                raise KuralHatasi("Şifre en az 8 karakter olmalıdır")
            db.calistir("UPDATE kullanicilar SET sifre_ozet = ? WHERE id = ?",
                        (generate_password_hash(f["sifre"]), int(f["kullanici_id"])))
            db.calistir("DELETE FROM mobil_oturumlar WHERE kullanici_id = ?", (int(f["kullanici_id"]),))
            flash("Şifre sıfırlandı. Kullanıcının mobil oturumları kapatıldı.", "success")
        elif islem == "api_anahtari":
            if not f.get("ad", "").strip():
                raise KuralHatasi("Anahtar adı zorunludur")
            yeni_anahtar = "fsa_" + secrets.token_urlsafe(32)
            db.calistir("INSERT INTO api_anahtarlari(ad, anahtar_ozet, on_ek) VALUES (?,?,?)",
                        (f["ad"].strip(), anahtar_ozet(yeni_anahtar), yeni_anahtar[:10]))
            db.gunluk("api_anahtari", "api_anahtari", None, f["ad"], ku())
        elif islem == "api_durum":
            db.calistir("UPDATE api_anahtarlari SET aktif = 1 - aktif WHERE id = ?", (int(f["anahtar_id"]),))
        if not yeni_anahtar:
            return redirect(url_for("yonetim"))
    return render_template(
        "yonetim.html", yeni_anahtar=yeni_anahtar,
        kullanicilar=db.sorgu("SELECT * FROM kullanicilar ORDER BY rol, kullanici_adi"),
        anahtarlar=db.sorgu("SELECT * FROM api_anahtarlari ORDER BY id DESC"),
        oturumlar=db.sorgu("""SELECT o.*, k.kullanici_adi FROM mobil_oturumlar o JOIN kullanicilar k ON k.id = o.kullanici_id
                              ORDER BY o.son_kullanim DESC LIMIT 100"""))


@app.get("/gunluk")
def gunluk():
    return render_template("gunluk.html", liste=db.sorgu("SELECT * FROM islem_gunlugu ORDER BY id DESC LIMIT 500"))


@app.get("/api-dokumani")
def api_dokumani():
    return render_template("api_dokumani.html", taban=request.host_url.rstrip("/") + "/api/v1")


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def hata_sayfasi(e):
    if request.blueprint == "api":
        return jsonify({"hata": e.description}), e.code
    return render_template("hata.html", hata=e), e.code


db.hazirla()

if __name__ == "__main__":
    servis.zamanlayici_baslat()
    app.run(host=AYAR["dinle_adres"], port=int(AYAR["port"]), debug=False, threaded=True)
