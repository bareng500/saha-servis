// Sunucu ile konuşan katman. Oturum (sunucu adresi + token) burada tutulur.
let oturum = { sunucu: '', token: '' };
let oturumDustuDinleyici = null;

export class ApiHatasi extends Error {
  constructor(mesaj, kod) {
    super(mesaj);
    this.kod = kod; // 0: ağ hatası (çevrimdışı), 401: oturum, 4xx/5xx: sunucu reddetti
  }
}

export function oturumAyarla(yeni) {
  oturum = { ...oturum, ...yeni };
}

export function oturumDustu(fn) {
  oturumDustuDinleyici = fn;
}

export function sunucuAdresi() {
  return oturum.sunucu;
}

export function adresDuzelt(adres) {
  let a = (adres || '').trim().replace(/\/+$/, '');
  if (a && !/^https?:\/\//i.test(a)) a = 'http://' + a;
  return a;
}

export function islemIdUret() {
  return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
}

export async function istek(yol, { yontem = 'GET', govde, islemId, zamanAsimi = 20000, sunucu } = {}) {
  const kontrol = new AbortController();
  const zamanlayici = setTimeout(() => kontrol.abort(), zamanAsimi);
  const basliklar = { Accept: 'application/json' };
  if (govde !== undefined) basliklar['Content-Type'] = 'application/json';
  if (oturum.token) basliklar.Authorization = 'Bearer ' + oturum.token;
  if (islemId) basliklar['X-Islem-Id'] = islemId;
  let yanit;
  try {
    yanit = await fetch((sunucu || oturum.sunucu) + '/api/v1' + yol, {
      method: yontem,
      headers: basliklar,
      body: govde !== undefined ? JSON.stringify(govde) : undefined,
      signal: kontrol.signal,
    });
  } catch (e) {
    throw new ApiHatasi('Sunucuya ulaşılamadı. İnternet bağlantınızı kontrol edin.', 0);
  } finally {
    clearTimeout(zamanlayici);
  }
  let veri = null;
  try {
    veri = await yanit.json();
  } catch (e) {
    veri = null;
  }
  if (yanit.status === 401) {
    if (oturum.token && oturumDustuDinleyici) oturumDustuDinleyici();
    throw new ApiHatasi((veri && veri.hata) || 'Oturum sona erdi', 401);
  }
  if (!yanit.ok) {
    throw new ApiHatasi((veri && veri.hata) || 'Sunucu hatası (' + yanit.status + ')', yanit.status);
  }
  return veri;
}
