#!/usr/bin/env python3
"""Perhitungan laporan ketersediaan data, masalah per PT, dan analisis sensor.

Dipakai bersama oleh server web (serve.py), endpoint JSON, dan ekspor Excel (ekspor.py).
Seluruh ambang status pengiriman, baterai, sinyal, dan zona TMAT diambil dari aturan.py.
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from aturan import (
    BULAN,
    BULAN_SINGKAT,
    NAMA_ZONA,
    WIB,
    AturanAmbang,
    AturanAnalisis,
    baca_batas_basi,
    indikator_perhatian,
    label_lengkap,
    label_tanggal_iso,
    label_waktu,
    masalah_alat,
    muat_aturan,
    muat_aturan_analisis,
    muat_satu_stasiun,
    muat_stasiun,
    num,
    parse_hour,
    status_baterai,
    status_kesegaran_arsip,
    status_pengiriman,
    status_sinyal,
    waktu_ringkas,
    wib,
    zona,
)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_tgl_wib(teks: str) -> Any | None:
    if not teks:
        return None
    try:
        return datetime.strptime(teks.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


MAX_RANGE_DAYS = 90


def rentang_efektif(
    conn: sqlite3.Connection | None,
    dari: str = "",
    sampai: str = "",
    hari: int = 7,
    sekarang: datetime | None = None,
) -> tuple[str, str, str, str, int]:
    """Hitung rentang UTC dan jumlah jam efektif (jam masa depan tidak dihitung bolong).

    Mengembalikan (dari_iso, sampai_iso_eksklusif, dari_s, sampai_s, jam_target).
    """
    _ = conn  # parameter disediakan agar tanda tangan konsisten dan siap bila butuh kalibrasi DB
    sekarang = sekarang or datetime.now(timezone.utc)
    hari = max(1, min(MAX_RANGE_DAYS, int(hari or 7)))
    hari_ini = sekarang.astimezone(WIB).date()
    jam_penuh_sekarang = sekarang.astimezone(timezone.utc).replace(
        minute=0, second=0, microsecond=0
    )
    batas_akhir_sekarang = jam_penuh_sekarang + timedelta(hours=1)

    d_tgl = _parse_tgl_wib(dari)
    s_tgl = _parse_tgl_wib(sampai)

    # Preset tepat 24 jam (ketika pengguna tidak menentukan tanggal kustom)
    if hari == 1 and d_tgl is None and s_tgl is None:
        awal_utc = batas_akhir_sekarang - timedelta(hours=24)
        akhir_utc = batas_akhir_sekarang
        dari_s = awal_utc.astimezone(WIB).date().strftime("%Y-%m-%d")
        sampai_s = (akhir_utc - timedelta(seconds=1)).astimezone(WIB).date().strftime("%Y-%m-%d")
        return _iso_utc(awal_utc), _iso_utc(akhir_utc), dari_s, sampai_s, 24

    if d_tgl is None:
        d_tgl = hari_ini - timedelta(days=hari - 1)
    if s_tgl is None:
        s_tgl = hari_ini
    if d_tgl > s_tgl:
        d_tgl, s_tgl = s_tgl, d_tgl
    if (s_tgl - d_tgl).days >= MAX_RANGE_DAYS:
        d_tgl = s_tgl - timedelta(days=MAX_RANGE_DAYS - 1)

    awal_utc = datetime(d_tgl.year, d_tgl.month, d_tgl.day, tzinfo=WIB).astimezone(
        timezone.utc
    )
    akhir_utc = datetime(
        s_tgl.year, s_tgl.month, s_tgl.day, tzinfo=WIB
    ).astimezone(timezone.utc) + timedelta(days=1)

    # Jangan hitung jam masa depan pada hari berjalan sebagai data bolong
    if awal_utc < batas_akhir_sekarang < akhir_utc:
        akhir_efektif = batas_akhir_sekarang
    else:
        akhir_efektif = akhir_utc

    jam_target = max(1, int(round((akhir_efektif - awal_utc).total_seconds() / 3600.0)))
    return (
        _iso_utc(awal_utc),
        _iso_utc(akhir_efektif),
        d_tgl.strftime("%Y-%m-%d"),
        s_tgl.strftime("%Y-%m-%d"),
        jam_target,
    )


def _label_rentang(dari_s: str, sampai_s: str, hari: int, dari_param: str, sampai_param: str) -> str:
    if hari == 1 and not _parse_tgl_wib(dari_param) and not _parse_tgl_wib(sampai_param):
        return "24 jam terakhir"
    if dari_s == sampai_s:
        return label_tanggal_iso(dari_s)
    return f"{label_tanggal_iso(dari_s)} sampai {label_tanggal_iso(sampai_s)}"


def _label_periode_kolom(
    dari_s: str, sampai_s: str, hari: int, dari_param: str, sampai_param: str
) -> str:
    if hari == 1 and not _parse_tgl_wib(dari_param) and not _parse_tgl_wib(sampai_param):
        return "24 jam"
    try:
        d1 = datetime.strptime(dari_s, "%Y-%m-%d").date()
        d2 = datetime.strptime(sampai_s, "%Y-%m-%d").date()
        n_hari = max(1, (d2 - d1).days + 1)
        return f"{n_hari} hari"
    except ValueError:
        return f"{max(1, int(hari or 7))} hari"


def _label_batas_kering(batas_cm: float) -> str:
    v = abs(float(batas_cm))
    if abs(v - round(v)) < 1e-9:
        return f"<{int(round(v))} cm"
    return f"<{num(v)} cm"


def _tanggal_dmy_wib(iso_utc: str | None, fallback_iso_tgl: str) -> str:
    if iso_utc:
        try:
            return wib(iso_utc).strftime("%d/%m/%Y")
        except ValueError:
            pass
    try:
        return datetime.strptime(fallback_iso_tgl, "%Y-%m-%d").date().strftime("%d/%m/%Y")
    except ValueError:
        return fallback_iso_tgl


def _fmt_angka_ringkas(nilai: float) -> str:
    v = float(nilai)
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return num(v)


def _durasi_rinci(jam: float | None) -> str:
    """Ubah selisih jam menjadi teks durasi rinci dalam Bahasa Indonesia polos."""
    if jam is None:
        return "Belum ada data"
    if jam < 1.0:
        return "Kurang dari 1 jam"
    if jam < 24.0:
        return f"{int(jam)} jam"
    hari = int(jam // 24)
    sisa = int(jam % 24)
    if sisa > 0:
        return f"{hari} hari {sisa} jam"
    return f"{hari} hari"


def _tanggal_eyd_wib(iso_utc: str | None, fallback_iso_tgl: str) -> str:
    """Format tanggal penuh tidak ambigu, misalnya 26 Desember 2026."""
    if iso_utc:
        try:
            dt = wib(iso_utc)
            return f"{dt.day} {BULAN[dt.month]} {dt.year}"
        except ValueError:
            pass
    return label_tanggal_iso(fallback_iso_tgl)


def _waktu_ringkas_eyd(iso_utc: str | None) -> str:
    """Format waktu ringkas tidak ambigu, misalnya 7 Des 2026 pukul 05.46 WIB."""
    if not iso_utc:
        return "Belum ada data"
    try:
        dt = wib(iso_utc)
    except ValueError:
        return iso_utc
    return f"{dt.day} {BULAN_SINGKAT[dt.month]} {dt.year} pukul {dt.strftime('%H.%M')} WIB"


def _catatan_ambang(a: AturanAmbang) -> str:
    """Susun catatan ambang batas otomatis sesuai aturan aktif."""
    aktif = _fmt_angka_ringkas(a.aktif_maks_jam)
    lambat = _fmt_angka_ringkas(a.terlambat_maks_jam)
    bat = _fmt_angka_ringkas(a.baterai_lemah_maks)
    return (
        f"Catatan: Terlambat berarti alat belum mengirim data lebih dari {aktif} sampai {lambat} jam. "
        f"Tidak kirim berarti lebih dari {lambat} jam. "
        f"Baterai lemah berarti daya {bat}% ke bawah."
    )


_URUT_GANGGUAN = {
    "tanpa-data": 0,
    "tidak-kirim": 1,
    "terlambat": 2,
    "baterai-lemah": 3,
}


def _label_uplink(raw: str | None) -> tuple[str, str]:
    """Ubah uplink_mode mentah menjadi (label_tampil, kode_css)."""
    teks = (raw or "").strip()
    k = teks.lower()
    if k == "gsm":
        return "GSM", "gsm"
    if k == "starlink":
        return "Starlink", "starlink"
    if teks:
        return teks.upper(), "lain"
    return "Tidak tercatat", "kosong"


def _bangun_slot_strip(
    dari_iso: str,
    sampai_iso: str,
    dari_s: str,
    sampai_s: str,
    hari: int,
    dari_param: str,
    sampai_param: str,
) -> tuple[dict[str, Any], list[tuple[int, int, int]], str, str]:
    """Bangun definisi slot strip status (3 jam untuk 24 jam, harian maks 30 hari)."""
    is_24jam = (
        hari == 1
        and not _parse_tgl_wib(dari_param)
        and not _parse_tgl_wib(sampai_param)
    )
    if is_24jam:
        awal_dt = parse_hour(dari_iso)
        slots: list[dict[str, Any]] = []
        rentang_ms: list[tuple[int, int, int]] = []
        for idx in range(8):
            s_dt = awal_dt + timedelta(hours=idx * 3)
            e_dt = s_dt + timedelta(hours=3)
            s_wib = s_dt.astimezone(WIB)
            e_wib = e_dt.astimezone(WIB)
            lbl = (
                f"{s_wib.day} {BULAN_SINGKAT[s_wib.month]} "
                f"{s_wib.strftime('%H.%M')}-{e_wib.strftime('%H.%M')} WIB"
            )
            slots.append({"key": f"{idx}", "label": lbl, "target": 3})
            rentang_ms.append((int(s_dt.timestamp() * 1000), int(e_dt.timestamp() * 1000), 3))
        meta = {
            "mode": "3jam",
            "jumlah": len(slots),
            "rentang_ringkas": "24 jam terakhir (per 3 jam)",
            "awal_label": slots[0]["label"],
            "akhir_label": slots[-1]["label"],
            "dipotong": False,
            "slots": slots,
        }
        return meta, rentang_ms, dari_iso, "3jam"

    d1 = _parse_tgl_wib(dari_s) or datetime.now(WIB).date()
    d2 = _parse_tgl_wib(sampai_s) or d1
    if d1 > d2:
        d1, d2 = d2, d1
    if (d2 - d1).days + 1 > 30:
        dipotong = True
        d_start = d2 - timedelta(days=29)
    else:
        dipotong = False
        d_start = d1

    awal_efektif = parse_hour(dari_iso)
    akhir_efektif = parse_hour(sampai_iso)
    strip_dari_dt = datetime(d_start.year, d_start.month, d_start.day, tzinfo=WIB).astimezone(
        timezone.utc
    )
    slots = []
    rentang_ms = []
    cur = d_start
    while cur <= d2:
        c_awal = datetime(cur.year, cur.month, cur.day, tzinfo=WIB).astimezone(timezone.utc)
        c_akhir = c_awal + timedelta(days=1)
        eff_s = max(c_awal, awal_efektif)
        eff_e = min(c_akhir, akhir_efektif)
        if eff_e > eff_s:
            target = max(1, int(round((eff_e - eff_s).total_seconds() / 3600.0)))
        else:
            target = 24
        lbl = f"{cur.day} {BULAN_SINGKAT[cur.month]}"
        slots.append({"key": cur.strftime("%Y-%m-%d"), "label": lbl, "target": target})
        rentang_ms.append((int(c_awal.timestamp() * 1000), int(c_akhir.timestamp() * 1000), target))
        cur += timedelta(days=1)

    awal_lbl = slots[0]["label"]
    akhir_lbl = slots[-1]["label"]
    if len(slots) == 1:
        ringkas = awal_lbl
    elif dipotong:
        ringkas = f"30 hari terakhir ({awal_lbl} sampai {akhir_lbl})"
    else:
        ringkas = f"{awal_lbl} sampai {akhir_lbl} ({len(slots)} hari)"
    meta = {
        "mode": "harian",
        "jumlah": len(slots),
        "rentang_ringkas": ringkas,
        "awal_label": awal_lbl,
        "akhir_label": akhir_lbl,
        "dipotong": dipotong,
        "slots": slots,
    }
    return meta, rentang_ms, _iso_utc(strip_dari_dt), "harian"


def kelas_ketersediaan(pct: float) -> tuple[str, str]:
    """Klasifikasi persentase ketersediaan data TMAT."""
    if pct >= 90.0:
        return "Baik", "s-aktif"
    if pct >= 70.0:
        return "Perhatian", "s-lambat"
    return "Rendah", "s-tidak"


def _daftar_area(stasiun: list[Any]) -> list[str]:
    item = sorted({str(s["region"] or "") for s in stasiun if s["region"]})
    return item or ["Kalbar", "Riau"]


def _ringkas_hitungan(bagian: list[tuple[int, str]]) -> str:
    teks = [f"{jml} {nama}" for jml, nama in bagian if jml > 0]
    return ", ".join(teks)


def hitung_ringkasan_global_pt(
    pt_rows: list[dict[str, Any]],
    fallback_sampai: str = "",
) -> dict[str, Any]:
    """Hitung ringkasan total tertimbang per alat dari daftar baris ringkasan_pt."""
    g_total = g_aktif = g_lambat = g_tidak = g_kosong = 0
    g_bat_lemah = g_perlu = g_bat_waspada = g_sinyal_lemah = 0
    g_blok_kering = g_jam_tmat = g_jam_target = 0
    g_tmat_sum = g_hujan_sum = g_soil_sum = 0.0
    g_tmat_cnt = g_hujan_cnt = g_soil_cnt = 0
    g_last_iso: str | None = None

    for r in pt_rows:
        g_total += int(r.get("total") or 0)
        g_aktif += int(r.get("aktif") or 0)
        g_lambat += int(r.get("terlambat") or 0)
        g_tidak += int(r.get("tidak_kirim") or 0)
        g_kosong += int(r.get("tidak_ada_data") or 0)
        g_bat_lemah += int(r.get("baterai_lemah") or 0)
        g_perlu += int(r.get("perlu_dicek") or 0)
        g_bat_waspada += int(r.get("baterai_waspada") or 0)
        g_sinyal_lemah += int(r.get("sinyal_lemah") or 0)
        g_blok_kering += int(r.get("blok_kering") or 0)
        g_jam_tmat += int(r.get("jam_tmat_total") or 0)
        g_jam_target += int(r.get("jam_target_total") or 0)
        t_cnt = int(r.get("tmat_valid_count") or 0)
        if t_cnt > 0:
            g_tmat_sum += float(r.get("tmat_sum") or 0.0)
            g_tmat_cnt += t_cnt
        h_cnt = int(r.get("hujan_valid_count") or 0)
        if h_cnt > 0:
            g_hujan_sum += float(r.get("hujan_sum") or 0.0)
            g_hujan_cnt += h_cnt
        s_cnt = int(r.get("kelembapan_valid_count") or 0)
        if s_cnt > 0:
            g_soil_sum += float(r.get("kelembapan_sum") or 0.0)
            g_soil_cnt += s_cnt
        last_pt = r.get("update_terakhir_iso")
        if last_pt and (g_last_iso is None or last_pt > g_last_iso):
            g_last_iso = last_pt

    g_pct = round((g_jam_tmat / g_jam_target) * 100.0, 1) if g_jam_target > 0 else 0.0
    g_pct_lbl, g_pct_cls = kelas_ketersediaan(g_pct)
    g_msl = _ringkas_hitungan(
        [
            (g_tidak, "tidak kirim"),
            (g_lambat, "terlambat"),
            (g_kosong, "tanpa data"),
            (g_bat_lemah, "baterai lemah"),
        ]
    )
    g_prh = _ringkas_hitungan(
        [(g_bat_waspada, "baterai waspada"), (g_sinyal_lemah, "sinyal lemah")]
    )
    return {
        "total": g_total,
        "aktif": g_aktif,
        "terlambat": g_lambat,
        "tidak_kirim": g_tidak,
        "tidak_ada_data": g_kosong,
        "baterai_lemah": g_bat_lemah,
        "perlu_dicek": g_perlu,
        "baterai_waspada": g_bat_waspada,
        "sinyal_lemah": g_sinyal_lemah,
        "blok_kering": g_blok_kering,
        "tmat_rata_cm": round(g_tmat_sum / g_tmat_cnt, 1) if g_tmat_cnt > 0 else None,
        "tmat_sum": round(g_tmat_sum, 4),
        "tmat_valid_count": g_tmat_cnt,
        "hujan_rata_mm": round(g_hujan_sum / g_hujan_cnt, 1) if g_hujan_cnt > 0 else None,
        "hujan_sum": round(g_hujan_sum, 4),
        "hujan_valid_count": g_hujan_cnt,
        "kelembapan_rata_pct": round(g_soil_sum / g_soil_cnt, 1) if g_soil_cnt > 0 else None,
        "kelembapan_sum": round(g_soil_sum, 4),
        "kelembapan_valid_count": g_soil_cnt,
        "jam_tmat_total": g_jam_tmat,
        "jam_target_total": g_jam_target,
        "ketersediaan_pct": g_pct,
        "ketersediaan_label": g_pct_lbl,
        "ketersediaan_kelas": g_pct_cls,
        "update_terakhir_iso": g_last_iso,
        "update_terakhir_label": label_lengkap(g_last_iso) if g_last_iso else "Belum ada data",
        "update_terakhir_ringkas": waktu_ringkas(g_last_iso) if g_last_iso else "Belum ada",
        "last_update_tanggal": _tanggal_dmy_wib(g_last_iso, fallback_sampai),
        "last_update_eyd": _tanggal_eyd_wib(g_last_iso, fallback_sampai),
        "ringkasan_bermasalah_rincian": g_msl,
        "ringkasan_masalah": g_msl or "Semua alat normal",
        "ringkasan_perhatian": g_prh,
    }


def build_laporan_payload(
    conn: sqlite3.Connection,
    dari: str = "",
    sampai: str = "",
    hari: int = 7,
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
    aturan_analisis: AturanAnalisis | None = None,
) -> dict[str, Any]:
    """Bangun payload lengkap untuk halaman /laporan dan /api/laporan.json."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    aa = aturan_analisis if aturan_analisis is not None else muat_aturan_analisis()
    dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
        conn, dari=dari, sampai=sampai, hari=hari, sekarang=sekarang
    )
    rentang_label = _label_rentang(dari_s, sampai_s, hari, dari, sampai)
    periode_label = _label_periode_kolom(dari_s, sampai_s, hari, dari, sampai)
    batas_kering_label = _label_batas_kering(a.tmat_kering_batas)

    agg_rows = conn.execute(
        """SELECT imei,
                  COUNT(DISTINCT CASE WHEN tmat_cm IS NOT NULL THEN hour_iso END) AS jam_tmat,
                  COUNT(DISTINCT hour_iso) AS jam_baris,
                  AVG(CASE WHEN tmat_cm IS NOT NULL AND tmat_cm >= ? AND tmat_cm <= ? THEN tmat_cm END) AS tmat_rata_cm,
                  SUM(CASE WHEN rain_mm IS NOT NULL AND rain_mm >= 0.0 THEN rain_mm END) AS hujan_total_mm,
                  COUNT(CASE WHEN rain_mm IS NOT NULL AND rain_mm >= 0.0 THEN 1 END) AS jam_hujan,
                  AVG(CASE WHEN soil_pct IS NOT NULL AND soil_pct >= 0.0 AND soil_pct <= 100.0 THEN soil_pct END) AS kelembapan_rata_pct
           FROM reading
           WHERE hour_iso >= ? AND hour_iso < ?
           GROUP BY imei""",
        (aa.tmat_min_cm, aa.tmat_maks_cm, dari_iso, sampai_iso),
    ).fetchall()
    agg_map = {str(r["imei"]): r for r in agg_rows}

    stasiun = muat_stasiun(conn)
    detail_alat: list[dict[str, Any]] = []
    alat_bermasalah: list[dict[str, Any]] = []
    pt_buckets: dict[str, dict[str, Any]] = {}

    g_baik = g_rendah = 0

    for s in stasiun:
        imei = str(s["imei"])
        pt_n = str(s["pt"] or "")
        reg = str(s["region"] or "")
        terakhir_iso = s["terakhir"]

        status_lbl, lama, status_cls = status_pengiriman(terakhir_iso, sekarang, a)
        lbl_b, cls_b = status_baterai(s["batt_soc"], a)
        lbl_s, cls_s = status_sinyal(s["rtt_ms"], a)
        masalah_raw = masalah_alat(conn, s, sekarang, a)
        perhatian_raw = indikator_perhatian(conn, s, a)

        agg_r = agg_map.get(imei)
        jam_tmat = min(jam_target, int(agg_r["jam_tmat"] or 0)) if agg_r is not None else 0
        tmat_avg_raw = (
            float(agg_r["tmat_rata_cm"])
            if agg_r is not None and agg_r["tmat_rata_cm"] is not None
            else None
        )
        jam_hujan = int(agg_r["jam_hujan"] or 0) if agg_r is not None else 0
        hujan_tot_raw = (
            float(agg_r["hujan_total_mm"])
            if agg_r is not None and jam_hujan > 0 and agg_r["hujan_total_mm"] is not None
            else None
        )
        soil_avg_raw = (
            float(agg_r["kelembapan_rata_pct"])
            if agg_r is not None and agg_r["kelembapan_rata_pct"] is not None
            else None
        )

        pct = round((jam_tmat / jam_target) * 100.0, 1) if jam_target > 0 else 0.0
        pct_lbl, pct_cls = kelas_ketersediaan(pct)

        perlu = bool(masalah_raw)
        is_bat_lemah = cls_b == "s-tidak"
        is_bat_waspada = cls_b == "s-lambat"
        is_sinyal_lemah = cls_s == "s-tidak"
        z = zona(s["nilai_terakhir"], a)
        is_kering = z == "kering"

        masalah_list = [
            {
                "teks": m[0],
                "kelas": m[1],
                "waktu": m[2],
                "sejak": m[3],
                "sejak_iso": m[4],
                "kategori": m[4],
            }
            for m in masalah_raw
        ]
        perhatian_list = [
            {"teks": p[0], "kelas": p[1], "waktu": p[2], "sejak": p[3], "sejak_iso": p[4]}
            for p in perhatian_raw
        ]
        masalah_teks = ", ".join(m["teks"] for m in masalah_list)

        detail_alat.append(
            {
                "imei": imei,
                "name": s["name"],
                "pt": pt_n,
                "region": reg,
                "uplink": (s["uplink_mode"] or "").upper(),
                "status": status_lbl,
                "status_kelas": status_cls,
                "lama": lama,
                "update_terakhir_iso": terakhir_iso,
                "update_terakhir_label": label_lengkap(terakhir_iso) if terakhir_iso else "Belum ada data",
                "update_terakhir_ringkas": waktu_ringkas(terakhir_iso) if terakhir_iso else "Belum ada",
                "jam_tmat": jam_tmat,
                "jam_target": jam_target,
                "ketersediaan_pct": pct,
                "ketersediaan_label": pct_lbl,
                "ketersediaan_kelas": pct_cls,
                "tmat_cm": s["nilai_terakhir"],
                "zona": z,
                "zona_label": NAMA_ZONA[z],
                "blok_kering": is_kering,
                "tmat_rata_cm": round(tmat_avg_raw, 1) if tmat_avg_raw is not None else None,
                "hujan_total_mm": round(hujan_tot_raw, 1) if hujan_tot_raw is not None else None,
                "kelembapan_rata_pct": round(soil_avg_raw, 1) if soil_avg_raw is not None else None,
                "batt_soc": s["batt_soc"],
                "batt_label": lbl_b,
                "batt_kelas": cls_b,
                "rtt_ms": s["rtt_ms"],
                "sinyal_label": lbl_s,
                "sinyal_kelas": cls_s,
                "perlu_dicek": perlu,
                "masalah_teks": masalah_teks,
                "perhatian_teks": ", ".join(p["teks"] for p in perhatian_list),
                "masalah": masalah_list,
                "perhatian": perhatian_list,
            }
        )

        if perlu:
            if status_lbl == "Tidak ada data":
                g_kode = "tanpa-data"
                g_label = "Tanpa data"
                g_sejak_iso = ""
                g_durasi_jam: float | None = None
            elif status_lbl == "Tidak kirim":
                g_kode = "tidak-kirim"
                g_label = "Tidak kirim"
                g_sejak_iso = terakhir_iso or ""
                g_durasi_jam = (
                    round(max(0.0, (sekarang - parse_hour(g_sejak_iso)).total_seconds() / 3600.0), 1)
                    if g_sejak_iso
                    else None
                )
            elif status_lbl == "Terlambat":
                g_kode = "terlambat"
                g_label = "Terlambat"
                g_sejak_iso = terakhir_iso or ""
                g_durasi_jam = (
                    round(max(0.0, (sekarang - parse_hour(g_sejak_iso)).total_seconds() / 3600.0), 1)
                    if g_sejak_iso
                    else None
                )
            else:
                g_kode = "baterai-lemah"
                g_label = (
                    f"Baterai {num(s['batt_soc'], 0)}%"
                    if s["batt_soc"] is not None
                    else "Baterai lemah"
                )
                g_sejak_iso = next((m[4] for m in masalah_raw if m[4]), "") or (terakhir_iso or "")
                g_durasi_jam = (
                    round(max(0.0, (sekarang - parse_hour(g_sejak_iso)).total_seconds() / 3600.0), 1)
                    if g_sejak_iso
                    else None
                )
            uplink_label, uplink_kode = _label_uplink(s["uplink_mode"])
            alat_bermasalah.append(
                {
                    "imei": imei,
                    "name": s["name"],
                    "pt": pt_n,
                    "region": reg,
                    "uplink": (s["uplink_mode"] or "").upper(),
                    "uplink_label": uplink_label,
                    "uplink_kode": uplink_kode,
                    "status": status_lbl,
                    "gangguan_kode": g_kode,
                    "gangguan_label": g_label,
                    "baterai_ikut_lemah": bool(is_bat_lemah and g_kode != "baterai-lemah"),
                    "durasi_jam": g_durasi_jam,
                    "durasi_teks": _durasi_rinci(g_durasi_jam),
                    "sejak_iso": g_sejak_iso,
                    "update_terakhir_iso": terakhir_iso,
                    "kirim_terakhir_label": _waktu_ringkas_eyd(terakhir_iso),
                    "tmat_cm": s["nilai_terakhir"],
                    "blok_kering": is_kering,
                    "zona_label": NAMA_ZONA[z],
                    "batt_soc": s["batt_soc"],
                    "ketersediaan_pct": pct,
                    "masalah_teks": masalah_teks,
                }
            )

        if pct >= 90.0:
            g_baik += 1
        elif pct < 70.0:
            g_rendah += 1

        # Agregasi per PT
        kunci_pt = pt_n or "Tanpa PT"
        b = pt_buckets.get(kunci_pt)
        if b is None:
            b = {
                "pt": kunci_pt,
                "region": reg,
                "total": 0,
                "aktif": 0,
                "terlambat": 0,
                "tidak_kirim": 0,
                "tidak_ada_data": 0,
                "baterai_lemah": 0,
                "perlu_dicek": 0,
                "baterai_waspada": 0,
                "sinyal_lemah": 0,
                "blok_kering": 0,
                "tmat_sum": 0.0,
                "tmat_valid_count": 0,
                "hujan_sum": 0.0,
                "hujan_valid_count": 0,
                "kelembapan_sum": 0.0,
                "kelembapan_valid_count": 0,
                "jam_tmat_total": 0,
                "jam_target_total": 0,
                "update_terakhir_iso": None,
            }
            pt_buckets[kunci_pt] = b
        b["total"] += 1
        if status_lbl == "Aktif":
            b["aktif"] += 1
        elif status_lbl == "Terlambat":
            b["terlambat"] += 1
        elif status_lbl == "Tidak kirim":
            b["tidak_kirim"] += 1
        else:
            b["tidak_ada_data"] += 1
        if is_bat_lemah:
            b["baterai_lemah"] += 1
        if perlu:
            b["perlu_dicek"] += 1
        if is_bat_waspada:
            b["baterai_waspada"] += 1
        if is_sinyal_lemah:
            b["sinyal_lemah"] += 1
        if is_kering:
            b["blok_kering"] += 1
        if tmat_avg_raw is not None:
            b["tmat_sum"] += tmat_avg_raw
            b["tmat_valid_count"] += 1
        if hujan_tot_raw is not None:
            b["hujan_sum"] += hujan_tot_raw
            b["hujan_valid_count"] += 1
        if soil_avg_raw is not None:
            b["kelembapan_sum"] += soil_avg_raw
            b["kelembapan_valid_count"] += 1
        b["jam_tmat_total"] += jam_tmat
        b["jam_target_total"] += jam_target
        if terakhir_iso and (
            b["update_terakhir_iso"] is None or terakhir_iso > b["update_terakhir_iso"]
        ):
            b["update_terakhir_iso"] = terakhir_iso

    ringkasan_pt: list[dict[str, Any]] = []
    for kunci_pt in sorted(pt_buckets, key=lambda k: (pt_buckets[k]["region"], k)):
        b = pt_buckets[kunci_pt]
        pct_pt = (
            round((b["jam_tmat_total"] / b["jam_target_total"]) * 100.0, 1)
            if b["jam_target_total"] > 0
            else 0.0
        )
        lbl_pt, cls_pt = kelas_ketersediaan(pct_pt)
        last_pt = b["update_terakhir_iso"]
        teks_msl = _ringkas_hitungan(
            [
                (b["tidak_kirim"], "tidak kirim"),
                (b["terlambat"], "terlambat"),
                (b["tidak_ada_data"], "tanpa data"),
                (b["baterai_lemah"], "baterai lemah"),
            ]
        )
        teks_prh = _ringkas_hitungan(
            [
                (b["baterai_waspada"], "baterai waspada"),
                (b["sinyal_lemah"], "sinyal lemah"),
            ]
        )
        ringkasan_pt.append(
            {
                **b,
                "tmat_rata_cm": (
                    round(b["tmat_sum"] / b["tmat_valid_count"], 1)
                    if b["tmat_valid_count"] > 0
                    else None
                ),
                "tmat_sum": round(b["tmat_sum"], 4),
                "hujan_rata_mm": (
                    round(b["hujan_sum"] / b["hujan_valid_count"], 1)
                    if b["hujan_valid_count"] > 0
                    else None
                ),
                "hujan_sum": round(b["hujan_sum"], 4),
                "kelembapan_rata_pct": (
                    round(b["kelembapan_sum"] / b["kelembapan_valid_count"], 1)
                    if b["kelembapan_valid_count"] > 0
                    else None
                ),
                "kelembapan_sum": round(b["kelembapan_sum"], 4),
                "ketersediaan_pct": pct_pt,
                "ketersediaan_label": lbl_pt,
                "ketersediaan_kelas": cls_pt,
                "update_terakhir_label": label_lengkap(last_pt) if last_pt else "Belum ada data",
                "update_terakhir_ringkas": waktu_ringkas(last_pt) if last_pt else "Belum ada",
                "last_update_tanggal": _tanggal_dmy_wib(last_pt, sampai_s),
                "ringkasan_bermasalah_rincian": teks_msl,
                "ringkasan_masalah": teks_msl or "Semua alat normal",
                "ringkasan_perhatian": teks_prh,
            }
        )

    alat_bermasalah.sort(
        key=lambda x: (
            0 if x["gangguan_kode"] == "tanpa-data" else 1,
            -(x["durasi_jam"] if x["durasi_jam"] is not None else -1.0),
            _URUT_GANGGUAN.get(x["gangguan_kode"], 9),
            (x["pt"] or "").lower(),
            (x["name"] or "").lower(),
        )
    )

    strip_meta, strip_ranges_ms, strip_dari_iso, _strip_mode = _bangun_slot_strip(
        dari_iso, sampai_iso, dari_s, sampai_s, hari, dari, sampai
    )
    if alat_bermasalah and strip_ranges_ms:
        bermasalah_imeis = {str(x["imei"]) for x in alat_bermasalah}
        slot_counts: dict[str, list[int]] = {
            im: [0] * len(strip_ranges_ms) for im in bermasalah_imeis
        }
        strip_rows = conn.execute(
            """SELECT DISTINCT imei, hour_iso
               FROM reading
               WHERE tmat_cm IS NOT NULL AND hour_iso >= ? AND hour_iso < ?""",
            (strip_dari_iso, sampai_iso),
        ).fetchall()
        for sr in strip_rows:
            im = str(sr["imei"])
            if im not in slot_counts:
                continue
            try:
                ts_ms = int(parse_hour(str(sr["hour_iso"])).timestamp() * 1000)
            except (ValueError, TypeError):
                continue
            for idx, (s_ms, e_ms, _tgt) in enumerate(strip_ranges_ms):
                if s_ms <= ts_ms < e_ms:
                    slot_counts[im][idx] += 1
                    break
        for x in alat_bermasalah:
            cnts = slot_counts.get(str(x["imei"])) or [0] * len(strip_ranges_ms)
            sel_strip = []
            for idx, (_s_ms, _e_ms, tgt) in enumerate(strip_ranges_ms):
                j = min(tgt, cnts[idx])
                if j <= 0:
                    st_kode = "off"
                elif (j / tgt) >= 0.9:
                    st_kode = "ok"
                else:
                    st_kode = "partial"
                sel_strip.append({"s": st_kode, "j": j, "t": tgt})
            x["strip"] = sel_strip
    else:
        for x in alat_bermasalah:
            x["strip"] = [{"s": "off", "j": 0, "t": tgt} for _s, _e, tgt in strip_ranges_ms]

    ringkasan_global = hitung_ringkasan_global_pt(ringkasan_pt, fallback_sampai=sampai_s)
    ringkasan_global["alat_baik_count"] = g_baik
    ringkasan_global["alat_rendah_count"] = g_rendah
    last_update_tanggal = ringkasan_global["last_update_tanggal"]
    last_update_eyd = ringkasan_global["last_update_eyd"]

    return {
        "generated_at": _iso_utc(sekarang),
        "generated_label": label_waktu(sekarang),
        "dari": dari_s,
        "sampai": sampai_s,
        "dari_iso": dari_iso,
        "sampai_iso": sampai_iso,
        "hari": hari,
        "rentang_label": rentang_label,
        "periode_label": periode_label,
        "batas_kering_label": batas_kering_label,
        "last_update_tanggal": last_update_tanggal,
        "last_update_eyd": last_update_eyd,
        "catatan_ambang": _catatan_ambang(a),
        "jam_target": jam_target,
        "aturan": a.ke_dict(),
        "kesegaran": status_kesegaran_arsip(conn, sekarang, baca_batas_basi()),
        "area_list": _daftar_area(stasiun),
        "pt_list": sorted({str(s["pt"]) for s in stasiun if s["pt"]}),
        "ringkasan_global": ringkasan_global,
        "ringkasan_pt": ringkasan_pt,
        "strip_meta": strip_meta,
        "alat_bermasalah": alat_bermasalah,
        "detail_alat": detail_alat,
    }


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 8:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 1e-9 or syy <= 1e-9:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def _rank(vals: list[float]) -> list[float]:
    """Hitung peringkat dengan rata-rata untuk nilai seri (tie)."""
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    """Korelasi peringkat Spearman (tahan outlier), minimum 8 pasangan."""
    if len(xs) < 8 or len(xs) != len(ys):
        return None
    return _pearson(_rank(xs), _rank(ys))


