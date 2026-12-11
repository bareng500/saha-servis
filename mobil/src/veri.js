// Uygulamanın veri katmanı: randevuların yerel kopyası + çevrimdışı işlem kuyruğu.
//
// Teknisyenin yaptığı her değişiklik (durum, görev, parça, not, imza):
//   1. Ekrana hemen yansır (yerel kopya güncellenir),
//   2. Kalıcı bir kuyruğa yazılır (uygulama kapansa da kaybolmaz),
//   3. Sırayla sunucuya gönderilir. Bağlantı yoksa kuyrukta bekler, bağlantı gelince gönderilir.
// Her işlemin benzersiz bir kimliği (X-Islem-Id) vardır. Sunucu aynı işlemi iki kez uygulamaz.
import { istek, islemIdUret } from './api';
import { oku, yaz, sil } from './depo';

let durum = {
  randevular: [],
  sonGuncelleme: null,
  kuyruk: [],
  hatalar: [],
  urunler: [],
  ben: null,
  senkron: false,
  cevrimdisi: false,
};
const dinleyiciler = new Set();

function guncelle(parca) {
  durum = { ...durum, ...parca };
  dinleyiciler.forEach((fn) => fn(durum));
}

export function abone(fn) {
  dinleyiciler.add(fn);
  return () => dinleyiciler.delete(fn);
}

export function anlik() {
  return durum;
}

export function yerelZaman() {
  const d = new Date();
  const iki = (n) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + iki(d.getMonth() + 1) + '-' + iki(d.getDate()) + 'T' +
    iki(d.getHours()) + ':' + iki(d.getMinutes()) + ':' + iki(d.getSeconds());
}

const kopya = (x) => JSON.parse(JSON.stringify(x));

export async function yerelYukle() {
  const [randevular, sonGuncelleme, kuyruk, urunler, ben] = await Promise.all([
    oku('randevular', []), oku('sonGuncelleme'), oku('kuyruk', []), oku('urunler', []), oku('ben'),
  ]);
  guncelle({ randevular, sonGuncelleme, kuyruk, urunler, ben });
}

export async function temizle() {
  await sil('randevular', 'sonGuncelleme', 'kuyruk', 'urunler', 'ben');
  guncelle({ randevular: [], sonGuncelleme: null, kuyruk: [], hatalar: [], urunler: [], ben: null, cevrimdisi: false });
}

export function hatalariTemizle() {
  guncelle({ hatalar: [] });
}

async function randevulariKaydet(liste) {
  guncelle({ randevular: liste });
  await yaz('randevular', liste);
}

function sunucuRandevusu(r) {
  if (!r || !r.id || !r.is_emri) return;
  const var_mi = durum.randevular.some((x) => x.id === r.id);
  const liste = var_mi ? durum.randevular.map((x) => (x.id === r.id ? r : x)) : [...durum.randevular, r];
  guncelle({ randevular: liste });
}

// Kuyruk gönderimi tek seferde bir kez çalışsın (aynı işlem iki kez gönderilip yanlış silinmesin)
let kilit = Promise.resolve();
function sirayla(fn) {
  const sonuc = kilit.then(fn, fn);
  kilit = sonuc.catch(() => {});
  return sonuc;
}

// Bu hata kodlarında işlem düşürülmez; kuyrukta kalıp daha sonra yeniden gönderilir:
// 0 = ağ yok, 401 = oturum düştü, 502/503/504 = sunucu veya ağ geçidi geçici olarak hizmet veremiyor.
// Sunucu aynı X-Islem-Id'yi iki kez uygulamadığı için yeniden göndermek güvenlidir.
const KUYRUKTA_TUT = new Set([0, 401, 502, 503, 504]);

async function kuyruguGonder() {
  let reddedilenVar = false;
  while (durum.kuyruk.length) {
    const is = durum.kuyruk[0];
    try {
      sunucuRandevusu(await istek(is.yol, { yontem: 'POST', govde: is.govde, islemId: is.id }));
    } catch (e) {
      if (KUYRUKTA_TUT.has(e.kod)) {
        guncelle({ cevrimdisi: e.kod === 0 });
        await yaz('randevular', durum.randevular);
        throw e;
      }
      // Sunucu işlemi reddetti (ör. iş emri planlamacı tarafından iptal edildi): işlemi düşür, kullanıcıya göster
      reddedilenVar = true;
      guncelle({ hatalar: [...durum.hatalar, { etiket: is.etiket, mesaj: e.message, zaman: yerelZaman() }] });
    }
    const kalan = durum.kuyruk.slice(1);
    guncelle({ kuyruk: kalan, cevrimdisi: false });
    await yaz('kuyruk', kalan);
  }
  await yaz('randevular', durum.randevular);
  return reddedilenVar;
}

async function randevulariCek() {
  const v = await istek('/mobil/randevular');
  await randevulariKaydet(v.randevular);
  const zaman = yerelZaman();
  guncelle({ sonGuncelleme: zaman, cevrimdisi: false });
  await yaz('sonGuncelleme', zaman);
}

/** Bekleyen işlemleri gönderir, sonra sunucudan güncel listeyi çeker. */
export function senkronize() {
  return sirayla(async () => {
    guncelle({ senkron: true });
    try {
      await kuyruguGonder();
      await randevulariCek();
      return true;
    } catch (e) {
      if (e.kod === 0) {
        guncelle({ cevrimdisi: true });
        return false;
      }
      throw e;
    } finally {
      guncelle({ senkron: false });
    }
  });
}

/**
 * Bir değişikliği yerelde uygular ve kuyruğa ekler.
 * yerel: (randevu) => randevu — ekranda hemen görünecek değişiklik
 */
export async function islem({ randevuId, yol, govde, etiket, yerel }) {
  if (yerel) {
    await randevulariKaydet(durum.randevular.map((r) => (r.id === randevuId ? yerel(kopya(r)) : r)));
  }
  const kayit = { id: islemIdUret(), yol, govde: { zaman: yerelZaman(), ...govde }, etiket, olusturma: yerelZaman() };
  const kuyruk = [...durum.kuyruk, kayit];
  guncelle({ kuyruk });
  await yaz('kuyruk', kuyruk);
  return sirayla(async () => {
    try {
      const reddedildi = await kuyruguGonder();
      if (reddedildi) await randevulariCek(); // yerel kopyayı sunucudaki doğru hale getir
      return true;
    } catch (e) {
      return false; // çevrimdışı: kuyrukta bekliyor
    }
  });
}

export async function urunleriGetir() {
  try {
    const v = await istek('/mobil/urunler');
    guncelle({ urunler: v.urunler });
    await yaz('urunler', v.urunler);
  } catch (e) {
    // çevrimdışı: önbellekteki katalog kullanılır
  }
  return durum.urunler;
}

export async function beniGetir() {
  try {
    const ben = await istek('/mobil/ben');
    guncelle({ ben });
    await yaz('ben', ben);
  } catch (e) {
    // önbellekteki bilgi kullanılır
  }
  return durum.ben;
}

export function randevuBul(id) {
  return durum.randevular.find((r) => r.id === id) || null;
}

export function aktifRandevuVar() {
  return durum.randevular.some((r) => r.durum === 'yolda' || r.durum === 'iste');
}
