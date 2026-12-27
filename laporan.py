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
    NAMA_ZONA,
    WIB,
    AturanAmbang,
    baca_batas_basi,
    indikator_perhatian,
    label_lengkap,
    label_tanggal_iso,
    label_waktu,
    masalah_alat,
    muat_aturan,
    muat_satu_stasiun,
    muat_stasiun,
    num,
    parse_hour,
    status_baterai,
    status_kesegaran_arsip,
    status_pengiriman,
    status_sinyal,
    waktu_ringkas,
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
    hari = max(1, min(90, int(hari or 7)))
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


def build_laporan_payload(
    conn: sqlite3.Connection,
    dari: str = "",
    sampai: str = "",
    hari: int = 7,
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
) -> dict[str, Any]:
    """Bangun payload lengkap untuk halaman /laporan dan /api/laporan.json."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
        conn, dari=dari, sampai=sampai, hari=hari, sekarang=sekarang
    )
    rentang_label = _label_rentang(dari_s, sampai_s, hari, dari, sampai)

    agg_rows = conn.execute(
        """SELECT imei,
                  COUNT(DISTINCT CASE WHEN tmat_cm IS NOT NULL THEN hour_iso END) AS jam_tmat,
                  COUNT(DISTINCT hour_iso) AS jam_baris
           FROM reading
           WHERE hour_iso >= ? AND hour_iso < ?
           GROUP BY imei""",
        (dari_iso, sampai_iso),
    ).fetchall()
    agg_tmat = {r["imei"]: int(r["jam_tmat"] or 0) for r in agg_rows}

    stasiun = muat_stasiun(conn)
    detail_alat: list[dict[str, Any]] = []
    pt_buckets: dict[str, dict[str, Any]] = {}

    g_aktif = g_lambat = g_tidak = g_kosong = 0
    g_bat_lemah = g_perlu = g_bat_waspada = g_sinyal_lemah = 0
    g_jam_tmat = g_jam_target = g_baik = g_rendah = 0
    g_last_iso: str | None = None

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

        jam_tmat = min(jam_target, agg_tmat.get(imei, 0))
        pct = round((jam_tmat / jam_target) * 100.0, 1) if jam_target > 0 else 0.0
        pct_lbl, pct_cls = kelas_ketersediaan(pct)

        perlu = bool(masalah_raw)
        is_bat_lemah = cls_b == "s-tidak"
        is_bat_waspada = cls_b == "s-lambat"
        is_sinyal_lemah = cls_s == "s-tidak"

        masalah_list = [
            {"teks": m[0], "kelas": m[1], "waktu": m[2], "sejak": m[3], "kategori": m[4]}
            for m in masalah_raw
        ]
        perhatian_list = [
            {"teks": p[0], "kelas": p[1], "waktu": p[2], "sejak": p[3], "sejak_iso": p[4]}
            for p in perhatian_raw
        ]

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
                "zona": zona(s["nilai_terakhir"], a),
                "batt_soc": s["batt_soc"],
                "batt_label": lbl_b,
                "batt_kelas": cls_b,
                "rtt_ms": s["rtt_ms"],
                "sinyal_label": lbl_s,
                "sinyal_kelas": cls_s,
                "perlu_dicek": perlu,
                "masalah_teks": ", ".join(m["teks"] for m in masalah_list),
                "perhatian_teks": ", ".join(p["teks"] for p in perhatian_list),
                "masalah": masalah_list,
                "perhatian": perhatian_list,
            }
        )

        # Agregasi global
        if status_lbl == "Aktif":
            g_aktif += 1
        elif status_lbl == "Terlambat":
            g_lambat += 1
        elif status_lbl == "Tidak kirim":
            g_tidak += 1
        else:
            g_kosong += 1
        if is_bat_lemah:
            g_bat_lemah += 1
        if perlu:
            g_perlu += 1
        if is_bat_waspada:
            g_bat_waspada += 1
        if is_sinyal_lemah:
            g_sinyal_lemah += 1
        if pct >= 90.0:
            g_baik += 1
        elif pct < 70.0:
            g_rendah += 1
        g_jam_tmat += jam_tmat
        g_jam_target += jam_target
        if terakhir_iso and (g_last_iso is None or terakhir_iso > g_last_iso):
            g_last_iso = terakhir_iso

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
                "ketersediaan_pct": pct_pt,
                "ketersediaan_label": lbl_pt,
                "ketersediaan_kelas": cls_pt,
                "update_terakhir_label": label_lengkap(last_pt) if last_pt else "Belum ada data",
                "update_terakhir_ringkas": waktu_ringkas(last_pt) if last_pt else "Belum ada",
                "ringkasan_masalah": teks_msl or "Semua alat normal",
                "ringkasan_perhatian": teks_prh,
            }
        )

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
    ringkasan_global = {
        "total": len(detail_alat),
        "aktif": g_aktif,
        "terlambat": g_lambat,
        "tidak_kirim": g_tidak,
        "tidak_ada_data": g_kosong,
        "baterai_lemah": g_bat_lemah,
        "perlu_dicek": g_perlu,
        "baterai_waspada": g_bat_waspada,
        "sinyal_lemah": g_sinyal_lemah,
        "jam_tmat_total": g_jam_tmat,
        "jam_target_total": g_jam_target,
        "ketersediaan_pct": g_pct,
        "ketersediaan_label": g_pct_lbl,
        "ketersediaan_kelas": g_pct_cls,
        "alat_baik_count": g_baik,
        "alat_rendah_count": g_rendah,
        "update_terakhir_iso": g_last_iso,
        "update_terakhir_label": label_lengkap(g_last_iso) if g_last_iso else "Belum ada data",
        "update_terakhir_ringkas": waktu_ringkas(g_last_iso) if g_last_iso else "Belum ada",
        "ringkasan_masalah": g_msl or "Semua alat normal",
        "ringkasan_perhatian": g_prh,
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
        "kesegaran": status_kesegaran_arsip(conn, sekarang, baca_batas_basi()),
        "area_list": _daftar_area(stasiun),
        "pt_list": sorted({str(s["pt"]) for s in stasiun if s["pt"]}),
        "ringkasan_global": ringkasan_global,
        "ringkasan_pt": ringkasan_pt,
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


def korelasi_terbaik(
    series_x: dict[int, float],
    series_y: dict[int, float],
    min_lag: int = 0,
    max_lag: int = 12,
    pilih_abs: bool = False,
) -> tuple[float | None, int | None, int]:
    """Cari korelasi Pearson terbaik antara series_x[h] dan series_y[h + lag].

    Mengembalikan (r_terbaik, lag_jam, jumlah_pasangan).
    """
    best_r: float | None = None
    best_lag: int | None = None
    best_n = 0
    best_score = -1.0

    for lag in range(min_lag, max_lag + 1):
        xs: list[float] = []
        ys: list[float] = []
        for h, vx in series_x.items():
            vy = series_y.get(h + lag)
            if vy is None:
                continue
            xs.append(vx)
            ys.append(vy)
        r = _pearson(xs, ys)
        if r is None:
            continue
        score = abs(r) if pilih_abs else r
        if best_r is None or score > best_score:
            best_r = round(r, 2)
            best_lag = lag
            best_n = len(xs)
            best_score = score
    return best_r, best_lag, best_n


def deteksi_kejadian_hujan(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Kelompokkan episode hujan (>= 0,2 mm/jam, jeda < 6 jam, total >= 1,0 mm) dan ukur responsnya."""
    if not rows:
        return []
    jam_hujan = [
        i
        for i, r in enumerate(rows)
        if r["rain_mm"] is not None and r["rain_mm"] >= 0.2
    ]
    if not jam_hujan:
        return []

    # Kelompokkan indeks berdasarkan selisih waktu < 6 jam
    kelompok: list[list[int]] = []
    cur: list[int] = [jam_hujan[0]]
    for idx in jam_hujan[1:]:
        prev_ts = rows[cur[-1]]["ts_ms"]
        now_ts = rows[idx]["ts_ms"]
        if (now_ts - prev_ts) < 6 * 3600000:
            cur.append(idx)
        else:
            kelompok.append(cur)
            cur = [idx]
    kelompok.append(cur)

    # Saring episode bermakna >= 1,0 mm
    episode_valid: list[list[int]] = []
    for g in kelompok:
        total = sum(float(rows[i]["rain_mm"] or 0.0) for i in g)
        if total >= 1.0:
            episode_valid.append(g)

    hasil: list[dict[str, Any]] = []
    for pos, g in enumerate(episode_valid):
        idx_mulai = g[0]
        idx_selesai = g[-1]
        ts_mulai = rows[idx_mulai]["ts_ms"]
        ts_selesai = rows[idx_selesai]["ts_ms"]
        total_hujan = round(sum(float(rows[i]["rain_mm"] or 0.0) for i in g), 1)
        idx_puncak = max(g, key=lambda i: float(rows[i]["rain_mm"] or 0.0))
        ts_puncak_hujan = rows[idx_puncak]["ts_ms"]
        puncak_hujan = round(float(rows[idx_puncak]["rain_mm"] or 0.0), 1)
        durasi_jam = max(1, int(round((ts_selesai - ts_mulai) / 3600000.0)) + 1)

        # Baseline 1..3 jam sebelum episode mulai (fallback: tepat di awal episode)
        base_tmat: float | None = None
        base_soil: float | None = None
        for j in range(idx_mulai - 1, -1, -1):
            dt_h = (ts_mulai - rows[j]["ts_ms"]) / 3600000.0
            if dt_h > 3.5:
                break
            if base_tmat is None and rows[j]["tmat_cm"] is not None:
                base_tmat = float(rows[j]["tmat_cm"])
            if base_soil is None and rows[j]["soil_pct"] is not None:
                base_soil = float(rows[j]["soil_pct"])
            if base_tmat is not None and base_soil is not None:
                break
        if base_tmat is None and rows[idx_mulai]["tmat_cm"] is not None:
            base_tmat = float(rows[idx_mulai]["tmat_cm"])
        if base_soil is None and rows[idx_mulai]["soil_pct"] is not None:
            base_soil = float(rows[idx_mulai]["soil_pct"])

        # Jendela respons 0..24 jam dari awal episode (dibatasi awal episode berikutnya)
        batas_ts = ts_mulai + 24 * 3600000
        if pos + 1 < len(episode_valid):
            next_mulai_ts = rows[episode_valid[pos + 1][0]]["ts_ms"]
            if next_mulai_ts > ts_mulai:
                batas_ts = min(batas_ts, next_mulai_ts)

        jendela = [
            rows[j]
            for j in range(idx_mulai, len(rows))
            if ts_mulai <= rows[j]["ts_ms"] <= batas_ts
        ]
        # Jika hanya 1 baris tepat di batas akhir data, tetap gunakan baris itu
        tmat_kand = [r for r in jendela if r["tmat_cm"] is not None]
        soil_kand = [r for r in jendela if r["soil_pct"] is not None]

        puncak_tmat: float | None = None
        delta_tmat: float | None = None
        lag_tmat: int | None = None
        if tmat_kand:
            terbaik_t = max(tmat_kand, key=lambda r: float(r["tmat_cm"]))
            puncak_tmat = round(float(terbaik_t["tmat_cm"]), 1)
            if base_tmat is not None:
                delta_tmat = round(puncak_tmat - base_tmat, 1)
            lag_tmat = max(
                0, int(round((terbaik_t["ts_ms"] - ts_puncak_hujan) / 3600000.0))
            )

        puncak_soil: float | None = None
        delta_soil: float | None = None
        lag_soil: int | None = None
        if soil_kand:
            terbaik_s = max(soil_kand, key=lambda r: float(r["soil_pct"]))
            puncak_soil = round(float(terbaik_s["soil_pct"]), 1)
            if base_soil is not None:
                delta_soil = round(puncak_soil - base_soil, 1)
            lag_soil = max(
                0, int(round((terbaik_s["ts_ms"] - ts_puncak_hujan) / 3600000.0))
            )

        soil_jenuh_awal = base_soil is not None and base_soil >= 90.0
        tmat_naik = delta_tmat is not None and delta_tmat >= 1.0
        soil_naik = (delta_soil is not None and delta_soil >= 1.0) or soil_jenuh_awal

        if tmat_naik and soil_naik:
            label_ep, kelas_ep = "Merespons jelas", "s-aktif"
        elif tmat_naik or (delta_soil is not None and delta_soil >= 1.0):
            label_ep, kelas_ep = "Respons sebagian", "s-lambat"
        elif total_hujan >= 3.0:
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


