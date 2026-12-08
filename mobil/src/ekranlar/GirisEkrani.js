import React, { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { adresDuzelt, istek } from '../api';
import { Buton } from '../bilesenler/ortak';
import { ortak, renk } from '../tema';

export default function GirisEkrani({ kayitliSunucu, onGiris }) {
  const [sunucu, setSunucu] = useState(kayitliSunucu || '');
  const [kullaniciAdi, setKullaniciAdi] = useState('');
  const [sifre, setSifre] = useState('');
  const [bekle, setBekle] = useState(false);

  async function girisYap() {
    const adres = adresDuzelt(sunucu);
    if (!adres || !kullaniciAdi || !sifre) {
      Alert.alert('Eksik bilgi', 'Sunucu adresi, kullanıcı adı ve şifre gereklidir.');
      return;
    }
    setBekle(true);
    try {
      const yanit = await istek('/mobil/giris', {
        yontem: 'POST',
        sunucu: adres,
        govde: { kullanici_adi: kullaniciAdi.trim(), sifre, cihaz: Platform.OS + ' ' + Platform.Version },
      });
      await onGiris({ sunucu: adres, token: yanit.token, kullanici: yanit.kullanici });
    } catch (e) {
      Alert.alert('Giriş yapılamadı', e.message);
    } finally {
      setBekle(false);
    }
  }

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: renk.arka }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={s.icerik} keyboardShouldPersistTaps="handled">
        <Text style={s.logo}>Saha Servis</Text>
        <Text style={[ortak.soluk, { textAlign: 'center', marginBottom: 28 }]}>Teknisyen uygulaması</Text>
        <View style={[ortak.kart, { marginHorizontal: 0 }]}>
          <Text style={s.etiket}>Sunucu adresi</Text>
          <TextInput style={ortak.girdi} value={sunucu} onChangeText={setSunucu} placeholder="http://192.168.1.20:5000"
            autoCapitalize="none" autoCorrect={false} keyboardType="url" />
          <Text style={s.etiket}>Kullanıcı adı</Text>
          <TextInput style={ortak.girdi} value={kullaniciAdi} onChangeText={setKullaniciAdi} autoCapitalize="none" autoCorrect={false} />
          <Text style={s.etiket}>Şifre</Text>
          <TextInput style={ortak.girdi} value={sifre} onChangeText={setSifre} secureTextEntry onSubmitEditing={girisYap} />
          <Buton yazi="Giriş yap" onPress={girisYap} yukleniyor={bekle} stil={{ marginTop: 18 }} />
        </View>
        <Text style={[ortak.soluk, { textAlign: 'center', marginTop: 12 }]}>
          Kullanıcı hesabınızı planlama ekibi web panelinden oluşturur.
        </Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const s = StyleSheet.create({
  icerik: { flexGrow: 1, justifyContent: 'center', padding: 20 },
  logo: { fontSize: 30, fontWeight: '800', color: renk.ana, textAlign: 'center' },
  etiket: { fontSize: 13, color: renk.soluk, marginTop: 12, marginBottom: 4 },
});
