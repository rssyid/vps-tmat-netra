#!/usr/bin/env python3
"""Halaman arsip TMAT per jam. Baca SQLite, SSR HTML + JSON API, tanpa build.

    python3 serve.py --port 3002 --host 0.0.0.0
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from aturan import (
    BULAN,
    BULAN_SINGKAT,
    KATEGORI_TIDAK_UPLOAD,
    NAMA_ZONA,
    PEMISAH_WA,
    WIB,
    AturanAmbang,
    baca_batas_basi,
    daftar_kembali_normal,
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
    muat_aturan_analisis,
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
    validasi_url_http,
    waktu_ringkas,
    wib,
    zona,
)
from ekspor import (
    xlsx_analisis_kejadian,
    xlsx_analisis_ringkasan,
    xlsx_laporan_alat,
    xlsx_laporan_lengkap,
    xlsx_laporan_pt,
    xlsx_matriks,
    xlsx_stasiun,
)
from laporan import (
    build_analisis_payload,
    build_analisis_stasiun_payload,
    build_laporan_payload,
    hitung_ringkasan_global_pt,
)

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
    "daftar_kembali_normal",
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


MAX_URL_LENGTH = 2048
MAX_QUERY_LEN = 120
_IMEI_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_LOG_CTRL_RE = re.compile(r"[\r\n\x00-\x1f\x7f]+")


def _env_int(nama: str, bawaan: int, minimum: int = 0, maksimum: int = 100000) -> int:
    mentah = (os.getenv(nama, "") or "").strip()
    if not mentah:
        return bawaan
    try:
        nilai = int(mentah)
    except ValueError:
        return bawaan
    return max(minimum, min(maksimum, nilai))


def _env_bool(nama: str, bawaan: bool = False) -> bool:
    mentah = (os.getenv(nama, "") or "").strip().lower()
    if not mentah:
        return bawaan
    return mentah in ("1", "true", "ya", "yes", "on")


def _valid_imei(mentah: str) -> str:
    bersih = unquote(mentah or "").strip()
    if not _IMEI_RE.match(bersih):
        return ""
    return bersih


def _netra_single_base() -> str:
    raw = os.getenv("NETRA_BASE_URL", "https://datalab.netra360.id")
    base = validasi_url_http(raw, "https://datalab.netra360.id")
    org_id = (os.getenv("NETRA_ORG_ID", "19") or "19").strip()
    if not re.match(r"^[A-Za-z0-9_-]{1,32}$", org_id):
        org_id = "19"
    return f"{base}/d/tmat-kpn-single/tmat-single-view?orgId={quote(org_id, safe='')}&var-station="


def _csp_script_hash(kode_js: str) -> str:
    digest = hashlib.sha256(kode_js.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


_ANTI_FOUC_HEAD_JS = (
    "(function(){try{"
    "var t=localStorage.getItem('tmat-theme');"
    "document.documentElement.dataset.theme=t==='dark'?'dark':'light';"
    "}catch(e){}})();"
)
_ANTI_FOUC_BODY_JS = (
    "(function(){try{"
    "if(window.innerWidth>960&&localStorage.getItem('tmat-sidebar')==='collapsed'){"
    "document.body.classList.add('sidebar-collapsed');"
    "}"
    "}catch(e){}})();"
)
ANTI_FOUC_HEAD = f"<script>{_ANTI_FOUC_HEAD_JS}</script>"
ANTI_FOUC_BODY = f"<script>{_ANTI_FOUC_BODY_JS}</script>"

CSP_HTML = (
    "default-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    f"script-src 'self' {_csp_script_hash(_ANTI_FOUC_HEAD_JS)} {_csp_script_hash(_ANTI_FOUC_BODY_JS)}; "
    "style-src 'self' 'unsafe-inline'; "
    "style-src-elem 'self'; "
    "font-src 'self'; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'"
)
CSP_SVG = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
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
IKON_LAPORAN = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M9 4h6a2 2 0 0 1 2 2v1H7V6a2 2 0 0 1 2-2z"/>'
    '<rect x="5" y="6" width="14" height="15" rx="2"/>'
    '<path d="M9 11h6M9 15h6"/>'
    "</svg>"
)
IKON_ANALISIS = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M4 19h16"/>'
    '<path d="M5 15l4-5 4 3 6-7"/>'
    '<circle cx="9" cy="10" r="1.2"/>'
    '<circle cx="13" cy="13" r="1.2"/>'
    '<circle cx="19" cy="6" r="1.2"/>'
    "</svg>"
)
IKON_GAMBAR = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<rect x="2" y="2.5" width="12" height="11" rx="1.5"/>'
    '<circle cx="5.5" cy="6" r="1"/>'
    '<path d="m2.5 11.5 3.3-3.2 2.4 2.3 2.1-2 3.2 3"/>'
    "</svg>"
)
IKON_SLIDE = (
    '<svg class="ikon" viewBox="0 0 16 16" aria-hidden="true">'
    '<rect x="1.5" y="2.5" width="13" height="11" rx="1.5"/>'
    '<path d="M8.5 2.5v11M3.5 6h3M3.5 8.5h3M10.5 6h2M10.5 9h2"/>'
    "</svg>"
)
IKON_CEK = (
    '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true">'
    '<circle cx="12" cy="12" r="9"/>'
    '<path d="m8.5 12.2 2.4 2.4 4.8-5"/>'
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
                "netra_url": f"{_netra_single_base()}{quote(str(imei), safe='')}",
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
    daftar_pulih_raw = daftar_kembali_normal(conn, stasiun, sekarang, "", "", a)
    paket_wa = daftar_paket_wa(
        stasiun, daftar_perlu_raw, sekarang, "", "", a, pulih=daftar_pulih_raw
    )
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
            "netra_url": f"{_netra_single_base()}{quote(str(s['imei']), safe='')}",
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
    active_page: str = "",
) -> str:
    total = len(stasiun)
    area_list = _daftar_area(stasiun)
    pt_list = sorted(pt_cnt)
    halaman_aktif = active_page or ("ringkasan" if is_dashboard else "")

    aktif_semua = halaman_aktif == "ringkasan" and not hanya_masalah and not area and not pt
    aktif_masalah = halaman_aktif == "ringkasan" and hanya_masalah
    aktif_laporan = halaman_aktif == "laporan"
    aktif_analisis = halaman_aktif == "analisis"
    cls_semua = " is-active" if aktif_semua else ""
    aria_semua = ' aria-current="page"' if aktif_semua else ""
    cls_masalah = " is-active" if aktif_masalah else ""
    aria_masalah = ' aria-current="page"' if aktif_masalah else ""
    cls_laporan = " is-active" if aktif_laporan else ""
    aria_laporan = ' aria-current="page"' if aktif_laporan else ""
    cls_analisis = " is-active" if aktif_analisis else ""
    aria_analisis = ' aria-current="page"' if aktif_analisis else ""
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
            f' title="{esc(f"Area {a_name} ({cnt_a} alat)")}"'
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
            f' title="{esc(f"PT {pt_name}: {badge_title}")}"'
            f"{aria_p}>"
            f'<span class="nav-ico"><i class="dot {dot_cls}" aria-hidden="true"></i></span>'
            f'<span class="nav-label">{esc(pt_name)}</span>'
            f'<span class="nav-badge{badge_cls}" title="{esc(badge_title)}">{esc(badge_txt)}</span>'
            "</a>"
        )

    wa_item = (
        f'<button type="button" class="nav-link" id="nav-open-wa" title="Pesan WhatsApp">'
        f'<span class="nav-ico">{IKON_WA}</span>'
        '<span class="nav-label">Pesan WhatsApp</span>'
        "</button>"
        if is_dashboard
        else (
            f'<a class="nav-link" href="/#seksi-perlu-dicek" title="Pesan WhatsApp">'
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
        '<a class="sidebar-brand" href="/" title="Arsip TMAT">'
        f'<span class="brand-mark">{IKON_BRAND}</span>'
        '<span class="brand-text"><b>Arsip TMAT</b><small>Pemantauan gambut</small></span>'
        "</a>"
        '<nav class="sidebar-nav" aria-label="Menu dasbor">'
        '<div class="nav-group">'
        '<div class="nav-group-label">Menu</div>'
        f'<a class="nav-link{cls_semua}" href="/"'
        f'{" data-nav-filter=\"semua\"" if is_dashboard else ""}'
        f' title="Ringkasan ({total} alat)"{aria_semua}>'
        f'<span class="nav-ico">{IKON_RINGKASAN}</span>'
        '<span class="nav-label">Ringkasan</span>'
        f'<span class="nav-badge" data-nav-badge="semua">{total}</span>'
        "</a>"
        f'<a class="nav-link{cls_masalah}" href="/?masalah=1#seksi-perlu-dicek"'
        f'{" data-nav-filter=\"masalah\"" if is_dashboard else ""}'
        f' title="Perlu dicek ({total_masalah} alat)"{aria_masalah}>'
        f'<span class="nav-ico">{IKON_PERINGATAN}</span>'
        '<span class="nav-label">Perlu dicek</span>'
        f'<span class="nav-badge{badge_masalah_cls}" data-nav-badge="masalah">{total_masalah}</span>'
        "</a>"
        f'<a class="nav-link" href="/#seksi-matriks"'
        f'{" data-nav-filter=\"matriks\"" if is_dashboard else ""}'
        ' title="Matriks 24 jam">'
        f'<span class="nav-ico">{IKON_MATRIKS}</span>'
        '<span class="nav-label">Matriks 24 jam</span>'
        "</a>"
        f'<a class="nav-link{cls_laporan}" href="/laporan" title="Laporan ketersediaan data"{aria_laporan}>'
        f'<span class="nav-ico">{IKON_LAPORAN}</span>'
        '<span class="nav-label">Laporan</span>'
        "</a>"
        f'<a class="nav-link{cls_analisis}" href="/analisis" title="Analisis sensor"{aria_analisis}>'
        f'<span class="nav-ico">{IKON_ANALISIS}</span>'
        '<span class="nav-label">Analisis sensor</span>'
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
        + f'<a class="nav-link" id="nav-xlsx" href="{xlsx_href}" title="Unduh Excel">'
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
        f'<div class="crumb">{jejak}<span aria-current="page">{esc(judul)}</span></div>'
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
        '<input type="text" id="cmd-input" role="combobox" aria-expanded="false" '
        'aria-controls="cmd-results" aria-autocomplete="list" '
        'placeholder="Cari nama alat, PT, area, atau perintah..." '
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
        "alat tidak kirim data, baterai lemah, serta alat yang baru kembali normal "
        "sejak laporan terakhir. Baterai waspada dan sinyal lemah tetap di dasbor.</p></div>"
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


def render_image_preview_modal() -> str:
    return (
        '<div class="modal-overlay" id="img-copy-modal-overlay" hidden>'
        '<div class="modal img-modal" id="img-copy-modal" role="dialog" aria-modal="true" '
        'aria-labelledby="img-copy-title" tabindex="-1">'
        '<div class="modal-head">'
        '<div><h2 id="img-copy-title">Pratinjau gambar</h2>'
        '<p class="card-sub" id="img-copy-msg">Klik kanan gambar lalu pilih Salin gambar (di HP: tekan tahan gambar), atau pilih Unduh PNG.</p></div>'
        f'<button type="button" class="btn btn-icon btn-sm" id="img-copy-close" aria-label="Tutup">{IKON_TUTUP}</button>'
        "</div>"
        '<div class="modal-body">'
        '<div class="img-preview-stage">'
        '<img id="img-copy-preview" alt="Pratinjau gambar tabel" />'
        "</div>"
        '<details class="img-copy-guide" id="img-copy-http-guide">'
        '<summary>Cara aktifkan salin 1 klik di Chrome atau Edge (akses HTTP)</summary>'
        '<p>Buka <code>chrome://flags/#unsafely-treat-insecure-origin-as-secure</code>, '
        'lalu masukkan alamat berikut, pilih <b>Enabled</b>, dan mulai ulang browser:</p>'
        '<div class="img-origin-row">'
        '<code id="img-copy-origin"></code>'
        '<button type="button" class="btn btn-sm" id="img-copy-origin-btn">Salin alamat</button>'
        '<span class="catatan" id="img-copy-origin-status" role="status" aria-live="polite"></span>'
        "</div>"
        '<p class="catatan">Gunakan pengaturan ini hanya untuk alamat jaringan internal tepercaya.</p>'
        '<p class="catatan">Untuk semua pengguna sekaligus tanpa pengaturan browser, gunakan HTTPS lewat domain dan reverse proxy (Caddy atau Nginx).</p>'
        "</details>"
        "</div>"
        '<div class="modal-foot">'
        '<button type="button" class="btn" id="img-copy-close-foot">Tutup</button>'
        f'<button type="button" class="btn btn-primary" id="img-copy-download">{IKON_UNDUH} Unduh PNG</button>'
        "</div>"
        "</div></div>"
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
        '<a class="skip-link" href="#main-content">Langsung ke konten utama</a>'
        f'<div class="app-shell">{sidebar_html}'
        f'<div class="app-main">{topbar_html}'
        '<div class="offline-banner" id="offline-banner" role="status" aria-live="polite" hidden>'
        'Koneksi terputus. Menampilkan data terakhir yang tersimpan di halaman.</div>'
        f'<main class="content-wrap" id="main-content" tabindex="-1">{isi}</main>'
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
        tautan_netra = f"{_netra_single_base()}{quote(str(s['imei']), safe='')}"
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
        '<i class="dot dot-muted" aria-hidden="true"></i>'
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
        '<i class="dot dot-muted" aria-hidden="true"></i>'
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
        f'{" aria-current=\"page\"" if k == area else ""}>{esc(k or "Semua area")}</a>'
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
        '<div class="filter-primary">'
        f'<div class="search-box">{IKON_CARI}'
        '<input type="search" id="filter-search" placeholder="Cari alat, PT, estate, IMEI..." '
        'autocomplete="off" aria-label="Cari alat"></div>'
        f'<button type="button" class="chip-btn{" is-active" if hanya_masalah else ""}" '
        f'id="btn-hanya-masalah" aria-pressed="{"true" if hanya_masalah else "false"}">'
        f"{IKON_FILTER} Hanya perlu dicek</button>"
        '<button type="button" class="btn btn-sm filter-more-btn" id="btn-filter-more" '
        'aria-expanded="false" aria-controls="filter-advanced-matriks">'
        f'{IKON_FILTER} Filter lanjutan <span class="filter-more-cnt" id="filter-more-cnt" hidden>0</span></button>'
        "</div>"
        '<div class="filter-advanced" id="filter-advanced-matriks">'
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
        '<button type="button" class="chip-btn" data-filter-perhatian="baterai-waspada" '
        'aria-pressed="false">Baterai waspada</button>'
        '<button type="button" class="chip-btn" data-filter-perhatian="sinyal-lemah" '
        'aria-pressed="false">Sinyal lemah</button>'
        f'<button type="button" class="btn btn-ghost btn-sm" id="btn-reset-filter" '
        f'{"disabled aria-disabled=\"true\"" if not (area or pt or hanya_masalah) else ""}>'
        f"{IKON_RESET} Hapus filter</button>"
        "</div>"
        "</div>"
        '<div class="active-filters" id="dashboard-active-filters" aria-live="polite" hidden></div>'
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
<div class="page-head-actions">
<button type="button" class="btn btn-sm" id="btn-salin-matriks-img">{IKON_GAMBAR} Salin gambar</button>
<a class="btn btn-sm" id="btn-unduh-matriks-tbl" href="{tautan_xlsx}">{IKON_UNDUH} Unduh Excel</a>
</div>
</div>
<div class="leg-kpn" aria-label="Keterangan zona kedalaman KPN">
<span class="leg-item"><i class="sw sw-dry" aria-hidden="true"></i>Kering &lt; {kering_batas} cm</span>
<span class="leg-item"><i class="sw sw-ideal" aria-hidden="true"></i>Ideal {kering_batas} sampai {dangkal_batas} cm</span>
<span class="leg-item"><i class="sw sw-wet" aria-hidden="true"></i>Sangat dangkal &gt; {dangkal_batas} cm</span>
</div>
<p class="catatan" id="matriks-img-status" role="status" aria-live="polite"></p>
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
        f"{esc(area_text)}"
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
    tautan = f"{_netra_single_base()}{quote(str(imei), safe='')}"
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
        f'<form class="rentang-bar" method="get" action="/stasiun/{esc(imei)}">'
        f'<input type="hidden" name="pt" value="{esc(pt)}">'
        f'<input type="hidden" name="area" value="{esc(area)}">'
        f'<div class="preset-group"><span class="seg" role="group" aria-label="Preset rentang">{"".join(preset_items)}</span></div>'
        '<div class="date-group">'
        f'<label>Dari <input class="tanggal" type="date" name="dari" value="{dari_s}" aria-label="Dari tanggal"></label>'
        f'<label>Sampai <input class="tanggal" type="date" name="sampai" value="{sampai_s}" aria-label="Sampai tanggal"></label>'
        '<button class="btn btn-primary btn-sm" type="submit">Terapkan</button>'
        "</div>"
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
        f'<button type="button" class="btn btn-sm" id="btn-salin-imei" data-imei="{esc(s["imei"])}">{IKON_SALIN} Salin IMEI</button>'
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
        '<button class="btn btn-sm btn-zoom" type="button" id="grafik-zoom-in" aria-label="Perbesar grafik" title="Perbesar grafik">+</button>'
        '<button class="btn btn-sm btn-zoom" type="button" id="grafik-zoom-out" aria-label="Perkecil grafik" title="Perkecil grafik">−</button>'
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
        f'{" aria-current=\"page\"" if per == n else ""}>{n}</a>'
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
<p class="note" id="grafik-catatan">Sumbu kiri TMAT membentang penuh (minimal -40 hingga 10 cm) dengan bantalan otomatis
agar garis tidak bertumpuk dengan batang curah hujan di pita bawah. Seret grafik, gunakan tombol + / −,
atau tahan Ctrl sambil gulir untuk memperbesar; klik dua kali untuk kembali. Arahkan kursor atau ketuk grafik untuk membaca angka per jam.</p>
{grafik}
</section>
<section class="card seksi">
<div class="kepala-bagian">
<h2>Angka per jam</h2>
<div class="page-head-actions">
<button class="btn btn-sm" type="button" id="btn-salin-tabel-jam">{IKON_GAMBAR} Salin gambar</button>
<a class="btn btn-sm" id="btn-unduh-stasiun-xlsx" href="/unduh/stasiun/{esc(imei)}.xlsx{qs(dari=dari_s, sampai=sampai_s)}">{IKON_UNDUH} Unduh Excel</a>
</div>
</div>
<p class="catatan" id="tabel-jam-status" role="status" aria-live="polite"></p>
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


def _filter_laporan_alat(
    detail_alat: list[dict[str, Any]],
    *,
    area: str = "",
    pt: str = "",
    status_f: str = "",
    avail_f: str = "",
    masalah: bool = False,
    q_cari: str = "",
    sort_f: str = "ketersediaan-asc",
) -> list[dict[str, Any]]:
    q_low = q_cari.lower().strip()
    out: list[dict[str, Any]] = []
    for d in detail_alat:
        if area and d["region"] != area:
            continue
        if pt and d["pt"] != pt:
            continue
        if status_f and d["status"] != status_f:
            continue
        if masalah and not d["perlu_dicek"]:
            continue
        if avail_f:
            pct = float(d["ketersediaan_pct"])
            if avail_f == "baik" and pct < 90.0:
                continue
            if avail_f == "perhatian" and not (70.0 <= pct < 90.0):
                continue
            if avail_f == "rendah" and pct >= 70.0:
                continue
        if q_low:
            hay = " ".join(
                str(d.get(k) or "")
                for k in ("name", "imei", "pt", "region", "uplink", "masalah_teks", "perhatian_teks")
            ).lower()
            if q_low not in hay:
                continue
        out.append(d)
    status_rank = {"Tidak ada data": 0, "Tidak kirim": 1, "Terlambat": 2, "Aktif": 3}
    if sort_f == "ketersediaan-desc":
        out.sort(key=lambda x: (-x["ketersediaan_pct"], x["name"].lower()))
    elif sort_f == "nama":
        out.sort(key=lambda x: x["name"].lower())
    elif sort_f == "pt":
        out.sort(key=lambda x: (x["pt"].lower(), x["name"].lower()))
    elif sort_f == "status":
        out.sort(key=lambda x: (status_rank.get(x["status"], 9), x["ketersediaan_pct"], x["name"].lower()))
    elif sort_f == "update-asc":
        out.sort(key=lambda x: str(x["update_terakhir_iso"] or ""))
    else:
        out.sort(key=lambda x: (x["ketersediaan_pct"], x["name"].lower()))
    return out


def _filter_analisis_alat(
    ringkasan_alat: list[dict[str, Any]],
    *,
    area: str = "",
    pt: str = "",
    resp_f: str = "",
    health_f: str = "",
    q_cari: str = "",
    sort_f: str = "prioritas",
) -> list[dict[str, Any]]:
    q_low = q_cari.lower().strip()
    out: list[dict[str, Any]] = []
    for r in ringkasan_alat:
        if area and r["region"] != area:
            continue
        if pt and r["pt"] != pt:
            continue
        if resp_f and resp_f not in (r.get("status_respons"), r.get("status")):
            continue
        if health_f and r.get("kesehatan_sensor") != health_f:
            continue
        if q_low:
            hay = " ".join(
                str(r.get(k) or "")
                for k in (
                    "name",
                    "imei",
                    "pt",
                    "region",
                    "status",
                    "status_respons",
                    "kesehatan_sensor",
                    "catatan_teks",
                    "kesimpulan",
                )
            ).lower()
            if q_low not in hay:
                continue
        out.append(r)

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
    if sort_f == "hujan-desc":
        out.sort(key=lambda x: (-x["total_hujan_mm"], x["name"].lower()))
    elif sort_f == "tmat-desc":
        out.sort(
            key=lambda x: (
                -(
                    x.get("median_delta_tmat_bersih_cm")
                    if x.get("median_delta_tmat_bersih_cm") is not None
                    else (x["maks_delta_tmat_cm"] if x["maks_delta_tmat_cm"] is not None else -999.0)
                ),
                x["name"].lower(),
            )
        )
    elif sort_f == "rasio-desc":
        out.sort(
            key=lambda x: (
                -(x.get("rasio_tmat_per_10mm") if x.get("rasio_tmat_per_10mm") is not None else -999.0),
                x["name"].lower(),
            )
        )
    elif sort_f == "corr-desc":
        out.sort(
            key=lambda x: (
                -(x["r_hujan_tmat"] if x.get("r_hujan_tmat") is not None else -999.0),
                -(x["r_tmat_soil"] if x.get("r_tmat_soil") is not None else -999.0),
                x["name"].lower(),
            )
        )
    elif sort_f == "nama":
        out.sort(key=lambda x: x["name"].lower())
    else:
        out.sort(
            key=lambda x: (
                rank_h.get(x.get("kesehatan_sensor", ""), 9),
                rank_r.get(x.get("status_respons", ""), 9),
                -x["total_hujan_mm"],
                x["name"].lower(),
            )
        )
    return out


def _avail_cell_html(pct: float, cls: str, lbl: str) -> str:
    w = max(0.0, min(100.0, float(pct)))
    return (
        '<div class="avail-cell">'
        f'<span class="tag {esc(cls)}">{num(pct)}%</span>'
        f'<span class="avail-bar" aria-hidden="true"><span class="avail-fill is-{esc(cls)}" style="width:{w:.1f}%"></span></span>'
        f'<span class="sub-val">{esc(lbl)}</span></div>'
    )


def _fmt_pct_ringkas(v: float | None) -> str:
    if v is None:
        return "-"
    r = round(float(v), 1)
    if abs(r - round(r)) < 1e-9:
        return f"{int(round(r))}%"
    return f"{num(r)}%"


def _bermasalah_cell_html(perlu_dicek: int, rincian: str) -> str:
    n = int(perlu_dicek or 0)
    if n <= 0:
        return '<span class="nilai-aman">0 alat</span>'
    sub = f'<span class="bermasalah-sub">({esc(rincian)})</span>' if rincian else ""
    return f'<span class="masalah-aktif">{n} alat{sub}</span>'


def _render_grafik_bermasalah_html(
    items: list[dict[str, Any]],
    total_alat: int,
    strip_meta: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    """Render pil kategori, legenda strip, dan daftar status harian alat bermasalah."""
    if not items:
        return (
            "",
            "",
            f'<div class="masalah-kosong">{IKON_CEK}'
            f'<strong>Semua alat normal</strong>'
            f'<p>Seluruh {total_alat} alat aktif mengirim data dan baterai di atas ambang aman.</p></div>',
        )

    counts = {"tidak-kirim": 0, "terlambat": 0, "tanpa-data": 0, "baterai-lemah": 0}
    for it in items:
        kode = str(it.get("gangguan_kode") or "tidak-kirim")
        if kode in counts:
            counts[kode] += 1

    chip_specs = [
        ("tidak-kirim", "tidak kirim"),
        ("terlambat", "terlambat"),
        ("tanpa-data", "tanpa data"),
        ("baterai-lemah", "baterai lemah"),
    ]
    chips_html = "".join(
        f'<span class="masalah-chip is-{kode}">{counts[kode]} {lbl}</span>'
        for kode, lbl in chip_specs
        if counts[kode] > 0
    )

    sm = strip_meta or {}
    slots_meta = sm.get("slots") or []
    rentang_ringkas = str(sm.get("rentang_ringkas") or "")
    legend_html = (
        '<div class="legend-items">'
        '<span class="legend-item"><i class="legend-dot is-ok" aria-hidden="true"></i>Lancar (&gt;=90%)</span>'
        '<span class="legend-item"><i class="legend-dot is-partial" aria-hidden="true"></i>Sebagian</span>'
        '<span class="legend-item"><i class="legend-dot is-off" aria-hidden="true"></i>Tidak kirim (0%)</span>'
        '</div>'
        + (f'<span class="legend-range">{esc(rentang_ringkas)}</span>' if rentang_ringkas else "")
    )

    ket_status = {
        "ok": "lancar",
        "partial": "sebagian",
        "off": "tidak kirim",
    }

    rows_html: list[str] = []
    for it in items:
        kode = str(it.get("gangguan_kode") or "tidak-kirim")
        lbl_g = str(it.get("gangguan_label") or it.get("status") or "Bermasalah")
        up_lbl = str(it.get("uplink_label") or "")
        up_kode = str(it.get("uplink_kode") or "")
        if not up_lbl:
            raw_up = str(it.get("uplink") or "").strip().lower()
            if raw_up == "gsm":
                up_lbl, up_kode = "GSM", "gsm"
            elif raw_up == "starlink":
                up_lbl, up_kode = "Starlink", "starlink"
            elif raw_up:
                up_lbl, up_kode = raw_up.upper(), "lain"
            else:
                up_lbl, up_kode = "Tidak tercatat", "kosong"

        durasi_teks = str(it.get("durasi_teks") or "Belum ada data")
        meta_parts: list[str] = []
        if kode == "tanpa-data":
            meta_parts.append("Belum ada riwayat kirim")
        else:
            meta_parts.append(f"Kirim terakhir: {it.get('kirim_terakhir_label') or '-'}")
        tmat_v = it.get("tmat_cm")
        if isinstance(tmat_v, (int, float)):
            kering_txt = ' <strong class="nilai-kering">(Kering)</strong>' if it.get("blok_kering") else ""
            meta_parts.append(f"TMAT {num(float(tmat_v))} cm{kering_txt}")
        batt_v = it.get("batt_soc")
        if isinstance(batt_v, (int, float)):
            meta_parts.append(f"Baterai {num(float(batt_v), 0)}%")
        meta_html = " · ".join(
            p if "<strong" in p else esc(p)
            for p in meta_parts
        )
        pt_reg = " · ".join(x for x in (str(it.get("pt") or ""), str(it.get("region") or "")) if x)

        strip_cells = it.get("strip") or [{"s": "off", "j": 0, "t": 24}]
        n_cells = len(strip_cells)
        dense_cls = " is-dense" if n_cells > 14 else ""
        cells_html = []
        ok_cnt = 0
        for idx, cell in enumerate(strip_cells):
            cs = str(cell.get("s") or "off")
            if cs not in ket_status:
                cs = "off"
            if cs == "ok":
                ok_cnt += 1
            cj = cell.get("j", 0)
            ct = cell.get("t", 24)
            slbl = str(slots_meta[idx].get("label")) if idx < len(slots_meta) else f"Slot {idx + 1}"
            tip = f"{slbl}: {cj}/{ct} jam ({ket_status[cs]})"
            cells_html.append(f'<span class="strip-cell is-{cs}" title="{esc(tip)}"></span>')
        aria_strip = f"Strip status {n_cells} periode: {ok_cnt} lancar"

        rows_html.append(
            f'<div class="masalah-bar-item" role="listitem">'
            f'<div class="masalah-bar-head">'
            f'<div class="masalah-nama-wrap">'
            f'<a class="nama-link" href="/stasiun/{esc(it["imei"])}">{esc(it["name"])}</a>'
            f'<span class="uplink-pill is-{esc(up_kode)}">{esc(up_lbl)}</span>'
            f'<span class="masalah-pt-meta">{esc(pt_reg)}</span>'
            f'</div>'
            f'<span class="masalah-badge is-{esc(kode)}">{esc(lbl_g)}</span>'
            f'</div>'
            f'<div class="masalah-bar-row">'
            f'<div class="masalah-strip{dense_cls}" style="--strip-n:{n_cells}" role="img" aria-label="{esc(aria_strip)}">{"".join(cells_html)}</div>'
            f'<span class="masalah-durasi is-{esc(kode)}">{esc(durasi_teks)}</span>'
            f'</div>'
            f'<div class="masalah-meta">{meta_html}</div>'
            f'</div>'
        )
    return chips_html, legend_html, "".join(rows_html)


def halaman_laporan(
    payload: dict[str, Any],
    area: str = "",
    pt: str = "",
    hanya_masalah: bool = False,
) -> tuple[str, str]:
    """Render SSR halaman /laporan (Ringkasan per PT, grafik alat bermasalah, dan Detail per alat)."""
    pt_rows = [r for r in payload["ringkasan_pt"] if (not area or r["region"] == area)]
    g = hitung_ringkasan_global_pt(pt_rows, payload["sampai"]) if area else payload["ringkasan_global"]
    alat_rows = _filter_laporan_alat(
        payload["detail_alat"], area=area, pt=pt, masalah=hanya_masalah
    )
    bermasalah_rows = [
        x for x in (payload.get("alat_bermasalah") or [])
        if (not area or x["region"] == area)
    ]
    hari = int(payload.get("hari") or 7)
    dari_s = payload["dari"]
    sampai_s = payload["sampai"]
    periode_label = payload.get("periode_label") or f"{hari} hari"
    batas_kering_label = payload.get("batas_kering_label") or "<40 cm"
    last_update_eyd = g.get("last_update_eyd") or payload.get("last_update_eyd") or g.get("last_update_tanggal") or "-"
    catatan_ambang = payload.get("catatan_ambang") or ""
    area_suffix = f" ({esc(area)})" if area else ""

    q_lengkap = qs(
        hari=str(hari), area=area, pt=pt, masalah="1" if hanya_masalah else ""
    )
    q_pt = qs(hari=str(hari), area=area)

    area_opts = "".join(
        f'<option value="{esc(a)}"{" selected" if a == area else ""}>{esc(a)}</option>'
        for a in payload["area_list"]
    )
    pt_opts = "".join(
        f'<option value="{esc(p)}"{" selected" if p == pt else ""}>{esc(p)}</option>'
        for p in payload["pt_list"]
    )

    baris_pt_html = "".join(
        f'<tr class="baris-pt-klik{" is-selected" if pt == r["pt"] else ""}{" is-bermasalah" if r.get("perlu_dicek", 0) > 0 else ""}" '
        f'data-pt-row="{esc(r["pt"])}" tabindex="0" aria-selected="{"true" if pt == r["pt"] else "false"}">'
        f'<th scope="row">{esc(r["pt"])}</th>'
        f'<td>{esc(r["region"])}</td>'
        f'<td class="v">{r["total"]}</td>'
        f'<td class="kol-teks">{_bermasalah_cell_html(r["perlu_dicek"], r.get("ringkasan_bermasalah_rincian") or "")}</td>'
        f'<td class="v">{(num(r["tmat_rata_cm"]) + " cm") if r.get("tmat_rata_cm") is not None else "-"}</td>'
        f'<td class="v {"nilai-kering" if r.get("blok_kering", 0) > 0 else ""}">{r.get("blok_kering", 0)}</td>'
        f'<td class="v nilai-hujan">{(num(r["hujan_rata_mm"]) + " mm") if r.get("hujan_rata_mm") is not None else "-"}</td>'
        f'<td class="v nilai-aman">{_fmt_pct_ringkas(r.get("kelembapan_rata_pct"))}</td>'
        f'<td class="v nilai-tebal">{_fmt_pct_ringkas(r.get("ketersediaan_pct"))}</td>'
        "</tr>"
        for r in pt_rows
    )

    chips_masalah_html, legend_masalah_html, chart_masalah_html = _render_grafik_bermasalah_html(
        bermasalah_rows, g["total"], payload.get("strip_meta")
    )

    baris_alat_html = "".join(
        "<tr>"
        f'<th scope="row"><a class="nama-link" href="/stasiun/{esc(a["imei"])}">{esc(a["name"])}</a>'
        f'<span class="sub-val">{esc(a["uplink"] or "Tanpa uplink")} · {esc(a["imei"])}</span></th>'
        f'<td>{esc(a["pt"])}<span class="sub-val">{esc(a["region"])}</span></td>'
        f'<td>{("<span class=\"st-tenang\"><i class=\"dot dot-ok\" aria-hidden=\"true\"></i>" + esc(a["status"]) + "</span>") if a["status_kelas"] == "s-aktif" else ("<span class=\"tag " + esc(a["status_kelas"]) + "\">" + esc(a["status"]) + "</span>")}'
        f'<span class="sub-val">{esc(a["lama"])}</span></td>'
        f'<td class="kol-waktu">{esc(a["update_terakhir_ringkas"])}</td>'
        f'<td class="v">{a["jam_tmat"]}/{a["jam_target"]}</td>'
        f'<td>{_avail_cell_html(a["ketersediaan_pct"], a["ketersediaan_kelas"], a["ketersediaan_label"])}</td>'
        f'<td class="v">{("<span class=\"nilai-kering\">" + num(a["tmat_cm"]) + " cm</span><span class=\"sub-val nilai-kering\">Kering</span>") if (a["tmat_cm"] is not None and a.get("blok_kering")) else ((num(a["tmat_cm"]) + " cm") if a["tmat_cm"] is not None else "-")}</td>'
        f'<td class="v">{(num(a["tmat_rata_cm"]) + " cm") if a.get("tmat_rata_cm") is not None else "-"}</td>'
        f'<td class="v nilai-hujan">{(num(a["hujan_total_mm"]) + " mm") if a.get("hujan_total_mm") is not None else "-"}</td>'
        f'<td class="v nilai-aman">{_fmt_pct_ringkas(a.get("kelembapan_rata_pct"))}</td>'
        f'<td class="v">{num(a["batt_soc"], 0) + "%" if a["batt_soc"] is not None else "-"}</td>'
        f'<td class="v">{num(a["rtt_ms"], 0) + " ms" if a["rtt_ms"] is not None else "-"}</td>'
        f'<td class="kol-teks">{("<span class=\"masalah-aktif\">" + esc(a["masalah_teks"]) + "</span>") if a["masalah_teks"] else "<span class=\"teks-redup\">-</span>"}</td>'
        f'<td class="kol-teks">{("<span class=\"tag tag-info\">" + esc(a["perhatian_teks"]) + "</span>") if a["perhatian_teks"] else "<span class=\"teks-redup\">-</span>"}</td>'
        "</tr>"
        for a in alat_rows
    )

    rendah_count = sum(
        1 for x in payload["detail_alat"]
        if (not area or x["region"] == area) and x["ketersediaan_pct"] < 70.0
    )

    preset_btns = "".join(
        f'<button type="button" class="chip-btn{" is-active" if hari == val else ""}" '
        f'data-lap-hari="{val}" aria-pressed="{"true" if hari == val else "false"}">{lbl}</button>'
        for val, lbl in ((1, "24 jam"), (7, "7 hari"), (14, "14 hari"), (30, "30 hari"))
    )

    isi = f"""<section class="page-head">
