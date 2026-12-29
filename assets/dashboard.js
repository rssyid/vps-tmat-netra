/* Interaksi dasbor TMAT (tanpa pustaka luar):
   1. Kartu ringkasan langsung berubah mengikuti filter
   2. Saring, cari, dan urutkan di sisi klien tanpa muat ulang
   3. Tooltip sel matriks 24 jam (kursor, fokus, dan sentuhan)
   4. Panel samping cepat stasiun dengan grafik SVG mini
   5. Pratinjau dan salin pesan WhatsApp per kategori dan PT
   6. Muat ulang JSON langsung dan pembaruan otomatis opsional
   Juga menangani shell global (sidebar, mode tema, palet perintah Ctrl+K). */
(function () {
  'use strict';

  var STORAGE_SIDEBAR = 'tmat-sidebar';
  var STORAGE_THEME = 'tmat-theme';
  var STORAGE_AUTOREFRESH = 'tmat-autorefresh';
  var AUTOREFRESH_MS = 300000; // 5 menit

  var NAMA_ZONA = {
    dangkal: 'Sangat dangkal',
    ideal: 'Ideal',
    kering: 'Kering',
    kosong: 'Tanpa angka'
  };

  var BULAN = [
    'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
  ];
  var BULAN_SINGKAT = [
    'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun',
    'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'
  ];

  var fmtWibParts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Jakarta',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false
  });

  var IKON_LUAR = (
    '<svg class="ikon ikon-kecil" viewBox="0 0 16 16" aria-hidden="true">' +
    '<path d="M9.5 2.5h4v4m0-4L7.5 8.5M12.5 9.5V12A1.5 1.5 0 0 1 11 13.5H4A1.5 1.5 0 0 1 2.5 12V5A1.5 1.5 0 0 1 4 3.5h2.5"/>' +
    '</svg>'
  );
  var IKON_MATAHARI = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="4"/>' +
    '<path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/>' +
    '</svg>'
  );
  var IKON_BULAN = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">' +
    '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>' +
    '</svg>'
  );

  // ---- Utilitas umum -------------------------------------------------------

  function esc(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtNum(val, dec) {
    if (typeof val !== 'number' || !isFinite(val)) return '–';
    var d = typeof dec === 'number' ? dec : 1;
    var n = Math.abs(val) < 1e-9 ? 0 : val;
    return n.toFixed(d).replace('.', ',');
  }

  function storageGet(k) {
    try { return window.localStorage.getItem(k); } catch (e) { return null; }
  }

  function storageSet(k, v) {
    try { window.localStorage.setItem(k, v); } catch (e) { /* abaikan */ }
  }

  function cssVar(nama, cadangan) {
    try {
      var v = getComputedStyle(document.documentElement).getPropertyValue(nama).trim();
      return v || cadangan;
    } catch (e) {
      return cadangan;
    }
  }

  function bagianWib(ms) {
    var out = {};
    fmtWibParts.formatToParts(new Date(ms)).forEach(function (p) {
      if (p.type !== 'literal') out[p.type] = p.value;
    });
    var idx = Number(out.month) - 1;
    return {
      hari: Number(out.day),
      bulan: BULAN_SINGKAT[idx] || out.month,
      bulanPenuh: BULAN[idx] || out.month,
      tahun: out.year,
      jam: out.hour + '.' + out.minute
    };
  }

  function fmtWibJam(ms) {
    var w = bagianWib(ms);
    return w.jam + ' WIB';
  }

  function fmtWibSingkat(ms) {
    var w = bagianWib(ms);
    return w.hari + ' ' + w.bulan + ' ' + w.jam + ' WIB';
  }

  function fmtWibLengkap(ms) {
    var w = bagianWib(ms);
    return w.hari + ' ' + w.bulanPenuh + ' ' + w.tahun + ' pukul ' + w.jam + ' WIB';
  }

  function dotClassFor(statusKelas) {
    if (statusKelas === 's-tidak') return 'dot-danger';
    if (statusKelas === 's-lambat') return 'dot-warn';
    return 'dot-ok';
  }

  function queryStr(obj) {
    var parts = [];
    for (var k in obj) {
      if (!Object.prototype.hasOwnProperty.call(obj, k)) continue;
      var v = obj[k];
      if (v !== '' && v !== null && v !== undefined && v !== false) {
        parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(String(v)));
      }
    }
    return parts.length ? '?' + parts.join('&') : '';
  }

  function salinTeks(teks, onOk, onFail) {
    if (!teks) {
      if (onFail) onFail();
      return;
    }
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = teks;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      ta.style.top = '0';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      try { ta.setSelectionRange(0, teks.length); } catch (e) { /* abaikan */ }
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      ta.remove();
      if (ok) { if (onOk) onOk(); } else { if (onFail) onFail(); }
    }
    if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(teks).then(function () {
        if (onOk) onOk();
      }).catch(fallback);
    } else {
      fallback();
    }
  }

  function isTypingTarget(el) {
    if (!el) return false;
    var tag = (el.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
  }

  function getFocusable(root) {
    if (!root) return [];
    return Array.prototype.slice.call(
      root.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')
    ).filter(function (el) {
      return !el.hidden && el.offsetParent !== null;
    });
  }

  function trapFocus(e, container) {
    if (e.key !== 'Tab' || !container) return;
    var list = getFocusable(container);
    if (!list.length) return;
    var first = list[0];
    var last = list[list.length - 1];
    if (e.shiftKey) {
      if (document.activeElement === first || !container.contains(document.activeElement)) {
        e.preventDefault();
        last.focus();
      }
    } else if (document.activeElement === last || !container.contains(document.activeElement)) {
      e.preventDefault();
      first.focus();
    }
  }

  function safeExternalUrl(raw) {
    if (!raw) return '';
    try {
      var u = new URL(String(raw), window.location.origin);
      if (u.protocol === 'http:' || u.protocol === 'https:') {
        return u.href;
      }
    } catch (e) { /* abaikan */ }
    return '';
  }

  function prefersReducedMotion() {
    try {
      return Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    } catch (e) {
      return false;
    }
  }

  function scrollBehavior() {
    return prefersReducedMotion() ? 'auto' : 'smooth';
  }

  function syncOverlayLock() {
    var ids = ['cmd-overlay', 'drawer-overlay', 'wa-modal-overlay', 'img-copy-modal-overlay'];
    var anyOpen = document.body.classList.contains('sidebar-open');
    if (!anyOpen) {
      for (var i = 0; i < ids.length; i += 1) {
        var el = document.getElementById(ids[i]);
        if (el && !el.hidden) {
          anyOpen = true;
          break;
        }
      }
    }
    document.body.classList.toggle('overlay-locked', anyOpen);
  }

  function svgEl(name, attrs, text) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (var k in attrs) {
      if (Object.prototype.hasOwnProperty.call(attrs, k)) {
        node.setAttribute(k, attrs[k]);
      }
    }
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  // ---- Shell global: sidebar, tema, palet perintah -------------------------

  var btnSidebar = document.getElementById('btn-sidebar-toggle');
  var sidebarEl = document.getElementById('sidebar');
  var sidebarBackdrop = document.getElementById('sidebar-backdrop');
  var btnTheme = document.getElementById('btn-theme-toggle');
  var offlineBanner = document.getElementById('offline-banner');

  function syncOfflineBanner() {
    if (!offlineBanner) return;
    offlineBanner.hidden = navigator.onLine !== false;
  }
  syncOfflineBanner();
  window.addEventListener('offline', syncOfflineBanner);
  window.addEventListener('online', function () {
    syncOfflineBanner();
    if (dashboardApi && typeof dashboardApi.refresh === 'function') {
      dashboardApi.refresh(false);
    }
  });

  function isDesktop() {
    return window.innerWidth > 960;
  }

  function syncSidebarAria() {
    if (!btnSidebar) return;
    if (isDesktop()) {
      var collapsed = document.body.classList.contains('sidebar-collapsed');
      btnSidebar.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      btnSidebar.setAttribute('aria-label', collapsed ? 'Bentangkan navigasi' : 'Ciutkan navigasi');
      btnSidebar.setAttribute('title', collapsed ? 'Bentangkan navigasi' : 'Ciutkan navigasi');
    } else {
      var opened = document.body.classList.contains('sidebar-open');
      btnSidebar.setAttribute('aria-expanded', opened ? 'true' : 'false');
      btnSidebar.setAttribute('aria-label', opened ? 'Tutup navigasi' : 'Buka navigasi');
      btnSidebar.setAttribute('title', opened ? 'Tutup navigasi' : 'Buka navigasi');
    }
  }

  if (isDesktop() && storageGet(STORAGE_SIDEBAR) === 'collapsed') {
    document.body.classList.add('sidebar-collapsed');
  }
  syncSidebarAria();

  function openMobileSidebar() {
    document.body.classList.add('sidebar-open');
    syncSidebarAria();
    syncOverlayLock();
    if (sidebarEl) {
      var list = getFocusable(sidebarEl);
      if (list.length) {
        setTimeout(function () { list[0].focus(); }, 20);
      }
    }
  }

  function closeMobileSidebar(restoreFocus) {
    var wasOpen = document.body.classList.contains('sidebar-open');
    document.body.classList.remove('sidebar-open');
    syncSidebarAria();
    syncOverlayLock();
    if (wasOpen && restoreFocus && btnSidebar) {
      btnSidebar.focus();
    }
  }

  if (btnSidebar) {
    btnSidebar.addEventListener('click', function () {
      if (isDesktop()) {
        document.body.classList.toggle('sidebar-collapsed');
        storageSet(
          STORAGE_SIDEBAR,
          document.body.classList.contains('sidebar-collapsed') ? 'collapsed' : 'expanded'
        );
        syncSidebarAria();
      } else if (document.body.classList.contains('sidebar-open')) {
        closeMobileSidebar(true);
      } else {
        openMobileSidebar();
      }
    });
  }

  if (sidebarBackdrop) {
    sidebarBackdrop.addEventListener('click', function () { closeMobileSidebar(true); });
  }

  var shellResizeTimer = null;
  window.addEventListener('resize', function () {
    clearTimeout(shellResizeTimer);
    shellResizeTimer = setTimeout(function () {
      if (isDesktop() && document.body.classList.contains('sidebar-open')) {
        document.body.classList.remove('sidebar-open');
        syncOverlayLock();
      }
      syncSidebarAria();
    }, 150);
  });

  function currentTheme() {
    var attr = document.documentElement.dataset.theme;
    if (attr === 'dark' || attr === 'light') return attr;
    var saved = storageGet(STORAGE_THEME);
    if (saved === 'dark' || saved === 'light') return saved;
    return 'light';
  }

  function applyTheme(theme, emit) {
    var t = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = t;
    storageSet(STORAGE_THEME, t);
    if (btnTheme) {
      var dark = t === 'dark';
      btnTheme.setAttribute('aria-pressed', dark ? 'true' : 'false');
      btnTheme.setAttribute('title', dark ? 'Ganti ke mode terang' : 'Ganti ke mode gelap');
      btnTheme.setAttribute('aria-label', dark ? 'Ganti ke mode terang' : 'Ganti ke mode gelap');
      var lbl = btnTheme.querySelector('.theme-label');
      if (lbl) lbl.textContent = dark ? 'Mode terang' : 'Mode gelap';
      if (!btnTheme.querySelector('.theme-icon-sun') && !btnTheme.querySelector('.theme-icon-moon')) {
        if (lbl) {
          var existingSvg = btnTheme.querySelector('svg');
          if (existingSvg) {
            existingSvg.outerHTML = dark ? IKON_MATAHARI : IKON_BULAN;
          }
        } else {
          btnTheme.innerHTML = dark ? IKON_MATAHARI : IKON_BULAN;
        }
      }
    }
    if (emit) {
      document.dispatchEvent(new CustomEvent('tmat:theme-change', { detail: { theme: t } }));
    }
  }

  applyTheme(currentTheme(), false);

  function toggleTheme() {
    applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true);
  }

  if (btnTheme) {
    btnTheme.addEventListener('click', toggleTheme);
  }

  // ---- Hooks kontrol dashboard (diisi saat #data-matriks ada) --------------

  var dashboardApi = null;

  // ---- Palet perintah (Ctrl+K / Cmd+K / /) ---------------------------------

  var btnCmdOpen = document.getElementById('btn-cmd-open');
  var cmdOverlay = document.getElementById('cmd-overlay');
  var cmdDialog = document.getElementById('cmd-dialog');
  var cmdInput = document.getElementById('cmd-input');
  var cmdResults = document.getElementById('cmd-results');
  var cmdClose = document.getElementById('cmd-close');

  var cmdState = {
    open: false,
    items: [],
    selected: 0,
    lastFocus: null,
    lazyData: null,
    loading: false,
    fetchError: false
  };

  function getCmdSourceData() {
    if (dashboardApi) return dashboardApi.getData();
    return cmdState.lazyData;
  }

  function buildCmdItems(query) {
    var q = (query || '').trim().toLowerCase();
    var data = getCmdSourceData();
    var list = [];

    function pushIfMatch(item) {
      if (!q) {
        list.push(item);
        return;
      }
      var hay = (item.search || item.label + ' ' + (item.meta || '')).toLowerCase();
      if (hay.indexOf(q) !== -1) list.push(item);
    }

    // Aksi cepat
    var actions = [];
    if (!dashboardApi) {
      actions.push({
        group: 'Aksi cepat',
        label: 'Lihat semua alat',
        meta: 'Kembali ke dasbor utama',
        search: 'semua alat dasbor matriks beranda kembali',
        run: function () { window.location.href = '/'; }
      });
    }
    if (dashboardApi) {
      actions.push({
        group: 'Aksi cepat',
        label: 'Pesan WhatsApp',
        meta: 'Buka pratinjau dan salin laporan',
        search: 'pesan whatsapp wa salin laporan',
        run: function () { dashboardApi.openWaModal(); }
      });
      actions.push({
        group: 'Aksi cepat',
        label: 'Muat ulang data',
        meta: 'Ambil arsip terbaru dari server',
        search: 'muat ulang refresh perbarui data',
        run: function () { dashboardApi.refresh(); }
      });
      actions.push({
        group: 'Aksi cepat',
        label: 'Unduh Excel',
        meta: 'Ekspor matriks 24 jam ke .xlsx',
        search: 'unduh excel xlsx ekspor download',
        run: function () { window.location.href = dashboardApi.getXlsxHref(); }
      });
    } else {
      actions.push({
        group: 'Aksi cepat',
        label: 'Unduh Excel matriks',
        meta: 'Ekspor seluruh alat 24 jam ke .xlsx',
        search: 'unduh excel xlsx ekspor download matriks',
        run: function () { window.location.href = '/unduh/matriks.xlsx'; }
      });
    }
    actions.push({
      group: 'Aksi cepat',
      label: 'Buka laporan ketersediaan dan masalah',
      meta: 'Ringkasan per PT dan detail per alat',
      search: 'laporan ketersediaan data masalah pt detail export excel',
      run: function () { window.location.href = '/laporan'; }
    });
    actions.push({
      group: 'Aksi cepat',
      label: 'Buka analisis hujan, TMAT, dan kelembapan',
      meta: 'Bandingkan respons antar sensor per alat',
      search: 'analisis hujan tmat kelembapan tanah korelasi sensor',
      run: function () { window.location.href = '/analisis'; }
    });
    actions.push({
      group: 'Aksi cepat',
      label: 'Ganti mode tema',
      meta: currentTheme() === 'dark' ? 'Beralih ke mode terang' : 'Beralih ke mode gelap',
      search: 'ganti mode tema gelap terang dark light',
      run: function () { toggleTheme(); }
    });
    actions.forEach(pushIfMatch);

    if (data) {
      // Pintasan area
      var areas = data.area_list || [];
      areas.forEach(function (a) {
        pushIfMatch({
          group: 'Area',
          label: 'Area ' + a,
          meta: 'Saring alat di ' + a,
          search: 'area ' + a,
          run: function () {
            if (dashboardApi) {
              dashboardApi.applyArea(a);
            } else {
              window.location.href = '/' + queryStr({ area: a });
            }
          }
        });
      });

      // Pintasan PT
      var pts = data.pt_list || [];
      pts.forEach(function (ptName) {
        pushIfMatch({
          group: 'Perusahaan (PT)',
          label: 'PT ' + ptName,
          meta: 'Saring semua alat milik PT ' + ptName,
          search: 'pt ' + ptName,
          run: function () {
            if (dashboardApi) {
              dashboardApi.applyPt(ptName);
            } else {
              window.location.href = '/' + queryStr({ pt: ptName });
            }
          }
        });
      });

      // Stasiun
      var stations = data.stations || [];
      var maxStations = q ? 30 : 12;
      var shown = 0;
      for (var i = 0; i < stations.length; i += 1) {
        var s = stations[i];
        var hay = [s.name, s.pt, s.estate, s.block, s.region, s.imei, s.uplink].join(' ').toLowerCase();
        if (q && hay.indexOf(q) === -1) continue;
        if (shown >= maxStations) break;
        shown += 1;
        (function (st) {
          var metaParts = [];
          if (st.pt) metaParts.push(st.pt);
          if (st.region) metaParts.push(st.region);
          if (st.status) metaParts.push(st.status);
          if (typeof st.tmat_cm === 'number') metaParts.push(fmtNum(st.tmat_cm, 1) + ' cm');
          list.push({
            group: 'Alat TMAT',
            label: st.name || st.imei,
            meta: metaParts.join(' · '),
            dot: dotClassFor(st.status_kelas),
            search: hay,
            run: function () {
              if (dashboardApi) {
                dashboardApi.openDrawer(st.imei);
              } else {
                window.location.href = '/stasiun/' + encodeURIComponent(st.imei);
              }
            }
          });
        }(s));
      }
    }

    return list;
  }

  function renderCmdResults() {
    if (!cmdResults) return;
    if (cmdState.loading) {
      cmdResults.innerHTML = '<div class="cmd-empty">Memuat daftar alat...</div>';
      if (cmdInput) cmdInput.removeAttribute('aria-activedescendant');
      return;
    }
    var q = cmdInput ? cmdInput.value : '';
    var items = buildCmdItems(q);
    cmdState.items = items;
    if (cmdState.selected >= items.length) cmdState.selected = Math.max(0, items.length - 1);

    if (!items.length) {
      var kosongPesan = cmdState.fetchError
        ? 'Tidak ada perintah cocok. Daftar alat gagal dimuat.'
        : 'Tidak ada hasil untuk "' + esc(q) + '".';
      cmdResults.innerHTML = '<div class="cmd-empty">' + kosongPesan + '</div>';
      if (cmdInput) cmdInput.removeAttribute('aria-activedescendant');
      return;
    }

    var html = [];
    var lastGroup = '';
    items.forEach(function (it, idx) {
      if (it.group !== lastGroup) {
        lastGroup = it.group;
        html.push('<div class="cmd-group" role="presentation">' + esc(lastGroup) + '</div>');
      }
      var sel = idx === cmdState.selected;
      var dotHtml = it.dot ? '<i class="dot ' + esc(it.dot) + '" aria-hidden="true"></i>' : '';
      html.push(
        '<button type="button" id="cmd-opt-' + idx + '" class="cmd-item' + (sel ? ' is-selected' : '') + '" ' +
        'role="option" aria-selected="' + (sel ? 'true' : 'false') + '" data-cmd-idx="' + idx + '">' +
        '<span class="cmd-item-main">' + dotHtml + '<span class="cmd-item-label">' + esc(it.label) + '</span></span>' +
        (it.meta ? '<span class="cmd-item-meta">' + esc(it.meta) + '</span>' : '') +
        '</button>'
      );
    });
    if (cmdState.fetchError) {
      html.push('<div class="cmd-empty">Daftar alat belum dapat dimuat dari server.</div>');
    }
    cmdResults.innerHTML = html.join('');

    var activeEl = cmdResults.querySelector('.cmd-item.is-selected');
    if (cmdInput) {
      if (activeEl && activeEl.id) cmdInput.setAttribute('aria-activedescendant', activeEl.id);
      else cmdInput.removeAttribute('aria-activedescendant');
    }
    if (activeEl && activeEl.scrollIntoView) {
      activeEl.scrollIntoView({ block: 'nearest' });
    }
  }

  function ensureCmdData() {
    if (dashboardApi || cmdState.lazyData || cmdState.loading) return;
    cmdState.loading = true;
    cmdState.fetchError = false;
    renderCmdResults();
    fetch('/api/matriks.json', { headers: { Accept: 'application/json' } })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (json) {
        cmdState.lazyData = json;
        cmdState.loading = false;
        if (cmdState.open) renderCmdResults();
      })
      .catch(function () {
        cmdState.loading = false;
        cmdState.fetchError = true;
        if (cmdState.open) renderCmdResults();
      });
  }

  function openCmd() {
    if (!cmdOverlay) return;
    cmdState.lastFocus = document.activeElement;
    cmdState.open = true;
    cmdState.selected = 0;
    cmdOverlay.hidden = false;
    syncOverlayLock();
    if (cmdInput) {
      cmdInput.value = '';
      cmdInput.setAttribute('aria-expanded', 'true');
      setTimeout(function () { cmdInput.focus(); }, 10);
    }
    renderCmdResults();
    ensureCmdData();
  }

  function closeCmd() {
    if (!cmdOverlay || !cmdState.open) return;
    cmdState.open = false;
    cmdOverlay.hidden = true;
    syncOverlayLock();
    if (cmdInput) {
      cmdInput.setAttribute('aria-expanded', 'false');
      cmdInput.removeAttribute('aria-activedescendant');
    }
    if (cmdState.lastFocus && typeof cmdState.lastFocus.focus === 'function') {
      cmdState.lastFocus.focus();
    }
    cmdState.lastFocus = null;
  }

  function executeCmd(idx) {
    var item = cmdState.items[idx];
    if (!item) return;
    closeCmd();
    item.run();
  }

  if (btnCmdOpen) btnCmdOpen.addEventListener('click', openCmd);
  if (cmdClose) cmdClose.addEventListener('click', closeCmd);
  if (cmdOverlay) {
    cmdOverlay.addEventListener('click', function (e) {
      if (e.target === cmdOverlay) closeCmd();
    });
  }
  if (cmdInput) {
    cmdInput.addEventListener('input', function () {
      cmdState.selected = 0;
      renderCmdResults();
    });
    cmdInput.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (cmdState.items.length) {
          cmdState.selected = (cmdState.selected + 1) % cmdState.items.length;
          renderCmdResults();
        }
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (cmdState.items.length) {
          cmdState.selected = (cmdState.selected - 1 + cmdState.items.length) % cmdState.items.length;
          renderCmdResults();
        }
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (cmdState.items.length) executeCmd(cmdState.selected);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeCmd();
      }
    });
  }
  if (cmdResults) {
    cmdResults.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-cmd-idx]');
      if (!btn) return;
      executeCmd(Number(btn.dataset.cmdIdx));
    });
    cmdResults.addEventListener('mousemove', function (e) {
      var btn = e.target.closest('[data-cmd-idx]');
      if (!btn) return;
      var idx = Number(btn.dataset.cmdIdx);
      if (idx !== cmdState.selected) {
        cmdState.selected = idx;
        var prev = cmdResults.querySelector('.cmd-item.is-selected');
        if (prev) {
          prev.classList.remove('is-selected');
          prev.setAttribute('aria-selected', 'false');
        }
        btn.classList.add('is-selected');
        btn.setAttribute('aria-selected', 'true');
      }
    });
  }
  if (cmdDialog) {
    cmdDialog.addEventListener('keydown', function (e) {
      if (e.key === 'Tab') trapFocus(e, cmdDialog);
    });
  }

  // ---- Deteksi halaman dasbor utama (#data-matriks) ------------------------

  var dataHolder = document.getElementById('data-matriks');
  var hasModalOrDrawerOpen = function () { return cmdState.open; };

  document.addEventListener('keydown', function (e) {
    var key = e.key || '';
    if ((e.ctrlKey || e.metaKey) && key.toLowerCase() === 'k') {
      if (cmdOverlay) {
        e.preventDefault();
        if (cmdState.open) closeCmd(); else openCmd();
      }
      return;
    }
    if (key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !isTypingTarget(e.target)) {
      if (cmdOverlay && !hasModalOrDrawerOpen()) {
        e.preventDefault();
        openCmd();
      }
      return;
    }
    if (key === 'Escape') {
      if (cmdState.open) {
        closeCmd();
        return;
      }
      if (dashboardApi && dashboardApi.handleEscape()) {
        return;
      }
      if (document.body.classList.contains('sidebar-open')) {
        closeMobileSidebar();
      }
    }
  });

  if (!dataHolder) return;

  var initialData;
  try {
    initialData = JSON.parse(dataHolder.textContent);
  } catch (e) {
    return;
  }

  var state = {
    data: initialData,
    search: '',
    area: '',
    pt: '',
    status: '',
    zona: '',
    uplink: '',
    sort: 'default',
    hanyaMasalah: false,
    perhatian: '',
    drawerCache: {},
    drawerOpen: false,
    drawerImei: '',
    drawerData: null,
    drawerLastFocus: null,
    waOpen: false,
    waKat: 'semua',
    waPt: '',
    waLastFocus: null,
    autoRefreshTimer: null,
    refreshing: false,
    lastRefreshAt: Date.now(),
    pinnedCellKey: '',
    activeTipTd: null,
    perluExpanded: false,
    drawerAbortCtrl: null
  };

  var cellIndex = {};
  var jamLabelMap = {};

  function indexData() {
    cellIndex = {};
    jamLabelMap = {};
    var jLabels = (state.data && state.data.jam_labels) || [];
    jLabels.forEach(function (jl) {
      jamLabelMap[jl.iso] = jl;
    });
    var stations = (state.data && state.data.stations) || [];
    stations.forEach(function (s) {
      var cells = s.cells || [];
      for (var i = 0; i < cells.length; i += 1) {
        var c = cells[i];
        cellIndex[s.imei + '|' + c.h] = { station: s, cell: c, label: jamLabelMap[c.h] || null };
      }
    });
  }

  // Ambil filter awal dari URL
  var params = new URLSearchParams(window.location.search);
  state.area = params.get('area') || '';
  state.pt = params.get('pt') || '';
  state.hanyaMasalah = params.get('masalah') === '1';
  state.search = params.get('q') || '';
  state.status = params.get('status') || '';
  state.zona = params.get('zona') || '';
  state.uplink = params.get('uplink') || '';
  state.sort = params.get('sort') || 'default';
  state.perhatian = params.get('perhatian') || '';

  // Referensi DOM dashboard
  var elSearch = document.getElementById('filter-search');
  var elArea = document.getElementById('filter-area');
  var elPt = document.getElementById('filter-pt');
  var elStatus = document.getElementById('filter-status');
  var elZona = document.getElementById('filter-zona');
  var elUplink = document.getElementById('filter-uplink');
  var elSort = document.getElementById('filter-sort');
  var btnHanyaMasalah = document.getElementById('btn-hanya-masalah');
  var btnResetFilter = document.getElementById('btn-reset-filter');
  var elActiveFilters = document.getElementById('dashboard-active-filters');
  var btnFilterMore = document.getElementById('btn-filter-more');
  var elFilterAdvanced = document.getElementById('filter-advanced-matriks');
  var elFilterMoreCnt = document.getElementById('filter-more-cnt');

  var elListPerlu = document.getElementById('list-perlu-dicek');
  var elCntPerlu = document.getElementById('cnt-perlu-dicek');
  var elTbody = document.getElementById('tbody-matriks');
  var elCntMatriks = document.getElementById('cnt-matriks');
  var elBtnXlsx = document.getElementById('btn-unduh-xlsx');
  var elNavXlsx = document.getElementById('nav-xlsx');
  var elPageSubtitle = document.getElementById('page-subtitle');
  var elTableCaption = document.getElementById('tabel-matriks-caption');
  var elBadgeFreshness = document.getElementById('badge-freshness');

  var elBarStatus = document.getElementById('bar-status-alat');
  var elBarZona = document.getElementById('bar-zona-kpn');
  var elMetricPerlu = document.getElementById('metric-perlu-dicek');
  var elMetricBaterai = document.getElementById('metric-baterai-lemah');
  var elMetricAktifRatio = document.getElementById('metric-aktif-ratio');
  var elMetricHujan = document.getElementById('metric-hujan');
  var elCardStatus = document.getElementById('card-status-alat');
  var elCardZona = document.getElementById('card-kondisi-gambut');

  var elMatriksTip = document.getElementById('matriks-tip');

  var drawerOverlay = document.getElementById('drawer-overlay');
  var drawerEl = document.getElementById('station-drawer');
  var drawerTitle = document.getElementById('drawer-title');
  var drawerSub = document.getElementById('drawer-sub');
  var drawerDetailLink = document.getElementById('drawer-detail-link');
  var drawerNetraLink = document.getElementById('drawer-netra-link');
  var drawerClose = document.getElementById('drawer-close');
  var drawerBody = document.getElementById('drawer-body');

  var waOverlay = document.getElementById('wa-modal-overlay');
  var waModal = document.getElementById('wa-modal');
  var waClose = document.getElementById('wa-modal-close');
  var waKatTabs = document.getElementById('wa-kat-tabs');
  var waPtSelect = document.getElementById('wa-pt-select');
  var waPreview = document.getElementById('wa-preview');
  var waCopyBtn = document.getElementById('wa-copy-btn');
  var waCopyStatus = document.getElementById('wa-copy-status');
  var btnSalinWaCepat = document.getElementById('btn-salin-wa-cepat');
  var btnBukaWa = document.getElementById('btn-buka-wa');
  var btnBukaWaSection = document.getElementById('btn-buka-wa-section');
  var navOpenWa = document.getElementById('nav-open-wa');

  var btnRefresh = document.getElementById('btn-refresh');
  var toggleAutorefresh = document.getElementById('toggle-autorefresh');
  var elSyncLabel = document.getElementById('status-sync-label');

  // ---- Penyaringan & pengurutan --------------------------------------------

  function matchesBaseScope(s) {
    if (state.area && s.region !== state.area) return false;
    if (state.pt && s.pt !== state.pt) return false;
    if (state.uplink && String(s.uplink || '').toUpperCase() !== state.uplink.toUpperCase()) return false;
    if (state.search) {
      var q = state.search.toLowerCase();
      var hay = [s.name, s.pt, s.estate, s.block, s.region, s.imei, s.uplink].join(' ').toLowerCase();
      if (hay.indexOf(q) === -1) return false;
    }
    return true;
  }

  function hasPerhatian(s, jenis) {
    if (jenis === 'baterai-lemah') {
      return s.batt_kelas === 's-tidak';
    }
    if (jenis === 'baterai-waspada') {
      if (s.batt_kelas === 's-lambat') return true;
      return (s.perhatian || []).some(function (p) {
        return String(p.jenis || p.teks || '').toLowerCase().indexOf('baterai') !== -1;
      });
    }
    if (jenis === 'sinyal-lemah') {
      if (s.sinyal_kelas === 's-tidak') return true;
      return (s.perhatian || []).some(function (p) {
        return String(p.jenis || p.teks || '').toLowerCase().indexOf('sinyal') !== -1;
      });
    }
    return true;
  }

  function matchesFullFilter(s) {
    if (!matchesBaseScope(s)) return false;
    if (state.status && s.status !== state.status) return false;
    if (state.zona && s.zona !== state.zona) return false;
    if (state.hanyaMasalah && !s.perlu_dicek) return false;
    if (state.perhatian && !hasPerhatian(s, state.perhatian)) return false;
    return true;
  }

  function statusRank(st) {
    if (st === 'Tidak ada data') return 0;
    if (st === 'Tidak kirim') return 1;
    if (st === 'Terlambat') return 2;
    return 3;
  }

  function sortStations(list) {
    var out = list.slice();
    var mode = state.sort || 'default';
    if (mode === 'default') return out;
    out.sort(function (a, b) {
      if (mode === 'nama') {
        return String(a.name || '').localeCompare(String(b.name || ''), 'id');
      }
      if (mode === 'status') {
        var d = statusRank(a.status) - statusRank(b.status);
        if (d !== 0) return d;
        var ageA = typeof a.age_hours === 'number' ? a.age_hours : -1;
        var ageB = typeof b.age_hours === 'number' ? b.age_hours : -1;
        if (ageA !== ageB) return ageB - ageA;
        return String(a.name || '').localeCompare(String(b.name || ''), 'id');
      }
      if (mode === 'tmat-asc') {
        var va = typeof a.tmat_cm === 'number' ? a.tmat_cm : Infinity;
        var vb = typeof b.tmat_cm === 'number' ? b.tmat_cm : Infinity;
        return va - vb;
      }
      if (mode === 'tmat-desc') {
        var va2 = typeof a.tmat_cm === 'number' ? a.tmat_cm : -Infinity;
        var vb2 = typeof b.tmat_cm === 'number' ? b.tmat_cm : -Infinity;
        return vb2 - va2;
      }
      if (mode === 'baterai-asc') {
        var ba = typeof a.batt_soc === 'number' ? a.batt_soc : Infinity;
        var bb = typeof b.batt_soc === 'number' ? b.batt_soc : Infinity;
        return ba - bb;
      }
      if (mode === 'rtt-desc') {
        var ra = typeof a.rtt_ms === 'number' ? a.rtt_ms : -Infinity;
        var rb = typeof b.rtt_ms === 'number' ? b.rtt_ms : -Infinity;
        return rb - ra;
      }
      return 0;
    });
    return out;
  }

  function hasActiveFilter() {
    return Boolean(
      state.search || state.area || state.pt || state.status || state.zona ||
      state.uplink || state.hanyaMasalah || state.perhatian || (state.sort && state.sort !== 'default')
    );
  }

  function getXlsxHref() {
    return '/unduh/matriks.xlsx' + queryStr({
      area: state.area,
      pt: state.pt,
      masalah: state.hanyaMasalah ? '1' : '',
      q: state.search,
      status: state.status,
      zona: state.zona,
      uplink: state.uplink,
      perhatian: state.perhatian,
      sort: state.sort !== 'default' ? state.sort : ''
    });
  }

  function syncUrlAndLinks() {
    var qs = queryStr({
      area: state.area,
      pt: state.pt,
      masalah: state.hanyaMasalah ? '1' : '',
      q: state.search,
      status: state.status,
      zona: state.zona,
      uplink: state.uplink,
      sort: state.sort !== 'default' ? state.sort : '',
      perhatian: state.perhatian
    });
    var nextUrl = window.location.pathname + qs + (window.location.hash || '');
    if (nextUrl !== window.location.pathname + window.location.search + (window.location.hash || '')) {
      try {
        window.history.replaceState(null, '', nextUrl);
      } catch (e) { /* abaikan */ }
    }
    var xlsxHref = getXlsxHref();
    if (elBtnXlsx) elBtnXlsx.setAttribute('href', xlsxHref);
    if (elNavXlsx) elNavXlsx.setAttribute('href', xlsxHref);
    var elBtnXlsxTbl = document.getElementById('btn-unduh-matriks-tbl');
    if (elBtnXlsxTbl) elBtnXlsxTbl.setAttribute('href', xlsxHref);
  }

  function syncFilterControls() {
    if (elSearch && elSearch.value !== state.search) elSearch.value = state.search;
    if (elPt) elPt.value = state.pt;
    if (elStatus) elStatus.value = state.status;
    if (elZona) elZona.value = state.zona;
    if (elUplink) elUplink.value = state.uplink;
    if (elSort) elSort.value = state.sort || 'default';
    if (btnHanyaMasalah) {
      btnHanyaMasalah.classList.toggle('is-active', state.hanyaMasalah);
      btnHanyaMasalah.setAttribute('aria-pressed', state.hanyaMasalah ? 'true' : 'false');
    }
    if (elArea) {
      elArea.querySelectorAll('[data-area]').forEach(function (btn) {
        var active = (btn.dataset.area || '') === state.area;
        btn.classList.toggle('is-active', active);
        if (btn.tagName === 'A') {
          if (active) btn.setAttribute('aria-current', 'page');
          else btn.removeAttribute('aria-current');
        } else {
          btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        }
      });
    }
    document.querySelectorAll('[data-filter-perhatian]').forEach(function (btn) {
      var active = (btn.dataset.filterPerhatian || '') === state.perhatian;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (btnResetFilter) {
      var activeAny = hasActiveFilter();
      btnResetFilter.disabled = !activeAny;
      btnResetFilter.setAttribute('aria-disabled', activeAny ? 'false' : 'true');
    }
    // Sinkron status aktif di navigasi sidebar
    document.querySelectorAll('[data-nav-area]').forEach(function (el) {
      var active = (el.dataset.navArea || '') === state.area && !state.pt;
      el.classList.toggle('is-active', active);
      if (active) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
    });
    document.querySelectorAll('[data-nav-pt]').forEach(function (el) {
      var active = (el.dataset.navPt || '') === state.pt && state.pt !== '';
      el.classList.toggle('is-active', active);
      if (active) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
    });
    document.querySelectorAll('[data-nav-filter]').forEach(function (el) {
      var nf = el.dataset.navFilter;
      var active = (nf === 'masalah' && state.hanyaMasalah) ||
        (nf === 'semua' && !state.hanyaMasalah && !state.area && !state.pt && !state.status && !state.zona && !state.perhatian);
      el.classList.toggle('is-active', active);
      if (active) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
    });
  }

  function rebuildPtOptions() {
    if (!elPt) return;
    var pts = [];
    if (state.area) {
      var seenPt = {};
      ((state.data && state.data.stations) || []).forEach(function (s) {
        if (s.region === state.area && s.pt && !seenPt[s.pt]) {
          seenPt[s.pt] = true;
          pts.push(s.pt);
        }
      });
      pts.sort();
    } else {
      pts = (state.data && state.data.pt_list) || [];
    }
    var current = state.pt;
    if (current && pts.indexOf(current) === -1) {
      state.pt = '';
      current = '';
    }
    var html = ['<option value="">Semua PT</option>'];
    pts.forEach(function (p) {
      html.push('<option value="' + esc(p) + '"' + (p === current ? ' selected' : '') + '>' + esc(p) + '</option>');
    });
    elPt.innerHTML = html.join('');
    elPt.value = current;
  }

  // ---- 1. Kartu ringkasan --------------------------------------------------

  function persenBulat(counts) {
    var total = 0;
    for (var i = 0; i < counts.length; i++) total += counts[i];
    if (total <= 0) return counts.map(function () { return 0; });
    var exact = [];
    var floors = [];
    var sumFloors = 0;
    for (var j = 0; j < counts.length; j++) {
      var val = (counts[j] * 100) / total;
      var fl = Math.floor(val);
      exact.push(val);
      floors.push(fl);
      sumFloors += fl;
    }
    var sisa = 100 - sumFloors;
    if (sisa > 0) {
      var idx = [];
      for (var k = 0; k < counts.length; k++) idx.push(k);
      idx.sort(function (a, b) {
        var ra = exact[a] - floors[a];
        var rb = exact[b] - floors[b];
        if (rb !== ra) return rb - ra;
        if (counts[b] !== counts[a]) return counts[b] - counts[a];
        return a - b;
      });
      for (var m = 0; m < sisa; m++) floors[idx[m]] += 1;
    }
    return floors;
  }

  function buildSegments(parts, total) {
    if (total <= 0) {
      return '<span class="sb-seg sb-muted" style="width:100%" title="Belum ada alat"></span>';
    }
    var pcts = persenBulat(parts.map(function (p) { return p.count; }));
    var html = [];
    parts.forEach(function (p, i) {
      if (p.count <= 0) return;
      var pct = (p.count / total) * 100;
      var pctLabel = pcts[i] + '%';
      var text = pct >= 12 ? esc(pctLabel) : '';
      html.push(
        '<span class="sb-seg ' + esc(p.cls) + '" style="width:' + pct.toFixed(2) + '%" ' +
        'title="' + esc(p.label + ': ' + p.count + ' alat (' + pctLabel + ')') + '">' +
        text + '</span>'
      );
    });
    return html.join('');
  }

  function updateOverview(scoped) {
    var total = scoped.length;
    var cAktif = 0;
    var cLambat = 0;
    var cTidak = 0;
    var cKosongData = 0;
    var cPerlu = 0;
    var cBatLemah = 0;
    var cHujan = 0;
    var cIdeal = 0;
    var cKering = 0;
    var cDangkal = 0;
    var cZonaKosong = 0;

    scoped.forEach(function (s) {
      if (s.status === 'Aktif') cAktif += 1;
      else if (s.status === 'Terlambat') cLambat += 1;
      else if (s.status === 'Tidak kirim') cTidak += 1;
      else cKosongData += 1;

      if (s.perlu_dicek) cPerlu += 1;
      if (s.batt_kelas === 's-tidak') cBatLemah += 1;
      if (typeof s.hujan_24 === 'number' && s.hujan_24 > 0) cHujan += 1;

      if (s.zona === 'ideal') cIdeal += 1;
      else if (s.zona === 'kering') cKering += 1;
      else if (s.zona === 'dangkal') cDangkal += 1;
      else cZonaKosong += 1;
    });

    if (elBarStatus) {
      elBarStatus.innerHTML = buildSegments([
        { label: 'Aktif', count: cAktif, cls: 'sb-ok' },
        { label: 'Terlambat', count: cLambat, cls: 'sb-warn' },
        { label: 'Tidak kirim', count: cTidak, cls: 'sb-danger' },
        { label: 'Tidak ada data', count: cKosongData, cls: 'sb-muted' }
      ], total);
    }

    if (elBarZona) {
      elBarZona.innerHTML = buildSegments([
        { label: 'Ideal', count: cIdeal, cls: 'sb-ideal' },
        { label: 'Kering', count: cKering, cls: 'sb-dry' },
        { label: 'Sangat dangkal', count: cDangkal, cls: 'sb-wet' },
        { label: 'Tanpa angka', count: cZonaKosong, cls: 'sb-muted' }
      ], total);
    }

    if (elMetricPerlu) elMetricPerlu.textContent = String(cPerlu);
    if (elMetricBaterai) elMetricBaterai.textContent = String(cBatLemah);
    if (elMetricAktifRatio) elMetricAktifRatio.textContent = cAktif + '/' + total;
    if (elMetricHujan) elMetricHujan.textContent = String(cHujan);

    // Perbarui angka/persen rincian di dalam kartu dengan pembulatan Hamilton (selalu 100%)
    var statusPcts = persenBulat([cAktif, cLambat, cTidak, cKosongData]);
    var zonaPcts = persenBulat([cIdeal, cKering, cDangkal, cZonaKosong]);
    var statusMap = {
      'Aktif': { count: cAktif, pct: statusPcts[0] },
      'Terlambat': { count: cLambat, pct: statusPcts[1] },
      'Tidak kirim': { count: cTidak, pct: statusPcts[2] },
      'Tidak ada data': { count: cKosongData, pct: statusPcts[3] }
    };
    var zonaMap = {
      'ideal': { count: cIdeal, pct: zonaPcts[0] },
      'kering': { count: cKering, pct: zonaPcts[1] },
      'dangkal': { count: cDangkal, pct: zonaPcts[2] },
      'kosong': { count: cZonaKosong, pct: zonaPcts[3] }
    };
    document.querySelectorAll('[data-quick-status]').forEach(function (el) {
      var st = el.dataset.quickStatus || '';
      var active = state.status === st && st !== '';
      el.classList.toggle('is-active', active);
      el.setAttribute('aria-pressed', active ? 'true' : 'false');
      var cnt = el.querySelector('.dist-val');
      var pct = el.querySelector('.dist-pct');
      if (cnt && Object.prototype.hasOwnProperty.call(statusMap, st)) cnt.textContent = String(statusMap[st].count);
      if (pct && Object.prototype.hasOwnProperty.call(statusMap, st)) pct.textContent = statusMap[st].pct + '%';
    });
    document.querySelectorAll('[data-quick-zona]').forEach(function (el) {
      var z = el.dataset.quickZona || '';
      var active = state.zona === z && z !== '';
      el.classList.toggle('is-active', active);
      el.setAttribute('aria-pressed', active ? 'true' : 'false');
      var cnt = el.querySelector('.dist-val');
      var pct = el.querySelector('.dist-pct');
      if (cnt && Object.prototype.hasOwnProperty.call(zonaMap, z)) cnt.textContent = String(zonaMap[z].count);
      if (pct && Object.prototype.hasOwnProperty.call(zonaMap, z)) pct.textContent = zonaMap[z].pct + '%';
    });
    document.querySelectorAll('[data-dist-total]').forEach(function (el) {
      var cnt = el.querySelector('.dist-val');
      var pct = el.querySelector('.dist-pct');
      if (cnt) cnt.textContent = String(total);
      if (pct) pct.textContent = total > 0 ? '100%' : '0%';
    });
    document.querySelectorAll('[data-quick-masalah]').forEach(function (el) {
      el.classList.toggle('is-active', state.hanyaMasalah);
      el.setAttribute('aria-pressed', state.hanyaMasalah ? 'true' : 'false');
      var cnt = el.querySelector('.dist-val');
      if (cnt) cnt.textContent = String(cPerlu);
    });
    document.querySelectorAll('[data-quick-baterai]').forEach(function (el) {
      var active = state.perhatian === 'baterai-lemah';
      el.classList.toggle('is-active', active);
      el.setAttribute('aria-pressed', active ? 'true' : 'false');
      var cnt = el.querySelector('.dist-val');
      if (cnt) cnt.textContent = String(cBatLemah);
    });

    // Tandai kartu saat ada filter dari kartu itu
    if (elCardStatus) {
      elCardStatus.classList.toggle('is-filtered', Boolean(state.status || state.hanyaMasalah || state.perhatian === 'baterai-lemah'));
    }
    if (elCardZona) {
      elCardZona.classList.toggle('is-filtered', Boolean(state.zona));
    }

    // Perbarui lencana sidebar berdasarkan seluruh data
    var allStations = (state.data && state.data.stations) || [];
    var totalMasalahAll = 0;
    var areaCount = {};
    var ptTotal = {};
    var ptMasalah = {};
    allStations.forEach(function (s) {
      if (s.region) areaCount[s.region] = (areaCount[s.region] || 0) + 1;
      if (s.pt) ptTotal[s.pt] = (ptTotal[s.pt] || 0) + 1;
      if (s.perlu_dicek) {
        totalMasalahAll += 1;
        if (s.pt) ptMasalah[s.pt] = (ptMasalah[s.pt] || 0) + 1;
      }
    });
    document.querySelectorAll('[data-nav-badge="masalah"]').forEach(function (b) {
      b.textContent = String(totalMasalahAll);
      b.classList.toggle('is-danger', totalMasalahAll > 0);
    });
    document.querySelectorAll('[data-nav-badge="semua"]').forEach(function (b) {
      b.textContent = String(allStations.length);
    });
    document.querySelectorAll('[data-nav-area]').forEach(function (el) {
      var aName = el.dataset.navArea || '';
      var badge = el.querySelector('.nav-badge');
      if (badge) badge.textContent = String(areaCount[aName] || 0);
    });
    document.querySelectorAll('[data-nav-pt]').forEach(function (el) {
      var pName = el.dataset.navPt || '';
      var kena = ptMasalah[pName] || 0;
      var totP = ptTotal[pName] || 0;
      var badge = el.querySelector('.nav-badge');
      if (badge) {
        badge.textContent = kena > 0 ? (kena + '!') : String(totP);
        badge.classList.toggle('is-danger', kena > 0);
        badge.setAttribute('title', kena > 0 ? (kena + ' dari ' + totP + ' alat perlu dicek') : (totP + ' alat normal'));
      }
      var dot = el.querySelector('.dot');
      if (dot) {
        dot.classList.toggle('dot-danger', kena > 0);
        dot.classList.toggle('dot-ok', kena === 0);
      }
    });
  }

  function syncHeaderAndFreshness(visibleCount) {
    var latestLabel = (state.data && state.data.latest_label) || '';
    if (elPageSubtitle) {
      var areaScope = state.area || 'Kalimantan Barat dan Riau';
      if (state.pt) areaScope = 'PT ' + state.pt + (state.area ? ' (' + state.area + ')' : '');
      elPageSubtitle.innerHTML = (
        '<span class="angka">' + visibleCount + ' alat</span> · ' +
        '<span class="angka">' + esc(latestLabel) + '</span> · ' + esc(areaScope)
      );
    }
    if (elTableCaption && latestLabel) {
      elTableCaption.textContent = 'Arsip TMAT per jam, 24 jam sampai ' + latestLabel + '. Angka dan warna zona selalu berpasangan.';
    }
    if (elBadgeFreshness) {
      var k = (state.data && state.data.kesegaran) || null;
      if (k) {
        var runStatus = String(k.run_status || '').toLowerCase();
        var cls = 'live-badge';
        var dotCls = 'dot dot-ok';
        var label = 'Data terbaru';
        var title = '';
        if (!k.segar) {
          if (k.run_status && runStatus !== 'ok') {
            cls = 'live-badge is-danger';
            dotCls = 'dot dot-danger';
            label = 'Arsip perlu dicek';
          } else {
            cls = 'live-badge is-warn';
            dotCls = 'dot dot-warn';
            label = 'Data belum diperbarui';
          }
          title = String(k.alasan || '');
        }
        elBadgeFreshness.className = cls;
        elBadgeFreshness.innerHTML = '<i class="' + dotCls + '" aria-hidden="true"></i>' + esc(label);
        if (title) elBadgeFreshness.setAttribute('title', title);
        else elBadgeFreshness.removeAttribute('title');
      }
    }
  }

  // ---- 2. Daftar perlu dicek -----------------------------------------------

  function renderPerluDicek(visible) {
    if (!elListPerlu) return;
    var perlu = visible.filter(function (s) { return s.perlu_dicek; });
    if (elCntPerlu) {
      elCntPerlu.textContent = String(perlu.length);
      elCntPerlu.classList.toggle('is-kritis', perlu.length > 0);
    }

    if (!perlu.length) {
      var msg = visible.length
        ? 'Semua ' + visible.length + ' alat pada filter ini aktif dan baterai normal.'
        : 'Tidak ada alat yang cocok dengan filter ini.';
      elListPerlu.innerHTML = (
        '<p class="aman-bar"><i class="dot dot-ok" aria-hidden="true"></i>' + esc(msg) + '</p>'
      );
      return;
    }

    var detailQs = queryStr({ area: state.area, pt: state.pt });
    var limit = (!state.perluExpanded && perlu.length > 8) ? 8 : perlu.length;
    var items = perlu.slice(0, limit).map(function (s) {
      var masalah = s.masalah || [];
      var kritis = masalah.some(function (m) { return m.kelas === 's-tidak'; });
      var dotCls = kritis ? 'dot-danger' : 'dot-warn';
      var badges = masalah.map(function (m) {
        return '<span class="tag ' + esc(m.kelas) + '">' + esc(m.teks) + '</span>';
      }).join('');

      var waktu = '';
      var sejak = '';
      for (var i = 0; i < masalah.length; i += 1) {
        if (!waktu && masalah[i].waktu) waktu = masalah[i].waktu;
        if (!sejak && masalah[i].sejak) sejak = masalah[i].sejak;
      }
      if (!sejak) sejak = waktu;

      var ketWaktu = waktu
        ? 'terakhir kirim <time>' + esc(waktu) + '</time>'
        : 'belum ada data di arsip';
      if (sejak && sejak !== waktu) {
        ketWaktu += ' · sejak <time>' + esc(sejak) + '</time>';
      }

      var tmatKet = typeof s.tmat_cm === 'number'
        ? 'TMAT <span class="angka">' + fmtNum(s.tmat_cm, 1) + ' cm</span> (' + esc(s.zona_label || NAMA_ZONA[s.zona] || '') + ')'
        : 'TMAT kosong';
      var lokasi = [s.pt, s.region, s.uplink ? String(s.uplink).toUpperCase() : ''].filter(Boolean).join(' · ');
      var safeNetra = safeExternalUrl(s.netra_url);

      return (
        '<li class="isu-item">' +
          '<div class="isu-main">' +
            '<div class="isu-top">' +
              '<button type="button" class="isu-nama" data-open-drawer="' + esc(s.imei) + '">' +
                '<i class="dot ' + dotCls + '" aria-hidden="true"></i>' + esc(s.name) +
              '</button>' +
              badges +
            '</div>' +
            '<p class="isu-meta">' + esc(lokasi) + ' · ' + tmatKet + ' · ' + ketWaktu + '</p>' +
          '</div>' +
          '<div class="isu-actions">' +
            '<a class="btn btn-sm btn-ghost" href="/stasiun/' + esc(s.imei) + detailQs + '">Detail</a>' +
            (safeNetra
              ? '<a class="btn btn-sm btn-ghost" href="' + esc(safeNetra) + '" target="_blank" rel="noopener noreferrer">Netra360 ' + IKON_LUAR + '</a>'
              : '') +
          '</div>' +
        '</li>'
      );
    });
    var moreHtml = '';
    if (perlu.length > 8) {
      moreHtml = (
        '<div class="isu-more-wrap">' +
          '<button type="button" class="btn btn-sm" id="btn-perlu-more" aria-expanded="' + (state.perluExpanded ? 'true' : 'false') + '">' +
            (state.perluExpanded ? 'Ringkas daftar' : ('Tampilkan semua (' + perlu.length + ' alat)')) +
          '</button>' +
        '</div>'
      );
    }
    elListPerlu.innerHTML = '<ul class="isu-list">' + items.join('') + '</ul>' + moreHtml;
  }

  // ---- 3. Matriks 24 jam ---------------------------------------------------

  function renderThead() {
    var table = elTbody ? elTbody.closest('table') : null;
    if (!table) return;
    var thead = table.querySelector('thead');
    var labels = (state.data && state.data.jam_labels) || [];
    if (!thead || !labels.length) return;

    // Bentuk band tanggal
    var bands = [];
    labels.forEach(function (jl) {
      if (!bands.length || bands[bands.length - 1].tanggal !== jl.tanggal) {
        bands.push({ tanggal: jl.tanggal, count: 1 });
      } else {
        bands[bands.length - 1].count += 1;
      }
    });
    var bandHtml = bands.map(function (b) {
      return '<th class="jam" colspan="' + b.count + '">' + esc(b.tanggal) + '</th>';
    }).join('');
    var jamHtml = labels.map(function (jl) {
      return '<th class="jam' + (jl.hari_baru ? ' hari-baru' : '') + '">' + esc(jl.jam) + '</th>';
    }).join('');

    thead.innerHTML = (
      '<tr>' +
        '<th class="alat" rowspan="2" scope="col">Alat</th>' +
        '<th class="status" rowspan="2" scope="col">Status</th>' +
        '<th class="akhir" rowspan="2" scope="col">Terakhir</th>' +
        '<th class="baterai" rowspan="2" scope="col">Baterai</th>' +
        '<th class="jaringan" rowspan="2" scope="col">Jaringan</th>' +
        bandHtml +
      '</tr>' +
      '<tr>' + jamHtml + '</tr>'
    );
  }

  function renderPita24(s, jamLabels) {
    var counts = { kering: 0, ideal: 0, dangkal: 0, kosong: 0 };
    var cellsByHour = {};
    (s.cells || []).forEach(function (c) { cellsByHour[c.h] = c; });
    var ruas = jamLabels.map(function (jl) {
      var c = cellsByHour[jl.iso];
      var z = (c && c.z) ? c.z : 'kosong';
      counts[z] = (counts[z] || 0) + 1;
      return '<span class="' + esc(z) + '"></span>';
    }).join('');
    var bagian = [];
    ['kering', 'dangkal', 'ideal', 'kosong'].forEach(function (k) {
      if (counts[k]) bagian.push(counts[k] + ' ' + NAMA_ZONA[k].toLowerCase());
    });
    var ringkas = '24 jam: ' + bagian.join(', ');
    if (typeof s.hujan_24 === 'number' && s.hujan_24 > 0) {
      ringkas += ' · hujan ' + fmtNum(s.hujan_24, 1) + ' mm';
    }
    return (
      '<div class="pita-24" role="img" aria-label="' + esc(ringkas) + '">' + ruas + '</div>' +
      '<span class="pita-ket">' + esc(ringkas) + '</span>'
    );
  }

  function renderMatriks(visible) {
    if (!elTbody) return;
    var jamLabels = (state.data && state.data.jam_labels) || [];
    if (elCntMatriks) elCntMatriks.textContent = String(visible.length);

    var colspan = jamLabels.length + 5;
    if (!visible.length) {
      elTbody.innerHTML = (
        '<tr><td colspan="' + colspan + '" class="kosong-panel">' +
        'Tidak ada alat yang cocok dengan filter ini.</td></tr>'
      );
      return;
    }

    var groupByPt = (state.sort || 'default') === 'default';
    var detailQs = queryStr({ area: state.area, pt: state.pt });
    var rowsHtml = [];
    var currentPt = null;

    visible.forEach(function (s) {
      if (groupByPt && s.pt !== currentPt) {
        currentPt = s.pt;
        rowsHtml.push(
          '<tr class="grup"><th colspan="' + colspan + '" scope="rowgroup">' +
          'PT ' + esc(currentPt || 'Tanpa PT') + '</th></tr>'
        );
      }

      var z = s.zona || 'kosong';
      var up = s.uplink ? String(s.uplink).toUpperCase() : 'Sambungan tidak tercatat';
      var ket;
      if (s.terakhir && typeof s.tmat_cm === 'number') {
        ket = '<b>' + esc(up) + '</b> · ' + esc(s.zona_label || NAMA_ZONA[z] || '') + ' · ' + esc(s.terakhir_jam || '') + '&nbsp;WIB';
      } else if (s.terakhir) {
        ket = '<b>' + esc(up) + '</b> · angka kosong · ' + esc(s.terakhir_jam || '') + '&nbsp;WIB';
      } else {
        ket = '<b>' + esc(up) + '</b> · belum pernah kirim';
      }

      var perhatianHtml = '';
      if (s.perhatian && s.perhatian.length) {
        perhatianHtml = '<span class="perhatian-row">' + s.perhatian.map(function (p) {
          return '<span class="tag tag-info" title="' + esc(p.sejak ? 'Sejak ' + p.sejak : p.teks) + '">' + esc(p.teks) + '</span>';
        }).join('') + '</span>';
      }

      var selStatus = s.status_kelas === 's-aktif'
        ? '<span class="st-tenang"><i class="dot dot-ok" aria-hidden="true"></i>' + esc(s.status) + '</span>'
        : '<span class="tag ' + esc(s.status_kelas) + '">' + esc(s.status) + '</span>';

      var selBaterai = (s.batt_kelas === 's-aktif' || !s.batt_kelas)
        ? '<span class="val-tenang">' + fmtNum(s.batt_soc, 0) + '%</span><span class="sub-val">' + esc(s.batt_label || '–') + '</span>'
        : '<span class="tag ' + esc(s.batt_kelas) + '">' + fmtNum(s.batt_soc, 0) + '%</span><span class="sub-val">' + esc(s.batt_label || '') + '</span>';

      var selJaringan = (s.sinyal_kelas === 's-aktif' || !s.sinyal_kelas)
        ? '<span class="val-tenang">' + fmtNum(s.rtt_ms, 0) + ' ms</span><span class="sub-val">' + esc(s.sinyal_label || '–') + '</span>'
        : '<span class="tag ' + esc(s.sinyal_kelas) + '">' + fmtNum(s.rtt_ms, 0) + ' ms</span><span class="sub-val">' + esc(s.sinyal_label || '') + '</span>';

      var cellsByHour = {};
      (s.cells || []).forEach(function (c) { cellsByHour[c.h] = c; });

      var cellHtml = jamLabels.map(function (jl) {
        var c = cellsByHour[jl.iso];
        var cz = (c && c.z) ? c.z : 'kosong';
        var val = (c && typeof c.t === 'number') ? fmtNum(c.t, 1) : '–';
        return (
          '<td class="jam v ' + esc(cz) + (jl.hari_baru ? ' hari-baru' : '') + '" ' +
          'tabindex="0" data-imei="' + esc(s.imei) + '" data-h="' + esc(jl.iso) + '">' +
          val + '</td>'
        );
      }).join('');

      var pita = renderPita24(s, jamLabels);

      rowsHtml.push(
        '<tr class="baris-alat">' +
          '<th class="alat" scope="row">' +
            '<a class="nama" href="/stasiun/' + esc(s.imei) + detailQs + '" data-open-drawer="' + esc(s.imei) + '">' + esc(s.name) + '</a>' +
            '<span class="lokasi">' + ket + '</span>' +
            perhatianHtml +
          '</th>' +
          '<td class="status">' + selStatus + '<span class="sub-val">' + esc(s.lama || '') + '</span></td>' +
          '<td class="akhir v ' + esc(z) + '" data-label="TMAT terakhir">' + fmtNum(s.tmat_cm, 1) + '</td>' +
          '<td class="baterai" data-label="Baterai">' + selBaterai + '</td>' +
          '<td class="jaringan" data-label="Jaringan">' + selJaringan + '</td>' +
          '<td class="pita-sel">' + pita + '</td>' +
          cellHtml +
        '</tr>'
      );
    });

    elTbody.innerHTML = rowsHtml.join('');
  }

  function resetAllFilters() {
    state.search = '';
    state.area = '';
    state.pt = '';
    state.status = '';
    state.zona = '';
    state.uplink = '';
    state.sort = 'default';
    state.hanyaMasalah = false;
    state.perhatian = '';
    state.perluExpanded = false;
    rebuildPtOptions();
    renderAll();
  }

  function renderActiveFilters(visibleLen, totalLen) {
    var advCount = 0;
    if (state.status) advCount += 1;
    if (state.zona) advCount += 1;
    if (state.uplink) advCount += 1;
    if (state.sort && state.sort !== 'default') advCount += 1;
    if (elFilterMoreCnt) {
      elFilterMoreCnt.textContent = String(advCount);
      elFilterMoreCnt.hidden = advCount === 0;
    }

    if (!elActiveFilters) return;
    var pills = [];
    if (state.search) pills.push({ key: 'search', label: 'Cari: ' + state.search });
    if (state.area) pills.push({ key: 'area', label: 'Area: ' + state.area });
    if (state.pt) pills.push({ key: 'pt', label: 'PT: ' + state.pt });
    if (state.hanyaMasalah) pills.push({ key: 'masalah', label: 'Hanya perlu dicek' });
    if (state.status) pills.push({ key: 'status', label: 'Status: ' + state.status });
    if (state.zona) pills.push({ key: 'zona', label: 'Zona: ' + (NAMA_ZONA[state.zona] || state.zona) });
    if (state.uplink) pills.push({ key: 'uplink', label: 'Sambungan: ' + state.uplink.toUpperCase() });
    if (state.perhatian) {
      var pLabel = state.perhatian.replace(/-/g, ' ');
      pills.push({ key: 'perhatian', label: 'Perhatian: ' + pLabel });
    }
    if (state.sort && state.sort !== 'default') {
      var sortOpt = elSort && elSort.options ? elSort.options[elSort.selectedIndex] : null;
      pills.push({ key: 'sort', label: 'Urut: ' + (sortOpt ? sortOpt.text : state.sort) });
    }

    if (!pills.length) {
      elActiveFilters.hidden = true;
      elActiveFilters.innerHTML = '';
      return;
    }
    var html = [
      '<span class="filter-count">Menampilkan ' + visibleLen + ' dari ' + totalLen + ' alat</span>'
    ];
    pills.forEach(function (p) {
      html.push(
        '<span class="filter-pill">' + esc(p.label) +
        '<button type="button" class="filter-pill-x" data-clear-filter="' + esc(p.key) + '" aria-label="Hapus filter ' + esc(p.label) + '">×</button>' +
        '</span>'
      );
    });
    html.push('<button type="button" class="btn btn-sm btn-ghost" data-clear-filter="all">Hapus semua</button>');
    elActiveFilters.innerHTML = html.join('');
    elActiveFilters.hidden = false;
  }

  function renderAll() {
    var all = (state.data && state.data.stations) || [];
    var scoped = all.filter(matchesBaseScope);
    var visible = sortStations(all.filter(matchesFullFilter));
    updateOverview(scoped);
    renderPerluDicek(visible);
    renderMatriks(visible);
    syncFilterControls();
    renderActiveFilters(visible.length, all.length);
    syncUrlAndLinks();
    syncHeaderAndFreshness(visible.length);
    if (state.waOpen) {
      rebuildWaPtOptions();
      renderWaPreview();
    }
  }

  // ---- 4. Tooltip sel matriks 24 jam ---------------------------------------

  function hideTip() {
    state.pinnedCellKey = '';
    if (state.activeTipTd) {
      state.activeTipTd.removeAttribute('aria-describedby');
      state.activeTipTd = null;
    }
    if (elMatriksTip) {
      elMatriksTip.classList.remove('is-pinned');
      elMatriksTip.hidden = true;
    }
  }

  function positionTip(anchorX, anchorY) {
    if (!elMatriksTip) return;
    elMatriksTip.style.position = 'fixed';
    elMatriksTip.style.left = '0px';
    elMatriksTip.style.top = '0px';
    var w = elMatriksTip.offsetWidth || 220;
    var h = elMatriksTip.offsetHeight || 130;
    var pad = 10;
    var vw = window.innerWidth;
    var vh = window.innerHeight;
    var left = anchorX + 14;
    if (left + w > vw - pad) left = anchorX - w - 14;
    if (left < pad) left = pad;
    var top = anchorY + 14;
    if (top + h > vh - pad) top = anchorY - h - 14;
    if (top < pad) top = pad;
    elMatriksTip.style.left = Math.round(left) + 'px';
    elMatriksTip.style.top = Math.round(top) + 'px';
  }

  function showCellTip(td, clientX, clientY) {
    if (!elMatriksTip || !td) return;
    var imei = td.dataset.imei;
    var hourIso = td.dataset.h;
    var entry = cellIndex[imei + '|' + hourIso];
    var st = entry ? entry.station : null;
    var c = entry ? entry.cell : null;
    var jl = entry ? entry.label : jamLabelMap[hourIso];

    var name = st ? st.name : imei;
    var waktuStr = jl ? (jl.singkat || (jl.tanggal + ' ' + jl.jam + ' WIB')) : hourIso;
    var z = (c && c.z) ? c.z : 'kosong';
    var zLabel = NAMA_ZONA[z] || z;
    var tmatStr = (c && typeof c.t === 'number') ? fmtNum(c.t, 1) + ' cm (' + zLabel + ')' : 'Tanpa angka';
    var rainStr = (c && typeof c.r === 'number') ? fmtNum(c.r, 1) + ' mm' : '–';
    var soilStr = (c && typeof c.s === 'number') ? fmtNum(c.s, 1) + '%' : '–';
    var battStr = (c && typeof c.b === 'number') ? fmtNum(c.b, 0) + '%' : '–';
    var rttStr = (c && typeof c.n === 'number') ? fmtNum(c.n, 0) + ' ms' : '–';

    if (state.activeTipTd && state.activeTipTd !== td) {
      state.activeTipTd.removeAttribute('aria-describedby');
    }
    state.activeTipTd = td;
    td.setAttribute('aria-describedby', 'matriks-tip');

    var isPinned = state.pinnedCellKey === (imei + '|' + hourIso);
    var footHtml = isPinned
      ? '<div class="tip-foot"><button type="button" class="btn btn-sm" data-tip-drawer="' + esc(imei) + '">Ringkasan alat</button></div>'
      : '';

    elMatriksTip.innerHTML = (
      '<div class="tip-head"><b>' + esc(name) + '</b><span>' + esc(waktuStr) + '</span></div>' +
      '<dl class="tip-grid">' +
        '<dt>TMAT</dt><dd>' + esc(tmatStr) + '</dd>' +
        '<dt>Hujan</dt><dd>' + esc(rainStr) + '</dd>' +
        '<dt>Kelembapan</dt><dd>' + esc(soilStr) + '</dd>' +
        '<dt>Baterai</dt><dd>' + esc(battStr) + '</dd>' +
        '<dt>Jaringan</dt><dd>' + esc(rttStr) + '</dd>' +
      '</dl>' +
      footHtml
    );
    elMatriksTip.classList.toggle('is-pinned', isPinned);
    elMatriksTip.hidden = false;
    var x = clientX;
    var y = clientY;
    if (typeof x !== 'number' || typeof y !== 'number') {
      var rect = td.getBoundingClientRect();
      x = rect.left + rect.width / 2;
      y = rect.bottom;
    }
    positionTip(x, y);
  }

  if (elTbody && elMatriksTip) {
    elTbody.addEventListener('mouseover', function (e) {
      if (state.pinnedCellKey) return;
      var td = e.target.closest('td.jam[data-imei][data-h]');
      if (!td) {
        hideTip();
        return;
      }
      showCellTip(td, e.clientX, e.clientY);
    });
    elTbody.addEventListener('mousemove', function (e) {
      if (state.pinnedCellKey) return;
      var td = e.target.closest('td.jam[data-imei][data-h]');
      if (!td) return;
      if (elMatriksTip.hidden) showCellTip(td, e.clientX, e.clientY);
      else positionTip(e.clientX, e.clientY);
    });
    elTbody.addEventListener('mouseleave', function () {
      if (!state.pinnedCellKey) hideTip();
    });
    elTbody.addEventListener('focusin', function (e) {
      if (state.pinnedCellKey) return;
      var td = e.target.closest('td.jam[data-imei][data-h]');
      if (!td) return;
      showCellTip(td);
    });
    elTbody.addEventListener('focusout', function () {
      if (!state.pinnedCellKey) hideTip();
    });
    elTbody.addEventListener('click', function (e) {
      var td = e.target.closest('td.jam[data-imei][data-h]');
      if (!td) return;
      var key = td.dataset.imei + '|' + td.dataset.h;
      if (state.pinnedCellKey === key) {
        hideTip();
      } else {
        state.pinnedCellKey = key;
        showCellTip(td, e.clientX, e.clientY);
      }
    });
    elTbody.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      var td = e.target.closest('td.jam[data-imei][data-h]');
      if (!td) return;
      e.preventDefault();
      var key = td.dataset.imei + '|' + td.dataset.h;
      if (state.pinnedCellKey === key) {
        hideTip();
      } else {
        state.pinnedCellKey = key;
        showCellTip(td);
      }
    });
    elMatriksTip.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-tip-drawer]');
      if (!btn) return;
      var imei = btn.dataset.tipDrawer;
      hideTip();
      if (imei) openDrawer(imei);
    });
    document.addEventListener('click', function (e) {
      if (!state.pinnedCellKey) return;
      if (e.target.closest('td.jam[data-imei][data-h]') || e.target.closest('#matriks-tip')) return;
      hideTip();
    });
    window.addEventListener('scroll', function () {
      if (!elMatriksTip.hidden) hideTip();
    }, { passive: true });
  }

  // ---- 5. Panel samping cepat stasiun (drawer) -----------------------------

  function renderMiniChart(container, payload) {
    if (!container) return;
    var rows = (payload && payload.rows) || [];
    if (!rows.length) {
      container.innerHTML = '<p class="empty-state">Belum ada data 3 hari terakhir.</p>';
      return;
    }

    var aturan = (payload && payload.aturan) || (state.data && state.data.aturan) || {};
    var batasKering = typeof aturan.tmat_kering_batas === 'number' ? aturan.tmat_kering_batas : -40;
    var batasDangkal = typeof aturan.tmat_dangkal_batas === 'number' ? aturan.tmat_dangkal_batas : -10;

    var W = 500;
    var H = 190;
    var pad = { kiri: 42, kanan: 16, atas: 16, bawah: 26 };
    var plotW = W - pad.kiri - pad.kanan;
    var plotH = H - pad.atas - pad.bawah;
    var rainH = Math.round(plotH * 0.30);
    var tmatTop = pad.atas;
    var tmatH = plotH;
    var rainBot = pad.atas + plotH;

    var t0 = rows[0][0];
    var t1 = rows[rows.length - 1][0];
    if (t1 <= t0) t1 = t0 + 3600000;

    var rainVals = rows.map(function (r) { return r[2]; }).filter(function (v) { return typeof v === 'number'; });
    var maxRain = rainVals.length ? Math.max.apply(null, rainVals) : 0;
    var rainTarget = maxRain * 1.05;
    var rainHi = rainTarget <= 5 ? 5 : (rainTarget <= 50 ? Math.ceil(rainTarget / 5) * 5 : Math.ceil(rainTarget / 10) * 10);

    var tmatVals = rows.map(function (r) { return r[1]; }).filter(function (v) { return typeof v === 'number'; });
    var lantai = Math.min(-40, Math.floor(batasKering / 10) * 10);
    var minData = tmatVals.length ? Math.min.apply(null, tmatVals) : lantai;
    var maxData = tmatVals.length ? Math.max.apply(null, tmatVals) : 10;
    var tmatHi = Math.max(10, Math.ceil(maxData / 10) * 10);
    var tmatLo = Math.min(lantai, Math.floor(minData / 10) * 10);
    if (maxRain > 0 && tmatVals.length) {
      var fraksiBawah = 0.35;
      var needLo = (minData - fraksiBawah * tmatHi) / (1 - fraksiBawah);
      var loAman = Math.floor(needLo / 10) * 10;
      if (loAman < tmatLo) tmatLo = loAman;
    }
    var tmatSpan = tmatHi - tmatLo || 1;

    var xOf = function (t) { return pad.kiri + ((t - t0) / (t1 - t0)) * plotW; };
    var yTmat = function (v) { return tmatTop + ((tmatHi - Math.max(tmatLo, Math.min(tmatHi, v))) / tmatSpan) * tmatH; };
    var yRain = function (v) { return rainBot - (Math.max(0, Math.min(rainHi, v)) / rainHi) * rainH; };

    var cGrid = cssVar('--grid-line', '#EDF0F0');
    var cMuted = cssVar('--muted', '#5A6B70');
    var cTmat = cssVar('--seri-tmat', '#090B0C');
    var cHujan = cssVar('--seri-hujan', '#0084CC');
    var cDry = cssVar('--dry', '#B43C09');
    var cWet = cssVar('--wet', '#1D4ED8');
    var cCard = cssVar('--bg-card', '#FFFFFF');

    var svg = svgEl('svg', {
      viewBox: '0 0 ' + W + ' ' + H,
      class: 'mini-svg',
      role: 'img',
      'aria-label': 'Grafik TMAT dan curah hujan 3 hari terakhir'
    });

    // Kisi horizontal (kelipatan 10 cm bila <= 50 cm, else 20 cm agar tetap lega di tinggi 190px)
    var stepMini = tmatSpan <= 50 ? 10 : (tmatSpan <= 120 ? 20 : Math.ceil(tmatSpan / 4 / 10) * 10);
    var miniTicks = [];
    for (var mv = tmatLo; mv <= tmatHi; mv += stepMini) miniTicks.push(mv);
    if (miniTicks[miniTicks.length - 1] !== tmatHi) miniTicks.push(tmatHi);
    miniTicks.forEach(function (v) {
      var y = yTmat(v);
      svg.appendChild(svgEl('line', {
        x1: pad.kiri, x2: W - pad.kanan, y1: y.toFixed(1), y2: y.toFixed(1),
        stroke: cGrid, 'stroke-width': 1
      }));
      svg.appendChild(svgEl('text', {
        x: pad.kiri - 6, y: (y + 3.5).toFixed(1), 'text-anchor': 'end',
        fill: cMuted, 'font-size': 10, 'font-family': 'JetBrains Mono, monospace'
      }, fmtNum(v, 0)));
    });

    // Ambang KPN
    if (batasDangkal <= tmatHi && batasDangkal >= tmatLo) {
      var yD = yTmat(batasDangkal);
      svg.appendChild(svgEl('line', {
        x1: pad.kiri, x2: W - pad.kanan, y1: yD.toFixed(1), y2: yD.toFixed(1),
        stroke: cWet, 'stroke-width': 1, 'stroke-dasharray': '4 3', opacity: 0.75
      }));
      svg.appendChild(svgEl('text', {
        x: W - pad.kanan - 2, y: (yD - 3).toFixed(1), 'text-anchor': 'end',
        fill: cWet, 'font-size': 9.5, 'font-weight': 600,
        stroke: cCard, 'stroke-width': 2.5, 'paint-order': 'stroke'
      }, fmtNum(batasDangkal, 0) + ' cm dangkal'));
    }
    if (batasKering <= tmatHi && batasKering >= tmatLo) {
      var yK = yTmat(batasKering);
      svg.appendChild(svgEl('line', {
        x1: pad.kiri, x2: W - pad.kanan, y1: yK.toFixed(1), y2: yK.toFixed(1),
        stroke: cDry, 'stroke-width': 1, 'stroke-dasharray': '4 3', opacity: 0.75
      }));
      svg.appendChild(svgEl('text', {
        x: W - pad.kanan - 2, y: (yK - 3).toFixed(1), 'text-anchor': 'end',
        fill: cDry, 'font-size': 9.5, 'font-weight': 600,
        stroke: cCard, 'stroke-width': 2.5, 'paint-order': 'stroke'
      }, fmtNum(batasKering, 0) + ' cm kering'));
    }

    // Batang hujan
    var stepW = plotW / Math.max(1, (t1 - t0) / 3600000);
    var bw = Math.max(2.5, Math.min(8, stepW * 0.78));
    rows.forEach(function (r) {
      if (typeof r[2] !== 'number' || r[2] <= 0) return;
      var x = xOf(r[0]);
      var bh = Math.max(2.5, rainBot - yRain(r[2]));
      var by = rainBot - bh;
      svg.appendChild(svgEl('rect', {
        x: (x - bw / 2).toFixed(1), y: by.toFixed(1),
        width: bw.toFixed(1), height: bh.toFixed(1),
        fill: cHujan, rx: 1, opacity: 0.88
      }));
    });

    // Garis dasar hujan
    svg.appendChild(svgEl('line', {
      x1: pad.kiri, x2: W - pad.kanan, y1: rainBot.toFixed(1), y2: rainBot.toFixed(1),
      stroke: cGrid, 'stroke-width': 1
    }));

    // Kurva TMAT dengan pemutusan saat celah > 90 menit
    var runs = [];
    var run = [];
    var gapMs = 90 * 60000;
    rows.forEach(function (r) {
      if (typeof r[1] !== 'number') return;
      if (run.length && r[0] - run[run.length - 1][0] > gapMs) {
        runs.push(run);
        run = [];
      }
      run.push(r);
    });
    if (run.length) runs.push(run);
    runs.forEach(function (seg) {
      var d = seg.map(function (r, idx) {
        return (idx ? 'L' : 'M') + xOf(r[0]).toFixed(1) + ',' + yTmat(r[1]).toFixed(1);
      }).join(' ');
      svg.appendChild(svgEl('path', {
        d: d, fill: 'none', stroke: cTmat, 'stroke-width': 1.8,
        'stroke-linejoin': 'round', 'stroke-linecap': 'round'
      }));
    });

    // Label sumbu waktu awal, tengah, akhir
    [
      { t: t0, x: pad.kiri, anchor: 'start' },
      { t: (t0 + t1) / 2, x: pad.kiri + plotW / 2, anchor: 'middle' },
      { t: t1, x: W - pad.kanan, anchor: 'end' }
    ].forEach(function (tk) {
      var w = bagianWib(tk.t);
      svg.appendChild(svgEl('text', {
        x: tk.x.toFixed(1), y: H - 8, 'text-anchor': tk.anchor,
        fill: cMuted, 'font-size': 10, 'font-family': 'JetBrains Mono, monospace'
      }, w.hari + ' ' + w.bulan + ' ' + w.jam));
    });

    container.innerHTML = '';
    container.appendChild(svg);
  }

  function renderDrawerContent(payload) {
    if (!drawerBody) return;
    var st = (payload && payload.station) || {};
    var status = (payload && payload.status) || {};
    var akhir = (payload && payload.terakhir) || {};
    var masalah = (payload && payload.masalah) || [];
    var perhatian = (payload && payload.perhatian) || [];
    var rows = (payload && payload.rows) || [];

    var badges = [];
    var hasUploadIssue = masalah.some(function (m) {
      return m.kategori === 'tidak-upload';
    });
    if (status.label && (status.kelas === 's-aktif' || !hasUploadIssue)) {
      badges.push('<span class="tag ' + esc(status.kelas || '') + '">' + esc(status.label) + (status.lama ? ' · ' + esc(status.lama) : '') + '</span>');
    }
    masalah.forEach(function (m) {
      badges.push('<span class="tag ' + esc(m.kelas || 's-tidak') + '">' + esc(m.teks) + '</span>');
    });
    perhatian.forEach(function (p) {
      badges.push('<span class="tag tag-info">' + esc(p.teks) + '</span>');
    });

    var tmatVals = rows.map(function (r) { return r[1]; }).filter(function (v) { return typeof v === 'number'; });
    var totalHujan = rows.reduce(function (acc, r) {
      return acc + (typeof r[2] === 'number' && r[2] > 0 ? r[2] : 0);
    }, 0);
    var tmatMin = tmatVals.length ? fmtNum(Math.min.apply(null, tmatVals), 1) + ' cm' : '–';
    var tmatMax = tmatVals.length ? fmtNum(Math.max.apply(null, tmatVals), 1) + ' cm' : '–';

    var z = akhir.zona || 'kosong';
    var tmatVal = typeof akhir.tmat_cm === 'number' ? fmtNum(akhir.tmat_cm, 1) + ' cm' : '–';
    var battVal = typeof akhir.batt_soc === 'number' ? fmtNum(akhir.batt_soc, 0) + '%' : '–';
    var rttVal = typeof akhir.rtt_ms === 'number' ? fmtNum(akhir.rtt_ms, 0) + ' ms' : '–';
    var waktuAkhir = akhir.waktu_label || (akhir.hour_iso ? akhir.hour_iso : '–');
    var battSub = [
      akhir.batt_label || '',
      typeof akhir.batt_v === 'number' ? fmtNum(akhir.batt_v, 2) + ' V' : '',
      typeof akhir.batt_temp === 'number' ? fmtNum(akhir.batt_temp, 1) + ' °C' : ''
    ].filter(Boolean).join(' · ') || '–';
    var sigSub = [
      akhir.sinyal_label || '',
      st.uplink ? String(st.uplink).toUpperCase() : ''
    ].filter(Boolean).join(' · ') || '–';

    drawerBody.innerHTML = (
      '<div class="drawer-badges">' + badges.join('') + '</div>' +
      '<dl class="drawer-kpis">' +
        '<div><dt>TMAT terakhir</dt><dd class="angka">' + esc(tmatVal) + '</dd><small>' + esc(NAMA_ZONA[z] || '') + '</small></div>' +
        '<div><dt>Terakhir kirim</dt><dd>' + esc(status.lama || '–') + '</dd><small>' + esc(waktuAkhir) + '</small></div>' +
        '<div><dt>Baterai</dt><dd class="angka">' + esc(battVal) + '</dd><small>' + esc(battSub) + '</small></div>' +
        '<div><dt>Jaringan</dt><dd class="angka">' + esc(rttVal) + '</dd><small>' + esc(sigSub) + '</small></div>' +
      '</dl>' +
      '<div class="drawer-section">' +
        '<h3 class="drawer-sec-title">Tren 3 hari terakhir</h3>' +
        '<div class="drawer-chart-wrap" id="drawer-chart-wrap"></div>' +
        '<p class="drawer-summary">' +
          'Rentang TMAT ' + esc(tmatMin) + ' sampai ' + esc(tmatMax) +
          ' · Hujan total ' + fmtNum(totalHujan, 1) + ' mm · ' + rows.length + ' jam terbaca.' +
        '</p>' +
      '</div>'
    );
    renderMiniChart(document.getElementById('drawer-chart-wrap'), payload);
  }

  function loadDrawerStation(imei) {
    if (state.drawerAbortCtrl) {
      try { state.drawerAbortCtrl.abort(); } catch (e) { /* abaikan */ }
      state.drawerAbortCtrl = null;
    }
    var cached = state.drawerCache[imei];
    if (cached) {
      state.drawerData = cached;
      renderDrawerContent(cached);
      return;
    }
    if (drawerBody) {
      drawerBody.setAttribute('aria-busy', 'true');
      drawerBody.innerHTML = (
        '<div class="skeleton-kpis" aria-label="Memuat ringkasan stasiun">' +
          '<div class="skeleton skeleton-kpi"></div>' +
          '<div class="skeleton skeleton-kpi"></div>' +
          '<div class="skeleton skeleton-kpi"></div>' +
          '<div class="skeleton skeleton-kpi"></div>' +
        '</div>' +
        '<div class="skeleton skeleton-chart"></div>'
      );
    }
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    state.drawerAbortCtrl = ctrl;
    var fetchOpts = { headers: { Accept: 'application/json' } };
    if (ctrl) fetchOpts.signal = ctrl.signal;
    fetch('/api/stasiun/' + encodeURIComponent(imei) + '.json?hari=3&_=' + Date.now(), fetchOpts)
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (json) {
        if (state.drawerAbortCtrl === ctrl) state.drawerAbortCtrl = null;
        state.drawerCache[imei] = json;
        if (!state.drawerOpen || state.drawerImei !== imei) return;
        state.drawerData = json;
        if (json.station) {
          if (drawerTitle && json.station.name) drawerTitle.textContent = json.station.name;
          if (drawerNetraLink) {
            var safeNetra = safeExternalUrl(json.station.netra_url);
            if (safeNetra) {
              drawerNetraLink.setAttribute('href', safeNetra);
              drawerNetraLink.hidden = false;
            } else {
              drawerNetraLink.hidden = true;
            }
          }
        }
        if (drawerBody) drawerBody.removeAttribute('aria-busy');
        renderDrawerContent(json);
      })
      .catch(function (err) {
        if (err && err.name === 'AbortError') return;
        if (state.drawerAbortCtrl === ctrl) state.drawerAbortCtrl = null;
        if (!state.drawerOpen || state.drawerImei !== imei) return;
        if (drawerBody) {
          drawerBody.removeAttribute('aria-busy');
          drawerBody.innerHTML = (
            '<div class="empty-state">' +
              '<p>Gagal memuat rincian alat dari server.</p>' +
              '<button type="button" class="btn btn-sm" id="drawer-retry">Coba lagi</button>' +
            '</div>'
          );
          var retry = document.getElementById('drawer-retry');
          if (retry) retry.addEventListener('click', function () { loadDrawerStation(imei); });
        }
      });
  }

  function openDrawer(imei) {
    if (!drawerOverlay || !drawerEl || !imei) return;
    hideTip();
    state.drawerLastFocus = document.activeElement;
    state.drawerOpen = true;
    state.drawerImei = imei;
    state.drawerData = null;

    var stations = (state.data && state.data.stations) || [];
    var st = stations.find(function (x) { return x.imei === imei; }) || { imei: imei, name: imei };
    if (drawerTitle) drawerTitle.textContent = st.name || imei;
    if (drawerSub) {
      var parts = [st.pt, st.estate, st.block, st.region, st.imei].filter(function (v) { return v && v !== '-'; });
      drawerSub.textContent = parts.join(' · ');
    }
    if (drawerDetailLink) {
      drawerDetailLink.setAttribute('href', '/stasiun/' + encodeURIComponent(imei) + queryStr({ area: state.area, pt: state.pt }));
    }
    if (drawerNetraLink) {
      var safeStNetra = safeExternalUrl(st.netra_url);
      if (safeStNetra) {
        drawerNetraLink.setAttribute('href', safeStNetra);
        drawerNetraLink.hidden = false;
      } else {
        drawerNetraLink.hidden = true;
      }
    }

    drawerOverlay.hidden = false;
    document.body.classList.add('drawer-open');
    syncOverlayLock();
    setTimeout(function () {
      if (drawerClose) drawerClose.focus();
      else drawerEl.focus();
    }, 10);
    loadDrawerStation(imei);
  }

  function closeDrawer() {
    if (!drawerOverlay || !state.drawerOpen) return;
    if (state.drawerAbortCtrl) {
      try { state.drawerAbortCtrl.abort(); } catch (e) { /* abaikan */ }
      state.drawerAbortCtrl = null;
    }
    state.drawerOpen = false;
    state.drawerImei = '';
    state.drawerData = null;
    drawerOverlay.hidden = true;
    document.body.classList.remove('drawer-open');
    syncOverlayLock();
    if (state.drawerLastFocus && typeof state.drawerLastFocus.focus === 'function') {
      state.drawerLastFocus.focus();
    }
    state.drawerLastFocus = null;
  }

  if (drawerClose) drawerClose.addEventListener('click', closeDrawer);
  if (drawerOverlay) {
    drawerOverlay.addEventListener('click', function (e) {
      if (e.target === drawerOverlay) closeDrawer();
    });
  }
  if (drawerEl) {
    drawerEl.addEventListener('keydown', function (e) {
      if (e.key === 'Tab') trapFocus(e, drawerEl);
    });
  }

  // ---- 6. Modal pratinjau dan salin WhatsApp -------------------------------

  var WA_AREA_PREFIX = '__area__:';

  function rebuildWaPtOptions() {
    if (!waPtSelect) return;
    var paket = (state.data && state.data.paket_wa) || {};
    var perArea = paket.per_area || [];
    var perPt = paket.per_pt || [];
    var html = ['<option value="">Semua PT</option>'];

    var areaTarget = (state.waPt && state.waPt.indexOf(WA_AREA_PREFIX) === 0)
      ? state.waPt.slice(WA_AREA_PREFIX.length)
      : '';
    var hasSelectedArea = Boolean(areaTarget && perArea.some(function (x) { return x.area === areaTarget; }));
    var hasSelectedPt = Boolean(state.waPt && !areaTarget && perPt.some(function (x) { return x.pt === state.waPt; }));

    if (perArea.length || (areaTarget && !hasSelectedArea)) {
      html.push('<optgroup label="Per area">');
      if (areaTarget && !hasSelectedArea) {
        html.push('<option value="' + esc(WA_AREA_PREFIX + areaTarget) + '">Area ' + esc(areaTarget) + ' (semua aman)</option>');
      }
      perArea.forEach(function (item) {
        var nm = String(item.area || '').trim();
        var nPerlu = typeof item.jumlah_perlu === 'number' ? item.jumlah_perlu : 0;
        var nPulih = typeof item.jumlah_pulih === 'number' ? item.jumlah_pulih : 0;
        var rincian = '';
        if (nPerlu > 0 && nPulih > 0) {
          rincian = nPerlu + ' perlu dicek, ' + nPulih + ' pulih dari ' + item.total + ' alat';
        } else if (nPulih > 0) {
          rincian = nPulih + ' kembali normal dari ' + item.total + ' alat';
        } else if (typeof item.jumlah_perlu === 'number') {
          rincian = nPerlu + ' perlu dicek dari ' + item.total + ' alat';
        } else {
          rincian = String(item.total);
        }
        var lbl = 'Area ' + nm + ' (' + rincian + ')';
        html.push('<option value="' + esc(WA_AREA_PREFIX + nm) + '">' + esc(lbl) + '</option>');
      });
      html.push('</optgroup>');
    }

    if (perPt.length || (state.waPt && !areaTarget && !hasSelectedPt)) {
      html.push('<optgroup label="Per PT">');
      if (state.waPt && !areaTarget && !hasSelectedPt) {
        var labelAman = /^PT\s+/i.test(state.waPt) ? state.waPt : 'PT ' + state.waPt;
        html.push('<option value="' + esc(state.waPt) + '">' + esc(labelAman) + ' (semua aman)</option>');
      }
      perPt.forEach(function (item) {
        var nama = String(item.pt || '').trim();
        var labelPt = /^PT\s+/i.test(nama) ? nama : 'PT ' + nama;
        var nPerlu = typeof item.jumlah_perlu === 'number' ? item.jumlah_perlu : 0;
        var nPulih = typeof item.jumlah_pulih === 'number' ? item.jumlah_pulih : 0;
        var label = '';
        if (nPerlu > 0 && nPulih > 0) {
          label = labelPt + ' (' + nPerlu + ' perlu dicek, ' + nPulih + ' pulih dari ' + item.total + ' alat)';
        } else if (nPulih > 0) {
          label = labelPt + ' (' + nPulih + ' kembali normal dari ' + item.total + ' alat)';
        } else if (typeof item.jumlah_perlu === 'number') {
          label = labelPt + ' (' + nPerlu + ' perlu dicek dari ' + item.total + ' alat)';
        } else {
          label = nama + ' (' + item.total + ')';
        }
        html.push('<option value="' + esc(item.pt) + '">' + esc(label) + '</option>');
      });
      html.push('</optgroup>');
    }

    waPtSelect.innerHTML = html.join('');
    var valid = !state.waPt || hasSelectedArea || hasSelectedPt ||
      (areaTarget && areaTarget === state.area) ||
      (!areaTarget && state.waPt === state.pt);
    if (!valid) state.waPt = '';
    waPtSelect.value = state.waPt;
  }

  function getWaText(kat, target) {
    var paket = (state.data && state.data.paket_wa) || {};
    var key = String(kat || 'semua').replace(/-/g, '_');
    if (target && String(target).indexOf(WA_AREA_PREFIX) === 0) {
      var areaName = String(target).slice(WA_AREA_PREFIX.length);
      var perArea = paket.per_area || [];
      var foundArea = perArea.find(function (item) { return item.area === areaName; });
      return foundArea ? (foundArea[key] || '') : '';
    }
    if (target) {
      var perPt = paket.per_pt || [];
      var found = perPt.find(function (item) { return item.pt === target; });
      return found ? (found[key] || '') : '';
    }
    return paket[key] || '';
  }

  function renderWaPreview() {
    var text = getWaText(state.waKat, state.waPt);
    if (waKatTabs) {
      waKatTabs.querySelectorAll('[data-wa-kat]').forEach(function (btn) {
        var active = btn.dataset.waKat === state.waKat;
        btn.classList.toggle('is-active', active);
        btn.setAttribute('aria-selected', active ? 'true' : 'false');
        btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
    }
    if (waPreview) {
      var isInput = waPreview.tagName === 'TEXTAREA' || waPreview.tagName === 'INPUT';
      var shown = text || 'Semua alat pada pilihan ini dalam kondisi aman. Tidak ada pesan yang perlu dikirim.';
      if (isInput) waPreview.value = shown;
      else waPreview.textContent = shown;
    }
    if (waCopyBtn) {
      waCopyBtn.disabled = !text;
    }
    if (waCopyStatus) waCopyStatus.textContent = '';
  }

  function openWaModal() {
    if (!waOverlay || !waModal) return;
    closeMobileSidebar();
    state.waLastFocus = document.activeElement;
    state.waOpen = true;
    var paket = (state.data && state.data.paket_wa) || {};
    var perPt = paket.per_pt || [];
    var perArea = paket.per_area || [];
    if (state.pt) {
      state.waPt = state.pt;
    } else if (state.area) {
      state.waPt = WA_AREA_PREFIX + state.area;
    } else if (state.waPt && state.waPt.indexOf(WA_AREA_PREFIX) === 0) {
      var curArea = state.waPt.slice(WA_AREA_PREFIX.length);
      if (!perArea.some(function (x) { return x.area === curArea; })) state.waPt = '';
    } else if (!perPt.some(function (x) { return x.pt === state.waPt; })) {
      state.waPt = '';
    }
    rebuildWaPtOptions();
    renderWaPreview();
    waOverlay.hidden = false;
    syncOverlayLock();
    setTimeout(function () {
      if (waClose) waClose.focus();
      else waModal.focus();
    }, 10);
  }

  function closeWaModal() {
    if (!waOverlay || !state.waOpen) return;
    state.waOpen = false;
    waOverlay.hidden = true;
    syncOverlayLock();
    if (state.waLastFocus && typeof state.waLastFocus.focus === 'function') {
      state.waLastFocus.focus();
    }
    state.waLastFocus = null;
  }

  [btnBukaWa, btnBukaWaSection, navOpenWa].forEach(function (btn) {
    if (btn) btn.addEventListener('click', function (e) {
      e.preventDefault();
      openWaModal();
    });
  });
  if (waClose) waClose.addEventListener('click', closeWaModal);
  if (waOverlay) {
    waOverlay.addEventListener('click', function (e) {
      if (e.target === waOverlay) closeWaModal();
    });
  }
  if (waModal) {
    waModal.addEventListener('keydown', function (e) {
      if (e.key === 'Tab') trapFocus(e, waModal);
    });
  }
  if (waKatTabs) {
    waKatTabs.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-wa-kat]');
      if (!btn) return;
      state.waKat = btn.dataset.waKat || 'semua';
      renderWaPreview();
    });
    waKatTabs.addEventListener('keydown', function (e) {
      var keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
      if (keys.indexOf(e.key) === -1) return;
      var btns = Array.prototype.slice.call(waKatTabs.querySelectorAll('[data-wa-kat]'));
      if (!btns.length) return;
      var idx = btns.indexOf(document.activeElement);
      if (idx === -1) idx = btns.findIndex(function (b) { return b.dataset.waKat === state.waKat; });
      if (idx === -1) idx = 0;
      e.preventDefault();
      var nextIdx = idx;
      if (e.key === 'ArrowRight') nextIdx = (idx + 1) % btns.length;
      else if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + btns.length) % btns.length;
      else if (e.key === 'Home') nextIdx = 0;
      else if (e.key === 'End') nextIdx = btns.length - 1;
      var nextBtn = btns[nextIdx];
      state.waKat = nextBtn.dataset.waKat || 'semua';
      renderWaPreview();
      nextBtn.focus();
    });
  }
  if (waPtSelect) {
    waPtSelect.addEventListener('change', function () {
      state.waPt = waPtSelect.value || '';
      renderWaPreview();
    });
  }
  if (waCopyBtn) {
    waCopyBtn.addEventListener('click', function () {
      var text = getWaText(state.waKat, state.waPt);
      if (!text) return;
      salinTeks(
        text,
        function () {
          if (waCopyStatus) waCopyStatus.textContent = 'Teks tersalin. Tempel langsung di WhatsApp.';
        },
        function () {
          if (waCopyStatus) waCopyStatus.textContent = 'Salin otomatis ditolak browser. Pilih dan salin teks dari kotak pratinjau.';
        }
      );
    });
  }
  if (btnSalinWaCepat) {
    var quickResetTimer = null;
    btnSalinWaCepat.addEventListener('click', function () {
      var target = state.pt || (state.area ? WA_AREA_PREFIX + state.area : '');
      var text = getWaText('semua', target);
      if (!text) {
        openWaModal();
        if (waCopyStatus) waCopyStatus.textContent = 'Tidak ada laporan WhatsApp untuk filter ini.';
        return;
      }
      var originalHtml = btnSalinWaCepat.dataset.origHtml || btnSalinWaCepat.innerHTML;
      btnSalinWaCepat.dataset.origHtml = originalHtml;
      salinTeks(
        text,
        function () {
          btnSalinWaCepat.textContent = 'Tersalin';
          clearTimeout(quickResetTimer);
          quickResetTimer = setTimeout(function () {
            btnSalinWaCepat.innerHTML = originalHtml;
          }, 2200);
        },
        function () {
          openWaModal();
          if (waCopyStatus) waCopyStatus.textContent = 'Salin otomatis ditolak browser. Salin teks dari kotak di atas.';
        }
      );
    });
  }

  // ---- 7. Muat ulang JSON langsung & auto-refresh --------------------------

  function refreshData(isManual) {
    if (state.refreshing) return;
    state.refreshing = true;
    if (btnRefresh) {
      btnRefresh.disabled = true;
      btnRefresh.classList.add('is-loading');
    }
    if (elSyncLabel) {
      elSyncLabel.textContent = 'Memperbarui...';
      elSyncLabel.classList.remove('is-error');
    }
    fetch('/api/matriks.json?_=' + Date.now(), {
      headers: { Accept: 'application/json' },
      cache: 'no-store'
    })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (json) {
        state.data = json;
        state.drawerCache = {};
        state.lastRefreshAt = Date.now();
        indexData();
        rebuildPtOptions();
        renderThead();
        renderAll();
        if (state.waOpen) {
          rebuildWaPtOptions();
          renderWaPreview();
        }
        var stamp = fmtWibJam(state.lastRefreshAt);
        if (elSyncLabel) {
          elSyncLabel.textContent = 'Diperbarui ' + stamp;
          elSyncLabel.classList.remove('is-error');
        }
        if (isManual && window.TMATGambar && window.TMATGambar.tampilToast) {
          window.TMATGambar.tampilToast('Data diperbarui.');
        }
        if (state.drawerOpen && state.drawerImei) {
          loadDrawerStation(state.drawerImei);
        }
      })
      .catch(function () {
        if (elSyncLabel) {
          elSyncLabel.textContent = 'Gagal memperbarui data. Coba lagi.';
          elSyncLabel.classList.add('is-error');
        }
        if (isManual && window.TMATGambar && window.TMATGambar.tampilToast) {
          window.TMATGambar.tampilToast('Gagal memperbarui data.');
        }
      })
      .finally(function () {
        state.refreshing = false;
        if (btnRefresh) {
          btnRefresh.disabled = false;
          btnRefresh.classList.remove('is-loading');
        }
      });
  }

  function isAutoRefreshEnabled() {
    if (!toggleAutorefresh) return false;
    return toggleAutorefresh.type === 'checkbox'
      ? toggleAutorefresh.checked
      : toggleAutorefresh.getAttribute('aria-pressed') === 'true';
  }

  function setAutoRefresh(enabled) {
    if (state.autoRefreshTimer) {
      clearInterval(state.autoRefreshTimer);
      state.autoRefreshTimer = null;
    }
    storageSet(STORAGE_AUTOREFRESH, enabled ? '1' : '0');
    if (toggleAutorefresh) {
      if (toggleAutorefresh.type === 'checkbox') {
        toggleAutorefresh.checked = enabled;
      } else {
        toggleAutorefresh.setAttribute('aria-pressed', enabled ? 'true' : 'false');
        toggleAutorefresh.classList.toggle('is-active', enabled);
      }
    }
    if (enabled) {
      state.autoRefreshTimer = setInterval(function () {
        if (!document.hidden) refreshData(false);
      }, AUTOREFRESH_MS);
    }
  }

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && isAutoRefreshEnabled() && (Date.now() - state.lastRefreshAt) >= AUTOREFRESH_MS) {
      refreshData(false);
    }
  });

  if (btnRefresh) btnRefresh.addEventListener('click', function () { refreshData(true); });
  if (toggleAutorefresh) {
    var savedAuto = storageGet(STORAGE_AUTOREFRESH) === '1';
    setAutoRefresh(savedAuto);
    if (toggleAutorefresh.type === 'checkbox') {
      toggleAutorefresh.addEventListener('change', function () {
        setAutoRefresh(toggleAutorefresh.checked);
      });
    } else {
      toggleAutorefresh.addEventListener('click', function () {
        setAutoRefresh(toggleAutorefresh.getAttribute('aria-pressed') !== 'true');
      });
    }
  }

  // ---- Event binding filter & navigasi -------------------------------------

  if (elSearch) {
    var searchTimer = null;
    elSearch.addEventListener('input', function () {
      state.search = elSearch.value.trim();
      clearTimeout(searchTimer);
      searchTimer = setTimeout(renderAll, 60);
    });
  }
  if (elArea) {
    elArea.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-area]');
      if (!btn) return;
      if (btn.tagName === 'A' && (e.ctrlKey || e.metaKey || e.shiftKey)) return;
      e.preventDefault();
      state.area = btn.dataset.area || '';
      rebuildPtOptions();
      renderAll();
    });
  }
  if (elPt) {
    elPt.addEventListener('change', function () {
      state.pt = elPt.value || '';
      renderAll();
    });
  }
  if (elStatus) {
    elStatus.addEventListener('change', function () {
      state.status = elStatus.value || '';
      renderAll();
    });
  }
  if (elZona) {
    elZona.addEventListener('change', function () {
      state.zona = elZona.value || '';
      renderAll();
    });
  }
  if (elUplink) {
    elUplink.addEventListener('change', function () {
      state.uplink = elUplink.value || '';
      renderAll();
    });
  }
  if (elSort) {
    elSort.addEventListener('change', function () {
      state.sort = elSort.value || 'default';
      renderAll();
    });
  }
  if (btnHanyaMasalah) {
    btnHanyaMasalah.addEventListener('click', function () {
      state.hanyaMasalah = !state.hanyaMasalah;
      renderAll();
    });
  }
  if (btnResetFilter) {
    btnResetFilter.addEventListener('click', resetAllFilters);
  }
  if (btnFilterMore && elFilterAdvanced) {
    btnFilterMore.addEventListener('click', function () {
      var isOpen = elFilterAdvanced.classList.toggle('is-open');
      btnFilterMore.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });
  }

  // Delegasi klik global di dashboard
  document.addEventListener('click', function (e) {
    // 0a. Hapus filter chip aktif
    var clearChip = e.target.closest('[data-clear-filter]');
    if (clearChip) {
      var key = clearChip.dataset.clearFilter;
      if (key === 'all') {
        resetAllFilters();
      } else if (key === 'search') {
        state.search = '';
        renderAll();
      } else if (key === 'area') {
        state.area = '';
        rebuildPtOptions();
        renderAll();
      } else if (key === 'pt') {
        state.pt = '';
        renderAll();
      } else if (key === 'masalah') {
        state.hanyaMasalah = false;
        renderAll();
      } else if (key === 'status') {
        state.status = '';
        renderAll();
      } else if (key === 'zona') {
        state.zona = '';
        renderAll();
      } else if (key === 'uplink') {
        state.uplink = '';
        renderAll();
      } else if (key === 'perhatian') {
        state.perhatian = '';
        renderAll();
      } else if (key === 'sort') {
        state.sort = 'default';
        renderAll();
      }
      return;
    }

    // 0b. Bentangkan/ringkas daftar perlu dicek
    var perluMore = e.target.closest('#btn-perlu-more');
    if (perluMore) {
      state.perluExpanded = !state.perluExpanded;
      var allNow = (state.data && state.data.stations) || [];
      renderPerluDicek(sortStations(allNow.filter(matchesFullFilter)));
      return;
    }

    // 1. Trigger buka drawer
    var drawerTrigger = e.target.closest('[data-open-drawer]');
    if (drawerTrigger) {
      if (drawerTrigger.tagName === 'A' && (e.ctrlKey || e.metaKey || e.shiftKey)) return;
      e.preventDefault();
      openDrawer(drawerTrigger.dataset.openDrawer);
      return;
    }

    // 2. Quick filter kartu status alat
    var qStatus = e.target.closest('[data-quick-status]');
    if (qStatus) {
      var st = qStatus.dataset.quickStatus || '';
      state.status = (state.status === st) ? '' : st;
      state.hanyaMasalah = false;
      state.perhatian = '';
      renderAll();
      return;
    }

    // 3. Quick filter kartu zona KPN
    var qZona = e.target.closest('[data-quick-zona]');
    if (qZona) {
      var z = qZona.dataset.quickZona || '';
      state.zona = (state.zona === z) ? '' : z;
      renderAll();
      return;
    }

    // 4. Quick filter perlu dicek
    var qMasalah = e.target.closest('[data-quick-masalah]');
    if (qMasalah) {
      state.hanyaMasalah = !state.hanyaMasalah;
      state.status = '';
      state.perhatian = '';
      renderAll();
      return;
    }

    // 5. Quick filter baterai lemah
    var qBat = e.target.closest('[data-quick-baterai]');
    if (qBat) {
      state.perhatian = (state.perhatian === 'baterai-lemah') ? '' : 'baterai-lemah';
      state.hanyaMasalah = false;
      state.status = '';
      renderAll();
      return;
    }

    // 6. Filter perhatian opsional
    var fPerhatian = e.target.closest('[data-filter-perhatian]');
    if (fPerhatian) {
      var p = fPerhatian.dataset.filterPerhatian || '';
      state.perhatian = (state.perhatian === p) ? '' : p;
      renderAll();
      return;
    }

    // 7. Navigasi sidebar di halaman utama
    var navArea = e.target.closest('[data-nav-area]');
    if (navArea) {
      if (navArea.tagName === 'A' && (e.ctrlKey || e.metaKey || e.shiftKey)) return;
      e.preventDefault();
      state.area = navArea.dataset.navArea || '';
      state.pt = '';
      rebuildPtOptions();
      closeMobileSidebar();
      renderAll();
      return;
    }

    var navPt = e.target.closest('[data-nav-pt]');
    if (navPt) {
      if (navPt.tagName === 'A' && (e.ctrlKey || e.metaKey || e.shiftKey)) return;
      e.preventDefault();
      state.pt = navPt.dataset.navPt || '';
      closeMobileSidebar();
      renderAll();
      var matriksSec = document.getElementById('seksi-matriks');
      if (matriksSec && matriksSec.scrollIntoView) matriksSec.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      return;
    }

    var navFilter = e.target.closest('[data-nav-filter]');
    if (navFilter) {
      if (navFilter.tagName === 'A' && (e.ctrlKey || e.metaKey || e.shiftKey)) return;
      e.preventDefault();
      var kind = navFilter.dataset.navFilter;
      closeMobileSidebar();
      if (kind === 'masalah') {
        state.hanyaMasalah = true;
        state.status = '';
        state.perhatian = '';
        renderAll();
        var secP = document.getElementById('seksi-perlu-dicek');
        if (secP && secP.scrollIntoView) secP.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      } else if (kind === 'semua') {
        state.hanyaMasalah = false;
        state.area = '';
        state.pt = '';
        state.status = '';
        state.zona = '';
        state.uplink = '';
        state.perhatian = '';
        rebuildPtOptions();
        renderAll();
        window.scrollTo({ top: 0, behavior: scrollBehavior() });
      } else if (kind === 'matriks') {
        var secM = document.getElementById('seksi-matriks');
        if (secM && secM.scrollIntoView) secM.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      }
    }
  });

  // Gambar ulang grafik mini saat tema berganti
  document.addEventListener('tmat:theme-change', function () {
    if (state.drawerOpen && state.drawerData) {
      renderMiniChart(document.getElementById('drawer-chart-wrap'), state.drawerData);
    }
  });

  // Ekspos API untuk palet perintah & handler Escape
  hasModalOrDrawerOpen = function () {
    return cmdState.open || state.drawerOpen || state.waOpen;
  };
  dashboardApi = {
    getData: function () { return state.data; },
    getXlsxHref: getXlsxHref,
    openWaModal: openWaModal,
    openDrawer: openDrawer,
    refresh: refreshData,
    applyArea: function (area) {
      state.area = area;
      state.pt = '';
      rebuildPtOptions();
      renderAll();
    },
    applyPt: function (pt) {
      state.pt = pt;
      renderAll();
      var matriksSec = document.getElementById('seksi-matriks');
      if (matriksSec && matriksSec.scrollIntoView) matriksSec.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
    },
    handleEscape: function () {
      if (state.waOpen) { closeWaModal(); return true; }
      if (state.drawerOpen) { closeDrawer(); return true; }
      if (elMatriksTip && !elMatriksTip.hidden) { hideTip(); return true; }
      return false;
    }
  };

  var btnSalinMatriksImg = document.getElementById('btn-salin-matriks-img');
  if (btnSalinMatriksImg) {
    btnSalinMatriksImg.addEventListener('click', function () {
      if (!window.TMATGambar) return;
      var data = state.data || {};
      var all = data.stations || [];
      var visible = sortStations(all.filter(matchesFullFilter));
      var jamLabels = data.jam_labels || [];

      var bands = [];
      jamLabels.forEach(function (jl) {
        if (!bands.length || bands[bands.length - 1].tanggal !== jl.tanggal) {
          bands.push({ label: jl.tanggal, colspan: 1, align: 'center' });
        } else {
          bands[bands.length - 1].colspan += 1;
        }
      });
      var headerTop = [{ label: 'Ringkasan alat', colspan: 5, align: 'left' }].concat(bands);
      var headers = [
        { label: 'Alat', minW: 140, maxW: 200 },
        { label: 'Status', minW: 78 },
        { label: 'Akhir', align: 'right', mono: true, minW: 52 },
        { label: 'Bat %', align: 'right', mono: true, minW: 48 },
        { label: 'RTT ms', align: 'right', mono: true, minW: 52 }
      ].concat(jamLabels.map(function (jl) {
        return { label: jl.jam, align: 'right', mono: true, minW: 42, maxW: 48 };
      }));

      var groupByPt = (state.sort || 'default') === 'default';
      var currentPt = null;
      var rows = [];
      visible.forEach(function (s) {
        if (groupByPt && s.pt !== currentPt) {
          currentPt = s.pt;
          rows.push({ group: 'PT ' + (currentPt || 'Tanpa PT') });
        }
        var cellsByHour = {};
        (s.cells || []).forEach(function (c) { cellsByHour[c.h] = c; });
        var baseCells = [
          { text: s.name, bold: true },
          { text: s.status, tone: s.status_kelas, pill: true },
          { text: fmtNum(s.tmat_cm, 1), tone: s.zona || 'kosong', align: 'right', mono: true, bold: true },
          { text: typeof s.batt_soc === 'number' ? (fmtNum(s.batt_soc, 0) + '%') : '-', align: 'right', mono: true },
          { text: typeof s.rtt_ms === 'number' ? fmtNum(s.rtt_ms, 0) : '-', align: 'right', mono: true }
        ];
        jamLabels.forEach(function (jl) {
          var c = cellsByHour[jl.iso];
          baseCells.push({
            text: (c && typeof c.t === 'number') ? fmtNum(c.t, 1) : '-',
            tone: (c && c.z) ? c.z : 'kosong',
            align: 'right',
            mono: true
          });
        });
        rows.push({ cells: baseCells });
      });

      var filterInfo = [];
      if (state.area) filterInfo.push('Area ' + state.area);
      if (state.pt) filterInfo.push('PT ' + state.pt);
      if (state.hanyaMasalah) filterInfo.push('Hanya perlu dicek');
      if (state.status) filterInfo.push('Status ' + state.status);
      if (state.zona) filterInfo.push('Zona ' + state.zona);
      if (state.uplink) filterInfo.push(state.uplink.toUpperCase());

      var p = window.TMATGambar.renderTabelKeBlob({
        judul: 'Matriks TMAT 24 jam',
        subjudul: (data.latest_label || '') + ' · ' + visible.length + ' alat' + (filterInfo.length ? (' · ' + filterInfo.join(', ')) : ''),
        catatan: 'Angka adalah TMAT dalam cm (nilai terakhir per jam). Oranye: kering, biru: sangat dangkal, putih: ideal.',
        compact: true,
        headerTop: headerTop,
        headers: headers,
        rows: rows
      });
      window.TMATGambar.salinAtauPratinjau(p, {
        judul: 'Matriks TMAT 24 jam',
        namaFile: 'matriks-tmat-' + new Date().toISOString().slice(0, 10) + '.png',
        tombolEl: btnSalinMatriksImg,
        statusEl: document.getElementById('matriks-img-status')
      });
    });
  }

  // Inisialisasi pertama
  indexData();
  rebuildPtOptions();
  renderAll();
}());
