import React, { useMemo, useState } from 'react';
import { Pressable, RefreshControl, SectionList, StyleSheet, Text, View } from 'react-native';
import SenkronSeridi from '../bilesenler/SenkronSeridi';
import { Bos, Rozet } from '../bilesenler/ortak';
import { DURUM, ONCELIK, ortak, renk, saat, tarih } from '../tema';
import { hatalariTemizle } from '../veri';

const FILTRELER = [
  { kod: 'bugun', ad: 'Bugün' },
  { kod: 'yarin', ad: 'Yarın' },
  { kod: 'hafta', ad: '7 gün' },
  { kod: 'biten', ad: 'Biten' },
];

function gunStr(eklenecek = 0) {
  const d = new Date();
  d.setDate(d.getDate() + eklenecek);
  const iki = (n) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + iki(d.getMonth() + 1) + '-' + iki(d.getDate());
}

const GUN_ADI = ['Pazar', 'Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi'];

export default function ListeEkrani({ durum, ben, onAc, onYenile, onCikis }) {
  const [filtre, setFiltre] = useState('bugun');
  const bugun = gunStr(0), yarin = gunStr(1), hafta = gunStr(7);

  const bolumler = useMemo(() => {
    const liste = durum.randevular.filter((r) => {
      const g = r.baslangic.slice(0, 10);
      const aktif = r.durum === 'yolda' || r.durum === 'iste';
      if (filtre === 'biten') return r.durum === 'tamamlandi';
      if (r.durum === 'tamamlandi') return filtre === 'bugun' && g === bugun;
      if (filtre === 'bugun') return aktif || g <= bugun; // geçmişte kalmış bitmemiş işler de bugün listesinde
      if (filtre === 'yarin') return g === yarin;
      return g >= bugun && g <= hafta;
    });
    const gruplar = {};
    liste.forEach((r) => {
      const g = r.baslangic.slice(0, 10);
      (gruplar[g] = gruplar[g] || []).push(r);
    });
    return Object.keys(gruplar).sort(filtre === 'biten' ? (a, b) => (a < b ? 1 : -1) : undefined).map((g) => ({
      title: g === bugun ? 'Bugün' : g === yarin ? 'Yarın' : GUN_ADI[new Date(g + 'T12:00:00').getDay()] + ' ' + tarih(g),
      data: gruplar[g].sort((a, b) => (a.baslangic < b.baslangic ? -1 : 1)),
    }));
  }, [durum.randevular, filtre, bugun, yarin, hafta]);

  const bugunkuler = durum.randevular.filter((r) => r.baslangic.slice(0, 10) === bugun);
  const biten = bugunkuler.filter((r) => r.durum === 'tamamlandi').length;

  return (
    <View style={{ flex: 1, backgroundColor: renk.arka }}>
      <View style={s.ust}>
        <View style={{ flex: 1 }}>
          <Text style={s.merhaba}>{ben && ben.kullanici ? ben.kullanici.ad : 'İşlerim'}</Text>
          <Text style={ortak.soluk}>Bugün {biten}/{bugunkuler.length} iş tamamlandı</Text>
        </View>
        <Pressable onPress={onCikis} hitSlop={10}><Text style={{ color: renk.ana, fontWeight: '600' }}>Çıkış</Text></Pressable>
      </View>
      <SenkronSeridi durum={durum} onHataKapat={hatalariTemizle} />
      <View style={s.filtreler}>
        {FILTRELER.map((f) => (
          <Pressable key={f.kod} onPress={() => setFiltre(f.kod)} style={[s.filtre, filtre === f.kod && s.filtreSecili]}>
            <Text style={[s.filtreYazi, filtre === f.kod && { color: '#fff' }]}>{f.ad}</Text>
          </Pressable>
        ))}
      </View>
      <SectionList
        sections={bolumler}
        keyExtractor={(r) => String(r.id)}
        refreshControl={<RefreshControl refreshing={durum.senkron} onRefresh={onYenile} />}
        renderSectionHeader={({ section }) => <Text style={s.bolum}>{section.title}</Text>}
        renderItem={({ item }) => <RandevuKarti r={item} onPress={() => onAc(item.id)} />}
        ListEmptyComponent={<Bos yazi="Bu aralıkta iş yok. Aşağı çekerek yenileyin." />}
        contentContainerStyle={{ paddingBottom: 32 }}
        stickySectionHeadersEnabled={false}
      />
    </View>
  );
}

function RandevuKarti({ r, onPress }) {
  const ie = r.is_emri;
  const d = DURUM[r.durum] || DURUM.planlandi;
  const o = ONCELIK[ie.oncelik] || ONCELIK.normal;
  const gorevler = ie.gorevler || [];
  const biten = gorevler.filter((g) => g.tamamlandi).length;
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [ortak.kart, { borderLeftWidth: 5, borderLeftColor: d.renk, opacity: pressed ? 0.85 : 1 }]}>
      <View style={ortak.satir}>
        <Text style={s.saat}>{saat(r.baslangic)}–{saat(r.bitis)}</Text>
        <View style={{ flex: 1 }} />
        {ie.oncelik !== 'normal' && <View style={{ marginRight: 6 }}><Rozet yazi={o.ad} renk={o.renk} /></View>}
        <Rozet yazi={d.ad} renk={d.renk} />
      </View>
      <Text style={s.musteri}>{r.musteri ? r.musteri.ad : ''}</Text>
      <Text style={ortak.yazi}>{ie.ozet}</Text>
      {!!ie.adres && <Text style={[ortak.soluk, { marginTop: 4 }]} numberOfLines={2}>{ie.adres}</Text>}
      <View style={[ortak.satir, { marginTop: 6 }]}>
        <Text style={ortak.soluk}>{ie.no}</Text>
        {gorevler.length > 0 && <Text style={[ortak.soluk, { marginLeft: 'auto' }]}>Görev {biten}/{gorevler.length}</Text>}
        {ie.sla === 'asildi' && <Text style={{ color: renk.tehlike, fontWeight: '700', marginLeft: 8 }}>SLA aşıldı</Text>}
      </View>
    </Pressable>
  );
}

const s = StyleSheet.create({
  ust: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingTop: 8, paddingBottom: 10, backgroundColor: '#fff' },
  merhaba: { fontSize: 20, fontWeight: '700', color: renk.yazi },
  filtreler: { flexDirection: 'row', paddingHorizontal: 12, paddingVertical: 10, gap: 8 },
  filtre: { paddingHorizontal: 14, paddingVertical: 7, borderRadius: 20, backgroundColor: '#fff', borderWidth: 1, borderColor: renk.cizgi },
  filtreSecili: { backgroundColor: renk.ana, borderColor: renk.ana },
  filtreYazi: { fontSize: 13, fontWeight: '600', color: renk.yazi },
  bolum: { fontSize: 13, fontWeight: '700', color: renk.soluk, paddingHorizontal: 16, paddingTop: 6, paddingBottom: 6, textTransform: 'uppercase' },
  saat: { fontSize: 15, fontWeight: '700', color: renk.yazi },
  musteri: { fontSize: 16, fontWeight: '700', color: renk.yazi, marginTop: 6 },
});