<div class="page-head-main">
<div class="page-title-row"><h1>Laporan ketersediaan data dan masalah</h1></div>
<p class="page-subtitle" id="lap-subtitle">{g["total"]} alat · {esc(payload["rentang_label"])} · Target {payload["jam_target"]} jam per alat</p>
</div>
<div class="page-head-actions">
<button type="button" class="btn" id="btn-salin-lap-slide">{IKON_SLIDE} Salin gabungan slide</button>
<a class="btn btn-primary" id="btn-lap-xlsx-lengkap" href="/unduh/laporan-lengkap.xlsx{q_lengkap}">{IKON_UNDUH} Unduh Excel lengkap (3 sheet)</a>
</div>
</section>
<form class="rentang-bar" id="form-lap-rentang" method="get" action="/laporan">
<div class="preset-group" role="group" aria-label="Pilihan rentang cepat">{preset_btns}</div>
<div class="date-group">
<label>Dari <input type="date" id="lap-dari" name="dari" value="{esc(dari_s)}"></label>
<label>Sampai <input type="date" id="lap-sampai" name="sampai" value="{esc(sampai_s)}"></label>
<button type="submit" class="btn btn-sm">Terapkan</button>
</div>
</form>
<dl class="sorot-grid" aria-label="Ringkasan laporan">
<div class="sorot-item"><dt>Ketersediaan rata-rata</dt><dd id="lap-kpi-avail">{num(g["ketersediaan_pct"])}%</dd><span class="sorot-sub" id="lap-kpi-avail-sub">{g["jam_tmat_total"]} dari {g["jam_target_total"]} jam</span></div>
<div class="sorot-item"><dt>Alat aktif</dt><dd id="lap-kpi-aktif">{g["aktif"]}/{g["total"]}</dd><span class="sorot-sub">sesuai ambang aturan</span></div>
<div class="sorot-item"><dt>Perlu dicek</dt><dd id="lap-kpi-perlu">{g["perlu_dicek"]}</dd><span class="sorot-sub">kirim dan baterai lemah</span></div>
<div class="sorot-item"><dt>Ketersediaan rendah</dt><dd id="lap-kpi-rendah">{rendah_count}</dd><span class="sorot-sub">di bawah 70%</span></div>
</dl>
<div class="laporan-utama-grid">
<section class="card seksi" id="seksi-lap-pt">
<div class="kepala-bagian">
<div class="seksi-judul"><h2>Ringkasan per PT</h2><span class="cnt">{len(pt_rows)}</span></div>
<div class="page-head-actions">
<button type="button" class="btn btn-sm" id="btn-salin-lap-pt">{IKON_GAMBAR} Salin tabel</button>
<a class="btn btn-sm" id="btn-xlsx-lap-pt" href="/unduh/laporan-pt.xlsx{q_pt}">{IKON_UNDUH} Unduh Excel</a>
</div>
</div>
<p class="note" id="lap-last-update">Pembaruan terakhir: {esc(last_update_eyd)}. Rata-rata TMAT, curah hujan, dan kelembapan dihitung per alat pada rentang terpilih lalu dirata-ratakan per PT. Blok Kering dihitung dari TMAT terakhir alat di bawah batas kering aturan.</p>
<p class="catatan" id="lap-pt-status" role="status" aria-live="polite"></p>
<div class="tabel-laporan-wrap"><table class="tabel-laporan" id="tabel-lap-pt">
<caption class="sr-only">Ringkasan ketersediaan data dan masalah per PT</caption>
<thead><tr>
<th scope="col">PT</th><th scope="col">Area</th><th scope="col" class="num">Alat</th>
<th scope="col">Bermasalah</th><th scope="col" class="num">Rata-rata TMAT</th>
<th scope="col" class="num" id="th-lap-kering">Blok Kering ({esc(batas_kering_label)})</th>
<th scope="col" class="num" id="th-lap-hujan">Rata-rata Hujan {esc(periode_label)}</th>
<th scope="col" class="num">Kelembapan</th>
<th scope="col" class="num" id="th-lap-avail">Ketersediaan {esc(periode_label)}</th>
</tr></thead>
<tbody id="tbody-lap-pt">{baris_pt_html or '<tr><td colspan="9" class="kosong-panel">Belum ada data PT.</td></tr>'}</tbody>
<tfoot id="tfoot-lap-pt"><tr class="baris-total">
<th scope="row" colspan="2">Total / Rata-rata{area_suffix}</th>
<td class="v">{g["total"]}</td>
<td class="kol-teks">{_bermasalah_cell_html(g["perlu_dicek"], g.get("ringkasan_bermasalah_rincian") or "")}</td>
<td class="v">{(num(g["tmat_rata_cm"]) + " cm") if g.get("tmat_rata_cm") is not None else "-"}</td>
<td class="v {"nilai-kering" if g.get("blok_kering", 0) > 0 else ""}">{g.get("blok_kering", 0)}</td>
<td class="v nilai-hujan">{(num(g["hujan_rata_mm"]) + " mm") if g.get("hujan_rata_mm") is not None else "-"}</td>
<td class="v nilai-aman">{_fmt_pct_ringkas(g.get("kelembapan_rata_pct"))}</td>
<td class="v nilai-tebal">{_fmt_pct_ringkas(g.get("ketersediaan_pct"))}</td>
</tr></tfoot>
</table></div>
<p class="note lap-footnote" id="lap-catatan-ambang">{esc(catatan_ambang)}</p>
</section>
<section class="card seksi" id="seksi-lap-masalah">
<div class="kepala-bagian">
<div class="seksi-judul"><h2>Alat bermasalah</h2><span class="cnt" id="cnt-lap-masalah">{len(bermasalah_rows)}</span></div>
<div class="page-head-actions">
<button type="button" class="btn btn-sm" id="btn-salin-lap-masalah">{IKON_GAMBAR} Salin grafik</button>
</div>
</div>
<p class="note">Diurutkan dari durasi gangguan terlama. Setiap kotak menunjukkan status kirim per hari (atau per 3 jam pada preset 24 jam). Gambar slide menampilkan paling banyak 8 alat teratas.</p>
<div class="masalah-chips" id="lap-masalah-chips">{chips_masalah_html}</div>
<div class="masalah-legend" id="lap-masalah-legend">{legend_masalah_html}</div>
<p class="catatan" id="lap-masalah-status" role="status" aria-live="polite"></p>
<div class="masalah-chart" id="lap-masalah-chart" role="list" aria-label="Daftar strip status alat bermasalah">{chart_masalah_html}</div>
</section>
</div>
<section class="card seksi" id="seksi-lap-alat">
<div class="kepala-bagian">
<div class="seksi-judul"><h2>Detail per alat</h2><span class="cnt" id="cnt-lap-alat">{len(alat_rows)}</span></div>
<div class="page-head-actions">
<button type="button" class="btn btn-sm" id="btn-salin-lap-alat">{IKON_GAMBAR} Salin gambar</button>
<a class="btn btn-sm" id="btn-xlsx-lap-alat" href="/unduh/laporan-alat.xlsx{q_lengkap}">{IKON_UNDUH} Unduh Excel</a>
</div>
</div>
<p class="note" id="lap-filter-hint">Klik baris PT di tabel atas untuk menyaring detail per PT.</p>
<div class="filter-bar" role="search" aria-label="Saring detail laporan">
<div class="filter-primary">
<div class="search-box">{IKON_CARI}<input type="search" id="lap-search" placeholder="Cari alat, PT, IMEI, masalah..." autocomplete="off" aria-label="Cari alat laporan"></div>
<button type="button" class="chip-btn{" is-active" if hanya_masalah else ""}" id="lap-btn-masalah" aria-pressed="{"true" if hanya_masalah else "false"}">{IKON_FILTER} Hanya perlu dicek</button>
<button type="button" class="btn btn-sm filter-more-btn" id="lap-btn-filter-more" aria-expanded="false" aria-controls="filter-advanced-lap">{IKON_FILTER} Filter lanjutan <span class="filter-more-cnt" id="lap-filter-more-cnt" hidden>0</span></button>
</div>
<div class="filter-advanced" id="filter-advanced-lap">
<select class="select" id="lap-area" aria-label="Pilih area"><option value="">Semua area</option>{area_opts}</select>
<select class="select" id="lap-pt" aria-label="Pilih PT"><option value="">Semua PT</option>{pt_opts}</select>
<select class="select" id="lap-status" aria-label="Pilih status pengiriman">
<option value="">Semua status</option><option value="Aktif">Aktif</option>
<option value="Terlambat">Terlambat</option><option value="Tidak kirim">Tidak kirim</option>
<option value="Tidak ada data">Tidak ada data</option>
</select>
<select class="select" id="lap-avail" aria-label="Pilih kelas ketersediaan">
<option value="">Semua ketersediaan</option><option value="baik">Baik (mulai 90%)</option>
<option value="perhatian">Perhatian (70% sampai 89,9%)</option><option value="rendah">Rendah (di bawah 70%)</option>
</select>
<select class="select" id="lap-sort" aria-label="Urutkan alat laporan">
<option value="ketersediaan-asc">Ketersediaan terendah dulu</option>
<option value="ketersediaan-desc">Ketersediaan tertinggi dulu</option>
<option value="status">Status pengiriman</option>
<option value="update-asc">Update terlama dulu</option>
<option value="pt">Urut per PT</option>
<option value="nama">Nama A sampai Z</option>
</select>
<button type="button" class="btn btn-ghost btn-sm" id="lap-btn-reset" disabled aria-disabled="true">{IKON_RESET} Hapus filter</button>
</div>
</div>
<div class="active-filters" id="lap-active-filters" aria-live="polite" hidden></div>
<p class="catatan" id="lap-alat-status" role="status" aria-live="polite"></p>
<div class="tabel-laporan-wrap"><table class="tabel-laporan" id="tabel-lap-alat">
<caption class="sr-only">Detail ketersediaan data dan status per alat</caption>
<thead><tr>
<th scope="col">Alat</th><th scope="col">PT</th><th scope="col">Status</th>
<th scope="col">Update terakhir</th><th scope="col" class="num">Jam valid</th>
<th scope="col">Ketersediaan</th><th scope="col" class="num">TMAT terakhir</th>
<th scope="col" class="num">Rata-rata TMAT</th>
<th scope="col" class="num" id="th-lap-alat-hujan">Hujan ({esc(periode_label)})</th>
<th scope="col" class="num">Kelembapan</th>
<th scope="col" class="num">Baterai</th><th scope="col" class="num">Jaringan</th>
<th scope="col">Masalah (perlu dicek)</th><th scope="col">Catatan perhatian</th>
</tr></thead>
<tbody id="tbody-lap-alat">{baris_alat_html or '<tr><td colspan="14" class="kosong-panel">Tidak ada alat yang cocok dengan filter ini.</td></tr>'}</tbody>
</table></div>
</section>
<footer class="kaki"><p>Sumber data dari datalab.netra360.id. Pengelompokan masalah mengikuti aturan.py yang sama dengan beranda dan laporan WhatsApp.</p></footer>
<script id="data-laporan" type="application/json">{json_embed(payload)}</script>"""
    return isi, "Laporan ketersediaan data · Arsip TMAT"


def _sensor_pill_html(huruf: str, nama: str, info: dict[str, Any] | None) -> str:
    st = (info or {}).get("status") or "Tanpa data"
    ringkas = (info or {}).get("ringkas") or st
    if st == "Normal":
        cls = "is-ok"
    elif st == "Perhatian":
        cls = "is-warn"
    elif st == "Bermasalah":
        cls = "is-danger"
    else:
        cls = "is-muted"
    tip = f"{nama}: {st} - {ringkas}"
    return (
        f'<span class="sensor-pill {cls}" title="{esc(tip)}" '
        f'aria-label="{esc(nama)} {esc(st)}">{esc(huruf)}</span>'
    )


def _sensor_audit_cards_html(rk: dict[str, Any]) -> str:
    sens = rk.get("sensor") or {}
    diu = rk.get("diurnal") or {}
    out = rk.get("outlier") or {}
    peer = rk.get("peer") or {}

    h_info = sens.get("hujan") or {}
    t_info = sens.get("tmat") or {}
    s_info = sens.get("soil") or {}

    p_meta = (
        f"Pembanding {peer.get('sumber', '-')} ({peer.get('jumlah', 0)} alat, median {num(peer.get('median_hujan_mm'))} mm)"
        if peer.get("jumlah")
        else "Belum ada pembanding hujan aktif"
    )
    t_meta_parts = [f"Cakupan {num(rk.get('cakupan_tmat_pct', 0))}% ({rk.get('jam_tmat', 0)} jam)"]
    if diu.get("amplitudo_cm") is not None:
        t_meta_parts.append(f"Diurnal {num(diu['amplitudo_cm'])} cm")
    if diu.get("r_suhu") is not None:
        t_meta_parts.append(f"r suhu {num(diu['r_suhu'], 2)}")
    t_out = int(out.get("tmat_fisik", 0)) + int(out.get("tmat_spike", 0))
    if t_out:
        t_meta_parts.append(f"{t_out} outlier disaring")
    t_meta = " · ".join(t_meta_parts)

    s_meta_parts = [f"Jenuh >90%: {num(rk.get('persen_jenuh_soil', 0))}% jam"]
    s_out = int(out.get("soil_glitch", 0)) + int(out.get("soil_fisik", 0))
    if s_out:
        s_meta_parts.append(f"{s_out} glitch disaring")
    s_meta = " · ".join(s_meta_parts)

    def _card(judul: str, info: dict[str, Any], meta: str) -> str:
        st = info.get("status") or "-"
        cls = info.get("kelas") or "resp-muted"
        ringkas = info.get("ringkas") or "-"
        return (
            f'<div class="sensor-audit-card">'
            f'<div class="sensor-audit-head">'
            f'<span class="sensor-audit-title">{esc(judul)}</span>'
            f'<span class="tag {esc(cls)}">{esc(st)}</span>'
            f"</div>"
            f'<p class="sensor-audit-desc">{esc(ringkas)}</p>'
            f'<p class="sensor-audit-meta">{esc(meta)}</p>'
            f"</div>"
        )

    return (
        _card("Sensor hujan", h_info, p_meta)
        + _card("Sensor TMAT", t_info, t_meta)
        + _card("Sensor kelembapan tanah", s_info, s_meta)
    )


def halaman_analisis(
    payload: dict[str, Any],
    area: str = "",
    pt: str = "",
    resp_f: str = "",
    health_f: str = "",
) -> tuple[str, str]:
    """Render SSR halaman /analisis (dua dimensi: respons hidrologi dan kesehatan 3 sensor)."""
    hr = payload.get("hitung_respons") or {}
    hk = payload.get("hitung_kesehatan") or {}
    hsb = payload.get("hitung_sensor_bermasalah") or {}
    rows = _filter_analisis_alat(
        payload["ringkasan_alat"], area=area, pt=pt, resp_f=resp_f, health_f=health_f
    )
    hari = int(payload.get("hari") or 14)
    dari_s = payload["dari"]
    sampai_s = payload["sampai"]
    imei_aktif = payload.get("imei_aktif") or ""
    detail = payload.get("detail_aktif") or {}
    rk = detail.get("ringkasan") or {}
    kej = detail.get("kejadian") or []
    aa = payload.get("aturan_analisis") or {}
    ep_min_lbl = num(aa.get("hujan_episode_min_mm", 2.0))
    koreksi_aktif = bool((rk.get("diurnal") or {}).get("koreksi_aktif"))

    area_opts = "".join(
        f'<option value="{esc(a)}"{" selected" if a == area else ""}>{esc(a)}</option>'
        for a in payload["area_list"]
    )
    pt_opts = "".join(
        f'<option value="{esc(p)}"{" selected" if p == pt else ""}>{esc(p)}</option>'
        for p in payload["pt_list"]
    )
    dev_opts = "".join(
        f'<option value="{esc(r["imei"])}"{" selected" if r["imei"] == imei_aktif else ""}>'
        f'{esc(r["name"])} ({esc(r["pt"])} · {esc(r.get("kesehatan_sensor", r["status"]))})</option>'
        for r in payload["ringkasan_alat"]
    )
    preset_btns = "".join(
        f'<button type="button" class="chip-btn{" is-active" if hari == val else ""}" '
        f'data-ana-hari="{val}" aria-pressed="{"true" if hari == val else "false"}">{lbl}</button>'
        for val, lbl in ((7, "7 hari"), (14, "14 hari"), (30, "30 hari"))
    )

    def _baris_alat(r: dict[str, Any]) -> str:
        sens = r.get("sensor") or {}
        pills = (
            '<div class="sensor-pills" aria-label="Status sensor hujan, TMAT, dan tanah">'
            + _sensor_pill_html("H", "Sensor hujan", sens.get("hujan"))
            + _sensor_pill_html("T", "Sensor TMAT", sens.get("tmat"))
            + _sensor_pill_html("K", "Sensor tanah", sens.get("soil"))
            + "</div>"
        )
        med_b = r.get("median_delta_tmat_bersih_cm")
        rasio = r.get("rasio_tmat_per_10mm")
        tmat_cell = (
            f"{num(med_b)}"
            + (f'<span class="sub-val">{num(rasio)} cm/10 mm</span>' if rasio is not None else "")
            if med_b is not None
            else "-"
        )
        med_s = r.get("median_delta_soil_pct")
        soil_cell = f"{num(med_s)}%" if med_s is not None else "-"
        lag = r.get("median_lag_tmat_jam")
        lag_cell = f"{num(lag, 0)} jam" if lag is not None else "-"
        r_ht = r.get("r_hujan_tmat")
        corr_cell = num(r_ht, 2) if r_ht is not None else "-"
        sr = r.get("status_respons") or r.get("status") or "-"
        sr_cls = r.get("status_respons_kelas") or r.get("status_kelas") or "resp-muted"
        ks = r.get("kesehatan_sensor") or "-"
        ks_cls = r.get("kesehatan_kelas") or "resp-muted"
        temuan = r["catatan_sensor"][0] if r.get("catatan_sensor") else r.get("kesimpulan", "")
        sel = r["imei"] == imei_aktif
        return (
            f'<tr class="baris-pt-klik{" is-selected" if sel else ""}" '
            f'data-ana-imei="{esc(r["imei"])}" tabindex="0" aria-selected="{"true" if sel else "false"}">'
            f'<th scope="row">{esc(r["name"])}<span class="sub-val">{esc(r["pt"])} · {esc(r["region"])}</span></th>'
            f'<td><span class="tag {esc(sr_cls)}">{esc(sr)}</span></td>'
            f'<td><div class="health-cell"><span class="tag {esc(ks_cls)}">{esc(ks)}</span>{pills}</div></td>'
            f'<td class="v">{r["jumlah_kejadian"]}</td>'
            f'<td class="v">{num(r["total_hujan_mm"])}</td>'
            f'<td class="v">{tmat_cell}</td>'
            f'<td class="v">{lag_cell}</td>'
            f'<td class="v">{soil_cell}</td>'
            f'<td class="v">{corr_cell}</td>'
            f'<td class="kol-teks">{esc(temuan)}</td>'
            "</tr>"
        )

    baris_ringkasan = "".join(_baris_alat(r) for r in rows)

    def _baris_kej(k: dict[str, Any]) -> str:
        d_b = k.get("delta_tmat_bersih_cm")
        d_a = k.get("delta_tmat_cm")
        tmat_delta_cell = (
            f"{num(d_b)}"
            + (
                f'<span class="sub-val">aktual {num(d_a)}</span>'
                if (d_a is not None and d_b is not None and abs(d_a - d_b) >= 0.2)
                else ""
            )
            if d_b is not None
            else (num(d_a) if d_a is not None else "-")
        )
        rasio_k = k.get("rasio_tmat_per_10mm")
        return (
            "<tr>"
            f'<th scope="row">{esc(k["mulai_label"])}<span class="sub-val">{k["durasi_jam"]} jam hujan</span></th>'
            f'<td class="v">{num(k["total_hujan_mm"])}</td>'
            f'<td class="v">{num(k["puncak_hujan_mm"])}</td>'
            f'<td class="v">{num(k["tmat_awal_cm"]) if k["tmat_awal_cm"] is not None else "-"} &rarr; {num(k["tmat_puncak_cm"]) if k["tmat_puncak_cm"] is not None else "-"}</td>'
            f'<td class="v">{tmat_delta_cell}</td>'
            f'<td class="v">{num(rasio_k) if rasio_k is not None else "-"}</td>'
            f'<td class="v">{str(k["lag_tmat_jam"]) + " jam" if k["lag_tmat_jam"] is not None else "-"}</td>'
            f'<td class="v">{num(k["soil_awal_pct"]) + "%" if k["soil_awal_pct"] is not None else "-"} &rarr; {num(k["soil_puncak_pct"]) + "%" if k["soil_puncak_pct"] is not None else "-"}</td>'
            f'<td class="v">{num(k["delta_soil_pct"]) + "%" if k["delta_soil_pct"] is not None else "-"}</td>'
            f'<td><span class="tag {esc(k["status_kelas"])}">{esc(k["status"])}</span></td>'
            "</tr>"
        )

    baris_kej = "".join(_baris_kej(k) for k in kej)

    q_ana = qs(hari=str(hari), area=area, pt=pt, resp=resp_f, health=health_f)
    q_kej = qs(hari=str(hari))

    sub_curiga = (
        f"{hsb.get('hujan', 0)} hujan, {hsb.get('tmat', 0)} TMAT, {hsb.get('soil', 0)} tanah"
        + (f" · {hk.get('Perhatian', 0)} perhatian" if hk.get("Perhatian", 0) else "")
    )
    dkpi_tmat = rk.get("median_delta_tmat_bersih_cm")
    dkpi_tmat_sub = (
        (f"rasio {num(rk['rasio_tmat_per_10mm'])} cm/10 mm" if rk.get("rasio_tmat_per_10mm") is not None else "")
        + (
            (" · " if rk.get("rasio_tmat_per_10mm") is not None else "")
            + f"jeda {num(rk['median_lag_tmat_jam'], 0)} jam"
            if rk.get("median_lag_tmat_jam") is not None
            else ""
        )
    ) or "tanpa episode hujan bermakna"
    peer_d = rk.get("peer") or {}
    dkpi_hujan_sub = f"{rk.get('jumlah_kejadian', 0)} episode" + (
        f" · {peer_d.get('sumber')} med {num(peer_d.get('median_hujan_mm'))} mm"
        if peer_d.get("jumlah")
        else ""
    )
    dkpi_corr = rk.get("r_hujan_tmat")
    dkpi_corr_sub = (
        f"TMAT-tanah: {num(rk['r_tmat_soil'], 2)}"
        if rk.get("r_tmat_soil") is not None
        else "pasangan data belum cukup"
    )
    diu_d = rk.get("diurnal") or {}
    if diu_d.get("r_suhu") is not None:
        dkpi_corr_sub += f" · suhu: {num(diu_d['r_suhu'], 2)}"

    isi = f"""<section class="page-head">
