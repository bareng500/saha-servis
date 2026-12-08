// Cihazda kalıcı saklama (AsyncStorage) için küçük yardımcılar.
import AsyncStorage from '@react-native-async-storage/async-storage';

const ON_EK = 'sahaservis:';

export async function oku(anahtar, varsayilan = null) {
  try {
    const ham = await AsyncStorage.getItem(ON_EK + anahtar);
    return ham == null ? varsayilan : JSON.parse(ham);
  } catch (e) {
    return varsayilan;
  }
}

export async function yaz(anahtar, deger) {
  try {
    await AsyncStorage.setItem(ON_EK + anahtar, JSON.stringify(deger));
  } catch (e) {
    // depolama dolu vb. — uygulama çalışmaya devam etsin
  }
}

export async function sil(...anahtarlar) {
  await AsyncStorage.multiRemove(anahtarlar.map((a) => ON_EK + a));
}
