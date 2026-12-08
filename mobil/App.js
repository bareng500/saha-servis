// Saha Servis — teknisyen mobil uygulaması.
// Ekranlar: Giriş → İş listesi → İş detayı → (Parça ekle | Müşteri imzası)
import NetInfo from '@react-native-community/netinfo';
import { StatusBar } from 'expo-status-bar';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, AppState, BackHandler, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { istek, oturumAyarla, oturumDustu } from './src/api';
import { oku, sil, yaz } from './src/depo';
import DetayEkrani from './src/ekranlar/DetayEkrani';
import GirisEkrani from './src/ekranlar/GirisEkrani';
import ImzaEkrani from './src/ekranlar/ImzaEkrani';
import ListeEkrani from './src/ekranlar/ListeEkrani';
import UrunSecEkrani from './src/ekranlar/UrunSecEkrani';
import { izinIste, konumAl } from './src/konum';
import { renk } from './src/tema';
import * as veri from './src/veri';

const KONUM_ARALIGI = 5 * 60 * 1000; // aktif iş varken 5 dakikada bir konum bildir
const YENILEME_ARALIGI = 3 * 60 * 1000; // planlamacının yaptığı değişiklikleri görmek için

export default function App() {
  const [hazir, setHazir] = useState(false);
  const [oturum, setOturum] = useState(null); // { sunucu, token, kullanici }
  const [kayitliSunucu, setKayitliSunucu] = useState('');
  const [durum, setDurum] = useState(veri.anlik());
  const [yigin, setYigin] = useState([{ ekran: 'liste' }]);
  const oturumRef = useRef(null);

  useEffect(() => veri.abone(setDurum), []);

  // Açılış: kayıtlı oturumu ve yerel verileri yükle
  useEffect(() => {
    (async () => {
      const o = await oku('oturum');
      setKayitliSunucu((await oku('sunucu')) || '');
      await veri.yerelYukle();
      if (o && o.token) {
        oturumAyarla(o);
        oturumRef.current = o;
        setOturum(o);
        veri.senkronize().catch(() => {});
        veri.beniGetir();
        veri.urunleriGetir();
      }
      setHazir(true);
    })();
  }, []);

  const cikisYap = useCallback(async (zorunlu) => {
    const temizle = async () => {
      if (!zorunlu) {
        try { await istek('/mobil/cikis', { yontem: 'POST', govde: {} }); } catch (e) { /* çevrimdışı olabilir */ }
      }
      await sil('oturum');
      await veri.temizle();
      oturumAyarla({ token: '' });
      oturumRef.current = null;
      setOturum(null);
      setYigin([{ ekran: 'liste' }]);
    };
    if (zorunlu) {
      // Oturum sunucuda geçersiz: bekleyen işlemler bu token ile gönderilemez. Kuyruğu koru, yeniden giriş iste.
      await sil('oturum');
      oturumAyarla({ token: '' });
      oturumRef.current = null;
      setOturum(null);
      Alert.alert('Oturum sona erdi', 'Lütfen yeniden giriş yapın. Gönderilmemiş işlemleriniz saklandı.');
      return;
    }
    const bekleyen = veri.anlik().kuyruk.length;
    Alert.alert('Çıkış', bekleyen ? bekleyen + ' işlem henüz sunucuya gönderilmedi. Çıkarsanız bu işlemler silinir.' : 'Çıkış yapılsın mı?', [
      { text: 'Vazgeç', style: 'cancel' },
      { text: 'Çıkış yap', style: 'destructive', onPress: temizle },
    ]);
  }, []);

  useEffect(() => { oturumDustu(() => cikisYap(true)); }, [cikisYap]);

  async function girisYapildi(o) {
    const onceki = await oku('oturum_kullanici');
    if (onceki && onceki !== o.kullanici.kullanici_adi) {
      await veri.temizle(); // başka bir teknisyenin verileri bu cihazda kalmasın
    }
    await yaz('oturum', o);
    await yaz('sunucu', o.sunucu);
    await yaz('oturum_kullanici', o.kullanici.kullanici_adi);
    oturumAyarla(o);
    oturumRef.current = o;
    setOturum(o);
    izinIste();
    veri.beniGetir();
    veri.urunleriGetir();
    veri.senkronize().catch((e) => Alert.alert('Liste alınamadı', e.message));
  }

  // Bağlantı geri gelince, uygulama öne gelince ve belirli aralıklarla senkronize et
  useEffect(() => {
    if (!oturum) return undefined;
    const ag = NetInfo.addEventListener((s) => {
      if (s.isConnected && s.isInternetReachable !== false) veri.senkronize().catch(() => {});
    });
    const uygulama = AppState.addEventListener('change', (s) => {
      if (s === 'active') veri.senkronize().catch(() => {});
    });
    const yenile = setInterval(() => veri.senkronize().catch(() => {}), YENILEME_ARALIGI);
    const konum = setInterval(async () => {
      if (!veri.aktifRandevuVar()) return;
      const k = await konumAl();
      if (k) istek('/mobil/konum', { yontem: 'POST', govde: { ...k, zaman: veri.yerelZaman() } }).catch(() => {});
    }, KONUM_ARALIGI);
    return () => { ag(); uygulama.remove(); clearInterval(yenile); clearInterval(konum); };
  }, [oturum]);

  // Android geri tuşu
  useEffect(() => {
    const abonelik = BackHandler.addEventListener('hardwareBackPress', () => {
      if (yigin.length > 1) { geri(); return true; }
      return false;
    });
    return () => abonelik.remove();
  }, [yigin]);

  const git = (sayfa) => setYigin((y) => [...y, sayfa]);
  const geri = () => setYigin((y) => (y.length > 1 ? y.slice(0, -1) : y));

  if (!hazir) {
    return <View style={{ flex: 1, justifyContent: 'center' }}><ActivityIndicator size="large" color={renk.ana} /></View>;
  }

  const ust = yigin[yigin.length - 1];
  const randevu = ust.randevuId ? durum.randevular.find((r) => r.id === ust.randevuId) : null;
  let ekran;
  if (!oturum) {
    ekran = <GirisEkrani kayitliSunucu={kayitliSunucu} onGiris={girisYapildi} />;
  } else if (ust.ekran === 'detay') {
    ekran = (
      <DetayEkrani randevu={randevu} durum={durum} ben={durum.ben} onGeri={geri}
        onImza={(r) => git({ ekran: 'imza', randevuId: r.id })}
        onUrunEkle={(r) => git({ ekran: 'urun', randevuId: r.id })} />
    );
  } else if (ust.ekran === 'imza' && randevu) {
    ekran = <ImzaEkrani randevu={randevu} onGeri={geri} />;
  } else if (ust.ekran === 'urun' && randevu) {
    ekran = <UrunSecEkrani randevu={randevu} urunler={durum.urunler} onGeri={geri} />;
  } else {
    ekran = (
      <ListeEkrani durum={durum} ben={durum.ben} onAc={(id) => git({ ekran: 'detay', randevuId: id })}
        onYenile={() => veri.senkronize().catch((e) => Alert.alert('Yenilenemedi', e.message))}
        onCikis={() => cikisYap(false)} />
    );
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={{ flex: 1, backgroundColor: '#fff' }} edges={['top', 'bottom']}>
        <StatusBar style="dark" />
        {ekran}
      </SafeAreaView>
    </SafeAreaProvider>
  );
}
