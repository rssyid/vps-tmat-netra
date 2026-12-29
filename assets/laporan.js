/* Interaksi halaman Laporan ketersediaan data dan masalah (/laporan) */
(function () {
  'use strict';

  var dataEl = document.getElementById('data-laporan');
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
    hari: Number(params.get('hari')) || rawData.hari || 7,
    dari: params.get('dari') || '',
    sampai: params.get('sampai') || '',
    q: params.get('q') || '',
    area: params.get('area') || '',
    pt: params.get('pt') || '',
    status: params.get('status') || '',
    avail: params.get('avail') || '',
    masalah: params.get('masalah') === '1',
    sort: params.get('sort') || 'ketersediaan-asc',
    loading: false,
    rangeAbortCtrl: null
  };

  function scrollBehavior() {
    try {
      return (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) ? 'auto' : 'smooth';
    } catch (e) {
      return 'smooth';
    }
  }

  var fmt1 = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  var fmt0 = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 0 });

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function num1(v) {
    return typeof v === 'number' && isFinite(v) ? fmt1.format(v) : '-';
  }

  function num0(v) {
    return typeof v === 'number' && isFinite(v) ? fmt0.format(v) : '-';
  }

  function pctRingkas(v) {
    if (typeof v !== 'number' || !isFinite(v)) return '-';
    var r = Math.round(v * 10) / 10;
    if (Math.abs(r - Math.round(r)) < 1e-9) return String(Math.round(r)) + '%';
    return fmt1.format(r) + '%';
  }

  function formatTglDmy(isoUtc, fallbackSampai) {
    if (isoUtc) {
      try {
        var dt = new Date(isoUtc);
        if (!isNaN(dt.getTime())) {
          var parts = new Intl.DateTimeFormat('en-GB', {
            timeZone: 'Asia/Jakarta',
            day: '2-digit',
            month: '2-digit',
            year: 'numeric'
          }).formatToParts(dt);
          var map = {};
          parts.forEach(function (p) { map[p.type] = p.value; });
          if (map.day && map.month && map.year) return map.day + '/' + map.month + '/' + map.year;
        }
      } catch (e) { /* abaikan */ }
    }
    if (fallbackSampai && /^\d{4}-\d{2}-\d{2}$/.test(fallbackSampai)) {
      var seg = fallbackSampai.split('-');
      return seg[2] + '/' + seg[1] + '/' + seg[0];
    }
    return fallbackSampai || '-';
  }

  function formatJamWibSekarang() {
    var now = new Date();
    try {
      var parts = new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Asia/Jakarta',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23'
      }).formatToParts(now);
      var map = {};
      parts.forEach(function (p) { map[p.type] = p.value; });
      if (map.hour && map.minute) return map.hour + ':' + map.minute + ' WIB';
    } catch (e) { /* gunakan fallback UTC+7 */ }
    var wib = new Date(now.getTime() + 7 * 3600000);
    var hh = String(wib.getUTCHours()).padStart(2, '0');
    var mm = String(wib.getUTCMinutes()).padStart(2, '0');
    return hh + ':' + mm + ' WIB';
  }

  function formatPembaruanDenganJam(lastUpdEyd) {
    var tgl = lastUpdEyd || '-';
    return tgl + ' ' + formatJamWibSekarang();
  }

  function bermasalahHtml(perluDicek, rincian) {
    var n = Number(perluDicek) || 0;
    if (n <= 0) return '<span class="nilai-aman">0 alat</span>';
    var sub = rincian ? ('<span class="bermasalah-sub">(' + esc(rincian) + ')</span>') : '';
    return '<span class="masalah-aktif">' + n + ' alat' + sub + '</span>';
  }

  function qs(obj) {
    var p = new URLSearchParams();
    Object.keys(obj).forEach(function (k) {
      var val = obj[k];
      if (val !== '' && val !== null && val !== undefined && val !== false) {
        p.set(k, String(val));
      }
    });
    var s = p.toString();
    return s ? ('?' + s) : '';
  }

  var elSubtitle = document.getElementById('lap-subtitle');
  var elLastUpdate = document.getElementById('lap-last-update');
  var elCatatanAmbang = document.getElementById('lap-catatan-ambang');
  var elBtnLengkap = document.getElementById('btn-lap-xlsx-lengkap');
  var elBtnSalinSlide = document.getElementById('btn-salin-lap-slide');
  var elBtnXlsxPt = document.getElementById('btn-xlsx-lap-pt');
  var elBtnXlsxAlat = document.getElementById('btn-xlsx-lap-alat');
  var elBtnSalinPt = document.getElementById('btn-salin-lap-pt');
  var elBtnSalinMasalah = document.getElementById('btn-salin-lap-masalah');
  var elBtnSalinAlat = document.getElementById('btn-salin-lap-alat');
  var elStatusPt = document.getElementById('lap-pt-status');
  var elStatusMasalah = document.getElementById('lap-masalah-status');
  var elStatusAlat = document.getElementById('lap-alat-status');

  var elCntMasalah = document.getElementById('cnt-lap-masalah');
  var elMasalahChips = document.getElementById('lap-masalah-chips');
  var elMasalahLegend = document.getElementById('lap-masalah-legend');
  var elMasalahChart = document.getElementById('lap-masalah-chart');

  var elThKering = document.getElementById('th-lap-kering');
  var elThHujan = document.getElementById('th-lap-hujan');
  var elThAvail = document.getElementById('th-lap-avail');
  var elThAlatHujan = document.getElementById('th-lap-alat-hujan');

  var elTbodyPt = document.getElementById('tbody-lap-pt');
  var elTfootPt = document.getElementById('tfoot-lap-pt');
  var elTbodyAlat = document.getElementById('tbody-lap-alat');
  var elCntAlat = document.getElementById('cnt-lap-alat');
  var elFilterHint = document.getElementById('lap-filter-hint');

  var elKpiAvail = document.getElementById('lap-kpi-avail');
  var elKpiAvailSub = document.getElementById('lap-kpi-avail-sub');
  var elKpiAktif = document.getElementById('lap-kpi-aktif');
  var elKpiPerlu = document.getElementById('lap-kpi-perlu');
  var elKpiRendah = document.getElementById('lap-kpi-rendah');

  var elFormRentang = document.getElementById('form-lap-rentang');
  var elDari = document.getElementById('lap-dari');
  var elSampai = document.getElementById('lap-sampai');
  var elSearch = document.getElementById('lap-search');
  var elArea = document.getElementById('lap-area');
  var elPt = document.getElementById('lap-pt');
  var elStatus = document.getElementById('lap-status');
  var elAvail = document.getElementById('lap-avail');
  var elSort = document.getElementById('lap-sort');
  var elBtnMasalah = document.getElementById('lap-btn-masalah');
  var elBtnReset = document.getElementById('lap-btn-reset');
  var elActiveFilters = document.getElementById('lap-active-filters');
  var elBtnFilterMore = document.getElementById('lap-btn-filter-more');
  var elFilterAdvanced = document.getElementById('filter-advanced-lap');
  var elFilterMoreCnt = document.getElementById('lap-filter-more-cnt');

  var BULAN_ID = [
    '', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
  ];

  function formatTglEyd(isoUtc, fallbackSampai) {
    if (isoUtc) {
      try {
        var dt = new Date(isoUtc);
        if (!isNaN(dt.getTime())) {
          var parts = new Intl.DateTimeFormat('en-GB', {
            timeZone: 'Asia/Jakarta',
            day: 'numeric',
            month: 'numeric',
            year: 'numeric'
          }).formatToParts(dt);
          var m = {};
          parts.forEach(function (p) { m[p.type] = p.value; });
          if (m.day && m.month && m.year) {
            return Number(m.day) + ' ' + BULAN_ID[Number(m.month)] + ' ' + m.year;
          }
        }
      } catch (e) { /* abaikan */ }
    }
    if (fallbackSampai && /^\d{4}-\d{2}-\d{2}$/.test(fallbackSampai)) {
      var seg = fallbackSampai.split('-');
      return Number(seg[2]) + ' ' + BULAN_ID[Number(seg[1])] + ' ' + seg[0];
    }
    return fallbackSampai || '-';
  }

  function availLevel(pct) {
    if (pct >= 90) return 'baik';
    if (pct >= 70) return 'perhatian';
    return 'rendah';
  }

  function getFilteredPt() {
    var rows = (state.data && state.data.ringkasan_pt) || [];
    return rows.filter(function (r) {
      if (state.area && r.region !== state.area) return false;
      return true;
    });
  }

  function getFilteredBermasalah() {
    var rows = (state.data && state.data.alat_bermasalah) || [];
    return rows.filter(function (x) {
      if (state.area && x.region !== state.area) return false;
      return true;
    });
  }

  function getFilteredAlat() {
    var rows = (state.data && state.data.detail_alat) || [];
    var q = state.q.trim().toLowerCase();
    var out = rows.filter(function (d) {
      if (state.area && d.region !== state.area) return false;
      if (state.pt && d.pt !== state.pt) return false;
      if (state.status && d.status !== state.status) return false;
      if (state.masalah && !d.perlu_dicek) return false;
      if (state.avail && availLevel(d.ketersediaan_pct) !== state.avail) return false;
      if (q) {
        var hay = [d.name, d.imei, d.pt, d.region, d.uplink, d.masalah_teks, d.perhatian_teks].join(' ').toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    });
    var statusRank = { 'Tidak ada data': 0, 'Tidak kirim': 1, 'Terlambat': 2, 'Aktif': 3 };
    out.sort(function (a, b) {
      if (state.sort === 'ketersediaan-asc') return (a.ketersediaan_pct - b.ketersediaan_pct) || a.name.localeCompare(b.name);
      if (state.sort === 'ketersediaan-desc') return (b.ketersediaan_pct - a.ketersediaan_pct) || a.name.localeCompare(b.name);
      if (state.sort === 'nama') return a.name.localeCompare(b.name);
      if (state.sort === 'pt') return (a.pt || '').localeCompare(b.pt || '') || a.name.localeCompare(b.name);
      if (state.sort === 'status') {
        var ra = statusRank[a.status] !== undefined ? statusRank[a.status] : 9;
        var rb = statusRank[b.status] !== undefined ? statusRank[b.status] : 9;
        return (ra - rb) || (a.ketersediaan_pct - b.ketersediaan_pct) || a.name.localeCompare(b.name);
      }
      if (state.sort === 'update-asc') {
        return String(a.update_terakhir_iso || '').localeCompare(String(b.update_terakhir_iso || ''));
      }
      return 0;
    });
    return out;
  }

  function rebuildPtOptions() {
    if (!elPt) return;
    var rows = (state.data && state.data.detail_alat) || [];
    var pts = [];
    var seen = {};
    rows.forEach(function (d) {
      if (state.area && d.region !== state.area) return;
      if (d.pt && !seen[d.pt]) {
        seen[d.pt] = true;
        pts.push(d.pt);
      }
    });
    pts.sort();
    if (state.pt && !seen[state.pt]) state.pt = '';
    elPt.innerHTML = '<option value="">Semua PT</option>' + pts.map(function (p) {
      return '<option value="' + esc(p) + '"' + (p === state.pt ? ' selected' : '') + '>' + esc(p) + '</option>';
    }).join('');
  }

  function computeGroupTotals(ptRows) {
    var tot = {
      total: 0, aktif: 0, terlambat: 0, tidak_kirim: 0, tidak_ada_data: 0,
      baterai_lemah: 0, perlu_dicek: 0, baterai_waspada: 0, sinyal_lemah: 0,
      blok_kering: 0,
      tmat_sum: 0, tmat_valid_count: 0,
      hujan_sum: 0, hujan_valid_count: 0,
      kelembapan_sum: 0, kelembapan_valid_count: 0,
      jam_tmat_total: 0, jam_target_total: 0, last_iso: '', last_ringkas: 'Belum ada'
    };
    ptRows.forEach(function (r) {
      tot.total += Number(r.total) || 0;
      tot.aktif += Number(r.aktif) || 0;
      tot.terlambat += Number(r.terlambat) || 0;
      tot.tidak_kirim += Number(r.tidak_kirim) || 0;
      tot.tidak_ada_data += Number(r.tidak_ada_data) || 0;
      tot.baterai_lemah += Number(r.baterai_lemah) || 0;
      tot.perlu_dicek += Number(r.perlu_dicek) || 0;
      tot.baterai_waspada += Number(r.baterai_waspada) || 0;
      tot.sinyal_lemah += Number(r.sinyal_lemah) || 0;
      tot.blok_kering += Number(r.blok_kering) || 0;
      var tCnt = Number(r.tmat_valid_count) || 0;
      if (tCnt > 0) {
        tot.tmat_sum += Number(r.tmat_sum) || 0;
        tot.tmat_valid_count += tCnt;
      }
      var hCnt = Number(r.hujan_valid_count) || 0;
      if (hCnt > 0) {
        tot.hujan_sum += Number(r.hujan_sum) || 0;
        tot.hujan_valid_count += hCnt;
      }
      var sCnt = Number(r.kelembapan_valid_count) || 0;
      if (sCnt > 0) {
        tot.kelembapan_sum += Number(r.kelembapan_sum) || 0;
        tot.kelembapan_valid_count += sCnt;
      }
      tot.jam_tmat_total += Number(r.jam_tmat_total) || 0;
      tot.jam_target_total += Number(r.jam_target_total) || 0;
      if (r.update_terakhir_iso && r.update_terakhir_iso > tot.last_iso) {
        tot.last_iso = r.update_terakhir_iso;
        tot.last_ringkas = r.update_terakhir_ringkas;
      }
    });
    var pct = tot.jam_target_total > 0 ? Math.round((tot.jam_tmat_total / tot.jam_target_total) * 1000) / 10 : 0;
    var cls = pct >= 90 ? 's-aktif' : (pct >= 70 ? 's-lambat' : 's-tidak');
    var lbl = pct >= 90 ? 'Baik' : (pct >= 70 ? 'Perhatian' : 'Rendah');
    var parts = [];
    if (tot.tidak_kirim) parts.push(tot.tidak_kirim + ' tidak kirim');
    if (tot.terlambat) parts.push(tot.terlambat + ' terlambat');
    if (tot.tidak_ada_data) parts.push(tot.tidak_ada_data + ' tanpa data');
    if (tot.baterai_lemah) parts.push(tot.baterai_lemah + ' baterai lemah');
    var pParts = [];
    if (tot.baterai_waspada) pParts.push(tot.baterai_waspada + ' baterai waspada');
    if (tot.sinyal_lemah) pParts.push(tot.sinyal_lemah + ' sinyal lemah');
    tot.tmat_rata_cm = tot.tmat_valid_count > 0 ? Math.round((tot.tmat_sum / tot.tmat_valid_count) * 10) / 10 : null;
    tot.hujan_rata_mm = tot.hujan_valid_count > 0 ? Math.round((tot.hujan_sum / tot.hujan_valid_count) * 10) / 10 : null;
    tot.kelembapan_rata_pct = tot.kelembapan_valid_count > 0 ? Math.round((tot.kelembapan_sum / tot.kelembapan_valid_count) * 10) / 10 : null;
    tot.ketersediaan_pct = pct;
    tot.ketersediaan_kelas = cls;
    tot.ketersediaan_label = lbl;
    tot.ringkasan_bermasalah_rincian = parts.join(', ');
    tot.ringkasan_masalah = parts.length ? parts.join(', ') : 'Semua alat normal';
    tot.ringkasan_perhatian = pParts.join(', ');
    tot.last_update_tanggal = formatTglDmy(tot.last_iso, (state.data && state.data.sampai) || '');
    tot.last_update_eyd = formatTglEyd(tot.last_iso, (state.data && state.data.sampai) || '');
    return tot;
  }

  function uplinkInfo(it) {
    var lbl = it && it.uplink_label ? String(it.uplink_label) : '';
    var kode = it && it.uplink_kode ? String(it.uplink_kode) : '';
    if (!lbl) {
      var raw = it && it.uplink ? String(it.uplink).trim().toLowerCase() : '';
      if (raw === 'gsm') {
        lbl = 'GSM';
        kode = 'gsm';
      } else if (raw === 'starlink') {
        lbl = 'Starlink';
        kode = 'starlink';
      } else if (raw) {
        lbl = raw.toUpperCase();
        kode = 'lain';
      } else {
        lbl = 'Tidak tercatat';
        kode = 'kosong';
      }
    }
    return { label: lbl, kode: kode || 'kosong' };
  }

  function renderGrafikBermasalah(items, totalAlat, stripMeta) {
    if (elCntMasalah) elCntMasalah.textContent = String(items.length);
    if (elMasalahChips) {
      if (!items.length) {
        elMasalahChips.innerHTML = '';
      } else {
        var counts = { 'tidak-kirim': 0, terlambat: 0, 'tanpa-data': 0, 'baterai-lemah': 0 };
        items.forEach(function (it) {
          if (counts[it.gangguan_kode] !== undefined) counts[it.gangguan_kode] += 1;
        });
        var specs = [
          ['tidak-kirim', 'tidak kirim'],
          ['terlambat', 'terlambat'],
          ['tanpa-data', 'tanpa data'],
          ['baterai-lemah', 'baterai lemah']
        ];
        elMasalahChips.innerHTML = specs.filter(function (sp) {
          return counts[sp[0]] > 0;
        }).map(function (sp) {
          return '<span class="masalah-chip is-' + esc(sp[0]) + '">' + counts[sp[0]] + ' ' + esc(sp[1]) + '</span>';
        }).join('');
      }
    }
    var sm = stripMeta || {};
    var slotsMeta = Array.isArray(sm.slots) ? sm.slots : [];
    if (elMasalahLegend) {
      if (!items.length) {
        elMasalahLegend.innerHTML = '';
      } else {
        var rRingkas = sm.rentang_ringkas ? String(sm.rentang_ringkas) : '';
        elMasalahLegend.innerHTML = (
          '<div class="legend-items">' +
          '<span class="legend-item"><i class="legend-dot is-ok" aria-hidden="true"></i>Lancar (&gt;=90%)</span>' +
          '<span class="legend-item"><i class="legend-dot is-partial" aria-hidden="true"></i>Sebagian</span>' +
          '<span class="legend-item"><i class="legend-dot is-off" aria-hidden="true"></i>Tidak kirim (0%)</span>' +
          '</div>' +
          (rRingkas ? '<span class="legend-range">' + esc(rRingkas) + '</span>' : '')
        );
      }
    }
    if (!elMasalahChart) return;
    if (!items.length) {
      elMasalahChart.innerHTML = (
        '<div class="masalah-kosong">' +
        '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.2 2.4 2.4 4.8-5"/></svg>' +
        '<strong>Semua alat normal</strong>' +
        '<p>Seluruh ' + totalAlat + ' alat aktif mengirim data dan baterai di atas ambang aman.</p>' +
        '</div>'
      );
      return;
    }
    var ketStatus = { ok: 'lancar', partial: 'sebagian', off: 'tidak kirim' };
    elMasalahChart.innerHTML = items.map(function (it) {
      var kode = it.gangguan_kode || 'tidak-kirim';
      var lblG = it.gangguan_label || it.status || 'Bermasalah';
      var up = uplinkInfo(it);
      var metaParts = [];
      if (kode === 'tanpa-data') {
        metaParts.push(esc('Belum ada riwayat kirim'));
      } else {
        metaParts.push(esc('Kirim terakhir: ' + (it.kirim_terakhir_label || '-')));
      }
      if (typeof it.tmat_cm === 'number' && isFinite(it.tmat_cm)) {
        metaParts.push(esc('TMAT ' + num1(it.tmat_cm) + ' cm') + (it.blok_kering ? ' <strong class="nilai-kering">(Kering)</strong>' : ''));
      }
      if (typeof it.batt_soc === 'number' && isFinite(it.batt_soc)) {
        metaParts.push(esc('Baterai ' + num0(it.batt_soc) + '%'));
      }
      var ptReg = [it.pt, it.region].filter(Boolean).join(' · ');

      var stripCells = (Array.isArray(it.strip) && it.strip.length) ? it.strip : [{ s: 'off', j: 0, t: 24 }];
      var nCells = stripCells.length;
      var denseCls = nCells > 14 ? ' is-dense' : '';
      var okCnt = 0;
      var cellsHtml = stripCells.map(function (cell, idx) {
        var cs = (cell && ketStatus[cell.s]) ? cell.s : 'off';
        if (cs === 'ok') okCnt += 1;
        var cj = (cell && cell.j !== undefined) ? cell.j : 0;
        var ct = (cell && cell.t !== undefined) ? cell.t : 24;
        var slbl = (slotsMeta[idx] && slotsMeta[idx].label) ? slotsMeta[idx].label : ('Slot ' + (idx + 1));
        var tip = slbl + ': ' + cj + '/' + ct + ' jam (' + ketStatus[cs] + ')';
        return '<span class="strip-cell is-' + cs + '" title="' + esc(tip) + '"></span>';
      }).join('');
      var ariaStrip = 'Strip status ' + nCells + ' periode: ' + okCnt + ' lancar';

      return (
        '<div class="masalah-bar-item" role="listitem">' +
        '<div class="masalah-bar-head">' +
        '<div class="masalah-nama-wrap">' +
        '<a class="nama-link" href="/stasiun/' + esc(it.imei) + '">' + esc(it.name) + '</a>' +
        '<span class="uplink-pill is-' + esc(up.kode) + '">' + esc(up.label) + '</span>' +
        '<span class="masalah-pt-meta">' + esc(ptReg) + '</span>' +
        '</div>' +
        '<span class="masalah-badge is-' + esc(kode) + '">' + esc(lblG) + '</span>' +
        '</div>' +
        '<div class="masalah-bar-row">' +
        '<div class="masalah-strip' + denseCls + '" style="--strip-n:' + nCells + '" role="img" aria-label="' + esc(ariaStrip) + '">' + cellsHtml + '</div>' +
        '<span class="masalah-durasi is-' + esc(kode) + '">' + esc(it.durasi_teks || 'Belum ada data') + '</span>' +
        '</div>' +
        '<div class="masalah-meta">' + metaParts.join(' · ') + '</div>' +
        '</div>'
      );
    }).join('');
  }

  function renderPresetButtons() {
    document.querySelectorAll('[data-lap-hari]').forEach(function (btn) {
      var h = Number(btn.dataset.lapHari);
      var active = !state.dari && !state.sampai && h === state.hari;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function syncLinksAndUrl() {
    var baseQuery = {
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai,
      area: state.area,
      pt: state.pt,
      status: state.status,
      avail: state.avail,
      masalah: state.masalah ? '1' : '',
      q: state.q.trim(),
      sort: state.sort !== 'ketersediaan-asc' ? state.sort : ''
    };
    var urlStr = window.location.pathname + qs(baseQuery);
    try { window.history.replaceState(null, '', urlStr); } catch (e) { /* abaikan */ }

    var qPt = qs({
      hari: (!state.dari && !state.sampai) ? state.hari : '',
      dari: state.dari,
      sampai: state.sampai,
      area: state.area
    });
    var qAlat = qs(baseQuery);
    if (elBtnLengkap) elBtnLengkap.setAttribute('href', '/unduh/laporan-lengkap.xlsx' + qAlat);
    if (elBtnXlsxPt) elBtnXlsxPt.setAttribute('href', '/unduh/laporan-pt.xlsx' + qPt);
    if (elBtnXlsxAlat) elBtnXlsxAlat.setAttribute('href', '/unduh/laporan-alat.xlsx' + qAlat);
  }

  function renderAvailCell(pct, cls, label) {
    var w = Math.max(0, Math.min(100, pct));
    return (
      '<div class="avail-cell">' +
      '<span class="tag ' + esc(cls) + '">' + num1(pct) + '%</span>' +
      '<span class="avail-bar" aria-hidden="true"><span class="avail-fill is-' + esc(cls) + '" style="width:' + w.toFixed(1) + '%"></span></span>' +
      '<span class="sub-val">' + esc(label) + '</span>' +
      '</div>'
    );
  }

  function renderAll() {
    var d = state.data || {};
    var ptRows = getFilteredPt();
    var alatRows = getFilteredAlat();
    var bermasalahRows = getFilteredBermasalah();
    var g = computeGroupTotals(ptRows);
    var periodeLbl = d.periode_label || ((state.hari || 7) + ' hari');
    var keringLbl = d.batas_kering_label || '<40 cm';
    var lastUpdEyd = g.last_update_eyd || d.last_update_eyd || g.last_update_tanggal || '-';
    var areaSuffix = state.area ? (' (' + esc(state.area) + ')') : '';

    if (elSubtitle) {
      elSubtitle.textContent = (
        g.total + ' alat · ' + (d.rentang_label || '') + ' · Target ' + (d.jam_target || 0) + ' jam per alat'
      );
    }
    if (elLastUpdate) {
      elLastUpdate.textContent = (
        'Pembaruan terakhir: ' + lastUpdEyd +
        '. Rata-rata TMAT, curah hujan, dan kelembapan dihitung per alat pada rentang terpilih lalu dirata-ratakan per PT. ' +
        'Blok Kering dihitung dari TMAT terakhir alat di bawah batas kering aturan.'
      );
    }
    if (elCatatanAmbang && d.catatan_ambang) {
      elCatatanAmbang.textContent = d.catatan_ambang;
    }
    if (elThKering) elThKering.textContent = 'Blok Kering (' + keringLbl + ')';
    if (elThHujan) elThHujan.textContent = 'Rata-rata Hujan ' + periodeLbl;
    if (elThAvail) elThAvail.textContent = 'Ketersediaan ' + periodeLbl;
    if (elThAlatHujan) elThAlatHujan.textContent = 'Hujan (' + periodeLbl + ')';

    if (elDari && d.dari) elDari.value = d.dari;
    if (elSampai && d.sampai) elSampai.value = d.sampai;
    if (elKpiAvail) elKpiAvail.textContent = num1(g.ketersediaan_pct) + '%';
    if (elKpiAvailSub) elKpiAvailSub.textContent = num0(g.jam_tmat_total) + ' dari ' + num0(g.jam_target_total) + ' jam';
    if (elKpiAktif) elKpiAktif.textContent = g.aktif + '/' + g.total;
    if (elKpiPerlu) elKpiPerlu.textContent = String(g.perlu_dicek);
    if (elKpiRendah) {
      var rendahCount = (d.detail_alat || []).filter(function (x) {
        return (!state.area || x.region === state.area) && x.ketersediaan_pct < 70;
      }).length;
      elKpiRendah.textContent = String(rendahCount);
    }

    // Tabel 1: Ringkasan per PT (9 kolom)
    if (elTbodyPt) {
      if (!ptRows.length) {
        elTbodyPt.innerHTML = '<tr><td colspan="9" class="kosong-panel">Tidak ada data PT pada filter area ini.</td></tr>';
      } else {
        elTbodyPt.innerHTML = ptRows.map(function (r) {
          var sel = state.pt && state.pt === r.pt;
          var hasIssue = (Number(r.perlu_dicek) || 0) > 0;
          var rincian = r.ringkasan_bermasalah_rincian !== undefined
            ? r.ringkasan_bermasalah_rincian
            : ((r.ringkasan_masalah && r.ringkasan_masalah !== 'Semua alat normal') ? r.ringkasan_masalah : '');
          var keringN = Number(r.blok_kering) || 0;
          return (
            '<tr class="baris-pt-klik' + (sel ? ' is-selected' : '') + (hasIssue ? ' is-bermasalah' : '') + '" data-pt-row="' + esc(r.pt) + '" ' +
            'tabindex="0" aria-selected="' + (sel ? 'true' : 'false') + '" title="Klik untuk menyaring tabel detail ke PT ' + esc(r.pt) + '">' +
            '<th scope="row">' + esc(r.pt) + '</th>' +
            '<td>' + esc(r.region) + '</td>' +
            '<td class="v">' + r.total + '</td>' +
            '<td class="kol-teks">' + bermasalahHtml(r.perlu_dicek, rincian) + '</td>' +
            '<td class="v">' + (typeof r.tmat_rata_cm === 'number' ? (num1(r.tmat_rata_cm) + ' cm') : '-') + '</td>' +
            '<td class="v ' + (keringN > 0 ? 'nilai-kering' : '') + '">' + keringN + '</td>' +
            '<td class="v nilai-hujan">' + (typeof r.hujan_rata_mm === 'number' ? (num1(r.hujan_rata_mm) + ' mm') : '-') + '</td>' +
            '<td class="v nilai-aman">' + pctRingkas(r.kelembapan_rata_pct) + '</td>' +
            '<td class="v nilai-tebal">' + pctRingkas(r.ketersediaan_pct) + '</td>' +
            '</tr>'
          );
        }).join('');
      }
    }
    if (elTfootPt) {
      elTfootPt.innerHTML = (
        '<tr class="baris-total">' +
        '<th scope="row" colspan="2">Total / Rata-rata' + areaSuffix + '</th>' +
        '<td class="v">' + g.total + '</td>' +
        '<td class="kol-teks">' + bermasalahHtml(g.perlu_dicek, g.ringkasan_bermasalah_rincian) + '</td>' +
        '<td class="v">' + (typeof g.tmat_rata_cm === 'number' ? (num1(g.tmat_rata_cm) + ' cm') : '-') + '</td>' +
        '<td class="v ' + (g.blok_kering > 0 ? 'nilai-kering' : '') + '">' + g.blok_kering + '</td>' +
        '<td class="v nilai-hujan">' + (typeof g.hujan_rata_mm === 'number' ? (num1(g.hujan_rata_mm) + ' mm') : '-') + '</td>' +
        '<td class="v nilai-aman">' + pctRingkas(g.kelembapan_rata_pct) + '</td>' +
        '<td class="v nilai-tebal">' + pctRingkas(g.ketersediaan_pct) + '</td>' +
        '</tr>'
      );
    }

    // Grafik kanan: Alat bermasalah
    renderGrafikBermasalah(bermasalahRows, g.total, d.strip_meta);

    // Tabel 2: Detail per alat (14 kolom)
    if (elCntAlat) elCntAlat.textContent = String(alatRows.length);
    if (elFilterHint) {
      elFilterHint.textContent = state.pt
        ? ('Menampilkan alat untuk PT ' + state.pt + '. Klik kembali baris PT di atas untuk menampilkan semua PT.')
        : 'Klik baris PT di tabel atas untuk menyaring detail per PT.';
    }
    if (elTbodyAlat) {
      if (!alatRows.length) {
        elTbodyAlat.innerHTML = '<tr><td colspan="14" class="kosong-panel">Tidak ada alat yang cocok dengan filter ini.</td></tr>';
      } else {
        elTbodyAlat.innerHTML = alatRows.map(function (a) {
          var stHtml = a.status_kelas === 's-aktif'
            ? '<span class="st-tenang"><i class="dot dot-ok" aria-hidden="true"></i>' + esc(a.status) + '</span>'
            : '<span class="tag ' + esc(a.status_kelas) + '">' + esc(a.status) + '</span>';
          var mslHtml = a.masalah_teks
            ? '<span class="masalah-aktif">' + esc(a.masalah_teks) + '</span>'
            : '<span class="teks-redup">-</span>';
          var prhHtml = a.perhatian_teks
            ? '<span class="tag tag-info">' + esc(a.perhatian_teks) + '</span>'
            : '<span class="teks-redup">-</span>';
          var tmatAkhirHtml = a.tmat_cm !== null
            ? (a.blok_kering
              ? ('<span class="nilai-kering">' + num1(a.tmat_cm) + ' cm</span><span class="sub-val nilai-kering">Kering</span>')
              : (num1(a.tmat_cm) + ' cm'))
            : '-';
          return (
            '<tr>' +
            '<th scope="row"><a class="nama-link" href="/stasiun/' + esc(a.imei) + '">' + esc(a.name) + '</a>' +
            '<span class="sub-val">' + esc(a.uplink || 'Tanpa uplink') + ' · ' + esc(a.imei) + '</span></th>' +
            '<td>' + esc(a.pt) + '<span class="sub-val">' + esc(a.region) + '</span></td>' +
            '<td>' + stHtml + '<span class="sub-val">' + esc(a.lama) + '</span></td>' +
            '<td class="kol-waktu">' + esc(a.update_terakhir_ringkas) + '</td>' +
            '<td class="v">' + a.jam_tmat + '/' + a.jam_target + '</td>' +
            '<td>' + renderAvailCell(a.ketersediaan_pct, a.ketersediaan_kelas, a.ketersediaan_label) + '</td>' +
            '<td class="v">' + tmatAkhirHtml + '</td>' +
            '<td class="v">' + (typeof a.tmat_rata_cm === 'number' ? (num1(a.tmat_rata_cm) + ' cm') : '-') + '</td>' +
            '<td class="v nilai-hujan">' + (typeof a.hujan_total_mm === 'number' ? (num1(a.hujan_total_mm) + ' mm') : '-') + '</td>' +
            '<td class="v nilai-aman">' + pctRingkas(a.kelembapan_rata_pct) + '</td>' +
            '<td class="v">' + (a.batt_soc !== null ? (num0(a.batt_soc) + '%') : '-') + '</td>' +
            '<td class="v">' + (a.rtt_ms !== null ? (num0(a.rtt_ms) + ' ms') : '-') + '</td>' +
            '<td class="kol-teks">' + mslHtml + '</td>' +
            '<td class="kol-teks">' + prhHtml + '</td>' +
            '</tr>'
          );
        }).join('');
      }
    }

    // Sinkron kontrol
    if (elSearch && elSearch.value !== state.q) elSearch.value = state.q;
    if (elArea) elArea.value = state.area;
    if (elPt) elPt.value = state.pt;
    if (elStatus) elStatus.value = state.status;
    if (elAvail) elAvail.value = state.avail;
    if (elSort) elSort.value = state.sort;
    if (elBtnMasalah) {
      elBtnMasalah.classList.toggle('is-active', state.masalah);
      elBtnMasalah.setAttribute('aria-pressed', state.masalah ? 'true' : 'false');
    }
    if (elBtnReset) {
      var hasF = Boolean(state.q || state.area || state.pt || state.status || state.avail || state.masalah || state.sort !== 'ketersediaan-asc');
      elBtnReset.disabled = !hasF;
      elBtnReset.setAttribute('aria-disabled', hasF ? 'false' : 'true');
    }
    renderActiveFilters(alatRows.length, ((d.detail_alat) || []).length);
    renderPresetButtons();
    syncLinksAndUrl();
  }

  function resetFilters() {
    state.q = '';
    state.area = '';
    state.pt = '';
    state.status = '';
    state.avail = '';
    state.masalah = false;
    state.sort = 'ketersediaan-asc';
    rebuildPtOptions();
    renderAll();
  }

  function renderActiveFilters(visibleLen, totalLen) {
    var advCount = 0;
    if (state.status) advCount += 1;
    if (state.avail) advCount += 1;
    if (state.sort && state.sort !== 'ketersediaan-asc') advCount += 1;
    if (elFilterMoreCnt) {
      elFilterMoreCnt.textContent = String(advCount);
      elFilterMoreCnt.hidden = advCount === 0;
    }
    if (!elActiveFilters) return;
    var pills = [];
    if (state.q.trim()) pills.push({ key: 'q', label: 'Cari: ' + state.q.trim() });
    if (state.area) pills.push({ key: 'area', label: 'Area: ' + state.area });
    if (state.pt) pills.push({ key: 'pt', label: 'PT: ' + state.pt });
    if (state.masalah) pills.push({ key: 'masalah', label: 'Hanya perlu dicek' });
    if (state.status) pills.push({ key: 'status', label: 'Status: ' + state.status });
    if (state.avail) pills.push({ key: 'avail', label: 'Ketersediaan: ' + state.avail });
    if (state.sort && state.sort !== 'ketersediaan-asc') {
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
        '<button type="button" class="filter-pill-x" data-lap-clear="' + esc(p.key) + '" aria-label="Hapus filter ' + esc(p.label) + '">×</button>' +
        '</span>'
      );
    });
    html.push('<button type="button" class="btn btn-sm btn-ghost" data-lap-clear="all">Hapus semua</button>');
    elActiveFilters.innerHTML = html.join('');
    elActiveFilters.hidden = false;
  }

  function setBusy(busy) {
    var nodes = [
      elTbodyPt ? elTbodyPt.closest('.tabel-laporan-wrap') : null,
      elTbodyAlat ? elTbodyAlat.closest('.tabel-laporan-wrap') : null
    ];
    nodes.forEach(function (n) {
      if (!n) return;
      n.classList.toggle('is-busy', busy);
      if (busy) n.setAttribute('aria-busy', 'true');
      else n.removeAttribute('aria-busy');
    });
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
      sampai: state.sampai
    });
    if (elSubtitle) elSubtitle.textContent = 'Memuat data laporan...';
    setBusy(true);
    var opts = { headers: { Accept: 'application/json' } };
    if (ctrl) opts.signal = ctrl.signal;
    fetch('/api/laporan.json' + apiQs, opts)
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (json) {
        if (state.rangeAbortCtrl === ctrl) state.rangeAbortCtrl = null;
        state.data = json;
        state.loading = false;
        setBusy(false);
        rebuildPtOptions();
        renderAll();
      })
      .catch(function (err) {
        if (err && err.name === 'AbortError') return;
        if (state.rangeAbortCtrl === ctrl) state.rangeAbortCtrl = null;
        state.loading = false;
        setBusy(false);
        renderAll();
        if (window.TMATGambar) window.TMATGambar.tampilToast('Gagal memuat rentang laporan. Coba lagi.');
      });
  }

  // Event handler filter dan rentang
  document.querySelectorAll('[data-lap-hari]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var h = Number(btn.dataset.lapHari) || 7;
      muatRentang(h, '', '');
    });
  });

  if (elFormRentang) {
    elFormRentang.addEventListener('submit', function (e) {
      e.preventDefault();
      muatRentang(state.hari, elDari ? elDari.value : '', elSampai ? elSampai.value : '');
    });
  }

  if (elTbodyPt) {
    elTbodyPt.addEventListener('click', function (e) {
      var tr = e.target.closest('tr[data-pt-row]');
      if (!tr) return;
      var ptName = tr.dataset.ptRow || '';
      state.pt = (state.pt === ptName) ? '' : ptName;
      renderAll();
      var secAlat = document.getElementById('seksi-lap-alat');
      if (state.pt && secAlat && secAlat.scrollIntoView) {
        secAlat.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      }
    });
    elTbodyPt.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        var tr = e.target.closest('tr[data-pt-row]');
        if (!tr) return;
        e.preventDefault();
        tr.click();
      }
    });
  }

  if (elSearch) {
    var lapSearchTimer = null;
    elSearch.addEventListener('input', function () {
      state.q = elSearch.value;
      clearTimeout(lapSearchTimer);
      lapSearchTimer = setTimeout(renderAll, 80);
    });
  }
  if (elArea) elArea.addEventListener('change', function () { state.area = elArea.value; rebuildPtOptions(); renderAll(); });
  if (elPt) elPt.addEventListener('change', function () { state.pt = elPt.value; renderAll(); });
  if (elStatus) elStatus.addEventListener('change', function () { state.status = elStatus.value; renderAll(); });
  if (elAvail) elAvail.addEventListener('change', function () { state.avail = elAvail.value; renderAll(); });
  if (elSort) elSort.addEventListener('change', function () { state.sort = elSort.value; renderAll(); });
  if (elBtnMasalah) {
    elBtnMasalah.addEventListener('click', function () {
      state.masalah = !state.masalah;
      renderAll();
    });
  }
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
      var btn = e.target.closest('[data-lap-clear]');
      if (!btn) return;
      var k = btn.dataset.lapClear;
      if (k === 'all') { resetFilters(); return; }
      if (k === 'q') state.q = '';
      else if (k === 'area') { state.area = ''; rebuildPtOptions(); }
      else if (k === 'pt') state.pt = '';
      else if (k === 'masalah') state.masalah = false;
      else if (k === 'status') state.status = '';
      else if (k === 'avail') state.avail = '';
      else if (k === 'sort') state.sort = 'ketersediaan-asc';
      renderAll();
    });
  }

  // Pembuat spesifikasi PNG slide (tabel PT, grafik alat bermasalah, dan gabungan kiri-kanan)
  function buildPtTableSpec(d, ptRows, g) {
    var periodeLbl = d.periode_label || ((state.hari || 7) + ' hari');
    var keringLbl = d.batas_kering_label || '<40 cm';
    var lastUpdEyd = g.last_update_eyd || d.last_update_eyd || g.last_update_tanggal || '-';
    return {
      tema: 'laporan-merah',
      tampilFooterCatatan: false,
      catatanAtas: 'Pembaruan terakhir: ' + formatPembaruanDenganJam(lastUpdEyd) + (state.area ? (' · Area: ' + state.area) : ''),
      catatanBawah: d.catatan_ambang || '',
      headers: [
        { label: 'PT', minW: 66 },
        { label: 'Area', minW: 70 },
        { label: 'Alat', align: 'right', mono: true, minW: 48 },
        { label: 'Bermasalah', align: 'left', minW: 155, maxW: 310 },
        { label: 'Rata-rata\nTMAT', align: 'right', mono: true, minW: 92 },
        { label: 'Blok Kering\n(' + keringLbl + ')', align: 'right', mono: true, minW: 92 },
        { label: 'Rata-rata\nHujan ' + periodeLbl, align: 'right', mono: true, minW: 108 },
        { label: 'Kelembapan', align: 'right', mono: true, minW: 90 },
        { label: 'Ketersediaan\n' + periodeLbl, align: 'right', mono: true, minW: 96 }
      ],
      rows: ptRows.map(function (r) {
        var perlu = Number(r.perlu_dicek) || 0;
        var rincian = r.ringkasan_bermasalah_rincian !== undefined
          ? r.ringkasan_bermasalah_rincian
          : ((r.ringkasan_masalah && r.ringkasan_masalah !== 'Semua alat normal') ? r.ringkasan_masalah : '');
        var keringN = Number(r.blok_kering) || 0;
        var bermasalahCell = perlu > 0
          ? {
              text: perlu + ' alat',
              sub: rincian ? ('(' + rincian + ')') : '',
              color: '#A61414',
              subColor: '#A61414'
            }
          : { text: '0 alat', color: '#1B5E20' };
        return {
          highlightBg: perlu > 0 ? '#FFF7F7' : '',
          cells: [
            { text: r.pt, bold: true, color: '#1F2937' },
            { text: r.region, color: '#4B5563' },
            { text: String(r.total), color: '#1F2937', mono: true },
            bermasalahCell,
            {
              text: typeof r.tmat_rata_cm === 'number' ? (num1(r.tmat_rata_cm) + ' cm') : '-',
              color: typeof r.tmat_rata_cm === 'number' ? '#1F2937' : '#5A6570',
              mono: true
            },
            {
              text: String(keringN),
              bold: keringN > 0,
              color: keringN > 0 ? '#A61414' : '#374151',
              mono: true
            },
            {
              text: typeof r.hujan_rata_mm === 'number' ? (num1(r.hujan_rata_mm) + ' mm') : '-',
              color: typeof r.hujan_rata_mm === 'number' ? '#1D6FA5' : '#5A6570',
              mono: true
            },
            {
              text: pctRingkas(r.kelembapan_rata_pct),
              color: typeof r.kelembapan_rata_pct === 'number' ? '#1B5E20' : '#5A6570',
              mono: true
            },
            {
              text: pctRingkas(r.ketersediaan_pct),
              bold: true,
              color: '#1F2937',
              mono: true
            }
          ]
        };
      }),
      footerRow: [
        {
          text: state.area ? ('Total / Rata-rata (' + state.area + ')') : 'Total / Rata-rata',
          colspan: 2,
          align: 'left',
          bold: true,
          color: '#1F2937'
        },
        { text: String(g.total), align: 'right', bold: true, color: '#1F2937', mono: true },
        g.perlu_dicek > 0
          ? {
              text: g.perlu_dicek + ' alat',
              sub: g.ringkasan_bermasalah_rincian ? ('(' + g.ringkasan_bermasalah_rincian + ')') : '',
              align: 'left',
              bold: true,
              color: '#A61414',
              subColor: '#A61414',
              subBold: true
            }
          : { text: '0 alat', align: 'left', bold: true, color: '#1B5E20' },
        {
          text: typeof g.tmat_rata_cm === 'number' ? (num1(g.tmat_rata_cm) + ' cm') : '-',
          align: 'right',
          bold: true,
          color: typeof g.tmat_rata_cm === 'number' ? '#1F2937' : '#5A6570',
          mono: true
        },
        {
          text: String(g.blok_kering),
          align: 'right',
          bold: true,
          color: g.blok_kering > 0 ? '#A61414' : '#374151',
          mono: true
        },
        {
          text: typeof g.hujan_rata_mm === 'number' ? (num1(g.hujan_rata_mm) + ' mm') : '-',
          align: 'right',
          bold: true,
          color: typeof g.hujan_rata_mm === 'number' ? '#1D6FA5' : '#5A6570',
          mono: true
        },
        {
          text: pctRingkas(g.kelembapan_rata_pct),
          align: 'right',
          bold: true,
          color: typeof g.kelembapan_rata_pct === 'number' ? '#1B5E20' : '#5A6570',
          mono: true
        },
        {
          text: pctRingkas(g.ketersediaan_pct),
          align: 'right',
          bold: true,
          color: '#1F2937',
          mono: true
        }
      ]
    };
  }

  function buildBermasalahChartSpec(d, items, g) {
    var lastUpdEyd = g.last_update_eyd || d.last_update_eyd || g.last_update_tanggal || '-';
    return {
      catatanAtas: 'Pembaruan terakhir: ' + formatPembaruanDenganJam(lastUpdEyd) + (state.area ? (' · Area: ' + state.area) : ''),
      judul: 'Alat bermasalah',
      totalAlat: g.total,
      items: items,
      stripMeta: d.strip_meta || null,
      maxItems: 8,
      width: 520
    };
  }

  if (elBtnSalinPt) {
    elBtnSalinPt.addEventListener('click', function () {
      if (!window.TMATGambar) return;
      var d = state.data || {};
      var ptRows = getFilteredPt();
      var g = computeGroupTotals(ptRows);
      var p = window.TMATGambar.renderTabelKeBlob(buildPtTableSpec(d, ptRows, g));
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Ringkasan ketersediaan per PT',
        namaFile: 'laporan-pt-' + (d.sampai || 'tmat') + '.png',
        tombolEl: elBtnSalinPt,
        statusEl: elStatusPt
      });
    });
  }

  if (elBtnSalinMasalah) {
    elBtnSalinMasalah.addEventListener('click', function () {
      if (!window.TMATGambar || !window.TMATGambar.renderGrafikBermasalahKeBlob) return;
      var d = state.data || {};
      var ptRows = getFilteredPt();
      var g = computeGroupTotals(ptRows);
      var items = getFilteredBermasalah();
      var p = window.TMATGambar.renderGrafikBermasalahKeBlob(buildBermasalahChartSpec(d, items, g));
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Grafik durasi gangguan alat bermasalah',
        namaFile: 'alat-bermasalah-' + (d.sampai || 'tmat') + '.png',
        tombolEl: elBtnSalinMasalah,
        statusEl: elStatusMasalah
      });
    });
  }

  if (elBtnSalinSlide) {
    elBtnSalinSlide.addEventListener('click', function () {
      if (!window.TMATGambar || !window.TMATGambar.renderGabunganSlideKeBlob) return;
      var d = state.data || {};
      var ptRows = getFilteredPt();
      var g = computeGroupTotals(ptRows);
      var items = getFilteredBermasalah();
      var p = window.TMATGambar.renderGabunganSlideKeBlob(
        buildPtTableSpec(d, ptRows, g),
        buildBermasalahChartSpec(d, items, g)
      );
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Gabungan slide (Ringkasan per PT dan Alat bermasalah)',
        namaFile: 'slide-laporan-tmat-' + (d.sampai || 'tmat') + '.png',
        tombolEl: elBtnSalinSlide,
        statusEl: elStatusPt
      });
    });
  }

  if (elBtnSalinAlat) {
    elBtnSalinAlat.addEventListener('click', function () {
      if (!window.TMATGambar) return;
      var d = state.data || {};
      var alatRows = getFilteredAlat();
      var periodeLbl = d.periode_label || ((state.hari || 7) + ' hari');
      var lastUpdEyd = d.last_update_eyd || formatTglEyd('', d.sampai || '');
      var filterInfo = [];
      if (state.area) filterInfo.push('Area ' + state.area);
      if (state.pt) filterInfo.push('PT ' + state.pt);
      if (state.status) filterInfo.push('Status ' + state.status);
      if (state.avail) filterInfo.push('Ketersediaan ' + state.avail);
      if (state.masalah) filterInfo.push('Hanya perlu dicek');
      var spec = {
        tema: 'laporan-merah',
        tampilFooterCatatan: false,
        catatanAtas: 'Pembaruan terakhir: ' + formatPembaruanDenganJam(lastUpdEyd) + (filterInfo.length ? (' · ' + filterInfo.join(', ')) : ''),
        headers: [
          { label: 'Alat', minW: 135, maxW: 220 },
          { label: 'PT', minW: 64 },
          { label: 'Status', align: 'center', minW: 88 },
          { label: 'Ketersediaan\n' + periodeLbl, align: 'right', mono: true, minW: 96 },
          { label: 'TMAT\nterakhir', align: 'right', mono: true, minW: 86 },
          { label: 'Rata-rata\nTMAT', align: 'right', mono: true, minW: 86 },
          { label: 'Hujan\n' + periodeLbl, align: 'right', mono: true, minW: 84 },
          { label: 'Kelembapan', align: 'right', mono: true, minW: 88 },
          { label: 'Baterai', align: 'right', mono: true, minW: 64 },
          { label: 'Masalah (perlu dicek)', minW: 145, maxW: 240 }
        ],
        rows: alatRows.map(function (a) {
          var statusColor = a.status === 'Aktif' ? '#1B5E20' : (a.status === 'Terlambat' ? '#9A4D00' : '#A61414');
          var tmatAkhirCell = a.tmat_cm !== null
            ? (a.blok_kering
              ? { text: num1(a.tmat_cm) + ' cm', sub: 'Kering', color: '#A61414', subColor: '#A61414', subBold: true, mono: true }
              : { text: num1(a.tmat_cm) + ' cm', color: '#1F2937', mono: true })
            : { text: '-', color: '#5A6570', mono: true };
          return {
            cells: [
              { text: a.name, sub: a.uplink || 'Tanpa uplink', bold: true, color: '#1F2937' },
              { text: a.pt, sub: a.region, color: '#1F2937' },
              { text: a.status, bold: a.status !== 'Aktif', color: statusColor, align: 'center' },
              { text: pctRingkas(a.ketersediaan_pct), bold: true, color: '#1F2937', mono: true },
              tmatAkhirCell,
              {
                text: typeof a.tmat_rata_cm === 'number' ? (num1(a.tmat_rata_cm) + ' cm') : '-',
                color: typeof a.tmat_rata_cm === 'number' ? '#1F2937' : '#5A6570',
                mono: true
              },
              {
                text: typeof a.hujan_total_mm === 'number' ? (num1(a.hujan_total_mm) + ' mm') : '-',
                color: typeof a.hujan_total_mm === 'number' ? '#1D6FA5' : '#5A6570',
                mono: true
              },
              {
                text: pctRingkas(a.kelembapan_rata_pct),
                color: typeof a.kelembapan_rata_pct === 'number' ? '#1B5E20' : '#5A6570',
                mono: true
              },
              { text: a.batt_soc !== null ? (num0(a.batt_soc) + '%') : '-', color: '#1F2937', mono: true },
              {
                text: a.masalah_teks || '-',
                color: a.masalah_teks ? '#A61414' : '#5A6570'
              }
            ]
          };
        })
      };
      var p = window.TMATGambar.renderTabelKeBlob(spec);
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Detail ketersediaan per alat',
        namaFile: 'laporan-alat-' + (d.sampai || 'tmat') + '.png',
        tombolEl: elBtnSalinAlat,
        statusEl: elStatusAlat
      });
    });
  }

  rebuildPtOptions();
  renderAll();
}());
