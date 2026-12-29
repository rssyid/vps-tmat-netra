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
      return { text: '', sub: '', subColor: '', subBold: false, colspan: 1, align: (colDef && colDef.align) || 'left', mono: Boolean(colDef && colDef.mono) };
    }
    if (typeof cell === 'object') {
      return {
        text: cell.text === null || cell.text === undefined ? '' : String(cell.text),
        sub: cell.sub ? String(cell.sub) : '',
        subColor: cell.subColor || '',
        subBold: Boolean(cell.subBold),
        colspan: Math.max(1, Number(cell.colspan) || 1),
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
      subColor: '',
      subBold: false,
      colspan: 1,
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

  function canvasKeBlob(canvas) {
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
  }

  function renderTabelKeCanvas(spec) {
    var waitFonts = (document.fonts && document.fonts.ready)
      ? document.fonts.ready.catch(function () { return null; })
      : Promise.resolve();

    return waitFonts.then(function () {
      var headers = spec.headers || [];
      var rows = spec.rows || [];
      var footerRow = spec.footerRow || null;
      var headerTop = spec.headerTop || null;
      var isLaporanMerah = spec.tema === 'laporan-merah';
      var showFooterNote = spec.tampilFooterCatatan !== false;
      var topNoteText = spec.catatanAtas ? String(spec.catatanAtas) : '';
      var bottomNoteText = spec.catatanBawah ? String(spec.catatanBawah) : '';
      var padX = spec.padX !== undefined ? Number(spec.padX) : (isLaporanMerah ? 16 : 22);
      var padTop = spec.padTop !== undefined ? Number(spec.padTop) : (isLaporanMerah ? 14 : 20);
      var padBottom = spec.padBottom !== undefined ? Number(spec.padBottom) : (isLaporanMerah ? 16 : 18);
      var cellPadX = isLaporanMerah ? 11 : 10;
      var cellPadY = isLaporanMerah ? 8 : 7;
      var lineH = 15;
      var subLineH = isLaporanMerah ? 14 : 13;
      var maxLines = spec.maxLines || 3;
      var isCompact = Boolean(spec.compact);
      if (isCompact && !isLaporanMerah) {
        cellPadX = 6;
        cellPadY = 5;
        lineH = 14;
      }

      var meas = document.createElement('canvas').getContext('2d');
      var fontSize = isCompact ? 11 : (isLaporanMerah ? 12 : 11.5);
      var headFontSize = isCompact ? 10.5 : (isLaporanMerah ? 11.5 : 11);

      var headerLinesList = headers.map(function (h) {
        return String(h.label || '').split('\n');
      });

      var colWidths = headers.map(function (h, ci) {
        var minW = h.minW || (isCompact ? 42 : 56);
        var maxW = h.maxW || 260;
        meas.font = '600 ' + headFontSize + 'px ' + FONT_SANS;
        var need = 0;
        headerLinesList[ci].forEach(function (ln) {
          var lw = meas.measureText(ln).width + cellPadX * 2 + 6;
          if (lw > need) need = lw;
        });
        var sampleRows = rows.slice(0, 120);
        for (var r = 0; r < sampleRows.length; r += 1) {
          var row = sampleRows[r];
          if (row && row.group) continue;
          var cells = (row && row.cells) || [];
          var c = normCell(cells[ci], h);
          meas.font = (c.bold ? '600 ' : '400 ') + fontSize + 'px ' + (c.mono ? FONT_MONO : FONT_SANS);
          var w = meas.measureText(c.text).width + cellPadX * 2 + (c.pill ? 16 : 4);
          if (c.sub) {
            meas.font = (c.subBold ? '600 ' : '400 ') + (isLaporanMerah ? '10.5px ' : '10px ') + FONT_SANS;
            w = Math.max(w, meas.measureText(c.sub).width + cellPadX * 2 + 4);
          }
          if (w > need) need = w;
        }
        if (footerRow) {
          var fCursor = 0;
          for (var fiw = 0; fiw < footerRow.length; fiw += 1) {
            var fcw = normCell(footerRow[fiw], headers[fCursor]);
            var fSpan = Math.max(1, fcw.colspan || 1);
            if (fSpan === 1 && fCursor === ci) {
              meas.font = '600 ' + fontSize + 'px ' + (fcw.mono ? FONT_MONO : FONT_SANS);
              need = Math.max(need, meas.measureText(fcw.text).width + cellPadX * 2 + 6);
              if (fcw.sub) {
                meas.font = (fcw.subBold ? '600 ' : '400 ') + (isLaporanMerah ? '10.5px ' : '10px ') + FONT_SANS;
                need = Math.max(need, meas.measureText(fcw.sub).width + cellPadX * 2 + 6);
              }
            }
            fCursor += fSpan;
          }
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
      var topNoteH = topNoteText ? 24 : 0;

      // Header tabel
      var maxHeaderLines = headerLinesList.reduce(function (mx, lines) {
        return Math.max(mx, lines.length);
      }, 1);
      var topHeadH = headerTop ? 24 : 0;
      var headLineH = 15;
      var colHeadH = Math.max(
        isCompact ? 28 : (isLaporanMerah ? 42 : 34),
        maxHeaderLines * headLineH + (isLaporanMerah ? 18 : 16)
      );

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
        return {
          cells: normCells,
          highlightBg: row && row.highlightBg ? String(row.highlightBg) : '',
          height: Math.max(isCompact ? 26 : (isLaporanMerah ? 34 : 30), maxH)
        };
      });

      var footerH = 0;
      var normFooter = null;
      if (footerRow) {
        normFooter = [];
        var footCursor = 0;
        for (var fci = 0; fci < footerRow.length && footCursor < headers.length; fci += 1) {
          var hRef = headers[footCursor];
          var fc = normCell(footerRow[fci], hRef);
          var fSpan = Math.min(Math.max(1, fc.colspan || 1), headers.length - footCursor);
          var fWidth = 0;
          for (var fs = 0; fs < fSpan; fs += 1) {
            fWidth += colWidths[footCursor + fs];
          }
          fc.bold = true;
          fc.colspan = fSpan;
          fc.width = fWidth;
          fc.startCol = footCursor;
          var fInnerW = Math.max(18, fWidth - cellPadX * 2);
          meas.font = '600 ' + fontSize + 'px ' + (fc.mono ? FONT_MONO : FONT_SANS);
          fc.lines = wrapLines(meas, fc.text, fInnerW, 2);
          footerH = Math.max(
            footerH,
            fc.lines.length * lineH + (fc.sub ? subLineH : 0) + cellPadY * 2 + 4
          );
          normFooter.push(fc);
          footCursor += fSpan;
        }
      }

      var bottomNoteLines = [];
      var bottomNoteH = 0;
      if (bottomNoteText) {
        meas.font = '400 10.5px ' + FONT_SANS;
        bottomNoteLines = wrapLines(meas, bottomNoteText, Math.max(180, tableW - 2), 3);
        bottomNoteH = 10 + bottomNoteLines.length * 14;
      }

      var bodyH = prepared.reduce(function (acc, r) { return acc + r.height; }, 0);
      var noteH = (showFooterNote && !bottomNoteText) ? 26 : 0;
      var tableBoxH = topHeadH + colHeadH + bodyH + footerH;
      var totalW = tableW + padX * 2;
      var totalH = padTop + headBlockH + topNoteH + tableBoxH + bottomNoteH + noteH + padBottom;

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

      if (topNoteText) {
        ctx.fillStyle = '#5A6570';
        ctx.font = 'italic 400 12px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(truncateText(ctx, topNoteText, tableW), padX, y + 2);
        y += topNoteH;
      }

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
        var hLines = headerLinesList[ci];
        ctx.fillStyle = isLaporanMerah ? '#A61414' : PALET.headBg;
        ctx.fillRect(cx, y, cw, colHeadH);
        ctx.fillStyle = isLaporanMerah ? '#FFFFFF' : PALET.ink2;
        ctx.font = '600 ' + headFontSize + 'px ' + FONT_SANS;
        var hAlign = isLaporanMerah
          ? (hDef.headAlign || 'center')
          : (hDef.align === 'right' ? 'right' : (hDef.align === 'center' ? 'center' : 'left'));
        ctx.textAlign = hAlign;
        var tx = hAlign === 'right' ? (cx + cw - cellPadX) : (hAlign === 'center' ? (cx + cw / 2) : (cx + cellPadX));
        var hStartY = y + (colHeadH - hLines.length * headLineH) / 2 + headLineH / 2;
        for (var hli = 0; hli < hLines.length; hli += 1) {
          ctx.fillText(truncateText(ctx, hLines[hli], cw - cellPadX * 2), tx, hStartY + hli * headLineH);
        }
        if (isLaporanMerah && ci < headers.length - 1) {
          ctx.strokeStyle = 'rgba(255, 255, 255, 0.28)';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(cx + cw - 0.5, y);
          ctx.lineTo(cx + cw - 0.5, y + colHeadH);
          ctx.stroke();
        }
        cx += cw;
      }
      if (!isLaporanMerah) {
        ctx.strokeStyle = PALET.lineStrong;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padX, y + colHeadH - 0.5);
        ctx.lineTo(padX + tableW, y + colHeadH - 0.5);
        ctx.stroke();
      }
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

        var rowBg = isLaporanMerah
          ? (pr.highlightBg || PALET.bg)
          : ((dataIndex % 2 === 1) ? PALET.zebra : PALET.bg);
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
              ctx.fillStyle = cell.subColor || PALET.muted;
              ctx.font = (cell.subBold ? '600 ' : '400 ') + (isLaporanMerah ? '10.5px ' : '10px ') + FONT_SANS;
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
              ctx.fillStyle = cell.subColor || PALET.muted;
              ctx.font = (cell.subBold ? '600 ' : '400 ') + (isLaporanMerah ? '10.5px ' : '10px ') + FONT_SANS;
              ctx.fillText(
                truncateText(ctx, cell.sub, wCol - cellPadX * 2),
                txCell,
                startY + (cell.lines.length - 1) * lineH + subLineH
              );
            }
          }

          if ((isCompact || isLaporanMerah) && cj < pr.cells.length - 1) {
            ctx.strokeStyle = isLaporanMerah ? '#E4E7EA' : PALET.line;
            ctx.lineWidth = isLaporanMerah ? 1 : 0.7;
            ctx.beginPath();
            ctx.moveTo(rx + wCol - 0.5, y);
            ctx.lineTo(rx + wCol - 0.5, y + pr.height);
            ctx.stroke();
          }
          rx += wCol;
        }

        if (isLaporanMerah && ri < prepared.length - 1) {
          ctx.strokeStyle = '#EEF1F2';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(padX, y + pr.height - 0.5);
          ctx.lineTo(padX + tableW, y + pr.height - 0.5);
          ctx.stroke();
        } else if (!isLaporanMerah) {
          ctx.strokeStyle = PALET.line;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(padX, y + pr.height - 0.5);
          ctx.lineTo(padX + tableW, y + pr.height - 0.5);
          ctx.stroke();
        }
        y += pr.height;
      }

      // Baris footer total opsional
      if (normFooter) {
        ctx.fillStyle = isLaporanMerah ? '#F3F4F6' : PALET.footerBg;
        ctx.fillRect(padX, y, tableW, footerH);
        ctx.strokeStyle = isLaporanMerah ? '#8A939E' : PALET.lineStrong;
        ctx.lineWidth = isLaporanMerah ? 1.5 : 1;
        ctx.beginPath();
        ctx.moveTo(padX, y + (isLaporanMerah ? 0.75 : 0.5));
        ctx.lineTo(padX + tableW, y + (isLaporanMerah ? 0.75 : 0.5));
        ctx.stroke();
        var fx = padX;
        for (var fi = 0; fi < normFooter.length; fi += 1) {
          var fc = normFooter[fi];
          var fw = fc.width;
          var fTone = fc.tone ? PALET.tones[fc.tone] : null;
          ctx.fillStyle = fc.color || (fTone ? fTone.fg : (isLaporanMerah ? '#1F2937' : PALET.ink));
          ctx.font = '600 ' + fontSize + 'px ' + (fc.mono ? FONT_MONO : FONT_SANS);
          var fAlign = fc.align === 'right' ? 'right' : (fc.align === 'center' ? 'center' : 'left');
          ctx.textAlign = fAlign;
          var ftx = fAlign === 'right' ? (fx + fw - cellPadX) : (fAlign === 'center' ? (fx + fw / 2) : (fx + cellPadX));
          var fContentH = fc.lines.length * lineH + (fc.sub ? subLineH : 0);
          var fStartY = y + (footerH - fContentH) / 2 + lineH / 2;
          for (var fli = 0; fli < fc.lines.length; fli += 1) {
            ctx.fillText(fc.lines[fli], ftx, fStartY + fli * lineH);
          }
          if (fc.sub) {
            ctx.fillStyle = fc.subColor || fc.color || PALET.muted;
            ctx.font = (fc.subBold ? '600 ' : '400 ') + (isLaporanMerah ? '10.5px ' : '10px ') + FONT_SANS;
            ctx.fillText(
              truncateText(ctx, fc.sub, fw - cellPadX * 2),
              ftx,
              fStartY + (fc.lines.length - 1) * lineH + subLineH
            );
          }
          if (isLaporanMerah && fi < normFooter.length - 1) {
            ctx.strokeStyle = '#E4E7EA';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(fx + fw - 0.5, y);
            ctx.lineTo(fx + fw - 0.5, y + footerH);
            ctx.stroke();
          }
          fx += fw;
        }
        y += footerH;
      }

      // Bingkai luar tabel
      ctx.strokeStyle = isLaporanMerah ? '#C9CFD6' : PALET.lineStrong;
      ctx.lineWidth = 1;
      ctx.strokeRect(padX + 0.5, tableStartY + 0.5, tableW - 1, y - tableStartY);

      // Catatan ambang batas di bawah tabel
      if (bottomNoteLines.length) {
        ctx.fillStyle = '#5A6570';
        ctx.font = '400 10.5px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        var bny = y + 10;
        for (var bi = 0; bi < bottomNoteLines.length; bi += 1) {
          ctx.fillText(bottomNoteLines[bi], padX, bny + bi * 14);
        }
      } else if (showFooterNote) {
        ctx.fillStyle = PALET.muted;
        ctx.font = '400 10.5px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'bottom';
        ctx.fillText(spec.catatan || 'Arsip TMAT Netra360 · Sumber data: datalab.netra360.id', padX, totalH - padBottom + 2);
      }

      return {
        canvas: canvas,
        width: totalW,
        height: totalH,
        scale: scale,
        tableStartY: tableStartY,
        tableBoxH: y - tableStartY,
        bottomNoteH: bottomNoteH
      };
    });
  }

  function renderTabelKeBlob(spec) {
    return renderTabelKeCanvas(spec).then(function (res) {
      return canvasKeBlob(res.canvas);
    });
  }

  var GANGGUAN_WARNA = {
    'tidak-kirim': { bar: '#A61414', pillBg: '#FDECEC', pillFg: '#991B1B' },
    'tanpa-data': { bar: '#881337', pillBg: '#FCE7F3', pillFg: '#831843' },
    'terlambat': { bar: '#B45309', pillBg: '#FEF3E6', pillFg: '#9A4D00' },
    'baterai-lemah': { bar: '#C2410C', pillBg: '#FFF1EB', pillFg: '#9A3412' }
  };

  var STRIP_WARNA = {
    ok: '#1B7F46',
    partial: '#D97706',
    off: '#A61414'
  };

  var UPLINK_TEMA = {
    gsm: { bg: '#E8F4F8', fg: '#0F5C7A', label: 'GSM' },
    starlink: { bg: '#EEF2FF', fg: '#4338CA', label: 'Starlink' },
    kosong: { bg: '#F1F3F5', fg: '#5A6570', label: 'Tidak tercatat' },
    lain: { bg: '#F1F3F5', fg: '#374151', label: '' }
  };

  function resolveUplinkCanvas(it) {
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
    var tema = UPLINK_TEMA[kode] || UPLINK_TEMA.kosong;
    return { label: lbl, bg: tema.bg, fg: tema.fg };
  }

  function fmtAngkaId(v, dec) {
    if (typeof v !== 'number' || !isFinite(v)) return '-';
    return v.toFixed(dec).replace('.', ',');
  }

  function renderGrafikBermasalahKeCanvas(spec) {
    var waitFonts = (document.fonts && document.fonts.ready)
      ? document.fonts.ready.catch(function () { return null; })
      : Promise.resolve();

    return waitFonts.then(function () {
      spec = spec || {};
      var items = spec.items || [];
      var maxItems = Math.max(1, Number(spec.maxItems) || 8);
      var visible = items.slice(0, maxItems);
      var sisa = Math.max(0, items.length - visible.length);
      var totalAlat = Number(spec.totalAlat) || 0;
      var stripMeta = spec.stripMeta || {};
      var topNoteText = spec.catatanAtas ? String(spec.catatanAtas) : '';
      var padX = spec.padX !== undefined ? Number(spec.padX) : 16;
      var padTop = spec.padTop !== undefined ? Number(spec.padTop) : 14;
      var padBottom = spec.padBottom !== undefined ? Number(spec.padBottom) : 16;
      var panelW = Math.max(420, Number(spec.width) || 520);
      var innerPadX = 16;
      var innerW = panelW - innerPadX * 2;
      var topNoteH = topNoteText ? 24 : 0;
      var headerH = visible.length > 0 ? 70 : 54;
      var itemH = 68;
      var emptyH = 170;
      var overflowH = sisa > 0 ? 36 : 0;

      var bodyH = visible.length > 0 ? (visible.length * itemH + overflowH) : emptyH;
      var minPanelH = Number(spec.minPanelHeight) || 0;
      var panelH = Math.max(minPanelH, headerH + bodyH);
      var totalW = panelW + padX * 2;
      var totalH = padTop + topNoteH + panelH + padBottom;

      var scale = 2;
      if (totalW * scale > 14000 || totalH * scale > 14000) scale = 1.5;
      var canvas = document.createElement('canvas');
      canvas.width = Math.ceil(totalW * scale);
      canvas.height = Math.ceil(totalH * scale);
      var ctx = canvas.getContext('2d');
      ctx.scale(scale, scale);

      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(0, 0, totalW, totalH);

      var y = padTop;
      if (topNoteText) {
        ctx.fillStyle = '#5A6570';
        ctx.font = 'italic 400 12px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(truncateText(ctx, topNoteText, panelW), padX, y + 2);
        y += topNoteH;
      }

      var px = padX;
      var py = y;
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(px, py, panelW, panelH);

      // Header panel
      ctx.fillStyle = '#F8F9FA';
      ctx.fillRect(px, py, panelW, headerH);
      ctx.strokeStyle = '#E4E7EA';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(px, py + headerH - 0.5);
      ctx.lineTo(px + panelW, py + headerH - 0.5);
      ctx.stroke();

      var judul = spec.judul || 'Alat bermasalah';
      ctx.fillStyle = '#1F2937';
      ctx.font = '600 13.5px ' + FONT_SANS;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(judul, px + innerPadX, py + 19);
      var titleW = ctx.measureText(judul).width;

      // Pil jumlah unit
      var countTxt = items.length + ' unit';
      ctx.font = '600 11px ' + FONT_SANS;
      var cpW = ctx.measureText(countTxt).width + 16;
      var cpX = px + innerPadX + titleW + 8;
      var cpY = py + 9;
      ctx.fillStyle = items.length > 0 ? '#FDECEC' : '#EBF7EE';
      drawRoundedRect(ctx, cpX, cpY, cpW, 20, 999);
      ctx.fill();
      ctx.fillStyle = items.length > 0 ? '#A61414' : '#1B5E20';
      ctx.textAlign = 'center';
      ctx.fillText(countTxt, cpX + cpW / 2, cpY + 10.5);

      // Ringkasan kategori di bawah judul
      var subRingkas = spec.subjudul || '';
      if (!subRingkas) {
        if (items.length === 0) {
          subRingkas = 'Seluruh ' + totalAlat + ' alat aktif mengirim data dan baterai aman.';
        } else {
          var cntMap = { 'tanpa-data': 0, 'tidak-kirim': 0, 'terlambat': 0, 'baterai-lemah': 0 };
          items.forEach(function (it) {
            if (cntMap[it.gangguan_kode] !== undefined) cntMap[it.gangguan_kode] += 1;
          });
          var parts = [];
          if (cntMap['tidak-kirim']) parts.push(cntMap['tidak-kirim'] + ' tidak kirim');
          if (cntMap.terlambat) parts.push(cntMap.terlambat + ' terlambat');
          if (cntMap['tanpa-data']) parts.push(cntMap['tanpa-data'] + ' tanpa data');
          if (cntMap['baterai-lemah']) parts.push(cntMap['baterai-lemah'] + ' baterai lemah');
          subRingkas = parts.join(' · ') + ' (urut durasi terlama)';
        }
      }
      ctx.fillStyle = '#5A6570';
      ctx.font = '400 10.5px ' + FONT_SANS;
      ctx.textAlign = 'left';
      ctx.fillText(truncateText(ctx, subRingkas, innerW), px + innerPadX, py + 37);

      // Baris 3 header: legenda strip + rentang tanggal
      if (visible.length > 0) {
        var legY = py + 55;
        var lx = px + innerPadX;
        var legendSpecs = [
          { color: STRIP_WARNA.ok, text: 'Lancar (>=90%)' },
          { color: STRIP_WARNA.partial, text: 'Sebagian' },
          { color: STRIP_WARNA.off, text: 'Tidak kirim (0%)' }
        ];
        ctx.font = '400 9.8px ' + FONT_SANS;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        for (var li = 0; li < legendSpecs.length; li += 1) {
          var lg = legendSpecs[li];
          ctx.fillStyle = lg.color;
          drawRoundedRect(ctx, lx, legY - 4, 8, 8, 2);
          ctx.fill();
          lx += 12;
          ctx.fillStyle = '#4B5563';
          ctx.fillText(lg.text, lx, legY + 0.5);
          lx += ctx.measureText(lg.text).width + 10;
        }
        var rangeTxt = stripMeta.rentang_ringkas ? String(stripMeta.rentang_ringkas) : '';
        if (rangeTxt) {
          var maxRangeW = Math.max(80, px + panelW - innerPadX - lx - 4);
          ctx.fillStyle = '#6B7280';
          ctx.font = '500 9.8px ' + FONT_SANS;
          ctx.textAlign = 'right';
          ctx.fillText(truncateText(ctx, rangeTxt, maxRangeW), px + panelW - innerPadX, legY + 0.5);
        }
      }

      // Isi panel
      var cy = py + headerH;
      if (visible.length === 0) {
        var boxPad = 20;
        var boxX = px + boxPad;
        var boxY = cy + Math.max(20, (panelH - headerH - 110) / 2);
        var boxW = panelW - boxPad * 2;
        var boxH = 110;
        ctx.fillStyle = '#EBF7EE';
        drawRoundedRect(ctx, boxX, boxY, boxW, boxH, 10);
        ctx.fill();
        ctx.strokeStyle = '#B7E1C2';
        ctx.lineWidth = 1;
        drawRoundedRect(ctx, boxX + 0.5, boxY + 0.5, boxW - 1, boxH - 1, 10);
        ctx.stroke();

        // Ikon centang vektor
        var iconCx = px + panelW / 2;
        var iconCy = boxY + 32;
        ctx.strokeStyle = '#1B5E20';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(iconCx, iconCy, 13, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(iconCx - 5.5, iconCy + 0.5);
        ctx.lineTo(iconCx - 1.5, iconCy + 4.5);
        ctx.lineTo(iconCx + 6, iconCy - 4);
        ctx.stroke();

        ctx.fillStyle = '#14532D';
        ctx.font = '600 14px ' + FONT_SANS;
        ctx.textAlign = 'center';
        ctx.fillText('Semua alat normal', iconCx, boxY + 64);

        ctx.fillStyle = '#1B5E20';
        ctx.font = '400 11.5px ' + FONT_SANS;
        ctx.fillText('Seluruh ' + totalAlat + ' alat aktif dan baterai di atas ambang aman.', iconCx, boxY + 86);
      } else {
        for (var idx = 0; idx < visible.length; idx += 1) {
          var item = visible[idx];
          var tema = GANGGUAN_WARNA[item.gangguan_kode] || GANGGUAN_WARNA['tidak-kirim'];
          var ry = cy + idx * itemH;

          // Garis pemisah tipis antarbaris
          if (idx > 0) {
            ctx.strokeStyle = '#EEF1F2';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(px + innerPadX, ry + 0.5);
            ctx.lineTo(px + panelW - innerPadX, ry + 0.5);
            ctx.stroke();
          }

          // Baris 1: pil status gangguan di kanan
          var badgeTxt = item.gangguan_label || 'Bermasalah';
          ctx.font = '600 10.5px ' + FONT_SANS;
          var badgeW = ctx.measureText(badgeTxt).width + 14;
          var badgeX = px + panelW - innerPadX - badgeW;
          var badgeY = ry + 9;
          ctx.fillStyle = tema.pillBg;
          drawRoundedRect(ctx, badgeX, badgeY, badgeW, 18, 999);
          ctx.fill();
          ctx.fillStyle = tema.pillFg;
          ctx.textAlign = 'center';
          ctx.fillText(badgeTxt, badgeX + badgeW / 2, badgeY + 9.5);

          // Baris 1 kiri: nama alat + pil GSM/Starlink + PT · Area
          var up = resolveUplinkCanvas(item);
          ctx.font = '600 9.5px ' + FONT_SANS;
          var upW = ctx.measureText(up.label).width + 12;
          var availLeftW = Math.max(120, badgeX - (px + innerPadX) - 10);
          var nameMaxW = Math.max(80, availLeftW - upW - 6);

          ctx.fillStyle = '#1F2937';
          ctx.font = '600 12px ' + FONT_SANS;
          ctx.textAlign = 'left';
          var labelName = String(item.name || item.imei || '-');
          var nameShown = truncateText(ctx, labelName, nameMaxW);
          ctx.fillText(nameShown, px + innerPadX, ry + 18);
          var nameW = ctx.measureText(nameShown).width;

          var upX = px + innerPadX + nameW + 6;
          var upY = ry + 10;
          ctx.fillStyle = up.bg;
          drawRoundedRect(ctx, upX, upY, upW, 16, 999);
          ctx.fill();
          ctx.fillStyle = up.fg;
          ctx.font = '600 9.5px ' + FONT_SANS;
          ctx.textAlign = 'center';
          ctx.fillText(up.label, upX + upW / 2, upY + 8.5);

          var ptMeta = [item.pt, item.region].filter(Boolean).join(' · ');
          var afterUpX = upX + upW + 6;
          var ptMaxW = badgeX - afterUpX - 8;
          if (ptMeta && ptMaxW > 28) {
            ctx.fillStyle = '#6B7280';
            ctx.font = '400 10.5px ' + FONT_SANS;
            ctx.textAlign = 'left';
            ctx.fillText(truncateText(ctx, ptMeta, ptMaxW), afterUpX, ry + 18.5);
          }

          // Baris 2: strip kotak status + durasi monospace kanan
          var durasiTxt = String(item.durasi_teks || 'Belum ada data');
          ctx.font = '600 11px ' + FONT_MONO;
          var durasiReserve = Math.max(108, ctx.measureText(durasiTxt).width + 12);
          var trackW = Math.max(120, innerW - durasiReserve);
          var trackX = px + innerPadX;
          var trackY = ry + 32;
          var cellH = 11;

          var stripCells = (Array.isArray(item.strip) && item.strip.length > 0)
            ? item.strip
            : [{ s: 'off', j: 0, t: 24 }];
          var nCells = stripCells.length;
          var cellGap = nCells > 14 ? 2 : 3;
          var cellW = Math.max(3, (trackW - cellGap * (nCells - 1)) / nCells);
          var cellR = nCells > 14 ? 1.5 : 2.5;
          for (var si = 0; si < nCells; si += 1) {
            var sc = stripCells[si];
            var stKode = sc && sc.s ? sc.s : 'off';
            ctx.fillStyle = STRIP_WARNA[stKode] || STRIP_WARNA.off;
            var sx = trackX + si * (cellW + cellGap);
            drawRoundedRect(ctx, sx, trackY, cellW, cellH, cellR);
            ctx.fill();
          }

          ctx.fillStyle = tema.pillFg;
          ctx.font = '600 11px ' + FONT_MONO;
          ctx.textAlign = 'right';
          ctx.fillText(durasiTxt, px + panelW - innerPadX, trackY + cellH / 2 + 0.5);

          // Baris 3: metadata ringkas (kirim terakhir, TMAT, baterai)
          var metaParts = [];
          if (item.gangguan_kode === 'tanpa-data') {
            metaParts.push('Belum ada riwayat kirim');
          } else {
            metaParts.push('Kirim terakhir: ' + (item.kirim_terakhir_label || '-'));
          }
          if (typeof item.tmat_cm === 'number' && isFinite(item.tmat_cm)) {
            metaParts.push('TMAT ' + fmtAngkaId(item.tmat_cm, 1) + ' cm' + (item.blok_kering ? ' (Kering)' : ''));
          }
          if (typeof item.batt_soc === 'number' && isFinite(item.batt_soc)) {
            metaParts.push('Baterai ' + fmtAngkaId(item.batt_soc, 0) + '%');
          }
          ctx.fillStyle = '#4B5563';
          ctx.font = '400 10px ' + FONT_SANS;
          ctx.textAlign = 'left';
          ctx.fillText(truncateText(ctx, metaParts.join(' · '), innerW), px + innerPadX, ry + 55);
        }

        if (sisa > 0) {
          var ovY = py + panelH - overflowH;
          ctx.fillStyle = '#F8F9FA';
          ctx.fillRect(px, ovY, panelW, overflowH);
          ctx.strokeStyle = '#E4E7EA';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(px, ovY + 0.5);
          ctx.lineTo(px + panelW, ovY + 0.5);
          ctx.stroke();

          ctx.fillStyle = '#4B5563';
          ctx.font = '500 10.5px ' + FONT_SANS;
          ctx.textAlign = 'left';
          ctx.fillText(
            truncateText(
              ctx,
              '+' + sisa + ' alat bermasalah lainnya (total ' + items.length + ' alat). Rincian lengkap di sheet Alat bermasalah.',
              innerW
            ),
            px + innerPadX,
            ovY + overflowH / 2 + 0.5
          );
        }
      }

      // Bingkai luar panel
      ctx.strokeStyle = '#C9CFD6';
      ctx.lineWidth = 1;
      ctx.strokeRect(px + 0.5, py + 0.5, panelW - 1, panelH - 1);

      return { canvas: canvas, width: totalW, height: totalH, scale: scale };
    });
  }

  function renderGrafikBermasalahKeBlob(spec) {
    return renderGrafikBermasalahKeCanvas(spec).then(function (res) {
      return canvasKeBlob(res.canvas);
    });
  }

  function renderGabunganSlideKeBlob(tableSpec, chartSpec) {
    var gap = 22;
    var padX = 16;
    var padTop = 14;
    var padBottom = 16;
    var topNoteText = String((tableSpec && tableSpec.catatanAtas) || (chartSpec && chartSpec.catatanAtas) || '');
    var topNoteH = topNoteText ? 24 : 0;

    var leftSpec = Object.assign({}, tableSpec, {
      catatanAtas: '',
      padX: 0,
      padTop: 0,
      padBottom: 0,
      minWidth: 880
    });

    return renderTabelKeCanvas(leftSpec).then(function (tRes) {
      var rightSpec = Object.assign({}, chartSpec, {
        catatanAtas: '',
        padX: 0,
        padTop: 0,
        padBottom: 0,
        width: 520,
        minPanelHeight: tRes.tableBoxH
      });
      return renderGrafikBermasalahKeCanvas(rightSpec).then(function (cRes) {
        var contentH = Math.max(tRes.height, cRes.height);
        var totalW = padX * 2 + tRes.width + gap + cRes.width;
        var totalH = padTop + topNoteH + contentH + padBottom;
        var scale = 2;
        if (totalW * scale > 14000 || totalH * scale > 14000) scale = 1.5;
        if (totalW * scale > 14000 || totalH * scale > 14000) scale = 1;

        var canvas = document.createElement('canvas');
        canvas.width = Math.ceil(totalW * scale);
        canvas.height = Math.ceil(totalH * scale);
        var ctx = canvas.getContext('2d');
        ctx.scale(scale, scale);

        ctx.fillStyle = '#FFFFFF';
        ctx.fillRect(0, 0, totalW, totalH);

        if (topNoteText) {
          ctx.fillStyle = '#5A6570';
          ctx.font = 'italic 400 12px ' + FONT_SANS;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'top';
          ctx.fillText(truncateText(ctx, topNoteText, totalW - padX * 2), padX, padTop + 2);
        }

        var drawY = padTop + topNoteH;
        ctx.drawImage(tRes.canvas, padX, drawY, tRes.width, tRes.height);
        ctx.drawImage(cRes.canvas, padX + tRes.width + gap, drawY, cRes.width, cRes.height);
        return canvasKeBlob(canvas);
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
    renderGrafikBermasalahKeBlob: renderGrafikBermasalahKeBlob,
    renderGabunganSlideKeBlob: renderGabunganSlideKeBlob,
    ekstrakDariTabelDom: ekstrakDariTabelDom,
    salinAtauPratinjau: salinAtauPratinjau,
    bukaPratinjau: bukaPratinjau,
    tampilToast: tampilToast,
    stempelSekarang: stempelSekarang
  };
}());