def _lonjakan_tmat_3jam(rows: list[dict[str, Any]]) -> float:
    valid = [(r["ts_ms"], float(r["tmat_cm"])) for r in rows if r["tmat_cm"] is not None]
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


def analisis_satu_alat(
    station: Any,
    rows: list[dict[str, Any]],
    peer_rains: list[float],
    aturan: AturanAmbang,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Analisis hubungan curah hujan, TMAT, dan kelembapan tanah untuk satu alat."""
    imei = str(station["imei"])
    pt_n = str(station["pt"] or "")
    reg = str(station["region"] or "")

    kejadian = deteksi_kejadian_hujan(rows)
    tmat_vals = [float(r["tmat_cm"]) for r in rows if r["tmat_cm"] is not None]
    soil_vals = [float(r["soil_pct"]) for r in rows if r["soil_pct"] is not None]
    rain_vals = [float(r["rain_mm"]) for r in rows if r["rain_mm"] is not None]

    jam_tmat = len(tmat_vals)
    jam_soil = len(soil_vals)
    jam_valid = len(rows)
    total_hujan = round(sum(rain_vals), 1) if rain_vals else 0.0

    # Seri per jam bulat untuk perhitungan korelasi lintas jeda
    rain_map: dict[int, float] = {}
    tmat_map: dict[int, float] = {}
    soil_map: dict[int, float] = {}
    for r in rows:
        h_idx = int(r["ts_ms"] // 3600000)
        if r["rain_mm"] is not None:
            rain_map[h_idx] = float(r["rain_mm"])
        if r["tmat_cm"] is not None:
            tmat_map[h_idx] = float(r["tmat_cm"])
        if r["soil_pct"] is not None:
            soil_map[h_idx] = float(r["soil_pct"])

    dtmat_map = {
        h: tmat_map[h] - tmat_map[h - 1]
        for h in tmat_map
        if (h - 1) in tmat_map
    }
    dsoil_map = {
        h: soil_map[h] - soil_map[h - 1]
        for h in soil_map
        if (h - 1) in soil_map
    }

    r_hujan_tmat, lag_r_tmat, _ = korelasi_terbaik(rain_map, dtmat_map, 0, 12, False)
    r_hujan_soil, lag_r_soil, _ = korelasi_terbaik(rain_map, dsoil_map, 0, 12, False)
    r_tmat_soil, lag_tmat_soil, _ = korelasi_terbaik(tmat_map, soil_map, -6, 6, True)

    deltas_t = [e["delta_tmat_cm"] for e in kejadian if e["delta_tmat_cm"] is not None]
    lags_t = [e["lag_tmat_jam"] for e in kejadian if e["lag_tmat_jam"] is not None]
    deltas_s = [e["delta_soil_pct"] for e in kejadian if e["delta_soil_pct"] is not None]
    total_per_ep = [e["total_hujan_mm"] for e in kejadian]

    median_delta_tmat = round(statistics.median(deltas_t), 1) if deltas_t else None
    maks_delta_tmat = round(max(deltas_t), 1) if deltas_t else None
    median_lag_tmat = round(statistics.median(lags_t), 1) if lags_t else None
    median_delta_soil = round(statistics.median(deltas_s), 1) if deltas_s else None
    maks_delta_soil = round(max(deltas_s), 1) if deltas_s else None
    maks_hujan_ep = round(max(total_per_ep), 1) if total_per_ep else 0.0
    persen_jenuh = (
        round((sum(1 for v in soil_vals if v >= 90.0) / jam_soil) * 100.0, 1)
        if jam_soil > 0
        else 0.0
    )

    catatan: list[str] = []
    curiga_hujan = False
    curiga_tmat = False
    curiga_soil = False

    # 1. Cek curiga sensor hujan 0 mm saat tetangga di PT sama hujan deras atau TMAT melonjak
    if total_hujan == 0.0 and jam_valid >= 6:
        lonjak_3j = _lonjakan_tmat_3jam(rows)
        peer_ada_hujan_3 = sum(1 for v in peer_rains if v >= 3.0)
        peer_lebat = [v for v in peer_rains if v >= 10.0]
        if lonjak_3j >= 2.5 and peer_ada_hujan_3 >= 1:
            curiga_hujan = True
            catatan.append(
                f"Curiga sensor hujan: tercatat 0 mm saat TMAT naik {num(lonjak_3j)} cm dan alat lain di PT {pt_n} hujan."
            )
        elif len(peer_rains) >= 2 and statistics.median(peer_rains) >= 10.0:
            curiga_hujan = True
            catatan.append(
                f"Curiga sensor hujan: tercatat 0 mm padahal alat lain di PT {pt_n} hujan lebat (median {num(statistics.median(peer_rains))} mm)."
            )
        elif len(peer_lebat) >= 2:
            curiga_hujan = True
            catatan.append(
                f"Curiga sensor hujan: tercatat 0 mm padahal {len(peer_lebat)} alat lain di PT {pt_n} mencatat hujan di atas 10 mm."
            )

    # 2. Cek TMAT hampir datar saat hujan nyata
    if (maks_hujan_ep >= 3.0 or total_hujan >= 5.0) and jam_tmat >= 6:
        if maks_delta_tmat is not None and maks_delta_tmat < 0.5:
            curiga_tmat = True
            catatan.append(
                f"TMAT hampir datar saat hujan (maksimum naik {num(maks_delta_tmat)} cm dari hujan {num(total_hujan)} mm)."
            )

    # 3. Cek kelembapan tanah tidak wajar (menghindari false positive gambut jenuh alami)
    if jam_soil >= 6:
        rentang_soil = max(soil_vals) - min(soil_vals)
        rentang_tmat = (max(tmat_vals) - min(tmat_vals)) if tmat_vals else 0.0
        if (
            jam_soil >= 24
            and rentang_soil < 0.2
            and max(soil_vals) < 90.0
            and (total_hujan >= 5.0 or rentang_tmat >= 3.0)
        ):
            curiga_soil = True
            catatan.append(
                f"Kelembapan tanah datar di {num(soil_vals[0])}% meski kondisi air atau hujan berubah."
            )
        elif min(soil_vals) >= 99.5 and tmat_vals and max(tmat_vals) < aturan.tmat_kering_batas:
            curiga_soil = True
            catatan.append(
                f"Kelembapan tanah macet di 100% padahal TMAT berada di zona kering (maksimum {num(max(tmat_vals))} cm)."
            )

    # Catatan informasional untuk tanah jenuh alami
    if jam_soil >= 6 and persen_jenuh >= 80.0 and not curiga_soil:
        catatan.append("Kelembapan tanah sudah jenuh alami (di atas 90%), sehingga ruang naik saat hujan terbatas.")

    semua_jenuh_awal = bool(kejadian) and all(e["soil_jenuh_awal"] for e in kejadian)

    # Penentuan status akhir
    if jam_tmat < 6:
        status, status_cls = "Data belum cukup", "resp-muted"
    elif curiga_hujan or curiga_tmat or curiga_soil:
        status, status_cls = "Curiga sensor", "resp-danger"
    elif not kejadian and total_hujan < 1.0:
        status, status_cls = "Belum ada hujan", "resp-muted"
    else:
        tmat_ok = (maks_delta_tmat is not None and maks_delta_tmat >= 1.0) or (
            r_hujan_tmat is not None and r_hujan_tmat >= 0.35
        )
        soil_ok = (
            (maks_delta_soil is not None and maks_delta_soil >= 1.0)
            or (r_hujan_soil is not None and r_hujan_soil >= 0.30)
            or (r_tmat_soil is not None and abs(r_tmat_soil) >= 0.35)
            or persen_jenuh >= 50.0
            or semua_jenuh_awal
        )
        if tmat_ok and soil_ok:
            status, status_cls = "Merespons jelas", "resp-ok"
        else:
            status, status_cls = "Respons sebagian", "resp-warn"

    # Kesimpulan 1-2 kalimat Bahasa Indonesia polos
    if status == "Data belum cukup":
        kesimpulan = (
            f"Data TMAT pada rentang ini baru {jam_tmat} jam, sehingga hubungan antar sensor belum bisa dinilai."
        )
    elif status == "Curiga sensor":
        kesimpulan = catatan[0] if catatan else "Terdeteksi pola sensor yang tidak wajar pada rentang ini."
    elif status == "Belum ada hujan":
        kesimpulan = (
            f"Belum tercatat kejadian hujan minimal 1 mm (total {num(total_hujan)} mm)."
            + (
                f" Korelasi TMAT dan kelembapan tanah {num(r_tmat_soil, 2)}."
                if r_tmat_soil is not None
                else ""
            )
        )
    else:
        bagian_tmat = (
            f"TMAT naik hingga {num(maks_delta_tmat)} cm"
            + (f" (jeda median {num(median_lag_tmat, 0)} jam)" if median_lag_tmat is not None else "")
            if maks_delta_tmat is not None
            else "perubahan TMAT belum terukur"
        )
        if persen_jenuh >= 80.0 or semua_jenuh_awal:
            bagian_soil = "kelembapan tanah sudah jenuh di atas 90%."
        elif maks_delta_soil is not None:
            bagian_soil = f"kelembapan tanah naik hingga {num(maks_delta_soil)}%."
        else:
            bagian_soil = "data kelembapan tanah belum cukup."
        kesimpulan = (
            f"Tercatat {len(kejadian)} kejadian hujan dengan total {num(total_hujan)} mm. "
            f"{bagian_tmat[0].upper() + bagian_tmat[1:]}, sedangkan {bagian_soil}"
        )

    tmat_akhir = station["nilai_terakhir"]
    ringkasan = {
        "imei": imei,
        "name": station["name"],
        "pt": pt_n,
        "region": reg,
        "uplink": (station["uplink_mode"] or "").upper(),
        "jam_tmat": jam_tmat,
        "tmat_terakhir": tmat_akhir,
        "zona": zona(tmat_akhir, a) if (a := aturan) else "kosong",
        "zona_label": NAMA_ZONA.get(zona(tmat_akhir, aturan), "Tanpa angka"),
        "status": status,
        "status_kelas": status_cls,
        "jumlah_kejadian": len(kejadian),
        "total_hujan_mm": total_hujan,
        "median_delta_tmat_cm": median_delta_tmat,
        "maks_delta_tmat_cm": maks_delta_tmat,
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
        "catatan_sensor": catatan,
        "catatan_teks": " | ".join(catatan),
        "kesimpulan": kesimpulan,
    }
    return ringkasan, kejadian


def _muat_rows_rentang(
    conn: sqlite3.Connection,
    dari_iso: str,
    sampai_iso: str,
    imei: str = "",
) -> dict[str, list[dict[str, Any]]]:
    if imei:
        raw = conn.execute(
            """SELECT imei, hour_iso, tmat_cm, rain_mm, soil_pct
               FROM reading
               WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
               ORDER BY hour_iso""",
            (imei, dari_iso, sampai_iso),
        ).fetchall()
    else:
        raw = conn.execute(
            """SELECT imei, hour_iso, tmat_cm, rain_mm, soil_pct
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
            }
        )
    return grouped