<div class="page-head-main">
<div class="page-title-row"><h1>Analisis hujan, TMAT, dan kelembapan tanah</h1></div>
<p class="page-subtitle" id="ana-subtitle">{payload["total_alat"]} alat · {esc(payload["rentang_label"])} · Episode hujan minimal {ep_min_lbl} mm, jeda respons 24 jam pasca-hujan</p>
</div>
</section>
<form class="rentang-bar" id="form-ana-rentang" method="get" action="/analisis">
<div class="preset-group" role="group" aria-label="Pilihan rentang analisis">{preset_btns}</div>
<div class="date-group">
<label>Dari <input type="date" id="ana-dari" name="dari" value="{esc(dari_s)}"></label>
<label>Sampai <input type="date" id="ana-sampai" name="sampai" value="{esc(sampai_s)}"></label>
<button type="submit" class="btn btn-sm">Terapkan</button>
</div>
</form>
<dl class="sorot-grid" aria-label="Ringkasan respons hidrologi dan kesehatan sensor">
<div class="sorot-item"><dt>Respons jelas</dt><dd id="ana-kpi-jelas">{hr.get("Respons jelas", 0)}</dd><span class="sorot-sub">TMAT dan tanah naik konsisten</span></div>
<div class="sorot-item"><dt>Respons sebagian / lemah</dt><dd id="ana-kpi-sebagian">{hr.get("Respons sebagian", 0) + hr.get("Tidak merespons", 0)}</dd><span class="sorot-sub" id="ana-kpi-sebagian-sub">{hr.get("Respons sebagian", 0)} sebagian · {hr.get("Tidak merespons", 0)} tidak merespons</span></div>
<div class="sorot-item"><dt>Sensor bermasalah</dt><dd id="ana-kpi-curiga">{hk.get("Bermasalah", 0)}</dd><span class="sorot-sub" id="ana-kpi-curiga-sub">{esc(sub_curiga)}</span></div>
<div class="sorot-item"><dt>Tanpa hujan / kurang data</dt><dd id="ana-kpi-kering">{hr.get("Belum ada hujan", 0) + hr.get("Data belum cukup", 0)}</dd><span class="sorot-sub" id="ana-kpi-kering-sub">{hr.get("Belum ada hujan", 0)} tanpa hujan · {hr.get("Data belum cukup", 0)} kurang data</span></div>
</dl>
<section class="card seksi" id="seksi-ana-ringkasan">
<div class="kepala-bagian">
<div class="seksi-judul"><h2>Ringkasan respons dan kesehatan sensor</h2><span class="cnt" id="cnt-ana-alat">{len(rows)}</span></div>
<div class="page-head-actions">
<button type="button" class="btn btn-sm" id="btn-salin-ana-ringkasan">{IKON_GAMBAR} Salin gambar</button>
<a class="btn btn-sm" id="btn-xlsx-ana-ringkasan" href="/unduh/analisis.xlsx{q_ana}">{IKON_UNDUH} Unduh Excel</a>
</div>
</div>
<p class="note">Penilaian dipisah menjadi <b>Respons hidrologi</b> (berbasis median dan konsistensi episode hujan) serta <b>Kesehatan sensor</b> (indikator <b>H</b> hujan, <b>T</b> TMAT, <b>K</b> kelembapan tanah). Outlier fisik, spike sesaat, dan glitch 0% disaring otomatis sebelum perhitungan; klik baris alat untuk membuka rincian dan grafik di bawah.</p>
<div class="filter-bar" role="search" aria-label="Saring analisis sensor">
<div class="filter-primary">
<div class="search-box">{IKON_CARI}<input type="search" id="ana-search" placeholder="Cari alat, PT, atau temuan sensor..." autocomplete="off" aria-label="Cari alat analisis"></div>
<button type="button" class="btn btn-sm filter-more-btn" id="ana-btn-filter-more" aria-expanded="false" aria-controls="filter-advanced-ana">{IKON_FILTER} Filter lanjutan <span class="filter-more-cnt" id="ana-filter-more-cnt" hidden>0</span></button>
</div>
<div class="filter-advanced" id="filter-advanced-ana">
<select class="select" id="ana-area" aria-label="Pilih area"><option value="">Semua area</option>{area_opts}</select>
<select class="select" id="ana-pt" aria-label="Pilih PT"><option value="">Semua PT</option>{pt_opts}</select>
<select class="select" id="ana-health" aria-label="Pilih kesehatan sensor">
<option value="">Semua kesehatan sensor</option>
<option value="Bermasalah"{" selected" if health_f == "Bermasalah" else ""}>Bermasalah</option>
<option value="Perhatian"{" selected" if health_f == "Perhatian" else ""}>Perhatian</option>
<option value="Normal"{" selected" if health_f == "Normal" else ""}>Normal</option>
<option value="Data belum cukup"{" selected" if health_f == "Data belum cukup" else ""}>Data belum cukup</option>
</select>
<select class="select" id="ana-resp" aria-label="Pilih respons hidrologi">
<option value="">Semua respons hidrologi</option>
<option value="Respons jelas"{" selected" if resp_f == "Respons jelas" else ""}>Respons jelas</option>
<option value="Respons sebagian"{" selected" if resp_f == "Respons sebagian" else ""}>Respons sebagian</option>
<option value="Tidak merespons"{" selected" if resp_f == "Tidak merespons" else ""}>Tidak merespons</option>
<option value="Belum ada hujan"{" selected" if resp_f == "Belum ada hujan" else ""}>Belum ada hujan</option>
<option value="Data belum cukup"{" selected" if resp_f == "Data belum cukup" else ""}>Data belum cukup</option>
</select>
<select class="select" id="ana-sort" aria-label="Urutkan alat analisis">
<option value="prioritas">Prioritas temuan</option>
<option value="hujan-desc">Total hujan tertinggi</option>
<option value="tmat-desc">Median naik TMAT tertinggi</option>
<option value="rasio-desc">Rasio cm/10 mm tertinggi</option>
<option value="corr-desc">Korelasi hujan-TMAT tertinggi</option>
<option value="nama">Nama A sampai Z</option>
</select>
<button type="button" class="btn btn-ghost btn-sm" id="ana-btn-reset" disabled aria-disabled="true">{IKON_RESET} Hapus filter</button>
</div>
</div>
<div class="active-filters" id="ana-active-filters" aria-live="polite" hidden></div>
<p class="catatan" id="ana-ringkasan-status" role="status" aria-live="polite"></p>
<div class="tabel-laporan-wrap"><table class="tabel-laporan" id="tabel-ana-ringkasan">
<caption class="sr-only">Ringkasan respons hidrologi dan kesehatan sensor hujan, TMAT, dan kelembapan tanah per alat</caption>
<thead><tr>
<th scope="col">Alat</th><th scope="col">Respons hidrologi</th><th scope="col">Kesehatan sensor</th>
<th scope="col" class="num">Kejadian</th><th scope="col" class="num">Hujan mm</th>
<th scope="col" class="num">Median naik TMAT</th><th scope="col" class="num">Jeda median</th>
<th scope="col" class="num">Naik tanah</th><th scope="col" class="num">r Hujan-TMAT</th>
<th scope="col">Temuan utama</th>
</tr></thead>
<tbody id="tbody-ana-ringkasan">{baris_ringkasan or '<tr><td colspan="10" class="kosong-panel">Belum ada data analisis.</td></tr>'}</tbody>
</table></div>
</section>
<section class="card seksi" id="seksi-ana-detail">
<div class="analisis-detail-head">
<div>
<div class="page-title-row">
<h2 id="ana-detail-nama">{esc(rk.get("name") or "Pilih alat")}</h2>
<span class="tag {esc(rk.get("status_respons_kelas") or rk.get("status_kelas") or "resp-muted")}" id="ana-detail-badge">{esc(rk.get("status_respons") or rk.get("status") or "-")}</span>
<span class="tag {esc(rk.get("kesehatan_kelas") or "resp-muted")}" id="ana-detail-health-badge">Sensor: {esc(rk.get("kesehatan_sensor") or "-")}</span>
</div>
<p class="card-sub" id="ana-detail-meta">{esc((rk.get("pt") or "") + " · " + (rk.get("region") or "") + ((" · " + rk["estate"]) if rk.get("estate") else ""))}</p>
</div>
<div class="page-head-actions">
<select class="select" id="ana-device-select" aria-label="Pilih alat untuk grafik analisis">{dev_opts}</select>
<a class="btn btn-sm" id="ana-detail-link" href="/stasiun/{esc(imei_aktif)}">Halaman stasiun</a>
</div>
</div>
<div class="kesimpulan-box">
<p id="ana-detail-kesimpulan">{esc(rk.get("kesimpulan") or "Pilih alat pada tabel di atas untuk melihat rincian respons.")}</p>
<ul id="ana-detail-catatan" hidden></ul>
</div>
<div class="sensor-audit-grid" id="ana-sensor-grid" aria-label="Audit kesehatan tiga sensor">{_sensor_audit_cards_html(rk)}</div>
<dl class="sorot-grid" aria-label="Angka kunci alat terpilih">
<div class="sorot-item"><dt>Total hujan</dt><dd id="ana-dkpi-hujan">{num(rk.get("total_hujan_mm"))} mm</dd><span class="sorot-sub" id="ana-dkpi-hujan-sub">{esc(dkpi_hujan_sub)}</span></div>
<div class="sorot-item"><dt>Median naik TMAT bersih</dt><dd id="ana-dkpi-tmat">{(num(dkpi_tmat) + " cm") if dkpi_tmat is not None else "-"}</dd><span class="sorot-sub" id="ana-dkpi-tmat-sub">{esc(dkpi_tmat_sub)}</span></div>
<div class="sorot-item"><dt>Median naik tanah</dt><dd id="ana-dkpi-soil">{(num(rk["median_delta_soil_pct"]) + "%") if rk.get("median_delta_soil_pct") is not None else "-"}</dd><span class="sorot-sub" id="ana-dkpi-soil-sub">jenuh di atas 90%: {num(rk.get("persen_jenuh_soil", 0))}% jam</span></div>
<div class="sorot-item"><dt>Korelasi hujan-TMAT (Spearman)</dt><dd id="ana-dkpi-corr">{num(dkpi_corr, 2) if dkpi_corr is not None else "-"}</dd><span class="sorot-sub" id="ana-dkpi-corr-sub">{esc(dkpi_corr_sub)}</span></div>
</dl>
<figure class="grafik">
<figcaption class="grafik-kepala">
<span class="legenda-series">
<span class="leg-item"><i class="sw sw-tmat" aria-hidden="true"></i>TMAT bersih (cm)</span>
<span class="leg-item" id="ana-leg-diurnal"{" hidden" if not koreksi_aktif else ""}><i class="sw sw-diurnal" aria-hidden="true"></i>TMAT koreksi diurnal</span>
<span class="leg-item"><i class="sw sw-tanah" aria-hidden="true"></i>Kelembapan tanah (%)</span>
<span class="leg-item"><i class="sw sw-hujan" aria-hidden="true"></i>Curah hujan (mm)</span>
<span class="leg-item"><i class="sw sw-band" aria-hidden="true"></i>Episode hujan</span>
<span class="leg-item"><i class="sw sw-outlier" aria-hidden="true"></i>Outlier disaring</span>
</span>
<span class="grafik-tombol">
<label class="ana-toggle-btn" id="ana-toggle-diurnal-wrap"{" hidden" if not koreksi_aktif else ""}><input type="checkbox" id="ana-toggle-diurnal"> Kurva koreksi diurnal</label>
<span class="card-sub" id="ana-grafik-rentang">{esc(payload["rentang_label"])}</span>
<button class="btn btn-primary btn-sm" type="button" id="btn-salin-ana-grafik">{IKON_GAMBAR} Salin gambar</button>
</span>
</figcaption>
<svg id="grafik-analisis" class="plot" role="img" aria-label="Grafik perbandingan curah hujan, TMAT, dan kelembapan tanah"></svg>
<div id="ana-grafik-tip" class="grafik-tip" hidden></div>
<p class="catatan" id="ana-grafik-status" role="status" aria-live="polite"></p>
</figure>
<div class="kepala-bagian sub-bagian">
<div class="seksi-judul"><h3>Rincian kejadian hujan</h3><span class="cnt" id="cnt-ana-kejadian">{len(kej)}</span></div>
<div class="page-head-actions">
<button type="button" class="btn btn-sm" id="btn-salin-ana-kejadian">{IKON_GAMBAR} Salin gambar</button>
<a class="btn btn-sm" id="btn-xlsx-ana-kejadian" href="/unduh/analisis/{esc(imei_aktif)}.xlsx{q_kej}">{IKON_UNDUH} Unduh Excel</a>
</div>
</div>
<p class="catatan" id="ana-kejadian-status" role="status" aria-live="polite"></p>
<div class="tabel-laporan-wrap"><table class="tabel-laporan" id="tabel-ana-kejadian">
<caption class="sr-only">Rincian setiap episode hujan beserta perubahan TMAT aktual, bersih, rasio per 10 mm, dan kelembapan tanah</caption>
<thead><tr>
<th scope="col">Mulai WIB</th><th scope="col" class="num">Total hujan mm</th><th scope="col" class="num">Puncak mm/jam</th>
<th scope="col" class="num">TMAT awal ke puncak</th><th scope="col" class="num">Naik TMAT bersih</th>
<th scope="col" class="num">cm/10 mm</th><th scope="col" class="num">Jeda puncak</th>
<th scope="col" class="num">Tanah awal ke puncak</th><th scope="col" class="num">Naik tanah %</th>
<th scope="col">Penilaian</th>
</tr></thead>
<tbody id="tbody-ana-kejadian">{baris_kej or f'<tr><td colspan="10" class="kosong-panel">Belum ada kejadian hujan minimal {ep_min_lbl} mm pada rentang ini.</td></tr>'}</tbody>
</table></div>
</section>
<footer class="kaki"><p>Sumber data dari datalab.netra360.id. Episode hujan digabung bila jeda kering kurang dari 6 jam dengan total minimal {ep_min_lbl} mm; jendela respons dihitung hingga 24 jam setelah hujan berhenti.</p></footer>
<script id="data-analisis" type="application/json">{json_embed(payload)}</script>"""
    return isi, "Analisis sensor · Arsip TMAT"


class _RateLimiter:
    """Pembatas laju permintaan per IP berbasis jendela 60 detik (thread-safe)."""

    def __init__(
        self,
        general_rpm: int | None = None,
        heavy_rpm: int | None = None,
        asset_rpm: int | None = None,
        window_seconds: int = 60,
        max_keys: int = 4096,
    ) -> None:
        gen = (
            _env_int("WEB_RATE_LIMIT_RPM", 120, 0, 100000)
            if general_rpm is None
            else max(0, int(general_rpm))
        )
        hvy = (
            _env_int("WEB_HEAVY_RATE_LIMIT_RPM", 25, 0, 100000)
            if heavy_rpm is None
            else max(0, int(heavy_rpm))
        )
        ast = (
            (max(360, gen * 3) if gen > 0 else 0)
            if asset_rpm is None
            else max(0, int(asset_rpm))
        )
        self.limits = {"general": gen, "heavy": hvy, "asset": ast}
        self.window = max(1, int(window_seconds))
        self.max_keys = max(64, int(max_keys))
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], tuple[float, int]] = {}

    def _prune(self, now: float) -> None:
        expired = [k for k, (reset_at, _) in self._buckets.items() if now >= reset_at]
        for k in expired:
            self._buckets.pop(k, None)
        if len(self._buckets) >= self.max_keys:
            # Hapus entri paling dekat kedaluwarsa agar memori tetap terbatas
            urut = sorted(self._buckets.items(), key=lambda kv: kv[1][0])
            buang = max(1, len(self._buckets) - self.max_keys + 1)
            for k, _ in urut[:buang]:
                self._buckets.pop(k, None)

    def allow(self, ip: str, bucket: str = "general") -> tuple[bool, int]:
        limit = self.limits.get(bucket, self.limits["general"])
        if limit <= 0:
            return True, 0
        now = time.monotonic()
        key = (bucket, ip or "unknown")
        with self._lock:
            entry = self._buckets.get(key)
            if entry is None or now >= entry[0]:
                if len(self._buckets) >= self.max_keys:
                    self._prune(now)
                self._buckets[key] = (now + self.window, 1)
                return True, 0
            reset_at, count = entry
            if count >= limit:
                retry = max(1, int(reset_at - now) + 1)
                return False, retry
            self._buckets[key] = (reset_at, count + 1)
            return True, 0


class ServerTMAT(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        *,
        max_concurrent: int | None = None,
        rate_limiter: _RateLimiter | None = None,
    ) -> None:
        cap = (
            _env_int("WEB_MAX_CONCURRENT", 32, 1, 512)
            if max_concurrent is None
            else max(1, int(max_concurrent))
        )
        self._req_sem = threading.BoundedSemaphore(cap)
        self.rate_limiter = rate_limiter if rate_limiter is not None else _RateLimiter()
        super().__init__(server_address, RequestHandlerClass)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._req_sem.acquire(blocking=False):
            try:
                body = b"Server sedang sibuk. Coba lagi beberapa detik lagi.\n"
                head = (
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Content-Type: text/plain; charset=utf-8\r\n"
                    b"Retry-After: 5\r\n"
                    b"X-Content-Type-Options: nosniff\r\n"
                    b"Connection: close\r\n"
                    + f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
                )
                request.sendall(head + body)
            except OSError:
                pass
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._req_sem.release()


class Handler(BaseHTTPRequestHandler):
    db_path: Path = DEFAULT_DB
    server_version = "tmat"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 15

    def version_string(self) -> str:
        return "tmat"

    def _client_ip(self) -> str:
        ip = self.client_address[0] if self.client_address else "unknown"
        if _env_bool("TRUST_PROXY", False):
            xff = (self.headers.get("X-Forwarded-For") or "").strip()
            if xff:
                first = xff.split(",", 1)[0].strip()
                if first:
                    return first
        return ip

    def _is_https(self) -> bool:
        if _env_bool("WEB_HSTS", False):
            return True
        if _env_bool("TRUST_PROXY", False):
            proto = (self.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
            return proto == "https"
        return False

    def _kirim_header_keamanan(self, *, is_html: bool = False, is_svg: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        )
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if is_html:
            self.send_header("Content-Security-Policy", CSP_HTML)
        elif is_svg:
            self.send_header("Content-Security-Policy", CSP_SVG)
        if self._is_https():
            self.send_header(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )

    def _kirim_error_ringkas(
        self,
        kode: int,
        pesan: str,
        *,
        is_api: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if is_api:
            data = json.dumps({"error": pesan}, ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        else:
            data = (pesan + "\n").encode("utf-8")
            ctype = "text/plain; charset=utf-8"
        self.send_response(kode)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self._kirim_header_keamanan(is_html=False)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        _ = message, explain
        teks = {
            400: "Permintaan tidak valid.",
            404: "Halaman tidak ditemukan.",
            405: "Metode tidak diizinkan.",
            414: "Alamat URL terlalu panjang.",
            429: "Terlalu banyak permintaan. Coba lagi sebentar lagi.",
            501: "Metode tidak didukung.",
        }.get(code, "Permintaan tidak dapat diproses.")
        is_api = (getattr(self, "path", "") or "").startswith("/api/")
        self._kirim_error_ringkas(code, teks, is_api=is_api)

    def _tolak_metode(self) -> None:
        is_api = (self.path or "").startswith("/api/")
        self._kirim_error_ringkas(
            405,
            "Metode tidak diizinkan. Gunakan GET atau HEAD.",
            is_api=is_api,
            extra_headers={"Allow": "GET, HEAD"},
        )

    def do_POST(self) -> None:  # noqa: N802
        self._tolak_metode()

    def do_PUT(self) -> None:  # noqa: N802
        self._tolak_metode()

    def do_DELETE(self) -> None:  # noqa: N802
        self._tolak_metode()

    def do_PATCH(self) -> None:  # noqa: N802
        self._tolak_metode()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._tolak_metode()

    def do_TRACE(self) -> None:  # noqa: N802
        self._tolak_metode()

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        if len(self.path) > MAX_URL_LENGTH:
            self._kirim_error_ringkas(414, "Alamat URL terlalu panjang.", is_api=self.path.startswith("/api/"))
            return

        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            self.log_message("galat internal pada %s", self.path[:120])
            if not getattr(self, "_headers_buffer", None):
                try:
                    self._kirim_error_ringkas(
                        500,
                        "Terjadi gangguan di server. Coba muat ulang beberapa saat lagi.",
                        is_api=(self.path or "").startswith("/api/"),
                    )
                except OSError:
                    pass

    def _handle_get(self) -> None:
        url = urlparse(self.path)
        path = url.path

        limiter = getattr(self.server, "rate_limiter", None)
        if limiter is not None:
            if path.startswith("/assets/"):
                bucket = "asset"
            elif path.startswith("/unduh/") or path.startswith("/api/analisis"):
                bucket = "heavy"
            else:
                bucket = "general"
            allowed, retry_after = limiter.allow(self._client_ip(), bucket)
            if not allowed:
                self._kirim_error_ringkas(
                    429,
                    "Terlalu banyak permintaan. Coba lagi sebentar lagi.",
                    is_api=path.startswith("/api/"),
                    extra_headers={"Retry-After": str(retry_after)},
                )
                return

        q = parse_qs(url.query)
        area = (q.get("area", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        pt = (q.get("pt", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        masalah = q.get("masalah", ["0"])[0] == "1"
        q_cari = (q.get("q", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        status_f = (q.get("status", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        zona_f = (q.get("zona", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        uplink_f = (q.get("uplink", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        perhatian_f = (q.get("perhatian", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        avail_f = (q.get("avail", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        resp_f = (q.get("resp", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        health_f = (q.get("health", [""])[0] or "").strip()[:MAX_QUERY_LEN]
        imei_q = _valid_imei(q.get("imei", [""])[0] or "")
        sort_f = (q.get("sort", ["default"])[0] or "default").strip()[:MAX_QUERY_LEN]

        dari = (q.get("dari", [""])[0] or "").strip()[:20]
        sampai = (q.get("sampai", [""])[0] or "").strip()[:20]
        urut = (q.get("urut", ["waktu"])[0] or "waktu").strip()[:20]
        arah = (q.get("arah", ["desc"])[0] or "desc").strip()[:10]
        try:
            hal = max(1, int(q.get("hal", ["1"])[0]))
        except ValueError:
            hal = 1
        try:
            per = int(q.get("per", ["50"])[0])
        except ValueError:
            per = 50
        hari_raw = (q.get("hari", [""])[0] or "").strip()
        try:
            hari_num = max(1, min(90, int(hari_raw))) if hari_raw else 0
        except ValueError:
            hari_num = 0
        hari = max(1, min(60, hari_num or 14))
        hari_lap = hari_num or 7
        hari_ana = hari_num or 14

        if path.startswith("/assets/"):
            self.kirim_aset(path[len("/assets/") :], versioned=("v" in q))
            return

        aturan = muat_aturan()
        aturan_analisis = muat_aturan_analisis()
        sekarang = datetime.now(timezone.utc)

        try:
            conn = open_db(self.db_path)
        except sqlite3.Error:
            if path == "/healthz":
                self.kirim_json(
                    503,
                    {
                        "ok": False,
                        "status": "db_error",
                        "error": "Arsip sedang tidak bisa dibuka.",
                    },
                )
                return
            if path.startswith("/api/"):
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
            if path == "/healthz":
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
            elif path == "/api/matriks.json":
                self.kirim_json(200, build_matriks_payload(conn, sekarang, aturan))
            elif path == "/api/laporan.json":
                self.kirim_json(
                    200,
                    build_laporan_payload(
                        conn, dari=dari, sampai=sampai, hari=hari_lap,
                        sekarang=sekarang, aturan=aturan,
                    ),
                )
            elif path == "/api/analisis.json":
                self.kirim_json(
                    200,
                    build_analisis_payload(
                        conn, dari=dari, sampai=sampai, hari=hari_ana,
                        imei_aktif=imei_q, sekarang=sekarang, aturan=aturan,
                        aturan_analisis=aturan_analisis,
                    ),
                )
            elif path.startswith("/api/analisis/") and path.endswith(".json"):
                imei = _valid_imei(path[len("/api/analisis/") : -len(".json")])
                if not imei:
                    self.kirim_json(404, {"error": "Alat tidak ditemukan"})
                    return
                payload_a = build_analisis_stasiun_payload(
                    conn, imei, dari=dari, sampai=sampai, hari=hari_ana,
                    sekarang=sekarang, aturan=aturan,
                    aturan_analisis=aturan_analisis,
                )
                if payload_a is None:
                    self.kirim_json(404, {"error": "Alat tidak ditemukan", "imei": imei})
                else:
                    self.kirim_json(200, payload_a)
            elif path.startswith("/api/stasiun/") and path.endswith(".json"):
                imei = _valid_imei(path[len("/api/stasiun/") : -len(".json")])
                if not imei:
                    self.kirim_json(404, {"error": "Alat tidak ditemukan"})
                    return
                payload = build_stasiun_payload(
                    conn, imei, dari=dari, sampai=sampai, hari=hari,
                    sekarang=sekarang, aturan=aturan,
                )
                if payload is None:
                    self.kirim_json(404, {"error": "Alat tidak ditemukan", "imei": imei})
                else:
                    self.kirim_json(200, payload)
            elif path == "/":
                payload = build_matriks_payload(conn, sekarang, aturan)
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = (
                    _sidebar_counts_from_payload(payload)
                )
                isi, _dateline, judul = halaman_matriks(
                    conn, area, pt, masalah, sekarang, aturan, payload=payload
                )
                scripts = (
                    f'<script src="{asset_url("tabel_gambar.js")}"></script>'
                    f'<script src="{asset_url("dashboard.js")}"></script>'
                )
                self.kirim(
                    200,
                    render(
                        judul,
                        isi,
                        render_topbar("Ringkasan", None, show_sync=True),
                        render_sidebar(
                            stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                            area, pt, masalah, is_dashboard=True, active_page="ringkasan",
                        ),
                        render_dashboard_overlays() + render_image_preview_modal() + render_cmd_overlay(),
                        scripts,
                    ),
                )
            elif path == "/laporan":
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = _sidebar_counts(
                    conn, sekarang, aturan
                )
                payload_l = build_laporan_payload(
                    conn, dari=dari, sampai=sampai, hari=hari_lap,
                    sekarang=sekarang, aturan=aturan,
                )
                isi, judul = halaman_laporan(payload_l, area=area, pt=pt, hanya_masalah=masalah)
                scripts = (
                    f'<script src="{asset_url("tabel_gambar.js")}"></script>'
                    f'<script src="{asset_url("laporan.js")}"></script>'
                    f'<script src="{asset_url("dashboard.js")}"></script>'
                )
                self.kirim(
                    200,
                    render(
                        judul,
                        isi,
                        render_topbar("Laporan", ("Arsip TMAT", "/"), show_sync=False),
                        render_sidebar(
                            stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                            "", "", False, is_dashboard=False, active_page="laporan",
                        ),
                        render_image_preview_modal() + render_cmd_overlay(),
                        scripts,
                    ),
                )
            elif path == "/analisis":
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = _sidebar_counts(
                    conn, sekarang, aturan
                )
                payload_a = build_analisis_payload(
                    conn, dari=dari, sampai=sampai, hari=hari_ana,
                    imei_aktif=imei_q, sekarang=sekarang, aturan=aturan,
                    aturan_analisis=aturan_analisis,
                )
                isi, judul = halaman_analisis(
                    payload_a, area=area, pt=pt, resp_f=resp_f, health_f=health_f
                )
                scripts = (
                    f'<script src="{asset_url("tabel_gambar.js")}"></script>'
                    f'<script src="{asset_url("analisis.js")}"></script>'
                    f'<script src="{asset_url("dashboard.js")}"></script>'
                )
                self.kirim(
                    200,
                    render(
                        judul,
                        isi,
                        render_topbar("Analisis sensor", ("Arsip TMAT", "/"), show_sync=False),
                        render_sidebar(
                            stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah,
                            "", "", False, is_dashboard=False, active_page="analisis",
                        ),
                        render_image_preview_modal() + render_cmd_overlay(),
                        scripts,
                    ),
                )
            elif path in (
                "/unduh/laporan-pt.xlsx",
                "/unduh/laporan-alat.xlsx",
                "/unduh/laporan-lengkap.xlsx",
            ):
                payload_l = build_laporan_payload(
                    conn, dari=dari, sampai=sampai, hari=hari_lap,
                    sekarang=sekarang, aturan=aturan,
                )
                pt_rows = [r for r in payload_l["ringkasan_pt"] if (not area or r["region"] == area)]
                alat_rows = _filter_laporan_alat(
                    payload_l["detail_alat"],
                    area=area, pt=pt, status_f=status_f, avail_f=avail_f,
                    masalah=masalah, q_cari=q_cari,
                    sort_f=sort_f if sort_f != "default" else "ketersediaan-asc",
                )
                g_l = (
                    hitung_ringkasan_global_pt(pt_rows, payload_l["sampai"])
                    if area
                    else payload_l["ringkasan_global"]
                )
                periode_lbl = payload_l.get("periode_label") or f"{hari_lap} hari"
                kering_lbl = payload_l.get("batas_kering_label") or "<40 cm"
                last_upd = (
                    g_l.get("last_update_eyd")
                    or payload_l.get("last_update_eyd")
                    or g_l.get("last_update_tanggal")
                    or payload_l.get("last_update_tanggal")
                    or ""
                )
                if last_upd:
                    last_upd = f"{last_upd} {datetime.now(WIB).strftime('%H:%M WIB')}"
                catatan_ambang = payload_l.get("catatan_ambang") or ""
                bermasalah_rows = [
                    x for x in (payload_l.get("alat_bermasalah") or [])
                    if (not area or x["region"] == area)
                ]
                if path == "/unduh/laporan-pt.xlsx":
                    data = xlsx_laporan_pt(
                        pt_rows,
                        g_l,
                        periode_label=periode_lbl,
                        batas_kering_label=kering_lbl,
                        last_update=last_upd,
                        area=area,
                        catatan_ambang=catatan_ambang,
                    )
                    nama_xlsx = f"laporan-pt-{payload_l['sampai']}.xlsx"
                elif path == "/unduh/laporan-alat.xlsx":
                    data = xlsx_laporan_alat(
                        alat_rows,
                        periode_label=periode_lbl,
                        last_update=last_upd,
                    )
                    nama_xlsx = f"laporan-alat-{payload_l['sampai']}.xlsx"
                else:
                    data = xlsx_laporan_lengkap(
                        pt_rows,
                        alat_rows,
                        g_l,
                        periode_label=periode_lbl,
                        batas_kering_label=kering_lbl,
                        last_update=last_upd,
                        area=area,
                        catatan_ambang=catatan_ambang,
                        alat_bermasalah=bermasalah_rows,
                    )
                    nama_xlsx = f"laporan-lengkap-{payload_l['sampai']}.xlsx"
                self.kirim_berkas(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    nama_xlsx,
                )
            elif path == "/unduh/analisis.xlsx":
                payload_a = build_analisis_payload(
                    conn, dari=dari, sampai=sampai, hari=hari_ana,
                    sekarang=sekarang, aturan=aturan,
                    aturan_analisis=aturan_analisis,
                )
                rows_a = _filter_analisis_alat(
                    payload_a["ringkasan_alat"],
                    area=area, pt=pt, resp_f=resp_f, health_f=health_f, q_cari=q_cari,
                    sort_f=sort_f if sort_f != "default" else "prioritas",
                )
                data = xlsx_analisis_ringkasan(rows_a)
                self.kirim_berkas(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    f"analisis-sensor-{payload_a['sampai']}.xlsx",
                )
            elif path.startswith("/unduh/analisis/") and path.endswith(".xlsx"):
                imei = _valid_imei(path[len("/unduh/analisis/") : -len(".xlsx")])
                if not imei:
                    self._kirim_error_ringkas(404, "Alat tidak ditemukan.")
                    return
                payload_a = build_analisis_stasiun_payload(
                    conn, imei, dari=dari, sampai=sampai, hari=hari_ana,
                    sekarang=sekarang, aturan=aturan,
                    aturan_analisis=aturan_analisis,
                )
                if payload_a is None:
                    self._kirim_error_ringkas(404, "Alat tidak ditemukan.")
                    return
                rk_a = payload_a["ringkasan"]
                aman = re.sub(r"[^A-Za-z0-9._-]+", "-", str(rk_a["name"])).strip("-") or imei
                data = xlsx_analisis_kejadian(payload_a["kejadian"])
                self.kirim_berkas(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    f"kejadian-hujan-{aman}-{payload_a['sampai']}.xlsx",
                )
            elif path.startswith("/unduh/stasiun/") and path.endswith(".xlsx"):
                imei = _valid_imei(path[len("/unduh/stasiun/") : -len(".xlsx")])
                if not imei:
                    self._kirim_error_ringkas(404, "Alat tidak ditemukan.")
                    return
                s = conn.execute(
                    "SELECT name FROM station WHERE imei = ?", (imei,)
                ).fetchone()
                if s is None:
                    self._kirim_error_ringkas(404, "Alat tidak ditemukan.")
                    return
                dari_iso, sampai_iso, dari_s, sampai_s = rentang_hari(dari, sampai)
                data = xlsx_stasiun(conn, imei, dari_iso, sampai_iso)
                aman = re.sub(r"[^A-Za-z0-9._-]+", "-", str(s["name"])).strip("-") or imei
                self.kirim_berkas(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    f"tmat-{aman}-{dari_s}-{sampai_s}.xlsx",
                )
            elif path == "/unduh/matriks.xlsx":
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
            elif path.startswith("/stasiun/"):
                sisa_st = path[len("/stasiun/") :]
                imei = _valid_imei(sisa_st) if "/" not in sisa_st else ""
                stasiun, area_cnt, pt_cnt, pt_masalah, total_masalah = _sidebar_counts(
                    conn, sekarang, aturan
                )
                hasil = (
                    halaman_stasiun(
                        conn, imei, area, pt, sekarang=sekarang, dari=dari, sampai=sampai,
                        urut=urut, arah=arah, hal=hal, per=per, aturan=aturan,
                    )
                    if imei
                    else None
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
                        f'<script src="{asset_url("tabel_gambar.js")}"></script>'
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
                            render_image_preview_modal() + render_cmd_overlay(),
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
        jalur_decoded = unquote(jalur or "")
        for kandidat in (jalur or "", jalur_decoded):
            if (
                not kandidat
                or kandidat.startswith("/")
                or "\x00" in kandidat
                or "\\" in kandidat
                or ".." in kandidat.split("/")
            ):
                self._kirim_error_ringkas(404, "Aset tidak ditemukan.")
                return
        akar = ASET.resolve()
        try:
            berkas = (akar / jalur_decoded).resolve()
        except (OSError, ValueError):
            self._kirim_error_ringkas(404, "Aset tidak ditemukan.")
            return
        if akar not in berkas.parents or not berkas.is_file():
            self._kirim_error_ringkas(404, "Aset tidak ditemukan.")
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
        self._kirim_header_keamanan(is_html=False, is_svg=(ext == ".svg"))
        if bisa_gzip:
            self.send_header("Vary", "Accept-Encoding")
        if pakai_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def kirim_berkas(self, data: bytes, tipe: str, nama: str) -> None:
        nama_aman = re.sub(r"[^A-Za-z0-9._-]+", "-", str(nama or "")).strip("-") or "unduhan.xlsx"
        self.send_response(200)
        self.send_header("Content-Type", tipe)
        self.send_header("Content-Disposition", f'attachment; filename="{nama_aman}"')
        self.send_header("Cache-Control", "no-store")
        self._kirim_header_keamanan(is_html=False)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def kirim_json(self, kode: int, obj: object) -> None:
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self._kirim_header_keamanan(is_html=False)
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
        self._kirim_header_keamanan(is_html=True)
        self.send_header("Vary", "Accept-Encoding")
        if "gzip" in (self.headers.get("Accept-Encoding") or ""):
            data = gzip.compress(data, 6)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._tulis_body(data)

    def log_message(self, fmt: str, *args: object) -> None:
        pesan = _LOG_CTRL_RE.sub(" ", fmt % args)
        ip = _LOG_CTRL_RE.sub(" ", self.address_string())
        print(f"{ip} {pesan}", flush=True)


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
