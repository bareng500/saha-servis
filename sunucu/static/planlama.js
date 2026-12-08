/* Planlama panosu (Schedule Board): teknisyen satırları × saat ekseni, sürükle-bırak ile randevu.
   Sunucuyla JSON konuşur; tüm iş kuralları (çakışma, yetkinlik, mesai) sunucuda denetlenir. */
(function () {
  const P = window.PLANLAMA;
  const BAS = 6 * 60, BIT = 22 * 60;   // panoda görünen saat aralığı (dakika)
  const PX = 1.1;                       // dakika başına piksel
  const ADIM = 15;                      // yapışma adımı (dakika)
  const csrf = document.querySelector('meta[name=csrf]').content;
  const DURUM_RENK = { planlandi: '#0dcaf0', yolda: '#ffc107', iste: '#0d6efd', tamamlandi: '#198754' };
  const DURUM_AD = { planlandi: 'Planlandı', yolda: 'Yolda', iste: 'İşte', tamamlandi: 'Tamamlandı' };
  const ONCELIK_AD = { acil: 'Acil', yuksek: 'Yüksek', normal: 'Normal', dusuk: 'Düşük' };
  const GUN_AD = ['Pazar', 'Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi'];

  let veri = null, surukle = null, gun = P.gun;
  const $ = (id) => document.getElementById(id);
  const url = (sablon, id) => sablon.replace(/\/0(\/|$)/, '/' + id + '$1');
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const iki = (n) => String(n).padStart(2, '0');
  const dk = (s) => parseInt(s.slice(11, 13), 10) * 60 + parseInt(s.slice(14, 16), 10);
  const saatYaz = (m) => iki(Math.floor(m / 60)) + ':' + iki(m % 60);
  const tarihTR = (s) => s.slice(8, 10) + '.' + s.slice(5, 7) + '.' + s.slice(0, 4);
  const bugunStr = () => { const d = new Date(); return d.getFullYear() + '-' + iki(d.getMonth() + 1) + '-' + iki(d.getDate()); };

  function gunKaydir(n) {
    const d = new Date(gun + 'T12:00:00');
    d.setDate(d.getDate() + n);
    return d.getFullYear() + '-' + iki(d.getMonth() + 1) + '-' + iki(d.getDate());
  }

  function isoGun(g) { const d = new Date(g + 'T12:00:00').getDay(); return d === 0 ? 7 : d; }

  function bildir(mesaj, tur) {
    const el = document.createElement('div');
    el.className = 'toast align-items-center text-bg-' + (tur || 'secondary') + ' border-0';
    el.innerHTML = '<div class="d-flex"><div class="toast-body">' + esc(mesaj) + '</div>' +
      '<button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>';
    $('bildirimler').appendChild(el);
    const t = new bootstrap.Toast(el, { delay: tur === 'danger' ? 8000 : 4000 });
    el.addEventListener('hidden.bs.toast', () => el.remove());
    t.show();
  }

  async function istek(adres, govde) {
    const yanit = await fetch(adres, {
      method: govde === undefined ? 'GET' : 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF': csrf },
      body: govde === undefined ? undefined : JSON.stringify(govde),
      credentials: 'same-origin'
    });
    if (yanit.status === 401) { location.reload(); return { tamam: false, hata: 'Oturum sona erdi' }; }
    try { return await yanit.json(); } catch (e) { return { tamam: false, hata: 'Sunucu hatası (' + yanit.status + ')' }; }
  }

  async function yukle() {
    veri = await istek(P.veri + '?tarih=' + gun);
    $('tarih').value = gun;
    $('gun-adi').textContent = GUN_AD[new Date(gun + 'T12:00:00').getDay()] + (gun === bugunStr() ? ' (bugün)' : '');
    history.replaceState(null, '', '?tarih=' + gun);
    ciz();
    bekleyenleriCiz();
  }

  // ------------------------------------------------------------ Pano
  function ciz() {
    const pano = $('pano');
    pano.innerHTML = '';
    const genislik = (BIT - BAS) * PX;

    const baslik = document.createElement('div');
    baslik.className = 'saat-basligi';
    let h = '<div class="pano-ad">Teknisyen</div><div class="d-flex" style="width:' + genislik + 'px">';
    for (let m = BAS; m < BIT; m += 60) h += '<div class="saat-hucre" style="width:' + (60 * PX) + 'px">' + saatYaz(m) + '</div>';
    baslik.innerHTML = h + '</div>';
    pano.appendChild(baslik);

    if (!veri.teknisyenler.length) {
      pano.insertAdjacentHTML('beforeend', '<div class="p-4 text-muted">Aktif teknisyen yok. Önce Teknisyenler sayfasından teknisyen ekleyin.</div>');
      return;
    }
    const calisilanGun = isoGun(gun);
    const simdi = new Date();

    veri.teknisyenler.forEach((t) => {
      const satir = document.createElement('div');
      satir.className = 'pano-satir';
      const isSayisi = veri.randevular.filter((r) => r.teknisyen_id === t.id).length;
      satir.innerHTML = '<div class="pano-ad"><span class="renk-nokta" style="background:' + esc(t.renk) + '"></span> <strong>' + esc(t.ad) + '</strong>' +
        '<small>' + esc(t.mesai_baslangic) + '–' + esc(t.mesai_bitis) + ' · ' + isSayisi + ' iş</small>' +
        (t.yetkinlikler ? '<small title="' + esc(t.yetkinlikler) + '">' + esc(t.yetkinlikler) + '</small>' : '') + '</div>';

      const cizgi = document.createElement('div');
      cizgi.className = 'zaman-cizgisi';
      cizgi.style.width = genislik + 'px';
      cizgi.style.backgroundImage = 'repeating-linear-gradient(90deg, transparent 0, transparent ' + (60 * PX - 1) + 'px, #eef0f2 ' + (60 * PX - 1) + 'px, #eef0f2 ' + (60 * PX) + 'px)';

      // Mesai dışı ve çalışılmayan gün
      const gunler = String(t.calisma_gunleri || '').split(',').map((x) => parseInt(x, 10));
      if (gunler.indexOf(calisilanGun) < 0) {
        alanEkle(cizgi, 'mesai-disi', BAS, BIT);
      } else {
        const mb = dk('0000-00-00T' + t.mesai_baslangic), mbt = dk('0000-00-00T' + t.mesai_bitis);
        if (mb > BAS) alanEkle(cizgi, 'mesai-disi', BAS, mb);
        if (mbt < BIT) alanEkle(cizgi, 'mesai-disi', mbt, BIT);
      }
      veri.izinler.filter((i) => i.teknisyen_id === t.id).forEach((i) => {
        const a = i.baslangic.slice(0, 10) < gun ? BAS : dk(i.baslangic);
        const b = i.bitis.slice(0, 10) > gun ? BIT : dk(i.bitis);
        const el = alanEkle(cizgi, 'izin', a, b);
        el.textContent = 'İzin' + (i.neden ? ': ' + i.neden : '');
      });

      veri.randevular.filter((r) => r.teknisyen_id === t.id).forEach((r) => cizgi.appendChild(blok(r, t)));

      if (gun === bugunStr()) {
        const m = simdi.getHours() * 60 + simdi.getMinutes();
        if (m > BAS && m < BIT) {
          const c = document.createElement('div');
          c.className = 'simdi-cizgisi';
          c.style.left = ((m - BAS) * PX) + 'px';
          cizgi.appendChild(c);
        }
      }

      cizgi.addEventListener('dragover', (e) => { if (surukle) { e.preventDefault(); cizgi.classList.add('uzerinde'); } });
      cizgi.addEventListener('dragleave', () => cizgi.classList.remove('uzerinde'));
      cizgi.addEventListener('drop', (e) => { e.preventDefault(); cizgi.classList.remove('uzerinde'); birak(e, t.id, cizgi); });

      satir.appendChild(cizgi);
      pano.appendChild(satir);
    });
  }

  function alanEkle(cizgi, sinif, a, b) {
    const el = document.createElement('div');
    el.className = sinif;
    el.style.left = (Math.max(a, BAS) - BAS) * PX + 'px';
    el.style.width = Math.max(0, Math.min(b, BIT) - Math.max(a, BAS)) * PX + 'px';
    cizgi.appendChild(el);
    return el;
  }

  function blok(r, t) {
    const a = r.baslangic.slice(0, 10) < gun ? BAS : dk(r.baslangic);
    const b = r.bitis.slice(0, 10) > gun ? BIT : dk(r.bitis);
    const el = document.createElement('div');
    el.className = 'blok ' + r.durum;
    el.style.left = (Math.max(a, BAS) - BAS) * PX + 'px';
    el.style.width = Math.max(22, (Math.min(b, BIT) - Math.max(a, BAS)) * PX) + 'px';
    el.style.background = t.renk;
    el.style.borderLeft = '5px solid ' + (DURUM_RENK[r.durum] || '#adb5bd');
    el.title = r.no + ' · ' + r.musteri + '\n' + r.ozet + '\n' + saatYaz(dk(r.baslangic)) + '–' + saatYaz(dk(r.bitis)) + ' · ' + (DURUM_AD[r.durum] || r.durum);
    el.innerHTML = '<b>' + esc(r.musteri) + '</b>' + esc(saatYaz(dk(r.baslangic))) + ' ' + esc(r.no);
    if (r.durum === 'planlandi') {
      el.draggable = true;
      el.addEventListener('dragstart', (e) => {
        surukle = { tur: 'randevu', id: r.id, tutma: e.offsetX };
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', 'randevu-' + r.id);
      });
      el.addEventListener('dragend', () => { surukle = null; });
    }
    el.addEventListener('click', () => randevuAc(r, t));
    return el;
  }

  async function birak(e, tekId, cizgi) {
    if (!surukle) return;
    const s = surukle;
    surukle = null;
    const kutu = cizgi.getBoundingClientRect();
    let m = BAS + (e.clientX - kutu.left - (s.tutma || 0)) / PX;
    m = Math.round(m / ADIM) * ADIM;
    m = Math.max(BAS, Math.min(BIT - ADIM, m));
    const baslangic = gun + 'T' + saatYaz(m);
    if (s.tur === 'is') {
      await kaydet(P.ekle, { is_emri_id: s.id, teknisyen_id: tekId, baslangic: baslangic });
    } else {
      await kaydet(url(P.tasi, s.id), { teknisyen_id: tekId, baslangic: baslangic });
    }
  }

  async function kaydet(adres, govde) {
    let r = await istek(adres, govde);
    if (!r.tamam && /dolu/.test(r.hata || '') && confirm(r.hata + '\n\nÇakışmaya rağmen kaydedilsin mi?')) {
      govde.zorla = true;
      r = await istek(adres, govde);
    }
    if (!r.tamam) { bildir(r.hata || 'İşlem yapılamadı', 'danger'); return false; }
    if (r.uyarilar && r.uyarilar.length) r.uyarilar.forEach((u) => bildir(u, 'warning'));
    else bildir('Kaydedildi', 'success');
    await yukle();
    return true;
  }

  // ------------------------------------------------------------ Bekleyen iş emirleri
  function bekleyenleriCiz() {
    const ara = $('bekleyen-ara').value.trim().toLocaleLowerCase('tr');
    const liste = veri.bekleyen.filter((i) => !ara ||
      (i.no + ' ' + i.musteri + ' ' + i.ozet + ' ' + (i.adres || '')).toLocaleLowerCase('tr').indexOf(ara) >= 0);
    $('bekleyen-adet').textContent = veri.bekleyen.length;
    const kap = $('bekleyenler');
    kap.innerHTML = liste.length ? '' : '<div class="text-muted small p-2">Planlanmamış iş emri yok.</div>';
    liste.forEach((i) => {
      const el = document.createElement('div');
      el.className = 'card bekleyen mb-2 ' + i.oncelik;
      el.draggable = true;
      const sla = i.sla === 'asildi' ? '<span class="sla-asildi">SLA aşıldı</span>' : (i.sla === 'riskli' ? '<span class="sla-riskli">SLA yaklaşıyor</span>' : '');
      el.innerHTML = '<div class="card-body p-2 small">' +
        '<div class="d-flex"><a class="mono" target="_blank" href="' + url(P.detay, i.id) + '">' + esc(i.no) + '</a>' +
        '<span class="ms-auto text-muted">' + esc(ONCELIK_AD[i.oncelik] || i.oncelik) + '</span></div>' +
        '<div class="fw-semibold">' + esc(i.musteri) + '</div><div>' + esc(i.ozet) + '</div>' +
        '<div class="text-muted">' + (Math.round(i.tahmini_sure_dk / 6) / 10) + ' sa' +
        (i.yetkinlik ? ' · ' + esc(i.yetkinlik) : '') + (i.tercih_tarihi ? ' · tercih ' + tarihTR(i.tercih_tarihi) : '') + '</div>' +
        '<div class="d-flex align-items-center mt-1">' + sla +
        '<button class="btn btn-sm btn-outline-primary py-0 ms-auto" type="button">Öner</button></div></div>';
      el.addEventListener('dragstart', (e) => {
        surukle = { tur: 'is', id: i.id, tutma: 0 };
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', 'is-' + i.id);
      });
      el.addEventListener('dragend', () => { surukle = null; });
      el.querySelector('button').addEventListener('click', () => oneriAc(i));
      kap.appendChild(el);
    });
  }

  // ------------------------------------------------------------ Öneri (Schedule Assistant)
  let oneriIs = null;
  const oneriModal = new bootstrap.Modal($('oneriModal'));

  function oneriAc(i) {
    oneriIs = i;
    $('oneri-is').textContent = i.no + ' · ' + i.musteri + ' · ' + i.ozet;
    $('oneri-tarih').value = i.tercih_tarihi && i.tercih_tarihi >= bugunStr() ? i.tercih_tarihi : gun;
    oneriModal.show();
    onerileriGetir();
  }

  async function onerileriGetir() {
    const tarih = $('oneri-tarih').value;
    $('oneri-liste').innerHTML = '<div class="text-muted p-3">Hesaplanıyor…</div>';
    const r = await istek(url(P.oner, oneriIs.id) + '?tarih=' + tarih);
    if (!r.tamam) { $('oneri-liste').innerHTML = '<div class="alert alert-danger">' + esc(r.hata) + '</div>'; return; }
    if (!r.oneriler.length) { $('oneri-liste').innerHTML = '<div class="alert alert-warning">Bu gün için uygun boşluğu olan teknisyen yok. Başka bir gün deneyin.</div>'; return; }
    let h = '<table class="table table-sm align-middle"><thead><tr><th>Teknisyen</th><th>Zaman</th><th>Mesafe</th><th>Yetkinlik</th><th>Doluluk</th><th></th></tr></thead><tbody>';
    r.oneriler.forEach((o, n) => {
      h += '<tr' + (!o.yetkinlik_uygun ? ' class="text-muted"' : '') + '>' +
        '<td><span class="renk-nokta" style="background:' + esc(o.renk) + '"></span> ' + esc(o.ad) + (n === 0 && o.yetkinlik_uygun ? ' <span class="badge text-bg-success">En uygun</span>' : '') + '</td>' +
        '<td>' + saatYaz(dk(o.baslangic)) + '–' + saatYaz(dk(o.bitis)) + (o.sla_uygun ? '' : ' <span class="sla-asildi" title="SLA son tarihinden sonra bitiyor">SLA</span>') + '</td>' +
        '<td>' + (o.mesafe_km == null ? '<span class="text-muted">konum yok</span>' : o.mesafe_km + ' km · ~' + o.yol_dk + ' dk') + '</td>' +
        '<td>' + (o.yetkinlik_uygun ? '<i class="bi bi-check-circle text-success"></i>' + (o.seviye ? ' sv.' + o.seviye : '') : '<i class="bi bi-x-circle text-danger"></i>') + '</td>' +
        '<td>' + o.doluluk + ' %</td>' +
        '<td class="text-end"><button class="btn btn-sm btn-primary" data-n="' + n + '">Ata</button></td></tr>';
    });
    $('oneri-liste').innerHTML = h + '</tbody></table>';
    $('oneri-liste').querySelectorAll('button[data-n]').forEach((b) => b.addEventListener('click', async () => {
      const o = r.oneriler[parseInt(b.dataset.n, 10)];
      const g = o.baslangic.slice(0, 10);
      if (g !== gun) gun = g;
      if (await kaydet(P.ekle, { is_emri_id: oneriIs.id, teknisyen_id: o.teknisyen_id, baslangic: o.baslangic })) oneriModal.hide();
    }));
  }

  // ------------------------------------------------------------ Randevu ayrıntısı
  let seciliRandevu = null;
  const randevuModal = new bootstrap.Modal($('randevuModal'));

  function randevuAc(r, t) {
    seciliRandevu = r;
    $('rm-baslik').textContent = r.no + ' · ' + (DURUM_AD[r.durum] || r.durum);
    $('rm-govde').innerHTML = '<dl class="row mb-0 small">' +
      '<dt class="col-4">Müşteri</dt><dd class="col-8">' + esc(r.musteri) + '</dd>' +
      '<dt class="col-4">İş</dt><dd class="col-8">' + esc(r.ozet) + '</dd>' +
      '<dt class="col-4">Adres</dt><dd class="col-8">' + esc(r.adres || '—') + '</dd>' +
      '<dt class="col-4">Teknisyen</dt><dd class="col-8">' + esc(t.ad) + '</dd>' +
      '<dt class="col-4">Zaman</dt><dd class="col-8">' + tarihTR(r.baslangic) + ' ' + saatYaz(dk(r.baslangic)) + '–' + saatYaz(dk(r.bitis)) + '</dd>' +
      '<dt class="col-4">Öncelik</dt><dd class="col-8">' + esc(ONCELIK_AD[r.oncelik] || r.oncelik) + '</dd></dl>';
    $('rm-detay').href = url(P.detay, r.is_emri_id);
    $('rm-iptal').style.display = (r.durum === 'planlandi' || r.durum === 'yolda') ? '' : 'none';
    randevuModal.show();
  }

  $('rm-iptal').addEventListener('click', async () => {
    if (!seciliRandevu || !confirm('Randevu iptal edilsin mi? İş emri yeniden planlanmayı bekleyenlere düşer.')) return;
    const r = await istek(url(P.iptal, seciliRandevu.id), {});
    if (!r.tamam) { bildir(r.hata, 'danger'); return; }
    randevuModal.hide();
    bildir('Randevu iptal edildi', 'success');
    yukle();
  });

  // ------------------------------------------------------------ Gün gezinme
  $('tarih').addEventListener('change', (e) => { if (e.target.value) { gun = e.target.value; yukle(); } });
  $('onceki').addEventListener('click', () => { gun = gunKaydir(-1); yukle(); });
  $('sonraki').addEventListener('click', () => { gun = gunKaydir(1); yukle(); });
  $('bugun').addEventListener('click', () => { gun = bugunStr(); yukle(); });
  $('bekleyen-ara').addEventListener('input', bekleyenleriCiz);
  $('oneri-tarih').addEventListener('change', onerileriGetir);

  // Mobilden gelen durum değişikliklerini görmek için her dakika yenile
  setInterval(() => { if (!surukle && !document.querySelector('.modal.show')) yukle(); }, 60000);
  yukle();
})();
