#!/usr/bin/env python3
"""Halaman arsip TMAT per jam. Baca SQLite, SSR HTML + JSON API, tanpa build.

    python3 serve.py --port 3002 --host 0.0.0.0
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from aturan import (
    BULAN,
    BULAN_SINGKAT,
    KATEGORI_TIDAK_UPLOAD,
    NAMA_ZONA,
    PEMISAH_WA,
    WIB,
    AturanAmbang,
    baca_batas_basi,
    daftar_paket_wa,
    daftar_perlu_dicek,
    durasi,
    indikator_perhatian,
    kategori_masalah,
    label_jam,
    label_lengkap,
    label_singkat,
    label_tanggal,
    label_tanggal_iso,
    label_waktu,
    masalah_alat,
    muat_aturan,
    muat_env,
    muat_satu_stasiun,
    muat_stasiun,
    num,
    open_db,
    parse_hour,
    persen_bulat,
    sejak_masalah,
    status_baterai,
    status_kesegaran_arsip,
    status_pengiriman,
    status_sinyal,
    teks_info,
    teks_ringkasan,
    teks_whatsapp,
    waktu_ringkas,
    wib,
    zona,
)
from ekspor import xlsx_matriks, xlsx_stasiun

__all__ = [
    "AREA",
    "ASET",
    "BULAN",
    "BULAN_SINGKAT",
    "DEFAULT_DB",
    "KATEGORI_TIDAK_UPLOAD",
    "NAMA_ZONA",
    "NETRA_SINGLE",
    "PEMISAH_WA",
    "ROOT",
    "WIB",
    "AturanAmbang",
    "Handler",
    "build_matriks_payload",
    "build_stasiun_payload",
    "daftar_paket_wa",
    "daftar_perlu_dicek",
    "durasi",
    "halaman_matriks",
    "halaman_stasiun",
    "indikator_perhatian",
    "jam_terakhir",
    "kategori_masalah",
    "label_jam",
    "label_lengkap",
    "label_singkat",
    "label_tanggal",
    "label_tanggal_iso",
    "label_waktu",
    "masalah_alat",
    "muat_aturan",
    "muat_env",
    "muat_satu_stasiun",
    "muat_stasiun",
    "num",
    "open_db",
    "parse_hour",
    "persen_bulat",
    "rentang_hari",
    "sejak_masalah",
    "status_baterai",
    "status_pengiriman",
    "status_sinyal",
    "teks_info",
    "teks_ringkasan",
    "teks_whatsapp",
    "waktu_ringkas",
    "wib",
    "zona",
]

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "tmat.db"
ASET = ROOT / "assets"
_ASET_CACHE: dict[tuple[str, int, bool], bytes] = {}
_COMPRESSIBLE_EXTS = {".css", ".js", ".svg", ".json"}
NETRA_SINGLE = (
    "https://datalab.netra360.id/d/tmat-kpn-single/tmat-single-view"
    "?orgId=19&var-station="
)
AREA = ["Kalbar", "Riau"]


def _netra_single_base() -> str:
    base = (os.getenv("NETRA_BASE_URL", "https://datalab.netra360.id") or "").strip().rstrip("/")
    if not base:
        base = "https://datalab.netra360.id"
    org_id = (os.getenv("NETRA_ORG_ID", "19") or "19").strip()
    return f"{base}/d/tmat-kpn-single/tmat-single-view?orgId={quote(org_id)}&var-station="

ANTI_FOUC_HEAD = (
    "<script>(function(){try{"
    "var t=localStorage.getItem('tmat-theme');"
    "document.documentElement.dataset.theme=t==='dark'?'dark':'light';"
    "}catch(e){}})();</script>"
)
ANTI_FOUC_BODY = (
    "<script>(function(){try{"
    "if(window.innerWidth>960&&localStorage.getItem('tmat-sidebar')==='collapsed'){"
    "document.body.classList.add('sidebar-collapsed');"
    "}"
    "}catch(e){}})();</script>"
)
FAVICON_DATA = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='8' fill='%239DE500'/%3E"
    "%3Cg fill='none' stroke='%232B4408' stroke-width='2.4' "
    "stroke-linecap='round' stroke-linejoin='round'%3E"
    "%3Cpath d='M8 10h16'/%3E"
    "%3Cpath d='M6 16c3-3.5 6.5-3.5 10 0s7 3.5 10 0'/%3E"
    "%3Cpath d='M6 22c3-3.5 6.5-3.5 10 0s7 3.5 10 0'/%3E"
    "%3C/g%3E%3C/svg%3E"
)

# Ikon SVG satu gaya garis (stroke 1.75, round cap/join)
IKON_BRAND = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M3 12c2.5-3 5.5-3 8 0s5.5 3 10 0"/>'
    '<path d="M3 17c2.5-3 5.5-3 8 0s5.5 3 10 0"/>'
    '<path d="M6 7h12"/>'
    "</svg>"
)
IKON_SIDEBAR = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
    '<path d="M9 4v16"/>'
    "</svg>"
)
IKON_RINGKASAN = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3" y="3" width="7" height="7" rx="1.5"/>'
    '<rect x="14" y="3" width="7" height="7" rx="1.5"/>'
    '<rect x="3" y="14" width="7" height="7" rx="1.5"/>'
    '<rect x="14" y="14" width="7" height="7" rx="1.5"/>'
    "</svg>"
)
IKON_PERINGATAN = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M12 3.5 21 19a1.5 1.5 0 0 1-1.3 2.2H4.3A1.5 1.5 0 0 1 3 19z"/>'
    '<path d="M12 9.5v4.5M12 17h.01"/>'
    "</svg>"
)
IKON_MATRIKS = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3" y="4" width="18" height="16" rx="2"/>'
    '<path d="M3 10h18M9 10v10M15 10v10"/>'
    "</svg>"
)
IKON_AREA = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z"/>'
    '<circle cx="12" cy="10" r="2.2"/>'
    "</svg>"
)
IKON_WA = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M21 11.5a8.4 8.4 0 0 1-12.4 7.4L3 20l1.2-5.4A8.5 8.5 0 1 1 21 11.5z"/>'
    '<path d="M9 10.5c1 2 2.5 3.5 4.5 4.5"/>'
    "</svg>"
)
IKON_CARI = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<circle cx="11" cy="11" r="7"/>'
    '<path d="m20 20-3.5-3.5"/>'
    "</svg>"
)
IKON_MUAT_ULANG = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M20 11a8 8 0 1 0 2.3 5.7"/>'
    '<path d="M20 4v7h-7"/>'
    "</svg>"
)
IKON_BULAN = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
    "</svg>"
)
IKON_TUTUP = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M6 6l12 12M18 6 6 18"/>'
    "</svg>"
)
IKON_SALIN = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<rect x="5.5" y="5.5" width="8" height="8.5" rx="1.5"/>'
    '<path d="M10.5 5.5V3.5A1.5 1.5 0 0 0 9 2H3.5A1.5 1.5 0 0 0 2 3.5V9a1.5 1.5 0 0 0 1.5 1.5h2"/>'
    "</svg>"
)
IKON_UNDUH = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<path d="M8 2.5v7.5m0 0-3-3m3 3 3-3M2.5 12.5h11"/>'
    "</svg>"
)
IKON_KEMBALI = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<path d="M13 8H3.5m0 0 4-4M3.5 8l4 4"/>'
    "</svg>"
)
IKON_LUAR = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<path d="M9.5 2.5h4v4m0-4L7.5 8.5M12.5 9.5V12A1.5 1.5 0 0 1 11 13.5H4A1.5 1.5 0 0 1 2.5 12V5A1.5 1.5 0 0 1 4 3.5h2.5"/>'
    "</svg>"
)
IKON_NAIK = (
    '<svg class="ikon-kecil" viewBox="0 0 12 12" aria-hidden="true">'
    '<path d="M6 9.5v-7m0 0L3 5.5m3-3 3 3"/>'
    "</svg>"
)
IKON_TURUN = (
    '<svg class="ikon-kecil" viewBox="0 0 12 12" aria-hidden="true">'
    '<path d="M6 2.5v7m0 0-3-3m3 3 3-3"/>'
    "</svg>"
)
IKON_FILTER = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<path d="M2 3.5h12l-4.5 5v4l-3-1.5v-2.5z"/>'
    "</svg>"
)
IKON_RESET = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<path d="M3 8a5 5 0 1 0 1.5-3.5L3 6"/>'
    '<path d="M3 2.5V6h3.5"/>'
    "</svg>"
)

KOLOM_TABEL = [
    ("waktu", "Waktu", "hour_iso"),
    ("tmat", "TMAT cm", "tmat_cm"),
    ("hujan", "Hujan mm", "rain_mm"),
    ("tanah", "Tanah %", "soil_pct"),
    ("baterai", "Baterai %", "batt_soc"),
    ("jaringan", "Jaringan ms", "rtt_ms"),
    ("satelit", "Satelit", "sat"),
]
URUT_KOLOM = {k: kol for k, _, kol in KOLOM_TABEL}


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def json_embed(obj: object) -> str:
    """Serialisasi JSON aman untuk disisipkan di dalam tag <script>."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )


def asset_url(rel: str) -> str:
    p = ASET / rel
    v = int(p.stat().st_mtime) if p.is_file() else 0
    return f"/assets/{rel}?v={v}"


def qs(**kwargs: str) -> str:
    bagian = [f"{k}={quote(str(v))}" for k, v in kwargs.items() if v]
    return "?" + "&amp;".join(bagian) if bagian else ""


def qs_raw(**kwargs: str) -> str:
    bagian = [f"{k}={quote(str(v))}" for k, v in kwargs.items() if v]
    return "?" + "&".join(bagian) if bagian else ""