def korelasi_terbaik(
    series_x: dict[int, float],
    series_y: dict[int, float],
    min_lag: int = 0,
    max_lag: int = 12,
    pilih_abs: bool = False,
    metode: str = "spearman",
) -> tuple[float | None, int | None, int]:
    """Cari korelasi terbaik antara series_x[h] dan series_y[h + lag].

    Default memakai Spearman bertanda positif (pilih_abs=False) agar korelasi
    negatif tidak pernah dianggap selaras.
    Mengembalikan (r_terbaik, lag_jam, jumlah_pasangan).
    """
    best_r: float | None = None
    best_lag: int | None = None
    best_n = 0
    best_score = -2.0
    corr_fn = _spearman if metode == "spearman" else _pearson

    for lag in range(min_lag, max_lag + 1):
        xs: list[float] = []
        ys: list[float] = []
        for h, vx in series_x.items():
            vy = series_y.get(h + lag)
            if vy is None:
                continue
            xs.append(vx)
            ys.append(vy)
        r = corr_fn(xs, ys)
        if r is None:
            continue
        score = abs(r) if pilih_abs else r
        if best_r is None or score > best_score:
            best_r = round(r, 2)
            best_lag = lag
            best_n = len(xs)
            best_score = score
    return best_r, best_lag, best_n


