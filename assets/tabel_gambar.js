/* Mesin render tabel ke PNG 2x mode terang + modal salin gambar adaptif (HTTP dan HTTPS) */
(function () {
  'use strict';

  var FONT_SANS = '"Mona Sans", system-ui, -apple-system, "Segoe UI", sans-serif';
  var FONT_MONO = '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

  var PALET = {
    bg: '#FFFFFF',
    headBg: '#F4F6F6',
    headTopBg: '#EAEEEE',
    zebra: '#FAFBFB',
    groupBg: '#EFF2F2',
    footerBg: '#F4F6F6',
    line: '#E3E7E8',
    lineStrong: '#CFD6D8',
    ink: '#090B0C',
    ink2: '#374347',
    muted: '#5A6B70',
    tones: {
      's-aktif': { bg: '#E6F6EC', fg: '#006B2B' },
      'resp-ok': { bg: '#E6F6EC', fg: '#006B2B' },
      's-lambat': { bg: '#FEF3E6', fg: '#9A4D00' },
      'resp-warn': { bg: '#FEF3E6', fg: '#9A4D00' },
      's-tidak': { bg: '#FDECEC', fg: '#B30010' },
      'resp-danger': { bg: '#FDECEC', fg: '#B30010' },
      'tag-info': { bg: '#EBF5FB', fg: '#005A8D' },
      'resp-muted': { bg: '#F1F3F3', fg: '#4B595E' },
      'kering': { bg: '#FFF4ED', fg: '#B43C09' },
      'dangkal': { bg: '#EFF6FF', fg: '#1D4ED8' },
      'ideal': { bg: '#FFFFFF', fg: '#090B0C' },
      'kosong': { bg: '#F4F6F6', fg: '#5A6B70' }
    }
  };

  function normCell(cell, colDef) {
    if (cell === null || cell === undefined) {
      return { text: '', align: (colDef && colDef.align) || 'left', mono: Boolean(colDef && colDef.mono) };
    }
    if (typeof cell === 'object') {
      return {
        text: cell.text === null || cell.text === undefined ? '' : String(cell.text),
        sub: cell.sub ? String(cell.sub) : '',
        tone: cell.tone || '',
        pill: Boolean(cell.pill),
        align: cell.align || (colDef && colDef.align) || 'left',
        mono: cell.mono !== undefined ? Boolean(cell.mono) : Boolean(colDef && colDef.mono),
        bold: Boolean(cell.bold),
        bg: cell.bg || '',
        color: cell.color || ''
      };
    }
    return {
      text: String(cell),
      sub: '',
      tone: '',
      pill: false,
      align: (colDef && colDef.align) || 'left',
      mono: Boolean(colDef && colDef.mono),
      bold: false,
      bg: '',
      color: ''
    };
  }

  function wrapLines(ctx, text, maxWidth, maxLines) {
    var clean = String(text || '').trim();
    if (!clean) return [''];
    if (ctx.measureText(clean).width <= maxWidth) return [clean];
    var words = clean.split(/\s+/);
    var lines = [];
    var line = '';
    for (var i = 0; i < words.length; i += 1) {
      var w = words[i];
      var candidate = line ? (line + ' ' + w) : w;
      if (ctx.measureText(candidate).width <= maxWidth) {
        line = candidate;
      } else {
        if (line) {
          lines.push(line);
          if (lines.length >= maxLines) {
            lines[maxLines - 1] = truncateText(ctx, lines[maxLines - 1] + ' ' + w, maxWidth);
            return lines;
          }
          line = w;
        } else {
          lines.push(truncateText(ctx, w, maxWidth));
          if (lines.length >= maxLines) return lines;
          line = '';
        }
      }
    }
    if (line) lines.push(truncateText(ctx, line, maxWidth));
    return lines.length ? lines : [''];
  }

  function truncateText(ctx, text, maxWidth) {
    if (ctx.measureText(text).width <= maxWidth) return text;
    var s = text;
    while (s.length > 1 && ctx.measureText(s + '...').width > maxWidth) {
      s = s.slice(0, -1);
    }
    return s + '...';
  }

  function stempelSekarang() {
    try {
      var d = new Date();
      var tgl = new Intl.DateTimeFormat('id-ID', {
        timeZone: 'Asia/Jakarta',
        day: 'numeric',
        month: 'long',
        year: 'numeric'
      }).format(d);
      var jam = new Intl.DateTimeFormat('id-ID', {
        timeZone: 'Asia/Jakarta',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false
      }).format(d).replace(':', '.');
      return 'Dicetak ' + tgl + ' pukul ' + jam + ' WIB';
    } catch (e) {
      return '';
    }
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    var rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function renderTabelKeBlob(spec) {
    var waitFonts = (document.fonts && document.fonts.ready)
      ? document.fonts.ready.catch(function () { return null; })
      : Promise.resolve();

    return waitFonts.then(function () {
      var headers = spec.headers || [];
      var rows = spec.rows || [];
      var footerRow = spec.footerRow || null;
      var headerTop = spec.headerTop || null;
      var padX = 22;
      var padTop = 20;
      var padBottom = 18;
      var cellPadX = 10;
      var cellPadY = 7;
      var lineH = 15;
      var subLineH = 13;
      var maxLines = spec.maxLines || 3;
      var isCompact = Boolean(spec.compact);
      if (isCompact) {
        cellPadX = 6;
        cellPadY = 5;
        lineH = 14;
      }

      var meas = document.createElement('canvas').getContext('2d');
      var fontSize = isCompact ? 11 : 11.5;
      var headFontSize = isCompact ? 10.5 : 11;

      var colWidths = headers.map(function (h, ci) {
        var minW = h.minW || (isCompact ? 42 : 56);
        var maxW = h.maxW || 260;
        meas.font = '600 ' + headFontSize + 'px ' + FONT_SANS;
        var need = meas.measureText(String(h.label || '')).width + cellPadX * 2 + 4;
        var sampleRows = rows.slice(0, 120);
        for (var r = 0; r < sampleRows.length; r += 1) {
          var row = sampleRows[r];
          if (row && row.group) continue;
          var cells = (row && row.cells) || [];
          var c = normCell(cells[ci], h);
          meas.font = (c.bold ? '600 ' : '400 ') + fontSize + 'px ' + (c.mono ? FONT_MONO : FONT_SANS);
          var w = meas.measureText(c.text).width + cellPadX * 2 + (c.pill ? 16 : 4);
          if (c.sub) {
            meas.font = '400 10px ' + FONT_SANS;
            w = Math.max(w, meas.measureText(c.sub).width + cellPadX * 2 + 4);
          }
          if (w > need) need = w;
        }
        if (footerRow && footerRow[ci] !== undefined) {
          var fc = normCell(footerRow[ci], h);
          meas.font = '600 ' + fontSize + 'px ' + (fc.mono ? FONT_MONO : FONT_SANS);
          need = Math.max(need, meas.measureText(fc.text).width + cellPadX * 2 + 6);
        }
        return Math.max(minW, Math.min(maxW, Math.ceil(need)));
      });

      var tableW = colWidths.reduce(function (a, b) { return a + b; }, 0);
      var minCanvasW = Math.max(tableW, spec.minWidth || 960);
      if (minCanvasW > tableW && headers.length > 0) {
        var extra = minCanvasW - tableW;
        var baseSum = tableW || headers.length;
        var distributed = 0;
        for (var ew = 0; ew < colWidths.length; ew += 1) {
          var add = ew === colWidths.length - 1
            ? (extra - distributed)
            : Math.floor(extra * (colWidths[ew] / baseSum));
          colWidths[ew] += add;
          distributed += add;
        }
        tableW = minCanvasW;
      }

      // Hitung tinggi header laporan
      var titleH = spec.judul ? 26 : 0;
      var subH = spec.subjudul ? 19 : 0;
      var headBlockH = titleH + subH + (titleH || subH ? 14 : 0);

      // Header tabel
      var topHeadH = headerTop ? 24 : 0;
      var colHeadH = isCompact ? 28 : 34;

      // Pra-hitung baris dan tinggi
      var prepared = rows.map(function (row) {
        if (row && row.group) {
          return { group: String(row.group), height: 26 };
        }
        var cells = (row && row.cells) || [];
        var maxH = 0;
        var normCells = headers.map(function (h, ci) {
          var c = normCell(cells[ci], h);
          var innerW = Math.max(18, colWidths[ci] - cellPadX * 2 - (c.pill ? 12 : 0));
          meas.font = (c.bold ? '600 ' : '400 ') + fontSize + 'px ' + (c.mono ? FONT_MONO : FONT_SANS);
          var lines = wrapLines(meas, c.text, innerW, maxLines);
          var ch = lines.length * lineH + (c.sub ? subLineH : 0) + cellPadY * 2 + (c.pill ? 4 : 0);
          if (ch > maxH) maxH = ch;
          c.lines = lines;
          return c;
        });
        return { cells: normCells, height: Math.max(isCompact ? 26 : 30, maxH) };
      });

      var footerH = 0;
      var normFooter = null;
      if (footerRow) {
        normFooter = headers.map(function (h, ci) {
          var fc = normCell(footerRow[ci], h);
          fc.bold = true;
          var innerW = Math.max(18, colWidths[ci] - cellPadX * 2);
          meas.font = '600 ' + fontSize + 'px ' + (fc.mono ? FONT_MONO : FONT_SANS);
          fc.lines = wrapLines(meas, fc.text, innerW, 2);
          footerH = Math.max(footerH, fc.lines.length * lineH + cellPadY * 2 + 2);
          return fc;
        });
      }

      var bodyH = prepared.reduce(function (acc, r) { return acc + r.height; }, 0);
      var noteH = 26;
      var totalW = tableW + padX * 2;
      var totalH = padTop + headBlockH + topHeadH + colHeadH + bodyH + footerH + noteH + padBottom;

      // Pilih skala DPI aman agar tidak melebihi batas kanvas browser
      var scale = 2;
      if (totalW * scale > 14000 || totalH * scale > 14000) scale = 1.5;
      if (totalW * scale > 14000 || totalH * scale > 14000) scale = 1;

      var canvas = document.createElement('canvas');
      canvas.width = Math.ceil(totalW * scale);
      canvas.height = Math.ceil(totalH * scale);
      var ctx = canvas.getContext('2d');
      ctx.scale(scale, scale);

      // Latar putih mode terang
      ctx.fillStyle = PALET.bg;
      ctx.fillRect(0, 0, totalW, totalH);

      // Judul, subjudul, dan stempel waktu
      var y = padTop;
      var stamp = stempelSekarang();
      if (spec.judul) {
        var stampReserve = 0;
        if (stamp) {
          ctx.fillStyle = PALET.muted;
          ctx.font = '400 11px ' + FONT_SANS;
          ctx.textAlign = 'right';
          ctx.textBaseline = 'top';
          stampReserve = ctx.measureText(stamp).width + 16;
          ctx.fillText(stamp, totalW - padX, y + 4);
        }
        ctx.fillStyle = PALET.ink;
        ctx.font = '600 18px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(truncateText(ctx, String(spec.judul), Math.max(120, tableW - stampReserve)), padX, y);
        y += titleH;
      }
      if (spec.subjudul) {
        ctx.fillStyle = PALET.muted;
        ctx.font = '400 12px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(truncateText(ctx, String(spec.subjudul), tableW), padX, y);
        y += subH;
      }
      if (titleH || subH) y += 14;

      var tableStartY = y;
      ctx.textBaseline = 'middle';

      // Header atas opsional (untuk Matriks 24 jam)
      if (headerTop && headerTop.length) {
        var hx = padX;
        var colCursor = 0;
        for (var t = 0; t < headerTop.length; t += 1) {
          var grp = headerTop[t];
          var span = Math.max(1, grp.colspan || 1);
          var spanW = 0;
          for (var s = 0; s < span && colCursor + s < colWidths.length; s += 1) {
            spanW += colWidths[colCursor + s];
          }
          ctx.fillStyle = PALET.headTopBg;
          ctx.fillRect(hx, y, spanW, topHeadH);
          ctx.strokeStyle = PALET.line;
          ctx.lineWidth = 1;
          ctx.strokeRect(hx + 0.5, y + 0.5, spanW, topHeadH);
          ctx.fillStyle = PALET.ink2;
          ctx.font = '600 ' + headFontSize + 'px ' + FONT_SANS;
          ctx.textAlign = grp.align || 'center';
          var gx = grp.align === 'left' ? (hx + cellPadX) : (hx + spanW / 2);
          ctx.fillText(truncateText(ctx, String(grp.label || ''), spanW - 8), gx, y + topHeadH / 2);
          hx += spanW;
          colCursor += span;
        }
        y += topHeadH;
      }

      // Header kolom
      var cx = padX;
      for (var ci = 0; ci < headers.length; ci += 1) {
        var hDef = headers[ci];
        var cw = colWidths[ci];
        ctx.fillStyle = PALET.headBg;
        ctx.fillRect(cx, y, cw, colHeadH);
        ctx.fillStyle = PALET.ink2;
        ctx.font = '600 ' + headFontSize + 'px ' + FONT_SANS;
        ctx.textAlign = hDef.align === 'right' ? 'right' : (hDef.align === 'center' ? 'center' : 'left');
        var tx = hDef.align === 'right' ? (cx + cw - cellPadX) : (hDef.align === 'center' ? (cx + cw / 2) : (cx + cellPadX));
        ctx.fillText(truncateText(ctx, String(hDef.label || ''), cw - cellPadX * 2), tx, y + colHeadH / 2);
        cx += cw;
      }
      ctx.strokeStyle = PALET.lineStrong;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padX, y + colHeadH - 0.5);
      ctx.lineTo(padX + tableW, y + colHeadH - 0.5);
      ctx.stroke();
      y += colHeadH;

      // Isi baris
      var dataIndex = 0;
      for (var ri = 0; ri < prepared.length; ri += 1) {
        var pr = prepared[ri];
        if (pr.group) {
          ctx.fillStyle = PALET.groupBg;
          ctx.fillRect(padX, y, tableW, pr.height);
          ctx.fillStyle = PALET.ink;
          ctx.font = '600 11.5px ' + FONT_SANS;
          ctx.textAlign = 'left';
          ctx.fillText(pr.group, padX + cellPadX, y + pr.height / 2);
          ctx.strokeStyle = PALET.line;
          ctx.beginPath();
          ctx.moveTo(padX, y + pr.height - 0.5);
          ctx.lineTo(padX + tableW, y + pr.height - 0.5);
          ctx.stroke();
          y += pr.height;
          continue;
        }

        var rowBg = (dataIndex % 2 === 1) ? PALET.zebra : PALET.bg;
        ctx.fillStyle = rowBg;
        ctx.fillRect(padX, y, tableW, pr.height);
        dataIndex += 1;

        var rx = padX;
        for (var cj = 0; cj < pr.cells.length; cj += 1) {
          var cell = pr.cells[cj];
          var wCol = colWidths[cj];
          var tone = cell.tone ? PALET.tones[cell.tone] : null;

          if (!cell.pill && (cell.bg || (tone && tone.bg && tone.bg !== '#FFFFFF'))) {
            ctx.fillStyle = cell.bg || tone.bg;
            ctx.fillRect(rx, y, wCol, pr.height);
          }

          var fg = cell.color || (tone ? tone.fg : PALET.ink);
          var textAlign = cell.align === 'right' ? 'right' : (cell.align === 'center' ? 'center' : 'left');
          ctx.font = (cell.bold ? '600 ' : '400 ') + fontSize + 'px ' + (cell.mono ? FONT_MONO : FONT_SANS);

          var contentH = cell.lines.length * lineH + (cell.sub ? subLineH : 0);
          var startY = y + (pr.height - contentH) / 2 + lineH / 2;

          if (cell.pill && cell.text) {
            var pTxt = truncateText(ctx, cell.text, Math.max(20, wCol - cellPadX * 2 - 12));
            var pW = Math.min(wCol - 8, ctx.measureText(pTxt).width + 14);
            var pH = 20;
            var pX = textAlign === 'right' ? (rx + wCol - cellPadX - pW) : (textAlign === 'center' ? (rx + (wCol - pW) / 2) : (rx + cellPadX));
            var pY = y + (pr.height - pH - (cell.sub ? subLineH : 0)) / 2;
            ctx.fillStyle = (tone && tone.bg) || '#F1F3F3';
            drawRoundedRect(ctx, pX, pY, pW, pH, 999);
            ctx.fill();
            ctx.fillStyle = fg;
            ctx.textAlign = 'center';
            ctx.fillText(pTxt, pX + pW / 2, pY + pH / 2 + 0.5);
            if (cell.sub) {
              ctx.fillStyle = PALET.muted;
              ctx.font = '400 10px ' + FONT_SANS;
              ctx.textAlign = textAlign;
              var subTx = textAlign === 'right' ? (rx + wCol - cellPadX) : (textAlign === 'center' ? (rx + wCol / 2) : (rx + cellPadX));
              ctx.fillText(truncateText(ctx, cell.sub, wCol - cellPadX * 2), subTx, pY + pH + 8);
            }
          } else {
            ctx.fillStyle = fg;
            ctx.textAlign = textAlign;
            var txCell = textAlign === 'right' ? (rx + wCol - cellPadX) : (textAlign === 'center' ? (rx + wCol / 2) : (rx + cellPadX));
            for (var li = 0; li < cell.lines.length; li += 1) {
              ctx.fillText(cell.lines[li], txCell, startY + li * lineH);
            }
            if (cell.sub) {
              ctx.fillStyle = PALET.muted;
              ctx.font = '400 10px ' + FONT_SANS;
              ctx.fillText(
                truncateText(ctx, cell.sub, wCol - cellPadX * 2),
                txCell,
                startY + (cell.lines.length - 1) * lineH + subLineH
              );
            }
          }

          if (isCompact) {
            ctx.strokeStyle = PALET.line;
            ctx.lineWidth = 0.7;
            ctx.beginPath();
            ctx.moveTo(rx + wCol - 0.5, y);
            ctx.lineTo(rx + wCol - 0.5, y + pr.height);
            ctx.stroke();
          }
          rx += wCol;
        }

        ctx.strokeStyle = PALET.line;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padX, y + pr.height - 0.5);
        ctx.lineTo(padX + tableW, y + pr.height - 0.5);
        ctx.stroke();
        y += pr.height;
      }

      // Baris footer total opsional
      if (normFooter) {
        ctx.fillStyle = PALET.footerBg;
        ctx.fillRect(padX, y, tableW, footerH);
        ctx.strokeStyle = PALET.lineStrong;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padX, y + 0.5);
        ctx.lineTo(padX + tableW, y + 0.5);
        ctx.stroke();
        var fx = padX;
        for (var fi = 0; fi < normFooter.length; fi += 1) {
          var fc = normFooter[fi];
          var fw = colWidths[fi];
          var fTone = fc.tone ? PALET.tones[fc.tone] : null;
          ctx.fillStyle = fTone ? fTone.fg : PALET.ink;
          ctx.font = '600 ' + fontSize + 'px ' + (fc.mono ? FONT_MONO : FONT_SANS);
          var fAlign = fc.align === 'right' ? 'right' : (fc.align === 'center' ? 'center' : 'left');
          ctx.textAlign = fAlign;
          var ftx = fAlign === 'right' ? (fx + fw - cellPadX) : (fAlign === 'center' ? (fx + fw / 2) : (fx + cellPadX));
          var fStartY = y + (footerH - fc.lines.length * lineH) / 2 + lineH / 2;
          for (var fli = 0; fli < fc.lines.length; fli += 1) {
            ctx.fillText(fc.lines[fli], ftx, fStartY + fli * lineH);
          }
          fx += fw;
        }
        y += footerH;
      }

      // Bingkai luar tabel
      ctx.strokeStyle = PALET.lineStrong;
      ctx.lineWidth = 1;
      ctx.strokeRect(padX + 0.5, tableStartY + 0.5, tableW - 1, y - tableStartY);

      // Footer gambar
      ctx.fillStyle = PALET.muted;
      ctx.font = '400 10.5px ' + FONT_SANS;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'bottom';
      ctx.fillText(spec.catatan || 'Arsip TMAT Netra360 · Sumber data: datalab.netra360.id', padX, totalH - padBottom + 2);

      return new Promise(function (resolve, reject) {
        if (!canvas.toBlob) {
          reject(new Error('Browser tidak mendukung ekspor PNG.'));
          return;
        }
        canvas.toBlob(function (blob) {
          if (blob) resolve(blob);
          else reject(new Error('Gagal membuat gambar PNG.'));
        }, 'image/png');
      });
    });
  }

  function ekstrakDariTabelDom(tableEl, opsi) {
    opsi = opsi || {};
    var headers = [];
    var ths = tableEl.querySelectorAll('thead th');
    ths.forEach(function (th, idx) {
      headers.push({
        label: (th.textContent || '').trim(),
        align: idx === 0 ? 'left' : 'right',
        mono: idx > 0,
        minW: idx === 0 ? 155 : 68
      });
    });
    var rows = [];
    tableEl.querySelectorAll('tbody tr').forEach(function (tr) {
      var cells = [];
      tr.querySelectorAll('th, td').forEach(function (cell, idx) {
        var tone = '';
        if (cell.classList.contains('kering')) tone = 'kering';
        else if (cell.classList.contains('dangkal')) tone = 'dangkal';
        else if (cell.classList.contains('kosong')) tone = 'kosong';
        cells.push({
          text: (cell.textContent || '').trim(),
          align: idx === 0 ? 'left' : 'right',
          mono: idx > 0,
          tone: tone
        });
      });
      if (cells.length) rows.push({ cells: cells });
    });
    return {
      judul: opsi.judul || 'Tabel data',
      subjudul: opsi.subjudul || '',
      catatan: opsi.catatan || '',
      headers: headers,
      rows: rows
    };
  }

  // ---- Modal pratinjau PNG untuk HTTP dan unduh cadangan -------------------

  var lastObjectUrl = null;
  var lastTriggerEl = null;
  var modalBound = false;
  var currentFileName = 'tabel-tmat.png';

  function getModalEls() {
    return {
      overlay: document.getElementById('img-copy-modal-overlay'),
      modal: document.getElementById('img-copy-modal'),
      title: document.getElementById('img-copy-title'),
      msg: document.getElementById('img-copy-msg'),
      preview: document.getElementById('img-copy-preview'),
      btnDownload: document.getElementById('img-copy-download'),
      btnClose: document.getElementById('img-copy-close'),
      btnCloseFoot: document.getElementById('img-copy-close-foot'),
      originEl: document.getElementById('img-copy-origin'),
      btnCopyOrigin: document.getElementById('img-copy-origin-btn'),
      originStatus: document.getElementById('img-copy-origin-status'),
      httpGuide: document.getElementById('img-copy-http-guide')
    };
  }

  function lepasScrollBody() {
    var ids = ['cmd-overlay', 'drawer-overlay', 'wa-modal-overlay', 'img-copy-modal-overlay'];
    var masihTerbuka = document.body.classList.contains('sidebar-open');
    if (!masihTerbuka) {
      for (var i = 0; i < ids.length; i += 1) {
        var el = document.getElementById(ids[i]);
        if (el && !el.hidden) {
          masihTerbuka = true;
          break;
        }
      }
    }
    document.body.classList.toggle('overlay-locked', masihTerbuka);
  }

  function tutupModal() {
    var els = getModalEls();
    if (els.overlay) els.overlay.hidden = true;
    lepasScrollBody();
    if (lastTriggerEl && typeof lastTriggerEl.focus === 'function') {
      try { lastTriggerEl.focus(); } catch (e) { /* abaikan */ }
    }
    lastTriggerEl = null;
  }

  function salinTeksAman(teks, statusEl) {
    function done(ok) {
      if (statusEl) statusEl.textContent = ok ? 'Alamat disalin.' : 'Gagal menyalin otomatis. Salin manual alamat di samping.';
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(teks).then(function () { done(true); }).catch(function () { done(false); });
      return;
    }
    try {
      var ta = document.createElement('textarea');
      ta.value = teks;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      ta.remove();
      done(ok);
    } catch (e) {
      done(false);
    }
  }

  function bindModalEvents() {
    if (modalBound) return;
    var els = getModalEls();
    if (!els.overlay) return;
    modalBound = true;
    if (els.btnClose) els.btnClose.addEventListener('click', tutupModal);
    if (els.btnCloseFoot) els.btnCloseFoot.addEventListener('click', tutupModal);
    els.overlay.addEventListener('click', function (e) {
      if (e.target === els.overlay) tutupModal();
    });
    if (els.btnDownload) {
      els.btnDownload.addEventListener('click', function () {
        if (!lastObjectUrl) return;
        var a = document.createElement('a');
        a.href = lastObjectUrl;
        a.download = currentFileName;
        document.body.appendChild(a);
        a.click();
        a.remove();
      });
    }
    if (els.btnCopyOrigin) {
      els.btnCopyOrigin.addEventListener('click', function () {
        salinTeksAman(window.location.origin, els.originStatus);
      });
    }
    document.addEventListener('keydown', function (e) {
      if (!els.overlay || els.overlay.hidden) return;
      if (e.key === 'Escape') {
        e.stopPropagation();
        tutupModal();
        return;
      }
      if (e.key === 'Tab' && els.modal) {
        var nodes = Array.prototype.slice.call(
          els.modal.querySelectorAll('a[href], button:not([disabled]), summary, input:not([disabled]), [tabindex]:not([tabindex="-1"])')
        ).filter(function (node) {
          return node.offsetParent !== null && !node.closest('[hidden]');
        });
        if (!nodes.length) return;
        var first = nodes[0];
        var last = nodes[nodes.length - 1];
        if (e.shiftKey) {
          if (document.activeElement === first || document.activeElement === els.modal || !els.modal.contains(document.activeElement)) {
            e.preventDefault();
            last.focus();
          }
        } else if (document.activeElement === last || !els.modal.contains(document.activeElement)) {
          e.preventDefault();
          first.focus();
        }
      }
    });
  }

  function unduhBlobLangsung(blob, namaFile) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = namaFile || 'tabel-tmat.png';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }

  function bukaPratinjau(blob, opsi) {
    var els = getModalEls();
    if (!els.overlay || !els.preview) {
      unduhBlobLangsung(blob, opsi.namaFile);
      tampilToast('Browser membatasi salin gambar otomatis. File PNG langsung diunduh.');
      return;
    }
    bindModalEvents();
    if (lastObjectUrl) {
      URL.revokeObjectURL(lastObjectUrl);
      lastObjectUrl = null;
    }
    lastObjectUrl = URL.createObjectURL(blob);
    currentFileName = opsi.namaFile || 'tabel-tmat.png';
    lastTriggerEl = opsi.tombolEl || document.activeElement;

    if (els.title) els.title.textContent = opsi.judul || 'Pratinjau gambar';
    if (els.msg) {
      els.msg.textContent = opsi.pesanFallback || (
        'Browser membatasi salin gambar otomatis di alamat HTTP. Klik kanan gambar di bawah lalu pilih Salin gambar (di HP: tekan tahan gambar), atau pilih Unduh PNG.'
      );
    }
    if (els.originEl) els.originEl.textContent = window.location.origin;
    if (els.originStatus) els.originStatus.textContent = '';
    if (els.httpGuide) els.httpGuide.hidden = Boolean(window.isSecureContext);
    els.preview.src = lastObjectUrl;
    els.preview.alt = opsi.judul || 'Pratinjau gambar tabel';
    els.overlay.hidden = false;
    document.body.classList.add('overlay-locked');
    if (els.modal && typeof els.modal.focus === 'function') {
      try { els.modal.focus(); } catch (e) { /* abaikan */ }
    }
  }

  var toastTimer = null;
  function tampilToast(pesan) {
    var el = document.getElementById('tmat-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'tmat-toast';
      el.className = 'tmat-toast';
      el.setAttribute('role', 'status');
      el.setAttribute('aria-live', 'polite');
      document.body.appendChild(el);
    }
    el.textContent = pesan;
    el.hidden = false;
    el.classList.add('is-visible');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      el.classList.remove('is-visible');
      setTimeout(function () { el.hidden = true; }, 220);
    }, 3200);
  }

  function setStatus(el, teks) {
    if (el) el.textContent = teks;
    if (teks) tampilToast(teks);
  }

  function salinAtauPratinjau(blobPromise, opsi) {
    opsi = opsi || {};
    var namaFile = opsi.namaFile || 'tabel-tmat.png';
    var statusEl = opsi.statusEl || null;
    var bisaClipboard = Boolean(
      window.isSecureContext && navigator.clipboard && typeof navigator.clipboard.write === 'function' && window.ClipboardItem
    );

    if (bisaClipboard) {
      try {
        var item = new ClipboardItem({ 'image/png': blobPromise });
        navigator.clipboard.write([item]).then(function () {
          setStatus(statusEl, 'Gambar tersalin. Tempel langsung di WhatsApp atau dokumen.');
        }).catch(function () {
          blobPromise.then(function (blob) {
            bukaPratinjau(blob, {
              namaFile: namaFile,
              judul: opsi.judul,
              tombolEl: opsi.tombolEl,
              pesanFallback: 'Izin salin gambar ditolak browser. Klik kanan gambar di bawah lalu pilih Salin gambar, atau pilih Unduh PNG.'
            });
          }).catch(function () {
            setStatus(statusEl, 'Gagal membuat gambar PNG.');
          });
        });
        return;
      } catch (e) {
        // lanjut ke jalur pratinjau
      }
    }

    blobPromise.then(function (blob) {
      bukaPratinjau(blob, {
        namaFile: namaFile,
        judul: opsi.judul,
        tombolEl: opsi.tombolEl
      });
      if (statusEl) statusEl.textContent = 'Pratinjau gambar siap disalin atau diunduh.';
    }).catch(function () {
      setStatus(statusEl, 'Gagal membuat gambar PNG.');
    });
  }

  window.TMATGambar = {
    renderTabelKeBlob: renderTabelKeBlob,
    ekstrakDariTabelDom: ekstrakDariTabelDom,
    salinAtauPratinjau: salinAtauPratinjau,
    bukaPratinjau: bukaPratinjau,
    tampilToast: tampilToast,
    stempelSekarang: stempelSekarang
  };
}());
