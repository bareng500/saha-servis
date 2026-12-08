import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Modal, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { ortak, renk } from '../tema';

export function Buton({ yazi, onPress, tur = 'ana', kucuk, devreDisi, yukleniyor, stil }) {
  const r = { ana: renk.ana, basari: renk.basari, tehlike: renk.tehlike, uyari: renk.uyari, ikincil: '#fff' }[tur] || renk.ana;
  const ikincil = tur === 'ikincil';
  return (
    <Pressable
      onPress={onPress}
      disabled={devreDisi || yukleniyor}
      style={({ pressed }) => [
        s.buton, kucuk && s.kucuk,
        { backgroundColor: r, borderColor: ikincil ? '#ced4da' : r, opacity: devreDisi ? 0.5 : pressed ? 0.8 : 1 },
        stil,
      ]}
    >
      {yukleniyor ? <ActivityIndicator color={ikincil ? renk.ana : '#fff'} /> : (
        <Text style={[s.butonYazi, kucuk && { fontSize: 13 }, { color: ikincil ? renk.yazi : '#fff' }]}>{yazi}</Text>
      )}
    </Pressable>
  );
}

export function Rozet({ yazi, renk: r }) {
  return (
    <View style={[s.rozet, { backgroundColor: r + '22', borderColor: r }]}>
      <Text style={{ color: r, fontSize: 12, fontWeight: '600' }}>{yazi}</Text>
    </View>
  );
}

/** Android'de Alert.prompt olmadığı için ortak metin/sayı girişi penceresi */
export function GirdiModal({ gorunur, baslik, aciklama, varsayilan = '', klavye = 'default', onKapat, onTamam, cokSatir }) {
  const [deger, setDeger] = useState(varsayilan);
  useEffect(() => { if (gorunur) setDeger(varsayilan); }, [gorunur, varsayilan]);
  return (
    <Modal visible={gorunur} transparent animationType="fade" onRequestClose={onKapat}>
      <View style={s.perde}>
        <View style={s.pencere}>
          <Text style={ortak.baslik}>{baslik}</Text>
          {aciklama ? <Text style={[ortak.soluk, { marginBottom: 8 }]}>{aciklama}</Text> : null}
          <TextInput
            style={[ortak.girdi, cokSatir && { minHeight: 80, textAlignVertical: 'top' }]}
            value={deger}
            onChangeText={setDeger}
            keyboardType={klavye}
            autoFocus
            multiline={!!cokSatir}
          />
          <View style={[ortak.satir, { justifyContent: 'flex-end', marginTop: 12, gap: 8 }]}>
            <Buton yazi="Vazgeç" tur="ikincil" kucuk onPress={onKapat} />
            <Buton yazi="Tamam" kucuk onPress={() => onTamam(deger)} />
          </View>
        </View>
      </View>
    </Modal>
  );
}

export function Bos({ yazi }) {
  return <Text style={[ortak.soluk, { textAlign: 'center', padding: 24 }]}>{yazi}</Text>;
}

const s = StyleSheet.create({
  buton: { borderRadius: 10, paddingVertical: 13, paddingHorizontal: 16, alignItems: 'center', justifyContent: 'center', borderWidth: 1 },
  kucuk: { paddingVertical: 8, paddingHorizontal: 12, borderRadius: 8 },
  butonYazi: { fontSize: 15, fontWeight: '600' },
  rozet: { borderWidth: 1, borderRadius: 20, paddingHorizontal: 8, paddingVertical: 2, alignSelf: 'flex-start' },
  perde: { flex: 1, backgroundColor: 'rgba(0,0,0,.4)', justifyContent: 'center', padding: 24 },
  pencere: { backgroundColor: '#fff', borderRadius: 14, padding: 18 },
});
