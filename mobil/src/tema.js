import { StyleSheet } from 'react-native';

export const renk = {
  ana: '#0d6efd',
  arka: '#f2f4f7',
  kart: '#ffffff',
  yazi: '#1f2328',
  soluk: '#6c757d',
  cizgi: '#e3e6ea',
  basari: '#198754',
  uyari: '#fd7e14',
  tehlike: '#dc3545',
  bilgi: '#0dcaf0',
};

export const DURUM = {
  planlandi: { ad: 'Planlandı', renk: '#0aa2c0' },
  yolda: { ad: 'Yolda', renk: '#e6a700' },
  iste: { ad: 'İşte', renk: '#0d6efd' },
  tamamlandi: { ad: 'Tamamlandı', renk: '#198754' },
  iptal: { ad: 'İptal', renk: '#6c757d' },
};

export const ONCELIK = {
  acil: { ad: 'Acil', renk: '#dc3545' },
  yuksek: { ad: 'Yüksek', renk: '#fd7e14' },
  normal: { ad: 'Normal', renk: '#0d6efd' },
  dusuk: { ad: 'Düşük', renk: '#6c757d' },
};

export const saat = (s) => (s ? String(s).slice(11, 16) : '');
export const tarih = (s) => (s ? String(s).slice(8, 10) + '.' + String(s).slice(5, 7) + '.' + String(s).slice(0, 4) : '');
export const para = (x) => Number(x || 0).toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const miktar = (x) => (Number(x) === Math.round(Number(x)) ? String(Math.round(Number(x))) : String(x).replace('.', ','));

export const ortak = StyleSheet.create({
  kart: { backgroundColor: renk.kart, borderRadius: 12, padding: 14, marginHorizontal: 12, marginBottom: 12,
    shadowColor: '#000', shadowOpacity: 0.06, shadowRadius: 4, shadowOffset: { width: 0, height: 1 }, elevation: 1 },
  baslik: { fontSize: 15, fontWeight: '700', color: renk.yazi, marginBottom: 8 },
  yazi: { fontSize: 14, color: renk.yazi },
  soluk: { fontSize: 13, color: renk.soluk },
  girdi: { borderWidth: 1, borderColor: '#ced4da', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 10,
    fontSize: 15, backgroundColor: '#fff', color: renk.yazi },
  satir: { flexDirection: 'row', alignItems: 'center' },
});
