/* Grafik interaktif stasiun TMAT dengan 3 tab:
   - tmat: TMAT (garis), kelembapan tanah (garis), curah hujan (batang) + ambang KPN
   - baterai: SOC (%) + tegangan (V) + suhu (°C) + ambang baterai lemah/waspada
   - jaringan: latensi RTT (ms) + ambang baik/waspada + jenis sambungan
   Mendukung zoom seret/gulir, klik dua kali untuk kembali, tooltip hover/sentuhan,
   gambar ulang saat ganti tema, ekspor PNG 2x sesuai mode terang/gelap, serta
   pengurutan dan paginasi tabel angka per jam di sisi klien secara progresif. */
(function () {
  'use strict';

  var holder = document.getElementById('data-grafik');
  var svg = document.getElementById('grafik-tmat');
  if (!holder || !svg) return;

  var rows;
  try {
    rows = JSON.parse(holder.textContent);
  } catch (e) {
    return;
  }
  if (!rows || !rows.length) return;

  // Baca metadata & ambang aturan dinamis bila tersedia
  var metaHolder = document.getElementById('meta-grafik');
  var meta = {};
  if (metaHolder) {
    try {
      meta = JSON.parse(metaHolder.textContent) || {};
    } catch (e) {
      meta = {};
    }
  }
  var aturanSrc = meta.aturan || {};
  var aturan = {
    tmat_kering_batas: numOr(aturanSrc.tmat_kering_batas, -40),
    tmat_dangkal_batas: numOr(aturanSrc.tmat_dangkal_batas, -10),
    baterai_lemah_maks: numOr(aturanSrc.baterai_lemah_maks, 30),
    baterai_waspada_maks: numOr(aturanSrc.baterai_waspada_maks, 50),
    rtt_baik_maks: numOr(aturanSrc.rtt_baik_maks, 150),
    rtt_waspada_maks: numOr(aturanSrc.rtt_waspada_maks, 500)
  };

  function numOr(v, fallback) {
    return typeof v === 'number' && isFinite(v) ? v : fallback;
  }

  function esc(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  var NS = 'http://www.w3.org/2000/svg';
  var M_TMAT = { kiri: 56, kanan: 102, atas: 22, bawah: 26 };
  var M_BAT = { kiri: 54, kanan: 60, atas: 22, bawah: 26 };
  var M_NET = { kiri: 60, kanan: 24, atas: 22, bawah: 26 };

  var full = { t0: rows[0][0], t1: rows[rows.length - 1][0] };
  if (full.t1 <= full.t0) full.t1 = full.t0 + 3600000;
  var view = { t0: full.t0, t1: full.t1 };

  var activeTab = 'tmat';
  var seriesByTab = {
    tmat: { tmat: true, soil: true, rain: true },
    baterai: { batt: true, volt: true, temp: false },
    jaringan: { rtt: true }
  };

  var drag = null;
  var hover = null;
  var geom = null;
  var hoverLayer = null;
  var dragLayer = null;

  var BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
  var BULAN_PENUH = [
    'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
  ];
  var fmtBagian = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Jakarta',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false
  });
  var fmtAngka = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 1 });
  var fmtVolt = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function fmtFixed(val, dec) {
    if (typeof val !== 'number' || !isFinite(val)) return '–';
    var n = Math.abs(val) < 1e-9 ? 0 : val;
    return n.toFixed(dec).replace('.', ',');
  }

  function bagianWib(ms) {
    var out = {};
    fmtBagian.formatToParts(new Date(ms)).forEach(function (p) {
      if (p.type !== 'literal') out[p.type] = p.value;
    });
    var idx = Number(out.month) - 1;
    return {
      hari: Number(out.day),
      bulan: BULAN[idx] || out.month,
      bulanPenuh: BULAN_PENUH[idx] || out.month,
      tahun: out.year,
      jam: out.hour + '.' + out.minute
    };
  }

  function formatJam(ms) {
    var w = bagianWib(ms);
    return w.hari + ' ' + w.bulan + ' ' + w.jam;
  }

  function formatTanggal(ms, singkat) {
    var w = bagianWib(ms);
    return singkat ? (w.hari + ' ' + w.bulan) : (w.hari + ' ' + w.bulan + ' ' + w.tahun);
  }

  function formatLengkap(ms) {
    var w = bagianWib(ms);
    return w.hari + ' ' + w.bulanPenuh + ' ' + w.tahun + ' pukul ' + w.jam + ' WIB';
  }

  function zonaTmat(v) {
    if (typeof v !== 'number') return 'kosong';
    if (v > aturan.tmat_dangkal_batas) return 'dangkal';
    if (v >= aturan.tmat_kering_batas) return 'ideal';
    return 'kering';
  }

  function labelBaterai(soc) {
    if (typeof soc !== 'number') return '–';
    if (soc <= aturan.baterai_lemah_maks) return 'Lemah';
    if (soc <= aturan.baterai_waspada_maks) return 'Waspada';
    return 'Normal';
  }

  function labelSinyal(rtt) {
    if (typeof rtt !== 'number') return '–';
    if (rtt > aturan.rtt_waspada_maks) return 'Lemah';
    if (rtt >= aturan.rtt_baik_maks) return 'Waspada';
    return 'Baik';
  }

  function el(name, attrs, text) {
    var node = document.createElementNS(NS, name);
    for (var k in attrs) {
      if (Object.prototype.hasOwnProperty.call(attrs, k)) {
        node.setAttribute(k, attrs[k]);
      }
    }
    if (text != null) node.textContent = text;
    return node;
  }

  function ticks(lo, hi, count) {
    var span = hi - lo;
    if (span <= 0) return [lo];
    var raw = span / count;
    var mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var step = [1, 2, 2.5, 5, 10].map(function (m) { return m * mag; })
      .find(function (s) { return s >= raw; }) || raw;
    var out = [];
    for (var v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
    return out;
  }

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

  function ticksHujan(hujanHi) {
    if (hujanHi <= 15 && hujanHi % 5 === 0) {
      var out = [];
      for (var v = 0; v <= hujanHi; v += 5) out.push(v);
      return out;
    }
    return [0, hujanHi / 2, hujanHi];
  }

  function segmen(points, xOf, yOf, gapMs) {
    var runs = [], run = [];
    for (var i = 0; i < points.length; i += 1) {
      var p = points[i];
      if (run.length && p[0] - run[run.length - 1][0] > gapMs) { runs.push(run); run = []; }
      run.push(p);
    }
    if (run.length) runs.push(run);
    return runs.map(function (seg) {
      return seg.map(function (p, i) {
        return (i ? 'L' : 'M') + xOf(p[0]).toFixed(1) + ',' + yOf(p[1]).toFixed(1);
      }).join(' ');
    });
  }

  function gambarSumbuWaktu(kiriPlot, plotW, atas, bawah, H, W, t0, t1, xOf, targetSvg) {
    var tSvg = targetSvg || svg;
    var xTicks = plotW < 260 ? 2 : (W < 520 ? 3 : 6);
    var rentangLama = (t1 - t0) > 36 * 3600000;
    for (var i = 0; i <= xTicks; i += 1) {
      var t = t0 + (i / xTicks) * (t1 - t0);
      var x = xOf(t);
      tSvg.appendChild(el('line', { x1: x.toFixed(1), x2: x.toFixed(1), y1: atas, y2: bawah, class: 'g-grid' }));
      var label = rentangLama ? formatTanggal(t, plotW < 420) : formatJam(t);
      var anchor = i === 0 ? 'start' : i === xTicks ? 'end' : 'middle';
      tSvg.appendChild(el('text', { x: x.toFixed(1), y: H - 8, 'text-anchor': anchor, class: 'g-label' }, label));
    }
  }

  // ---- Penggambaran per tab ------------------------------------------------

  var FRAKSI_HUJAN = 0.30;
  var FRAKSI_CELAH_HUJAN = 0.05;

  function hitungRentangTmat(tmatVals, adaHujanAktif, batasKering) {
    var lantai = typeof batasKering === 'number' ? Math.min(-40, Math.floor(batasKering / 10) * 10) : -40;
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

  function drawTmat(W, H, t0, t1, dalam, targetSvg) {
    var tSvg = targetSvg || svg;
    var sempit = W < 480;
    var mk = sempit ? { kiri: 42, kanan: 82 } : M_TMAT;
    var plotW = W - mk.kiri - mk.kanan;
    var plotH = H - M_TMAT.atas - M_TMAT.bawah;
    var atas = M_TMAT.atas;
    var bawah = atas + plotH;
    var kiriPlot = mk.kiri;
    var kananPlot = mk.kiri + plotW;
    var series = seriesByTab.tmat;

    var tinggiHujan = Math.round(plotH * FRAKSI_HUJAN);
    var celahAman = Math.round(plotH * FRAKSI_CELAH_HUJAN);
    var tinggiTanah = series.rain ? Math.max(40, plotH - tinggiHujan - celahAman) : plotH;
    var hujanAtas = bawah - tinggiHujan;
    var hujanBawah = bawah;

    var xOf = function (t) { return kiriPlot + ((t - t0) / (t1 - t0)) * plotW; };

    var tmatVals = dalam.map(function (r) { return r[1]; }).filter(function (v) { return typeof v === 'number'; });
    var hujanVals = dalam.map(function (r) { return r[2]; }).filter(function (v) { return typeof v === 'number'; });
    var hujanMaxData = hujanVals.length ? Math.max.apply(null, hujanVals) : 0;
    var adaHujanAktif = Boolean(series.rain && hujanMaxData > 0);
    var rentangTmat = hitungRentangTmat(tmatVals, adaHujanAktif, aturan.tmat_kering_batas);
    var tmatLo = rentangTmat.lo;
    var tmatHi = rentangTmat.hi;

    var yTmat = function (v) {
      return atas + ((tmatHi - Math.max(tmatLo, Math.min(tmatHi, v))) / (tmatHi - tmatLo || 1)) * plotH;
    };
    var ySoil = function (v) {
      return atas + ((100 - Math.max(0, Math.min(100, v))) / 100) * tinggiTanah;
    };
    var hujanHi = batasHujan(hujanMaxData);
    var yHujan = function (v) {
      return hujanBawah - (Math.max(0, Math.min(hujanHi, v)) / hujanHi) * tinggiHujan;
    };

    // Kisi TMAT dan sumbu kiri penuh dari atas sampai dasar
    ticksTmat(tmatLo, tmatHi).forEach(function (v) {
      var y = yTmat(v);
      tSvg.appendChild(el('line', { x1: kiriPlot, x2: kananPlot, y1: y.toFixed(1), y2: y.toFixed(1), class: 'g-grid' }));
      tSvg.appendChild(el('text', { x: kiriPlot - 6, y: (y + 4).toFixed(1), 'text-anchor': 'end', class: 'g-label' }, fmtAngka.format(v)));
    });
    tSvg.appendChild(el('text', {
      x: 13, y: (atas + plotH / 2).toFixed(1), 'text-anchor': 'middle', class: 'g-judul-sumbu',
      transform: 'rotate(-90 13 ' + (atas + plotH / 2).toFixed(1) + ')'
    }, 'TMAT (cm)'));

    // Garis batas ambang KPN dinamis
    var yDangkal = null;
    var yKering = null;
    if (series.tmat) {
      if (aturan.tmat_dangkal_batas >= tmatLo && aturan.tmat_dangkal_batas <= tmatHi) {
        yDangkal = yTmat(aturan.tmat_dangkal_batas);
        tSvg.appendChild(el('line', {
          x1: kiriPlot, x2: kananPlot, y1: yDangkal.toFixed(1), y2: yDangkal.toFixed(1), class: 'g-batas-dangkal'
        }));
      }
      if (aturan.tmat_kering_batas >= tmatLo && aturan.tmat_kering_batas <= tmatHi) {
        yKering = yTmat(aturan.tmat_kering_batas);
        tSvg.appendChild(el('line', {
          x1: kiriPlot, x2: kananPlot, y1: yKering.toFixed(1), y2: yKering.toFixed(1), class: 'g-batas-kering'
        }));
      }
    }

    // Sumbu kanan dalam: kelembapan tanah 0-100% di atas zona bar hujan
    if (series.soil) {
      [0, 25, 50, 75, 100].forEach(function (v) {
        var y = ySoil(v);
        tSvg.appendChild(el('text', { x: kananPlot + (sempit ? 4 : 6), y: (y + 4).toFixed(1), class: 'g-label' }, String(v)));
      });
      tSvg.appendChild(el('text', {
        x: kananPlot + (sempit ? 30 : 40), y: (atas + tinggiTanah / 2).toFixed(1),
        'text-anchor': 'middle', class: 'g-judul-sumbu',
        transform: 'rotate(-90 ' + (kananPlot + (sempit ? 30 : 40)) + ' ' + (atas + tinggiTanah / 2).toFixed(1) + ')'
      }, sempit ? 'Tanah (%)' : 'Kelembapan tanah (%)'));
    }

    // Sumbu kanan luar: curah hujan (mm) pada pita 30% terbawah
    if (series.rain) {
      ticksHujan(hujanHi).forEach(function (v) {
        var y = yHujan(v);
        tSvg.appendChild(el('line', {
          x1: kiriPlot, x2: kananPlot, y1: y.toFixed(1), y2: y.toFixed(1), class: 'g-hujan-grid'
        }));
        tSvg.appendChild(el('text', {
          x: kananPlot + (sempit ? 46 : 58), y: (y + 4).toFixed(1), class: 'g-label'
        }, fmtAngka.format(v)));
      });
      tSvg.appendChild(el('text', {
        x: kananPlot + (sempit ? 74 : 92), y: ((hujanAtas + hujanBawah) / 2).toFixed(1),
        'text-anchor': 'middle', class: 'g-judul-sumbu',
        transform: 'rotate(-90 ' + (kananPlot + (sempit ? 74 : 92)) + ' ' + ((hujanAtas + hujanBawah) / 2).toFixed(1) + ')'
      }, (sempit || tinggiHujan < 105) ? 'Hujan (mm)' : 'Curah hujan (mm)'));
    } else {
      tSvg.appendChild(el('line', {
        x1: kiriPlot, x2: kananPlot, y1: bawah.toFixed(1), y2: bawah.toFixed(1), class: 'g-axis'
      }));
    }

    gambarSumbuWaktu(kiriPlot, plotW, atas, bawah, H, W, t0, t1, xOf, tSvg);

    var gapMs = 90 * 60000;
    if (series.rain) {
      var stepW = plotW / Math.max(1, (t1 - t0) / 3600000);
      var bw = Math.max(3, Math.min(16, stepW * 0.78));
      dalam.forEach(function (r) {
        if (typeof r[2] !== 'number' || r[2] <= 0) return;
        var x = xOf(r[0]);
        var bh = Math.max(3, hujanBawah - yHujan(r[2]));
        var by = hujanBawah - bh;
        tSvg.appendChild(el('rect', {
          x: (x - bw / 2).toFixed(1), y: by.toFixed(1), width: bw.toFixed(1),
          height: bh.toFixed(1), rx: 1, class: 'g-batang'
        }));
      });
    }

    if (series.tmat) {
      var tmatPts = dalam.filter(function (r) { return typeof r[1] === 'number'; })
        .map(function (r) { return [r[0], r[1]]; });
      segmen(tmatPts, xOf, yTmat, gapMs).forEach(function (d) {
        tSvg.appendChild(el('path', { d: d, class: 'g-garis g-tmat' }));
      });
    }

    if (series.soil) {
      var soilPts = dalam.filter(function (r) { return typeof r[3] === 'number'; })
        .map(function (r) { return [r[0], r[3]]; });
      segmen(soilPts, xOf, ySoil, gapMs).forEach(function (d) {
        tSvg.appendChild(el('path', { d: d, class: 'g-garis g-tanah' }));
      });
    }

    if (yDangkal !== null) {
      tSvg.appendChild(el('text', {
        x: kananPlot - 4, y: (yDangkal - 4).toFixed(1), 'text-anchor': 'end',
        class: 'g-batas-teks g-batas-teks-dangkal'
      }, (sempit ? fmtAngka.format(aturan.tmat_dangkal_batas) + ' dangkal' : 'Batas dangkal ' + fmtAngka.format(aturan.tmat_dangkal_batas) + ' cm')));
    }
    if (yKering !== null) {
      tSvg.appendChild(el('text', {
        x: kananPlot - 4, y: (yKering - 4).toFixed(1), 'text-anchor': 'end',
        class: 'g-batas-teks g-batas-teks-kering'
      }, (sempit ? fmtAngka.format(aturan.tmat_kering_batas) + ' kering' : 'Batas kering ' + fmtAngka.format(aturan.tmat_kering_batas) + ' cm')));
    }

    return {
      kiri: kiriPlot, plotW: plotW, atas: atas, bawah: bawah, t0: t0, t1: t1, dalam: dalam,
      xOf: xOf, yTmat: yTmat, ySoil: ySoil, yHujan: yHujan
    };
  }

  function drawBaterai(W, H, t0, t1, dalam, targetSvg) {
    var tSvg = targetSvg || svg;
    var sempit = W < 480;
    var series = seriesByTab.baterai;
    var battVals = dalam.map(function (r) { return r[4]; }).filter(function (v) { return typeof v === 'number'; });
    var voltVals = dalam.map(function (r) { return r[5]; }).filter(function (v) { return typeof v === 'number'; });
    var tempVals = dalam.map(function (r) { return r[6]; }).filter(function (v) { return typeof v === 'number'; });

    var showVolt = Boolean(series.volt && voltVals.length);
    var showTemp = Boolean(series.temp && tempVals.length);
    var kananMargin = (showVolt && showTemp)
      ? (sempit ? 84 : 104)
      : (sempit ? 44 : M_BAT.kanan);
    var mk = { kiri: sempit ? 42 : M_BAT.kiri, kanan: kananMargin };
    var plotW = W - mk.kiri - mk.kanan;
    var plotH = H - M_BAT.atas - M_BAT.bawah;
    var atas = M_BAT.atas;
    var bawah = atas + plotH;
    var kiriPlot = mk.kiri;
    var kananPlot = mk.kiri + plotW;
    var xOf = function (t) { return kiriPlot + ((t - t0) / (t1 - t0)) * plotW; };

    if (!battVals.length && !voltVals.length && !tempVals.length) {
      tSvg.appendChild(el('text', {
        x: W / 2, y: H / 2, 'text-anchor': 'middle', class: 'g-judul-sumbu'
      }, 'Data baterai belum tersedia pada rentang ini.'));
      return { kiri: kiriPlot, plotW: plotW, atas: atas, bawah: bawah, t0: t0, t1: t1, dalam: dalam, xOf: xOf };
    }

    var yBatt = function (v) {
      return atas + ((100 - Math.max(0, Math.min(100, v))) / 100) * plotH;
    };

    var vLo = voltVals.length ? Math.floor((Math.min.apply(null, voltVals) - 0.3) * 2) / 2 : 11;
    var vHi = voltVals.length ? Math.ceil((Math.max.apply(null, voltVals) + 0.3) * 2) / 2 : 14;
    if (vHi <= vLo) vHi = vLo + 1;
    var yVolt = function (v) {
      return atas + ((vHi - Math.max(vLo, Math.min(vHi, v))) / (vHi - vLo)) * plotH;
    };

    var tLo = tempVals.length ? Math.floor(Math.min.apply(null, tempVals) - 2) : 20;
    var tHi = tempVals.length ? Math.ceil(Math.max.apply(null, tempVals) + 2) : 45;
    if (tHi <= tLo) tHi = tLo + 10;
    var yTemp = function (v) {
      return atas + ((tHi - Math.max(tLo, Math.min(tHi, v))) / (tHi - tLo)) * plotH;
    };

    // Kisi SOC 0-100%
    [0, 25, 50, 75, 100].forEach(function (v) {
      var y = yBatt(v);
      tSvg.appendChild(el('line', { x1: kiriPlot, x2: kananPlot, y1: y.toFixed(1), y2: y.toFixed(1), class: 'g-grid' }));
      tSvg.appendChild(el('text', { x: kiriPlot - 6, y: (y + 4).toFixed(1), 'text-anchor': 'end', class: 'g-label' }, String(v)));
    });
    tSvg.appendChild(el('text', {
      x: 13, y: (atas + plotH / 2).toFixed(1), 'text-anchor': 'middle', class: 'g-judul-sumbu',
      transform: 'rotate(-90 13 ' + (atas + plotH / 2).toFixed(1) + ')'
    }, 'Baterai (%)'));

    // Sumbu kanan: Tegangan (V)
    if (showVolt) {
      var voltTitleOffset = showTemp ? (sempit ? 30 : 40) : (sempit ? 34 : 46);
      ticks(vLo, vHi, 4).forEach(function (v) {
        var y = yVolt(v);
        tSvg.appendChild(el('text', { x: kananPlot + 6, y: (y + 4).toFixed(1), class: 'g-label' }, fmtFixed(v, 1)));
      });
      tSvg.appendChild(el('text', {
        x: kananPlot + voltTitleOffset, y: (atas + plotH / 2).toFixed(1),
        'text-anchor': 'middle', class: 'g-judul-sumbu',
        transform: 'rotate(-90 ' + (kananPlot + voltTitleOffset) + ' ' + (atas + plotH / 2).toFixed(1) + ')'
      }, sempit ? 'Volt' : 'Tegangan (V)'));
    }

    // Sumbu kanan: Suhu (°C)
    if (showTemp) {
      var tempTickX = showVolt ? (kananPlot + (sempit ? 46 : 58)) : (kananPlot + 6);
      var tempTitleX = showVolt ? (kananPlot + (sempit ? 74 : 92)) : (kananPlot + (sempit ? 34 : 46));
      ticks(tLo, tHi, 4).forEach(function (v) {
        var y = yTemp(v);
        tSvg.appendChild(el('text', { x: tempTickX, y: (y + 4).toFixed(1), class: 'g-label' }, fmtFixed(v, 0)));
      });
      tSvg.appendChild(el('text', {
        x: tempTitleX, y: (atas + plotH / 2).toFixed(1),
        'text-anchor': 'middle', class: 'g-judul-sumbu',
        transform: 'rotate(-90 ' + tempTitleX + ' ' + (atas + plotH / 2).toFixed(1) + ')'
      }, sempit ? 'Suhu (°C)' : 'Suhu baterai (°C)'));
    }

    // Ambang baterai lemah & waspada
    var yLemah = yBatt(aturan.baterai_lemah_maks);
    var yWaspada = yBatt(aturan.baterai_waspada_maks);
    if (series.batt) {
      tSvg.appendChild(el('line', {
        x1: kiriPlot, x2: kananPlot, y1: yLemah.toFixed(1), y2: yLemah.toFixed(1),
        class: 'g-batas-kering g-batas-baterai g-batas-baterai-lemah'
      }));
      tSvg.appendChild(el('line', {
        x1: kiriPlot, x2: kananPlot, y1: yWaspada.toFixed(1), y2: yWaspada.toFixed(1),
        class: 'g-batas-baterai g-batas-baterai-waspada'
      }));
    }

    gambarSumbuWaktu(kiriPlot, plotW, atas, bawah, H, W, t0, t1, xOf, tSvg);

    var gapMs = 90 * 60000;
    if (series.batt && battVals.length) {
      var bPts = dalam.filter(function (r) { return typeof r[4] === 'number'; })
        .map(function (r) { return [r[0], r[4]]; });
      segmen(bPts, xOf, yBatt, gapMs).forEach(function (d) {
        tSvg.appendChild(el('path', { d: d, class: 'g-garis g-baterai' }));
      });
    }
    if (series.volt && voltVals.length) {
      var vPts = dalam.filter(function (r) { return typeof r[5] === 'number'; })
        .map(function (r) { return [r[0], r[5]]; });
      segmen(vPts, xOf, yVolt, gapMs).forEach(function (d) {
        tSvg.appendChild(el('path', { d: d, class: 'g-garis g-volt' }));
      });
    }
    if (series.temp && tempVals.length) {
      var tpPts = dalam.filter(function (r) { return typeof r[6] === 'number'; })
        .map(function (r) { return [r[0], r[6]]; });
      segmen(tpPts, xOf, yTemp, gapMs).forEach(function (d) {
        tSvg.appendChild(el('path', { d: d, class: 'g-garis g-suhu' }));
      });
    }

    if (series.batt) {
      tSvg.appendChild(el('text', {
        x: kananPlot - 4, y: (yLemah - 4).toFixed(1), 'text-anchor': 'end',
        class: 'g-batas-teks g-batas-teks-kering'
      }, 'Lemah ' + fmtAngka.format(aturan.baterai_lemah_maks) + '%'));
      tSvg.appendChild(el('text', {
        x: kananPlot - 4, y: (yWaspada - 4).toFixed(1), 'text-anchor': 'end',
        class: 'g-batas-teks g-batas-teks-waspada'
      }, 'Waspada ' + fmtAngka.format(aturan.baterai_waspada_maks) + '%'));
    }

    return {
      kiri: kiriPlot, plotW: plotW, atas: atas, bawah: bawah, t0: t0, t1: t1, dalam: dalam,
      xOf: xOf, yBatt: yBatt, yVolt: yVolt, yTemp: yTemp
    };
  }

  function drawJaringan(W, H, t0, t1, dalam, targetSvg) {
    var tSvg = targetSvg || svg;
    var sempit = W < 480;
    var mk = sempit ? { kiri: 46, kanan: 16 } : M_NET;
    var plotW = W - mk.kiri - mk.kanan;
    var plotH = H - M_NET.atas - M_NET.bawah;
    var atas = M_NET.atas;
    var bawah = atas + plotH;
    var kiriPlot = mk.kiri;
    var kananPlot = mk.kiri + plotW;
    var series = seriesByTab.jaringan;
    var xOf = function (t) { return kiriPlot + ((t - t0) / (t1 - t0)) * plotW; };

    var rttVals = dalam.map(function (r) { return r[7]; }).filter(function (v) { return typeof v === 'number'; });
    if (!rttVals.length) {
      tSvg.appendChild(el('text', {
        x: W / 2, y: H / 2, 'text-anchor': 'middle', class: 'g-judul-sumbu'
      }, 'Data jaringan belum tersedia pada rentang ini.'));
      return { kiri: kiriPlot, plotW: plotW, atas: atas, bawah: bawah, t0: t0, t1: t1, dalam: dalam, xOf: xOf };
    }

    var rttMax = Math.max.apply(null, rttVals);
    var rttHi = Math.max(aturan.rtt_waspada_maks * 1.18, Math.ceil((rttMax * 1.12) / 50) * 50, 200);
    var yRtt = function (v) {
      return bawah - (Math.max(0, Math.min(rttHi, v)) / rttHi) * plotH;
    };

    ticks(0, rttHi, 4).forEach(function (v) {
      var y = yRtt(v);
      tSvg.appendChild(el('line', { x1: kiriPlot, x2: kananPlot, y1: y.toFixed(1), y2: y.toFixed(1), class: 'g-grid' }));
      tSvg.appendChild(el('text', { x: kiriPlot - 6, y: (y + 4).toFixed(1), 'text-anchor': 'end', class: 'g-label' }, fmtAngka.format(v)));
    });
    tSvg.appendChild(el('text', {
      x: 13, y: (atas + plotH / 2).toFixed(1), 'text-anchor': 'middle', class: 'g-judul-sumbu',
      transform: 'rotate(-90 13 ' + (atas + plotH / 2).toFixed(1) + ')'
    }, 'Latensi (ms)'));

    var yBaik = yRtt(aturan.rtt_baik_maks);
    var yWaspada = yRtt(aturan.rtt_waspada_maks);
    if (series.rtt) {
      tSvg.appendChild(el('line', {
        x1: kiriPlot, x2: kananPlot, y1: yBaik.toFixed(1), y2: yBaik.toFixed(1),
        class: 'g-batas-rtt g-batas-rtt-baik'
      }));
      tSvg.appendChild(el('line', {
        x1: kiriPlot, x2: kananPlot, y1: yWaspada.toFixed(1), y2: yWaspada.toFixed(1),
        class: 'g-batas-kering g-batas-rtt g-batas-rtt-waspada'
      }));
    }

    gambarSumbuWaktu(kiriPlot, plotW, atas, bawah, H, W, t0, t1, xOf, tSvg);

    var gapMs = 90 * 60000;
    if (series.rtt) {
      var rPts = dalam.filter(function (r) { return typeof r[7] === 'number'; })
        .map(function (r) { return [r[0], r[7]]; });
      segmen(rPts, xOf, yRtt, gapMs).forEach(function (d) {
        tSvg.appendChild(el('path', { d: d, class: 'g-garis g-rtt' }));
      });
      tSvg.appendChild(el('text', {
        x: kananPlot - 4, y: (yBaik - 4).toFixed(1), 'text-anchor': 'end',
        class: 'g-batas-teks g-batas-teks-ok'
      }, 'Batas baik ' + fmtAngka.format(aturan.rtt_baik_maks) + ' ms'));
      tSvg.appendChild(el('text', {
        x: kananPlot - 4, y: (yWaspada - 4).toFixed(1), 'text-anchor': 'end',
        class: 'g-batas-teks g-batas-teks-kering'
      }, 'Batas lemah ' + fmtAngka.format(aturan.rtt_waspada_maks) + ' ms'));
    }

    return {
      kiri: kiriPlot, plotW: plotW, atas: atas, bawah: bawah, t0: t0, t1: t1, dalam: dalam,
      xOf: xOf, yRtt: yRtt
    };
  }

  function renderGrafikKeSvg(targetSvg, W, H) {
    targetSvg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    while (targetSvg.firstChild) targetSvg.removeChild(targetSvg.firstChild);

    var t0 = view.t0;
    var t1 = view.t1;
    var dalam = rows.filter(function (r) { return r[0] >= t0 - 3600000 && r[0] <= t1 + 3600000; });

    if (activeTab === 'baterai') {
      targetSvg.setAttribute('aria-label', 'Grafik baterai, tegangan, dan suhu per jam');
      return drawBaterai(W, H, t0, t1, dalam, targetSvg);
    }
    if (activeTab === 'jaringan') {
      targetSvg.setAttribute('aria-label', 'Grafik latensi jaringan RTT per jam');
      return drawJaringan(W, H, t0, t1, dalam, targetSvg);
    }
    targetSvg.setAttribute('aria-label', 'Grafik TMAT, kelembapan tanah, dan curah hujan per jam');
    return drawTmat(W, H, t0, t1, dalam, targetSvg);
  }

  function draw() {
    var rect = svg.getBoundingClientRect();
    var W = Math.round(rect.width);
    var H = Math.round(rect.height);
    if (W < 160 || H < 140) return;
    geom = renderGrafikKeSvg(svg, W, H);

    var hit = el('rect', {
      x: geom.kiri, y: geom.atas, width: geom.plotW, height: geom.bawah - geom.atas,
      fill: 'transparent', class: 'g-hit'
    });
    svg.appendChild(hit);
    hoverLayer = el('g', { class: 'g-hover-layer' });
    dragLayer = el('g', { class: 'g-drag-layer' });
    svg.appendChild(hoverLayer);
    svg.appendChild(dragLayer);

    if (hover) gambarHover();

    var info = document.getElementById('grafik-info');
    if (info) {
      info.textContent = formatLengkap(view.t0) + ' sampai ' + formatLengkap(view.t1)
        + (view.t0 === full.t0 && view.t1 === full.t1 ? ' · seluruh rentang' : ' · diperbesar');
    }
  }

  function clearLayer(layer) {
    while (layer && layer.firstChild) layer.removeChild(layer.firstChild);
  }

  // ---- Legenda & tab -------------------------------------------------------

  var TAB_LEGEND = {
    tmat: [
      { key: 'tmat', label: 'TMAT (cm)', cls: 'leg-tmat' },
      { key: 'soil', label: 'Kelembapan tanah (%)', cls: 'leg-tanah' },
      { key: 'rain', label: 'Curah hujan (mm)', cls: 'leg-hujan' }
    ],
    baterai: [
      { key: 'batt', label: 'Baterai (%)', cls: 'leg-baterai' },
      { key: 'volt', label: 'Tegangan (V)', cls: 'leg-volt' },
      { key: 'temp', label: 'Suhu (°C)', cls: 'leg-suhu' }
    ],
    jaringan: [
      { key: 'rtt', label: 'Latensi RTT (ms)', cls: 'leg-rtt' }
    ]
  };

  var TAB_NOTE = {
    tmat: 'Sumbu kiri TMAT membentang penuh (minimal -40 hingga 10 cm) dengan bantalan otomatis agar garis tidak bertumpuk dengan batang curah hujan di pita bawah. Seret area grafik, pakai tombol +/−, atau Ctrl+gulir untuk memperbesar, lalu klik dua kali untuk kembali. Arahkan kursor atau ketuk grafik untuk membaca angka per jam.',
    baterai: 'Baterai (SOC %) memakai sumbu kiri dan tegangan (V) memakai sumbu kanan. Garis putus menandai batas lemah dan waspada. Aktifkan suhu (°C) pada legenda bila ingin membandingkan tren panas perangkat.',
    jaringan: 'Latensi RTT (ms) dihitung saat pengiriman data. Garis putus menandai batas sambungan baik dan lemah. Arahkan kursor atau ketuk grafik untuk melihat jenis sambungan dan jumlah satelit.'
  };

  function bindLegendCheckboxes() {
    document.querySelectorAll('[data-serie]').forEach(function (kotak) {
      kotak.addEventListener('change', function () {
        var tabSeries = seriesByTab[activeTab];
        if (!tabSeries) return;
        tabSeries[kotak.dataset.serie] = kotak.checked;
        draw();
      });
    });
  }

  function renderLegend() {
    var wrap = document.querySelector('.legenda-series');
    if (!wrap) return;
    var defs = TAB_LEGEND[activeTab] || TAB_LEGEND.tmat;
    var cur = seriesByTab[activeTab] || {};
    wrap.innerHTML = defs.map(function (d) {
      var checked = cur[d.key] ? ' checked' : '';
      return (
        '<label class="' + esc(d.cls) + '">' +
        '<input type="checkbox" data-serie="' + esc(d.key) + '"' + checked + '> ' +
        esc(d.label) + '</label>'
      );
    }).join('');
    bindLegendCheckboxes();
  }

  var tabsWrap = document.getElementById('grafik-tabs');
  function aktifkanTabGrafik(next) {
    if (!next || next === activeTab || !seriesByTab[next]) return;
    activeTab = next;
    tabsWrap.querySelectorAll('[data-grafik-tab]').forEach(function (b) {
      var active = b.dataset.grafikTab === activeTab;
      b.classList.toggle('is-active', active);
      b.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    var catatan = document.getElementById('grafik-catatan');
    if (catatan && TAB_NOTE[activeTab]) catatan.textContent = TAB_NOTE[activeTab];
    hover = null;
    var tip = document.getElementById('grafik-tip');
    if (tip) tip.hidden = true;
    renderLegend();
    draw();
  }

  if (tabsWrap) {
    tabsWrap.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-grafik-tab]');
      if (!btn) return;
      aktifkanTabGrafik(btn.dataset.grafikTab);
    });
    tabsWrap.addEventListener('keydown', function (e) {
      var keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
      if (keys.indexOf(e.key) === -1) return;
      var btns = Array.prototype.slice.call(tabsWrap.querySelectorAll('[data-grafik-tab]'));
      if (!btns.length) return;
      var idx = btns.indexOf(document.activeElement);
      if (idx === -1) idx = btns.findIndex(function (b) { return b.dataset.grafikTab === activeTab; });
      if (idx === -1) idx = 0;
      e.preventDefault();
      var nextIdx = idx;
      if (e.key === 'ArrowRight') nextIdx = (idx + 1) % btns.length;
      else if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + btns.length) % btns.length;
      else if (e.key === 'Home') nextIdx = 0;
      else if (e.key === 'End') nextIdx = btns.length - 1;
      aktifkanTabGrafik(btns[nextIdx].dataset.grafikTab);
      btns[nextIdx].focus();
    });
  }

  // ---- Hover dan sentuhan --------------------------------------------------

  function indeksTerdekat(daftar, t) {
    var lo = 0, hi = daftar.length - 1;
    while (hi - lo > 1) {
      var mid = (lo + hi) >> 1;
      if (daftar[mid][0] < t) lo = mid; else hi = mid;
    }
    return Math.abs(daftar[lo][0] - t) <= Math.abs(daftar[hi][0] - t) ? lo : hi;
  }

  function gambarHover() {
    if (!geom || !hover || !geom.dalam.length) return;
    if (!hoverLayer) {
      hoverLayer = el('g', { class: 'g-hover-layer' });
      svg.appendChild(hoverLayer);
    }
    clearLayer(hoverLayer);
    var r = geom.dalam[indeksTerdekat(geom.dalam, hover.t)];
    if (!r) return;
    var x = geom.xOf(r[0]);
    hoverLayer.appendChild(el('line', {
      x1: x.toFixed(1), x2: x.toFixed(1), y1: geom.atas, y2: geom.bawah, class: 'g-silang'
    }));

    if (activeTab === 'tmat') {
      var st = seriesByTab.tmat;
      if (st.tmat && typeof r[1] === 'number' && geom.yTmat) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.yTmat(r[1]).toFixed(1), r: 3.5, class: 'g-titik g-titik-tmat' }));
      }
      if (st.soil && typeof r[3] === 'number' && geom.ySoil) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.ySoil(r[3]).toFixed(1), r: 3.5, class: 'g-titik g-titik-tanah' }));
      }
      if (st.rain && typeof r[2] === 'number' && geom.yHujan) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.yHujan(r[2]).toFixed(1), r: 3.5, class: 'g-titik g-titik-hujan' }));
      }
    } else if (activeTab === 'baterai') {
      var sb = seriesByTab.baterai;
      if (sb.batt && typeof r[4] === 'number' && geom.yBatt) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.yBatt(r[4]).toFixed(1), r: 3.5, class: 'g-titik g-titik-baterai' }));
      }
      if (sb.volt && typeof r[5] === 'number' && geom.yVolt) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.yVolt(r[5]).toFixed(1), r: 3.5, class: 'g-titik g-titik-volt' }));
      }
      if (sb.temp && typeof r[6] === 'number' && geom.yTemp) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.yTemp(r[6]).toFixed(1), r: 3.5, class: 'g-titik g-titik-suhu' }));
      }
    } else if (activeTab === 'jaringan') {
      if (seriesByTab.jaringan.rtt && typeof r[7] === 'number' && geom.yRtt) {
        hoverLayer.appendChild(el('circle', { cx: x.toFixed(1), cy: geom.yRtt(r[7]).toFixed(1), r: 3.5, class: 'g-titik g-titik-rtt' }));
      }
    }

    tampilTip(r, x);
  }

  function tampilTip(r, x) {
    var tip = document.getElementById('grafik-tip');
    if (!tip) return;
    var baris = ['<b>' + esc(formatJam(r[0])) + ' WIB</b>'];

    if (activeTab === 'tmat') {
      var st = seriesByTab.tmat;
      if (st.tmat) baris.push('TMAT: ' + (typeof r[1] === 'number' ? fmtAngka.format(r[1]) + ' cm' : '–'));
      if (st.soil) baris.push('Kelembapan: ' + (typeof r[3] === 'number' ? fmtAngka.format(r[3]) + '%' : '–'));
      if (st.rain) baris.push('Hujan: ' + (typeof r[2] === 'number' ? fmtAngka.format(r[2]) + ' mm' : '–'));
    } else if (activeTab === 'baterai') {
      baris.push('Baterai: ' + (typeof r[4] === 'number' ? fmtFixed(r[4], 0) + '% (' + labelBaterai(r[4]) + ')' : '–'));
      baris.push('Tegangan: ' + (typeof r[5] === 'number' ? fmtVolt.format(r[5]) + ' V' : '–'));
      baris.push('Suhu: ' + (typeof r[6] === 'number' ? fmtAngka.format(r[6]) + ' °C' : '–'));
    } else if (activeTab === 'jaringan') {
      baris.push('Latensi: ' + (typeof r[7] === 'number' ? fmtFixed(r[7], 0) + ' ms (' + labelSinyal(r[7]) + ')' : '–'));
      baris.push('Sambungan: ' + (r[8] ? esc(String(r[8]).toUpperCase()) : '–'));
      if (typeof r[9] === 'number') baris.push('Satelit: ' + fmtFixed(r[9], 0));
    }

    tip.innerHTML = baris.join('<br>');
    tip.hidden = false;

    var kotakSvg = svg.getBoundingClientRect();
    var kotakFig = tip.parentElement.getBoundingClientRect();
    var kiri = kotakSvg.left + x + 14;
    var lebarTip = tip.offsetWidth;
    if (kiri + lebarTip > kotakSvg.right - 6) kiri = kotakSvg.left + x - lebarTip - 14;
    if (kiri < kotakFig.left + 4) kiri = kotakFig.left + 4;
    tip.style.left = (kiri - kotakFig.left) + 'px';
    tip.style.top = (kotakSvg.top - kotakFig.top + 28) + 'px';
  }

  function sembunyiHover() {
    hover = null;
    var tip = document.getElementById('grafik-tip');
    if (tip) tip.hidden = true;
    clearLayer(hoverLayer);
  }

  function keTitik(clientX) {
    if (!geom) return null;
    var kotak = svg.getBoundingClientRect();
    var px = clientX - kotak.left;
    if (px < geom.kiri || px > geom.kiri + geom.plotW) return null;
    var rasio = (px - geom.kiri) / geom.plotW;
    return geom.t0 + rasio * (geom.t1 - geom.t0);
  }

  svg.addEventListener('mousemove', function (e) {
    if (drag || !geom) return;
    var t = keTitik(e.clientX);
    if (t == null) { if (hover) sembunyiHover(); return; }
    hover = { t: t };
    gambarHover();
  });

  svg.addEventListener('mouseleave', function () {
    if (hover) sembunyiHover();
  });

  function sentuhTitik(e) {
    if (!geom || !e.touches || !e.touches.length) return;
    var t = keTitik(e.touches[0].clientX);
    if (t == null) return;
    hover = { t: t };
    gambarHover();
  }

  svg.addEventListener('touchstart', sentuhTitik, { passive: true });
  svg.addEventListener('touchmove', sentuhTitik, { passive: true });

  // ---- Zoom ----------------------------------------------------------------

  function xToTime(clientX) {
    var rect = svg.getBoundingClientRect();
    var ratio = (clientX - rect.left - geom.kiri) / geom.plotW;
    ratio = Math.max(0, Math.min(1, ratio));
    return geom.t0 + ratio * (geom.t1 - geom.t0);
  }

  function zoomSekitarTengah(faktor, focusTime) {
    if (!geom) return;
    var curSpan = view.t1 - view.t0;
    var fullSpan = full.t1 - full.t0;
    if (fullSpan <= 0) return;
    var focus = typeof focusTime === 'number' ? focusTime : (view.t0 + curSpan / 2);
    var span = curSpan * faktor;
    if (span >= fullSpan) {
      view.t0 = full.t0;
      view.t1 = full.t1;
      draw();
      return;
    }
    var minSpan = Math.min(fullSpan, 6 * 3600000);
    if (span < minSpan) span = minSpan;
    var rasio = curSpan > 0 ? (focus - view.t0) / curSpan : 0.5;
    view.t0 = focus - rasio * span;
    view.t1 = view.t0 + span;
    if (view.t0 < full.t0) { view.t0 = full.t0; view.t1 = Math.min(full.t1, view.t0 + span); }
    if (view.t1 > full.t1) { view.t1 = full.t1; view.t0 = Math.max(full.t0, view.t1 - span); }
    draw();
  }

  function batalDrag() {
    if (!drag) return;
    drag = null;
    clearLayer(dragLayer);
  }

  svg.addEventListener('wheel', function (e) {
    if (!geom || !(e.ctrlKey || e.altKey)) return;
    e.preventDefault();
    var focus = xToTime(e.clientX);
    var faktor = e.deltaY > 0 ? 1.18 : 1 / 1.18;
    zoomSekitarTengah(faktor, focus);
  }, { passive: false });

  svg.addEventListener('mousedown', function (e) {
    if (!geom) return;
    var rect = svg.getBoundingClientRect();
    drag = { x0: e.clientX - rect.left, x1: e.clientX - rect.left };
    e.preventDefault();
  });

  window.addEventListener('mousemove', function (e) {
    if (!drag || !geom) return;
    var rect = svg.getBoundingClientRect();
    drag.x1 = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
    if (!dragLayer) {
      dragLayer = el('g', { class: 'g-drag-layer' });
      svg.appendChild(dragLayer);
    }
    clearLayer(dragLayer);
    if (Math.abs(drag.x1 - drag.x0) > 4) {
      var kiri = Math.min(drag.x0, drag.x1);
      var lebar = Math.abs(drag.x1 - drag.x0);
      dragLayer.appendChild(el('rect', {
        x: kiri.toFixed(1), y: geom.atas, width: lebar.toFixed(1), height: geom.bawah - geom.atas, class: 'g-pilih'
      }));
    }
  });

  window.addEventListener('mouseup', function () {
    if (!drag || !geom) return;
    var kiri = Math.min(drag.x0, drag.x1);
    var kanan = Math.max(drag.x0, drag.x1);
    drag = null;
    clearLayer(dragLayer);
    if (kanan - kiri < 6) return;
    var a = Math.max(0, Math.min(1, (kiri - geom.kiri) / geom.plotW));
    var b = Math.max(0, Math.min(1, (kanan - geom.kiri) / geom.plotW));
    var span = (geom.t1 - geom.t0) * (b - a);
    if (span < 6 * 3600000) return;
    view.t0 = geom.t0 + a * (geom.t1 - geom.t0);
    view.t1 = geom.t0 + b * (geom.t1 - geom.t0);
    draw();
  });

  window.addEventListener('blur', batalDrag);
  window.addEventListener('pointercancel', batalDrag);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') batalDrag();
  });

  svg.addEventListener('dblclick', function () {
    view.t0 = full.t0; view.t1 = full.t1; draw();
  });

  bindLegendCheckboxes();

  var btnZoomIn = document.getElementById('grafik-zoom-in');
  if (btnZoomIn) btnZoomIn.addEventListener('click', function () {
    zoomSekitarTengah(1 / 1.6);
  });
  var btnZoomOut = document.getElementById('grafik-zoom-out');
  if (btnZoomOut) btnZoomOut.addEventListener('click', function () {
    zoomSekitarTengah(1.6);
  });

  var reset = document.getElementById('grafik-reset');
  if (reset) reset.addEventListener('click', function () {
    view.t0 = full.t0; view.t1 = full.t1; draw();
  });

  var btnSalinImei = document.getElementById('btn-salin-imei');
  if (btnSalinImei) {
    btnSalinImei.addEventListener('click', function () {
      var imei = btnSalinImei.dataset.imei || '';
      if (!imei) return;
      function selesai(ok) {
        if (window.TMATGambar && window.TMATGambar.tampilToast) {
          window.TMATGambar.tampilToast(ok ? 'IMEI disalin.' : 'Gagal menyalin IMEI.');
        }
      }
      if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(imei).then(function () { selesai(true); }).catch(function () {
          try {
            var ta = document.createElement('textarea');
            ta.value = imei;
            ta.style.position = 'fixed';
            ta.style.left = '-9999px';
            document.body.appendChild(ta);
            ta.select();
            var ok = document.execCommand('copy');
            ta.remove();
            selesai(ok);
          } catch (e) { selesai(false); }
        });
      } else {
        try {
          var ta2 = document.createElement('textarea');
          ta2.value = imei;
          ta2.style.position = 'fixed';
          ta2.style.left = '-9999px';
          document.body.appendChild(ta2);
          ta2.select();
          var ok2 = document.execCommand('copy');
          ta2.remove();
          selesai(ok2);
        } catch (e) { selesai(false); }
      }
    });
  }

  var tunda = null;
  window.addEventListener('resize', function () {
    clearTimeout(tunda);
    tunda = setTimeout(draw, 150);
  });

  // Gambar ulang langsung saat tema berubah
  document.addEventListener('tmat:theme-change', function () {
    draw();
  });

  // ---- Salin gambar PNG 2x sesuai tema aktif -------------------------------

  function token(nama, cadangan) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(nama).trim();
    return v || cadangan;
  }

  function gayaEkspor() {
    // Selalu mode terang agar rapi ditempel ke WhatsApp, Word, dan slide laporan
    var tmat = '#090B0C';
    var tanah = '#B85D00';
    var hujan = '#0084CC';
    var hujanGaris = 'rgba(0,132,204,0.18)';
    var baterai = '#008A38';
    var volt = '#0070AD';
    var suhu = '#B85D00';
    var rtt = '#3F6212';
    var kering = '#B43C09';
    var dangkal = '#1D4ED8';
    var bahaya = '#CC0012';
    var waspada = '#B85D00';
    var ok = '#008A38';
    var redup = '#5A6B70';
    var garis = '#EDF0F0';
    var sumbu = '#E3E7E8';
    var permukaan = '#FFFFFF';
    return ''
      + 'text{font-family:"Mona Sans",system-ui,-apple-system,"Segoe UI",sans-serif;font-size:12px}'
      + '.g-grid{stroke:' + garis + ';stroke-width:1}'
      + '.g-axis{stroke:' + sumbu + ';stroke-width:1}'
      + '.g-hujan-grid{stroke:' + hujanGaris + ';stroke-width:1;stroke-dasharray:3 4}'
      + '.g-batas-kering{stroke:' + kering + ';stroke-width:1;stroke-dasharray:4 3;opacity:.78}'
      + '.g-batas-dangkal{stroke:' + dangkal + ';stroke-width:1;stroke-dasharray:4 3;opacity:.78}'
      + '.g-batas-baterai-lemah{stroke:' + bahaya + ';stroke-width:1;stroke-dasharray:4 3;opacity:.8}'
      + '.g-batas-baterai-waspada{stroke:' + waspada + ';stroke-width:1;stroke-dasharray:4 3;opacity:.8}'
      + '.g-batas-rtt-baik{stroke:' + ok + ';stroke-width:1;stroke-dasharray:4 3;opacity:.8}'
      + '.g-batas-rtt-waspada{stroke:' + bahaya + ';stroke-width:1;stroke-dasharray:4 3;opacity:.8}'
      + '.g-batas-teks{font-size:11px;font-weight:600;paint-order:stroke;stroke:' + permukaan + ';stroke-width:3px;stroke-linejoin:round}'
      + '.g-batas-teks-kering{fill:' + kering + '}'
      + '.g-batas-teks-dangkal{fill:' + dangkal + '}'
      + '.g-batas-teks-waspada{fill:' + waspada + '}'
      + '.g-batas-teks-ok{fill:' + ok + '}'
      + '.g-label{fill:' + redup + ';font-family:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11px}'
      + '.g-judul-sumbu{fill:' + redup + ';font-weight:500}'
      + '.g-garis{fill:none;stroke-width:1.85;stroke-linejoin:round;stroke-linecap:round}'
      + '.g-tmat{stroke:' + tmat + '}'
      + '.g-tanah{stroke:' + tanah + ';stroke-width:1.4;stroke-dasharray:5 3}'
      + '.g-batang{fill:' + hujan + '}'
      + '.g-baterai{stroke:' + baterai + '}'
      + '.g-volt{stroke:' + volt + ';stroke-width:1.4;stroke-dasharray:5 3}'
      + '.g-suhu{stroke:' + suhu + ';stroke-width:1.4;stroke-dasharray:2 3}'
      + '.g-rtt{stroke:' + rtt + '}'
      + '.g-silang,.g-titik,.g-pilih{display:none}';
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

  function potongTeks(ctx, teks, maksLebar) {
    var s = String(teks || '');
    if (ctx.measureText(s).width <= maksLebar) return s;
    while (s.length > 1 && ctx.measureText(s + '...').width > maksLebar) {
      s = s.slice(0, -1);
    }
    return s + '...';
  }

  function buatPng(cb) {
    var waitFonts = (document.fonts && document.fonts.ready)
      ? document.fonts.ready.catch(function () { return null; })
      : Promise.resolve();

    waitFonts.then(function () {
      var W = EXPORT_PLOT_W;
      var H = EXPORT_PLOT_H;
      var nama = ((document.getElementById('grafik-nama') || {}).textContent || '').trim();
      var rentang = ((document.getElementById('grafik-rentang') || {}).textContent || '').trim();
      var tabLabel = activeTab === 'baterai' ? 'Baterai' : (activeTab === 'jaringan' ? 'Jaringan' : 'TMAT dan hujan');
      var sub = [tabLabel, rentang].filter(Boolean).join(' · ');
      var stamp = (window.TMATGambar && window.TMATGambar.stempelSekarang) ? window.TMATGambar.stempelSekarang() : '';
      var skala = 2;

      var kanvas = document.createElement('canvas');
      kanvas.width = EXPORT_TOTAL_W * skala;
      kanvas.height = EXPORT_TOTAL_H * skala;
      var ctx = kanvas.getContext('2d');
      ctx.scale(skala, skala);
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(0, 0, EXPORT_TOTAL_W, EXPORT_TOTAL_H);

      var stampW = 0;
      if (stamp) {
        ctx.fillStyle = '#5A6B70';
        ctx.font = '400 11.5px "Mona Sans",system-ui,-apple-system,"Segoe UI",sans-serif';
        ctx.textAlign = 'right';
        stampW = ctx.measureText(stamp).width + 16;
        ctx.fillText(stamp, EXPORT_TOTAL_W - EXPORT_PAD_X, EXPORT_PAD_TOP + 18);
      }

      ctx.textAlign = 'left';
      ctx.fillStyle = '#090B0C';
      ctx.font = '600 20px "Mona Sans",system-ui,-apple-system,"Segoe UI",sans-serif';
      ctx.fillText(potongTeks(ctx, nama, EXPORT_PLOT_W - stampW), EXPORT_PAD_X, EXPORT_PAD_TOP + 20);
      ctx.fillStyle = '#5A6B70';
      ctx.font = '13px "Mona Sans",system-ui,-apple-system,"Segoe UI",sans-serif';
      ctx.fillText(potongTeks(ctx, sub, EXPORT_PLOT_W), EXPORT_PAD_X, EXPORT_PAD_TOP + 44);

      var gayaSeri = {
        tmat: { warna: '#090B0C', jenis: 'garis', dash: [] },
        soil: { warna: '#B85D00', jenis: 'garis', dash: [5, 3] },
        rain: { warna: '#0084CC', jenis: 'batang', dash: [] },
        batt: { warna: '#008A38', jenis: 'garis', dash: [] },
        volt: { warna: '#0070AD', jenis: 'garis', dash: [5, 3] },
        temp: { warna: '#B85D00', jenis: 'garis', dash: [2, 3] },
        rtt: { warna: '#3F6212', jenis: 'garis', dash: [] }
      };
      var defsLeg = TAB_LEGEND[activeTab] || [];
      var aktifLeg = seriesByTab[activeTab] || {};
      var lx = EXPORT_PAD_X;
      var ly = EXPORT_PAD_TOP + 72;
      ctx.font = '12.5px "Mona Sans",system-ui,-apple-system,"Segoe UI",sans-serif';
      defsLeg.forEach(function (d) {
        if (!aktifLeg[d.key]) return;
        var info = gayaSeri[d.key];
        if (!info) return;
        ctx.save();
        if (info.jenis === 'batang') {
          ctx.fillStyle = info.warna;
          ctx.fillRect(lx, ly - 9, 12, 10);
        } else {
          ctx.strokeStyle = info.warna;
          ctx.lineWidth = 2;
          ctx.setLineDash(info.dash);
          ctx.beginPath();
          ctx.moveTo(lx, ly - 4);
          ctx.lineTo(lx + 16, ly - 4);
          ctx.stroke();
        }
        ctx.restore();
        ctx.fillStyle = '#374347';
        var tx = lx + (info.jenis === 'batang' ? 17 : 21);
        ctx.fillText(d.label, tx, ly);
        lx = tx + ctx.measureText(d.label).width + 20;
      });

      // Render ulang grafik secara offscreen dengan dimensi desktop penuh
      var eksporSvg = document.createElementNS(NS, 'svg');
      renderGrafikKeSvg(eksporSvg, W, H);
      eksporSvg.setAttribute('xmlns', NS);
      eksporSvg.setAttribute('width', W);
      eksporSvg.setAttribute('height', H);
      var gaya = document.createElementNS(NS, 'style');
      gaya.textContent = gayaEkspor();
      eksporSvg.insertBefore(gaya, eksporSvg.firstChild);

      var xml = new XMLSerializer().serializeToString(eksporSvg);
      var url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' }));
      var img = new Image();
      img.onload = function () {
        ctx.drawImage(img, EXPORT_PAD_X, EXPORT_PAD_TOP + EXPORT_HEAD_H, W, H);
        ctx.fillStyle = '#5A6B70';
        ctx.font = '400 10.5px "Mona Sans",system-ui,-apple-system,"Segoe UI",sans-serif';
        ctx.textAlign = 'left';
        ctx.fillText('Arsip TMAT Netra360 · Sumber data: datalab.netra360.id', EXPORT_PAD_X, EXPORT_TOTAL_H - EXPORT_PAD_BOTTOM + 4);
        URL.revokeObjectURL(url);
        kanvas.toBlob(function (blob) { cb(blob); }, 'image/png');
      };
      img.onerror = function () { URL.revokeObjectURL(url); cb(null); };
      img.src = url;
    });
  }

  function beriStatus(teks) {
    var s = document.getElementById('grafik-status');
    if (s) s.textContent = teks;
  }

  function unduhPng(blob) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'grafik-' + activeTab + '-' + new Date().toISOString().slice(0, 10) + '.png';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
  }

  var salin = document.getElementById('grafik-salin');
  if (salin) salin.addEventListener('click', function () {
    beriStatus('Menyiapkan gambar...');
    var namaFile = 'grafik-' + activeTab + '-' + new Date().toISOString().slice(0, 10) + '.png';
    var namaAlat = ((document.getElementById('grafik-nama') || {}).textContent || '').trim();
    if (window.TMATGambar) {
      var blobPromise = new Promise(function (resolve, reject) {
        buatPng(function (blob) {
          if (blob) resolve(blob);
          else reject(new Error('Gagal membuat gambar'));
        });
      });
      window.TMATGambar.salinAtauPratinjau(blobPromise, {
        judul: 'Grafik ' + (activeTab === 'baterai' ? 'Baterai' : (activeTab === 'jaringan' ? 'Jaringan' : 'TMAT dan hujan')) + (namaAlat ? (': ' + namaAlat) : ''),
        namaFile: namaFile,
        tombolEl: salin,
        statusEl: document.getElementById('grafik-status')
      });
      return;
    }
    buatPng(function (blob) {
      if (!blob) { beriStatus('Gagal membuat gambar.'); return; }
      unduhPng(blob);
      beriStatus('File PNG langsung diunduh.');
    });
  });

  var btnSalinTabelJam = document.getElementById('btn-salin-tabel-jam');
  if (btnSalinTabelJam) {
    btnSalinTabelJam.addEventListener('click', function () {
      var tableEl = document.getElementById('tabel-jam') || document.querySelector('table.tabel-jam');
      if (!tableEl || !window.TMATGambar) return;
      var namaAlat = ((document.getElementById('grafik-nama') || {}).textContent || 'Stasiun').trim();
      var rentang = ((document.getElementById('grafik-rentang') || {}).textContent || '').trim();
      var pagerSpan = document.querySelector('.pager .label');
      var infoHal = pagerSpan ? pagerSpan.textContent.trim() : '';
      var spec = window.TMATGambar.ekstrakDariTabelDom(tableEl, {
        judul: 'Angka per jam: ' + namaAlat,
        subjudul: [rentang, infoHal].filter(Boolean).join(' · ')
      });
      var blobPromise = window.TMATGambar.renderTabelKeBlob(spec);
      window.TMATGambar.salinAtauPratinjau(blobPromise, {
        judul: 'Angka per jam: ' + namaAlat,
        namaFile: 'tabel-jam-' + new Date().toISOString().slice(0, 10) + '.png',
        tombolEl: btnSalinTabelJam,
        statusEl: document.getElementById('tabel-jam-status')
      });
    });
  }

  // ---- Pengurutan & paginasi tabel angka per jam (progresif) ---------------

  function initTabelJam() {
    var table = document.getElementById('tabel-jam') || document.querySelector('table.tabel-jam');
    if (!table) return;
    var tbody = table.querySelector('tbody');
    var thead = table.querySelector('thead');
    if (!tbody || !thead) return;
    // Hanya aktifkan mode klien penuh bila baris JSON punya data lengkap (>= 10 kolom)
    var richRows = rows.length > 0 && rows[0].length >= 10;
    if (!richRows) return;

    var COL_INDEX = {
      waktu: 0,
      tmat: 1,
      hujan: 2,
      tanah: 3,
      baterai: 4,
      jaringan: 7,
      satelit: 9
    };

    var params = new URLSearchParams(window.location.search);
    var tState = {
      urut: COL_INDEX[params.get('urut')] !== undefined ? params.get('urut') : 'waktu',
      arah: params.get('arah') === 'asc' ? 'asc' : 'desc',
      per: [25, 50, 100].indexOf(Number(params.get('per'))) !== -1 ? Number(params.get('per')) : 50,
      hal: Math.max(1, Number(params.get('hal')) || 1)
    };

    var IKON_NAIK = '<svg class="ikon-kecil" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 9.5v-7m0 0L3 5.5m3-3 3 3"/></svg>';
    var IKON_TURUN = '<svg class="ikon-kecil" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 2.5v7m0 0-3-3m3 3 3-3"/></svg>';

    var KOLOM = [
      ['waktu', 'Waktu'],
      ['tmat', 'TMAT cm'],
      ['hujan', 'Hujan mm'],
      ['tanah', 'Tanah %'],
      ['baterai', 'Baterai %'],
      ['jaringan', 'Jaringan ms'],
      ['satelit', 'Satelit']
    ];

    function buildHref(overrides) {
      var p = new URLSearchParams(window.location.search);
      var next = {
        urut: tState.urut,
        arah: tState.arah,
        hal: tState.hal,
        per: tState.per
      };
      for (var k in overrides) {
        if (Object.prototype.hasOwnProperty.call(overrides, k)) next[k] = overrides[k];
      }
      p.set('urut', next.urut);
      p.set('arah', next.arah);
      p.set('hal', String(next.hal));
      p.set('per', String(next.per));
      return window.location.pathname + '?' + p.toString();
    }

    function renderTable() {
      var idx = COL_INDEX[tState.urut] !== undefined ? COL_INDEX[tState.urut] : 0;
      var desc = tState.arah === 'desc';
      var isi = [];
      var kosong = [];
      rows.forEach(function (r) {
        if (typeof r[idx] === 'number' && isFinite(r[idx])) isi.push(r);
        else kosong.push(r);
      });
      isi.sort(function (a, b) {
        return desc ? (b[idx] - a[idx]) : (a[idx] - b[idx]);
      });
      var sorted = isi.concat(kosong);

      var total = sorted.length;
      var maxHal = Math.max(1, Math.ceil(total / tState.per));
      if (tState.hal > maxHal) tState.hal = maxHal;
      var start = (tState.hal - 1) * tState.per;
      var slice = sorted.slice(start, start + tState.per);

      // Header dengan indikator arah urut
      thead.innerHTML = '<tr>' + KOLOM.map(function (col) {
        var key = col[0];
        var judul = col[1];
        var nextArah = (tState.urut === key && tState.arah === 'desc') ? 'asc' : 'desc';
        var ikon = tState.urut === key ? (tState.arah === 'asc' ? IKON_NAIK : IKON_TURUN) : '';
        return (
          '<th scope="col"><a href="' + esc(buildHref({ urut: key, arah: nextArah, hal: 1 })) + '" ' +
          'data-sort-col="' + esc(key) + '" data-sort-dir="' + esc(nextArah) + '">' +
          esc(judul) + ikon + '</a></th>'
        );
      }).join('') + '</tr>';

      // Isi baris
      if (!slice.length) {
        tbody.innerHTML = '<tr><td colspan="7" class="kosong-panel">Tidak ada baris.</td></tr>';
      } else {
        tbody.innerHTML = slice.map(function (r) {
          var z = zonaTmat(r[1]);
          return (
            '<tr>' +
              '<th scope="row">' + esc(formatLengkap(r[0])) + '</th>' +
              '<td class="v ' + esc(z) + '">' + fmtFixed(r[1], 1) + '</td>' +
              '<td class="v">' + fmtFixed(r[2], 1) + '</td>' +
              '<td class="v">' + fmtFixed(r[3], 1) + '</td>' +
              '<td class="v">' + fmtFixed(r[4], 0) + '</td>' +
              '<td class="v">' + fmtFixed(r[7], 0) + '</td>' +
              '<td class="v">' + fmtFixed(r[9], 0) + '</td>' +
            '</tr>'
          );
        }).join('');
      }

      // Perbarui kontrol paginasi tanpa merusak fallback URL
      var pagerEls = document.querySelectorAll('.pager');
      var pagerHtmlParts = [];
      if (tState.hal > 1) {
        pagerHtmlParts.push(
          '<a class="btn btn-sm btn-kecil" href="' + esc(buildHref({ hal: tState.hal - 1 })) + '" data-page="' + (tState.hal - 1) + '">Sebelumnya</a>'
        );
      }
      pagerHtmlParts.push('<span class="label">Halaman ' + tState.hal + ' dari ' + maxHal + ' · ' + total + ' baris</span>');
      if (tState.hal < maxHal) {
        pagerHtmlParts.push(
          '<a class="btn btn-sm btn-kecil" href="' + esc(buildHref({ hal: tState.hal + 1 })) + '" data-page="' + (tState.hal + 1) + '">Berikutnya</a>'
        );
      }
      pagerHtmlParts.push('<span class="label">Baris per halaman</span>');
      [25, 50, 100].forEach(function (n) {
        var cur = tState.per === n ? ' aria-current="page"' : '';
        pagerHtmlParts.push(
          '<a class="btn btn-sm btn-kecil" href="' + esc(buildHref({ per: n, hal: 1 })) + '" data-per="' + n + '"' + cur + '>' + n + '</a>'
        );
      });
      pagerEls.forEach(function (pEl) {
        pEl.innerHTML = pagerHtmlParts.join('');
      });
    }

    thead.addEventListener('click', function (e) {
      var a = e.target.closest('a[data-sort-col]');
      if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      var col = a.dataset.sortCol;
      tState.arah = (tState.urut === col && tState.arah === 'desc') ? 'asc' : 'desc';
      tState.urut = col;
      tState.hal = 1;
      renderTable();
      try { window.history.replaceState(null, '', buildHref({})); } catch (err) { /* abaikan */ }
    });

    document.addEventListener('click', function (e) {
      var pLink = e.target.closest('.pager a');
      if (!pLink || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (pLink.dataset.page) {
        e.preventDefault();
        tState.hal = Number(pLink.dataset.page) || 1;
        renderTable();
        try { window.history.replaceState(null, '', buildHref({})); } catch (err) { /* abaikan */ }
      } else if (pLink.dataset.per) {
        e.preventDefault();
        tState.per = Number(pLink.dataset.per) || 50;
        tState.hal = 1;
        renderTable();
        try { window.history.replaceState(null, '', buildHref({})); } catch (err) { /* abaikan */ }
      }
    });

    renderTable();
  }

  draw();
  initTabelJam();
}());
