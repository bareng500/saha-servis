"""Uygulama ayarları: config.json dosyasından okunur (yoksa varsayılanlar kullanılır).

config.ornek.json dosyasını config.json adıyla kopyalayıp düzenleyin.
config.json .gitignore içindedir; gizli anahtarları depoya koymayın.
"""
import json
import os
import secrets

KOK = os.path.dirname(os.path.abspath(__file__))
_YOL = os.path.join(KOK, "config.json")

VARSAYILAN = {
    "veritabani": "saha_servis.db",
    "yukleme_klasoru": "yuklemeler",   # mobilden gelen fotoğraflar
    "gizli_anahtar": None,             # Flask oturum anahtarı; boşsa her açılışta rastgele üretilir
    "ilk_yonetici_sifresi": "admin",   # yalnızca ilk kurulumda kullanılır, girişten sonra değiştirin
    "dinle_adres": "0.0.0.0",          # mobil cihazların erişebilmesi için ağdaki tüm arayüzler
    "port": 5000,
    "zamanlayici_saniye": 300,         # bakım anlaşmalarından iş emri üretme aralığı (0 = kapalı)
    "anlasma_on_gun": 7,               # periyodik iş emri, planlanan tarihten kaç gün önce açılsın
    "mobil_oturum_gun": 30,            # mobil uygulama oturum süresi
    # Önceliğe göre SLA (saat): iş emri açılırken son tarih bu sürelere göre hesaplanır
    "sla_saat": {"acil": 4, "yuksek": 24, "normal": 72, "dusuk": 168},
    "para_birimi": "TL",
    "kdv_orani": 20,
}


def yukle() -> dict:
    ayar = dict(VARSAYILAN)
    if os.path.exists(_YOL):
        with open(_YOL, encoding="utf-8") as f:
            ayar.update(json.load(f))
    if not ayar["gizli_anahtar"]:
        ayar["gizli_anahtar"] = secrets.token_hex(32)
    for anahtar in ("veritabani", "yukleme_klasoru"):
        if not os.path.isabs(ayar[anahtar]):
            ayar[anahtar] = os.path.join(KOK, ayar[anahtar])
    return ayar


AYAR = yukle()
