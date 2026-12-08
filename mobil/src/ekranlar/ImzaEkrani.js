import React, { useRef, useState } from 'react';
import { Alert, PanResponder, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import Svg, { Path } from 'react-native-svg';
import { Buton } from '../bilesenler/ortak';
import { ortak, renk } from '../tema';
import { islem } from '../veri';

// İmza 1000 x 400 birimlik sanal bir alana ölçeklenip SVG path olarak gönderilir.
// Web panelindeki servis formu aynı viewBox ile çizer.
const GEN = 1000, YUK = 400;

export default function ImzaEkrani({ randevu: r, onGeri }) {
  const [cizgiler, setCizgiler] = useState([]); // her biri "M x y L x y ..." (ekran pikseli)
  const [ad, setAd] = useState((r && r.musteri && r.musteri.yetkili) || '');
  const boyut = useRef({ w: 1, h: 1 });
  const aktif = useRef('');
  const [, yenidenCiz] = useState(0);

  const pan = useRef(PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: (e) => {
      const { locationX: x, locationY: y } = e.nativeEvent;
      aktif.current = 'M' + x.toFixed(1) + ' ' + y.toFixed(1);
      yenidenCiz((n) => n + 1);
    },
    onPanResponderMove: (e) => {
      const { locationX: x, locationY: y } = e.nativeEvent;
      aktif.current += ' L' + x.toFixed(1) + ' ' + y.toFixed(1);
      yenidenCiz((n) => n + 1);
    },
    onPanResponderRelease: () => {
      const c = aktif.current;
      aktif.current = '';
      if (c) setCizgiler((l) => [...l, c.indexOf('L') < 0 ? c + ' L' + c.slice(1) : c]); // tek nokta da görünsün
    },
  })).current;

  function olcekle(yol) {
    const sx = GEN / boyut.current.w, sy = YUK / boyut.current.h;
    return yol.replace(/([ML])(-?[\d.]+) (-?[\d.]+)/g, (_, k, x, y) =>
      k + Math.round(parseFloat(x) * sx) + ' ' + Math.round(parseFloat(y) * sy));
  }

  function kaydet() {
    if (!cizgiler.length) { Alert.alert('İmza boş', 'Lütfen müşteriye imza attırın.'); return; }
    if (!ad.trim()) { Alert.alert('İsim gerekli', 'İmzalayan kişinin adını yazın.'); return; }
    const svg = cizgiler.map(olcekle).join(' ');
    const ie = r.is_emri;
    islem({
      randevuId: r.id,
      yol: '/mobil/is-emirleri/' + ie.id + '/imza',
      govde: { svg, ad: ad.trim() },
      etiket: ie.no + ' imza',
      yerel: (x) => { x.is_emri.imza_var = true; x.is_emri.imza_adi = ad.trim(); return x; },
    });
    onGeri();
  }

  return (
    <View style={{ flex: 1, backgroundColor: renk.arka }}>
      <View style={s.ust}>
        <Pressable onPress={onGeri} hitSlop={12}><Text style={s.geri}>‹ Geri</Text></Pressable>
        <Text style={s.baslik}>Müşteri imzası</Text>
        <View style={{ width: 50 }} />
      </View>
      <View style={{ padding: 12 }}>
        <Text style={[ortak.soluk, { marginBottom: 8 }]}>
          {r ? r.is_emri.no + ' · ' + r.is_emri.ozet : ''}. Yapılan işi ve kullanılan parçaları onaylıyorum.
        </Text>
        <View
          style={s.alan}
          onLayout={(e) => { boyut.current = { w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height }; }}
          {...pan.panHandlers}
        >
          <Svg width="100%" height="100%">
            {cizgiler.map((c, i) => (
              <Path key={i} d={c} stroke="#111" strokeWidth={2.5} fill="none" strokeLinecap="round" strokeLinejoin="round" />
            ))}
            {!!aktif.current && <Path d={aktif.current} stroke="#111" strokeWidth={2.5} fill="none" strokeLinecap="round" strokeLinejoin="round" />}
          </Svg>
          {!cizgiler.length && !aktif.current && <Text style={s.ipucu} pointerEvents="none">Buraya imza atın</Text>}
        </View>
        <Text style={[ortak.soluk, { marginTop: 12, marginBottom: 4 }]}>İmzalayan ad soyad</Text>
        <TextInput style={ortak.girdi} value={ad} onChangeText={setAd} />
        <View style={[ortak.satir, { gap: 8, marginTop: 16 }]}>
          <Buton yazi="Temizle" tur="ikincil" onPress={() => setCizgiler([])} stil={{ flex: 1 }} />
          <Buton yazi="Kaydet" tur="basari" onPress={kaydet} stil={{ flex: 2 }} />
        </View>
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  ust: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 12, backgroundColor: '#fff' },
  geri: { color: renk.ana, fontSize: 17, fontWeight: '600', width: 50 },
  baslik: { fontSize: 16, fontWeight: '700', color: renk.yazi },
  alan: { width: '100%', aspectRatio: GEN / YUK, backgroundColor: '#fff', borderRadius: 10, borderWidth: 1, borderColor: '#ced4da', overflow: 'hidden' },
  ipucu: { position: 'absolute', alignSelf: 'center', top: '45%', color: '#adb5bd' },
});
