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
  var elBtnLengkap = document.getElementById('btn-lap-xlsx-lengkap');
  var elBtnXlsxPt = document.getElementById('btn-xlsx-lap-pt');
  var elBtnXlsxAlat = document.getElementById('btn-xlsx-lap-alat');
  var elBtnSalinPt = document.getElementById('btn-salin-lap-pt');
  var elBtnSalinAlat = document.getElementById('btn-salin-lap-alat');
  var elStatusPt = document.getElementById('lap-pt-status');
  var elStatusAlat = document.getElementById('lap-alat-status');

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
      jam_tmat_total: 0, jam_target_total: 0, last_iso: '', last_ringkas: 'Belum ada'
    };
    ptRows.forEach(function (r) {
      tot.total += r.total;
      tot.aktif += r.aktif;
      tot.terlambat += r.terlambat;
      tot.tidak_kirim += r.tidak_kirim;
      tot.tidak_ada_data += r.tidak_ada_data;
      tot.baterai_lemah += r.baterai_lemah;
      tot.perlu_dicek += r.perlu_dicek;
      tot.baterai_waspada += r.baterai_waspada;
      tot.sinyal_lemah += r.sinyal_lemah;
      tot.jam_tmat_total += r.jam_tmat_total;
      tot.jam_target_total += r.jam_target_total;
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
    tot.ketersediaan_pct = pct;
    tot.ketersediaan_kelas = cls;
    tot.ketersediaan_label = lbl;
    tot.ringkasan_masalah = parts.length ? parts.join(', ') : 'Semua alat normal';
    tot.ringkasan_perhatian = pParts.join(', ');
    return tot;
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
    var g = computeGroupTotals(ptRows);

    if (elSubtitle) {
      elSubtitle.textContent = (
        g.total + ' alat · ' + (d.rentang_label || '') + ' · Target ' + (d.jam_target || 0) + ' jam per alat'
      );
    }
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

    // Tabel 1: Ringkasan per PT
    if (elTbodyPt) {
      if (!ptRows.length) {
        elTbodyPt.innerHTML = '<tr><td colspan="11" class="kosong-panel">Tidak ada data PT pada filter area ini.</td></tr>';
      } else {
        elTbodyPt.innerHTML = ptRows.map(function (r) {
          var sel = state.pt && state.pt === r.pt;
          var mslCls = r.perlu_dicek > 0 ? 'masalah-aktif' : 'teks-redup';
          return (
            '<tr class="baris-pt-klik' + (sel ? ' is-selected' : '') + '" data-pt-row="' + esc(r.pt) + '" ' +
            'tabindex="0" aria-selected="' + (sel ? 'true' : 'false') + '" title="Klik untuk menyaring tabel detail ke PT ' + esc(r.pt) + '">' +
            '<th scope="row">' + esc(r.pt) + '</th>' +
            '<td>' + esc(r.region) + '</td>' +
            '<td class="v">' + r.total + '</td>' +
            '<td class="v">' + r.aktif + '</td>' +
            '<td class="v">' + r.terlambat + '</td>' +
            '<td class="v">' + r.tidak_kirim + '</td>' +
            '<td class="v">' + r.baterai_lemah + '</td>' +
            '<td>' + renderAvailCell(r.ketersediaan_pct, r.ketersediaan_kelas, r.ketersediaan_label) + '</td>' +
            '<td class="kol-waktu">' + esc(r.update_terakhir_ringkas) + '</td>' +
            '<td class="kol-teks ' + mslCls + '">' + esc(r.ringkasan_masalah) + '</td>' +
            '<td class="kol-teks teks-redup">' + esc(r.ringkasan_perhatian || '-') + '</td>' +
            '</tr>'
          );
        }).join('');
      }
    }
    if (elTfootPt) {
      elTfootPt.innerHTML = (
        '<tr class="baris-total">' +
        '<th scope="row">Total / Rata-rata</th>' +
        '<td>' + esc(state.area || 'Semua area') + '</td>' +
        '<td class="v">' + g.total + '</td>' +
        '<td class="v">' + g.aktif + '</td>' +
        '<td class="v">' + g.terlambat + '</td>' +
        '<td class="v">' + g.tidak_kirim + '</td>' +
        '<td class="v">' + g.baterai_lemah + '</td>' +
        '<td>' + renderAvailCell(g.ketersediaan_pct, g.ketersediaan_kelas, g.ketersediaan_label) + '</td>' +
        '<td class="kol-waktu">' + esc(g.last_ringkas) + '</td>' +
        '<td class="kol-teks">' + esc(g.ringkasan_masalah) + '</td>' +
        '<td class="kol-teks teks-redup">' + esc(g.ringkasan_perhatian || '-') + '</td>' +
        '</tr>'
      );
    }

    // Tabel 2: Detail per alat
    if (elCntAlat) elCntAlat.textContent = String(alatRows.length);
    if (elFilterHint) {
      elFilterHint.textContent = state.pt
        ? ('Menampilkan alat untuk PT ' + state.pt + '. Klik kembali baris PT di atas untuk menampilkan semua PT.')
        : 'Klik baris PT di tabel atas untuk menyaring detail per PT.';
    }
    if (elTbodyAlat) {
      if (!alatRows.length) {
        elTbodyAlat.innerHTML = '<tr><td colspan="11" class="kosong-panel">Tidak ada alat yang cocok dengan filter ini.</td></tr>';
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
          return (
            '<tr>' +
            '<th scope="row"><a class="nama-link" href="/stasiun/' + esc(a.imei) + '">' + esc(a.name) + '</a>' +
            '<span class="sub-val">' + esc(a.uplink || 'Tanpa uplink') + ' · ' + esc(a.imei) + '</span></th>' +
            '<td>' + esc(a.pt) + '<span class="sub-val">' + esc(a.region) + '</span></td>' +
            '<td>' + stHtml + '<span class="sub-val">' + esc(a.lama) + '</span></td>' +
            '<td class="kol-waktu">' + esc(a.update_terakhir_ringkas) + '</td>' +
            '<td class="v">' + a.jam_tmat + '/' + a.jam_target + '</td>' +
            '<td>' + renderAvailCell(a.ketersediaan_pct, a.ketersediaan_kelas, a.ketersediaan_label) + '</td>' +
            '<td class="v">' + (a.tmat_cm !== null ? num1(a.tmat_cm) : '-') + '</td>' +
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

  // Salin gambar PNG mode terang
  if (elBtnSalinPt) {
    elBtnSalinPt.addEventListener('click', function () {
      if (!window.TMATGambar) return;
      var d = state.data || {};
      var ptRows = getFilteredPt();
      var g = computeGroupTotals(ptRows);
      var spec = {
        judul: 'Laporan ketersediaan data per PT',
        subjudul: (d.rentang_label || '') + ' · Target ' + (d.jam_target || 0) + ' jam per alat · Area: ' + (state.area || 'Semua area'),
        catatan: 'Masalah khusus tidak kirim, terlambat, tanpa data, dan baterai lemah. Baterai waspada dan sinyal lemah tercatat di kolom perhatian.',
        headers: [
          { label: 'PT', minW: 68 },
          { label: 'Area', minW: 68 },
          { label: 'Total', align: 'right', mono: true, minW: 48 },
          { label: 'Aktif', align: 'right', mono: true, minW: 46 },
          { label: 'Lambat', align: 'right', mono: true, minW: 54 },
          { label: 'Tidak kirim', align: 'right', mono: true, minW: 72 },
          { label: 'Baterai', align: 'right', mono: true, minW: 56 },
          { label: 'Ketersediaan', align: 'right', mono: true, minW: 88 },
          { label: 'Update terakhir', align: 'right', mono: true, minW: 112 },
          { label: 'Ringkasan masalah', minW: 150, maxW: 240 },
          { label: 'Catatan perhatian', minW: 130, maxW: 220 }
        ],
        rows: ptRows.map(function (r) {
          return {
            cells: [
              { text: r.pt, bold: true },
              r.region,
              String(r.total),
              String(r.aktif),
              String(r.terlambat),
              String(r.tidak_kirim),
              String(r.baterai_lemah),
              { text: num1(r.ketersediaan_pct) + '%', tone: r.ketersediaan_kelas, pill: true, align: 'right', mono: true },
              r.update_terakhir_ringkas,
              r.ringkasan_masalah,
              r.ringkasan_perhatian || '-'
            ]
          };
        }),
        footerRow: [
          'Total / Rata-rata',
          state.area || 'Semua area',
          String(g.total),
          String(g.aktif),
          String(g.terlambat),
          String(g.tidak_kirim),
          String(g.baterai_lemah),
          { text: num1(g.ketersediaan_pct) + '%', tone: g.ketersediaan_kelas, align: 'right', mono: true },
          g.last_ringkas,
          g.ringkasan_masalah,
          g.ringkasan_perhatian || '-'
        ]
      };
      var p = window.TMATGambar.renderTabelKeBlob(spec);
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Ringkasan ketersediaan per PT',
        namaFile: 'laporan-pt-' + (d.sampai || 'tmat') + '.png',
        tombolEl: elBtnSalinPt,
        statusEl: elStatusPt
      });
    });
  }

  if (elBtnSalinAlat) {
    elBtnSalinAlat.addEventListener('click', function () {
      if (!window.TMATGambar) return;
      var d = state.data || {};
      var alatRows = getFilteredAlat();
      var filterInfo = [];
      if (state.area) filterInfo.push('Area ' + state.area);
      if (state.pt) filterInfo.push('PT ' + state.pt);
      if (state.status) filterInfo.push('Status ' + state.status);
      if (state.avail) filterInfo.push('Ketersediaan ' + state.avail);
      if (state.masalah) filterInfo.push('Hanya perlu dicek');
      var spec = {
        judul: 'Detail ketersediaan dan masalah per alat',
        subjudul: (d.rentang_label || '') + ' · ' + alatRows.length + ' alat' + (filterInfo.length ? (' · ' + filterInfo.join(', ')) : ''),
        headers: [
          { label: 'Alat', minW: 135, maxW: 220 },
          { label: 'PT', minW: 58 },
          { label: 'Status', minW: 86 },
          { label: 'Update terakhir', align: 'right', mono: true, minW: 110 },
          { label: 'Jam', align: 'right', mono: true, minW: 66 },
          { label: 'Ketersediaan', align: 'right', mono: true, minW: 88 },
          { label: 'TMAT cm', align: 'right', mono: true, minW: 64 },
          { label: 'Baterai', align: 'right', mono: true, minW: 58 },
          { label: 'Masalah (perlu dicek)', minW: 145, maxW: 240 },
          { label: 'Perhatian', minW: 110, maxW: 190 }
        ],
        rows: alatRows.map(function (a) {
          return {
            cells: [
              { text: a.name, sub: a.uplink || 'Tanpa uplink', bold: true },
              { text: a.pt, sub: a.region },
              { text: a.status, tone: a.status_kelas, pill: true },
              a.update_terakhir_ringkas,
              a.jam_tmat + '/' + a.jam_target,
              { text: num1(a.ketersediaan_pct) + '%', tone: a.ketersediaan_kelas, pill: true, align: 'right', mono: true },
              a.tmat_cm !== null ? num1(a.tmat_cm) : '-',
              a.batt_soc !== null ? (num0(a.batt_soc) + '%') : '-',
              a.masalah_teks || '-',
              a.perhatian_teks || '-'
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
