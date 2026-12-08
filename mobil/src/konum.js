// Konum: yalnızca uygulama açıkken ve teknisyen izin verdiyse alınır.
import * as Location from 'expo-location';

export async function izinIste() {
  try {
    const { status } = await Location.requestForegroundPermissionsAsync();
    return status === 'granted';
  } catch (e) {
    return false;
  }
}

export async function konumAl() {
  try {
    const { status } = await Location.getForegroundPermissionsAsync();
    if (status !== 'granted') return null;
    const p = await Promise.race([
      Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced }),
      new Promise((coz) => setTimeout(() => coz(null), 8000)),
    ]);
    const k = p || (await Location.getLastKnownPositionAsync());
    return k ? { enlem: k.coords.latitude, boylam: k.coords.longitude } : null;
  } catch (e) {
    return null;
  }
}
