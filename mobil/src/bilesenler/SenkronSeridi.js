import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { renk, saat, tarih } from '../tema';

/** Bağlantı ve bekleyen işlem durumunu gösteren şerit. Hatalar dokununca kapanır. */
export default function SenkronSeridi({ durum, onHataKapat }) {
  const { kuyruk, cevrimdisi, sonGuncelleme, senkron, hatalar } = durum;
  return (
    <View>
      {hatalar.length > 0 && (
        <Pressable style={[s.serit, { backgroundColor: '#f8d7da' }]} onPress={onHataKapat}>
          <Text style={[s.yazi, { color: '#842029' }]}>
            {hatalar.length} işlem sunucu tarafından kabul edilmedi: {hatalar[hatalar.length - 1].etiket}: {hatalar[hatalar.length - 1].mesaj} (kapat)
          </Text>
        </Pressable>
      )}
      {cevrimdisi ? (
        <View style={[s.serit, { backgroundColor: '#fff3cd' }]}>
          <Text style={[s.yazi, { color: '#664d03' }]}>
            Çevrimdışı · {kuyruk.length ? kuyruk.length + ' işlem gönderilmeyi bekliyor' : 'son liste gösteriliyor'}
          </Text>
        </View>
      ) : kuyruk.length > 0 ? (
        <View style={[s.serit, { backgroundColor: '#cff4fc' }]}>
          <Text style={[s.yazi, { color: '#055160' }]}>{kuyruk.length} işlem gönderiliyor…</Text>
        </View>
      ) : sonGuncelleme ? (
        <Text style={[s.yazi, { color: renk.soluk, paddingVertical: 4 }]}>
          {senkron ? 'Güncelleniyor…' : 'Son güncelleme ' + tarih(sonGuncelleme) + ' ' + saat(sonGuncelleme)}
        </Text>
      ) : null}
    </View>
  );
}

const s = StyleSheet.create({
  serit: { paddingVertical: 6, paddingHorizontal: 12 },
  yazi: { fontSize: 12, textAlign: 'center' },
});
