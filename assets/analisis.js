/* Interaksi halaman Analisis hujan, TMAT, dan kelembapan tanah (/analisis) */
(function () {
  'use strict';

  var dataEl = document.getElementById('data-analisis');
  if (!dataEl) return;

  var rawData;
  try {
    rawData = JSON.parse(dataEl.textContent || '{}');
  } catch (e) {
    return;
  }

  var params = new URLSearchParams(window.location.search);
  var state = {
    data: rawData,
    detail: rawData.detail_aktif || null,
    imeiAktif: params.get('imei') || rawData.imei_aktif || '',
    hari: Number(params.get('hari')) || rawData.hari || 14,
    dari: params.get('dari') || '',
    sampai: params.get('sampai') || '',
    q: params.get('q') || '',
    area: params.get('area') || '',
    pt: params.get('pt') || '',
    health: params.get('health') || '',
    resp: params.get('resp') || '',
    sort: params.get('sort') || 'prioritas',
    showDiurnal: false,
    loading: false,
    loadingDetail: false,
    rangeAbortCtrl: null,
    detailAbortCtrl: null
  };

  function scrollBehavior() {
    try {
      return (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) ? 'auto' : 'smooth';
    } catch (e) {
      return 'smooth';
    }
  }

  var NS = 'http://www.w3.org/2000/svg';
  var fmt1 = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  var fmt2 = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  var fmt0 = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 0 });
  var fmtTgl = new Intl.DateTimeFormat('id-ID', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short' });
  var fmtJam = new Intl.DateTimeFormat('id-ID', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
  var fmtJamOnly = new Intl.DateTimeFormat('id-ID', { timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', hour12: false });

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function num1(v) { return typeof v === 'number' && isFinite(v) ? fmt1.format(v) : '-'; }
  function num2(v) { return typeof v === 'number' && isFinite(v) ? fmt2.format(v) : '-'; }
  function num0(v) { return typeof v === 'number' && isFinite(v) ? fmt0.format(v) : '-'; }

  function qs(obj) {
    var p = new URLSearchParams();
    Object.keys(obj).forEach(function (k) {
      var val = obj[k];
      if (val !== '' && val !== null && val !== undefined) p.set(k, String(val));
    });
    var s = p.toString();
    return s ? ('?' + s) : '';
  }

  function token(nama, cadangan) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(nama).trim();
    return v || cadangan;
  }

  function svgEl(tag, attrs, text) {
    var n = document.createElementNS(NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    }
    if (text !== undefined) n.textContent = text;
    return n;
  }

  // Referensi DOM
  var elSubtitle = document.getElementById('ana-subtitle');
  var elFormRentang = document.getElementById('form-ana-rentang');
  var elDari = document.getElementById('ana-dari');
  var elSampai = document.getElementById('ana-sampai');

  var elKpiJelas = document.getElementById('ana-kpi-jelas');
  var elKpiSebagian = document.getElementById('ana-kpi-sebagian');
  var elKpiSebagianSub = document.getElementById('ana-kpi-sebagian-sub');
  var elKpiCuriga = document.getElementById('ana-kpi-curiga');
  var elKpiCurigaSub = document.getElementById('ana-kpi-curiga-sub');
  var elKpiKering = document.getElementById('ana-kpi-kering');
  var elKpiKeringSub = document.getElementById('ana-kpi-kering-sub');

  var elSearch = document.getElementById('ana-search');
  var elArea = document.getElementById('ana-area');
  var elPt = document.getElementById('ana-pt');
  var elHealth = document.getElementById('ana-health');
  var elResp = document.getElementById('ana-resp');
  var elSort = document.getElementById('ana-sort');
  var elBtnReset = document.getElementById('ana-btn-reset');
  var elActiveFilters = document.getElementById('ana-active-filters');
  var elBtnFilterMore = document.getElementById('ana-btn-filter-more');
  var elFilterAdvanced = document.getElementById('filter-advanced-ana');
  var elFilterMoreCnt = document.getElementById('ana-filter-more-cnt');
  var elCntAlat = document.getElementById('cnt-ana-alat');
  var elTbodyRingkasan = document.getElementById('tbody-ana-ringkasan');
  var elBtnSalinRingkasan = document.getElementById('btn-salin-ana-ringkasan');
  var elBtnXlsxRingkasan = document.getElementById('btn-xlsx-ana-ringkasan');
  var elStatusRingkasan = document.getElementById('ana-ringkasan-status');

  var elDetailNama = document.getElementById('ana-detail-nama');
  var elDetailBadge = document.getElementById('ana-detail-badge');
  var elDetailHealthBadge = document.getElementById('ana-detail-health-badge');
  var elDetailMeta = document.getElementById('ana-detail-meta');
  var elDeviceSelect = document.getElementById('ana-device-select');
  var elDetailLink = document.getElementById('ana-detail-link');
  var elDetailKesimpulan = document.getElementById('ana-detail-kesimpulan');
  var elDetailCatatan = document.getElementById('ana-detail-catatan');
  var elSensorGrid = document.getElementById('ana-sensor-grid');

  var elDkpiHujan = document.getElementById('ana-dkpi-hujan');
  var elDkpiHujanSub = document.getElementById('ana-dkpi-hujan-sub');
  var elDkpiTmat = document.getElementById('ana-dkpi-tmat');
  var elDkpiTmatSub = document.getElementById('ana-dkpi-tmat-sub');
  var elDkpiSoil = document.getElementById('ana-dkpi-soil');
  var elDkpiSoilSub = document.getElementById('ana-dkpi-soil-sub');
  var elDkpiCorr = document.getElementById('ana-dkpi-corr');
  var elDkpiCorrSub = document.getElementById('ana-dkpi-corr-sub');

  var elLegDiurnal = document.getElementById('ana-leg-diurnal');
  var elToggleDiurnalWrap = document.getElementById('ana-toggle-diurnal-wrap');
  var elToggleDiurnal = document.getElementById('ana-toggle-diurnal');
  var elSvg = document.getElementById('grafik-analisis');
  var elTip = document.getElementById('ana-grafik-tip');
  var elGrafikRentang = document.getElementById('ana-grafik-rentang');
  var elBtnSalinGrafik = document.getElementById('btn-salin-ana-grafik');
  var elStatusGrafik = document.getElementById('ana-grafik-status');

  var elCntKejadian = document.getElementById('cnt-ana-kejadian');
  var elTbodyKejadian = document.getElementById('tbody-ana-kejadian');
  var elBtnSalinKejadian = document.getElementById('btn-salin-ana-kejadian');
  var elBtnXlsxKejadian = document.getElementById('btn-xlsx-ana-kejadian');
  var elStatusKejadian = document.getElementById('ana-kejadian-status');

  var geom = null;

  function epMinMm() {
    var aa = (state.data && state.data.aturan_analisis) || {};
    return typeof aa.hujan_episode_min_mm === 'number' ? aa.hujan_episode_min_mm : 2.0;
  }

  function pillClass(st) {
    if (st === 'Normal') return 'is-ok';
    if (st === 'Perhatian') return 'is-warn';
    if (st === 'Bermasalah') return 'is-danger';
    return 'is-muted';
  }

  function sensorPillHtml(huruf, nama, info) {
    var st = (info && info.status) || 'Tanpa data';
    var ringkas = (info && info.ringkas) || st;
    var tip = nama + ': ' + st + ' - ' + ringkas;
    return '<span class="sensor-pill ' + pillClass(st) + '" title="' + esc(tip) + '" aria-label="' + esc(nama + ' ' + st) + '">' + esc(huruf) + '</span>';
  }

  function getFilteredAlat() {
    var rows = (state.data && state.data.ringkasan_alat) || [];
    var q = state.q.trim().toLowerCase();
    var out = rows.filter(function (r) {
      if (state.area && r.region !== state.area) return false;
      if (state.pt && r.pt !== state.pt) return false;
      if (state.health && r.kesehatan_sensor !== state.health) return false;
      if (state.resp && r.status_respons !== state.resp && r.status !== state.resp) return false;
      if (q) {
        var hay = [r.name, r.imei, r.pt, r.region, r.status, r.status_respons, r.kesehatan_sensor, r.catatan_teks, r.kesimpulan].join(' ').toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    });
    var rankH = { 'Bermasalah': 0, 'Perhatian': 1, 'Normal': 2, 'Data belum cukup': 3 };
    var rankR = { 'Tidak merespons': 0, 'Respons jelas': 1, 'Respons sebagian': 2, 'Belum ada hujan': 3, 'Data belum cukup': 4 };
    out.sort(function (a, b) {
      if (state.sort === 'prioritas') {
        var dh = (rankH[a.kesehatan_sensor] === undefined ? 9 : rankH[a.kesehatan_sensor]) - (rankH[b.kesehatan_sensor] === undefined ? 9 : rankH[b.kesehatan_sensor]);
        if (dh !== 0) return dh;
        var dr = (rankR[a.status_respons] === undefined ? 9 : rankR[a.status_respons]) - (rankR[b.status_respons] === undefined ? 9 : rankR[b.status_respons]);
        if (dr !== 0) return dr;
        return (b.total_hujan_mm - a.total_hujan_mm) || a.name.localeCompare(b.name);
      }
      if (state.sort === 'hujan-desc') return (b.total_hujan_mm - a.total_hujan_mm) || a.name.localeCompare(b.name);
      if (state.sort === 'tmat-desc') {
        var va = a.median_delta_tmat_bersih_cm !== null && a.median_delta_tmat_bersih_cm !== undefined ? a.median_delta_tmat_bersih_cm : -999;
        var vb = b.median_delta_tmat_bersih_cm !== null && b.median_delta_tmat_bersih_cm !== undefined ? b.median_delta_tmat_bersih_cm : -999;
        return (vb - va) || a.name.localeCompare(b.name);
      }
      if (state.sort === 'rasio-desc') {
        var ra = a.rasio_tmat_per_10mm !== null && a.rasio_tmat_per_10mm !== undefined ? a.rasio_tmat_per_10mm : -999;
        var rb = b.rasio_tmat_per_10mm !== null && b.rasio_tmat_per_10mm !== undefined ? b.rasio_tmat_per_10mm : -999;
        return (rb - ra) || a.name.localeCompare(b.name);
      }
      if (state.sort === 'corr-desc') {
        var ca = typeof a.r_hujan_tmat === 'number' ? a.r_hujan_tmat : -999;
        var cb = typeof b.r_hujan_tmat === 'number' ? b.r_hujan_tmat : -999;
        return (cb - ca) || a.name.localeCompare(b.name);
      }
      if (state.sort === 'nama') return a.name.localeCompare(b.name);
      return 0;
    });
    return out;
  }

  function rebuildPtOptions() {
    if (!elPt) return;
    var rows = (state.data && state.data.ringkasan_alat) || [];
    var seen = {};
    var pts = [];
    rows.forEach(function (r) {
      if (state.area && r.region !== state.area) return;
      if (r.pt && !seen[r.pt]) {
        seen[r.pt] = true;
        pts.push(r.pt);
      }
    });
    pts.sort();
    if (state.pt && !seen[state.pt]) state.pt = '';
    elPt.innerHTML = '<option value="">Semua PT</option>' + pts.map(function (p) {
      return '<option value="' + esc(p) + '"' + (p === state.pt ? ' selected' : '') + '>' + esc(p) + '</option>';
    }).join('');
  }

  function rebuildDeviceSelect() {
    if (!elDeviceSelect) return;
    var rows = (state.data && state.data.ringkasan_alat) || [];
    elDeviceSelect.innerHTML = rows.map(function (r) {
      return '<option value="' + esc(r.imei) + '"' + (r.imei === state.imeiAktif ? ' selected' : '') + '>' +
        esc(r.name) + ' (' + esc(r.pt) + ' · ' + esc(r.kesehatan_sensor || r.status) + ')</option>';
    }).join('');
  }

  function syncLinksAndUrl() {
    var baseQ = {
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai,
      area: state.area,
      pt: state.pt,
      health: state.health,
      resp: state.resp,
      q: state.q.trim(),
      sort: state.sort !== 'prioritas' ? state.sort : '',
      imei: state.imeiAktif
    };
    try { window.history.replaceState(null, '', window.location.pathname + qs(baseQ)); } catch (e) { /* abaikan */ }

    var xRingkasan = '/unduh/analisis.xlsx' + qs({
      hari: baseQ.hari, dari: baseQ.dari, sampai: baseQ.sampai,
      area: baseQ.area, pt: baseQ.pt, health: baseQ.health, resp: baseQ.resp, q: baseQ.q, sort: baseQ.sort
    });
    if (elBtnXlsxRingkasan) elBtnXlsxRingkasan.setAttribute('href', xRingkasan);

    if (elBtnXlsxKejadian && state.imeiAktif) {
      elBtnXlsxKejadian.setAttribute('href', '/unduh/analisis/' + encodeURIComponent(state.imeiAktif) + '.xlsx' + qs({
        hari: baseQ.hari, dari: baseQ.dari, sampai: baseQ.sampai
      }));
    }
  }

  function renderPresetButtons() {
    document.querySelectorAll('[data-ana-hari]').forEach(function (btn) {
      var h = Number(btn.dataset.anaHari);
      var active = !state.dari && !state.sampai && h === state.hari;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function renderRingkasan() {
    var d = state.data || {};
    var rows = getFilteredAlat();
    var all = d.ringkasan_alat || [];
    var hr = { 'Respons jelas': 0, 'Respons sebagian': 0, 'Tidak merespons': 0, 'Belum ada hujan': 0, 'Data belum cukup': 0 };
    var hk = { 'Bermasalah': 0, 'Perhatian': 0, 'Normal': 0, 'Data belum cukup': 0 };
    var hsb = { hujan: 0, tmat: 0, soil: 0 };
    all.forEach(function (r) {
      if (state.area && r.region !== state.area) return;
      var sr = r.status_respons || r.status;
      var ks = r.kesehatan_sensor || 'Normal';
      hr[sr] = (hr[sr] || 0) + 1;
      hk[ks] = (hk[ks] || 0) + 1;
      var sens = r.sensor || {};
      if (sens.hujan && sens.hujan.status === 'Bermasalah') hsb.hujan += 1;
      if (sens.tmat && sens.tmat.status === 'Bermasalah') hsb.tmat += 1;
      if (sens.soil && sens.soil.status === 'Bermasalah') hsb.soil += 1;
    });

    if (elSubtitle) {
      elSubtitle.textContent = all.length + ' alat · ' + (d.rentang_label || '') + ' · Episode hujan minimal ' + num1(epMinMm()) + ' mm, jeda respons 24 jam pasca-hujan';
    }
    if (elDari && d.dari) elDari.value = d.dari;
    if (elSampai && d.sampai) elSampai.value = d.sampai;
    if (elKpiJelas) elKpiJelas.textContent = String(hr['Respons jelas'] || 0);
    if (elKpiSebagian) elKpiSebagian.textContent = String((hr['Respons sebagian'] || 0) + (hr['Tidak merespons'] || 0));
    if (elKpiSebagianSub) elKpiSebagianSub.textContent = (hr['Respons sebagian'] || 0) + ' sebagian · ' + (hr['Tidak merespons'] || 0) + ' tidak merespons';
    if (elKpiCuriga) elKpiCuriga.textContent = String(hk['Bermasalah'] || 0);
    if (elKpiCurigaSub) {
      elKpiCurigaSub.textContent = hsb.hujan + ' hujan, ' + hsb.tmat + ' TMAT, ' + hsb.soil + ' tanah' + (hk['Perhatian'] ? (' · ' + hk['Perhatian'] + ' perhatian') : '');
    }
    if (elKpiKering) elKpiKering.textContent = String((hr['Belum ada hujan'] || 0) + (hr['Data belum cukup'] || 0));
    if (elKpiKeringSub) elKpiKeringSub.textContent = (hr['Belum ada hujan'] || 0) + ' tanpa hujan · ' + (hr['Data belum cukup'] || 0) + ' kurang data';

    if (elCntAlat) elCntAlat.textContent = String(rows.length);
    if (elTbodyRingkasan) {
      if (!rows.length) {
        elTbodyRingkasan.innerHTML = '<tr><td colspan="10" class="kosong-panel">Tidak ada alat yang cocok dengan filter ini.</td></tr>';
      } else {
        elTbodyRingkasan.innerHTML = rows.map(function (r) {
          var sel = r.imei === state.imeiAktif;
          var sens = r.sensor || {};
          var pills = '<div class="sensor-pills" aria-label="Status sensor hujan, TMAT, dan tanah">' +
            sensorPillHtml('H', 'Sensor hujan', sens.hujan) +
            sensorPillHtml('T', 'Sensor TMAT', sens.tmat) +
            sensorPillHtml('K', 'Sensor tanah', sens.soil) +
            '</div>';
          var medB = r.median_delta_tmat_bersih_cm;
          var rasio = r.rasio_tmat_per_10mm;
          var tmatCell = (typeof medB === 'number')
            ? (num1(medB) + (typeof rasio === 'number' ? ('<span class="sub-val">' + num1(rasio) + ' cm/10 mm</span>') : ''))
            : '-';
          var sr = r.status_respons || r.status || '-';
          var srCls = r.status_respons_kelas || r.status_kelas || 'resp-muted';
          var ks = r.kesehatan_sensor || '-';
          var ksCls = r.kesehatan_kelas || 'resp-muted';
          var temuan = (r.catatan_sensor && r.catatan_sensor.length) ? r.catatan_sensor[0] : (r.kesimpulan || '');
          return (
            '<tr class="baris-pt-klik' + (sel ? ' is-selected' : '') + '" data-ana-imei="' + esc(r.imei) + '" tabindex="0" aria-selected="' + (sel ? 'true' : 'false') + '">' +
            '<th scope="row">' + esc(r.name) + '<span class="sub-val">' + esc(r.pt) + ' · ' + esc(r.region) + '</span></th>' +
            '<td><span class="tag ' + esc(srCls) + '">' + esc(sr) + '</span></td>' +
            '<td><div class="health-cell"><span class="tag ' + esc(ksCls) + '">' + esc(ks) + '</span>' + pills + '</div></td>' +
            '<td class="v">' + r.jumlah_kejadian + '</td>' +
            '<td class="v">' + num1(r.total_hujan_mm) + '</td>' +
            '<td class="v">' + tmatCell + '</td>' +
            '<td class="v">' + (typeof r.median_lag_tmat_jam === 'number' ? (num0(r.median_lag_tmat_jam) + ' jam') : '-') + '</td>' +
            '<td class="v">' + (typeof r.median_delta_soil_pct === 'number' ? (num1(r.median_delta_soil_pct) + '%') : '-') + '</td>' +
            '<td class="v">' + (typeof r.r_hujan_tmat === 'number' ? num2(r.r_hujan_tmat) : '-') + '</td>' +
            '<td class="kol-teks">' + esc(temuan) + '</td>' +
            '</tr>'
          );
        }).join('');
      }
    }

    if (elSearch && elSearch.value !== state.q) elSearch.value = state.q;
    if (elArea) elArea.value = state.area;
    if (elPt) elPt.value = state.pt;
    if (elHealth) elHealth.value = state.health;
    if (elResp) elResp.value = state.resp;
    if (elSort) elSort.value = state.sort;
    if (elBtnReset) {
      var hasF = Boolean(state.q || state.area || state.pt || state.health || state.resp || state.sort !== 'prioritas');
      elBtnReset.disabled = !hasF;
      elBtnReset.setAttribute('aria-disabled', hasF ? 'false' : 'true');
    }
    renderActiveFilters(rows.length, (((state.data && state.data.ringkasan_alat) || []).length));
    renderPresetButtons();
    syncLinksAndUrl();
  }

  function resetFilters() {
    state.q = '';
    state.area = '';
    state.pt = '';
    state.health = '';
    state.resp = '';
    state.sort = 'prioritas';
    rebuildPtOptions();
    renderRingkasan();
  }

  function renderActiveFilters(visibleLen, totalLen) {
    var advCount = 0;
    if (state.health) advCount += 1;
    if (state.resp) advCount += 1;
    if (state.sort && state.sort !== 'prioritas') advCount += 1;
    if (elFilterMoreCnt) {
      elFilterMoreCnt.textContent = String(advCount);
      elFilterMoreCnt.hidden = advCount === 0;
    }
    if (!elActiveFilters) return;
    var pills = [];
    if (state.q.trim()) pills.push({ key: 'q', label: 'Cari: ' + state.q.trim() });
    if (state.area) pills.push({ key: 'area', label: 'Area: ' + state.area });
    if (state.pt) pills.push({ key: 'pt', label: 'PT: ' + state.pt });
    if (state.health) pills.push({ key: 'health', label: 'Kesehatan: ' + state.health });
    if (state.resp) pills.push({ key: 'resp', label: 'Respons: ' + state.resp });
    if (state.sort && state.sort !== 'prioritas') {
      var opt = elSort && elSort.options ? elSort.options[elSort.selectedIndex] : null;
      pills.push({ key: 'sort', label: 'Urut: ' + (opt ? opt.text : state.sort) });
    }
    if (!pills.length) {
      elActiveFilters.hidden = true;
      elActiveFilters.innerHTML = '';
      return;
    }
    var html = ['<span class="filter-count">Menampilkan ' + visibleLen + ' dari ' + totalLen + ' alat</span>'];
    pills.forEach(function (p) {
      html.push(
        '<span class="filter-pill">' + esc(p.label) +
        '<button type="button" class="filter-pill-x" data-ana-clear="' + esc(p.key) + '" aria-label="Hapus filter ' + esc(p.label) + '">×</button>' +
        '</span>'
      );
    });
    html.push('<button type="button" class="btn btn-sm btn-ghost" data-ana-clear="all">Hapus semua</button>');
    elActiveFilters.innerHTML = html.join('');
    elActiveFilters.hidden = false;
  }

  function renderSensorCards(rk) {
    if (!elSensorGrid) return;
    var sens = rk.sensor || {};
    var diu = rk.diurnal || {};
    var out = rk.outlier || {};
    var peer = rk.peer || {};

    var pMeta = peer.jumlah
      ? ('Pembanding ' + peer.sumber + ' (' + peer.jumlah + ' alat, median ' + num1(peer.median_hujan_mm) + ' mm)')
      : 'Belum ada pembanding hujan aktif';

    var tParts = ['Cakupan ' + num1(rk.cakupan_tmat_pct || 0) + '% (' + (rk.jam_tmat || 0) + ' jam)'];
    if (typeof diu.amplitudo_cm === 'number') tParts.push('Diurnal ' + num1(diu.amplitudo_cm) + ' cm');
    if (typeof diu.r_suhu === 'number') tParts.push('r suhu ' + num2(diu.r_suhu));
    var tOut = Number(out.tmat_fisik || 0) + Number(out.tmat_spike || 0);
    if (tOut > 0) tParts.push(tOut + ' outlier disaring');

    var sParts = ['Jenuh >90%: ' + num1(rk.persen_jenuh_soil || 0) + '% jam'];
    var sOut = Number(out.soil_glitch || 0) + Number(out.soil_fisik || 0);
    if (sOut > 0) sParts.push(sOut + ' glitch disaring');

    function card(judul, info, meta) {
      var st = (info && info.status) || '-';
      var cls = (info && info.kelas) || 'resp-muted';
      var ringkas = (info && info.ringkas) || '-';
      return (
        '<div class="sensor-audit-card">' +
        '<div class="sensor-audit-head">' +
        '<span class="sensor-audit-title">' + esc(judul) + '</span>' +
        '<span class="tag ' + esc(cls) + '">' + esc(st) + '</span>' +
        '</div>' +
        '<p class="sensor-audit-desc">' + esc(ringkas) + '</p>' +
        '<p class="sensor-audit-meta">' + esc(meta) + '</p>' +
        '</div>'
      );
    }

    elSensorGrid.innerHTML =
      card('Sensor hujan', sens.hujan, pMeta) +
      card('Sensor TMAT', sens.tmat, tParts.join(' · ')) +
      card('Sensor kelembapan tanah', sens.soil, sParts.join(' · '));
  }

  function ticks(lo, hi, count) {
    var out = [];
    if (!isFinite(lo) || !isFinite(hi)) return out;
    if (hi <= lo) return [lo];
    var step = (hi - lo) / count;
    for (var i = 0; i <= count; i += 1) out.push(lo + step * i);
    return out;
  }

  function buildPaths(pts, xOf, yOf, gapMs) {
    var list = [];
    var cur = '';
    var prevT = null;
    for (var i = 0; i < pts.length; i += 1) {
      var t = pts[i][0];
      var v = pts[i][1];
      var cmd = (prevT === null || (t - prevT) > gapMs) ? 'M' : 'L';
      cur += (cmd === 'M' && cur ? ' ' : '') + cmd + xOf(t).toFixed(1) + ' ' + yOf(v).toFixed(1);
      prevT = t;
    }
    if (cur) list.push(cur);
    return list;
  }

  // Standar ekspor desktop 16:9 (1200x675 logis @2x = 2400x1350 px)
  var EXPORT_TOTAL_W = 1200;
  var EXPORT_TOTAL_H = 675;
  var EXPORT_PAD_X = 28;
  var EXPORT_PAD_TOP = 24;
  var EXPORT_PAD_BOTTOM = 22;
  var EXPORT_HEAD_H = 92;
  var EXPORT_FOOT_H = 22;
  var EXPORT_PLOT_W = EXPORT_TOTAL_W - EXPORT_PAD_X * 2; // 1144
  var EXPORT_PLOT_H = EXPORT_TOTAL_H - EXPORT_PAD_TOP - EXPORT_HEAD_H - EXPORT_FOOT_H - EXPORT_PAD_BOTTOM; // 515

  var FRAKSI_HUJAN = 0.30;
  var FRAKSI_CELAH_HUJAN = 0.05;

  function batasHujan(max) {
    var m = Math.max(0, max);
    if (m <= 0) return 5;
    var target = m * 1.05;
    if (target <= 5) return 5;
    if (target <= 50) return Math.ceil(target / 5) * 5;
    if (target <= 100) return Math.ceil(target / 10) * 10;
    if (target <= 250) return Math.ceil(target / 25) * 25;
    return Math.ceil(target / 50) * 50;
  }

  function hitungRentangTmat(tmatVals, adaHujanAktif) {
    var lantai = -40;
    var atap = 10;
    var tmatMinData = tmatVals.length ? Math.min.apply(null, tmatVals) : lantai;
    var tmatMaxData = tmatVals.length ? Math.max.apply(null, tmatVals) : atap;
    var tmatHi = Math.max(atap, Math.ceil(tmatMaxData / 10) * 10);
    var tmatLo = Math.min(lantai, Math.floor(tmatMinData / 10) * 10);
    if (adaHujanAktif && tmatVals.length) {
      var fraksiBawah = FRAKSI_HUJAN + FRAKSI_CELAH_HUJAN;
      var needLo = (tmatMinData - fraksiBawah * tmatHi) / (1 - fraksiBawah);
      var loAman = Math.floor(needLo / 10) * 10;
      if (loAman < tmatLo) tmatLo = loAman;
    }
    return { lo: tmatLo, hi: tmatHi };
  }

  function ticksTmat(lo, hi) {
    var span = hi - lo;
    if (span <= 90) {
      var out = [];
      for (var v = lo; v <= hi; v += 10) out.push(v);
      return out;
    }
    if (span <= 160) {
      var out2 = [];
      for (var v2 = Math.ceil(lo / 20) * 20; v2 <= hi; v2 += 20) out2.push(v2);
      return out2;
    }
    return ticks(lo, hi, 6);
  }

  function drawChart(targetSvg, forceLight) {
    if (!targetSvg) return null;
    var detail = state.detail;
    var rows = (detail && detail.rows) || [];
    var rowsAdj = (detail && detail.rows_adj) || [];
    var outliers = (detail && detail.outliers) || [];
    var events = (detail && detail.kejadian) || [];
    var kotak = targetSvg.getBoundingClientRect();
    var W = forceLight ? EXPORT_PLOT_W : Math.max(300, Math.round(kotak.width) || 760);
    var H = forceLight ? EXPORT_PLOT_H : (W < 520 ? 290 : 320);

    targetSvg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    if (forceLight) {
      targetSvg.setAttribute('width', W);
      targetSvg.setAttribute('height', H);
    }
    while (targetSvg.firstChild) targetSvg.removeChild(targetSvg.firstChild);

    if (!rows.length) {
      targetSvg.appendChild(svgEl('text', {
        x: W / 2, y: H / 2, 'text-anchor': 'middle',
        fill: forceLight ? '#5A6B70' : token('--muted', '#5A6B70'),
        'font-size': 13
      }, 'Belum ada data pembacaan pada rentang ini.'));
      return null;
    }

    var cBg = forceLight ? '#FFFFFF' : 'transparent';
    var cGrid = forceLight ? '#EDF0F0' : token('--grid-line', '#EDF0F0');
    var cAxis = forceLight ? '#CFD6D8' : token('--border-strong', '#CFD6D8');
    var cMuted = forceLight ? '#5A6B70' : token('--muted', '#5A6B70');
    var cTmat = forceLight ? '#090B0C' : token('--seri-tmat', '#090B0C');
    var cDiurnal = forceLight ? '#6D28D9' : (document.documentElement.getAttribute('data-theme') === 'dark' ? '#C4B5FD' : '#6D28D9');
    var cSoil = forceLight ? '#B85D00' : token('--seri-tanah', '#B85D00');
    var cRain = forceLight ? '#0084CC' : token('--seri-hujan', '#0084CC');
    var cBand = forceLight ? 'rgba(0,132,204,0.10)' : 'rgba(0,132,204,0.16)';
    var cOutlier = forceLight ? '#E40014' : token('--danger-dot', '#E40014');

    if (forceLight) {
      targetSvg.appendChild(svgEl('rect', { x: 0, y: 0, width: W, height: H, fill: cBg }));
    }

    var sempit = W < 520;
    var mLeft = sempit ? 48 : 58;
    var mRight = sempit ? 64 : 74;
    var mTop = 18;
    var mBottom = 30;
    var plotW = W - mLeft - mRight;
    var totalPlotH = H - mTop - mBottom;
    var plotBawah = mTop + totalPlotH;
    var rainH = Math.round(totalPlotH * FRAKSI_HUJAN);
    var gapH = Math.round(totalPlotH * FRAKSI_CELAH_HUJAN);
    var soilH = Math.max(40, totalPlotH - rainH - gapH);
    var rainTop = plotBawah - rainH;

    var t0 = rows[0][0];
    var t1 = rows[rows.length - 1][0];
    if (t1 <= t0) t1 = t0 + 3600000;
    var xOf = function (t) { return mLeft + ((t - t0) / (t1 - t0)) * plotW; };

    // Pita episode hujan di belakang grafik
    events.forEach(function (ev) {
      var x1 = Math.max(mLeft, xOf(ev.mulai_ts_ms));
      var x2 = Math.min(mLeft + plotW, Math.max(x1 + 4, xOf(ev.selesai_ts_ms)));
      targetSvg.appendChild(svgEl('rect', {
        x: x1.toFixed(1), y: mTop, width: (x2 - x1).toFixed(1), height: totalPlotH,
        fill: cBand, class: 'event-band'
      }));
    });

    // Skala curah hujan (pita 30% terbawah)
    var rainVals = rows.map(function (r) { return r[2]; }).filter(function (v) { return typeof v === 'number'; });
    var maxRain = rainVals.length ? Math.max.apply(null, rainVals) : 0;
    var rMax = batasHujan(maxRain);
    var yRain = function (v) { return plotBawah - (Math.max(0, Math.min(rMax, v)) / rMax) * rainH; };

    // Skala TMAT bersih (tidak tergencet outlier)
    var tmatVals = rows.map(function (r) { return r[1]; }).filter(function (v) { return typeof v === 'number'; });
    if (state.showDiurnal && rowsAdj.length) {
      rowsAdj.forEach(function (p) { if (typeof p[1] === 'number') tmatVals.push(p[1]); });
    }
    var rentangTmat = hitungRentangTmat(tmatVals, maxRain > 0);
    var tLo = rentangTmat.lo;
    var tHi = rentangTmat.hi;
    var yTmat = function (v) { return plotBawah - ((Math.max(tLo, Math.min(tHi, v)) - tLo) / (tHi - tLo || 1)) * totalPlotH; };

    // Skala Kelembapan tanah (kanan atas)
    var soilVals = rows.map(function (r) { return r[3]; }).filter(function (v) { return typeof v === 'number'; });
    var sLo = soilVals.length ? Math.max(0, Math.floor((Math.min.apply(null, soilVals) - 5) / 10) * 10) : 0;
    var sHi = soilVals.length ? Math.min(100, Math.ceil((Math.max.apply(null, soilVals) + 5) / 10) * 10) : 100;
    if (sHi <= sLo) { sLo = Math.max(0, sLo - 10); sHi = Math.min(100, sHi + 10); }
    var ySoil = function (v) { return (mTop + soilH) - ((v - sLo) / (sHi - sLo)) * soilH; };

    // Grid & label TMAT penuh
    ticksTmat(tLo, tHi).forEach(function (v) {
      var y = yTmat(v);
      targetSvg.appendChild(svgEl('line', { x1: mLeft, x2: mLeft + plotW, y1: y.toFixed(1), y2: y.toFixed(1), stroke: cGrid, 'stroke-width': 1 }));
      targetSvg.appendChild(svgEl('text', {
        x: mLeft - 6, y: (y + 3.5).toFixed(1), 'text-anchor': 'end', fill: cMuted,
        'font-family': '"JetBrains Mono",monospace', 'font-size': 10.5
      }, fmt0.format(v)));
    });
    ticks(sLo, sHi, 4).forEach(function (v) {
      var y = ySoil(v);
      targetSvg.appendChild(svgEl('text', {
        x: mLeft + plotW + 6, y: (y + 3.5).toFixed(1), 'text-anchor': 'start', fill: cSoil,
        'font-family': '"JetBrains Mono",monospace', 'font-size': 10.5
      }, fmt0.format(v) + '%'));
    });

    // Judul sumbu
    targetSvg.appendChild(svgEl('text', {
      x: 11, y: mTop + totalPlotH / 2, 'text-anchor': 'middle', fill: cMuted, 'font-size': 11,
      transform: 'rotate(-90 11 ' + (mTop + totalPlotH / 2) + ')'
    }, 'TMAT (cm)'));
    targetSvg.appendChild(svgEl('text', {
      x: W - 10, y: mTop + soilH / 2, 'text-anchor': 'middle', fill: cSoil, 'font-size': 11,
      transform: 'rotate(-90 ' + (W - 10) + ' ' + (mTop + soilH / 2) + ')'
    }, 'Tanah (%)'));

    // Garis dasar dan label skala hujan
    targetSvg.appendChild(svgEl('line', { x1: mLeft, x2: mLeft + plotW, y1: plotBawah, y2: plotBawah, stroke: cAxis, 'stroke-width': 1 }));
    targetSvg.appendChild(svgEl('line', {
      x1: mLeft, x2: mLeft + plotW, y1: rainTop.toFixed(1), y2: rainTop.toFixed(1),
      stroke: 'rgba(0,132,204,0.18)', 'stroke-width': 1, 'stroke-dasharray': '3 4'
    }));
    targetSvg.appendChild(svgEl('text', {
      x: mLeft + plotW + 6, y: (rainTop + 6).toFixed(1), fill: cRain, 'font-family': '"JetBrains Mono",monospace', 'font-size': 10
    }, fmt0.format(rMax) + ' mm'));
    targetSvg.appendChild(svgEl('text', {
      x: mLeft + plotW + 6, y: (plotBawah + 3).toFixed(1), fill: cRain, 'font-family': '"JetBrains Mono",monospace', 'font-size': 10
    }, '0 mm'));
    targetSvg.appendChild(svgEl('text', {
      x: W - 10, y: rainTop + rainH / 2, 'text-anchor': 'middle', fill: cRain, 'font-size': 10,
      transform: 'rotate(-90 ' + (W - 10) + ' ' + (rainTop + rainH / 2) + ')'
    }, 'Hujan'));

    // Sumbu waktu
    var nTicks = sempit ? 2 : (W < 760 ? 4 : 6);
    var pendek = (t1 - t0) < 36 * 3600000;
    for (var ti = 0; ti <= nTicks; ti += 1) {
      var tt = t0 + ((t1 - t0) * ti) / nTicks;
      var tx = xOf(tt);
      var lbl = pendek
        ? (sempit ? fmtJamOnly.format(new Date(tt)).replace(':', '.') : fmtJam.format(new Date(tt)).replace(':', '.'))
        : fmtTgl.format(new Date(tt));
      targetSvg.appendChild(svgEl('text', {
        x: tx.toFixed(1), y: H - 10, 'text-anchor': ti === 0 ? 'start' : (ti === nTicks ? 'end' : 'middle'),
        fill: cMuted, 'font-family': '"JetBrains Mono",monospace', 'font-size': 10.5
      }, lbl));
    }

    // Batang curah hujan
    var barW = Math.max(3, Math.min(18, (plotW / Math.max(1, rows.length)) * 0.78));
    rows.forEach(function (r) {
      if (typeof r[2] !== 'number' || r[2] <= 0) return;
      var bx = xOf(r[0]) - barW / 2;
      var bh = Math.max(3, plotBawah - yRain(r[2]));
      var by = plotBawah - bh;
      targetSvg.appendChild(svgEl('rect', {
        x: bx.toFixed(1), y: by.toFixed(1), width: barW.toFixed(1), height: bh.toFixed(1),
        fill: cRain, rx: 1.5
      }));
    });

    // Garis Kelembapan tanah, TMAT bersih, dan TMAT koreksi diurnal opsional
    var gapMs = 90 * 60000;
    var soilPts = rows.filter(function (r) { return typeof r[3] === 'number'; }).map(function (r) { return [r[0], r[3]]; });
    buildPaths(soilPts, xOf, ySoil, gapMs).forEach(function (d) {
      targetSvg.appendChild(svgEl('path', {
        d: d, fill: 'none', stroke: cSoil, 'stroke-width': 1.6, 'stroke-dasharray': '5 3',
        'stroke-linejoin': 'round', 'stroke-linecap': 'round'
      }));
    });

    var tmatPts = rows.filter(function (r) { return typeof r[1] === 'number'; }).map(function (r) { return [r[0], r[1]]; });
    buildPaths(tmatPts, xOf, yTmat, gapMs).forEach(function (d) {
      targetSvg.appendChild(svgEl('path', {
        d: d, fill: 'none', stroke: cTmat, 'stroke-width': 2.0,
        'stroke-linejoin': 'round', 'stroke-linecap': 'round'
      }));
    });

    if (state.showDiurnal && rowsAdj.length) {
      buildPaths(rowsAdj, xOf, yTmat, gapMs).forEach(function (d) {
        targetSvg.appendChild(svgEl('path', {
          d: d, fill: 'none', stroke: cDiurnal, 'stroke-width': 1.7, 'stroke-dasharray': '4 3',
          'stroke-linejoin': 'round', 'stroke-linecap': 'round'
        }));
      });
    }

    // Penanda diamond kecil untuk titik outlier yang disaring
    outliers.forEach(function (o) {
      if (o.ts_ms < t0 || o.ts_ms > t1) return;
      var ox = xOf(o.ts_ms);
      var oy;
      if (o.jenis === 'soil_glitch' || o.jenis === 'soil_fisik') {
        oy = mTop + soilH - 4;
      } else {
        oy = yTmat(o.nilai_mentah);
        if (oy < mTop + 4) oy = mTop + 4;
        if (oy > plotBawah - 4) oy = plotBawah - 4;
      }
      var r = 3.5;
      var pts = ox.toFixed(1) + ',' + (oy - r).toFixed(1) + ' ' +
        (ox + r).toFixed(1) + ',' + oy.toFixed(1) + ' ' +
        ox.toFixed(1) + ',' + (oy + r).toFixed(1) + ' ' +
        (ox - r).toFixed(1) + ',' + oy.toFixed(1);
      targetSvg.appendChild(svgEl('polygon', {
        points: pts, fill: cOutlier, opacity: '0.85',
        stroke: forceLight ? '#FFFFFF' : token('--bg-card', '#FFFFFF'), 'stroke-width': 1
      }));
    });

    if (!forceLight) {
      var hoverLayer = svgEl('g', { class: 'ana-hover-layer' });
      targetSvg.appendChild(hoverLayer);
      var adjMap = {};
      rowsAdj.forEach(function (p) { adjMap[p[0]] = p[1]; });
      var outMap = {};
      outliers.forEach(function (o) {
        if (!outMap[o.ts_ms]) outMap[o.ts_ms] = [];
        outMap[o.ts_ms].push(o);
      });
      geom = {
        mLeft: mLeft, plotW: plotW, mTop: mTop, bawah: plotBawah, t0: t0, t1: t1,
        xOf: xOf, yTmat: yTmat, ySoil: ySoil, rows: rows, adjMap: adjMap, outMap: outMap, hoverLayer: hoverLayer
      };
    }
    return { W: W, H: H };
  }

  function renderDetail() {
    var detail = state.detail;
    if (!detail || !detail.ringkasan) return;
    var rk = detail.ringkasan;
    var kej = detail.kejadian || [];
    var diu = rk.diurnal || {};
    var peer = rk.peer || {};
    var koreksiAktif = Boolean(diu.koreksi_aktif && detail.rows_adj && detail.rows_adj.length);

    if (!koreksiAktif) state.showDiurnal = false;
    if (elLegDiurnal) elLegDiurnal.hidden = !koreksiAktif;
    if (elToggleDiurnalWrap) elToggleDiurnalWrap.hidden = !koreksiAktif;
    if (elToggleDiurnal) elToggleDiurnal.checked = Boolean(state.showDiurnal);

    if (elDetailNama) elDetailNama.textContent = rk.name;
    if (elDetailBadge) {
      elDetailBadge.className = 'tag ' + (rk.status_respons_kelas || rk.status_kelas || 'resp-muted');
      elDetailBadge.textContent = rk.status_respons || rk.status || '-';
    }
    if (elDetailHealthBadge) {
      elDetailHealthBadge.className = 'tag ' + (rk.kesehatan_kelas || 'resp-muted');
      elDetailHealthBadge.textContent = 'Sensor: ' + (rk.kesehatan_sensor || '-');
    }
    if (elDetailMeta) {
      var metaParts = [rk.pt, rk.region];
      if (rk.estate) metaParts.push(rk.estate);
      if (rk.uplink) metaParts.push(rk.uplink);
      metaParts.push('Zona terakhir: ' + rk.zona_label);
      elDetailMeta.textContent = metaParts.join(' · ');
    }
    if (elDeviceSelect) elDeviceSelect.value = rk.imei;
    if (elDetailLink) elDetailLink.setAttribute('href', '/stasiun/' + encodeURIComponent(rk.imei));
    if (elDetailKesimpulan) elDetailKesimpulan.textContent = rk.kesimpulan || '';
    if (elDetailCatatan) {
      var ekstra = (rk.catatan_sensor || []).filter(function (c) { return (rk.kesimpulan || '').indexOf(c) === -1; });
      elDetailCatatan.innerHTML = ekstra.length
        ? ekstra.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('')
        : '';
      elDetailCatatan.hidden = !ekstra.length;
    }
    renderSensorCards(rk);
    if (elGrafikRentang) elGrafikRentang.textContent = (state.data && state.data.rentang_label) || '';

    if (elDkpiHujan) elDkpiHujan.textContent = num1(rk.total_hujan_mm) + ' mm';
    if (elDkpiHujanSub) {
      elDkpiHujanSub.textContent = rk.jumlah_kejadian + ' episode' +
        (peer.jumlah ? (' · ' + peer.sumber + ' med ' + num1(peer.median_hujan_mm) + ' mm') : '');
    }
    if (elDkpiTmat) {
      elDkpiTmat.textContent = typeof rk.median_delta_tmat_bersih_cm === 'number'
        ? (num1(rk.median_delta_tmat_bersih_cm) + ' cm')
        : '-';
    }
    if (elDkpiTmatSub) {
      var tSub = [];
      if (typeof rk.rasio_tmat_per_10mm === 'number') tSub.push('rasio ' + num1(rk.rasio_tmat_per_10mm) + ' cm/10 mm');
      if (typeof rk.median_lag_tmat_jam === 'number') tSub.push('jeda ' + num0(rk.median_lag_tmat_jam) + ' jam');
      elDkpiTmatSub.textContent = tSub.length ? tSub.join(' · ') : 'tanpa episode hujan bermakna';
    }
    if (elDkpiSoil) {
      elDkpiSoil.textContent = typeof rk.median_delta_soil_pct === 'number'
        ? (num1(rk.median_delta_soil_pct) + '%')
        : '-';
    }
    if (elDkpiSoilSub) elDkpiSoilSub.textContent = 'jenuh di atas 90%: ' + num1(rk.persen_jenuh_soil || 0) + '% jam';
    if (elDkpiCorr) elDkpiCorr.textContent = typeof rk.r_hujan_tmat === 'number' ? num2(rk.r_hujan_tmat) : '-';
    if (elDkpiCorrSub) {
      var cSub = typeof rk.r_tmat_soil === 'number'
        ? ('TMAT-tanah: ' + num2(rk.r_tmat_soil))
        : 'pasangan data belum cukup';
      if (typeof diu.r_suhu === 'number') cSub += ' · suhu: ' + num2(diu.r_suhu);
      elDkpiCorrSub.textContent = cSub;
    }

    drawChart(elSvg, false);

    if (elCntKejadian) elCntKejadian.textContent = String(kej.length);
    if (elTbodyKejadian) {
      if (!kej.length) {
        elTbodyKejadian.innerHTML = '<tr><td colspan="10" class="kosong-panel">Belum ada kejadian hujan minimal ' + num1(epMinMm()) + ' mm pada rentang ini.</td></tr>';
      } else {
        elTbodyKejadian.innerHTML = kej.map(function (k) {
          var dB = k.delta_tmat_bersih_cm;
          var dA = k.delta_tmat_cm;
          var dCell = (typeof dB === 'number')
            ? (num1(dB) + ((typeof dA === 'number' && Math.abs(dA - dB) >= 0.2) ? ('<span class="sub-val">aktual ' + num1(dA) + '</span>') : ''))
            : (typeof dA === 'number' ? num1(dA) : '-');
          return (
            '<tr>' +
            '<th scope="row">' + esc(k.mulai_label) + '<span class="sub-val">' + k.durasi_jam + ' jam hujan</span></th>' +
            '<td class="v">' + num1(k.total_hujan_mm) + '</td>' +
            '<td class="v">' + num1(k.puncak_hujan_mm) + '</td>' +
            '<td class="v">' + (typeof k.tmat_awal_cm === 'number' ? num1(k.tmat_awal_cm) : '-') + ' &rarr; ' + (typeof k.tmat_puncak_cm === 'number' ? num1(k.tmat_puncak_cm) : '-') + '</td>' +
            '<td class="v">' + dCell + '</td>' +
            '<td class="v">' + (typeof k.rasio_tmat_per_10mm === 'number' ? num1(k.rasio_tmat_per_10mm) : '-') + '</td>' +
            '<td class="v">' + (typeof k.lag_tmat_jam === 'number' ? (k.lag_tmat_jam + ' jam') : '-') + '</td>' +
            '<td class="v">' + (typeof k.soil_awal_pct === 'number' ? (num1(k.soil_awal_pct) + '%') : '-') + ' &rarr; ' + (typeof k.soil_puncak_pct === 'number' ? (num1(k.soil_puncak_pct) + '%') : '-') + '</td>' +
            '<td class="v">' + (typeof k.delta_soil_pct === 'number' ? (num1(k.delta_soil_pct) + '%') : '-') + '</td>' +
            '<td><span class="tag ' + esc(k.status_kelas) + '">' + esc(k.status) + '</span></td>' +
            '</tr>'
          );
        }).join('');
      }
    }
    syncLinksAndUrl();
  }

  // Interaksi hover grafik
  function clearHover() {
    if (geom && geom.hoverLayer) {
      while (geom.hoverLayer.firstChild) geom.hoverLayer.removeChild(geom.hoverLayer.firstChild);
    }
    if (elTip) elTip.hidden = true;
  }

  function showHover(clientX) {
    if (!geom || !geom.rows.length || !elSvg) return;
    var box = elSvg.getBoundingClientRect();
    var px = clientX - box.left;
    if (px < geom.mLeft || px > geom.mLeft + geom.plotW) {
      clearHover();
      return;
    }
    var targetT = geom.t0 + ((px - geom.mLeft) / geom.plotW) * (geom.t1 - geom.t0);
    var best = geom.rows[0];
    var bestDist = Math.abs(best[0] - targetT);
    for (var i = 1; i < geom.rows.length; i += 1) {
      var d = Math.abs(geom.rows[i][0] - targetT);
      if (d < bestDist) { best = geom.rows[i]; bestDist = d; }
    }
    var x = geom.xOf(best[0]);
    while (geom.hoverLayer.firstChild) geom.hoverLayer.removeChild(geom.hoverLayer.firstChild);
    geom.hoverLayer.appendChild(svgEl('line', {
      x1: x.toFixed(1), x2: x.toFixed(1), y1: geom.mTop, y2: geom.bawah,
      stroke: token('--muted', '#5A6B70'), 'stroke-width': 1, 'stroke-dasharray': '3 3'
    }));
    if (typeof best[1] === 'number') {
      geom.hoverLayer.appendChild(svgEl('circle', {
        cx: x.toFixed(1), cy: geom.yTmat(best[1]).toFixed(1), r: 3.5,
        fill: token('--seri-tmat', '#090B0C'), stroke: token('--bg-card', '#FFFFFF'), 'stroke-width': 1.5
      }));
    }
    if (typeof best[3] === 'number') {
      geom.hoverLayer.appendChild(svgEl('circle', {
        cx: x.toFixed(1), cy: geom.ySoil(best[3]).toFixed(1), r: 3.5,
        fill: token('--seri-tanah', '#B85D00'), stroke: token('--bg-card', '#FFFFFF'), 'stroke-width': 1.5
      }));
    }
    if (elTip) {
      var lines = [
        '<b>' + esc(fmtJam.format(new Date(best[0])).replace(':', '.')) + ' WIB</b>',
        'TMAT bersih: ' + (typeof best[1] === 'number' ? (num1(best[1]) + ' cm') : '-')
      ];
      if (state.showDiurnal && typeof geom.adjMap[best[0]] === 'number') {
        lines.push('TMAT koreksi diurnal: ' + num1(geom.adjMap[best[0]]) + ' cm');
      }
      lines.push('Kelembapan tanah: ' + (typeof best[3] === 'number' ? (num1(best[3]) + '%') : '-'));
      lines.push('Curah hujan: ' + (typeof best[2] === 'number' ? (num1(best[2]) + ' mm') : '-'));
      var oList = geom.outMap[best[0]];
      if (oList && oList.length) {
        lines.push('<span class="tip-danger">Outlier disaring: ' + esc(oList.map(function (o) { return o.label; }).join(', ')) + '</span>');
      }
      elTip.innerHTML = lines.join('<br>');
      elTip.hidden = false;
      var figBox = elTip.parentElement.getBoundingClientRect();
      var left = box.left + x + 12;
      if (left + elTip.offsetWidth > box.right - 6) left = box.left + x - elTip.offsetWidth - 12;
      if (left < figBox.left + 4) left = figBox.left + 4;
      elTip.style.left = (left - figBox.left) + 'px';
      elTip.style.top = (box.top - figBox.top + 24) + 'px';
    }
  }

  if (elSvg) {
    elSvg.addEventListener('mousemove', function (e) { showHover(e.clientX); });
    elSvg.addEventListener('mouseleave', clearHover);
    elSvg.addEventListener('touchstart', function (e) {
      if (e.touches && e.touches[0]) showHover(e.touches[0].clientX);
    }, { passive: true });
    elSvg.addEventListener('touchmove', function (e) {
      if (e.touches && e.touches[0]) showHover(e.touches[0].clientX);
    }, { passive: true });
  }

  function setBusyNode(el, busy) {
    if (!el) return;
    el.classList.toggle('is-busy', busy);
    if (busy) el.setAttribute('aria-busy', 'true');
    else el.removeAttribute('aria-busy');
  }

  function muatRentang(hari, dari, sampai) {
    if (state.rangeAbortCtrl) {
      try { state.rangeAbortCtrl.abort(); } catch (e) { /* abaikan */ }
      state.rangeAbortCtrl = null;
    }
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    state.rangeAbortCtrl = ctrl;
    state.loading = true;
    state.hari = hari;
    state.dari = dari || '';
    state.sampai = sampai || '';
    var apiQs = qs({
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai,
      imei: state.imeiAktif
    });
    if (elSubtitle) elSubtitle.textContent = 'Memuat data analisis...';
    setBusyNode(elTbodyRingkasan ? elTbodyRingkasan.closest('.tabel-laporan-wrap') : null, true);
    setBusyNode(document.getElementById('seksi-ana-detail'), true);
    var opts = { headers: { Accept: 'application/json' } };
    if (ctrl) opts.signal = ctrl.signal;
    fetch('/api/analisis.json' + apiQs, opts)
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (json) {
        if (state.rangeAbortCtrl === ctrl) state.rangeAbortCtrl = null;
        state.data = json;
        state.imeiAktif = json.imei_aktif || '';
        state.detail = json.detail_aktif || null;
        state.loading = false;
        setBusyNode(elTbodyRingkasan ? elTbodyRingkasan.closest('.tabel-laporan-wrap') : null, false);
        setBusyNode(document.getElementById('seksi-ana-detail'), false);
        rebuildPtOptions();
        rebuildDeviceSelect();
        renderRingkasan();
        renderDetail();
      })
      .catch(function (err) {
        if (err && err.name === 'AbortError') return;
        if (state.rangeAbortCtrl === ctrl) state.rangeAbortCtrl = null;
        state.loading = false;
        setBusyNode(elTbodyRingkasan ? elTbodyRingkasan.closest('.tabel-laporan-wrap') : null, false);
        setBusyNode(document.getElementById('seksi-ana-detail'), false);
        renderRingkasan();
        if (window.TMATGambar) window.TMATGambar.tampilToast('Gagal memuat rentang analisis. Coba lagi.');
      });
  }

  function muatDetail(imei) {
    if (!imei) return;
    if (state.detailAbortCtrl) {
      try { state.detailAbortCtrl.abort(); } catch (e) { /* abaikan */ }
      state.detailAbortCtrl = null;
    }
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    state.detailAbortCtrl = ctrl;
    state.loadingDetail = true;
    state.imeiAktif = imei;
    var apiQs = qs({
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai
    });
    var sec = document.getElementById('seksi-ana-detail');
    setBusyNode(sec, true);
    var opts = { headers: { Accept: 'application/json' } };
    if (ctrl) opts.signal = ctrl.signal;
    fetch('/api/analisis/' + encodeURIComponent(imei) + '.json' + apiQs, opts)
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (json) {
        if (state.detailAbortCtrl === ctrl) state.detailAbortCtrl = null;
        state.detail = json;
        state.loadingDetail = false;
        setBusyNode(sec, false);
        renderRingkasan();
        renderDetail();
        if (sec && sec.scrollIntoView) sec.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      })
      .catch(function (err) {
        if (err && err.name === 'AbortError') return;
        if (state.detailAbortCtrl === ctrl) state.detailAbortCtrl = null;
        state.loadingDetail = false;
        setBusyNode(sec, false);
        if (window.TMATGambar) window.TMATGambar.tampilToast('Gagal memuat detail alat.');
      });
  }

  // Event listeners
  document.querySelectorAll('[data-ana-hari]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      muatRentang(Number(btn.dataset.anaHari) || 14, '', '');
    });
  });
  if (elFormRentang) {
    elFormRentang.addEventListener('submit', function (e) {
      e.preventDefault();
      muatRentang(state.hari, elDari ? elDari.value : '', elSampai ? elSampai.value : '');
    });
  }
  if (elTbodyRingkasan) {
    elTbodyRingkasan.addEventListener('click', function (e) {
      var tr = e.target.closest('tr[data-ana-imei]');
      if (!tr) return;
      muatDetail(tr.dataset.anaImei);
    });
    elTbodyRingkasan.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        var tr = e.target.closest('tr[data-ana-imei]');
        if (!tr) return;
        e.preventDefault();
        muatDetail(tr.dataset.anaImei);
      }
    });
  }
  if (elDeviceSelect) {
    elDeviceSelect.addEventListener('change', function () { muatDetail(elDeviceSelect.value); });
  }
  if (elToggleDiurnal) {
    elToggleDiurnal.addEventListener('change', function () {
      state.showDiurnal = Boolean(elToggleDiurnal.checked);
      drawChart(elSvg, false);
    });
  }
  if (elSearch) {
    var anaSearchTimer = null;
    elSearch.addEventListener('input', function () {
      state.q = elSearch.value;
      clearTimeout(anaSearchTimer);
      anaSearchTimer = setTimeout(renderRingkasan, 80);
    });
  }
  if (elArea) elArea.addEventListener('change', function () { state.area = elArea.value; rebuildPtOptions(); renderRingkasan(); });
  if (elPt) elPt.addEventListener('change', function () { state.pt = elPt.value; renderRingkasan(); });
  if (elHealth) elHealth.addEventListener('change', function () { state.health = elHealth.value; renderRingkasan(); });
  if (elResp) elResp.addEventListener('change', function () { state.resp = elResp.value; renderRingkasan(); });
  if (elSort) elSort.addEventListener('change', function () { state.sort = elSort.value; renderRingkasan(); });
  if (elBtnReset) {
    elBtnReset.addEventListener('click', resetFilters);
  }
  if (elBtnFilterMore && elFilterAdvanced) {
    elBtnFilterMore.addEventListener('click', function () {
      var isOpen = elFilterAdvanced.classList.toggle('is-open');
      elBtnFilterMore.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });
  }
  if (elActiveFilters) {
    elActiveFilters.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-ana-clear]');
      if (!btn) return;
      var k = btn.dataset.anaClear;
      if (k === 'all') { resetFilters(); return; }
      if (k === 'q') state.q = '';
      else if (k === 'area') { state.area = ''; rebuildPtOptions(); }
      else if (k === 'pt') state.pt = '';
      else if (k === 'health') state.health = '';
      else if (k === 'resp') state.resp = '';
      else if (k === 'sort') state.sort = 'prioritas';
      renderRingkasan();
    });
  }

  // Salin gambar mode terang
  if (elBtnSalinRingkasan) {
    elBtnSalinRingkasan.addEventListener('click', function () {
      if (!window.TMATGambar) return;
      var d = state.data || {};
      var rows = getFilteredAlat();
      var spec = {
        judul: 'Ringkasan respons hidrologi dan kesehatan sensor',
        subjudul: (d.rentang_label || '') + ' · ' + rows.length + ' alat' + (state.pt ? (' · PT ' + state.pt) : (state.area ? (' · Area ' + state.area) : '')),
        headers: [
          { label: 'Alat', minW: 130, maxW: 195 },
          { label: 'Respons', minW: 108 },
          { label: 'Kesehatan', minW: 96 },
          { label: 'Kejadian', align: 'right', mono: true, minW: 58 },
          { label: 'Hujan mm', align: 'right', mono: true, minW: 64 },
          { label: 'Med TMAT', align: 'right', mono: true, minW: 66 },
          { label: 'Jeda', align: 'right', mono: true, minW: 52 },
          { label: 'Med tanah', align: 'right', mono: true, minW: 64 },
          { label: 'r Hujan-TMAT', align: 'right', mono: true, minW: 78 },
          { label: 'Temuan utama', minW: 180, maxW: 260 }
        ],
        rows: rows.map(function (r) {
          var sens = r.sensor || {};
          var hSub = 'H:' + ((sens.hujan && sens.hujan.status) || '-') +
            ' T:' + ((sens.tmat && sens.tmat.status) || '-') +
            ' K:' + ((sens.soil && sens.soil.status) || '-');
          return {
            cells: [
              { text: r.name, sub: r.pt + ' · ' + r.region, bold: true },
              { text: r.status_respons || r.status, tone: r.status_respons_kelas || r.status_kelas, pill: true },
              { text: r.kesehatan_sensor || '-', sub: hSub, tone: r.kesehatan_kelas, pill: true },
              String(r.jumlah_kejadian),
              num1(r.total_hujan_mm),
              typeof r.median_delta_tmat_bersih_cm === 'number' ? num1(r.median_delta_tmat_bersih_cm) : '-',
              typeof r.median_lag_tmat_jam === 'number' ? (num0(r.median_lag_tmat_jam) + ' jam') : '-',
              typeof r.median_delta_soil_pct === 'number' ? (num1(r.median_delta_soil_pct) + '%') : '-',
              typeof r.r_hujan_tmat === 'number' ? num2(r.r_hujan_tmat) : '-',
              (r.catatan_sensor && r.catatan_sensor.length) ? r.catatan_sensor[0] : r.kesimpulan
            ]
          };
        })
      };
      var p = window.TMATGambar.renderTabelKeBlob(spec);
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Ringkasan analisis sensor',
        namaFile: 'analisis-sensor-' + (d.sampai || 'tmat') + '.png',
        tombolEl: elBtnSalinRingkasan,
        statusEl: elStatusRingkasan
      });
    });
  }

  if (elBtnSalinKejadian) {
    elBtnSalinKejadian.addEventListener('click', function () {
      if (!window.TMATGambar || !state.detail) return;
      var rk = state.detail.ringkasan;
      var kej = state.detail.kejadian || [];
      var spec = {
        judul: 'Kejadian hujan dan respons: ' + rk.name,
        subjudul: ((state.data && state.data.rentang_label) || '') + ' · PT ' + rk.pt + ' · ' + kej.length + ' kejadian',
        headers: [
          { label: 'Mulai WIB', minW: 112 },
          { label: 'Hujan mm', align: 'right', mono: true, minW: 62 },
          { label: 'Puncak', align: 'right', mono: true, minW: 56 },
          { label: 'TMAT awal-puncak', align: 'right', mono: true, minW: 102 },
          { label: 'Bersih cm', align: 'right', mono: true, minW: 64 },
          { label: 'cm/10 mm', align: 'right', mono: true, minW: 64 },
          { label: 'Jeda', align: 'right', mono: true, minW: 50 },
          { label: 'Tanah awal-puncak', align: 'right', mono: true, minW: 104 },
          { label: 'Naik %', align: 'right', mono: true, minW: 54 },
          { label: 'Penilaian', minW: 106 }
        ],
        rows: kej.map(function (k) {
          return {
            cells: [
              { text: k.mulai_label, sub: k.durasi_jam + ' jam hujan', bold: true },
              num1(k.total_hujan_mm),
              num1(k.puncak_hujan_mm),
              (typeof k.tmat_awal_cm === 'number' ? num1(k.tmat_awal_cm) : '-') + ' ke ' + (typeof k.tmat_puncak_cm === 'number' ? num1(k.tmat_puncak_cm) : '-'),
              typeof k.delta_tmat_bersih_cm === 'number' ? num1(k.delta_tmat_bersih_cm) : '-',
              typeof k.rasio_tmat_per_10mm === 'number' ? num1(k.rasio_tmat_per_10mm) : '-',
              typeof k.lag_tmat_jam === 'number' ? (k.lag_tmat_jam + ' jam') : '-',
              (typeof k.soil_awal_pct === 'number' ? (num1(k.soil_awal_pct) + '%') : '-') + ' ke ' + (typeof k.soil_puncak_pct === 'number' ? (num1(k.soil_puncak_pct) + '%') : '-'),
              typeof k.delta_soil_pct === 'number' ? (num1(k.delta_soil_pct) + '%') : '-',
              { text: k.status, tone: k.status_kelas, pill: true }
            ]
          };
        })
      };
      var p = window.TMATGambar.renderTabelKeBlob(spec);
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Rincian kejadian hujan: ' + rk.name,
        namaFile: 'kejadian-hujan-' + rk.imei + '.png',
        tombolEl: elBtnSalinKejadian,
        statusEl: elStatusKejadian
      });
    });
  }

  function potongTeksKanvas(ctx, teks, maksLebar) {
    var s = String(teks || '');
    if (ctx.measureText(s).width <= maksLebar) return s;
    while (s.length > 1 && ctx.measureText(s + '...').width > maksLebar) {
      s = s.slice(0, -1);
    }
    return s + '...';
  }

  if (elBtnSalinGrafik) {
    elBtnSalinGrafik.addEventListener('click', function () {
      if (!window.TMATGambar || !state.detail) return;
      var rk = state.detail.ringkasan;
      var tempSvg = svgEl('svg', { xmlns: NS });
      var dims = drawChart(tempSvg, true) || { W: EXPORT_PLOT_W, H: EXPORT_PLOT_H };
      var W = dims.W;
      var H = dims.H;
      var scale = 2;
      var stamp = (window.TMATGambar && window.TMATGambar.stempelSekarang) ? window.TMATGambar.stempelSekarang() : '';

      var promise = ((document.fonts && document.fonts.ready) ? document.fonts.ready.catch(function () { return null; }) : Promise.resolve())
        .then(function () {
          return new Promise(function (resolve, reject) {
            var xml = new XMLSerializer().serializeToString(tempSvg);
            var url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' }));
            var img = new Image();
            img.onload = function () {
              var canvas = document.createElement('canvas');
              canvas.width = EXPORT_TOTAL_W * scale;
              canvas.height = EXPORT_TOTAL_H * scale;
              var ctx = canvas.getContext('2d');
              ctx.scale(scale, scale);
              ctx.fillStyle = '#FFFFFF';
              ctx.fillRect(0, 0, EXPORT_TOTAL_W, EXPORT_TOTAL_H);

              var stampW = 0;
              if (stamp) {
                ctx.fillStyle = '#5A6B70';
                ctx.font = '400 11.5px "Mona Sans",system-ui,sans-serif';
                ctx.textAlign = 'right';
                stampW = ctx.measureText(stamp).width + 16;
                ctx.fillText(stamp, EXPORT_TOTAL_W - EXPORT_PAD_X, EXPORT_PAD_TOP + 18);
              }

              ctx.textAlign = 'left';
              ctx.fillStyle = '#090B0C';
              ctx.font = '600 20px "Mona Sans",system-ui,sans-serif';
              ctx.fillText(potongTeksKanvas(ctx, rk.name + ' (' + rk.pt + ')', EXPORT_PLOT_W - stampW), EXPORT_PAD_X, EXPORT_PAD_TOP + 20);
              ctx.fillStyle = '#5A6B70';
              ctx.font = '13px "Mona Sans",system-ui,sans-serif';
              var subTxt = ((state.data && state.data.rentang_label) || '') + ' · ' + (rk.status_respons || rk.status) + ' · Sensor: ' + (rk.kesehatan_sensor || '-');
              ctx.fillText(potongTeksKanvas(ctx, subTxt, EXPORT_PLOT_W), EXPORT_PAD_X, EXPORT_PAD_TOP + 44);

              // Legenda mode terang
              var ly = EXPORT_PAD_TOP + 72;
              var lx = EXPORT_PAD_X;
              ctx.font = '12.5px "Mona Sans",system-ui,sans-serif';
              ctx.strokeStyle = '#090B0C'; ctx.lineWidth = 2; ctx.setLineDash([]);
              ctx.beginPath(); ctx.moveTo(lx, ly - 4); ctx.lineTo(lx + 18, ly - 4); ctx.stroke();
              ctx.fillStyle = '#374347'; ctx.fillText('TMAT bersih (cm)', lx + 24, ly);
              lx += 140;

              if (state.showDiurnal && state.detail.rows_adj && state.detail.rows_adj.length) {
                ctx.strokeStyle = '#6D28D9'; ctx.lineWidth = 1.7; ctx.setLineDash([4, 3]);
                ctx.beginPath(); ctx.moveTo(lx, ly - 4); ctx.lineTo(lx + 18, ly - 4); ctx.stroke();
                ctx.setLineDash([]);
                ctx.fillStyle = '#374347'; ctx.fillText('Koreksi diurnal', lx + 24, ly);
                lx += 128;
              }

              ctx.strokeStyle = '#B85D00'; ctx.lineWidth = 1.6; ctx.setLineDash([5, 3]);
              ctx.beginPath(); ctx.moveTo(lx, ly - 4); ctx.lineTo(lx + 18, ly - 4); ctx.stroke();
              ctx.setLineDash([]);
              ctx.fillStyle = '#374347'; ctx.fillText('Kelembapan tanah (%)', lx + 24, ly);
              lx += 168;

              ctx.fillStyle = '#0084CC'; ctx.fillRect(lx, ly - 9, 12, 10);
              ctx.fillStyle = '#374347'; ctx.fillText('Curah hujan (mm)', lx + 18, ly);
              lx += 136;

              ctx.fillStyle = 'rgba(0,132,204,0.18)'; ctx.fillRect(lx, ly - 9, 14, 10);
              ctx.fillStyle = '#374347'; ctx.fillText('Episode hujan', lx + 20, ly);
              lx += 116;

              ctx.fillStyle = '#E40014';
              ctx.beginPath();
              ctx.moveTo(lx + 5, ly - 9); ctx.lineTo(lx + 10, ly - 4);
              ctx.lineTo(lx + 5, ly + 1); ctx.lineTo(lx, ly - 4);
              ctx.closePath(); ctx.fill();
              ctx.fillStyle = '#374347'; ctx.fillText('Outlier disaring', lx + 16, ly);

              ctx.drawImage(img, EXPORT_PAD_X, EXPORT_PAD_TOP + EXPORT_HEAD_H, W, H);
              ctx.fillStyle = '#5A6B70';
              ctx.font = '400 10.5px "Mona Sans",system-ui,sans-serif';
              ctx.textAlign = 'left';
              ctx.fillText('Arsip TMAT Netra360 · Sumber data: datalab.netra360.id', EXPORT_PAD_X, EXPORT_TOTAL_H - EXPORT_PAD_BOTTOM + 4);
              URL.revokeObjectURL(url);
              canvas.toBlob(function (blob) {
                if (blob) resolve(blob);
                else reject(new Error('Gagal membuat PNG'));
              }, 'image/png');
            };
            img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('Gagal merender grafik')); };
            img.src = url;
          });
        });

      window.TMATGambar.salinAtauPratinjau(promise, {
        judul: 'Grafik perbandingan: ' + rk.name,
        namaFile: 'grafik-analisis-' + rk.imei + '.png',
        tombolEl: elBtnSalinGrafik,
        statusEl: elStatusGrafik
      });
    });
  }

  document.addEventListener('tmat:theme-change', function () {
    drawChart(elSvg, false);
  });
  var anaResizeTimer = null;
  window.addEventListener('resize', function () {
    clearTimeout(anaResizeTimer);
    anaResizeTimer = setTimeout(function () {
      drawChart(elSvg, false);
    }, 150);
  });

  rebuildPtOptions();
  rebuildDeviceSelect();
  renderRingkasan();
  renderDetail();
}());