def _serial_rows(rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [r["ts_ms"], r["tmat_cm"], r["rain_mm"], r["soil_pct"]]
        for r in rows
    ]


def build_analisis_payload(
    conn: sqlite3.Connection,
    dari: str = "",
    sampai: str = "",
    hari: int = 14,
    imei_aktif: str = "",
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
) -> dict[str, Any]:
    """Bangun payload lengkap untuk halaman /analisis dan /api/analisis.json."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
        conn, dari=dari, sampai=sampai, hari=hari, sekarang=sekarang
    )
    rentang_label = _label_rentang(dari_s, sampai_s, hari, dari, sampai)

    stasiun = muat_stasiun(conn)
    grouped = _muat_rows_rentang(conn, dari_iso, sampai_iso)

    # Hitung total hujan tiap alat untuk perbandingan sesama PT
    rain_per_imei: dict[str, float] = {}
    for s in stasiun:
        im = str(s["imei"])
        rlist = grouped.get(im, [])
        rain_per_imei[im] = round(
            sum(float(x["rain_mm"]) for x in rlist if x["rain_mm"] is not None), 1
        )

    pt_imeis: dict[str, list[str]] = {}
    for s in stasiun:
        pt_imeis.setdefault(str(s["pt"] or ""), []).append(str(s["imei"]))

    ringkasan_alat: list[dict[str, Any]] = []
    kejadian_by_imei: dict[str, list[dict[str, Any]]] = {}
    hitung_status = {
        "Merespons jelas": 0,
        "Respons sebagian": 0,
        "Curiga sensor": 0,
        "Belum ada hujan": 0,
        "Data belum cukup": 0,
    }

    for s in stasiun:
        im = str(s["imei"])
        pt_n = str(s["pt"] or "")
        peer_rains = [rain_per_imei[o] for o in pt_imeis.get(pt_n, []) if o != im]
        rk, kej = analisis_satu_alat(s, grouped.get(im, []), peer_rains, a)
        ringkasan_alat.append(rk)
        kejadian_by_imei[im] = kej
        hitung_status[rk["status"]] = hitung_status.get(rk["status"], 0) + 1

    urutan_prioritas = {
        "Curiga sensor": 0,
        "Merespons jelas": 1,
        "Respons sebagian": 2,
        "Belum ada hujan": 3,
        "Data belum cukup": 4,
    }
    ringkasan_alat.sort(
        key=lambda x: (
            urutan_prioritas.get(x["status"], 5),
            -x["total_hujan_mm"],
            str(x["name"]).lower(),
        )
    )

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
        detail_aktif = {
            "ringkasan": rk_aktif,
            "kejadian": kejadian_by_imei.get(terpilih, []),
            "rows": _serial_rows(grouped.get(terpilih, [])),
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
        "kesegaran": status_kesegaran_arsip(conn, sekarang, baca_batas_basi()),
        "area_list": _daftar_area(stasiun),
        "pt_list": sorted({str(s["pt"]) for s in stasiun if s["pt"]}),
        "hitung_status": hitung_status,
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
) -> dict[str, Any] | None:
    """Bangun payload analisis untuk satu alat (/api/analisis/<imei>.json & ekspor kejadian)."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    s = muat_satu_stasiun(conn, imei)
    if s is None:
        return None
    dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
        conn, dari=dari, sampai=sampai, hari=hari, sekarang=sekarang
    )
    rentang_label = _label_rentang(dari_s, sampai_s, hari, dari, sampai)

    rows = _muat_rows_rentang(conn, dari_iso, sampai_iso, imei=imei).get(imei, [])
    pt_n = str(s["pt"] or "")
    peer_rows = conn.execute(
        """SELECT r.imei, SUM(COALESCE(r.rain_mm, 0.0)) AS total_rain
           FROM reading r
           JOIN station st ON st.imei = r.imei
           WHERE st.pt = ? AND r.imei != ? AND r.hour_iso >= ? AND r.hour_iso < ?
           GROUP BY r.imei""",
        (pt_n, imei, dari_iso, sampai_iso),
    ).fetchall()
    peer_rains = [round(float(p["total_rain"] or 0.0), 1) for p in peer_rows]

    rk, kejadian = analisis_satu_alat(s, rows, peer_rains, a)
    return {
        "generated_at": _iso_utc(sekarang),
        "generated_label": label_waktu(sekarang),
        "dari": dari_s,
        "sampai": sampai_s,
        "hari": hari,
        "rentang_label": rentang_label,
        "jam_target": jam_target,
        "ringkasan": rk,
        "kejadian": kejadian,
        "rows": _serial_rows(rows),
    }
