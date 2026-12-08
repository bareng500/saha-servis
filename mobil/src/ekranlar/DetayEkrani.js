import * as ImagePicker from 'expo-image-picker';
import React, { useState } from 'react';
import { Alert, Image, Linking, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { Buton, GirdiModal, Rozet } from '../bilesenler/ortak';
import SenkronSeridi from '../bilesenler/SenkronSeridi';
import { konumAl } from '../konum';
import { DURUM, ONCELIK, miktar, ortak, para, renk, saat, tarih } from '../tema';
import { anlik, hatalariTemizle, islem, yerelZaman } from '../veri';

export default function DetayEkrani({ randevu: r, durum, ben, onGeri, onImza, onUrunEkle }) {
  const [bekle, setBekle] = useState(false);
  const [notMetni, setNotMetni] = useState('');
  const [foto, setFoto] = useState(null);
  const [girdi, setGirdi] = useState(null); // {baslik, aciklama, varsayilan, klavye, tamam}

  if (!r) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center' }}>
        <Text style={ortak.soluk}>Randevu bulunamadı.</Text>
        <Buton yazi="Geri" onPress={onGeri} stil={{ marginTop: 12 }} />
      </View>
    );
  }
  const ie = r.is_emri;
  const m = r.musteri || {};
  const d = DURUM[r.durum] || DURUM.planlandi;
  const o = ONCELIK[ie.oncelik] || ONCELIK.normal;
  const iste = r.durum === 'iste';
  const pb = (ben && ben.para_birimi) || 'TL';

  // ------------------------------------------------------------ Durum
  async function durumDegistir(yeni) {
    if (yeni === 'yolda' || yeni === 'iste') {
      const diger = anlik().randevular.find((x) => x.id !== r.id && (x.durum === 'yolda' || x.durum === 'iste'));
      if (diger) {
        Alert.alert('Başka bir iş açık', diger.is_emri.no + ' (' + (diger.musteri ? diger.musteri.ad : '') + ') hâlâ "' +
          DURUM[diger.durum].ad + '" durumunda. Önce onu bitirin.');
        return;
      }
    }
    setBekle(true);
    const konum = await konumAl();
    const alan = { yolda: 'yola_cikis', iste: 'ise_baslama', tamamlandi: 'bitirme' }[yeni];
    await islem({
      randevuId: r.id,
      yol: '/mobil/randevular/' + r.id + '/durum',
      govde: { durum: yeni, ...(konum || {}) },
      etiket: ie.no + ' → ' + DURUM[yeni].ad,
      yerel: (x) => {
        x.durum = yeni;
        if (alan) x[alan] = yerelZaman();
        if (yeni === 'planlandi') x.yola_cikis = null;
        return x;
      },
    });
    setBekle(false);
  }

  function bitir() {
    const eksik = (ie.gorevler || []).filter((g) => !g.tamamlandi).length;
    const uyarilar = [];
    if (eksik) uyarilar.push(eksik + ' görev tamamlanmadı.');
    if (!ie.imza_var) uyarilar.push('Müşteri imzası alınmadı.');
    if (!uyarilar.length) {
      Alert.alert('İşi bitir', 'İş tamamlandı olarak işaretlensin mi?', [
        { text: 'Vazgeç', style: 'cancel' },
        { text: 'Bitir', onPress: () => durumDegistir('tamamlandi') },
      ]);
      return;
    }
    Alert.alert('Eksikler var', uyarilar.join('\n'), [
      { text: 'Geri dön', style: 'cancel' },
      ...(!ie.imza_var ? [{ text: 'İmza al', onPress: () => onImza(r) }] : []),
      { text: 'Yine de bitir', style: 'destructive', onPress: () => durumDegistir('tamamlandi') },
    ]);
  }

  // ------------------------------------------------------------ Görevler
  function gorevIsaretle(g, tamamlandi, sonuc) {
    if (!iste) {
      Alert.alert('Önce işe başlayın', 'Görevleri işaretlemek için "İşe başla" düğmesine basın.');
      return;
    }
    islem({
      randevuId: r.id,
      yol: '/mobil/is-emirleri/' + ie.id + '/gorevler/' + g.id,
      govde: { tamamlandi, ...(sonuc != null ? { sonuc } : {}) },
      etiket: ie.no + ' görev: ' + g.ad,
      yerel: (x) => {
        const hedef = x.is_emri.gorevler.find((y) => y.id === g.id);
        if (hedef) {
          hedef.tamamlandi = tamamlandi ? 1 : 0;
          if (sonuc != null) hedef.sonuc = sonuc;
        }
        return x;
      },
    });
  }

  function gorevSonuc(g) {
    setGirdi({
      baslik: g.ad, aciklama: 'Ölçüm değeri veya kısa not (görev tamamlandı olarak işaretlenir)', varsayilan: g.sonuc || '',
      tamam: (deger) => gorevIsaretle(g, true, deger.trim()),
    });
  }

  // ------------------------------------------------------------ Parçalar
  function tahminiKullan(u) {
    if (!iste) {
      Alert.alert('Önce işe başlayın', 'Kullanılan parçaları işlemek için "İşe başla" düğmesine basın.');
      return;
    }
    setGirdi({
      baslik: u.ad, aciklama: 'Kullanılan miktar (' + u.birim + ')', varsayilan: miktar(u.miktar), klavye: 'decimal-pad',
      tamam: (deger) => {
        const mk = parseFloat(String(deger).replace(',', '.'));
        if (!(mk > 0)) { Alert.alert('Geçersiz miktar'); return; }
        islem({
          randevuId: r.id,
          yol: '/mobil/is-emirleri/' + ie.id + '/urunler',
          govde: { is_urun_id: u.id, miktar: mk },
          etiket: ie.no + ' parça: ' + u.ad,
          yerel: (x) => {
            const h = x.is_emri.urunler.find((y) => y.id === u.id);
            if (h) { h.durum = 'kullanildi'; h.miktar = mk; }
            return x;
          },
        });
      },
    });
  }

  // ------------------------------------------------------------ Not ve fotoğraf
  async function fotoCek() {
    const izin = await ImagePicker.requestCameraPermissionsAsync();
    const secenek = { quality: 0.4, base64: true, exif: false };
    let sonuc;
    if (izin.granted) {
      sonuc = await ImagePicker.launchCameraAsync(secenek);
    } else {
      sonuc = await ImagePicker.launchImageLibraryAsync(secenek);
    }
    if (!sonuc.canceled && sonuc.assets && sonuc.assets[0] && sonuc.assets[0].base64) {
      setFoto({ uri: sonuc.assets[0].uri, base64: sonuc.assets[0].base64 });
    }
  }

  async function notGonder() {
    if (!notMetni.trim() && !foto) return;
    const metin = notMetni.trim();
    const fotoVar = !!foto;
    const govde = { metin };
    if (foto) govde.foto_base64 = foto.base64;
    setNotMetni('');
    setFoto(null);
    await islem({
      randevuId: r.id,
      yol: '/mobil/is-emirleri/' + ie.id + '/notlar',
      govde,
      etiket: ie.no + ' not',
      yerel: (x) => {
        x.is_emri.notlar = [{ id: 'yerel-' + Date.now(), yazan: 'Ben', metin, foto_var: fotoVar ? 1 : 0, kaynak: 'mobil', zaman: yerelZaman() },
          ...(x.is_emri.notlar || [])];
        return x;
      },
    });
  }

  // ------------------------------------------------------------ Dış uygulamalar
  function ara(tel) {
    Linking.openURL('tel:' + tel.replace(/[^\d+]/g, ''));
  }

  function yolTarifi() {
    const hedef = ie.enlem != null ? ie.enlem + ',' + ie.boylam : encodeURIComponent(ie.adres || m.adres || '');
    Linking.openURL('https://www.google.com/maps/dir/?api=1&destination=' + hedef);
  }

  const tutarlar = (ie.urunler || []).filter((u) => u.durum === 'kullanildi');
  const araToplam = tutarlar.reduce((t, u) => t + u.miktar * u.birim_fiyat, 0);

  return (
    <View style={{ flex: 1, backgroundColor: renk.arka }}>
      <View style={s.ust}>
        <Pressable onPress={onGeri} hitSlop={12}><Text style={s.geri}>‹ Geri</Text></Pressable>
        <Text style={s.ustBaslik}>{ie.no}</Text>
        <View style={{ width: 50 }} />
      </View>
      <SenkronSeridi durum={durum} onHataKapat={hatalariTemizle} />
      <ScrollView contentContainerStyle={{ paddingVertical: 12, paddingBottom: 40 }} keyboardShouldPersistTaps="handled">
        {/* Özet */}
        <View style={ortak.kart}>
          <View style={[ortak.satir, { gap: 6 }]}>
            <Rozet yazi={d.ad} renk={d.renk} />
            <Rozet yazi={o.ad} renk={o.renk} />
            {ie.sla === 'asildi' && <Rozet yazi="SLA aşıldı" renk={renk.tehlike} />}
          </View>
          <Text style={s.musteri}>{m.ad}</Text>
          <Text style={[ortak.yazi, { fontSize: 15 }]}>{ie.ozet}</Text>
          {ie.olay_turu && ie.olay_turu !== ie.ozet ? <Text style={ortak.soluk}>{ie.olay_turu}</Text> : null}
          <Text style={[ortak.soluk, { marginTop: 8 }]}>
            Plan: {tarih(r.baslangic)} {saat(r.baslangic)}–{saat(r.bitis)}{ie.son_tarih ? '  ·  SLA ' + tarih(ie.son_tarih) + ' ' + saat(ie.son_tarih) : ''}
          </Text>
          {!!(ie.adres || m.adres) && <Text style={[ortak.yazi, { marginTop: 6 }]}>{ie.adres || m.adres}</Text>}
          <View style={[ortak.satir, { gap: 8, marginTop: 12 }]}>
            {!!m.telefon && <Buton yazi={'Ara: ' + (m.yetkili || m.telefon)} tur="ikincil" kucuk onPress={() => ara(m.telefon)} stil={{ flex: 1 }} />}
            <Buton yazi="Yol tarifi" tur="ikincil" kucuk onPress={yolTarifi} stil={{ flex: 1 }} />
          </View>
        </View>

        {/* Durum düğmeleri */}
        <View style={[ortak.kart, { gap: 8 }]}>
          {r.durum === 'planlandi' && (<>
            <Buton yazi="Yola çık" tur="uyari" onPress={() => durumDegistir('yolda')} yukleniyor={bekle} />
            <Buton yazi="Doğrudan işe başla" tur="ikincil" onPress={() => durumDegistir('iste')} devreDisi={bekle} />
          </>)}
          {r.durum === 'yolda' && (<>
            <Buton yazi="Vardım, işe başla" onPress={() => durumDegistir('iste')} yukleniyor={bekle} />
            <Buton yazi="Yola çıkışı geri al" tur="ikincil" onPress={() => durumDegistir('planlandi')} devreDisi={bekle} />
          </>)}
          {r.durum === 'iste' && <Buton yazi="İşi bitir" tur="basari" onPress={bitir} yukleniyor={bekle} />}
          {r.durum === 'tamamlandi' && (
            <Text style={[ortak.yazi, { textAlign: 'center', color: renk.basari, fontWeight: '700' }]}>
              Tamamlandı {r.bitirme ? '· ' + saat(r.bitirme) : ''}
            </Text>
          )}
          {(r.yola_cikis || r.ise_baslama) && (
            <Text style={[ortak.soluk, { textAlign: 'center' }]}>
              {r.yola_cikis ? 'Yola çıkış ' + saat(r.yola_cikis) : ''}{r.ise_baslama ? '   İşe başlama ' + saat(r.ise_baslama) : ''}
            </Text>
          )}
        </View>

        {!!ie.aciklama && (
          <View style={ortak.kart}>
            <Text style={ortak.baslik}>Açıklama</Text>
            <Text style={ortak.yazi}>{ie.aciklama}</Text>
          </View>
        )}
        {!!m.notlar && (
          <View style={[ortak.kart, { backgroundColor: '#fff8e1' }]}>
            <Text style={ortak.baslik}>Müşteri notu</Text>
            <Text style={ortak.yazi}>{m.notlar}</Text>
          </View>
        )}

        {/* Varlık */}
        {r.varlik && (
          <View style={ortak.kart}>
            <Text style={ortak.baslik}>Cihaz: {r.varlik.ad}</Text>
            <Text style={ortak.soluk}>
              {[r.varlik.marka_model, r.varlik.seri_no ? 'S/N ' + r.varlik.seri_no : null, r.varlik.konum].filter(Boolean).join(' · ')}
            </Text>
            {r.varlik.garanti_bitis ? <Text style={ortak.soluk}>Garanti bitişi: {tarih(r.varlik.garanti_bitis)}</Text> : null}
            {r.varlik_gecmisi && r.varlik_gecmisi.length > 0 && (
              <View style={{ marginTop: 8 }}>
                <Text style={[ortak.soluk, { fontWeight: '700' }]}>Önceki servisler</Text>
                {r.varlik_gecmisi.map((g) => (
                  <Text key={g.no} style={[ortak.soluk, { marginTop: 4 }]}>
                    {tarih(g.tamamlanma)} · {g.ozet}{g.kapanis_notu ? ' — ' + g.kapanis_notu : ''}
                  </Text>
                ))}
              </View>
            )}
          </View>
        )}

        {/* Görevler */}
        <View style={ortak.kart}>
          <View style={ortak.satir}>
            <Text style={[ortak.baslik, { flex: 1 }]}>Görevler</Text>
            <Text style={ortak.soluk}>{(ie.gorevler || []).filter((g) => g.tamamlandi).length}/{(ie.gorevler || []).length}</Text>
          </View>
          {(ie.gorevler || []).length === 0 && <Text style={ortak.soluk}>Görev yok.</Text>}
          {(ie.gorevler || []).map((g) => (
            <Pressable key={g.id} onPress={() => gorevIsaretle(g, !g.tamamlandi)} onLongPress={() => iste && gorevSonuc(g)} style={s.gorev}>
              <View style={[s.kutu, g.tamamlandi && { backgroundColor: renk.basari, borderColor: renk.basari }]}>
                {!!g.tamamlandi && <Text style={{ color: '#fff', fontWeight: '800' }}>✓</Text>}
              </View>
              <View style={{ flex: 1 }}>
                <Text style={[ortak.yazi, g.tamamlandi && { color: renk.soluk, textDecorationLine: 'line-through' }]}>{g.ad}</Text>
                {!!g.sonuc && <Text style={ortak.soluk}>Sonuç: {g.sonuc}</Text>}
              </View>
            </Pressable>
          ))}
          {iste && (ie.gorevler || []).length > 0 && <Text style={[ortak.soluk, { marginTop: 6, fontSize: 12 }]}>Ölçüm/not girmek için göreve basılı tutun.</Text>}
        </View>

        {/* Parçalar */}
        <View style={ortak.kart}>
          <Text style={ortak.baslik}>Parça ve hizmetler</Text>
          {(ie.urunler || []).length === 0 && <Text style={ortak.soluk}>Kayıt yok.</Text>}
          {(ie.urunler || []).map((u) => (
            <Pressable key={u.id} style={s.urun} onPress={() => u.durum === 'tahmini' && tahminiKullan(u)}>
              <View style={{ flex: 1 }}>
                <Text style={[ortak.yazi, u.durum === 'tahmini' && { color: renk.soluk }]}>{u.ad}</Text>
                <Text style={ortak.soluk}>{u.kod} · {miktar(u.miktar)} {u.birim}{u.durum === 'tahmini' ? ' · tahmini (kullandıysanız dokunun)' : ''}</Text>
              </View>
              {u.durum === 'kullanildi' ? <Text style={ortak.yazi}>{para(u.miktar * u.birim_fiyat)}</Text> : <Rozet yazi="Tahmini" renk={renk.soluk} />}
            </Pressable>
          ))}
          {tutarlar.length > 0 && <Text style={[ortak.yazi, { textAlign: 'right', fontWeight: '700', marginTop: 6 }]}>Ara toplam: {para(araToplam)} {pb}</Text>}
          {iste && <Buton yazi="+ Parça / hizmet ekle" tur="ikincil" kucuk onPress={() => onUrunEkle(r)} stil={{ marginTop: 10 }} />}
        </View>

        {/* İmza */}
        <View style={ortak.kart}>
          <Text style={ortak.baslik}>Müşteri imzası</Text>
          {ie.imza_var ? (
            <Text style={[ortak.yazi, { color: renk.basari }]}>İmza alındı{ie.imza_adi ? ': ' + ie.imza_adi : ''}</Text>
          ) : (
            <Text style={ortak.soluk}>Henüz imza alınmadı.</Text>
          )}
          {iste && <Buton yazi={ie.imza_var ? 'Yeniden imzalat' : 'Müşteriye imzalat'} tur="ikincil" kucuk onPress={() => onImza(r)} stil={{ marginTop: 10 }} />}
        </View>

        {/* Notlar */}
        <View style={ortak.kart}>
          <Text style={ortak.baslik}>Notlar ve fotoğraflar</Text>
          <TextInput style={[ortak.girdi, { minHeight: 70, textAlignVertical: 'top' }]} multiline value={notMetni}
            onChangeText={setNotMetni} placeholder="Yapılan iş, tespit, müşteri talebi…" />
          {foto && <Image source={{ uri: foto.uri }} style={s.foto} />}
          <View style={[ortak.satir, { gap: 8, marginTop: 8 }]}>
            <Buton yazi={foto ? 'Fotoğrafı değiştir' : 'Fotoğraf çek'} tur="ikincil" kucuk onPress={fotoCek} stil={{ flex: 1 }} />
            <Buton yazi="Gönder" kucuk onPress={notGonder} devreDisi={!notMetni.trim() && !foto} stil={{ flex: 1 }} />
          </View>
          {(ie.notlar || []).map((n) => (
            <View key={n.id} style={s.not}>
              <Text style={ortak.soluk}>{n.yazan} · {tarih(n.zaman)} {saat(n.zaman)}{n.foto_var ? ' · 📷' : ''}</Text>
              {!!n.metin && <Text style={ortak.yazi}>{n.metin}</Text>}
            </View>
          ))}
        </View>
      </ScrollView>

      <GirdiModal
        gorunur={!!girdi}
        baslik={girdi ? girdi.baslik : ''}
        aciklama={girdi ? girdi.aciklama : ''}
        varsayilan={girdi ? girdi.varsayilan : ''}
        klavye={girdi ? girdi.klavye : 'default'}
        onKapat={() => setGirdi(null)}
        onTamam={(deger) => { const g = girdi; setGirdi(null); g.tamam(deger); }}
      />
    </View>
  );
}

const s = StyleSheet.create({
  ust: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 12, backgroundColor: '#fff' },
  geri: { color: renk.ana, fontSize: 17, fontWeight: '600', width: 50 },
  ustBaslik: { fontSize: 16, fontWeight: '700', color: renk.yazi },
  musteri: { fontSize: 19, fontWeight: '800', color: renk.yazi, marginTop: 10, marginBottom: 2 },
  gorev: { flexDirection: 'row', alignItems: 'center', paddingVertical: 10, borderTopWidth: 1, borderTopColor: renk.cizgi, gap: 12 },
  kutu: { width: 26, height: 26, borderRadius: 6, borderWidth: 2, borderColor: '#adb5bd', alignItems: 'center', justifyContent: 'center' },
  urun: { flexDirection: 'row', alignItems: 'center', paddingVertical: 9, borderTopWidth: 1, borderTopColor: renk.cizgi, gap: 8 },
  foto: { width: '100%', height: 180, borderRadius: 8, marginTop: 8, resizeMode: 'cover' },
  not: { borderTopWidth: 1, borderTopColor: renk.cizgi, paddingTop: 8, marginTop: 10 },
});
