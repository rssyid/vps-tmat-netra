"""Ekspor tabel halaman arsip ke Excel (.xlsx)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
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


KOLOM_LAPORAN_PT: list[tuple[str, int, str]] = [
    ("PT", 10, ""),
    ("Area", 10, ""),
    ("Total alat", 11, "0"),
    ("Aktif", 8, "0"),
    ("Terlambat", 10, "0"),
    ("Tidak kirim", 12, "0"),
    ("Tanpa data", 11, "0"),
    ("Baterai lemah", 14, "0"),
    ("Perlu dicek", 12, "0"),
    ("Ketersediaan %", 15, '0.0"%"'),
    ("Update terakhir", 19, ""),
    ("Ringkasan masalah", 30, ""),
    ("Catatan perhatian", 26, ""),
]

KOLOM_LAPORAN_ALAT: list[tuple[str, int, str]] = [
    ("Alat", 26, ""),
    ("IMEI", 18, ""),
    ("PT", 8, ""),
    ("Area", 10, ""),
    ("Uplink", 10, ""),
    ("Status", 14, ""),
    ("Update terakhir", 19, ""),
    ("Jam tersedia", 13, "0"),
    ("Total jam", 10, "0"),
    ("Ketersediaan %", 15, '0.0"%"'),
    ("TMAT cm", 10, "0.0"),
    ("Baterai %", 10, "0"),
    ("Jaringan ms", 12, "0"),
    ("Masalah (perlu dicek)", 30, ""),
    ("Catatan perhatian", 26, ""),
]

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


def _baris_pt(ringkasan_pt: list[dict]) -> list[tuple]:
    return [
        (
            r["pt"],
            r["region"],
            r["total"],
            r["aktif"],
            r["terlambat"],
            r["tidak_kirim"],
            r["tidak_ada_data"],
            r["baterai_lemah"],
            r["perlu_dicek"],
            r["ketersediaan_pct"],
            _wib_or_none(r.get("update_terakhir_iso")),
            r["ringkasan_masalah"],
            r["ringkasan_perhatian"] or "-",
        )
        for r in ringkasan_pt
    ]


def _baris_total_pt(ringkasan_global: dict) -> tuple:
    return (
        "Total / Rata-rata",
        "Semua area",
        ringkasan_global["total"],
        ringkasan_global["aktif"],
        ringkasan_global["terlambat"],
        ringkasan_global["tidak_kirim"],
        ringkasan_global["tidak_ada_data"],
        ringkasan_global["baterai_lemah"],
        ringkasan_global["perlu_dicek"],
        ringkasan_global["ketersediaan_pct"],
        _wib_or_none(ringkasan_global.get("update_terakhir_iso")),
        ringkasan_global["ringkasan_masalah"],
        ringkasan_global["ringkasan_perhatian"] or "-",
    )


def _baris_alat(detail_alat: list[dict]) -> list[tuple]:
    return [
        (
            d["name"],
            d["imei"],
            d["pt"],
            d["region"],
            d["uplink"] or "-",
            d["status"],
            _wib_or_none(d.get("update_terakhir_iso")),
            d["jam_tmat"],
            d["jam_target"],
            d["ketersediaan_pct"],
            d["tmat_cm"],
            d["batt_soc"],
            d["rtt_ms"],
            d["masalah_teks"] or "-",
            d["perhatian_teks"] or "-",
        )
        for d in detail_alat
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


def xlsx_laporan_pt(ringkasan_pt: list[dict], ringkasan_global: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan per PT"
    _tulis_sheet(ws, KOLOM_LAPORAN_PT, _baris_pt(ringkasan_pt), _baris_total_pt(ringkasan_global))
    return _simpan(wb)


def xlsx_laporan_alat(detail_alat: list[dict]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Detail per alat"
    _tulis_sheet(ws, KOLOM_LAPORAN_ALAT, _baris_alat(detail_alat))
    return _simpan(wb)


def xlsx_laporan_lengkap(
    ringkasan_pt: list[dict],
    detail_alat: list[dict],
    ringkasan_global: dict,
) -> bytes:
    wb = Workbook()
    ws_pt = wb.active
    ws_pt.title = "Ringkasan per PT"
    _tulis_sheet(ws_pt, KOLOM_LAPORAN_PT, _baris_pt(ringkasan_pt), _baris_total_pt(ringkasan_global))
    ws_alat = wb.create_sheet("Detail per alat")
    _tulis_sheet(ws_alat, KOLOM_LAPORAN_ALAT, _baris_alat(detail_alat))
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
