import React, { useEffect, useMemo, useState } from 'react';
import { Alert, FlatList, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { Bos, GirdiModal } from '../bilesenler/ortak';
import { miktar, ortak, para, renk } from '../tema';
import { islem, urunleriGetir } from '../veri';

export default function UrunSecEkrani({ randevu: r, urunler, onGeri }) {
  const [ara, setAra] = useState('');
  const [secili, setSecili] = useState(null);

  useEffect(() => { urunleriGetir(); }, []);

  const liste = useMemo(() => {
    const a = ara.trim().toLocaleLowerCase('tr');
    return urunler.filter((u) => !a || (u.kod + ' ' + u.ad).toLocaleLowerCase('tr').indexOf(a) >= 0);
  }, [urunler, ara]);

  function ekle(u, deger) {
    const mk = parseFloat(String(deger).replace(',', '.'));
    if (!(mk > 0)) { Alert.alert('Geçersiz miktar'); return; }
    const ie = r.is_emri;
    islem({
      randevuId: r.id,
      yol: '/mobil/is-emirleri/' + ie.id + '/urunler',
      govde: { urun_id: u.id, miktar: mk },
      etiket: ie.no + ' parça: ' + u.ad,
      yerel: (x) => {
        x.is_emri.urunler = [...(x.is_emri.urunler || []), {
          id: 'yerel-' + Date.now(), urun_id: u.id, kod: u.kod, ad: u.ad, birim: u.birim, tur: u.tur,
          miktar: mk, birim_fiyat: u.fiyat, durum: 'kullanildi',
        }];
        return x;
      },
    });
    onGeri();
  }

  return (
    <View style={{ flex: 1, backgroundColor: renk.arka }}>
      <View style={s.ust}>
        <Pressable onPress={onGeri} hitSlop={12}><Text style={s.geri}>‹ Geri</Text></Pressable>
        <Text style={s.baslik}>Parça / hizmet ekle</Text>
        <View style={{ width: 50 }} />
      </View>
      <View style={{ padding: 12 }}>
        <TextInput style={ortak.girdi} value={ara} onChangeText={setAra} placeholder="Kod veya ad ile ara" autoCorrect={false} />
      </View>
      <FlatList
        data={liste}
        keyExtractor={(u) => String(u.id)}
        keyboardShouldPersistTaps="handled"
        ListEmptyComponent={<Bos yazi={urunler.length ? 'Sonuç yok.' : 'Ürün kataloğu yüklenemedi. Bağlantınızı kontrol edin.'} />}
        renderItem={({ item: u }) => (
          <Pressable style={s.satir} onPress={() => setSecili(u)}>
            <View style={{ flex: 1 }}>
              <Text style={ortak.yazi}>{u.ad}</Text>
              <Text style={ortak.soluk}>{u.kod} · {para(u.fiyat)} / {u.birim}</Text>
            </View>
            {u.tur === 'parca' ? (
              <Text style={[ortak.soluk, u.arac_stok <= 0 && { color: renk.tehlike }]}>Araçta: {miktar(u.arac_stok)}</Text>
            ) : <Text style={ortak.soluk}>Hizmet</Text>}
          </Pressable>
        )}
      />
      <GirdiModal
        gorunur={!!secili}
        baslik={secili ? secili.ad : ''}
        aciklama={secili ? 'Miktar (' + secili.birim + ')' + (secili.tur === 'parca' && secili.arac_stok <= 0 ? ' · Araç stokunda görünmüyor, yine de eklenebilir.' : '') : ''}
        varsayilan="1"
        klavye="decimal-pad"
        onKapat={() => setSecili(null)}
        onTamam={(deger) => { const u = secili; setSecili(null); ekle(u, deger); }}
      />
    </View>
  );
}

const s = StyleSheet.create({
  ust: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 12, backgroundColor: '#fff' },
  geri: { color: renk.ana, fontSize: 17, fontWeight: '600', width: 50 },
  baslik: { fontSize: 16, fontWeight: '700', color: renk.yazi },
  satir: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', paddingHorizontal: 16, paddingVertical: 12,
    borderBottomWidth: 1, borderBottomColor: renk.cizgi },
});
