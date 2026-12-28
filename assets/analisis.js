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
    resp: params.get('resp') || '',
    sort: params.get('sort') || 'prioritas',
    loading: false,
    loadingDetail: false
  };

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
  var elKpiCuriga = document.getElementById('ana-kpi-curiga');
  var elKpiKering = document.getElementById('ana-kpi-kering');

  var elSearch = document.getElementById('ana-search');
  var elArea = document.getElementById('ana-area');
  var elPt = document.getElementById('ana-pt');
  var elResp = document.getElementById('ana-resp');
  var elSort = document.getElementById('ana-sort');
  var elBtnReset = document.getElementById('ana-btn-reset');
  var elCntAlat = document.getElementById('cnt-ana-alat');
  var elTbodyRingkasan = document.getElementById('tbody-ana-ringkasan');
  var elBtnSalinRingkasan = document.getElementById('btn-salin-ana-ringkasan');
  var elBtnXlsxRingkasan = document.getElementById('btn-xlsx-ana-ringkasan');
  var elStatusRingkasan = document.getElementById('ana-ringkasan-status');

  var elDetailNama = document.getElementById('ana-detail-nama');
  var elDetailBadge = document.getElementById('ana-detail-badge');
  var elDetailMeta = document.getElementById('ana-detail-meta');
  var elDeviceSelect = document.getElementById('ana-device-select');
  var elDetailLink = document.getElementById('ana-detail-link');
  var elDetailKesimpulan = document.getElementById('ana-detail-kesimpulan');
  var elDetailCatatan = document.getElementById('ana-detail-catatan');

  var elDkpiHujan = document.getElementById('ana-dkpi-hujan');
  var elDkpiHujanSub = document.getElementById('ana-dkpi-hujan-sub');
  var elDkpiTmat = document.getElementById('ana-dkpi-tmat');
  var elDkpiTmatSub = document.getElementById('ana-dkpi-tmat-sub');
  var elDkpiSoil = document.getElementById('ana-dkpi-soil');
  var elDkpiSoilSub = document.getElementById('ana-dkpi-soil-sub');
  var elDkpiCorr = document.getElementById('ana-dkpi-corr');
  var elDkpiCorrSub = document.getElementById('ana-dkpi-corr-sub');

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

  function getFilteredAlat() {
    var rows = (state.data && state.data.ringkasan_alat) || [];
    var q = state.q.trim().toLowerCase();
    var out = rows.filter(function (r) {
      if (state.area && r.region !== state.area) return false;
      if (state.pt && r.pt !== state.pt) return false;
      if (state.resp && r.status !== state.resp) return false;
      if (q) {
        var hay = [r.name, r.imei, r.pt, r.region, r.status, r.catatan_teks, r.kesimpulan].join(' ').toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    });
    var rank = { 'Curiga sensor': 0, 'Merespons jelas': 1, 'Respons sebagian': 2, 'Belum ada hujan': 3, 'Data belum cukup': 4 };
    out.sort(function (a, b) {
      if (state.sort === 'prioritas') {
        return (rank[a.status] - rank[b.status]) || (b.total_hujan_mm - a.total_hujan_mm) || a.name.localeCompare(b.name);
      }
      if (state.sort === 'hujan-desc') return (b.total_hujan_mm - a.total_hujan_mm) || a.name.localeCompare(b.name);
      if (state.sort === 'tmat-desc') return ((b.maks_delta_tmat_cm === null ? -999 : b.maks_delta_tmat_cm) - (a.maks_delta_tmat_cm === null ? -999 : a.maks_delta_tmat_cm));
      if (state.sort === 'corr-desc') return (Math.abs(b.r_tmat_soil || 0) - Math.abs(a.r_tmat_soil || 0));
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
        esc(r.name) + ' (' + esc(r.pt) + ' · ' + esc(r.status) + ')</option>';
    }).join('');
  }

  function syncLinksAndUrl() {
    var baseQ = {
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai,
      area: state.area,
      pt: state.pt,
      resp: state.resp,
      q: state.q.trim(),
      sort: state.sort !== 'prioritas' ? state.sort : '',
      imei: state.imeiAktif
    };
    try { window.history.replaceState(null, '', window.location.pathname + qs(baseQ)); } catch (e) { /* abaikan */ }

    var xRingkasan = '/unduh/analisis.xlsx' + qs({
      hari: baseQ.hari, dari: baseQ.dari, sampai: baseQ.sampai,
      area: baseQ.area, pt: baseQ.pt, resp: baseQ.resp, q: baseQ.q, sort: baseQ.sort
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
    var hs = { 'Merespons jelas': 0, 'Respons sebagian': 0, 'Curiga sensor': 0, 'Belum ada hujan': 0, 'Data belum cukup': 0 };
    all.forEach(function (r) {
      if (state.area && r.region !== state.area) return;
      hs[r.status] = (hs[r.status] || 0) + 1;
    });

    if (elSubtitle) {
      elSubtitle.textContent = all.length + ' alat · ' + (d.rentang_label || '') + ' · Jeda respons diukur 0 sampai 24 jam setelah hujan';
    }
    if (elDari && d.dari) elDari.value = d.dari;
    if (elSampai && d.sampai) elSampai.value = d.sampai;
    if (elKpiJelas) elKpiJelas.textContent = String(hs['Merespons jelas'] || 0);
    if (elKpiSebagian) elKpiSebagian.textContent = String(hs['Respons sebagian'] || 0);
    if (elKpiCuriga) elKpiCuriga.textContent = String(hs['Curiga sensor'] || 0);
    if (elKpiKering) elKpiKering.textContent = String((hs['Belum ada hujan'] || 0) + (hs['Data belum cukup'] || 0));

    if (elCntAlat) elCntAlat.textContent = String(rows.length);
    if (elTbodyRingkasan) {
      if (!rows.length) {
        elTbodyRingkasan.innerHTML = '<tr><td colspan="9" class="kosong-panel">Tidak ada alat yang cocok dengan filter ini.</td></tr>';
      } else {
        elTbodyRingkasan.innerHTML = rows.map(function (r) {
          var sel = r.imei === state.imeiAktif;
          return (
            '<tr class="baris-pt-klik' + (sel ? ' is-selected' : '') + '" data-ana-imei="' + esc(r.imei) + '" tabindex="0" aria-selected="' + (sel ? 'true' : 'false') + '">' +
            '<th scope="row">' + esc(r.name) + '<span class="sub-val">' + esc(r.pt) + ' · ' + esc(r.region) + '</span></th>' +
            '<td><span class="tag ' + esc(r.status_kelas) + '">' + esc(r.status) + '</span></td>' +
            '<td class="v">' + r.jumlah_kejadian + '</td>' +
            '<td class="v">' + num1(r.total_hujan_mm) + '</td>' +
            '<td class="v">' + (r.maks_delta_tmat_cm !== null ? num1(r.maks_delta_tmat_cm) : '-') + '</td>' +
            '<td class="v">' + (r.median_lag_tmat_jam !== null ? (num0(r.median_lag_tmat_jam) + ' jam') : '-') + '</td>' +
            '<td class="v">' + (r.maks_delta_soil_pct !== null ? (num1(r.maks_delta_soil_pct) + '%') : '-') + '</td>' +
            '<td class="v">' + (r.r_tmat_soil !== null ? num2(r.r_tmat_soil) : '-') + '</td>' +
            '<td class="kol-teks">' + esc(r.catatan_sensor && r.catatan_sensor.length ? r.catatan_sensor[0] : r.kesimpulan) + '</td>' +
            '</tr>'
          );
        }).join('');
      }
    }

    if (elSearch && elSearch.value !== state.q) elSearch.value = state.q;
    if (elArea) elArea.value = state.area;
    if (elPt) elPt.value = state.pt;
    if (elResp) elResp.value = state.resp;
    if (elSort) elSort.value = state.sort;
    if (elBtnReset) {
      var hasF = Boolean(state.q || state.area || state.pt || state.resp || state.sort !== 'prioritas');
      elBtnReset.disabled = !hasF;
      elBtnReset.setAttribute('aria-disabled', hasF ? 'false' : 'true');
    }
    renderPresetButtons();
    syncLinksAndUrl();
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
    var cSoil = forceLight ? '#B85D00' : token('--seri-tanah', '#B85D00');
    var cRain = forceLight ? '#0084CC' : token('--seri-hujan', '#0084CC');
    var cBand = forceLight ? 'rgba(0,132,204,0.10)' : 'rgba(0,132,204,0.16)';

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

    // Skala TMAT (sumbu kiri penuh dari atas sampai dasar, dengan bantalan anti-overlap hujan)
    var tmatVals = rows.map(function (r) { return r[1]; }).filter(function (v) { return typeof v === 'number'; });
    var rentangTmat = hitungRentangTmat(tmatVals, maxRain > 0);
    var tLo = rentangTmat.lo;
    var tHi = rentangTmat.hi;
    var yTmat = function (v) { return plotBawah - ((Math.max(tLo, Math.min(tHi, v)) - tLo) / (tHi - tLo || 1)) * totalPlotH; };

    // Skala Kelembapan tanah (kanan atas, di atas zona bar hujan)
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

    // Judul sumbu kiri (TMAT penuh) dan kanan (Tanah atas, Hujan bawah)
    targetSvg.appendChild(svgEl('text', {
      x: 11, y: mTop + totalPlotH / 2, 'text-anchor': 'middle', fill: cMuted, 'font-size': 11,
      transform: 'rotate(-90 11 ' + (mTop + totalPlotH / 2) + ')'
    }, 'TMAT (cm)'));
    targetSvg.appendChild(svgEl('text', {
      x: W - 10, y: mTop + soilH / 2, 'text-anchor': 'middle', fill: cSoil, 'font-size': 11,
      transform: 'rotate(-90 ' + (W - 10) + ' ' + (mTop + soilH / 2) + ')'
    }, 'Tanah (%)'));

    // Garis dasar dan label skala hujan di kanan bawah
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

    // Garis Kelembapan tanah & TMAT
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

    if (!forceLight) {
      var hoverLayer = svgEl('g', { class: 'ana-hover-layer' });
      targetSvg.appendChild(hoverLayer);
      geom = {
        mLeft: mLeft, plotW: plotW, mTop: mTop, bawah: plotBawah, t0: t0, t1: t1,
        xOf: xOf, yTmat: yTmat, ySoil: ySoil, rows: rows, hoverLayer: hoverLayer
      };
    }
    return { W: W, H: H };
  }

  function renderDetail() {
    var detail = state.detail;
    if (!detail || !detail.ringkasan) return;
    var rk = detail.ringkasan;
    var kej = detail.kejadian || [];

    if (elDetailNama) elDetailNama.textContent = rk.name;
    if (elDetailBadge) {
      elDetailBadge.className = 'tag ' + (rk.status_kelas || 'resp-muted');
      elDetailBadge.textContent = rk.status;
    }
    if (elDetailMeta) {
      elDetailMeta.textContent = rk.pt + ' · ' + rk.region + (rk.uplink ? (' · ' + rk.uplink) : '') + ' · Zona terakhir: ' + rk.zona_label;
    }
    if (elDeviceSelect) elDeviceSelect.value = rk.imei;
    if (elDetailLink) elDetailLink.setAttribute('href', '/stasiun/' + encodeURIComponent(rk.imei));
    if (elDetailKesimpulan) elDetailKesimpulan.textContent = rk.kesimpulan || '';
    if (elDetailCatatan) {
      var ekstra = (rk.catatan_sensor || []).filter(function (c) { return c !== rk.kesimpulan; });
      elDetailCatatan.innerHTML = ekstra.length
        ? ekstra.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('')
        : '';
      elDetailCatatan.hidden = !ekstra.length;
    }
    if (elGrafikRentang) elGrafikRentang.textContent = (state.data && state.data.rentang_label) || '';

    if (elDkpiHujan) elDkpiHujan.textContent = num1(rk.total_hujan_mm) + ' mm';
    if (elDkpiHujanSub) elDkpiHujanSub.textContent = rk.jumlah_kejadian + ' kejadian hujan';
    if (elDkpiTmat) elDkpiTmat.textContent = rk.maks_delta_tmat_cm !== null ? (num1(rk.maks_delta_tmat_cm) + ' cm') : '-';
    if (elDkpiTmatSub) elDkpiTmatSub.textContent = rk.median_lag_tmat_jam !== null ? ('jeda median ' + num0(rk.median_lag_tmat_jam) + ' jam') : 'tanpa episode hujan';
    if (elDkpiSoil) elDkpiSoil.textContent = rk.maks_delta_soil_pct !== null ? (num1(rk.maks_delta_soil_pct) + '%') : '-';
    if (elDkpiSoilSub) elDkpiSoilSub.textContent = 'jenuh di atas 90%: ' + num1(rk.persen_jenuh_soil) + '% jam';
    if (elDkpiCorr) elDkpiCorr.textContent = rk.r_tmat_soil !== null ? num2(rk.r_tmat_soil) : '-';
    if (elDkpiCorrSub) elDkpiCorrSub.textContent = rk.r_hujan_tmat !== null ? ('hujan ke TMAT: ' + num2(rk.r_hujan_tmat)) : 'pasangan data belum cukup';

    drawChart(elSvg, false);

    if (elCntKejadian) elCntKejadian.textContent = String(kej.length);
    if (elTbodyKejadian) {
      if (!kej.length) {
        elTbodyKejadian.innerHTML = '<tr><td colspan="9" class="kosong-panel">Belum ada kejadian hujan minimal 1 mm pada rentang ini.</td></tr>';
      } else {
        elTbodyKejadian.innerHTML = kej.map(function (k) {
          return (
            '<tr>' +
            '<th scope="row">' + esc(k.mulai_label) + '<span class="sub-val">' + k.durasi_jam + ' jam hujan</span></th>' +
            '<td class="v">' + num1(k.total_hujan_mm) + '</td>' +
            '<td class="v">' + num1(k.puncak_hujan_mm) + '</td>' +
            '<td class="v">' + (k.tmat_awal_cm !== null ? num1(k.tmat_awal_cm) : '-') + ' &rarr; ' + (k.tmat_puncak_cm !== null ? num1(k.tmat_puncak_cm) : '-') + '</td>' +
            '<td class="v">' + (k.delta_tmat_cm !== null ? num1(k.delta_tmat_cm) : '-') + '</td>' +
            '<td class="v">' + (k.lag_tmat_jam !== null ? (k.lag_tmat_jam + ' jam') : '-') + '</td>' +
            '<td class="v">' + (k.soil_awal_pct !== null ? (num1(k.soil_awal_pct) + '%') : '-') + ' &rarr; ' + (k.soil_puncak_pct !== null ? (num1(k.soil_puncak_pct) + '%') : '-') + '</td>' +
            '<td class="v">' + (k.delta_soil_pct !== null ? (num1(k.delta_soil_pct) + '%') : '-') + '</td>' +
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
      elTip.innerHTML = (
        '<b>' + esc(fmtJam.format(new Date(best[0])).replace(':', '.')) + ' WIB</b><br>' +
        'TMAT: ' + (typeof best[1] === 'number' ? (num1(best[1]) + ' cm') : '-') + '<br>' +
        'Kelembapan tanah: ' + (typeof best[3] === 'number' ? (num1(best[3]) + '%') : '-') + '<br>' +
        'Curah hujan: ' + (typeof best[2] === 'number' ? (num1(best[2]) + ' mm') : '-')
      );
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

  function muatRentang(hari, dari, sampai) {
    if (state.loading) return;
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
    fetch('/api/analisis.json' + apiQs, { headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (json) {
        state.data = json;
        state.imeiAktif = json.imei_aktif || '';
        state.detail = json.detail_aktif || null;
        state.loading = false;
        rebuildPtOptions();
        rebuildDeviceSelect();
        renderRingkasan();
        renderDetail();
      })
      .catch(function () {
        state.loading = false;
        renderRingkasan();
        if (window.TMATGambar) window.TMATGambar.tampilToast('Gagal memuat rentang analisis. Coba lagi.');
      });
  }

  function muatDetail(imei) {
    if (!imei || state.loadingDetail) return;
    state.loadingDetail = true;
    state.imeiAktif = imei;
    var apiQs = qs({
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai
    });
    fetch('/api/analisis/' + encodeURIComponent(imei) + '.json' + apiQs, { headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (json) {
        state.detail = json;
        state.loadingDetail = false;
        renderRingkasan();
        renderDetail();
        var sec = document.getElementById('seksi-ana-detail');
        if (sec && sec.scrollIntoView) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
      })
      .catch(function () {
        state.loadingDetail = false;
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
  if (elSearch) elSearch.addEventListener('input', function () { state.q = elSearch.value; renderRingkasan(); });
  if (elArea) elArea.addEventListener('change', function () { state.area = elArea.value; rebuildPtOptions(); renderRingkasan(); });
  if (elPt) elPt.addEventListener('change', function () { state.pt = elPt.value; renderRingkasan(); });
  if (elResp) elResp.addEventListener('change', function () { state.resp = elResp.value; renderRingkasan(); });
  if (elSort) elSort.addEventListener('change', function () { state.sort = elSort.value; renderRingkasan(); });
  if (elBtnReset) {
    elBtnReset.addEventListener('click', function () {
      state.q = ''; state.area = ''; state.pt = ''; state.resp = ''; state.sort = 'prioritas';
      rebuildPtOptions();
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
        judul: 'Ringkasan respons hujan, TMAT, dan kelembapan tanah',
        subjudul: (d.rentang_label || '') + ' · ' + rows.length + ' alat' + (state.pt ? (' · PT ' + state.pt) : (state.area ? (' · Area ' + state.area) : '')),
        headers: [
          { label: 'Alat', minW: 135, maxW: 210 },
          { label: 'Status', minW: 112 },
          { label: 'Kejadian', align: 'right', mono: true, minW: 60 },
          { label: 'Hujan mm', align: 'right', mono: true, minW: 66 },
          { label: 'Naik TMAT', align: 'right', mono: true, minW: 68 },
          { label: 'Jeda', align: 'right', mono: true, minW: 56 },
          { label: 'Naik tanah', align: 'right', mono: true, minW: 68 },
          { label: 'r TMAT-Tanah', align: 'right', mono: true, minW: 78 },
          { label: 'Temuan utama', minW: 185, maxW: 280 }
        ],
        rows: rows.map(function (r) {
          return {
            cells: [
              { text: r.name, sub: r.pt + ' · ' + r.region, bold: true },
              { text: r.status, tone: r.status_kelas, pill: true },
              String(r.jumlah_kejadian),
              num1(r.total_hujan_mm),
              r.maks_delta_tmat_cm !== null ? num1(r.maks_delta_tmat_cm) : '-',
              r.median_lag_tmat_jam !== null ? (num0(r.median_lag_tmat_jam) + ' jam') : '-',
              r.maks_delta_soil_pct !== null ? (num1(r.maks_delta_soil_pct) + '%') : '-',
              r.r_tmat_soil !== null ? num2(r.r_tmat_soil) : '-',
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
          { label: 'Mulai WIB', minW: 118 },
          { label: 'Hujan mm', align: 'right', mono: true, minW: 66 },
          { label: 'Puncak mm', align: 'right', mono: true, minW: 68 },
          { label: 'TMAT awal-puncak', align: 'right', mono: true, minW: 108 },
          { label: 'Naik cm', align: 'right', mono: true, minW: 60 },
          { label: 'Jeda', align: 'right', mono: true, minW: 54 },
          { label: 'Tanah awal-puncak', align: 'right', mono: true, minW: 112 },
          { label: 'Naik %', align: 'right', mono: true, minW: 58 },
          { label: 'Penilaian', minW: 110 }
        ],
        rows: kej.map(function (k) {
          return {
            cells: [
              { text: k.mulai_label, sub: k.durasi_jam + ' jam hujan', bold: true },
              num1(k.total_hujan_mm),
              num1(k.puncak_hujan_mm),
              (k.tmat_awal_cm !== null ? num1(k.tmat_awal_cm) : '-') + ' ke ' + (k.tmat_puncak_cm !== null ? num1(k.tmat_puncak_cm) : '-'),
              k.delta_tmat_cm !== null ? num1(k.delta_tmat_cm) : '-',
              k.lag_tmat_jam !== null ? (k.lag_tmat_jam + ' jam') : '-',
              (k.soil_awal_pct !== null ? (num1(k.soil_awal_pct) + '%') : '-') + ' ke ' + (k.soil_puncak_pct !== null ? (num1(k.soil_puncak_pct) + '%') : '-'),
              k.delta_soil_pct !== null ? (num1(k.delta_soil_pct) + '%') : '-',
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
              ctx.fillText(potongTeksKanvas(ctx, ((state.data && state.data.rentang_label) || '') + ' · ' + rk.status, EXPORT_PLOT_W), EXPORT_PAD_X, EXPORT_PAD_TOP + 44);

              // Legenda mode terang
              var ly = EXPORT_PAD_TOP + 72;
              var lx = EXPORT_PAD_X;
              ctx.font = '12.5px "Mona Sans",system-ui,sans-serif';
              ctx.strokeStyle = '#090B0C'; ctx.lineWidth = 2; ctx.setLineDash([]);
              ctx.beginPath(); ctx.moveTo(lx, ly - 4); ctx.lineTo(lx + 18, ly - 4); ctx.stroke();
              ctx.fillStyle = '#374347'; ctx.fillText('TMAT (cm)', lx + 24, ly);

              ctx.strokeStyle = '#B85D00'; ctx.lineWidth = 1.6; ctx.setLineDash([5, 3]);
              ctx.beginPath(); ctx.moveTo(lx + 112, ly - 4); ctx.lineTo(lx + 130, ly - 4); ctx.stroke();
              ctx.setLineDash([]);
              ctx.fillText('Kelembapan tanah (%)', lx + 136, ly);

              ctx.fillStyle = '#0084CC'; ctx.fillRect(lx + 294, ly - 9, 12, 10);
              ctx.fillStyle = '#374347'; ctx.fillText('Curah hujan (mm)', lx + 312, ly);

              ctx.fillStyle = 'rgba(0,132,204,0.18)'; ctx.fillRect(lx + 444, ly - 9, 14, 10);
              ctx.fillStyle = '#374347'; ctx.fillText('Episode hujan', lx + 464, ly);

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
  window.addEventListener('resize', function () {
    drawChart(elSvg, false);
  });

  rebuildPtOptions();
  rebuildDeviceSelect();
  renderRingkasan();
  renderDetail();
}());