def jam_terakhir(conn: sqlite3.Connection) -> list[str]:
    """24 jam terakhir yang sudah lewat. Jam berjalan belum lengkap, jadi tidak ditampilkan."""
    batas = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    row = conn.execute(
        "SELECT MAX(hour_iso) AS h FROM reading WHERE hour_iso < ?",
        (batas.strftime("%Y-%m-%dT%H:%M:%SZ"),),
    ).fetchone()
    if not row or not row["h"]:
        return []
    akhir = parse_hour(row["h"])
    return [
        (akhir - timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(23, -1, -1)
    ]


def label_band(jam: list[str]) -> list[tuple[str, int]]:
    """Kelompokkan kolom jam per tanggal WIB, supaya tanggal tidak dicetak 24 kali."""
    band: list[tuple[str, int]] = []
    for h in jam:
        tanggal = label_tanggal(h)
        if band and band[-1][0] == tanggal:
            band[-1] = (tanggal, band[-1][1] + 1)
        else:
            band.append((tanggal, 1))
    return band


def _jenis_perhatian(teks: str) -> str:
    rendah = teks.lower()
    if "sinyal" in rendah:
        return "sinyal-lemah"
    return "baterai-waspada"


def _format_masalah_json(
    daftar: list[tuple[str, str, str, str, str]],
) -> list[dict[str, str]]:
    return [
        {
            "teks": teks,
            "kelas": kelas,
            "kategori": kategori_masalah(teks),
            "waktu": waktu,
            "sejak": sejak,
            "sejak_iso": sejak_iso,
        }
        for teks, kelas, waktu, sejak, sejak_iso in daftar
    ]


def _format_perhatian_json(
    daftar: list[tuple[str, str, str, str, str]],
) -> list[dict[str, str]]:
    return [
        {
            "teks": teks,
            "kelas": kelas,
            "jenis": _jenis_perhatian(teks),
            "waktu": waktu,
            "sejak": sejak,
            "sejak_iso": sejak_iso,
        }
        for teks, kelas, waktu, sejak, sejak_iso in daftar
    ]


def _daftar_area(stasiun: list[sqlite3.Row]) -> list[str]:
    unik = {s["region"] for s in stasiun if s["region"]}
    hasil = [a for a in AREA if a in unik or not unik]
    for a in sorted(unik):
        if a not in hasil:
            hasil.append(a)
    return hasil or list(AREA)


def build_matriks_payload(
    conn: sqlite3.Connection,
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
) -> dict[str, Any]:
    """Bangun payload JSON lengkap untuk dasbor dan /api/matriks.json."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    jam = jam_terakhir(conn)
    stasiun = muat_stasiun(conn)

    jam_labels: list[dict[str, Any]] = []
    for i, h in enumerate(jam):
        tgl = label_tanggal(h)
        jam_s = label_jam(h)
        jam_labels.append(
            {
                "iso": h,
                "jam": jam_s,
                "tanggal": tgl,
                "singkat": f"{label_singkat(h)} {jam_s} WIB",
                "hari_baru": i == 0 or tgl != label_tanggal(jam[i - 1]),
            }
        )

    cells_by_imei: dict[str, list[dict[str, Any]]] = {}
    hujan_24: dict[str, float] = {}
    if jam:
        for r in conn.execute(
            """SELECT imei, hour_iso, tmat_cm, rain_mm, soil_pct, batt_soc, rtt_ms
               FROM reading
               WHERE hour_iso >= ? AND hour_iso <= ?
               ORDER BY hour_iso""",
            (jam[0], jam[-1]),
        ):
            imei = r["imei"]
            tmat_v = r["tmat_cm"]
            rain_v = r["rain_mm"]
            if rain_v is not None and rain_v > 0:
                hujan_24[imei] = hujan_24.get(imei, 0.0) + float(rain_v)
            cells_by_imei.setdefault(imei, []).append(
                {
                    "h": r["hour_iso"],
                    "t": tmat_v,
                    "r": rain_v,
                    "s": r["soil_pct"],
                    "b": r["batt_soc"],
                    "n": r["rtt_ms"],
                    "z": zona(tmat_v, a),
                }
            )

    daftar_perlu_raw: list[dict[str, Any]] = []
    stations_json: list[dict[str, Any]] = []
    for s in stasiun:
        imei = s["imei"]
        status, lama, kelas = status_pengiriman(s["terakhir"], sekarang, a)
        age_hours: float | None = None
        if s["terakhir"]:
            age_hours = round(
                max(0.0, (sekarang - parse_hour(s["terakhir"])).total_seconds() / 3600.0),
                2,
            )
        label_b, kelas_b = status_baterai(s["batt_soc"], a)
        label_s, kelas_s = status_sinyal(s["rtt_ms"], a)
        z = zona(s["nilai_terakhir"], a)
        masalah_raw = masalah_alat(conn, s, sekarang, a)
        perhatian_raw = indikator_perhatian(conn, s, a)
        if masalah_raw:
            daftar_perlu_raw.append({"s": s, "masalah": masalah_raw})
        stations_json.append(
            {
                "imei": imei,
                "name": s["name"],
                "region": s["region"] or "",
                "pt": s["pt"] or "",
                "estate": s["estate"] or "",
                "block": s["block"] or "",
                "uplink": (s["uplink_mode"] or ""),
                "netra_url": f"{_netra_single_base()}{imei}",
                "terakhir": s["terakhir"],
                "terakhir_jam": label_jam(s["terakhir"]) if s["terakhir"] else "",
                "terakhir_label": label_lengkap(s["terakhir"]) if s["terakhir"] else "",
                "status": status,
                "status_kelas": kelas,
                "lama": lama,
                "age_hours": age_hours,
                "tmat_cm": s["nilai_terakhir"],
                "zona": z,
                "zona_label": NAMA_ZONA[z],
                "batt_soc": s["batt_soc"],
                "batt_v": s["batt_v"],
                "batt_temp": s["batt_temp"],
                "batt_label": label_b,
                "batt_kelas": kelas_b,
                "rtt_ms": s["rtt_ms"],
                "sinyal_label": label_s,
                "sinyal_kelas": kelas_s,
                "hujan_24": round(hujan_24.get(imei, 0.0), 1),
                "perlu_dicek": bool(masalah_raw),
                "masalah": _format_masalah_json(masalah_raw),
                "perhatian": _format_perhatian_json(perhatian_raw),
                "cells": cells_by_imei.get(imei, []),
            }
        )

    area_list = _daftar_area(stasiun)
    pt_list = sorted({s["pt"] for s in stasiun if s["pt"]})
    paket_wa = daftar_paket_wa(stasiun, daftar_perlu_raw, sekarang, "", "", a)
    kesegaran = status_kesegaran_arsip(conn, sekarang, baca_batas_basi())

    return {
        "generated_at": iso_utc(sekarang),
        "generated_label": label_waktu(sekarang),
        "latest_hour": jam[-1] if jam else None,
        "latest_label": label_lengkap(jam[-1]) if jam else "",
        "kesegaran": kesegaran,
        "aturan": a.ke_dict(),
        "jam": jam,
        "jam_labels": jam_labels,
        "area_list": area_list,
        "pt_list": pt_list,
        "stations": stations_json,
        "paket_wa": paket_wa,
    }


def _sidebar_counts_from_payload(
    payload: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, int], dict[str, int], int]:
    stations = payload.get("stations") or []
    area_cnt: dict[str, int] = {}
    pt_cnt: dict[str, int] = {}
    pt_masalah: dict[str, int] = {}
    total_masalah = 0
    for s in stations:
        reg = s.get("region") or ""
        if reg:
            area_cnt[reg] = area_cnt.get(reg, 0) + 1
        pt_n = s.get("pt") or ""
        if pt_n:
            pt_cnt[pt_n] = pt_cnt.get(pt_n, 0) + 1
        if s.get("perlu_dicek"):
            total_masalah += 1
            if pt_n:
                pt_masalah[pt_n] = pt_masalah.get(pt_n, 0) + 1
    return stations, area_cnt, pt_cnt, pt_masalah, total_masalah


def build_stasiun_payload(
    conn: sqlite3.Connection,
    imei: str,
    dari: str = "",
    sampai: str = "",
    hari: int = 14,
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
) -> dict[str, Any] | None:
    """Bangun payload JSON untuk /api/stasiun/<imei>.json dan panel cepat drawer."""
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    s = muat_satu_stasiun(conn, imei)
    if s is None:
        return None

    dari_iso, sampai_iso, dari_s, sampai_s = rentang_hari(dari, sampai, hari=hari)
    rentang_eyd = f"{label_tanggal_iso(dari_s)} sampai {label_tanggal_iso(sampai_s)}"
    rows_db = conn.execute(
        """SELECT hour_iso, tmat_cm, rain_mm, soil_pct, batt_soc, batt_v,
                  batt_temp, rtt_ms, uplink_mode, sat
           FROM reading
           WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
           ORDER BY hour_iso""",
        (imei, dari_iso, sampai_iso),
    ).fetchall()

    rows_arr = [
        [
            int(parse_hour(r["hour_iso"]).timestamp() * 1000),
            r["tmat_cm"],
            r["rain_mm"],
            r["soil_pct"],
            r["batt_soc"],
            r["batt_v"],
            r["batt_temp"],
            r["rtt_ms"],
            r["uplink_mode"],
            r["sat"],
        ]
        for r in rows_db
    ]

    status_lbl, lama, status_cls = status_pengiriman(s["terakhir"], sekarang, a)
    masalah_raw = masalah_alat(conn, s, sekarang, a)
    perhatian_raw = indikator_perhatian(conn, s, a)

    terakhir_obj: dict[str, Any] | None = None
    if s["terakhir"] or s["terakhir_telemetri"]:
        z = zona(s["nilai_terakhir"], a)
        lbl_b, cls_b = status_baterai(s["batt_soc"], a)
        lbl_s, cls_s = status_sinyal(s["rtt_ms"], a)
        terakhir_obj = {
            "hour_iso": s["terakhir"],
            "waktu_label": label_lengkap(s["terakhir"])
            if s["terakhir"]
            else "Belum ada data TMAT",
            "tmat_cm": s["nilai_terakhir"],
            "zona": z,
            "zona_label": NAMA_ZONA[z],
            "rain_mm": s["rain_mm"],
            "soil_pct": s["soil_pct"],
            "batt_soc": s["batt_soc"],
            "batt_v": s["batt_v"],
            "batt_temp": s["batt_temp"],
            "batt_label": lbl_b,
            "batt_kelas": cls_b,
            "rtt_ms": s["rtt_ms"],
            "sinyal_label": lbl_s,
            "sinyal_kelas": cls_s,
            "sat": s["sat"],
            "uplink": s["uplink_mode"] or "",
        }

    return {
        "station": {
            "imei": s["imei"],
            "name": s["name"],
            "region": s["region"] or "",
            "pt": s["pt"] or "",
            "estate": s["estate"] or "",
            "block": s["block"] or "",
            "uplink": s["uplink_mode"] or "",
            "netra_url": f"{_netra_single_base()}{s['imei']}",
        },
        "status": {
            "label": status_lbl,
            "lama": lama,
            "kelas": status_cls,
        },
        "aturan": a.ke_dict(),
        "rentang": {
            "dari": dari_s,
            "sampai": sampai_s,
            "label": rentang_eyd,
        },
        "terakhir": terakhir_obj,
        "masalah": _format_masalah_json(masalah_raw),
        "perhatian": _format_perhatian_json(perhatian_raw),
        "rows": rows_arr,
    }


def _sidebar_counts(
    conn: sqlite3.Connection | None,
    sekarang: datetime,
    aturan: AturanAmbang,
) -> tuple[list[sqlite3.Row], dict[str, int], dict[str, int], dict[str, int], int]:
    if conn is None:
        return [], {}, {}, {}, 0
    stasiun = muat_stasiun(conn)
    area_cnt: dict[str, int] = {}
    pt_cnt: dict[str, int] = {}
    pt_masalah: dict[str, int] = {}
    total_masalah = 0
    for s in stasiun:
        reg = s["region"] or ""
        if reg:
            area_cnt[reg] = area_cnt.get(reg, 0) + 1
        pt_n = s["pt"] or ""
        if pt_n:
            pt_cnt[pt_n] = pt_cnt.get(pt_n, 0) + 1
        if masalah_alat(conn, s, sekarang, aturan):
            total_masalah += 1
            if pt_n:
                pt_masalah[pt_n] = pt_masalah.get(pt_n, 0) + 1
    return stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah


def render_sidebar(
    stasiun: list[sqlite3.Row],
    area_cnt: dict[str, int],
    pt_cnt: dict[str, int],
    pt_masalah: dict[str, int],
    total_masalah: int,
    area: str = "",
    pt: str = "",
    hanya_masalah: bool = False,
    is_dashboard: bool = True,
) -> str:
    total = len(stasiun)
    area_list = _daftar_area(stasiun)
    pt_list = sorted(pt_cnt)

    aktif_semua = is_dashboard and not hanya_masalah and not area and not pt
    aktif_masalah = is_dashboard and hanya_masalah
    cls_semua = " is-active" if aktif_semua else ""
    aria_semua = ' aria-current="page"' if aktif_semua else ""
    cls_masalah = " is-active" if aktif_masalah else ""
    aria_masalah = ' aria-current="page"' if aktif_masalah else ""
    badge_masalah_cls = " is-danger" if total_masalah > 0 else ""

    xlsx_href = "/unduh/matriks.xlsx" + qs(
        area=area, pt=pt, masalah="1" if hanya_masalah else ""
    )

    area_links = []
    for a_name in area_list:
        aktif_a = is_dashboard and area == a_name and not pt
        cls_a = " is-active" if aktif_a else ""
        aria_a = ' aria-current="page"' if aktif_a else ""
        cnt_a = area_cnt.get(a_name, 0)
        area_links.append(
            f'<a class="nav-link{cls_a}" href="/{qs(area=a_name)}"'
            f'{" data-nav-area=\"" + esc(a_name) + "\"" if is_dashboard else ""}'
            f"{aria_a}>"
            f'<span class="nav-ico">{IKON_AREA}</span>'
            f'<span class="nav-label">{esc(a_name)}</span>'
            f'<span class="nav-badge">{cnt_a}</span>'
            "</a>"
        )

    pt_links = []
    for pt_name in pt_list:
        aktif_p = is_dashboard and pt == pt_name
        cls_p = " is-active" if aktif_p else ""
        aria_p = ' aria-current="page"' if aktif_p else ""
        kena = pt_masalah.get(pt_name, 0)
        tot_p = pt_cnt.get(pt_name, 0)
        badge_cls = " is-danger" if kena > 0 else ""
        badge_txt = f"{kena}!" if kena > 0 else str(tot_p)
        badge_title = (
            f"{kena} dari {tot_p} alat perlu dicek"
            if kena > 0
            else f"{tot_p} alat normal"
        )
        dot_cls = "dot-danger" if kena > 0 else "dot-ok"
        pt_links.append(
            f'<a class="nav-link{cls_p}" href="/{qs(area=area, pt=pt_name)}"'
            f'{" data-nav-pt=\"" + esc(pt_name) + "\"" if is_dashboard else ""}'
            f"{aria_p}>"
            f'<span class="nav-ico"><i class="dot {dot_cls}" aria-hidden="true"></i></span>'
            f'<span class="nav-label">{esc(pt_name)}</span>'
            f'<span class="nav-badge{badge_cls}" title="{esc(badge_title)}">{esc(badge_txt)}</span>'
            "</a>"
        )

    wa_item = (
        f'<button type="button" class="nav-link" id="nav-open-wa">'
        f'<span class="nav-ico">{IKON_WA}</span>'
        '<span class="nav-label">Pesan WhatsApp</span>'
        "</button>"
        if is_dashboard
        else (
            f'<a class="nav-link" href="/#seksi-perlu-dicek">'
            f'<span class="nav-ico">{IKON_WA}</span>'
            '<span class="nav-label">Pesan WhatsApp</span>'
            "</a>"
        )
    )

    grup_pt = (
        '<div class="nav-group">'
        '<div class="nav-group-label">Perusahaan (PT)</div>'
        + "".join(pt_links)
        + "</div>"
        if pt_links
        else ""
    )

    return (
        '<aside class="sidebar" id="sidebar" aria-label="Navigasi utama">'
        '<a class="sidebar-brand" href="/">'
        f'<span class="brand-mark">{IKON_BRAND}</span>'
        '<span class="brand-text"><b>Arsip TMAT</b><small>Pemantauan gambut</small></span>'
        "</a>"
        '<nav class="sidebar-nav" aria-label="Menu dasbor">'
        '<div class="nav-group">'
        '<div class="nav-group-label">Menu</div>'
        f'<a class="nav-link{cls_semua}" href="/"'
        f'{" data-nav-filter=\"semua\"" if is_dashboard else ""}{aria_semua}>'
        f'<span class="nav-ico">{IKON_RINGKASAN}</span>'
        '<span class="nav-label">Ringkasan</span>'
        f'<span class="nav-badge" data-nav-badge="semua">{total}</span>'
        "</a>"
        f'<a class="nav-link{cls_masalah}" href="/?masalah=1#seksi-perlu-dicek"'
        f'{" data-nav-filter=\"masalah\"" if is_dashboard else ""}{aria_masalah}>'
        f'<span class="nav-ico">{IKON_PERINGATAN}</span>'
        '<span class="nav-label">Perlu dicek</span>'
        f'<span class="nav-badge{badge_masalah_cls}" data-nav-badge="masalah">{total_masalah}</span>'
        "</a>"
        f'<a class="nav-link" href="/#seksi-matriks"'
        f'{" data-nav-filter=\"matriks\"" if is_dashboard else ""}>'
        f'<span class="nav-ico">{IKON_MATRIKS}</span>'
        '<span class="nav-label">Matriks 24 jam</span>'
        "</a>"
        "</div>"
        '<div class="nav-group">'
        '<div class="nav-group-label">Area</div>'
        + "".join(area_links)
        + "</div>"
        + grup_pt
        + '<div class="nav-group">'
        '<div class="nav-group-label">Alat bantu</div>'
        + wa_item
        + f'<a class="nav-link" id="nav-xlsx" href="{xlsx_href}">'
        f'<span class="nav-ico">{IKON_UNDUH}</span>'
        '<span class="nav-label">Unduh Excel</span>'
        "</a>"
        "</div>"
        "</nav>"
        '<div class="sidebar-foot">'
        '<span class="nav-label">Sumber: datalab.netra360.id</span>'
        "</div>"
        "</aside>"
        '<div class="backdrop" id="sidebar-backdrop"></div>'
    )


def render_topbar(
    judul: str,
    induk: tuple[str, str] | None = None,
    show_sync: bool = False,
) -> str:
    jejak = (
        f'<a href="{induk[1]}">{esc(induk[0])}</a><span class="sep" aria-hidden="true">/</span>'
        if induk
        else ""
    )
    sync_html = (
        '<span class="sync-pill" id="status-sync-label" role="status" aria-live="polite">Data siap</span>'
        '<label class="autorefresh-toggle" title="Perbarui otomatis setiap 5 menit">'
        '<input type="checkbox" id="toggle-autorefresh"><span>Auto 5 mnt</span></label>'
        f'<button type="button" class="btn btn-icon" id="btn-refresh" '
        f'aria-label="Muat ulang data" title="Muat ulang data">{IKON_MUAT_ULANG}</button>'
        if show_sync
        else ""
    )
    return (
        '<header class="topbar"><div class="topbar-inner">'
        f'<button type="button" class="btn btn-icon" id="btn-sidebar-toggle" '
        f'aria-expanded="true" aria-label="Ciutkan navigasi" title="Ciutkan navigasi">{IKON_SIDEBAR}</button>'
        f'<div class="crumb">{jejak}<span>{esc(judul)}</span></div>'
        f'<button type="button" class="cmd-trigger" id="btn-cmd-open" '
        f'aria-label="Cari alat atau perintah">{IKON_CARI}'
        '<span>Cari alat atau perintah...</span><kbd>Ctrl K</kbd></button>'
        '<div class="topbar-actions">'
        f"{sync_html}"
        f'<button type="button" class="btn btn-icon" id="btn-theme-toggle" '
        f'aria-pressed="false" aria-label="Ganti ke mode gelap" title="Ganti ke mode gelap">{IKON_BULAN}</button>'
        "</div>"
        "</div></header>"
    )


def render_cmd_overlay() -> str:
    return (
        '<div class="cmd-overlay" id="cmd-overlay" hidden>'
        '<div class="cmd-dialog" id="cmd-dialog" role="dialog" aria-modal="true" '
        'aria-label="Palet perintah">'
        '<div class="cmd-input-wrap">'
        f"{IKON_CARI}"
        '<input type="text" id="cmd-input" placeholder="Cari nama alat, PT, area, atau perintah..." '
        'autocomplete="off" spellcheck="false" aria-label="Cari perintah">'
        f'<button type="button" class="btn btn-icon btn-sm" id="cmd-close" aria-label="Tutup">{IKON_TUTUP}</button>'
        "</div>"
        '<div class="cmd-list" id="cmd-results" role="listbox" aria-label="Hasil pencarian"></div>'
        "</div></div>"
    )


def render_dashboard_overlays() -> str:
    return (
        '<div class="drawer-overlay" id="drawer-overlay" hidden>'
        '<aside class="drawer" id="station-drawer" role="dialog" aria-modal="true" '
        'aria-labelledby="drawer-title" tabindex="-1">'
        '<div class="drawer-head">'
        '<div><h2 id="drawer-title">Detail alat</h2>'
        '<p class="card-sub" id="drawer-sub"></p></div>'
        f'<button type="button" class="btn btn-icon btn-sm" id="drawer-close" aria-label="Tutup panel">{IKON_TUTUP}</button>'
        "</div>"
        '<div class="drawer-body" id="drawer-body"></div>'
        '<div class="drawer-foot">'
        '<a class="btn btn-primary" id="drawer-detail-link" href="/">Buka halaman lengkap</a>'
        f'<a class="btn" id="drawer-netra-link" href="#" target="_blank" rel="noopener noreferrer" hidden>'
        f"Netra360 {IKON_LUAR}</a>"
        "</div>"
        "</aside></div>"
        '<div class="modal-overlay" id="wa-modal-overlay" hidden>'
        '<div class="modal" id="wa-modal" role="dialog" aria-modal="true" '
        'aria-labelledby="wa-modal-title" tabindex="-1">'
        '<div class="modal-head">'
        '<div><h2 id="wa-modal-title">Pesan WhatsApp</h2>'
        '<p class="card-sub">Setiap PT dikirim dalam satu pesan yang mengelompokkan '
        "alat tidak kirim data dan baterai lemah. "
        "Baterai waspada dan sinyal lemah tetap di dasbor.</p></div>"
        f'<button type="button" class="btn btn-icon btn-sm" id="wa-modal-close" aria-label="Tutup">{IKON_TUTUP}</button>'
        "</div>"
        '<div class="modal-body">'
        '<div class="wa-controls">'
        '<div class="wa-tabs" id="wa-kat-tabs" role="tablist" aria-label="Kategori laporan WhatsApp">'
        '<button type="button" role="tab" aria-selected="true" class="is-active" data-wa-kat="semua">Gabungan</button>'
        '<button type="button" role="tab" aria-selected="false" data-wa-kat="tidak_upload">Tidak kirim data</button>'
        '<button type="button" role="tab" aria-selected="false" data-wa-kat="baterai">Baterai lemah</button>'
        "</div>"
        '<select class="select" id="wa-pt-select" aria-label="Pilih PT untuk pesan WhatsApp">'
        '<option value="">Semua PT</option></select>'
        "</div>"
        '<textarea class="wa-preview" id="wa-preview" readonly '
        'aria-label="Pratinjau pesan WhatsApp"></textarea>'
        '<p class="catatan" id="wa-copy-status" role="status" aria-live="polite"></p>'
        "</div>"
        '<div class="modal-foot">'
        f'<button type="button" class="btn btn-primary" id="wa-copy-btn">{IKON_SALIN} Salin teks WhatsApp</button>'
        "</div>"
        "</div></div>"
        '<div class="matriks-tip" id="matriks-tip" role="tooltip" hidden></div>'
    )


def render(
    judul: str,
    isi: str,
    topbar_html: str,
    sidebar_html: str = "",
    overlays_html: str = "",
    scripts_html: str = "",
) -> str:
    css_href = asset_url("app.css")
    return (
        f'<!doctype html><html lang="id"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<link rel="icon" type="image/svg+xml" href="{FAVICON_DATA}">'
        f"<title>{esc(judul)}</title>"
        f"{ANTI_FOUC_HEAD}"
        f'<link rel="stylesheet" href="{css_href}">'
        f"</head><body>{ANTI_FOUC_BODY}"
        f'<div class="app-shell">{sidebar_html}'
        f'<div class="app-main">{topbar_html}'
        f'<main class="content-wrap">{isi}</main>'
        f"</div></div>"
        f"{overlays_html}{scripts_html}</body></html>"
    )


def pita_24_jam(
    imei: str,
    jam: list[str],
    nilai: dict[tuple[str, str], float | None],
    hujan_mm: float,
    aturan: AturanAmbang | None = None,
) -> str:
    """Pita 24 ruas warna zona untuk layar HP agar tren 24 jam tetap terbaca."""
    hitung = {"kering": 0, "ideal": 0, "dangkal": 0, "kosong": 0}
    ruas: list[str] = []
    for h in jam:
        z = zona(nilai.get((imei, h)), aturan)
        hitung[z] += 1
        ruas.append(f'<span class="{z}"></span>')
    bagian = [
        f"{hitung[k]} {NAMA_ZONA[k].lower()}"
        for k in ("kering", "dangkal", "ideal", "kosong")
        if hitung[k]
    ]
    ringkas = "24 jam: " + ", ".join(bagian)
    if hujan_mm > 0:
        ringkas += f" · hujan {num(hujan_mm)} mm"
    return (
        f'<div class="pita-24" role="img" aria-label="{esc(ringkas)}">'
        f'{"".join(ruas)}</div><span class="pita-ket">{esc(ringkas)}</span>'
    )


def _stacked_bar_html(segments: list[tuple[str, int, str]], total: int) -> str:
    if total <= 0:
        return '<span class="sb-seg sb-muted" style="width:100%" title="Belum ada alat"></span>'
    pcts = persen_bulat([count for _, count, _ in segments])
    out: list[str] = []
    for (label, count, cls), pct_bulat in zip(segments, pcts):
        if count <= 0:
            continue
        pct = (count / total) * 100.0
        pct_label = f"{pct_bulat}%"
        teks = pct_label if pct >= 12 else ""
        out.append(
            f'<span class="sb-seg {cls}" style="width:{pct:.2f}%" '
            f'title="{esc(f"{label}: {count} alat ({pct_label})")}">{teks}</span>'
        )
    return "".join(out)


def blok_perlu_dicek(
    daftar: list[dict[str, Any]],
    total: int,
    area: str,
    pt: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> tuple[str, str]:
    if not daftar:
        return (
            f'<p class="aman-bar"><i class="dot dot-ok" aria-hidden="true"></i>'
            f"Semua {total} alat aktif dan baterai normal.</p>",
            "",
        )
    baris: list[str] = []
    for d in daftar:
        s = d["s"]
        kritis = any(kelas == "s-tidak" for _, kelas, _, _, _ in d["masalah"])
        titik = "dot-danger" if kritis else "dot-warn"
        lencana = "".join(
            f'<span class="tag {kelas}">{esc(teks)}</span>'
            for teks, kelas, _, _, _ in d["masalah"]
        )
        waktu = next((m[2] for m in d["masalah"] if m[2]), "")
        sejak = next((m[3] for m in d["masalah"] if m[3]), waktu)
        ket = (
            f"terakhir kirim <time>{esc(waktu)}</time>"
            if waktu
            else "belum ada data di arsip"
        )
        if sejak and sejak != waktu:
            ket += f" · sejak <time>{esc(sejak)}</time>"
        z = zona(s["nilai_terakhir"], aturan)
        tmat_ket = (
            f'TMAT <span class="angka">{num(s["nilai_terakhir"])} cm</span> ({NAMA_ZONA[z]})'
            if s["nilai_terakhir"] is not None
            else "TMAT kosong"
        )
        lokasi = " · ".join(
            x for x in (s["pt"], s["region"], (s["uplink_mode"] or "").upper()) if x
        )
        tautan_netra = f"{_netra_single_base()}{s['imei']}"
        detail_href = f"/stasiun/{esc(s['imei'])}{qs(area=area, pt=pt)}"
        baris.append(
            f'<li class="isu-item">'
            f'<div class="isu-main"><div class="isu-top">'
            f'<button type="button" class="isu-nama" data-open-drawer="{esc(s["imei"])}">'
            f'<i class="dot {titik}" aria-hidden="true"></i>{esc(s["name"])}</button>'
            f"{lencana}</div>"
            f'<p class="isu-meta">{esc(lokasi)} · {tmat_ket} · {ket}</p></div>'
            f'<div class="isu-actions">'
            f'<a class="btn btn-sm btn-ghost" href="{detail_href}">Detail</a>'
            f'<a class="btn btn-sm btn-ghost" href="{esc(tautan_netra)}" '
            f'target="_blank" rel="noopener noreferrer">Netra360 {IKON_LUAR}</a>'
            f"</div></li>"
        )
    teks = teks_whatsapp(daftar, total, area, pt, sekarang, "semua", aturan)
    return f'<ul class="isu-list">{"".join(baris)}</ul>', teks


def halaman_matriks(
    conn: sqlite3.Connection,
    area: str,
    pt: str,
    hanya_masalah: bool,
    sekarang: datetime | None = None,
    aturan: AturanAmbang | None = None,
    payload: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    if payload is None:
        payload = build_matriks_payload(conn, sekarang, a)
    jam: list[str] = payload["jam"]
    stations_all: list[dict[str, Any]] = payload["stations"]
    if not jam or not stations_all:
        return (
            '<section class="seksi"><p class="kosong-panel">Data arsip belum tersedia. '
            "Hubungi admin bila kondisi ini berulang.</p></section>",
            "Arsip masih kosong",
            "Arsip TMAT per jam",
        )

    area_list: list[str] = payload["area_list"]
    semua_pt: list[str] = payload["pt_list"]
    lingkup = [
        s
        for s in stations_all
        if (not area or s["region"] == area) and (not pt or s["pt"] == pt)
    ]
    daftar_perlu = [
        {
            "s": {
                **s,
                "nilai_terakhir": s["tmat_cm"],
                "uplink_mode": s["uplink"],
            },
            "masalah": [
                (m["teks"], m["kelas"], m["waktu"], m["sejak"], m["sejak_iso"])
                for m in s["masalah"]
            ],
        }
        for s in lingkup
        if s["perlu_dicek"]
    ]
    tampil = [s for s in lingkup if s["perlu_dicek"]] if hanya_masalah else lingkup

    nilai: dict[tuple[str, str], float | None] = {}
    for s in lingkup:
        imei_s = s["imei"]
        for c in s.get("cells") or []:
            nilai[(imei_s, c["h"])] = c["t"]

    total = len(lingkup)
    c_aktif = 0
    c_lambat = 0
    c_tidak = 0
    c_kosong_data = 0
    c_bat_lemah = 0
    c_ideal = 0
    c_kering = 0
    c_dangkal = 0
    c_zona_kosong = 0
    c_hujan = 0
    uplink_set: set[str] = set()

    for s in stations_all:
        if s["uplink"]:
            uplink_set.add(str(s["uplink"]).upper())

    for s in lingkup:
        st_lbl = s["status"]
        if st_lbl == "Aktif":
            c_aktif += 1
        elif st_lbl == "Terlambat":
            c_lambat += 1
        elif st_lbl == "Tidak kirim":
            c_tidak += 1
        else:
            c_kosong_data += 1
        if s["batt_kelas"] == "s-tidak":
            c_bat_lemah += 1
        z = s["zona"]
        if z == "ideal":
            c_ideal += 1
        elif z == "kering":
            c_kering += 1
        elif z == "dangkal":
            c_dangkal += 1
        else:
            c_zona_kosong += 1
        if (s.get("hujan_24") or 0.0) > 0:
            c_hujan += 1

    jumlah_masalah = len(daftar_perlu)

    p_aktif, p_lambat, p_tidak, p_kosong_data = persen_bulat(
        [c_aktif, c_lambat, c_tidak, c_kosong_data]
    )
    p_ideal, p_kering, p_dangkal, p_zona_kosong = persen_bulat(
        [c_ideal, c_kering, c_dangkal, c_zona_kosong]
    )
    total_pct_label = "100%" if total > 0 else "0%"

    bar_status_html = _stacked_bar_html(
        [
            ("Aktif", c_aktif, "sb-ok"),
            ("Terlambat", c_lambat, "sb-warn"),
            ("Tidak kirim", c_tidak, "sb-danger"),
            ("Tidak ada data", c_kosong_data, "sb-muted"),
        ],
        total,
    )
    bar_zona_html = _stacked_bar_html(
        [
            ("Ideal", c_ideal, "sb-ideal"),
            ("Kering", c_kering, "sb-dry"),
            ("Sangat dangkal", c_dangkal, "sb-wet"),
            ("Tanpa angka", c_zona_kosong, "sb-muted"),
        ],
        total,
    )

    tautan_xlsx = "/unduh/matriks.xlsx" + qs(
        area=area, pt=pt, masalah="1" if hanya_masalah else ""
    )
    latest_label = payload["latest_label"] or label_lengkap(jam[-1])
    area_text = "Kalimantan Barat dan Riau"
    if pt:
        area_text = f"PT {pt} ({area})" if area else f"PT {pt}"
    elif area:
        area_text = area
    kesegaran = payload.get("kesegaran") or {}
    if kesegaran.get("segar", True):
        fresh_cls = "live-badge"
        fresh_dot = "dot dot-ok"
        fresh_txt = "Data terbaru"
        fresh_title = ""
    elif kesegaran.get("run_status") and str(kesegaran.get("run_status")).lower() != "ok":
        fresh_cls = "live-badge is-danger"
        fresh_dot = "dot dot-danger"
        fresh_txt = "Arsip perlu dicek"
        fresh_title = f' title="{esc(kesegaran.get("alasan") or "")}"'
    else:
        fresh_cls = "live-badge is-warn"
        fresh_dot = "dot dot-warn"
        fresh_txt = "Data belum diperbarui"
        fresh_title = f' title="{esc(kesegaran.get("alasan") or "")}"'

    page_head = (
        '<section class="page-head">'
        '<div class="page-head-main">'
        '<div class="page-title-row">'
        "<h1>Arsip TMAT per jam</h1>"
        f'<span class="{fresh_cls}" id="badge-freshness"{fresh_title}>'
        f'<i class="{fresh_dot}" aria-hidden="true"></i>{esc(fresh_txt)}</span>'
        "</div>"
        f'<p class="page-subtitle" id="page-subtitle"><span class="angka">{len(tampil)} alat</span> · '
        f'<span class="angka">{esc(latest_label)}</span> · {esc(area_text)}</p>'
        "</div>"
        '<div class="page-head-actions">'
        f'<button type="button" class="btn btn-primary" id="btn-buka-wa">{IKON_WA} Pesan WhatsApp</button>'
        f'<a class="btn" id="btn-unduh-xlsx" href="{tautan_xlsx}">{IKON_UNDUH} Unduh Excel</a>'
        "</div>"
        "</section>"
    )

    bat_lemah_batas = num(a.baterai_lemah_maks, 0)
    kering_batas = num(a.tmat_kering_batas, 0)
    dangkal_batas = num(a.tmat_dangkal_batas, 0)

    overview_grid = (
        '<section class="overview-grid" aria-label="Ringkasan kondisi alat">'
        '<article class="card" id="card-status-alat">'
        '<div class="card-head">'
        '<div><h2 class="card-title">Status pengiriman</h2>'
        '<p class="card-sub">Klik baris untuk menyaring matriks.</p></div>'
        '<div class="card-kpi">'
        f'<span class="kpi-num" id="metric-aktif-ratio">{c_aktif}/{total}</span>'
        '<span class="kpi-sub">alat aktif</span>'
        "</div></div>"
        f'<div class="stacked-bar" id="bar-status-alat" role="img" '
        f'aria-label="Sebaran status pengiriman alat">{bar_status_html}</div>'
        '<div class="dist-rows">'
        '<button type="button" class="dist-row" data-quick-status="Aktif" aria-pressed="false">'
        '<i class="dot dot-ok" aria-hidden="true"></i>'
        '<span class="dist-label">Aktif</span>'
        f'<span class="dist-val">{c_aktif}</span><span class="dist-pct">{p_aktif}%</span></button>'
        '<button type="button" class="dist-row" data-quick-status="Terlambat" aria-pressed="false">'
        '<i class="dot dot-warn" aria-hidden="true"></i>'
        '<span class="dist-label">Terlambat</span>'
        f'<span class="dist-val">{c_lambat}</span><span class="dist-pct">{p_lambat}%</span></button>'
        '<button type="button" class="dist-row" data-quick-status="Tidak kirim" aria-pressed="false">'
        '<i class="dot dot-danger" aria-hidden="true"></i>'
        '<span class="dist-label">Tidak kirim</span>'
        f'<span class="dist-val">{c_tidak}</span><span class="dist-pct">{p_tidak}%</span></button>'
        '<button type="button" class="dist-row" data-quick-status="Tidak ada data" aria-pressed="false">'
        '<i class="dot" style="background:var(--border-strong)" aria-hidden="true"></i>'
        '<span class="dist-label">Tidak ada data</span>'
        f'<span class="dist-val">{c_kosong_data}</span><span class="dist-pct">{p_kosong_data}%</span></button>'
        '<div class="dist-total" data-dist-total="status">'
        '<span class="dist-label">Total</span>'
        f'<span class="dist-val">{total}</span>'
        f'<span class="dist-pct">{total_pct_label}</span></div>'
        "</div>"
        '<div class="dist-extra">'
        '<p class="dist-extra-title">Filter tambahan (di luar total di atas)</p>'
        f'<button type="button" class="dist-row{" is-active" if hanya_masalah else ""}" '
        f'data-quick-masalah="1" aria-pressed="{"true" if hanya_masalah else "false"}">'
        '<i class="dot dot-danger" aria-hidden="true"></i>'
        '<span class="dist-label">Perlu dicek (kirim dan baterai lemah)</span>'
        f'<span class="dist-val" id="metric-perlu-dicek">{jumlah_masalah}</span>'
        '<span class="dist-unit">alat</span></button>'
        '<button type="button" class="dist-row" data-quick-baterai="1" aria-pressed="false">'
        '<i class="dot dot-warn" aria-hidden="true"></i>'
        f'<span class="dist-label">Baterai lemah (&le; {bat_lemah_batas}%)</span>'
        f'<span class="dist-val" id="metric-baterai-lemah">{c_bat_lemah}</span>'
        '<span class="dist-unit">alat</span></button>'
        "</div></article>"
        '<article class="card" id="card-kondisi-gambut">'
        '<div class="card-head">'
        '<div><h2 class="card-title">Kondisi gambut (KPN)</h2>'
        '<p class="card-sub">Berdasarkan pembacaan TMAT terakhir.</p></div>'
        '<div class="card-kpi">'
        f'<span class="kpi-num" id="metric-hujan">{c_hujan}</span>'
        '<span class="kpi-sub">alat hujan 24 jam</span>'
        "</div></div>"
        f'<div class="stacked-bar" id="bar-zona-kpn" role="img" '
        f'aria-label="Sebaran zona kedalaman TMAT">{bar_zona_html}</div>'
        '<div class="dist-rows">'
        '<button type="button" class="dist-row" data-quick-zona="ideal" aria-pressed="false">'
        '<i class="sw sw-ideal" aria-hidden="true"></i>'
        f'<span class="dist-label">Ideal ({kering_batas} sampai {dangkal_batas} cm)</span>'
        f'<span class="dist-val">{c_ideal}</span><span class="dist-pct">{p_ideal}%</span></button>'
        '<button type="button" class="dist-row" data-quick-zona="kering" aria-pressed="false">'
        '<i class="sw sw-dry" aria-hidden="true"></i>'
        f'<span class="dist-label">Zona kering (&lt; {kering_batas} cm)</span>'
        f'<span class="dist-val">{c_kering}</span><span class="dist-pct">{p_kering}%</span></button>'
        '<button type="button" class="dist-row" data-quick-zona="dangkal" aria-pressed="false">'
        '<i class="sw sw-wet" aria-hidden="true"></i>'
        f'<span class="dist-label">Sangat dangkal (&gt; {dangkal_batas} cm)</span>'
        f'<span class="dist-val">{c_dangkal}</span><span class="dist-pct">{p_dangkal}%</span></button>'
        '<button type="button" class="dist-row" data-quick-zona="kosong" aria-pressed="false">'
        '<i class="dot" style="background:var(--border-strong)" aria-hidden="true"></i>'
        '<span class="dist-label">Tanpa angka</span>'
        f'<span class="dist-val">{c_zona_kosong}</span><span class="dist-pct">{p_zona_kosong}%</span></button>'
        '<div class="dist-total" data-dist-total="zona">'
        '<span class="dist-label">Total</span>'
        f'<span class="dist-val">{total}</span>'
        f'<span class="dist-pct">{total_pct_label}</span></div>'
        "</div>"
        "</article></section>"
    )

    blok, _teks_wa = blok_perlu_dicek(daftar_perlu, total, area, pt, sekarang, a)
    cnt_kelas = " is-kritis" if jumlah_masalah > 0 else ""

    chip_area = "".join(
        f'<a href="/{qs(area=k, pt=pt, masalah="1" if hanya_masalah else "")}"'
        f' data-area="{esc(k)}"'
        f' class="{"is-active" if k == area else ""}"'
        f'{" aria-current=page" if k == area else ""}>{esc(k or "Semua area")}</a>'
        for k in [""] + area_list
    )
    opt_pt = "".join(
        f'<option value="{esc(k)}"{" selected" if k == pt else ""}>'
        f"{esc(k) if k else 'Semua PT'}</option>"
        for k in [""] + semua_pt
    )
    opt_uplink = "".join(
        f'<option value="{esc(u)}">{esc(u)}</option>' for u in sorted(uplink_set)
    )
    filter_bar = (
        '<div class="filter-bar" role="search" aria-label="Saring matriks">'
        f'<div class="search-box">{IKON_CARI}'
        '<input type="search" id="filter-search" placeholder="Cari alat, PT, estate, IMEI..." '
        'autocomplete="off" aria-label="Cari alat"></div>'
        f'<span class="seg" id="filter-area" role="group" aria-label="Area">{chip_area}</span>'
        f'<select class="select" id="filter-pt" aria-label="Pilih PT">{opt_pt}</select>'
        '<select class="select" id="filter-status" aria-label="Pilih status pengiriman">'
        '<option value="">Semua status</option>'
        '<option value="Aktif">Aktif</option>'
        '<option value="Terlambat">Terlambat</option>'
        '<option value="Tidak kirim">Tidak kirim</option>'
        '<option value="Tidak ada data">Tidak ada data</option>'
        "</select>"
        '<select class="select" id="filter-zona" aria-label="Pilih zona TMAT">'
        '<option value="">Semua zona</option>'
        '<option value="kering">Kering</option>'
        '<option value="ideal">Ideal</option>'
        '<option value="dangkal">Sangat dangkal</option>'
        '<option value="kosong">Tanpa angka</option>'
        "</select>"
        '<select class="select" id="filter-uplink" aria-label="Pilih sambungan">'
        f'<option value="">Semua sambungan</option>{opt_uplink}</select>'
        '<select class="select" id="filter-sort" aria-label="Urutkan alat">'
        '<option value="default">Urut per PT</option>'
        '<option value="nama">Nama A sampai Z</option>'
        '<option value="status">Status pengiriman</option>'
        '<option value="tmat-asc">TMAT terkering dulu</option>'
        '<option value="tmat-desc">TMAT tertinggi dulu</option>'
        '<option value="baterai-asc">Baterai terendah dulu</option>'
        '<option value="rtt-desc">Jaringan terlambat dulu</option>'
        "</select>"
        f'<button type="button" class="chip-btn{" is-active" if hanya_masalah else ""}" '
        f'id="btn-hanya-masalah" aria-pressed="{"true" if hanya_masalah else "false"}">'
        f"{IKON_FILTER} Hanya perlu dicek</button>"
        '<button type="button" class="chip-btn" data-filter-perhatian="baterai-waspada" '
        'aria-pressed="false">Baterai waspada</button>'
        '<button type="button" class="chip-btn" data-filter-perhatian="sinyal-lemah" '
        'aria-pressed="false">Sinyal lemah</button>'
        f'<button type="button" class="btn btn-ghost btn-sm" id="btn-reset-filter" '
        f'{"disabled aria-disabled=\"true\"" if not (area or pt or hanya_masalah) else ""}>'
        f"{IKON_RESET} Hapus filter</button>"
        "</div>"
    )

    kepala_band = "".join(
        f'<th class="jam" colspan="{n}">{esc(t)}</th>' for t, n in label_band(jam)
    )
    batas_hari = {
        i
        for i, h in enumerate(jam)
        if i == 0 or label_tanggal(h) != label_tanggal(jam[i - 1])
    }
    kepala_jam = "".join(
        f'<th class="jam{" hari-baru" if i in batas_hari else ""}">{label_jam(h)}</th>'
        for i, h in enumerate(jam)
    )

    baris: list[str] = []
    grup_sekarang = None
    for s in tampil:
        if s["pt"] != grup_sekarang:
            grup_sekarang = s["pt"]
            baris.append(
                f'<tr class="grup"><th colspan="{len(jam) + 5}" scope="rowgroup">'
                f"PT {esc(grup_sekarang or 'Tanpa PT')}</th></tr>"
            )
        status = s["status"]
        lama = s["lama"]
        kelas = s["status_kelas"]
        label_b = s["batt_label"]
        kelas_b = s["batt_kelas"]
        label_s = s["sinyal_label"]
        kelas_s = s["sinyal_kelas"]
        z = s["zona"]
        up = (s["uplink"] or "").upper() or "Sambungan tidak tercatat"
        if s["terakhir"] and s["tmat_cm"] is not None:
            ket = f"<b>{esc(up)}</b> · {NAMA_ZONA[z]} · {esc(s['terakhir_jam'])}&nbsp;WIB"
        elif s["terakhir"]:
            ket = f"<b>{esc(up)}</b> · angka kosong · {esc(s['terakhir_jam'])}&nbsp;WIB"
        else:
            ket = f"<b>{esc(up)}</b> · belum pernah kirim"

        perhatian_list = s["perhatian"]
        perhatian_html = (
            '<span class="perhatian-row">'
            + "".join(
                f'<span class="tag tag-info" title="{esc("Sejak " + p["sejak"] if p["sejak"] else p["teks"])}">{esc(p["teks"])}</span>'
                for p in perhatian_list
            )
            + "</span>"
            if perhatian_list
            else ""
        )

        sel = "".join(
            f'<td class="jam v {zona(nilai.get((s["imei"], h)), a)}'
            f'{" hari-baru" if i in batas_hari else ""}" '
            f'tabindex="0" data-imei="{esc(s["imei"])}" data-h="{esc(h)}">'
            f"{num(nilai.get((s['imei'], h)))}</td>"
            for i, h in enumerate(jam)
        )
        pita = pita_24_jam(s["imei"], jam, nilai, s.get("hujan_24") or 0.0, a)

        sel_status = (
            f'<span class="st-tenang"><i class="dot dot-ok" aria-hidden="true"></i>{esc(status)}</span>'
            if kelas == "s-aktif"
            else f'<span class="tag {kelas}">{esc(status)}</span>'
        )
        sel_baterai = (
            f'<span class="val-tenang">{num(s["batt_soc"], 0)}%</span><span class="sub-val">{esc(label_b)}</span>'
            if kelas_b in ("s-aktif", "")
            else f'<span class="tag {kelas_b}">{num(s["batt_soc"], 0)}%</span><span class="sub-val">{esc(label_b)}</span>'
        )
        sel_jaringan = (
            f'<span class="val-tenang">{num(s["rtt_ms"], 0)} ms</span><span class="sub-val">{esc(label_s)}</span>'
            if kelas_s in ("s-aktif", "")
            else f'<span class="tag {kelas_s}">{num(s["rtt_ms"], 0)} ms</span><span class="sub-val">{esc(label_s)}</span>'
        )
        baris.append(
            f'<tr class="baris-alat">'
            f'<th class="alat" scope="row">'
            f'<a class="nama" href="/stasiun/{esc(s["imei"])}{qs(area=area, pt=pt)}" '
            f'data-open-drawer="{esc(s["imei"])}">{esc(s["name"])}</a>'
            f'<span class="lokasi">{ket}</span>{perhatian_html}</th>'
            f'<td class="status">{sel_status}<span class="sub-val">{esc(lama)}</span></td>'
            f'<td class="akhir v {z}" data-label="TMAT terakhir">{num(s["tmat_cm"])}</td>'
            f'<td class="baterai" data-label="Baterai">{sel_baterai}</td>'
            f'<td class="jaringan" data-label="Jaringan">{sel_jaringan}</td>'
            f'<td class="pita-sel">{pita}</td>'
            f"{sel}</tr>"
        )

    isi = f"""{page_head}
{overview_grid}
<section class="seksi" id="seksi-perlu-dicek">
<div class="kepala-bagian">
<div class="seksi-judul"><h2>Perlu dicek</h2><span class="cnt{cnt_kelas}" id="cnt-perlu-dicek">{jumlah_masalah}</span></div>
<div class="page-head-actions">
<button class="btn btn-sm btn-primary" type="button" id="btn-salin-wa-cepat">{IKON_SALIN} Salin teks WhatsApp</button>
<button class="btn btn-sm" type="button" id="btn-buka-wa-section">{IKON_WA} Pratinjau WhatsApp</button>
</div>
</div>
<p class="note">Alat yang terlambat atau berhenti mengirim, atau baterainya lemah (&le; {bat_lemah_batas}%).
Baterai waspada dan sinyal lemah tampil sebagai informasi pada tabel di bawah.</p>
<div id="list-perlu-dicek">{blok}</div>
</section>
<section class="seksi" id="seksi-matriks">
<div class="kepala-bagian">
<div class="seksi-judul"><h2>Semua alat dalam 24 jam terakhir</h2><span class="cnt" id="cnt-matriks">{len(tampil)}</span></div>
<div class="leg-kpn" aria-label="Keterangan zona kedalaman KPN">
<span class="leg-item"><i class="sw sw-dry" aria-hidden="true"></i>Kering &lt; {kering_batas} cm</span>
<span class="leg-item"><i class="sw sw-ideal" aria-hidden="true"></i>Ideal {kering_batas} sampai {dangkal_batas} cm</span>
<span class="leg-item"><i class="sw sw-wet" aria-hidden="true"></i>Sangat dangkal &gt; {dangkal_batas} cm</span>
</div>
</div>
{filter_bar}
<p class="note">Angka adalah TMAT dalam cm, nilai terakhir pada jam itu. Angka negatif berarti
muka air berada di bawah permukaan tanah. Klik atau arahkan kursor ke sel jam untuk rincian.</p>
<div class="scroll matriks-wrap"><table class="tabel-matriks" id="tabel-matriks">
<caption id="tabel-matriks-caption">Arsip TMAT per jam, 24 jam sampai {esc(latest_label)}. Angka dan warna zona selalu berpasangan.</caption>
<thead><tr><th class="alat" rowspan="2" scope="col">Alat</th>
<th class="status" rowspan="2" scope="col">Status</th>
<th class="akhir" rowspan="2" scope="col">Terakhir</th>
<th class="baterai" rowspan="2" scope="col">Baterai</th>
<th class="jaringan" rowspan="2" scope="col">Jaringan</th>{kepala_band}</tr>
<tr>{kepala_jam}</tr></thead>
<tbody id="tbody-matriks">{''.join(baris) or f'<tr><td colspan="{len(jam) + 5}" class="kosong-panel">Tidak ada alat yang cocok dengan filter ini.</td></tr>'}</tbody>
</table></div>
<p class="catatan">Kolom atau ruas paling kanan adalah jam terakhir yang sudah lengkap.
Pilih nama alat untuk membuka ringkasan cepat atau halaman detail.</p>
</section>
<footer class="kaki"><p>Sumber data dari datalab.netra360.id, diambil setiap jam pada menit ke-10.</p>
<p>Zona mengikuti ambang KPN: Kering di bawah {kering_batas} cm, Ideal {kering_batas} sampai {dangkal_batas} cm, Sangat dangkal di atas {dangkal_batas} cm.</p></footer>
<script id="data-matriks" type="application/json">{json_embed(payload)}</script>"""

    dateline = (
        f'<span class="angka">{len(tampil)} alat</span> · '
        f'<span class="angka">{esc(latest_label)}</span> · '
        f"{area_text}"
    )
    return isi, dateline, "Arsip TMAT per jam"


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rentang_hari(dari: str, sampai: str, hari: int = 14) -> tuple[str, str, str, str]:
    """Rentang tanggal WIB, bawaan 14 hari terakhir sampai hari ini."""
    hari_ini = datetime.now(WIB).date()
    try:
        d = (
            datetime.strptime(dari, "%Y-%m-%d").date()
            if dari
            else hari_ini - timedelta(days=hari - 1)
        )
    except ValueError:
        d = hari_ini - timedelta(days=hari - 1)
    try:
        s = datetime.strptime(sampai, "%Y-%m-%d").date() if sampai else hari_ini
    except ValueError:
        s = hari_ini
    if s < d:
        d, s = s, d
    if (s - d).days > 60:
        d = s - timedelta(days=60)
    mulai = datetime(d.year, d.month, d.day, tzinfo=WIB)
    akhir = datetime(s.year, s.month, s.day, tzinfo=WIB) + timedelta(days=1)
    return iso_utc(mulai), iso_utc(akhir), d.isoformat(), s.isoformat()


def urutkan_baris(
    rows: list[sqlite3.Row], kunci: str, arah: str
) -> list[sqlite3.Row]:
    kolom = URUT_KOLOM.get(kunci, "hour_iso")
    turun = arah == "desc"
    isi = [r for r in rows if r[kolom] is not None]
    kosong = [r for r in rows if r[kolom] is None]
    isi.sort(key=lambda r: r[kolom], reverse=turun)
    return isi + kosong


def halaman_stasiun(
    conn: sqlite3.Connection,
    imei: str,
    area: str,
    pt: str,
    sekarang: datetime | None = None,
    dari: str = "",
    sampai: str = "",
    urut: str = "waktu",
    arah: str = "desc",
    hal: int = 1,
    per: int = 50,
    aturan: AturanAmbang | None = None,
) -> tuple[str, str, str] | None:
    sekarang = sekarang or datetime.now(timezone.utc)
    a = aturan if aturan is not None else muat_aturan()
    s = muat_satu_stasiun(conn, imei)
    if s is None:
        return None

    status, lama, kelas = status_pengiriman(s["terakhir"], sekarang, a)
    masalah_list = masalah_alat(conn, s, sekarang, a)
    perhatian_list = indikator_perhatian(conn, s, a)

    dari_iso, sampai_iso, dari_s, sampai_s = rentang_hari(dari, sampai)
    rentang_eyd = f"{label_tanggal_iso(dari_s)} sampai {label_tanggal_iso(sampai_s)}"
    rows = conn.execute(
        """SELECT hour_iso, tmat_cm, rain_mm, soil_pct, batt_soc, batt_v,
                  batt_cur, batt_temp, rtt_ms, uplink_mode, sat
           FROM reading
           WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
           ORDER BY hour_iso""",
        (imei, dari_iso, sampai_iso),
    ).fetchall()

    kembali = "/" + qs(area=area, pt=pt)
    bagian: list[str] = []
    for x in (s["pt"], s["estate"], s["block"]):
        if x and x != "-" and (not bagian or bagian[-1] != x):
            bagian.append(x)
    lokasi = " · ".join(bagian)
    tautan = f"{_netra_single_base()}{imei}"
    up = (s["uplink_mode"] or "").upper()
    dateline_alat = (
        f"{esc(lokasi)} · {esc(s['region'] or '-')} · "
        f'<span class="angka">{esc(s["imei"])}</span>'
        + (f" · {esc(up)}" if up else "")
    )

    hari_ini = datetime.now(WIB).date()
    preset_items = []
    for n in (3, 7, 14, 30):
        p_dari = (hari_ini - timedelta(days=n - 1)).isoformat()
        p_sampai = hari_ini.isoformat()
        aktif = (
            ' aria-current="page"'
            if (dari_s == p_dari and sampai_s == p_sampai)
            else ""
        )
        preset_items.append(
            f'<a href="/stasiun/{esc(imei)}'
            f'{qs(area=area, pt=pt, dari=p_dari, sampai=p_sampai)}"{aktif}>'
            f"{n} hari</a>"
        )
    form_rentang = (
        f'<form class="filter-bar" method="get" action="/stasiun/{esc(imei)}">'
        f'<input type="hidden" name="pt" value="{esc(pt)}">'
        f'<input type="hidden" name="area" value="{esc(area)}">'
        f'<span class="seg" role="group" aria-label="Preset rentang">{"".join(preset_items)}</span>'
        f'<input class="tanggal" type="date" name="dari" value="{dari_s}" aria-label="Dari tanggal">'
        f'<input class="tanggal" type="date" name="sampai" value="{sampai_s}" aria-label="Sampai tanggal">'
        '<button class="btn btn-primary" type="submit">Terapkan</button>'
        "</form>"
    )

    ada_masalah_kirim = any(
        kategori_masalah(t) == "tidak-upload" for t, _, _, _, _ in masalah_list
    )
    if kelas == "s-aktif":
        status_chip = f'<span class="st-tenang"><i class="dot dot-ok" aria-hidden="true"></i>{esc(status)}</span>'
    elif not ada_masalah_kirim:
        status_chip = f'<span class="tag {kelas}">{esc(status)}</span>'
    else:
        status_chip = ""
    badge_extra = "".join(
        f'<span class="tag {k}">{esc(t)}</span>' for t, k, _, _, _ in masalah_list
    ) + "".join(
        f'<span class="tag tag-info">{esc(t)}</span>' for t, _, _, _, _ in perhatian_list
    )

    head_stasiun = (
        '<section class="page-head">'
        '<div class="page-head-main">'
        '<div class="page-title-row">'
        f"<h1>{esc(s['name'])}</h1>"
        f"{status_chip}{badge_extra}"
        "</div>"
        f'<p class="page-subtitle">{dateline_alat}</p>'
        "</div>"
        '<div class="page-head-actions">'
        f'<a class="btn" href="{kembali}">{IKON_KEMBALI} Semua alat</a>'
        f'<a class="btn" href="{esc(tautan)}" rel="noopener noreferrer" target="_blank">Buka Netra360 {IKON_LUAR}</a>'
        "</div></section>"
    )

    batt_soc_t = s["batt_soc"]
    batt_v_t = s["batt_v"]
    batt_temp_t = s["batt_temp"]
    rtt_ms_t = s["rtt_ms"]
    rain_t = s["rain_mm"] if s["rain_mm"] is not None else (rows[-1]["rain_mm"] if rows else None)
    uplink_t = s["uplink_mode"] or (rows[-1]["uplink_mode"] if rows else "") or ""
    label_b, _kelas_b = status_baterai(batt_soc_t, a)
    label_s, _kelas_s = status_sinyal(rtt_ms_t, a)
    mode = (uplink_t or "tidak tercatat").upper()

    sorot_grid = f"""<dl class="sorot-grid">
<div><dt>TMAT terakhir</dt><dd>{num(s['nilai_terakhir'])} cm<small>{NAMA_ZONA[zona(s['nilai_terakhir'], a)]} · {num(rain_t)} mm hujan</small></dd></div>
<div><dt>Terakhir kirim</dt><dd>{esc(lama)}<small>{esc(label_lengkap(s['terakhir']) if s['terakhir'] else 'Belum ada data TMAT di arsip')}</small></dd></div>
<div><dt>Baterai</dt><dd>{num(batt_soc_t, 0)}%<small>{esc(label_b)} · {num(batt_v_t, 2)} V · {num(batt_temp_t, 1)} °C</small></dd></div>
<div><dt>Jaringan</dt><dd>{num(rtt_ms_t, 0)} ms<small>{esc(label_s)} · sambungan {esc(mode)}</small></dd></div>
</dl>"""

    if not rows:
        awal = conn.execute("SELECT MIN(hour_iso) AS h FROM reading").fetchone()["h"]
        tombol_lompat = ""
        if s["terakhir"]:
            t_akhir = wib(s["terakhir"]).date()
            t_awal = t_akhir - timedelta(days=13)
            lompat_href = f"/stasiun/{esc(imei)}{qs(area=area, pt=pt, dari=t_awal.isoformat(), sampai=t_akhir.isoformat())}"
            tombol_lompat = (
                f'<p><a class="btn btn-primary" href="{lompat_href}">'
                "Lihat 14 hari terakhir saat alat aktif</a></p>"
            )
        isi = f"""{head_stasiun}
{sorot_grid}
{form_rentang}
<section class="card seksi">
<h2>Ringkasan perangkat</h2>
<p class="note">Belum ada data pada rentang {esc(rentang_eyd)}.
Arsip menyimpan data mulai {label_lengkap(awal) if awal else '-'}.</p>
{tombol_lompat}
</section>
<footer class="kaki"><p>Sumber data dari datalab.netra360.id.</p></footer>"""
        return isi, dateline_alat, f"{s['name']} · Arsip TMAT"

    data_grafik = [
        [
            int(parse_hour(r["hour_iso"]).timestamp() * 1000),
            r["tmat_cm"],
            r["rain_mm"],
            r["soil_pct"],
            r["batt_soc"],
            r["batt_v"],
            r["batt_temp"],
            r["rtt_ms"],
            r["uplink_mode"],
            r["sat"],
        ]
        for r in rows
    ]
    meta_grafik = {
        "aturan": a.ke_dict(),
        "station": {
            "imei": s["imei"],
            "name": s["name"],
            "region": s["region"] or "",
            "pt": s["pt"] or "",
            "estate": s["estate"] or "",
            "block": s["block"] or "",
            "uplink": uplink_t,
            "netra_url": tautan,
        },
        "rentang": {
            "dari": dari_s,
            "sampai": sampai_s,
            "label": rentang_eyd,
        },
    }

    grafik = (
        '<div class="grafik-wrap">'
        '<figure class="grafik">'
        f'<div class="grafik-identitas"><b id="grafik-nama">{esc(s["name"])}</b>'
        f'<span id="grafik-rentang">{esc(rentang_eyd)}</span></div>'
        '<figcaption class="grafik-kepala">'
        '<span class="legenda-series">'
        '<label class="leg-tmat"><input type="checkbox" data-serie="tmat" checked> TMAT (cm)</label>'
        '<label class="leg-tanah"><input type="checkbox" data-serie="soil" checked> Kelembapan tanah (%)</label>'
        '<label class="leg-hujan"><input type="checkbox" data-serie="rain" checked> Curah hujan (mm)</label>'
        "</span>"
        '<span class="grafik-tombol">'
        f'<button class="btn btn-primary btn-sm" type="button" id="grafik-salin">{IKON_SALIN} Salin gambar</button>'
        '<button class="btn btn-sm" type="button" id="grafik-reset">Kembalikan tampilan</button>'
        "</span>"
        "</figcaption>"
        '<svg id="grafik-tmat" class="plot" role="img" '
        'aria-label="Grafik TMAT, kelembapan tanah, dan curah hujan per jam"></svg>'
        '<div id="grafik-tip" class="grafik-tip" hidden></div>'
        '<p class="catatan" id="grafik-info"></p>'
        '<p class="catatan" id="grafik-status" role="status" aria-live="polite"></p>'
        "</figure></div>"
        f'<script id="data-grafik" type="application/json">{json_embed(data_grafik)}</script>'
        f'<script id="meta-grafik" type="application/json">{json_embed(meta_grafik)}</script>'
    )

    urut = urut if urut in URUT_KOLOM else "waktu"
    arah = "asc" if arah == "asc" else "desc"
    per = per if per in (25, 50, 100) else 50
    terurut = urutkan_baris(rows, urut, arah)
    jumlah = len(terurut)
    halaman = max(1, min((jumlah + per - 1) // per or 1, hal))
    potong = terurut[(halaman - 1) * per : halaman * per]

    def tautan_tabel(**ubah: object) -> str:
        dasar: dict[str, object] = {
            "area": area,
            "pt": pt,
            "dari": dari_s,
            "sampai": sampai_s,
            "urut": urut,
            "arah": arah,
            "hal": halaman,
            "per": per,
        }
        dasar.update(ubah)
        return "/stasiun/" + esc(imei) + qs(**{k: str(v) for k, v in dasar.items()})

    kepala = "".join(
        f'<th scope="col">'
        f'<a href="{tautan_tabel(urut=k, arah=("asc" if (urut == k and arah == "desc") else "desc"), hal=1)}">'
        f"{judul}"
        f"{IKON_NAIK if urut == k and arah == 'asc' else IKON_TURUN if urut == k else ''}"
        "</a></th>"
        for k, judul, _ in KOLOM_TABEL
    )

    baris = "".join(
        f"<tr><th scope='row'>{label_lengkap(r['hour_iso'])}</th>"
        f"<td class='v {zona(r['tmat_cm'], a)}'>{num(r['tmat_cm'])}</td>"
        f"<td class='v'>{num(r['rain_mm'])}</td>"
        f"<td class='v'>{num(r['soil_pct'])}</td>"
        f"<td class='v'>{num(r['batt_soc'], 0)}</td>"
        f"<td class='v'>{num(r['rtt_ms'], 0)}</td>"
        f"<td class='v'>{num(r['sat'], 0)}</td></tr>"
        for r in potong
    )

    halaman_tautan = []
    if halaman > 1:
        halaman_tautan.append(
            f'<a class="btn btn-sm btn-kecil" href="{tautan_tabel(hal=halaman - 1)}">Sebelumnya</a>'
        )
    halaman_tautan.append(
        f'<span class="label">Halaman {halaman} dari {max(1, (jumlah + per - 1) // per)} · {jumlah} baris</span>'
    )
    if halaman * per < jumlah:
        halaman_tautan.append(
            f'<a class="btn btn-sm btn-kecil" href="{tautan_tabel(hal=halaman + 1)}">Berikutnya</a>'
        )
    per_tautan = "".join(
        f'<a class="btn btn-sm btn-kecil" href="{tautan_tabel(per=n, hal=1)}"'
        f'{" aria-current=page" if per == n else ""}>{n}</a>'
        for n in (25, 50, 100)
    )
    pager = (
        '<div class="pager">'
        + "".join(halaman_tautan)
        + '<span class="label">Baris per halaman</span>'
        + per_tautan
        + "</div>"
    )

    isi = f"""{head_stasiun}
{sorot_grid}
{form_rentang}
<section class="card seksi">
<div class="kepala-bagian">
<h2>Grafik per jam</h2>
<div class="chart-tabs" id="grafik-tabs" role="tablist" aria-label="Pilih jenis grafik">
<button type="button" role="tab" aria-selected="true" class="is-active" data-grafik-tab="tmat">TMAT &amp; hujan</button>
<button type="button" role="tab" aria-selected="false" data-grafik-tab="baterai">Baterai</button>
<button type="button" role="tab" aria-selected="false" data-grafik-tab="jaringan">Jaringan</button>
</div>
</div>
<p class="note" id="grafik-catatan">TMAT dan kelembapan tanah memakai panel atas, sedangkan curah hujan memakai
pita bawah dengan skala sendiri di sisi kanan luar. Seret atau gulir grafik untuk memperbesar, lalu klik dua kali untuk kembali.
Arahkan kursor atau ketuk grafik untuk melihat angka per jam. Garis putus menandakan data kosong.</p>
{grafik}
</section>
<section class="card seksi">
<div class="kepala-bagian">
<h2>Angka per jam</h2>
<a class="btn btn-sm" href="/unduh/stasiun/{esc(imei)}.xlsx{qs(dari=dari_s, sampai=sampai_s)}">{IKON_UNDUH} Unduh Excel</a>
</div>
{pager}
<p class="tabel-sub">{jumlah} baris dari {esc(rentang_eyd)}, waktu WIB.</p>
<div class="tabel-jam-wrap"><table class="tabel-jam" id="tabel-jam">
<caption class="sr-only">{jumlah} baris dari {esc(rentang_eyd)}, waktu WIB.</caption>
<thead><tr>{kepala}</tr></thead>
<tbody>{baris or '<tr><td colspan="7" class="kosong-panel">Tidak ada baris.</td></tr>'}</tbody>
</table></div>
<p class="catatan">Buka <a href="{esc(tautan)}" rel="noopener noreferrer"
target="_blank">tampilan baterai dan sinyal di Netra360</a> untuk data perangkat lengkap.</p>
</section>
<footer class="kaki"><p>Sumber data dari datalab.netra360.id.</p></footer>"""
    return isi, dateline_alat, f"{s['name']} · Arsip TMAT"


class ServerTMAT(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32


class Handler(BaseHTTPRequestHandler):
    db_path: Path = DEFAULT_DB
    server_version = "arsip-tmat/2.0"
    protocol_version = "HTTP/1.1"
    timeout = 15

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        q = parse_qs(url.query)
        area = (q.get("area", [""])[0] or "").strip()
        pt = (q.get("pt", [""])[0] or "").strip()
        masalah = q.get("masalah", ["0"])[0] == "1"
        q_cari = (q.get("q", [""])[0] or "").strip()
        status_f = (q.get("status", [""])[0] or "").strip()
        zona_f = (q.get("zona", [""])[0] or "").strip()
        uplink_f = (q.get("uplink", [""])[0] or "").strip()
        perhatian_f = (q.get("perhatian", [""])[0] or "").strip()
        sort_f = (q.get("sort", ["default"])[0] or "default").strip()

        dari = (q.get("dari", [""])[0] or "").strip()
        sampai = (q.get("sampai", [""])[0] or "").strip()
        urut = (q.get("urut", ["waktu"])[0] or "waktu").strip()
        arah = (q.get("arah", ["desc"])[0] or "desc").strip()
        try:
            hal = max(1, int(q.get("hal", ["1"])[0]))
        except ValueError:
            hal = 1
        try:
            per = int(q.get("per", ["50"])[0])
        except ValueError:
            per = 50
        try:
            hari = max(1, min(60, int(q.get("hari", ["14"])[0])))
        except ValueError:
            hari = 14

        if url.path.startswith("/assets/"):
            self.kirim_aset(url.path[len("/assets/") :], versioned=("v" in q))
            return

        aturan = muat_aturan()
        sekarang = datetime.now(timezone.utc)

        try:
            conn = open_db(self.db_path)
        except sqlite3.Error:
            if url.path == "/healthz":
                self.kirim_json(
                    503,
                    {
                        "ok": False,
                        "status": "db_error",
                        "error": "Arsip sedang tidak bisa dibuka.",
                    },
                )
                return
            if url.path.startswith("/api/"):
                self.kirim_json(503, {"error": "Arsip sedang tidak bisa dibuka."})
                return
            self.kirim(
                503,
                render(
                    "Arsip TMAT per jam",
                    '<section class="card seksi"><p class="kosong-panel">Arsip sedang tidak bisa dibuka. '
                    "Coba muat ulang beberapa menit lagi.</p></section>",
                    render_topbar("Arsip TMAT per jam", None, False),
                    render_sidebar([], {}, {}, {}, 0, "", "", False, False),
                    render_cmd_overlay(),
                    f'<script src="{asset_url("dashboard.js")}"></script>',
                ),
            )
            return

        try:
            if url.path == "/healthz":
                kesegaran = status_kesegaran_arsip(conn, sekarang, baca_batas_basi())
                station_count = conn.execute("SELECT COUNT(*) FROM station").fetchone()[0]
                strict = q.get("strict", ["0"])[0] == "1"
                kode = 503 if (strict and not kesegaran["segar"]) else 200
                self.kirim_json(
                    kode,
                    {
                        "ok": kesegaran["segar"] if strict else True,
                        "status": "ok" if kesegaran["segar"] else "stale",
                        "station_count": station_count,
                        **kesegaran,
                    },
                )
            elif url.path == "/api/matriks.json":
                self.kirim_json(200, build_matriks_payload(conn, sekarang, aturan))
            elif url.path.startswith("/api/stasiun/") and url.path.endswith(".json"):
                imei = url.path[len("/api/stasiun/") : -len(".json")].strip("/")
                payload = build_stasiun_payload(
                    conn, imei, dari=dari, sampai=sampai, hari=hari,
                    sekarang=sekarang, aturan=aturan,
                )
                if payload is None:
                    self.kirim_json(404, {"error": "Alat tidak ditemukan", "imei": imei})
                else:
                    self.kirim_json(200, payload)
            elif url.path == "/":
                payload = build_matriks_payload(conn, sekarang, aturan)
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = (
                    _sidebar_counts_from_payload(payload)
                )
                isi, _dateline, judul = halaman_matriks(
                    conn, area, pt, masalah, sekarang, aturan, payload=payload
                )
                self.kirim(
                    200,
                    render(
                        judul,
                        isi,
                        render_topbar("Ringkasan", None, show_sync=True),
                        render_sidebar(
                            stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                            area, pt, masalah, is_dashboard=True,
                        ),
                        render_dashboard_overlays() + render_cmd_overlay(),
                        f'<script src="{asset_url("dashboard.js")}"></script>',
                    ),
                )
            elif url.path.startswith("/unduh/stasiun/") and url.path.endswith(".xlsx"):
                imei = url.path[len("/unduh/stasiun/") : -len(".xlsx")]
                s = conn.execute(
                    "SELECT name FROM station WHERE imei = ?", (imei,)
                ).fetchone()
                if s is None:
                    self.kirim(404, "alat tidak ditemukan")
                    return
                dari_iso, sampai_iso, dari_s, sampai_s = rentang_hari(dari, sampai)
                data = xlsx_stasiun(conn, imei, dari_iso, sampai_iso)
                aman = re.sub(r"[^A-Za-z0-9._-]+", "-", str(s["name"])).strip("-") or imei
                self.kirim_berkas(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    f"tmat-{aman}-{dari_s}-{sampai_s}.xlsx",
                )
            elif url.path == "/unduh/matriks.xlsx":
                self.kirim_matriks_xlsx(
                    conn,
                    area,
                    pt,
                    masalah,
                    sekarang,
                    aturan,
                    q_cari=q_cari,
                    status_f=status_f,
                    zona_f=zona_f,
                    uplink_f=uplink_f,
                    perhatian_f=perhatian_f,
                    sort_f=sort_f,
                )
            elif url.path.startswith("/stasiun/"):
                imei = url.path.rsplit("/", 1)[-1]
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = _sidebar_counts(
                    conn, sekarang, aturan
                )
                hasil = halaman_stasiun(
                    conn, imei, area, pt, sekarang=sekarang, dari=dari, sampai=sampai,
                    urut=urut, arah=arah, hal=hal, per=per, aturan=aturan,
                )
                if hasil is None:
                    self.kirim(
                        404,
                        render(
                            "Alat tidak ditemukan",
                            self._404(),
                            render_topbar("Alat tidak ditemukan", ("Arsip TMAT", "/")),
                            render_sidebar(
                                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                                area, pt, False, is_dashboard=False,
                            ),
                            render_cmd_overlay(),
                            f'<script src="{asset_url("dashboard.js")}"></script>',
                        ),
                    )
                else:
                    isi, _dateline, judul = hasil
                    nama_alat = judul.split(" · ")[0]
                    induk = ("Arsip TMAT", "/" + qs(area=area, pt=pt))
                    scripts = (
                        f'<script src="{asset_url("grafik.js")}"></script>'
                        f'<script src="{asset_url("dashboard.js")}"></script>'
                    )
                    self.kirim(
                        200,
                        render(
                            judul,
                            isi,
                            render_topbar(nama_alat, induk, show_sync=False),
                            render_sidebar(
                                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                                area, pt, False, is_dashboard=False,
                            ),
                            render_cmd_overlay(),
                            scripts,
                        ),
                    )
            else:
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = _sidebar_counts(
                    conn, sekarang, aturan
                )
                self.kirim(
                    404,
                    render(
                        "Halaman tidak ditemukan",
                        self._404(),
                        render_topbar("Halaman tidak ditemukan", ("Arsip TMAT", "/")),
                        render_sidebar(
                            stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                            "", "", False, is_dashboard=False,
                        ),
                        render_cmd_overlay(),
                        f'<script src="{asset_url("dashboard.js")}"></script>',
                    ),
                )
        finally:
            conn.close()

    def _tulis_body(self, data: bytes) -> None:
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    @staticmethod
    def _404() -> str:
        return (
            '<section class="card seksi"><p class="kosong-panel">Alamat yang Anda buka tidak ditemukan.</p>'
            '<p><a class="btn btn-primary" href="/">Buka daftar semua alat</a></p></section>'
        )

    def kirim_aset(self, jalur: str, versioned: bool = False) -> None:
        akar = ASET.resolve()
        berkas = (akar / jalur).resolve()
        if akar not in berkas.parents or not berkas.is_file():
            self.kirim(404, "tidak ada")
            return
        ext = berkas.suffix.lower()
        tipe = {
            ".woff2": "font/woff2",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml; charset=utf-8",
            ".json": "application/json; charset=utf-8",
        }.get(ext, "application/octet-stream")
        mtime_ns = berkas.stat().st_mtime_ns
        bisa_gzip = ext in _COMPRESSIBLE_EXTS
        pakai_gzip = bisa_gzip and "gzip" in (self.headers.get("Accept-Encoding") or "")
        kunci_cache = (str(berkas), mtime_ns, pakai_gzip)
        data = _ASET_CACHE.get(kunci_cache)
        if data is None:
            raw = berkas.read_bytes()
            data = gzip.compress(raw, 6) if pakai_gzip else raw
            _ASET_CACHE[kunci_cache] = data
        self.send_response(200)
        self.send_header("Content-Type", tipe)
        self.send_header(
            "Cache-Control",
            "public, max-age=31536000, immutable" if versioned else "public, max-age=86400",
        )
        if bisa_gzip:
            self.send_header("Vary", "Accept-Encoding")
        if pakai_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def kirim_berkas(self, data: bytes, tipe: str, nama: str) -> None:
        nama_aman = re.sub(r'["\r\n]+', "", nama)
        self.send_response(200)
        self.send_header("Content-Type", tipe)
        self.send_header("Content-Disposition", f'attachment; filename="{nama_aman}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def kirim_json(self, kode: int, obj: object) -> None:
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Accept-Encoding")
        if "gzip" in (self.headers.get("Accept-Encoding") or ""):
            data = gzip.compress(data, 6)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def kirim_matriks_xlsx(
        self,
        conn: sqlite3.Connection,
        area: str,
        pt: str,
        masalah: bool,
        sekarang: datetime | None = None,
        aturan: AturanAmbang | None = None,
        *,
        q_cari: str = "",
        status_f: str = "",
        zona_f: str = "",
        uplink_f: str = "",
        perhatian_f: str = "",
        sort_f: str = "default",
    ) -> None:
        sekarang = sekarang or datetime.now(timezone.utc)
        a = aturan if aturan is not None else muat_aturan()
        jam = jam_terakhir(conn)
        stasiun = muat_stasiun(conn)
        q_low = q_cari.lower()
        up_up = uplink_f.upper()

        terpilih: list[dict[str, Any]] = []
        for s in stasiun:
            if area and s["region"] != area:
                continue
            if pt and s["pt"] != pt:
                continue
            if up_up and (s["uplink_mode"] or "").upper() != up_up:
                continue
            if q_low:
                hay = " ".join(
                    str(s[k] or "")
                    for k in ("name", "pt", "estate", "block", "region", "imei", "uplink_mode")
                ).lower()
                if q_low not in hay:
                    continue
            st_lbl, lama, _ = status_pengiriman(s["terakhir"], sekarang, a)
            if status_f and st_lbl != status_f:
                continue
            z = zona(s["nilai_terakhir"], a)
            if zona_f and z != zona_f:
                continue
            if masalah and not masalah_alat(conn, s, sekarang, a):
                continue
            if perhatian_f:
                _, kelas_b = status_baterai(s["batt_soc"], a)
                _, kelas_s = status_sinyal(s["rtt_ms"], a)
                if perhatian_f == "baterai-lemah" and kelas_b != "s-tidak":
                    continue
                if perhatian_f == "baterai-waspada" and kelas_b != "s-lambat":
                    continue
                if perhatian_f == "sinyal-lemah" and kelas_s != "s-tidak":
                    continue
            age_h = (
                max(0.0, (sekarang - parse_hour(s["terakhir"])).total_seconds() / 3600.0)
                if s["terakhir"]
                else -1.0
            )
            terpilih.append(
                {
                    "s": s,
                    "status": st_lbl,
                    "lama": lama,
                    "age_hours": age_h,
                }
            )

        status_rank = {"Tidak ada data": 0, "Tidak kirim": 1, "Terlambat": 2}
        if sort_f == "nama":
            terpilih.sort(key=lambda item: str(item["s"]["name"] or "").lower())
        elif sort_f == "status":
            terpilih.sort(
                key=lambda item: (
                    status_rank.get(item["status"], 3),
                    -item["age_hours"],
                    str(item["s"]["name"] or "").lower(),
                )
            )
        elif sort_f == "tmat-asc":
            terpilih.sort(
                key=lambda item: (
                    item["s"]["nilai_terakhir"] is None,
                    item["s"]["nilai_terakhir"] if item["s"]["nilai_terakhir"] is not None else 0.0,
                )
            )
        elif sort_f == "tmat-desc":
            terpilih.sort(
                key=lambda item: (
                    item["s"]["nilai_terakhir"] is None,
                    -(item["s"]["nilai_terakhir"] if item["s"]["nilai_terakhir"] is not None else 0.0),
                )
            )
        elif sort_f == "baterai-asc":
            terpilih.sort(
                key=lambda item: (
                    item["s"]["batt_soc"] is None,
                    item["s"]["batt_soc"] if item["s"]["batt_soc"] is not None else 0.0,
                )
            )
        elif sort_f == "rtt-desc":
            terpilih.sort(
                key=lambda item: (
                    item["s"]["rtt_ms"] is None,
                    -(item["s"]["rtt_ms"] if item["s"]["rtt_ms"] is not None else 0.0),
                )
            )

        nilai = (
            {
                (r["imei"], r["hour_iso"]): r["tmat_cm"]
                for r in conn.execute(
                    "SELECT imei, hour_iso, tmat_cm FROM reading WHERE hour_iso >= ? AND hour_iso <= ?",
                    (jam[0], jam[-1]),
                )
            }
            if jam
            else {}
        )
        baris = []
        for item in terpilih:
            s = item["s"]
            status = item["status"]
            lama = item["lama"]
            terakhir_dt = wib(s["terakhir"]).replace(tzinfo=None) if s["terakhir"] else None
            baris.append(
                (
                    s["name"],
                    s["imei"],
                    s["pt"],
                    s["region"],
                    (s["uplink_mode"] or "").upper() or None,
                    f"{status} {lama}".strip()
                    if s["nilai_terakhir"] is not None
                    else "Tidak ada data",
                    terakhir_dt,
                    s["nilai_terakhir"],
                    s["batt_soc"],
                    s["rtt_ms"],
                    *[nilai.get((s["imei"], h)) for h in jam],
                )
            )
        data = xlsx_matriks(jam, baris)
        self.kirim_berkas(
            data,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"arsip-tmat-{datetime.now(WIB):%Y-%m-%d}.xlsx",
        )

    def kirim(self, kode: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "private, max-age=60")
        self.send_header("Vary", "Accept-Encoding")
        if "gzip" in (self.headers.get("Accept-Encoding") or ""):
            data = gzip.compress(data, 6)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)


def main() -> None:
    muat_env()
    p = argparse.ArgumentParser(description="Halaman arsip TMAT per jam")
    p.add_argument("--port", type=int, default=3002)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--db", type=Path, default=Path(os.getenv("TMAT_DB", str(DEFAULT_DB))))
    args = p.parse_args()

    Handler.db_path = args.db
    server = ServerTMAT((args.host, args.port), Handler)
    print(
        f"Arsip TMAT jalan di http://{args.host}:{args.port} (db: {args.db})",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
