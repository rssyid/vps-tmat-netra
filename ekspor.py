"""Ekspor tabel halaman arsip ke Excel (.xlsx)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

WIB = timezone(timedelta(hours=7))

KOLOM_STASIUN = [
    ("Waktu (WIB)", 19),
    ("TMAT cm", 10),
    ("Hujan mm", 10),
    ("Tanah %", 9),
    ("Baterai %", 10),
    ("Voltase V", 10),
    ("Arus A", 9),
    ("Suhu C", 8),
    ("Jaringan ms", 12),
    ("Uplink", 10),
    ("Satelit", 8),
]

KOLOM_MATRIKS = [
    ("Alat", 26),
    ("IMEI", 18),
    ("PT", 7),
    ("Area", 9),
    ("Uplink", 10),
    ("Status", 12),
    ("Terakhir kirim", 19),
    ("TMAT cm", 10),
    ("Baterai %", 10),
    ("Jaringan ms", 12),
]


def _wib(iso: str) -> datetime:
    dt = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return dt.astimezone(WIB).replace(tzinfo=None)


_AWALAN_RUMUS = ("=", "+", "-", "@", "\t", "\r")


def _aman_excel(v: Any) -> Any:
    """Cegah spreadsheet formula injection pada nilai string."""
    if not isinstance(v, str) or not v or v in ("-", "–"):
        return v
    if v.lstrip(" ").startswith(_AWALAN_RUMUS):
        return "'" + v
    return v


def _tulis(ws, kolom: list[tuple[str, int]], baris: list[tuple]) -> None:
    for i, (judul, lebar) in enumerate(kolom, 1):
        sel = ws.cell(row=1, column=i, value=judul)
        sel.font = Font(bold=True)
        sel.alignment = Alignment(horizontal="left" if i == 1 else "right")
        ws.column_dimensions[get_column_letter(i)].width = lebar
    ws.freeze_panes = "A2"
    for r, nilai in enumerate(baris, 2):
        for c, v in enumerate(nilai, 1):
            sel = ws.cell(row=r, column=c, value=_aman_excel(v))
            if isinstance(v, datetime):
                sel.number_format = "dd/mm/yyyy hh:mm"
            elif isinstance(v, float):
                judul_kol = kolom[c - 1][0]
                sel.number_format = "0.00" if judul_kol in ("Voltase V", "Arus A") else "0.0"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(kolom))}{max(1, len(baris) + 1)}"


def _simpan(wb: Workbook) -> bytes:
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _tulis_sheet(
    ws,
    kolom: list[tuple[str, int, str]],
    baris: list[tuple],
    baris_total: tuple | None = None,
) -> None:
    """Tulis satu sheet dengan format kolom (judul, lebar, jenis_format) dan baris total opsional."""
    for i, (judul, lebar, _fmt) in enumerate(kolom, 1):
        sel = ws.cell(row=1, column=i, value=judul)
        sel.font = Font(bold=True)
        sel.alignment = Alignment(horizontal="left" if i == 1 else "right")
        ws.column_dimensions[get_column_letter(i)].width = lebar
    ws.freeze_panes = "A2"
    for r, nilai in enumerate(baris, 2):
        for c, v in enumerate(nilai, 1):
            sel = ws.cell(row=r, column=c, value=_aman_excel(v))
            fmt = kolom[c - 1][2]
            if isinstance(v, datetime):
                sel.number_format = "dd/mm/yyyy hh:mm"
            elif isinstance(v, (int, float)) and fmt:
                sel.number_format = fmt
    last_data_row = max(1, len(baris) + 1)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(kolom))}{last_data_row}"
    if baris_total is not None:
        r_tot = len(baris) + 2
        for c, v in enumerate(baris_total, 1):
            sel = ws.cell(row=r_tot, column=c, value=_aman_excel(v))
            sel.font = Font(bold=True)
            fmt = kolom[c - 1][2]
            if isinstance(v, datetime):
                sel.number_format = "dd/mm/yyyy hh:mm"
            elif isinstance(v, (int, float)) and fmt:
                sel.number_format = fmt


def _wib_or_none(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return _wib(iso)
    except ValueError:
        return None


_WARNA_HEADER_MERAH = "A61414"
_WARNA_FOOTER_ABU = "F3F4F6"
_WARNA_GARIS_KOLOM = "E4E7EA"
_WARNA_GARIS_BARIS = "EEF1F2"
_WARNA_GARIS_HEADER = "C95C5C"
_WARNA_GARIS_LUAR = "C9CFD6"
_WARNA_GARIS_TOTAL = "8A939E"
_WARNA_MERAH_TEKS = "A61414"
_WARNA_HIJAU_TEKS = "1B5E20"
_WARNA_BIRU_TEKS = "1D6FA5"
_WARNA_GELAP_TEKS = "1F2937"
_WARNA_AREA_TEKS = "4B5563"
_WARNA_NOTE_TEKS = "5A6570"

_FILL_HEADER = PatternFill("solid", fgColor=_WARNA_HEADER_MERAH)
_FILL_PUTIH = PatternFill("solid", fgColor="FFFFFF")
_FILL_BERMASALAH = PatternFill("solid", fgColor="FFF7F7")
_FILL_FOOTER = PatternFill("solid", fgColor=_WARNA_FOOTER_ABU)

_SIDE_KOLOM = Side(style="thin", color=_WARNA_GARIS_KOLOM)
_SIDE_BARIS = Side(style="thin", color=_WARNA_GARIS_BARIS)
_SIDE_HEADER_V = Side(style="thin", color=_WARNA_GARIS_HEADER)
_SIDE_LUAR = Side(style="thin", color=_WARNA_GARIS_LUAR)
_SIDE_TOTAL_TOP = Side(style="medium", color=_WARNA_GARIS_TOTAL)


def _fmt_persen_excel(val: float | int | None) -> str:
    if val is None:
        return ""
    r = round(float(val), 1)
    if abs(r - round(r)) < 1e-9:
        return '0"%"'
    return '0.0"%"'


def _kolom_laporan_pt(
    periode_label: str = "7 hari",
    batas_kering_label: str = "<40 cm",
) -> list[tuple[str, int, str, str]]:
    """Definisi 9 kolom Ringkasan per PT: (judul, lebar, format_angka, align_isi)."""
    return [
        ("PT", 11, "", "left"),
        ("Area", 11, "", "left"),
        ("Alat", 8, "0", "right"),
        ("Bermasalah", 30, "", "left"),
        ("Rata-rata\nTMAT", 15, '0.0" cm"', "right"),
        (f"Blok Kering\n({batas_kering_label})", 15, "0", "right"),
        (f"Rata-rata\nHujan {periode_label}", 16, '0.0" mm"', "right"),
        ("Kelembapan", 14, "", "right"),
        (f"Ketersediaan\n{periode_label}", 15, "", "right"),
    ]


def _kolom_laporan_alat(periode_label: str = "7 hari") -> list[tuple[str, int, str, str]]:
    """Definisi 19 kolom Detail per alat."""
    return [
        ("Alat", 26, "", "left"),
        ("IMEI", 18, "", "left"),
        ("PT", 9, "", "left"),
        ("Area", 10, "", "left"),
        ("Uplink", 10, "", "center"),
        ("Status", 14, "", "center"),
        ("Update terakhir", 19, "", "center"),
        ("Jam tersedia", 13, "0", "right"),
        ("Total jam", 10, "0", "right"),
        (f"Ketersediaan\n{periode_label}", 15, "", "right"),
        ("TMAT terakhir", 14, '0.0" cm"', "right"),
        ("Zona TMAT", 14, "", "center"),
        ("Rata-rata\nTMAT", 14, '0.0" cm"', "right"),
        (f"Total Hujan\n{periode_label}", 15, '0.0" mm"', "right"),
        ("Kelembapan", 13, "", "right"),
        ("Baterai %", 11, '0"%"', "right"),
        ("Jaringan ms", 13, '0" ms"', "right"),
        ("Masalah (perlu dicek)", 30, "", "left"),
        ("Catatan perhatian", 26, "", "left"),
    ]


def _teks_bermasalah_excel(perlu_dicek: int, rincian: str) -> str:
    n = int(perlu_dicek or 0)
    if n <= 0:
        return "0 alat"
    if rincian:
        return f"{n} alat\n({rincian})"
    return f"{n} alat"


def _border_sel(
    *,
    left: Side | None = None,
    right: Side | None = None,
    top: Side | None = None,
    bottom: Side | None = None,
) -> Border:
    return Border(left=left, right=right, top=top, bottom=bottom)


def _tulis_sheet_laporan_merah(
    ws,
    kolom: list[tuple[str, int, str, str]],
    baris_sel: list[list[dict[str, Any]]],
    *,
    last_update: str = "",
    baris_total: list[dict[str, Any]] | None = None,
    merge_total_cols: int = 0,
    catatan_bawah: str = "",
) -> None:
    """Tulis sheet Excel bergaya merah KPN (header merah, garis halus, footer abu-abu)."""
    n_cols = len(kolom)
    last_col_letter = get_column_letter(n_cols)

    # Baris 1: catatan pembaruan terakhir
    teks_update = f"Pembaruan terakhir: {last_update}" if last_update else "Pembaruan terakhir: -"
    c_upd = ws.cell(row=1, column=1, value=_aman_excel(teks_update))
    c_upd.font = Font(italic=True, color=_WARNA_NOTE_TEKS, size=10)
    c_upd.alignment = Alignment(horizontal="left", vertical="center")
    if n_cols > 1:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n_cols)
    ws.row_dimensions[1].height = 20

    # Baris 2: header merah KPN
    for i, (judul, lebar, _fmt, _align) in enumerate(kolom, 1):
        sel = ws.cell(row=2, column=i, value=judul)
        sel.font = Font(bold=True, color="FFFFFF", size=10)
        sel.fill = _FILL_HEADER
        sel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sel.border = _border_sel(
            left=_SIDE_LUAR if i == 1 else _SIDE_HEADER_V,
            right=_SIDE_LUAR if i == n_cols else _SIDE_HEADER_V,
            top=_SIDE_LUAR,
            bottom=_SIDE_LUAR,
        )
        ws.column_dimensions[get_column_letter(i)].width = lebar
    ws.row_dimensions[2].height = 34
    ws.freeze_panes = "A3"

    # Baris data: mulai baris 3
    for r_idx, row_cells in enumerate(baris_sel, 3):
        ada_multiline = False
        is_last_body = r_idx == len(baris_sel) + 2
        for c_idx, spec in enumerate(row_cells, 1):
            val = spec.get("value")
            sel = ws.cell(row=r_idx, column=c_idx, value=_aman_excel(val))
            sel.fill = spec.get("fill") or _FILL_PUTIH
            align_h = spec.get("align") or kolom[c_idx - 1][3]
            wrap = bool(spec.get("wrap"))
            if isinstance(val, str) and "\n" in val:
                ada_multiline = True
                wrap = True
            sel.alignment = Alignment(horizontal=align_h, vertical="center", wrap_text=wrap)
            sel.font = Font(
                bold=bool(spec.get("bold")),
                color=spec.get("color") or _WARNA_GELAP_TEKS,
                size=10,
            )
            fmt = spec.get("number_format")
            if fmt is None:
                fmt = kolom[c_idx - 1][2]
            if isinstance(val, datetime):
                sel.number_format = "dd/mm/yyyy hh:mm"
            elif isinstance(val, (int, float)) and fmt:
                sel.number_format = fmt
            bottom_side = None
            if is_last_body and baris_total is None:
                bottom_side = _SIDE_LUAR
            elif not is_last_body:
                bottom_side = _SIDE_BARIS
            sel.border = _border_sel(
                left=_SIDE_LUAR if c_idx == 1 else _SIDE_KOLOM,
                right=_SIDE_LUAR if c_idx == n_cols else _SIDE_KOLOM,
                bottom=bottom_side,
            )
        ws.row_dimensions[r_idx].height = 32 if ada_multiline else 23

    last_data_row = max(2, len(baris_sel) + 2)
    ws.auto_filter.ref = f"A2:{last_col_letter}{last_data_row}"
    next_row = last_data_row + 1

    # Baris total opsional (dengan dukungan merge A..B)
    if baris_total is not None:
        r_tot = len(baris_sel) + 3
        ada_multiline = False
        col_cursor = 1
        for spec in baris_total:
            span = int(spec.get("colspan") or 1)
            if col_cursor == 1 and merge_total_cols > 1 and span == 1:
                span = merge_total_cols
            end_col = min(n_cols, col_cursor + span - 1)
            val = spec.get("value")
            sel = ws.cell(row=r_tot, column=col_cursor, value=_aman_excel(val))
            wrap = bool(spec.get("wrap"))
            if isinstance(val, str) and "\n" in val:
                ada_multiline = True
                wrap = True
            align_h = spec.get("align") or kolom[col_cursor - 1][3]
            sel.font = Font(bold=True, color=spec.get("color") or _WARNA_GELAP_TEKS, size=10)
            sel.alignment = Alignment(horizontal=align_h, vertical="center", wrap_text=wrap)
            sel.fill = _FILL_FOOTER
            fmt = spec.get("number_format")
            if fmt is None:
                fmt = kolom[col_cursor - 1][2]
            if isinstance(val, datetime):
                sel.number_format = "dd/mm/yyyy hh:mm"
            elif isinstance(val, (int, float)) and fmt:
                sel.number_format = fmt
            if end_col > col_cursor:
                ws.merge_cells(
                    start_row=r_tot,
                    start_column=col_cursor,
                    end_row=r_tot,
                    end_column=end_col,
                )
            for k in range(col_cursor, end_col + 1):
                c_k = ws.cell(row=r_tot, column=k)
                c_k.fill = _FILL_FOOTER
                c_k.border = _border_sel(
                    left=_SIDE_LUAR if k == 1 else (_SIDE_KOLOM if k == col_cursor else None),
                    right=_SIDE_LUAR if k == n_cols else (_SIDE_KOLOM if k == end_col else None),
                    top=_SIDE_TOTAL_TOP,
                    bottom=_SIDE_LUAR,
                )
            col_cursor = end_col + 1
        ws.row_dimensions[r_tot].height = 34 if ada_multiline else 25
        next_row = r_tot + 1

    # Catatan ambang batas otomatis di bawah tabel
    if catatan_bawah:
        r_note = next_row
        c_note = ws.cell(row=r_note, column=1, value=_aman_excel(catatan_bawah))
        c_note.font = Font(size=9.5, color=_WARNA_NOTE_TEKS)
        c_note.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        if n_cols > 1:
            ws.merge_cells(start_row=r_note, start_column=1, end_row=r_note, end_column=n_cols)
        ws.row_dimensions[r_note].height = 28

    ws.views.sheetView[0].showGridLines = False


def _sel_laporan_pt(ringkasan_pt: list[dict]) -> list[list[dict[str, Any]]]:
    hasil: list[list[dict[str, Any]]] = []
    for r in ringkasan_pt:
        perlu = int(r.get("perlu_dicek") or 0)
        rincian = r.get("ringkasan_bermasalah_rincian")
        if rincian is None:
            msl = str(r.get("ringkasan_masalah") or "")
            rincian = "" if (not msl or msl == "Semua alat normal") else msl
        kering = int(r.get("blok_kering") or 0)
        tmat_v = r.get("tmat_rata_cm")
        hujan_v = r.get("hujan_rata_mm")
        soil_v = r.get("kelembapan_rata_pct")
        pct_v = r.get("ketersediaan_pct")
        row_fill = _FILL_BERMASALAH if perlu > 0 else _FILL_PUTIH
        baris = [
            {"value": r.get("pt") or "-", "bold": True, "color": _WARNA_GELAP_TEKS},
            {"value": r.get("region") or "-", "color": _WARNA_AREA_TEKS},
            {"value": int(r.get("total") or 0), "color": _WARNA_GELAP_TEKS},
            {
                "value": _teks_bermasalah_excel(perlu, str(rincian or "")),
                "color": _WARNA_MERAH_TEKS if perlu > 0 else _WARNA_HIJAU_TEKS,
                "wrap": True,
            },
            {
                "value": tmat_v if tmat_v is not None else "-",
                "color": _WARNA_GELAP_TEKS if tmat_v is not None else _WARNA_NOTE_TEKS,
            },
            {
                "value": kering,
                "bold": kering > 0,
                "color": _WARNA_MERAH_TEKS if kering > 0 else "374151",
            },
            {
                "value": hujan_v if hujan_v is not None else "-",
                "color": _WARNA_BIRU_TEKS if hujan_v is not None else _WARNA_NOTE_TEKS,
            },
            {
                "value": soil_v if soil_v is not None else "-",
                "color": _WARNA_HIJAU_TEKS if soil_v is not None else _WARNA_NOTE_TEKS,
                "number_format": _fmt_persen_excel(soil_v),
            },
            {
                "value": pct_v if pct_v is not None else 0.0,
                "bold": True,
                "color": _WARNA_GELAP_TEKS,
                "number_format": _fmt_persen_excel(pct_v if pct_v is not None else 0.0),
            },
        ]
        for cell in baris:
            cell["fill"] = row_fill
        hasil.append(baris)
    return hasil


def _sel_total_pt(ringkasan_global: dict, area: str = "") -> list[dict[str, Any]]:
    perlu = int(ringkasan_global.get("perlu_dicek") or 0)
    rincian = ringkasan_global.get("ringkasan_bermasalah_rincian")
    if rincian is None:
        msl = str(ringkasan_global.get("ringkasan_masalah") or "")
        rincian = "" if (not msl or msl == "Semua alat normal") else msl
    kering = int(ringkasan_global.get("blok_kering") or 0)
    tmat_v = ringkasan_global.get("tmat_rata_cm")
    hujan_v = ringkasan_global.get("hujan_rata_mm")
    soil_v = ringkasan_global.get("kelembapan_rata_pct")
    pct_v = ringkasan_global.get("ketersediaan_pct")
    label_total = f"Total / Rata-rata ({area})" if area else "Total / Rata-rata"
    return [
        {"value": label_total, "colspan": 2, "align": "left", "color": _WARNA_GELAP_TEKS},
        {"value": int(ringkasan_global.get("total") or 0), "color": _WARNA_GELAP_TEKS},
        {
            "value": _teks_bermasalah_excel(perlu, str(rincian or "")),
            "color": _WARNA_MERAH_TEKS if perlu > 0 else _WARNA_HIJAU_TEKS,
            "wrap": True,
        },
        {
            "value": tmat_v if tmat_v is not None else "-",
            "color": _WARNA_GELAP_TEKS if tmat_v is not None else _WARNA_NOTE_TEKS,
        },
        {
            "value": kering,
            "color": _WARNA_MERAH_TEKS if kering > 0 else "374151",
        },
        {
            "value": hujan_v if hujan_v is not None else "-",
            "color": _WARNA_BIRU_TEKS if hujan_v is not None else _WARNA_NOTE_TEKS,
        },
        {
            "value": soil_v if soil_v is not None else "-",
            "color": _WARNA_HIJAU_TEKS if soil_v is not None else _WARNA_NOTE_TEKS,
            "number_format": _fmt_persen_excel(soil_v),
        },
        {
            "value": pct_v if pct_v is not None else 0.0,
            "color": _WARNA_GELAP_TEKS,
            "number_format": _fmt_persen_excel(pct_v if pct_v is not None else 0.0),
        },
    ]


def _sel_laporan_alat(detail_alat: list[dict]) -> list[list[dict[str, Any]]]:
    hasil: list[list[dict[str, Any]]] = []
    for d in detail_alat:
        status = str(d.get("status") or "-")
        status_color = _WARNA_HIJAU_TEKS if status == "Aktif" else (
            "9A4D00" if status == "Terlambat" else _WARNA_MERAH_TEKS
        )
        zona_lbl = str(d.get("zona_label") or d.get("zona") or "-")
        is_kering = bool(d.get("blok_kering")) or zona_lbl == "Kering"
        tmat_terakhir = d.get("tmat_cm")
        tmat_rata = d.get("tmat_rata_cm")
        hujan_tot = d.get("hujan_total_mm")
        soil_rata = d.get("kelembapan_rata_pct")
        pct_v = d.get("ketersediaan_pct")
        msl_teks = str(d.get("masalah_teks") or "-")
        hasil.append(
            [
                {"value": d.get("name") or "-", "bold": True, "color": _WARNA_GELAP_TEKS},
                {"value": d.get("imei") or "-", "color": _WARNA_AREA_TEKS},
                {"value": d.get("pt") or "-", "color": _WARNA_GELAP_TEKS},
                {"value": d.get("region") or "-", "color": _WARNA_AREA_TEKS},
                {"value": d.get("uplink") or "-", "color": _WARNA_AREA_TEKS},
                {"value": status, "bold": status != "Aktif", "color": status_color},
                {"value": _wib_or_none(d.get("update_terakhir_iso")), "color": _WARNA_AREA_TEKS},
                {"value": int(d.get("jam_tmat") or 0), "color": _WARNA_GELAP_TEKS},
                {"value": int(d.get("jam_target") or 0), "color": _WARNA_GELAP_TEKS},
                {
                    "value": pct_v if pct_v is not None else 0.0,
                    "bold": True,
                    "color": _WARNA_GELAP_TEKS,
                    "number_format": _fmt_persen_excel(pct_v if pct_v is not None else 0.0),
                },
                {
                    "value": tmat_terakhir if tmat_terakhir is not None else "-",
                    "color": _WARNA_MERAH_TEKS if is_kering else _WARNA_GELAP_TEKS,
                },
                {
                    "value": zona_lbl,
                    "bold": is_kering,
                    "color": _WARNA_MERAH_TEKS if is_kering else _WARNA_AREA_TEKS,
                },
                {
                    "value": tmat_rata if tmat_rata is not None else "-",
                    "color": _WARNA_GELAP_TEKS if tmat_rata is not None else _WARNA_NOTE_TEKS,
                },
                {
                    "value": hujan_tot if hujan_tot is not None else "-",
                    "color": _WARNA_BIRU_TEKS if hujan_tot is not None else _WARNA_NOTE_TEKS,
                },
                {
                    "value": soil_rata if soil_rata is not None else "-",
                    "color": _WARNA_HIJAU_TEKS if soil_rata is not None else _WARNA_NOTE_TEKS,
                    "number_format": _fmt_persen_excel(soil_rata),
                },
                {"value": d.get("batt_soc") if d.get("batt_soc") is not None else "-"},
                {"value": d.get("rtt_ms") if d.get("rtt_ms") is not None else "-"},
                {
                    "value": msl_teks,
                    "color": _WARNA_MERAH_TEKS if msl_teks != "-" else _WARNA_NOTE_TEKS,
                    "wrap": True,
                },
                {"value": d.get("perhatian_teks") or "-", "color": _WARNA_AREA_TEKS, "wrap": True},
            ]
        )
    return hasil


def _kolom_laporan_bermasalah(periode_label: str = "7 hari") -> list[tuple[str, int, str, str]]:
    """Definisi 14 kolom Sheet 3: Alat bermasalah (urut durasi terlama)."""
    return [
        ("No", 6, "0", "center"),
        ("Alat", 26, "", "left"),
        ("PT", 9, "", "left"),
        ("Area", 10, "", "left"),
        ("Uplink", 14, "", "center"),
        ("Jenis gangguan", 16, "", "center"),
        ("Durasi gangguan", 18, "", "left"),
        ("Durasi (jam)", 13, "0.0", "right"),
        ("Kirim terakhir", 26, "", "left"),
        ("TMAT terakhir", 14, '0.0" cm"', "right"),
        ("Zona TMAT", 14, "", "center"),
        ("Baterai %", 11, '0"%"', "right"),
        (f"Ketersediaan\n{periode_label}", 15, "", "right"),
        ("Rincian masalah", 32, "", "left"),
    ]


def _sel_laporan_bermasalah(alat_bermasalah: list[dict]) -> list[list[dict[str, Any]]]:
    if not alat_bermasalah:
        return [
            [
                {"value": "-", "color": _WARNA_HIJAU_TEKS},
                {"value": "Semua alat normal", "bold": True, "color": _WARNA_HIJAU_TEKS},
                {"value": "-"},
                {"value": "-"},
                {"value": "-"},
                {"value": "Normal", "bold": True, "color": _WARNA_HIJAU_TEKS},
                {"value": "-"},
                {"value": "-"},
                {"value": "-"},
                {"value": "-"},
                {"value": "-"},
                {"value": "-"},
                {"value": "-"},
                {"value": "Tidak ada gangguan pengiriman atau baterai lemah.", "color": _WARNA_HIJAU_TEKS, "wrap": True},
            ]
        ]

    warna_gangguan = {
        "tanpa-data": "831843",
        "tidak-kirim": _WARNA_MERAH_TEKS,
        "terlambat": "9A4D00",
        "baterai-lemah": "9A3412",
    }
    hasil: list[list[dict[str, Any]]] = []
    for idx, x in enumerate(alat_bermasalah, 1):
        kode = str(x.get("gangguan_kode") or "tidak-kirim")
        lbl_g = str(x.get("gangguan_label") or x.get("status") or "Bermasalah")
        g_color = warna_gangguan.get(kode, _WARNA_MERAH_TEKS)
        durasi_jam = x.get("durasi_jam")
        durasi_teks = str(x.get("durasi_teks") or ("Belum ada data" if durasi_jam is None else "-"))
        tmat_v = x.get("tmat_cm")
        zona_lbl = str(x.get("zona_label") or "-")
        is_kering = bool(x.get("blok_kering")) or zona_lbl == "Kering"
        pct_v = x.get("ketersediaan_pct")
        kirim_lbl = str(x.get("kirim_terakhir_label") or x.get("update_terakhir_label") or "Belum ada data")
        uplink_lbl = str(x.get("uplink_label") or x.get("uplink") or "Tidak tercatat")
        hasil.append(
            [
                {"value": idx, "color": _WARNA_AREA_TEKS},
                {"value": x.get("name") or "-", "bold": True, "color": _WARNA_GELAP_TEKS},
                {"value": x.get("pt") or "-", "color": _WARNA_GELAP_TEKS},
                {"value": x.get("region") or "-", "color": _WARNA_AREA_TEKS},
                {"value": uplink_lbl, "color": _WARNA_AREA_TEKS},
                {"value": lbl_g, "bold": True, "color": g_color},
                {"value": durasi_teks, "bold": True, "color": g_color},
                {"value": durasi_jam if durasi_jam is not None else "-", "color": _WARNA_GELAP_TEKS},
                {"value": kirim_lbl, "color": _WARNA_AREA_TEKS},
                {
                    "value": tmat_v if tmat_v is not None else "-",
                    "color": _WARNA_MERAH_TEKS if is_kering else _WARNA_GELAP_TEKS,
                },
                {
                    "value": zona_lbl,
                    "bold": is_kering,
                    "color": _WARNA_MERAH_TEKS if is_kering else _WARNA_AREA_TEKS,
                },
                {"value": x.get("batt_soc") if x.get("batt_soc") is not None else "-"},
                {
                    "value": pct_v if pct_v is not None else 0.0,
                    "bold": True,
                    "color": _WARNA_GELAP_TEKS,
                    "number_format": _fmt_persen_excel(pct_v if pct_v is not None else 0.0),
                },
                {"value": x.get("masalah_teks") or "-", "color": _WARNA_MERAH_TEKS, "wrap": True},
            ]
        )
    return hasil


KOLOM_ANALISIS_RINGKASAN: list[tuple[str, int, str]] = [
    ("Alat", 26, ""),
    ("IMEI", 18, ""),
    ("PT", 8, ""),
    ("Area", 10, ""),
    ("Respons hidrologi", 18, ""),
    ("Kesehatan sensor", 17, ""),
    ("Sensor hujan", 14, ""),
    ("Sensor TMAT", 14, ""),
    ("Sensor tanah", 14, ""),
    ("Cakupan TMAT %", 15, '0.0"%"'),
    ("Kejadian hujan", 14, "0"),
    ("Total hujan mm", 14, "0.0"),
    ("Median naik TMAT bersih cm", 24, "0.0"),
    ("Maks naik TMAT cm", 17, "0.0"),
    ("Rasio cm/10 mm", 15, "0.0"),
    ("Jeda TMAT jam", 14, "0.0"),
    ("Median naik tanah %", 19, "0.0"),
    ("Amplitudo diurnal cm", 20, "0.0"),
    ("r Suhu-TMAT", 13, "0.00"),
    ("Outlier disaring", 15, "0"),
    ("Korelasi hujan-TMAT", 19, "0.00"),
    ("Korelasi TMAT-tanah", 19, "0.00"),
    ("Catatan sensor", 38, ""),
    ("Kesimpulan", 48, ""),
]

KOLOM_ANALISIS_KEJADIAN: list[tuple[str, int, str]] = [
    ("Mulai WIB", 19, ""),
    ("Selesai WIB", 19, ""),
    ("Durasi jam", 11, "0"),
    ("Total hujan mm", 14, "0.0"),
    ("Puncak hujan mm", 15, "0.0"),
    ("TMAT awal cm", 13, "0.0"),
    ("TMAT puncak cm", 14, "0.0"),
    ("Naik TMAT cm", 13, "0.0"),
    ("Naik TMAT bersih cm", 19, "0.0"),
    ("Rasio cm/10 mm", 15, "0.0"),
    ("Jeda TMAT jam", 13, "0"),
    ("Tanah awal %", 13, "0.0"),
    ("Tanah puncak %", 14, "0.0"),
    ("Naik tanah %", 13, "0.0"),
    ("Penilaian", 18, ""),
]


def xlsx_stasiun(
    conn: sqlite3.Connection, imei: str, dari_iso: str, sampai_iso: str
) -> bytes:
    rows = conn.execute(
        """SELECT hour_iso, tmat_cm, rain_mm, soil_pct, batt_soc, batt_v,
                  batt_cur, batt_temp, rtt_ms, uplink_mode, sat
           FROM reading
           WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
           ORDER BY hour_iso""",
        (imei, dari_iso, sampai_iso),
    ).fetchall()
    data = [
        (
            _wib(r["hour_iso"]),
            r["tmat_cm"], r["rain_mm"], r["soil_pct"], r["batt_soc"],
            r["batt_v"], r["batt_cur"], r["batt_temp"], r["rtt_ms"],
            (r["uplink_mode"] or "").upper() or None, r["sat"],
        )
        for r in rows
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "TMAT per jam"
    _tulis(ws, KOLOM_STASIUN, data)
    return _simpan(wb)


def xlsx_matriks(jam: list[str], baris: list[tuple]) -> bytes:
    # tanggal ikut ditulis karena 24 jam terakhir bisa melewati tengah malam
    kolom = list(KOLOM_MATRIKS) + [(w.strftime("%d/%m %H.00"), 13) for w in map(_wib, jam)]
    wb = Workbook()
    ws = wb.active
    ws.title = "Arsip TMAT"
    _tulis(ws, kolom, baris)
    return _simpan(wb)


def xlsx_laporan_pt(
    ringkasan_pt: list[dict],
    ringkasan_global: dict,
    *,
    periode_label: str = "7 hari",
    batas_kering_label: str = "<40 cm",
    last_update: str = "",
    area: str = "",
    catatan_ambang: str = "",
) -> bytes:
    tgl_update = (
        last_update
        or str(ringkasan_global.get("last_update_eyd") or ringkasan_global.get("last_update_tanggal") or "")
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan per PT"
    _tulis_sheet_laporan_merah(
        ws,
        _kolom_laporan_pt(periode_label, batas_kering_label),
        _sel_laporan_pt(ringkasan_pt),
        last_update=tgl_update,
        baris_total=_sel_total_pt(ringkasan_global, area=area),
        merge_total_cols=2,
        catatan_bawah=catatan_ambang,
    )
    return _simpan(wb)


def xlsx_laporan_alat(
    detail_alat: list[dict],
    *,
    periode_label: str = "7 hari",
    last_update: str = "",
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Detail per alat"
    _tulis_sheet_laporan_merah(
        ws,
        _kolom_laporan_alat(periode_label),
        _sel_laporan_alat(detail_alat),
        last_update=last_update,
    )
    return _simpan(wb)


def xlsx_laporan_lengkap(
    ringkasan_pt: list[dict],
    detail_alat: list[dict],
    ringkasan_global: dict,
    *,
    periode_label: str = "7 hari",
    batas_kering_label: str = "<40 cm",
    last_update: str = "",
    area: str = "",
    catatan_ambang: str = "",
    alat_bermasalah: list[dict] | None = None,
) -> bytes:
    tgl_update = (
        last_update
        or str(ringkasan_global.get("last_update_eyd") or ringkasan_global.get("last_update_tanggal") or "")
    )
    if alat_bermasalah is None:
        alat_bermasalah = [d for d in detail_alat if d.get("perlu_dicek")]
    wb = Workbook()
    ws_pt = wb.active
    ws_pt.title = "Ringkasan per PT"
    _tulis_sheet_laporan_merah(
        ws_pt,
        _kolom_laporan_pt(periode_label, batas_kering_label),
        _sel_laporan_pt(ringkasan_pt),
        last_update=tgl_update,
        baris_total=_sel_total_pt(ringkasan_global, area=area),
        merge_total_cols=2,
        catatan_bawah=catatan_ambang,
    )
    ws_alat = wb.create_sheet("Detail per alat")
    _tulis_sheet_laporan_merah(
        ws_alat,
        _kolom_laporan_alat(periode_label),
        _sel_laporan_alat(detail_alat),
        last_update=tgl_update,
    )
    ws_msl = wb.create_sheet("Alat bermasalah")
    _tulis_sheet_laporan_merah(
        ws_msl,
        _kolom_laporan_bermasalah(periode_label),
        _sel_laporan_bermasalah(alat_bermasalah),
        last_update=tgl_update,
    )
    return _simpan(wb)


def xlsx_analisis_ringkasan(ringkasan_alat: list[dict]) -> bytes:
    data = [
        (
            r["name"],
            r["imei"],
            r["pt"],
            r["region"],
            r.get("status_respons") or r["status"],
            r.get("kesehatan_sensor") or "-",
            (r.get("sensor") or {}).get("hujan", {}).get("status", "-"),
            (r.get("sensor") or {}).get("tmat", {}).get("status", "-"),
            (r.get("sensor") or {}).get("soil", {}).get("status", "-"),
            r.get("cakupan_tmat_pct"),
            r["jumlah_kejadian"],
            r["total_hujan_mm"],
            r.get("median_delta_tmat_bersih_cm"),
            r["maks_delta_tmat_cm"],
            r.get("rasio_tmat_per_10mm"),
            r["median_lag_tmat_jam"],
            r.get("median_delta_soil_pct"),
            (r.get("diurnal") or {}).get("amplitudo_cm"),
            (r.get("diurnal") or {}).get("r_suhu"),
            (r.get("outlier") or {}).get("total", 0),
            r["r_hujan_tmat"],
            r["r_tmat_soil"],
            r["catatan_teks"] or "-",
            r["kesimpulan"],
        )
        for r in ringkasan_alat
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "Analisis sensor"
    _tulis_sheet(ws, KOLOM_ANALISIS_RINGKASAN, data)
    return _simpan(wb)


def xlsx_analisis_kejadian(kejadian: list[dict]) -> bytes:
    data = [
        (
            _wib_or_none(k.get("mulai_iso")),
            _wib_or_none(k.get("selesai_iso")),
            k["durasi_jam"],
            k["total_hujan_mm"],
            k["puncak_hujan_mm"],
            k["tmat_awal_cm"],
            k["tmat_puncak_cm"],
            k["delta_tmat_cm"],
            k.get("delta_tmat_bersih_cm"),
            k.get("rasio_tmat_per_10mm"),
            k["lag_tmat_jam"],
            k["soil_awal_pct"],
            k["soil_puncak_pct"],
            k["delta_soil_pct"],
            k["status"],
        )
        for k in kejadian
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "Kejadian hujan"
    _tulis_sheet(ws, KOLOM_ANALISIS_KEJADIAN, data)
    return _simpan(wb)