def bersihkan_seri_sensor(
    rows: list[dict[str, Any]],
    aa: AturanAnalisis | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Saring outlier fisik, V-spike 1 jam TMAT, glitch kelembapan 0%, dan hujan negatif."""
    cfg = aa if aa is not None else muat_aturan_analisis()
    clean_rows: list[dict[str, Any]] = []
    outliers: list[dict[str, Any]] = []
    c_tmat_fisik = 0
    c_tmat_spike = 0
    c_soil_glitch = 0
    c_soil_fisik = 0
    c_rain_fisik = 0

    for r in rows:
        t_raw = r.get("tmat_cm")
        r_raw = r.get("rain_mm")
        s_raw = r.get("soil_pct")

        t_clean = float(t_raw) if t_raw is not None else None
        r_clean = float(r_raw) if r_raw is not None else None
        s_clean = float(s_raw) if s_raw is not None else None

        if t_clean is not None and (t_clean < cfg.tmat_min_cm or t_clean > cfg.tmat_maks_cm):
            outliers.append(
                {
                    "ts_ms": r["ts_ms"],
                    "hour_iso": r["hour_iso"],
                    "jenis": "tmat_fisik",
                    "nilai_mentah": round(t_clean, 1),
                    "label": f"TMAT outlier {num(t_clean)} cm",
                }
            )
            t_clean = None
            c_tmat_fisik += 1

        if r_clean is not None and r_clean < 0.0:
            r_clean = None
            c_rain_fisik += 1

        if s_clean is not None and (s_clean < 0.0 or s_clean > 100.0):
            outliers.append(
                {
                    "ts_ms": r["ts_ms"],
                    "hour_iso": r["hour_iso"],
                    "jenis": "soil_fisik",
                    "nilai_mentah": round(s_clean, 1),
                    "label": f"Kelembapan outlier {num(s_clean)}%",
                }
            )
            s_clean = None
            c_soil_fisik += 1

        cr = dict(r)
        cr["tmat_clean"] = t_clean
        cr["rain_clean"] = r_clean
        cr["soil_clean"] = s_clean
        cr["tmat_adj"] = t_clean
        clean_rows.append(cr)

    # Deteksi V-spike 1 jam pada TMAT valid yang tersisa (tanpa chaining bersebelahan)
    tmat_pts = [
        (i, clean_rows[i]["ts_ms"], float(clean_rows[i]["tmat_clean"]))
        for i in range(len(clean_rows))
        if clean_rows[i]["tmat_clean"] is not None
    ]
    last_spike_pos = -2
    for pos in range(1, len(tmat_pts) - 1):
        if pos - last_spike_pos <= 1:
            continue
        i_prev, ts_prev, v_prev = tmat_pts[pos - 1]
        i_cur, ts_cur, v_cur = tmat_pts[pos]
        i_next, ts_next, v_next = tmat_pts[pos + 1]
        _ = (i_prev, i_next)
        dt_l = (ts_cur - ts_prev) / 3600000.0
        dt_r = (ts_next - ts_cur) / 3600000.0
        if dt_l <= 1.5 and dt_r <= 1.5:
            d1 = v_cur - v_prev
            d2 = v_next - v_cur
            if abs(d1) >= cfg.tmat_spike_cm and d1 * d2 < 0 and abs(d2) >= 0.5 * abs(d1):
                clean_rows[i_cur]["tmat_clean"] = None
                clean_rows[i_cur]["tmat_adj"] = None
                outliers.append(
                    {
                        "ts_ms": ts_cur,
                        "hour_iso": clean_rows[i_cur]["hour_iso"],
                        "jenis": "tmat_spike",
                        "nilai_mentah": round(v_cur, 1),
                        "label": f"Lonjakan sesaat TMAT {num(v_cur)} cm",
                    }
                )
                c_tmat_spike += 1
                last_spike_pos = pos

    # Deteksi glitch drop kelembapan tanah (<= soil_drop_batas_pct bila median > 30%)
    soil_valid = [
        float(cr["soil_clean"]) for cr in clean_rows if cr["soil_clean"] is not None
    ]
    if soil_valid and statistics.median(soil_valid) > 30.0:
        for cr in clean_rows:
            sv = cr["soil_clean"]
            if sv is not None and sv <= cfg.soil_drop_batas_pct:
                outliers.append(
                    {
                        "ts_ms": cr["ts_ms"],
                        "hour_iso": cr["hour_iso"],
                        "jenis": "soil_glitch",
                        "nilai_mentah": round(float(sv), 1),
                        "label": f"Drop kelembapan {num(float(sv))}%",
                    }
                )
                cr["soil_clean"] = None
                c_soil_glitch += 1

    outliers.sort(key=lambda o: (o["ts_ms"], o["jenis"]))
    counts = {
        "tmat_fisik": c_tmat_fisik,
        "tmat_spike": c_tmat_spike,
        "soil_glitch": c_soil_glitch,
        "soil_fisik": c_soil_fisik,
        "rain_fisik": c_rain_fisik,
        "total": c_tmat_fisik + c_tmat_spike + c_soil_glitch + c_soil_fisik + c_rain_fisik,
    }
    return clean_rows, outliers, counts


def hitung_profil_diurnal(
    clean_rows: list[dict[str, Any]],
    aa: AturanAnalisis | None = None,
) -> dict[str, Any]:
    """Deteksi osilasi diurnal/termal TMAT per jam WIB dan isi kolom tmat_adj bila kuat."""
    cfg = aa if aa is not None else muat_aturan_analisis()
    hasil: dict[str, Any] = {
        "amplitudo_cm": None,
        "r_suhu": None,
        "r2": None,
        "koreksi_aktif": False,
        "peringatan": False,
        "profil_jam": {},
    }

    pts: list[tuple[int, int, float, float | None, int]] = []
    for i, cr in enumerate(clean_rows):
        tv = cr.get("tmat_clean")
        if tv is None:
            continue
        ts_ms = int(cr["ts_ms"])
        jam_wib = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(WIB).hour
        temp_raw = cr.get("batt_temp")
        temp_v = float(temp_raw) if temp_raw is not None else None
        pts.append((i, ts_ms, float(tv), temp_v, jam_wib))

    if len(pts) < 72:
        for cr in clean_rows:
            cr["tmat_adj"] = cr.get("tmat_clean")
        return hasil

    half_ms = 12 * 3600000
    resids: list[tuple[int, float, float | None, int]] = []
    by_hour: dict[int, list[float]] = {}
    left = 0
    right = 0
    n_pts = len(pts)

    for idx_p, (row_i, ts_cur, v_cur, temp_v, jam_wib) in enumerate(pts):
        while left < n_pts and pts[left][1] < ts_cur - half_ms:
            left += 1
        while right < n_pts and pts[right][1] <= ts_cur + half_ms:
            right += 1
        if (right - left) < 12:
            continue
        win_vals = [pts[k][2] for k in range(left, right)]
        resid = v_cur - statistics.median(win_vals)
        resids.append((row_i, resid, temp_v, jam_wib))
        by_hour.setdefault(jam_wib, []).append(resid)
        _ = idx_p

    if len(by_hour) < 18 or not resids:
        for cr in clean_rows:
            cr["tmat_adj"] = cr.get("tmat_clean")
        return hasil

    raw_prof = {h: statistics.median(vs) for h, vs in by_hour.items()}
    center = statistics.median(raw_prof.values())
    profil = {h: round(v - center, 2) for h, v in sorted(raw_prof.items())}
    amp = round(max(profil.values()) - min(profil.values()), 1)

    all_res = [r[1] for r in resids]
    mean_res = sum(all_res) / len(all_res)
    ss_tot = sum((x - mean_res) ** 2 for x in all_res)
    ss_res = sum((x - profil.get(h, 0.0)) ** 2 for _, x, _, h in resids)
    r2: float | None = None
    if ss_tot > 1e-9:
        r2 = round(max(0.0, min(1.0, 1.0 - (ss_res / ss_tot))), 2)

    temp_pairs = [(t, res) for _, res, t, _ in resids if t is not None]
    r_suhu: float | None = None
    if len(temp_pairs) >= 48:
        rs = _pearson([p[0] for p in temp_pairs], [p[1] for p in temp_pairs])
        if rs is not None:
            r_suhu = round(rs, 2)

    koreksi_aktif = (amp >= cfg.diurnal_amp_kuat_cm) and (
        (r_suhu is not None and abs(r_suhu) >= 0.45)
        or (r2 is not None and r2 >= 0.35)
    )
    peringatan = (
        amp >= cfg.diurnal_amp_kuat_cm
        and r_suhu is not None
        and abs(r_suhu) >= cfg.diurnal_r_suhu_kuat
    ) or (amp >= 6.0 and r2 is not None and r2 >= 0.45)

    for cr in clean_rows:
        tv = cr.get("tmat_clean")
        if tv is None:
            cr["tmat_adj"] = None
        elif koreksi_aktif:
            jam_wib = datetime.fromtimestamp(cr["ts_ms"] / 1000.0, tz=timezone.utc).astimezone(WIB).hour
            cr["tmat_adj"] = round(float(tv) - profil.get(jam_wib, 0.0), 1)
        else:
            cr["tmat_adj"] = float(tv)

    hasil.update(
        {
            "amplitudo_cm": amp,
            "r_suhu": r_suhu,
            "r2": r2,
            "koreksi_aktif": bool(koreksi_aktif),
            "peringatan": bool(peringatan),
            "profil_jam": {str(h): v for h, v in profil.items()},
        }
    )
    return hasil


def _koordinat_valid(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if abs(lat) < 0.001 and abs(lon) < 0.001:
        return False
    return -11.0 <= lat <= 6.0 and 95.0 <= lon <= 141.0


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_bumi = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_bumi * math.asin(min(1.0, math.sqrt(a)))


def _ringkas_peer_meta(rows: list[dict[str, Any]]) -> dict[str, Any]:
    lats: list[float] = []
    lons: list[float] = []
    rain_vals: list[float] = []
    for r in rows:
        lat = r.get("lat")
        lon = r.get("lon")
        if _koordinat_valid(lat, lon):
            lats.append(float(lat))
            lons.append(float(lon))
        rv = r.get("rain_mm")
        if rv is not None and float(rv) >= 0.0:
            rain_vals.append(float(rv))
    return {
        "lat": statistics.median(lats) if lats else None,
        "lon": statistics.median(lons) if lons else None,
        "total_hujan": round(sum(rain_vals), 1) if rain_vals else 0.0,
        "jam_rain": len(rain_vals),
    }


def _pack_peer_info(sumber: str, tingkat: str, rains: list[float]) -> dict[str, Any]:
    if not rains:
        return {
            "sumber": "Tanpa pembanding",
            "tingkat": "none",
            "jumlah": 0,
            "median_hujan_mm": None,
            "maks_hujan_mm": None,
            "jumlah_lebat": 0,
            "jumlah_hujan_3": 0,
            "rains": [],
        }
    return {
        "sumber": sumber,
        "tingkat": tingkat,
        "jumlah": len(rains),
        "median_hujan_mm": round(statistics.median(rains), 1),
        "maks_hujan_mm": round(max(rains), 1),
        "jumlah_lebat": sum(1 for v in rains if v >= 10.0),
        "jumlah_hujan_3": sum(1 for v in rains if v >= 3.0),
        "rains": [round(v, 1) for v in rains],
    }


def pilih_tetangga_hujan(
    target_imei: str,
    target_pt: str,
    target_estate: str,
    peer_map: dict[str, dict[str, Any]],
    aa: AturanAnalisis | None = None,
) -> dict[str, Any]:
    """Pilih pembanding hujan bertingkat: GPS <= radius, lalu satu estate, lalu satu PT."""
    cfg = aa if aa is not None else muat_aturan_analisis()
    target = peer_map.get(target_imei) or {}
    t_lat = target.get("lat")
    t_lon = target.get("lon")
    kandidat = [
        (im, info)
        for im, info in peer_map.items()
        if im != target_imei and int(info.get("jam_rain") or 0) > 0
    ]

    # 1. Tetangga radius GPS Haversine
    if _koordinat_valid(t_lat, t_lon):
        gps_rains: list[float] = []
        for _, info in kandidat:
            p_lat = info.get("lat")
            p_lon = info.get("lon")
            if _koordinat_valid(p_lat, p_lon):
                jarak = _haversine_km(float(t_lat), float(t_lon), float(p_lat), float(p_lon))
                if jarak <= cfg.peer_radius_km:
                    gps_rains.append(float(info["total_hujan"]))
        if gps_rains:
            rad_lbl = num(cfg.peer_radius_km, 0)
            return _pack_peer_info(f"GPS <= {rad_lbl} km", "gps", gps_rains)

    # 2. Fallback: satu estate dalam PT yang sama
    if target_pt and target_estate:
        est_rains = [
            float(info["total_hujan"])
            for _, info in kandidat
            if info.get("pt") == target_pt and info.get("estate") == target_estate
        ]
        if est_rains:
            return _pack_peer_info(f"Estate {target_estate}", "estate", est_rains)

    # 3. Fallback: satu PT
    if target_pt:
        pt_rains = [
            float(info["total_hujan"])
            for _, info in kandidat
            if info.get("pt") == target_pt
        ]
        if pt_rains:
            return _pack_peer_info(f"PT {target_pt}", "pt", pt_rains)

    return _pack_peer_info("Tanpa pembanding", "none", [])


def _val_rain(row: dict[str, Any]) -> float | None:
    v = row["rain_clean"] if "rain_clean" in row else row.get("rain_mm")
    return float(v) if v is not None else None


def _val_tmat(row: dict[str, Any]) -> float | None:
    v = row["tmat_clean"] if "tmat_clean" in row else row.get("tmat_cm")
    return float(v) if v is not None else None


def _val_tmat_adj(row: dict[str, Any]) -> float | None:
    if "tmat_adj" in row:
        v = row["tmat_adj"]
    elif "tmat_clean" in row:
        v = row["tmat_clean"]
    else:
        v = row.get("tmat_cm")
    return float(v) if v is not None else None


def _val_soil(row: dict[str, Any]) -> float | None:
    v = row["soil_clean"] if "soil_clean" in row else row.get("soil_pct")
    return float(v) if v is not None else None


def deteksi_kejadian_hujan(
    rows: list[dict[str, Any]],
    aa: AturanAnalisis | None = None,
) -> list[dict[str, Any]]:
    """Kelompokkan episode hujan dan ukur respons aktual serta bersih (terkoreksi diurnal)."""
    if not rows:
        return []
    cfg = aa if aa is not None else muat_aturan_analisis()
    jam_hujan = [
        i
        for i, r in enumerate(rows)
        if (rv := _val_rain(r)) is not None and rv >= cfg.hujan_jam_min_mm
    ]
    if not jam_hujan:
        return []

    gap_ms = cfg.hujan_jeda_maks_jam * 3600000.0
    kelompok: list[list[int]] = []
    cur: list[int] = [jam_hujan[0]]
    for idx in jam_hujan[1:]:
        prev_ts = rows[cur[-1]]["ts_ms"]
        now_ts = rows[idx]["ts_ms"]
        if (now_ts - prev_ts) < gap_ms:
            cur.append(idx)
        else:
            kelompok.append(cur)
            cur = [idx]
    kelompok.append(cur)

    episode_valid: list[list[int]] = []
    for g in kelompok:
        total = sum(float(_val_rain(rows[i]) or 0.0) for i in g)
        if total >= cfg.hujan_episode_min_mm:
            episode_valid.append(g)

    hasil: list[dict[str, Any]] = []
    win_ms = int(cfg.jendela_respons_jam * 3600000.0)

    for pos, g in enumerate(episode_valid):
        idx_mulai = g[0]
        idx_selesai = g[-1]
        ts_mulai = int(rows[idx_mulai]["ts_ms"])
        ts_selesai = int(rows[idx_selesai]["ts_ms"])
        total_hujan = round(sum(float(_val_rain(rows[i]) or 0.0) for i in g), 1)
        idx_puncak = max(g, key=lambda i: float(_val_rain(rows[i]) or 0.0))
        ts_puncak_hujan = int(rows[idx_puncak]["ts_ms"])
        puncak_hujan = round(float(_val_rain(rows[idx_puncak]) or 0.0), 1)
        durasi_jam = max(1, int(round((ts_selesai - ts_mulai) / 3600000.0)) + 1)

        # Baseline: median 1..3 jam (<= 3,5 jam) sebelum episode mulai (fallback: titik awal episode)
        pre_tmat: list[float] = []
        pre_tmat_adj: list[float] = []
        pre_soil: list[float] = []
        for j in range(idx_mulai - 1, -1, -1):
            dt_h = (ts_mulai - rows[j]["ts_ms"]) / 3600000.0
            if dt_h > 3.5:
                break
            tv = _val_tmat(rows[j])
            ta = _val_tmat_adj(rows[j])
            sv = _val_soil(rows[j])
            if tv is not None:
                pre_tmat.append(tv)
            if ta is not None:
                pre_tmat_adj.append(ta)
            if sv is not None:
                pre_soil.append(sv)

        base_tmat = statistics.median(pre_tmat) if pre_tmat else _val_tmat(rows[idx_mulai])
        base_tmat_adj = (
            statistics.median(pre_tmat_adj) if pre_tmat_adj else _val_tmat_adj(rows[idx_mulai])
        )
        base_soil = statistics.median(pre_soil) if pre_soil else _val_soil(rows[idx_mulai])

        # Jendela respons: ts_mulai sampai ts_selesai + jendela_respons_jam, eksklusif sebelum episode berikutnya
        batas_ts = ts_selesai + win_ms
        if pos + 1 < len(episode_valid):
            next_mulai_ts = int(rows[episode_valid[pos + 1][0]]["ts_ms"])
            if next_mulai_ts > ts_mulai:
                batas_ts = min(batas_ts, next_mulai_ts - 1)

        jendela = [
            rows[j]
            for j in range(idx_mulai, len(rows))
            if ts_mulai <= rows[j]["ts_ms"] <= batas_ts
        ]
        tmat_kand = [(r, v) for r in jendela if (v := _val_tmat(r)) is not None]
        tmat_adj_kand = [(r, v) for r in jendela if (v := _val_tmat_adj(r)) is not None]
        soil_kand = [(r, v) for r in jendela if (v := _val_soil(r)) is not None]

        puncak_tmat: float | None = None
        delta_tmat: float | None = None
        if tmat_kand:
            _best_r, best_v = max(tmat_kand, key=lambda pair: pair[1])
            puncak_tmat = round(best_v, 1)
            if base_tmat is not None:
                delta_tmat = round(puncak_tmat - base_tmat, 1)

        delta_tmat_bersih: float | None = None
        lag_tmat: int | None = None
        if tmat_adj_kand:
            best_ar, best_av = max(tmat_adj_kand, key=lambda pair: pair[1])
            if base_tmat_adj is not None:
                delta_tmat_bersih = round(best_av - base_tmat_adj, 1)
            if delta_tmat_bersih is not None and delta_tmat_bersih >= 0.5:
                lag_tmat = max(0, int(round((best_ar["ts_ms"] - ts_puncak_hujan) / 3600000.0)))

        puncak_soil: float | None = None
        delta_soil: float | None = None
        lag_soil: int | None = None
        if soil_kand:
            best_sr, best_sv = max(soil_kand, key=lambda pair: pair[1])
            puncak_soil = round(best_sv, 1)
            if base_soil is not None:
                delta_soil = round(puncak_soil - base_soil, 1)
            if delta_soil is not None and delta_soil >= 0.5:
                lag_soil = max(0, int(round((best_sr["ts_ms"] - ts_puncak_hujan) / 3600000.0)))

        rasio_per_10mm: float | None = None
        if delta_tmat_bersih is not None and total_hujan >= cfg.hujan_episode_min_mm:
            rasio_per_10mm = round((delta_tmat_bersih / total_hujan) * 10.0, 1)

        soil_jenuh_awal = base_soil is not None and base_soil >= cfg.soil_jenuh_pct
        tmat_naik = delta_tmat_bersih is not None and delta_tmat_bersih >= cfg.tmat_naik_min_cm
        soil_naik = (
            delta_soil is not None and delta_soil >= cfg.soil_naik_min_pct
        ) or soil_jenuh_awal

        if delta_tmat_bersih is None:
            label_ep, kelas_ep = "Data TMAT kosong", "resp-muted"
        elif tmat_naik and soil_naik:
            label_ep, kelas_ep = "Respons jelas", "s-aktif"
        elif tmat_naik or (delta_soil is not None and delta_soil >= cfg.soil_naik_min_pct):
            label_ep, kelas_ep = "Respons sebagian", "s-lambat"
        elif total_hujan >= cfg.hujan_bermakna_mm:
            label_ep, kelas_ep = "Tidak merespons", "s-tidak"
        else:
            label_ep, kelas_ep = "Hujan ringan", "tag-info"

        hasil.append(
            {
                "mulai_iso": rows[idx_mulai]["hour_iso"],
                "selesai_iso": rows[idx_selesai]["hour_iso"],
                "mulai_ts_ms": ts_mulai,
                "selesai_ts_ms": ts_selesai + 3600000,
                "mulai_label": waktu_ringkas(rows[idx_mulai]["hour_iso"]),
                "selesai_label": waktu_ringkas(rows[idx_selesai]["hour_iso"]),
                "puncak_hujan_iso": rows[idx_puncak]["hour_iso"],
                "durasi_jam": durasi_jam,
                "total_hujan_mm": total_hujan,
                "puncak_hujan_mm": puncak_hujan,
                "tmat_awal_cm": round(base_tmat, 1) if base_tmat is not None else None,
                "tmat_puncak_cm": puncak_tmat,
                "delta_tmat_cm": delta_tmat,
                "delta_tmat_bersih_cm": delta_tmat_bersih,
                "rasio_tmat_per_10mm": rasio_per_10mm,
                "lag_tmat_jam": lag_tmat,
                "soil_awal_pct": round(base_soil, 1) if base_soil is not None else None,
                "soil_puncak_pct": puncak_soil,
                "delta_soil_pct": delta_soil,
                "lag_soil_jam": lag_soil,
                "soil_jenuh_awal": soil_jenuh_awal,
                "status": label_ep,
                "status_kelas": kelas_ep,
            }
        )
    return hasil


def _lonjakan_tmat_3jam(rows: list[dict[str, Any]], use_adj: bool = True) -> float:
    getter = _val_tmat_adj if use_adj else _val_tmat
    valid = [(r["ts_ms"], v) for r in rows if (v := getter(r)) is not None]
    maks_lonjak = 0.0
    for i in range(1, len(valid)):
        ts_now, v_now = valid[i]
        for j in range(i - 1, -1, -1):
            dt_h = (ts_now - valid[j][0]) / 3600000.0
            if dt_h > 3.5:
                break
            lonjak = v_now - valid[j][1]
            if lonjak > maks_lonjak:
                maks_lonjak = lonjak
    return round(maks_lonjak, 1)


def _kelas_sensor(status: str) -> str:
    if status == "Normal":
        return "s-aktif"
    if status == "Perhatian":
        return "s-lambat"
    if status == "Bermasalah":
        return "s-tidak"
    return "resp-muted"


def _serial_rows_clean(clean_rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [r["ts_ms"], r["tmat_clean"], r["rain_clean"], r["soil_clean"]]
        for r in clean_rows
    ]


def _serial_rows_adj(clean_rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [r["ts_ms"], r["tmat_adj"]]
        for r in clean_rows
        if r.get("tmat_adj") is not None
    ]


def analisis_satu_alat(
    station: Any,
    rows: list[dict[str, Any]],
    peer_info: dict[str, Any] | list[float],
    aturan: AturanAmbang,
    *,
    jam_target: int | None = None,
    aturan_analisis: AturanAnalisis | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Analisis dua dimensi: kesehatan 3 sensor dan respons hidrologi lahan terhadap hujan."""
    cfg = aturan_analisis if aturan_analisis is not None else muat_aturan_analisis()
    imei = str(station["imei"])
    pt_n = str(station["pt"] or "")
    reg = str(station["region"] or "")

    # Kompatibilitas bila pemanggil lama mengirim list[float] hujan tetangga
    if isinstance(peer_info, list):
        peer = _pack_peer_info(f"PT {pt_n}" if pt_n else "Tetangga", "pt", peer_info)
    else:
        peer = peer_info

    clean_rows, outliers, outlier_counts = bersihkan_seri_sensor(rows, cfg)
    diurnal = hitung_profil_diurnal(clean_rows, cfg)
    kejadian = deteksi_kejadian_hujan(clean_rows, cfg)

    tmat_raw_vals = [float(r["tmat_cm"]) for r in rows if r.get("tmat_cm") is not None]
    soil_raw_vals = [float(r["soil_pct"]) for r in rows if r.get("soil_pct") is not None]
    rain_vals = [float(r["rain_clean"]) for r in clean_rows if r["rain_clean"] is not None]
    tmat_vals = [float(r["tmat_clean"]) for r in clean_rows if r["tmat_clean"] is not None]
    tmat_adj_vals = [float(r["tmat_adj"]) for r in clean_rows if r["tmat_adj"] is not None]
    soil_vals = [float(r["soil_clean"]) for r in clean_rows if r["soil_clean"] is not None]

    jam_valid = len(clean_rows)
    jam_rain = len(rain_vals)
    jam_tmat_raw = len(tmat_raw_vals)
    jam_tmat = len(tmat_vals)
    jam_soil_raw = len(soil_raw_vals)
    jam_soil = len(soil_vals)
    total_hujan = round(sum(rain_vals), 1) if rain_vals else 0.0

    min_jam_tmat = (
        min(cfg.jam_tmat_min, max(6, int(round(jam_target * 0.5))))
        if jam_target
        else 6
    )
    cakupan_tmat_pct = (
        round(min(100.0, (jam_tmat / jam_target) * 100.0), 1)
        if jam_target and jam_target > 0
        else (100.0 if jam_tmat > 0 else 0.0)
    )

    # Seri per jam bulat untuk korelasi Spearman lintas jeda (selalu bertanda positif)
    rain_map: dict[int, float] = {}
    tmat_adj_map: dict[int, float] = {}
    soil_map: dict[int, float] = {}
    for r in clean_rows:
        h_idx = int(r["ts_ms"] // 3600000)
        if r["rain_clean"] is not None:
            rain_map[h_idx] = float(r["rain_clean"])
        if r["tmat_adj"] is not None:
            tmat_adj_map[h_idx] = float(r["tmat_adj"])
        if r["soil_clean"] is not None:
            soil_map[h_idx] = float(r["soil_clean"])

    dtmat_map = {
        h: tmat_adj_map[h] - tmat_adj_map[h - 1]
        for h in tmat_adj_map
        if (h - 1) in tmat_adj_map
    }
    dsoil_map = {
        h: soil_map[h] - soil_map[h - 1]
        for h in soil_map
        if (h - 1) in soil_map
    }

    r_hujan_tmat, lag_r_tmat, _ = korelasi_terbaik(rain_map, dtmat_map, 0, 12, False, "spearman")
    r_hujan_soil, lag_r_soil, _ = korelasi_terbaik(rain_map, dsoil_map, 0, 12, False, "spearman")
    r_tmat_soil, lag_tmat_soil, _ = korelasi_terbaik(tmat_adj_map, soil_map, -6, 6, False, "spearman")

    ep_bermakna = [
        e for e in kejadian
        if e["total_hujan_mm"] >= cfg.hujan_bermakna_mm and e["delta_tmat_bersih_cm"] is not None
    ]
    if not ep_bermakna:
        ep_bermakna = [e for e in kejadian if e["delta_tmat_bersih_cm"] is not None]

    deltas_t_aktual = [e["delta_tmat_cm"] for e in kejadian if e["delta_tmat_cm"] is not None]
    deltas_t_bersih = [
        e["delta_tmat_bersih_cm"] for e in ep_bermakna if e["delta_tmat_bersih_cm"] is not None
    ]
    lags_t = [e["lag_tmat_jam"] for e in kejadian if e["lag_tmat_jam"] is not None]
    deltas_s = [e["delta_soil_pct"] for e in kejadian if e["delta_soil_pct"] is not None]
    ratios_ep = [
        e["rasio_tmat_per_10mm"]
        for e in ep_bermakna
        if e["rasio_tmat_per_10mm"] is not None
    ]
    total_per_ep = [e["total_hujan_mm"] for e in kejadian]

    median_delta_tmat = round(statistics.median(deltas_t_aktual), 1) if deltas_t_aktual else None
    maks_delta_tmat = round(max(deltas_t_aktual), 1) if deltas_t_aktual else None
    median_delta_tmat_bersih = (
        round(statistics.median(deltas_t_bersih), 1) if deltas_t_bersih else None
    )
    maks_delta_tmat_bersih = (
        round(max(deltas_t_bersih), 1) if deltas_t_bersih else None
    )
    median_lag_tmat = round(statistics.median(lags_t), 1) if lags_t else None
    median_delta_soil = round(statistics.median(deltas_s), 1) if deltas_s else None
    maks_delta_soil = round(max(deltas_s), 1) if deltas_s else None
    rasio_tmat_per_10mm = round(statistics.median(ratios_ep), 1) if ratios_ep else None
    proporsi_respons_pct = (
        round(
            (sum(1 for d in deltas_t_bersih if d >= cfg.tmat_naik_min_cm) / len(deltas_t_bersih))
            * 100.0,
            1,
        )
        if deltas_t_bersih
        else None
    )
    maks_hujan_ep = round(max(total_per_ep), 1) if total_per_ep else 0.0
    persen_jenuh = (
        round((sum(1 for v in soil_vals if v >= cfg.soil_jenuh_pct) / jam_soil) * 100.0, 1)
        if jam_soil > 0
        else 0.0
    )

    catatan_hujan: list[str] = []
    catatan_tmat: list[str] = []
    catatan_soil: list[str] = []

    # --- Dimensi A: Audit Kesehatan 3 Sensor ---
    # 1. Sensor Hujan
    status_hujan = "Normal"
    lonjak_3j_adj = _lonjakan_tmat_3jam(clean_rows, use_adj=True)
    if jam_rain == 0 and jam_valid >= 6:
        status_hujan = "Bermasalah"
        catatan_hujan.append("Data curah hujan kosong (NULL) sepanjang rentang.")
    elif jam_rain < 6:
        status_hujan = "Tanpa data"
        catatan_hujan.append("Data curah hujan belum cukup untuk dinilai.")
    elif total_hujan == 0.0 and jam_rain >= 6:
        tingkat = peer["tingkat"]
        p_n = int(peer["jumlah"] or 0)
        p_med = peer["median_hujan_mm"]
        p_lebat = int(peer["jumlah_lebat"] or 0)
        p_h3 = int(peer["jumlah_hujan_3"] or 0)
        sumber_lbl = peer["sumber"]

        if tingkat in ("gps", "estate") and p_n >= 1 and (
            (p_med is not None and p_med >= cfg.peer_hujan_median_mm) or p_lebat >= 2
        ):
            status_hujan = "Bermasalah"
            catatan_hujan.append(
                f"Tercatat 0 mm padahal pembanding {sumber_lbl} ({p_n} alat) hujan lebat (median {num(p_med)} mm)."
            )
        elif (
            tingkat == "pt"
            and p_n >= 2
            and p_med is not None
            and p_med >= cfg.peer_hujan_median_mm
            and p_lebat * 2 >= p_n
        ):
            status_hujan = "Bermasalah"
            catatan_hujan.append(
                f"Tercatat 0 mm padahal mayoritas pembanding {sumber_lbl} ({p_lebat}/{p_n} alat) hujan lebat (median {num(p_med)} mm)."
            )
        elif lonjak_3j_adj >= 3.0 and p_h3 >= 1:
            status_hujan = "Bermasalah"
            catatan_hujan.append(
                f"Tercatat 0 mm saat TMAT bersih naik {num(lonjak_3j_adj)} cm dalam 3 jam dan pembanding {sumber_lbl} mencatat hujan."
            )
        elif tingkat in ("gps", "estate") and p_n >= 1 and p_med is not None and p_med >= 5.0:
            status_hujan = "Perhatian"
            catatan_hujan.append(
                f"Tercatat 0 mm sementara pembanding {sumber_lbl} mencatat hujan (median {num(p_med)} mm)."
            )

    ringkas_hujan = (
        catatan_hujan[0]
        if catatan_hujan
        else (
            f"Total {num(total_hujan)} mm ({len(kejadian)} kejadian)."
            if jam_rain >= 6
            else "Menunggu data hujan."
        )
    )

    # 2. Sensor TMAT
    outlier_tmat = outlier_counts["tmat_fisik"] + outlier_counts["tmat_spike"]
    status_tmat = "Normal"
    if jam_tmat_raw == 0 and jam_valid == 0:
        status_tmat = "Tanpa data"
        catatan_tmat.append("Belum ada data TMAT pada rentang ini.")
    else:
        if jam_target and cakupan_tmat_pct < cfg.cakupan_tmat_min_pct and jam_valid >= 6:
            status_tmat = "Bermasalah"
            catatan_tmat.append(
                f"Cakupan TMAT rendah, hanya {jam_tmat}/{jam_target} jam ({num(cakupan_tmat_pct)}%)."
            )
        if outlier_tmat >= 5 or (jam_tmat_raw > 0 and (outlier_tmat / jam_tmat_raw) >= 0.03):
            status_tmat = "Bermasalah"
            catatan_tmat.append(
                f"Terdeteksi {outlier_tmat} pembacaan TMAT tidak wajar ({outlier_counts['tmat_fisik']} outlier fisik, {outlier_counts['tmat_spike']} spike sesaat)."
            )
        if (
            bool(ep_bermakna)
            and maks_hujan_ep >= cfg.hujan_bermakna_mm
            and median_delta_tmat_bersih is not None
            and median_delta_tmat_bersih < 0.5
            and (maks_delta_tmat_bersih is None or maks_delta_tmat_bersih < 1.0)
        ):
            status_tmat = "Bermasalah"
            catatan_tmat.append(
                f"TMAT hampir datar saat hujan nyata (median naik {num(median_delta_tmat_bersih)} cm dari {len(ep_bermakna)} episode)."
            )

        if status_tmat == "Normal":
            if diurnal["peringatan"]:
                status_tmat = "Perhatian"
                info_suhu = (
                    f", korelasi suhu {num(diurnal['r_suhu'], 2)}"
                    if diurnal["r_suhu"] is not None
                    else ""
                )
                catatan_tmat.append(
                    f"Terdeteksi pola harian/termal kuat (amplitudo {num(diurnal['amplitudo_cm'])} cm/hari{info_suhu})."
                )
            if outlier_tmat > 0:
                status_tmat = "Perhatian"
                catatan_tmat.append(
                    f"Ada {outlier_tmat} lonjakan sesaat/outlier TMAT yang sudah disaring dari perhitungan."
                )
            if (
                len(ep_bermakna) >= 3
                and median_delta_tmat_bersih is not None
                and median_delta_tmat_bersih < 0.5
            ):
                status_tmat = "Perhatian"
                catatan_tmat.append(
                    f"Respons TMAT lemah pada mayoritas hujan (median naik {num(median_delta_tmat_bersih)} cm dari {len(ep_bermakna)} episode)."
                )
        elif diurnal["peringatan"]:
            info_suhu = (
                f", korelasi suhu {num(diurnal['r_suhu'], 2)}"
                if diurnal["r_suhu"] is not None
                else ""
            )
            catatan_tmat.append(
                f"Pola harian/termal kuat (amplitudo {num(diurnal['amplitudo_cm'])} cm/hari{info_suhu})."
            )

    ringkas_tmat = (
        catatan_tmat[0]
        if catatan_tmat
        else f"Cakupan {num(cakupan_tmat_pct)}% ({jam_tmat} jam bersih)."
    )

    # 3. Sensor Kelembapan Tanah
    soil_glitch = outlier_counts["soil_glitch"]
    soil_outlier_total = soil_glitch + outlier_counts["soil_fisik"]
    status_soil = "Normal"
    rentang_soil_clean = (max(soil_vals) - min(soil_vals)) if soil_vals else 0.0
    median_soil_clean = statistics.median(soil_vals) if soil_vals else 0.0
    rentang_tmat_adj = (max(tmat_adj_vals) - min(tmat_adj_vals)) if tmat_adj_vals else 0.0

    if jam_soil_raw == 0:
        if jam_valid >= 24:
            status_soil = "Bermasalah"
            catatan_soil.append("Data kelembapan tanah kosong (NULL) sepanjang rentang.")
        else:
            status_soil = "Tanpa data"
            catatan_soil.append("Belum ada data kelembapan tanah.")
    else:
        if (jam_target and jam_valid >= 24 and (jam_soil / max(1, jam_valid)) < 0.5) or (
            soil_outlier_total >= 10
            or (jam_soil_raw > 0 and (soil_outlier_total / jam_soil_raw) >= 0.05)
        ):
            status_soil = "Bermasalah"
            catatan_soil.append(
                f"Banyak data kelembapan tanah bermasalah ({soil_glitch} jam drop 0%/glitch disaring)."
            )
        if (
            jam_soil >= 6
            and min(soil_vals) >= 99.5
            and tmat_vals
            and max(tmat_vals) < aturan.tmat_kering_batas
        ):
            status_soil = "Bermasalah"
            catatan_soil.append(
                f"Kelembapan tanah macet di 100% padahal TMAT di zona kering (maksimum {num(max(tmat_vals))} cm)."
            )
        if (
            jam_soil >= 24
            and rentang_soil_clean < cfg.soil_datar_rentang_pct
            and median_soil_clean < cfg.soil_jenuh_pct
            and (total_hujan >= 10.0 or rentang_tmat_adj >= 5.0)
        ):
            status_soil = "Bermasalah"
            catatan_soil.append(
                f"Kelembapan tanah datar ({num(min(soil_vals))}% sampai {num(max(soil_vals))}%) di bawah jenuh meski hujan atau TMAT berubah."
            )

        if status_soil == "Normal":
            if soil_outlier_total > 0:
                status_soil = "Perhatian"
                catatan_soil.append(
                    f"Ada {soil_outlier_total} jam drop/outlier kelembapan tanah yang sudah disaring."
                )
            elif (
                jam_soil >= 24
                and rentang_soil_clean < cfg.soil_datar_rentang_pct
                and median_soil_clean < cfg.soil_jenuh_pct
            ):
                status_soil = "Perhatian"
                catatan_soil.append(
                    f"Rentang kelembapan tanah sempit ({num(min(soil_vals))}% sampai {num(max(soil_vals))}%) di bawah 90%."
                )

    info_jenuh = ""
    if jam_soil >= 6 and persen_jenuh >= 80.0 and status_soil == "Normal":
        info_jenuh = "Kelembapan tanah sudah jenuh alami (di atas 90%), sehingga ruang naik saat hujan terbatas."
        catatan_soil.append(info_jenuh)

    ringkas_soil = (
        catatan_soil[0]
        if catatan_soil
        else (
            f"Rentang {num(min(soil_vals))}% sampai {num(max(soil_vals))}%"
            + (f" (jenuh {num(persen_jenuh)}%)." if persen_jenuh > 0 else ".")
            if soil_vals
            else "Menunggu data tanah."
        )
    )

    sensor_dict = {
        "hujan": {
            "status": status_hujan,
            "kelas": _kelas_sensor(status_hujan),
            "ringkas": ringkas_hujan,
            "catatan": catatan_hujan,
        },
        "tmat": {
            "status": status_tmat,
            "kelas": _kelas_sensor(status_tmat),
            "ringkas": ringkas_tmat,
            "catatan": catatan_tmat,
        },
        "soil": {
            "status": status_soil,
            "kelas": _kelas_sensor(status_soil),
            "ringkas": ringkas_soil,
            "catatan": catatan_soil,
        },
    }

    daftar_status_sensor = (status_hujan, status_tmat, status_soil)
    if "Bermasalah" in daftar_status_sensor:
        kesehatan_sensor, kesehatan_kelas = "Bermasalah", "resp-danger"
    elif "Perhatian" in daftar_status_sensor:
        kesehatan_sensor, kesehatan_kelas = "Perhatian", "resp-warn"
    elif jam_valid < 6:
        kesehatan_sensor, kesehatan_kelas = "Data belum cukup", "resp-muted"
    else:
        kesehatan_sensor, kesehatan_kelas = "Normal", "resp-ok"

    # --- Dimensi B: Respons Hidrologi Lahan ---
    semua_jenuh_awal = bool(kejadian) and all(e["soil_jenuh_awal"] for e in kejadian)
    cakupan_kurang = bool(jam_target and cakupan_tmat_pct < cfg.cakupan_tmat_min_pct)

    if jam_tmat < min_jam_tmat or cakupan_kurang:
        status_respons, status_respons_kelas = "Data belum cukup", "resp-muted"
    elif not kejadian:
        status_respons, status_respons_kelas = "Belum ada hujan", "resp-muted"
    elif not ep_bermakna:
        status_respons, status_respons_kelas = "Data belum cukup", "resp-muted"
    else:
        tmat_ok = (
            median_delta_tmat_bersih is not None
            and median_delta_tmat_bersih >= cfg.tmat_naik_min_cm
            and proporsi_respons_pct is not None
            and proporsi_respons_pct >= cfg.proporsi_respons_min * 100.0
        )
        soil_ok = (
            (median_delta_soil is not None and median_delta_soil >= cfg.soil_naik_min_pct)
            or (
                maks_delta_soil is not None
                and maks_delta_soil >= 1.5
                and r_hujan_soil is not None
                and r_hujan_soil >= 0.30
            )
            or (persen_jenuh >= 50.0)
            or semua_jenuh_awal
        )
        if tmat_ok and soil_ok:
            status_respons, status_respons_kelas = "Respons jelas", "resp-ok"
        elif tmat_ok or (
            median_delta_soil is not None and median_delta_soil >= cfg.soil_naik_min_pct
        ):
            status_respons, status_respons_kelas = "Respons sebagian", "resp-warn"
        else:
            status_respons, status_respons_kelas = "Tidak merespons", "resp-danger"

    # Field status lama (kompatibilitas mundur)
    if kesehatan_sensor == "Bermasalah":
        status_lama, status_lama_kelas = "Curiga sensor", "resp-danger"
    elif status_respons == "Respons jelas":
        status_lama, status_lama_kelas = "Merespons jelas", "resp-ok"
    else:
        status_lama, status_lama_kelas = status_respons, status_respons_kelas

    # Gabungan catatan sensor berurutan menurut tingkat keparahan
    catatan_sensor: list[str] = []
    for key_s in ("hujan", "tmat", "soil"):
        if sensor_dict[key_s]["status"] == "Bermasalah":
            catatan_sensor.extend(sensor_dict[key_s]["catatan"])
    for key_s in ("hujan", "tmat", "soil"):
        if sensor_dict[key_s]["status"] == "Perhatian":
            catatan_sensor.extend(sensor_dict[key_s]["catatan"])
    if info_jenuh and info_jenuh not in catatan_sensor:
        catatan_sensor.append(info_jenuh)

    # Kesimpulan 1-2 kalimat Bahasa Indonesia polos tanpa kontradiksi
    masalah_nama = [
        lbl
        for key_s, lbl in (("hujan", "hujan"), ("tmat", "TMAT"), ("soil", "kelembapan tanah"))
        if sensor_dict[key_s]["status"] == "Bermasalah"
    ]
    if status_respons == "Data belum cukup":
        bagian_resp = (
            f"Data TMAT bersih baru {jam_tmat} jam"
            + (f" ({num(cakupan_tmat_pct)}% dari target)" if jam_target else "")
            + ", sehingga respons hidrologi belum dapat dinilai."
        )
    elif status_respons == "Belum ada hujan":
        if total_hujan > 0:
            bagian_resp = (
                f"Hanya tercatat gerimis ringan (total {num(total_hujan)} mm), "
                f"belum ada episode hujan minimal {num(cfg.hujan_episode_min_mm)} mm."
            )
        else:
            bagian_resp = (
                f"Belum tercatat episode hujan minimal {num(cfg.hujan_episode_min_mm)} mm (total 0,0 mm)."
            )
    else:
        bagian_tmat = (
            f"TMAT bersih naik median {num(median_delta_tmat_bersih)} cm"
            + (
                f" (rasio {num(rasio_tmat_per_10mm)} cm/10 mm"
                + (
                    f", {num(proporsi_respons_pct, 0)}% episode merespons)"
                    if proporsi_respons_pct is not None
                    else ")"
                )
                if rasio_tmat_per_10mm is not None
                else ""
            )
            + (
                f", jeda median {num(median_lag_tmat, 0)} jam"
                if median_lag_tmat is not None
                else ""
            )
            if median_delta_tmat_bersih is not None
            else "perubahan TMAT belum terukur"
        )
        if persen_jenuh >= 80.0 or semua_jenuh_awal:
            bagian_soil = "kelembapan tanah jenuh di atas 90%."
        elif median_delta_soil is not None:
            bagian_soil = f"kelembapan tanah naik median {num(median_delta_soil)}%."
        else:
            bagian_soil = "data kelembapan tanah belum cukup."
        bagian_resp = (
            f"Tercatat {len(kejadian)} episode hujan (total {num(total_hujan)} mm). "
            f"{bagian_tmat[0].upper() + bagian_tmat[1:]}, sedangkan {bagian_soil}"
        )

    if masalah_nama:
        kesimpulan = (
            f"Sensor {', '.join(masalah_nama)} bermasalah. "
            f"{catatan_sensor[0] if catatan_sensor else bagian_resp}"
        )
    elif kesehatan_sensor == "Perhatian" and catatan_sensor:
        kesimpulan = f"{bagian_resp} Catatan: {catatan_sensor[0]}"
    else:
        kesimpulan = bagian_resp

    tmat_akhir = station["nilai_terakhir"]
    ringkasan = {
        "imei": imei,
        "name": station["name"],
        "pt": pt_n,
        "estate": str(station["estate"] or "") if "estate" in station.keys() else "",
        "region": reg,
        "uplink": (station["uplink_mode"] or "").upper(),
        "jam_tmat": jam_tmat,
        "jam_tmat_raw": jam_tmat_raw,
        "jam_target": jam_target,
        "cakupan_tmat_pct": cakupan_tmat_pct,
        "tmat_terakhir": tmat_akhir,
        "zona": zona(tmat_akhir, aturan),
        "zona_label": NAMA_ZONA.get(zona(tmat_akhir, aturan), "Tanpa angka"),
        # Kompatibilitas lama
        "status": status_lama,
        "status_kelas": status_lama_kelas,
        # Dimensi baru
        "status_respons": status_respons,
        "status_respons_kelas": status_respons_kelas,
        "kesehatan_sensor": kesehatan_sensor,
        "kesehatan_kelas": kesehatan_kelas,
        "sensor": sensor_dict,
        "diurnal": diurnal,
        "outlier": outlier_counts,
        "peer": {k: v for k, v in peer.items() if k != "rains"},
        # Statistik hujan & respons
        "jumlah_kejadian": len(kejadian),
        "jumlah_ep_bermakna": len(ep_bermakna),
        "total_hujan_mm": total_hujan,
        "median_delta_tmat_cm": median_delta_tmat,
        "maks_delta_tmat_cm": maks_delta_tmat,
        "median_delta_tmat_bersih_cm": median_delta_tmat_bersih,
        "maks_delta_tmat_bersih_cm": maks_delta_tmat_bersih,
        "rasio_tmat_per_10mm": rasio_tmat_per_10mm,
        "proporsi_respons_pct": proporsi_respons_pct,
        "median_lag_tmat_jam": median_lag_tmat,
        "median_delta_soil_pct": median_delta_soil,
        "maks_delta_soil_pct": maks_delta_soil,
        "persen_jenuh_soil": persen_jenuh,
        "r_hujan_tmat": r_hujan_tmat,
        "lag_r_tmat": lag_r_tmat,
        "r_hujan_soil": r_hujan_soil,
        "lag_r_soil": lag_r_soil,
        "r_tmat_soil": r_tmat_soil,
        "lag_tmat_soil": lag_tmat_soil,
        "catatan_sensor": catatan_sensor,
        "catatan_teks": " | ".join(catatan_sensor),
        "kesimpulan": kesimpulan,
    }
    return ringkasan, kejadian, clean_rows, outliers


def _muat_rows_rentang(
    conn: sqlite3.Connection,
    dari_iso: str,
    sampai_iso: str,
    imei: str = "",
) -> dict[str, list[dict[str, Any]]]:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(reading)").fetchall()}
    sel_temp = "batt_temp" if "batt_temp" in cols else "NULL AS batt_temp"
    sel_lat = "lat" if "lat" in cols else "NULL AS lat"
    sel_lon = "lon" if "lon" in cols else "NULL AS lon"
    if imei:
        raw = conn.execute(
            f"""SELECT imei, hour_iso, tmat_cm, rain_mm, soil_pct,
                       {sel_temp}, {sel_lat}, {sel_lon}
                FROM reading
                WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
                ORDER BY hour_iso""",
            (imei, dari_iso, sampai_iso),
        ).fetchall()
    else:
        raw = conn.execute(
            f"""SELECT imei, hour_iso, tmat_cm, rain_mm, soil_pct,
                       {sel_temp}, {sel_lat}, {sel_lon}
                FROM reading
                WHERE hour_iso >= ? AND hour_iso < ?
                ORDER BY imei, hour_iso""",
            (dari_iso, sampai_iso),
        ).fetchall()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for r in raw:
        im = str(r["imei"])
        ts_ms = int(parse_hour(r["hour_iso"]).timestamp() * 1000)
        grouped.setdefault(im, []).append(
            {
                "hour_iso": r["hour_iso"],
                "ts_ms": ts_ms,
                "tmat_cm": r["tmat_cm"],
                "rain_mm": r["rain_mm"],
                "soil_pct": r["soil_pct"],
                "batt_temp": r["batt_temp"],
                "lat": r["lat"],
                "lon": r["lon"],
            }
        )
    return grouped


def _serial_rows(rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [
            r["ts_ms"],
            r.get("tmat_clean", r.get("tmat_cm")),
            r.get("rain_clean", r.get("rain_mm")),
            r.get("soil_clean", r.get("soil_pct")),
        ]
        for r in rows
    ]


def _urutan_analisis_key(x: dict[str, Any]) -> tuple[Any, ...]:
    rank_h = {
        "Bermasalah": 0,
        "Perhatian": 1,
        "Normal": 2,
        "Data belum cukup": 3,
    }
    rank_r = {
        "Tidak merespons": 0,
        "Respons jelas": 1,
        "Respons sebagian": 2,
        "Belum ada hujan": 3,
        "Data belum cukup": 4,
    }
    return (
        rank_h.get(x.get("kesehatan_sensor", ""), 5),
        rank_r.get(x.get("status_respons", ""), 5),
        -float(x.get("total_hujan_mm") or 0.0),
        str(x.get("name") or "").lower(),
    )


def build_analisis_payload(
    conn: sqlite3.Connection,
    dari: str = "",
    sampai: str = "",
    hari: int = 14,
    imei_aktif: str = "",
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
    aturan_analisis: AturanAnalisis | None = None,
) -> dict[str, Any]:
    """Bangun payload lengkap untuk halaman /analisis dan /api/analisis.json."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    aa = aturan_analisis if aturan_analisis is not None else muat_aturan_analisis()
    dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
        conn, dari=dari, sampai=sampai, hari=hari, sekarang=sekarang
    )
    rentang_label = _label_rentang(dari_s, sampai_s, hari, dari, sampai)

    stasiun = muat_stasiun(conn)
    grouped = _muat_rows_rentang(conn, dari_iso, sampai_iso)

    peer_map: dict[str, dict[str, Any]] = {}
    for s in stasiun:
        im = str(s["imei"])
        meta = _ringkas_peer_meta(grouped.get(im, []))
        meta["pt"] = str(s["pt"] or "")
        meta["estate"] = str(s["estate"] or "")
        peer_map[im] = meta

    ringkasan_alat: list[dict[str, Any]] = []
    kejadian_by_imei: dict[str, list[dict[str, Any]]] = {}
    clean_by_imei: dict[str, list[dict[str, Any]]] = {}
    outliers_by_imei: dict[str, list[dict[str, Any]]] = {}

    hitung_status = {
        "Merespons jelas": 0,
        "Respons sebagian": 0,
        "Curiga sensor": 0,
        "Tidak merespons": 0,
        "Belum ada hujan": 0,
        "Data belum cukup": 0,
    }
    hitung_respons = {
        "Respons jelas": 0,
        "Respons sebagian": 0,
        "Tidak merespons": 0,
        "Belum ada hujan": 0,
        "Data belum cukup": 0,
    }
    hitung_kesehatan = {
        "Bermasalah": 0,
        "Perhatian": 0,
        "Normal": 0,
        "Data belum cukup": 0,
    }
    hitung_sensor_bermasalah = {"hujan": 0, "tmat": 0, "soil": 0}

    for s in stasiun:
        im = str(s["imei"])
        pt_n = str(s["pt"] or "")
        est_n = str(s["estate"] or "")
        peer_info = pilih_tetangga_hujan(im, pt_n, est_n, peer_map, aa)
        rk, kej, c_rows, o_list = analisis_satu_alat(
            s,
            grouped.get(im, []),
            peer_info,
            a,
            jam_target=jam_target,
            aturan_analisis=aa,
        )
        ringkasan_alat.append(rk)
        kejadian_by_imei[im] = kej
        clean_by_imei[im] = c_rows
        outliers_by_imei[im] = o_list

        hitung_status[rk["status"]] = hitung_status.get(rk["status"], 0) + 1
        hitung_respons[rk["status_respons"]] = hitung_respons.get(rk["status_respons"], 0) + 1
        hitung_kesehatan[rk["kesehatan_sensor"]] = (
            hitung_kesehatan.get(rk["kesehatan_sensor"], 0) + 1
        )
        for sk in ("hujan", "tmat", "soil"):
            if rk["sensor"][sk]["status"] == "Bermasalah":
                hitung_sensor_bermasalah[sk] += 1

    ringkasan_alat.sort(key=_urutan_analisis_key)

    valid_imeis = {r["imei"] for r in ringkasan_alat}
    if imei_aktif and imei_aktif in valid_imeis:
        terpilih = imei_aktif
    elif ringkasan_alat:
        terpilih = ringkasan_alat[0]["imei"]
    else:
        terpilih = ""

    detail_aktif: dict[str, Any] | None = None
    if terpilih:
        rk_aktif = next(r for r in ringkasan_alat if r["imei"] == terpilih)
        c_rows_aktif = clean_by_imei.get(terpilih, [])
        detail_aktif = {
            "ringkasan": rk_aktif,
            "kejadian": kejadian_by_imei.get(terpilih, []),
            "rows": _serial_rows_clean(c_rows_aktif),
            "rows_adj": _serial_rows_adj(c_rows_aktif) if rk_aktif["diurnal"]["koreksi_aktif"] else [],
            "outliers": outliers_by_imei.get(terpilih, []),
        }

    return {
        "generated_at": _iso_utc(sekarang),
        "generated_label": label_waktu(sekarang),
        "dari": dari_s,
        "sampai": sampai_s,
        "dari_iso": dari_iso,
        "sampai_iso": sampai_iso,
        "hari": hari,
        "rentang_label": rentang_label,
        "jam_target": jam_target,
        "aturan": a.ke_dict(),
        "aturan_analisis": aa.ke_dict(),
        "kesegaran": status_kesegaran_arsip(conn, sekarang, baca_batas_basi()),
        "area_list": _daftar_area(stasiun),
        "pt_list": sorted({str(s["pt"]) for s in stasiun if s["pt"]}),
        "hitung_status": hitung_status,
        "hitung_respons": hitung_respons,
        "hitung_kesehatan": hitung_kesehatan,
        "hitung_sensor_bermasalah": hitung_sensor_bermasalah,
        "total_alat": len(ringkasan_alat),
        "imei_aktif": terpilih,
        "ringkasan_alat": ringkasan_alat,
        "detail_aktif": detail_aktif,
    }


def build_analisis_stasiun_payload(
    conn: sqlite3.Connection,
    imei: str,
    dari: str = "",
    sampai: str = "",
    hari: int = 14,
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
    aturan_analisis: AturanAnalisis | None = None,
) -> dict[str, Any] | None:
    """Bangun payload analisis untuk satu alat (/api/analisis/<imei>.json & ekspor kejadian)."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    aa = aturan_analisis if aturan_analisis is not None else muat_aturan_analisis()
    s = muat_satu_stasiun(conn, imei)
    if s is None:
        return None
    dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
        conn, dari=dari, sampai=sampai, hari=hari, sekarang=sekarang
    )
    rentang_label = _label_rentang(dari_s, sampai_s, hari, dari, sampai)

    rows = _muat_rows_rentang(conn, dari_iso, sampai_iso, imei=imei).get(imei, [])
    pt_n = str(s["pt"] or "")
    est_n = str(s["estate"] or "")

    # Muat data hujan & koordinat kandidat pembanding agar identik dengan build_analisis_payload
    all_st = conn.execute("SELECT imei, pt, estate FROM station").fetchall()
    st_meta = {str(r["imei"]): (str(r["pt"] or ""), str(r["estate"] or "")) for r in all_st}
    grouped_peers = _muat_rows_rentang(conn, dari_iso, sampai_iso)
    peer_map: dict[str, dict[str, Any]] = {}
    for im_p, (p_pt, p_est) in st_meta.items():
        m = _ringkas_peer_meta(grouped_peers.get(im_p, []))
        m["pt"] = p_pt
        m["estate"] = p_est
        peer_map[im_p] = m

    peer_info = pilih_tetangga_hujan(imei, pt_n, est_n, peer_map, aa)
    rk, kejadian, clean_rows, outliers = analisis_satu_alat(
        s,
        rows,
        peer_info,
        a,
        jam_target=jam_target,
        aturan_analisis=aa,
    )
    return {
        "generated_at": _iso_utc(sekarang),
        "generated_label": label_waktu(sekarang),
        "dari": dari_s,
        "sampai": sampai_s,
        "hari": hari,
        "rentang_label": rentang_label,
        "jam_target": jam_target,
        "aturan_analisis": aa.ke_dict(),
        "ringkasan": rk,
        "kejadian": kejadian,
        "rows": _serial_rows_clean(clean_rows),
        "rows_adj": _serial_rows_adj(clean_rows) if rk["diurnal"]["koreksi_aktif"] else [],
        "outliers": outliers,
    }
