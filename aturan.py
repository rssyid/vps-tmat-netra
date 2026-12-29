#!/usr/bin/env python3
"""Satu sumber kebenaran untuk ambang status, daftar perlu dicek, dan format WhatsApp.

Dipakai bersama oleh dashboard web (serve.py), pengiriman cron (wa_harian.py),
dan menu bot WhatsApp (wa_menu.py).
"""

from __future__ import annotations

import difflib
import math
import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent
WIB = timezone(timedelta(hours=7))
BULAN = [
    "",
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]
BULAN_SINGKAT = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
]
NAMA_ZONA = {
    "dangkal": "Sangat dangkal",
    "ideal": "Ideal",
    "kering": "Kering",
    "kosong": "Tanpa angka",
}
KATEGORI_WA = ("tidak-upload", "baterai")
KATEGORI_TIDAK_UPLOAD = ("Tidak kirim", "Terlambat", "Tidak ada data")
PEMISAH_WA = "──────────────────────"


@dataclass(frozen=True)
class AturanAmbang:
    """Ambang status alat TMAT yang bisa diatur lewat variabel lingkungan."""

    aktif_maks_jam: float = 3.0
    terlambat_maks_jam: float = 24.0
    baterai_lemah_maks: float = 30.0
    baterai_waspada_maks: float = 50.0
    rtt_baik_maks: float = 150.0
    rtt_waspada_maks: float = 500.0
    tmat_kering_batas: float = -40.0
    tmat_dangkal_batas: float = -10.0

    def ke_dict(self) -> dict[str, float]:
        """Kembalikan seluruh ambang sebagai dictionary bernilai float."""
        return {
            "aktif_maks_jam": float(self.aktif_maks_jam),
            "terlambat_maks_jam": float(self.terlambat_maks_jam),
            "baterai_lemah_maks": float(self.baterai_lemah_maks),
            "baterai_waspada_maks": float(self.baterai_waspada_maks),
            "rtt_baik_maks": float(self.rtt_baik_maks),
            "rtt_waspada_maks": float(self.rtt_waspada_maks),
            "tmat_kering_batas": float(self.tmat_kering_batas),
            "tmat_dangkal_batas": float(self.tmat_dangkal_batas),
        }


def muat_env() -> None:
    """Muat file .env di root repo jika python-dotenv tersedia."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env", override=False)


def _baca_float(env: Mapping[str, str], nama: str, bawaan: float) -> float:
    mentah = env.get(nama)
    if mentah is None:
        return bawaan
    teks = mentah.strip()
    if not teks:
        return bawaan
    try:
        nilai = float(teks)
    except ValueError:
        return bawaan
    if not math.isfinite(nilai):
        return bawaan
    return nilai


def muat_aturan(env: Mapping[str, str] | None = None) -> AturanAmbang:
    """Baca ambang status dari environment; jatuh kembali ke bawaan bila kosong/tidak valid."""
    sumber = env if env is not None else os.environ
    bawaan = AturanAmbang()
    return AturanAmbang(
        aktif_maks_jam=_baca_float(sumber, "ACTIVE_MAX_HOURS", bawaan.aktif_maks_jam),
        terlambat_maks_jam=_baca_float(
            sumber, "LATE_MAX_HOURS", bawaan.terlambat_maks_jam
        ),
        baterai_lemah_maks=_baca_float(
            sumber, "BATTERY_LOW_MAX", bawaan.baterai_lemah_maks
        ),
        baterai_waspada_maks=_baca_float(
            sumber, "BATTERY_WARN_MAX", bawaan.baterai_waspada_maks
        ),
        rtt_baik_maks=_baca_float(sumber, "RTT_GOOD_MAX", bawaan.rtt_baik_maks),
        rtt_waspada_maks=_baca_float(sumber, "RTT_WARN_MAX", bawaan.rtt_waspada_maks),
        tmat_kering_batas=_baca_float(sumber, "TMAT_DRY_MAX", bawaan.tmat_kering_batas),
        tmat_dangkal_batas=_baca_float(
            sumber, "TMAT_SHALLOW_MIN", bawaan.tmat_dangkal_batas
        ),
    )


def baca_batas_basi(env: Mapping[str, str] | None = None) -> float:
    """Baca batas umur pengarsipan (jam) dari ARCHIVE_STALE_MAX_HOURS (default 2,5)."""
    sumber = env if env is not None else os.environ
    nilai = _baca_float(sumber, "ARCHIVE_STALE_MAX_HOURS", 2.5)
    return nilai if nilai > 0 else 2.5


@dataclass(frozen=True)
class AturanAnalisis:
    """Ambang perhitungan analisis hidrologi dan audit 3 sensor (/analisis)."""

    tmat_min_cm: float = -200.0
    tmat_maks_cm: float = 50.0
    tmat_spike_cm: float = 8.0
    soil_drop_batas_pct: float = 1.0
    soil_jenuh_pct: float = 90.0
    soil_datar_rentang_pct: float = 1.0
    hujan_jam_min_mm: float = 0.2
    hujan_jeda_maks_jam: float = 6.0
    hujan_episode_min_mm: float = 2.0
    hujan_bermakna_mm: float = 3.0
    jendela_respons_jam: float = 24.0
    tmat_naik_min_cm: float = 1.0
    soil_naik_min_pct: float = 1.0
    cakupan_tmat_min_pct: float = 50.0
    jam_tmat_min: int = 24
    proporsi_respons_min: float = 0.5
    diurnal_amp_kuat_cm: float = 4.0
    diurnal_r_suhu_kuat: float = 0.60
    peer_radius_km: float = 15.0
    peer_hujan_median_mm: float = 10.0

    def ke_dict(self) -> dict[str, float]:
        """Kembalikan seluruh ambang analisis sebagai dictionary bernilai float."""
        return {
            "tmat_min_cm": float(self.tmat_min_cm),
            "tmat_maks_cm": float(self.tmat_maks_cm),
            "tmat_spike_cm": float(self.tmat_spike_cm),
            "soil_drop_batas_pct": float(self.soil_drop_batas_pct),
            "soil_jenuh_pct": float(self.soil_jenuh_pct),
            "soil_datar_rentang_pct": float(self.soil_datar_rentang_pct),
            "hujan_jam_min_mm": float(self.hujan_jam_min_mm),
            "hujan_jeda_maks_jam": float(self.hujan_jeda_maks_jam),
            "hujan_episode_min_mm": float(self.hujan_episode_min_mm),
            "hujan_bermakna_mm": float(self.hujan_bermakna_mm),
            "jendela_respons_jam": float(self.jendela_respons_jam),
            "tmat_naik_min_cm": float(self.tmat_naik_min_cm),
            "soil_naik_min_pct": float(self.soil_naik_min_pct),
            "cakupan_tmat_min_pct": float(self.cakupan_tmat_min_pct),
            "jam_tmat_min": float(self.jam_tmat_min),
            "proporsi_respons_min": float(self.proporsi_respons_min),
            "diurnal_amp_kuat_cm": float(self.diurnal_amp_kuat_cm),
            "diurnal_r_suhu_kuat": float(self.diurnal_r_suhu_kuat),
            "peer_radius_km": float(self.peer_radius_km),
            "peer_hujan_median_mm": float(self.peer_hujan_median_mm),
        }


def muat_aturan_analisis(env: Mapping[str, str] | None = None) -> AturanAnalisis:
    """Baca ambang halaman /analisis dari environment; fallback ke nilai bawaan."""
    sumber = env if env is not None else os.environ
    b = AturanAnalisis()
    jam_min = max(1, int(round(_baca_float(sumber, "ANALISIS_MIN_TMAT_HOURS", float(b.jam_tmat_min)))))
    return AturanAnalisis(
        tmat_min_cm=_baca_float(sumber, "ANALISIS_TMAT_MIN_CM", b.tmat_min_cm),
        tmat_maks_cm=_baca_float(sumber, "ANALISIS_TMAT_MAX_CM", b.tmat_maks_cm),
        tmat_spike_cm=max(0.5, _baca_float(sumber, "ANALISIS_TMAT_SPIKE_CM", b.tmat_spike_cm)),
        soil_drop_batas_pct=_baca_float(sumber, "ANALISIS_SOIL_DROP_MIN_PCT", b.soil_drop_batas_pct),
        soil_jenuh_pct=_baca_float(sumber, "ANALISIS_SOIL_SATURATED_PCT", b.soil_jenuh_pct),
        soil_datar_rentang_pct=max(0.1, _baca_float(sumber, "ANALISIS_SOIL_FLAT_RANGE_PCT", b.soil_datar_rentang_pct)),
        hujan_jam_min_mm=max(0.1, _baca_float(sumber, "ANALISIS_RAIN_HOUR_MIN_MM", b.hujan_jam_min_mm)),
        hujan_jeda_maks_jam=max(1.0, _baca_float(sumber, "ANALISIS_RAIN_GAP_HOURS", b.hujan_jeda_maks_jam)),
        hujan_episode_min_mm=max(0.2, _baca_float(sumber, "ANALISIS_RAIN_EVENT_MIN_MM", b.hujan_episode_min_mm)),
        hujan_bermakna_mm=max(0.5, _baca_float(sumber, "ANALISIS_RAIN_SIGNIFICANT_MM", b.hujan_bermakna_mm)),
        jendela_respons_jam=max(1.0, _baca_float(sumber, "ANALISIS_RESPONSE_WINDOW_HOURS", b.jendela_respons_jam)),
        tmat_naik_min_cm=max(0.1, _baca_float(sumber, "ANALISIS_TMAT_RISE_MIN_CM", b.tmat_naik_min_cm)),
        soil_naik_min_pct=max(0.1, _baca_float(sumber, "ANALISIS_SOIL_RISE_MIN_PCT", b.soil_naik_min_pct)),
        cakupan_tmat_min_pct=max(1.0, min(100.0, _baca_float(sumber, "ANALISIS_MIN_TMAT_COVERAGE_PCT", b.cakupan_tmat_min_pct))),
        jam_tmat_min=jam_min,
        proporsi_respons_min=max(0.1, min(1.0, _baca_float(sumber, "ANALISIS_MIN_RESPONSE_RATIO", b.proporsi_respons_min))),
        diurnal_amp_kuat_cm=max(0.5, _baca_float(sumber, "ANALISIS_DIURNAL_AMP_CM", b.diurnal_amp_kuat_cm)),
        diurnal_r_suhu_kuat=max(0.1, min(1.0, _baca_float(sumber, "ANALISIS_DIURNAL_TEMP_R", b.diurnal_r_suhu_kuat))),
        peer_radius_km=max(1.0, _baca_float(sumber, "ANALISIS_PEER_RADIUS_KM", b.peer_radius_km)),
        peer_hujan_median_mm=max(1.0, _baca_float(sumber, "ANALISIS_PEER_RAIN_MEDIAN_MM", b.peer_hujan_median_mm)),
    )


def num(value: float | None, decimals: int = 1) -> str:
    """Format angka dengan koma desimal, atau tanda pisah untuk None."""
    if value is None:
        return "–"
    return f"{value:.{decimals}f}".replace(".", ",")


def persen_bulat(counts: Sequence[int]) -> list[int]:
    """Bulatkan daftar angka menjadi persentase bulat yang selalu berjumlah 100% (Hamilton)."""
    total = sum(counts)
    if total <= 0:
        return [0] * len(counts)
    exact = [(c * 100.0) / total for c in counts]
    floors = [int(x) for x in exact]
    sisa = 100 - sum(floors)
    if sisa > 0:
        urut = sorted(
            range(len(counts)),
            key=lambda i: (-(exact[i] - floors[i]), -counts[i], i),
        )
        for idx in urut[:sisa]:
            floors[idx] += 1
    return floors


def parse_hour(hour_iso: str) -> datetime:
    """Parse stempel waktu UTC format YYYY-MM-DDTHH:MM:SSZ."""
    return datetime.strptime(hour_iso, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )


def wib(hour_iso: str) -> datetime:
    """Konversi stempel waktu ISO UTC ke zona WIB (UTC+7)."""
    return parse_hour(hour_iso).astimezone(WIB)


def label_jam(hour_iso: str) -> str:
    """Label jam ringkas dalam WIB, misalnya 07.00."""
    return wib(hour_iso).strftime("%H.00")


def label_tanggal(hour_iso: str) -> str:
    """Label tanggal pendek dalam WIB, misalnya 10 Desember."""
    dt = wib(hour_iso)
    return f"{dt.day} {BULAN[dt.month]}"


def label_singkat(hour_iso: str) -> str:
    """Label tanggal singkat dalam WIB, misalnya 10 Des."""
    dt = wib(hour_iso)
    return f"{dt.day} {BULAN_SINGKAT[dt.month]}"


def label_lengkap(hour_iso: str) -> str:
    """Label tanggal dan jam lengkap dalam WIB."""
    dt = wib(hour_iso)
    return f"{dt.day} {BULAN[dt.month]} {dt.year} pukul {dt.strftime('%H.%M')} WIB"


def label_waktu(dt: datetime) -> str:
    """Label tanggal dan jam lengkap dalam WIB dari objek datetime."""
    w = dt.astimezone(WIB)
    return f"{w.day} {BULAN[w.month]} {w.year} pukul {w.strftime('%H.%M')} WIB"


def label_tanggal_iso(tgl: str) -> str:
    """Ubah YYYY-MM-DD menjadi format EYD, misalnya 10 Desember 2026."""
    try:
        d = datetime.strptime(tgl, "%Y-%m-%d").date()
    except ValueError:
        return tgl
    return f"{d.day} {BULAN[d.month]} {d.year}"


def waktu_ringkas(nilai: datetime | str) -> str:
    """Format dd/mm/yy HH.MM WIB, untuk rincian teks WhatsApp."""
    dt = parse_hour(nilai) if isinstance(nilai, str) else nilai
    w = dt.astimezone(WIB)
    return f"{w:%d/%m/%y %H.%M} WIB"


def durasi(jam: float) -> str:
    """Ubah selisih jam menjadi teks durasi ringkas Bahasa Indonesia."""
    if jam < 1:
        return "kurang dari 1 jam"
    if jam < 24:
        return f"{int(jam)} jam"
    return f"{int(jam // 24)} hari"


def zona(value: float | None, aturan: AturanAmbang | None = None) -> str:
    """Klasifikasi tinggi muka air tanah (TMAT)."""
    if value is None:
        return "kosong"
    a = aturan if aturan is not None else muat_aturan()
    if value > a.tmat_dangkal_batas:
        return "dangkal"
    if value >= a.tmat_kering_batas:
        return "ideal"
    return "kering"


def status_pengiriman(
    terakhir_iso: str | None,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> tuple[str, str, str]:
    """Kembalikan (status, durasi, kelas CSS) dari jam kirim terakhir."""
    if not terakhir_iso:
        return "Tidak ada data", "belum ada di arsip", "s-tidak"
    a = aturan if aturan is not None else muat_aturan()
    selisih = (sekarang - parse_hour(terakhir_iso)).total_seconds()
    jam = max(0.0, selisih / 3600.0)
    teks = durasi(jam)
    if jam <= a.aktif_maks_jam:
        return "Aktif", teks, "s-aktif"
    if jam <= a.terlambat_maks_jam:
        return "Terlambat", teks, "s-lambat"
    return "Tidak kirim", teks, "s-tidak"


def status_baterai(
    soc: float | None, aturan: AturanAmbang | None = None
) -> tuple[str, str]:
    """Status SOC baterai: <= baterai_lemah_maks lemah, <= baterai_waspada_maks waspada."""
    if soc is None:
        return "–", ""
    a = aturan if aturan is not None else muat_aturan()
    if soc <= a.baterai_lemah_maks:
        return "Lemah", "s-tidak"
    if soc <= a.baterai_waspada_maks:
        return "Waspada", "s-lambat"
    return "Normal", "s-aktif"


def status_sinyal(
    rtt: float | None, aturan: AturanAmbang | None = None
) -> tuple[str, str]:
    """Status RTT sinyal: > rtt_waspada_maks lemah, >= rtt_baik_maks waspada, else baik."""
    if rtt is None:
        return "–", ""
    a = aturan if aturan is not None else muat_aturan()
    if rtt > a.rtt_waspada_maks:
        return "Lemah", "s-tidak"
    if rtt >= a.rtt_baik_maks:
        return "Waspada", "s-lambat"
    return "Baik", "s-aktif"


_SYARAT_MASALAH_VALID = frozenset(
    {"batt_soc > ?", "batt_soc <= ?", "rtt_ms <= ?", "rtt_ms > ?"}
)


def sejak_masalah(
    conn: sqlite3.Connection,
    imei: str,
    syarat_ok: str,
    syarat_masalah: str,
    params_ok: Sequence[Any] = (),
    params_masalah: Sequence[Any] = (),
) -> str | None:
    """Jam pertama masalah beruntun yang sedang terjadi sekarang."""
    if (
        syarat_ok not in _SYARAT_MASALAH_VALID
        or syarat_masalah not in _SYARAT_MASALAH_VALID
    ):
        raise ValueError("Klausa syarat masalah tidak diizinkan.")
    ok = conn.execute(
        f"SELECT MAX(hour_iso) AS h FROM reading WHERE imei = ? AND {syarat_ok}",
        (imei, *params_ok),
    ).fetchone()["h"]
    return conn.execute(
        f"""SELECT MIN(hour_iso) AS h FROM reading
            WHERE imei = ? AND {syarat_masalah} AND hour_iso > COALESCE(?, '')""",
        (imei, *params_masalah, ok),
    ).fetchone()["h"]


def masalah_alat(
    conn: sqlite3.Connection,
    s: sqlite3.Row | Mapping[str, Any],
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> list[tuple[str, str, str, str, str]]:
    """Daftar masalah Perlu dicek: (teks, kelas, waktu, sejak, sejak_iso).

    Hanya mencakup gangguan pengiriman (Tidak kirim, Terlambat, Tidak ada data)
    dan baterai lemah. Baterai waspada dan sinyal lemah bukan bagian dari ini.
    """
    a = aturan if aturan is not None else muat_aturan()
    masalah: list[tuple[str, str, str, str, str]] = []
    status, lama, kelas = status_pengiriman(s["terakhir"], sekarang, a)
    waktu = label_lengkap(s["terakhir"]) if s["terakhir"] else ""
    if kelas != "s-aktif":
        if s["nilai_terakhir"] is None:
            masalah.append(("Tidak ada data", kelas, "", "", ""))
        else:
            masalah.append((f"{status} {lama}", kelas, waktu, waktu, s["terakhir"] or ""))
    label_b, kelas_b = status_baterai(s["batt_soc"], a)
    if kelas_b == "s-tidak":
        mulai = sejak_masalah(
            conn,
            s["imei"],
            "batt_soc > ?",
            "batt_soc <= ?",
            (a.baterai_lemah_maks,),
            (a.baterai_lemah_maks,),
        )
        masalah.append(
            (
                f"Baterai {label_b.lower()} {num(s['batt_soc'], 0)}%",
                kelas_b,
                waktu,
                label_lengkap(mulai) if mulai else waktu,
                mulai or s["terakhir"] or "",
            )
        )
    return masalah


def indikator_perhatian(
    conn: sqlite3.Connection,
    s: sqlite3.Row | Mapping[str, Any],
    aturan: AturanAmbang | None = None,
) -> list[tuple[str, str, str, str, str]]:
    """Indikator informasional: baterai waspada dan sinyal lemah.

    Tidak dihitung dalam Perlu dicek dan tidak pernah dikirim ke WhatsApp.
    """
    a = aturan if aturan is not None else muat_aturan()
    indikator: list[tuple[str, str, str, str, str]] = []
    waktu = label_lengkap(s["terakhir"]) if s["terakhir"] else ""
    label_b, kelas_b = status_baterai(s["batt_soc"], a)
    if kelas_b == "s-lambat":
        mulai = sejak_masalah(
            conn,
            s["imei"],
            "batt_soc > ?",
            "batt_soc <= ?",
            (a.baterai_waspada_maks,),
            (a.baterai_waspada_maks,),
        )
        indikator.append(
            (
                f"Baterai {label_b.lower()} {num(s['batt_soc'], 0)}%",
                kelas_b,
                waktu,
                label_lengkap(mulai) if mulai else waktu,
                mulai or s["terakhir"] or "",
            )
        )
    label_s, kelas_s = status_sinyal(s["rtt_ms"], a)
    if kelas_s == "s-tidak":
        mulai = sejak_masalah(
            conn,
            s["imei"],
            "rtt_ms <= ?",
            "rtt_ms > ?",
            (a.rtt_waspada_maks,),
            (a.rtt_waspada_maks,),
        )
        indikator.append(
            (
                f"Sinyal lemah {num(s['rtt_ms'], 0)} ms",
                kelas_s,
                waktu,
                label_lengkap(mulai) if mulai else waktu,
                mulai or s["terakhir"] or "",
            )
        )
    return indikator


def kategori_masalah(teks: str) -> str:
    """Kelompokkan teks masalah Perlu dicek menjadi 'tidak-upload' atau 'baterai'."""
    if teks.startswith(KATEGORI_TIDAK_UPLOAD):
        return "tidak-upload"
    return "baterai"


SCHEMA_WA_STATE = """
CREATE TABLE IF NOT EXISTS wa_state (
    imei               TEXT NOT NULL,
    kategori           TEXT NOT NULL,
    pt                 TEXT NOT NULL,
    status_terakhir    TEXT NOT NULL,
    sejak_iso          TEXT,
    terakhir_kirim_iso TEXT,
    batt_soc_terakhir  REAL,
    dilaporkan_pada    TEXT NOT NULL,
    PRIMARY KEY (imei, kategori)
);
CREATE INDEX IF NOT EXISTS wa_state_pt ON wa_state (pt);
"""


def open_db(path: Path) -> sqlite3.Connection:
    """Buka database arsip SQLite dalam mode baca-saja."""
    uri = f"{Path(path).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.execute("PRAGMA busy_timeout=10000")
    conn.row_factory = sqlite3.Row
    return conn


def open_db_rw(path: Path) -> sqlite3.Connection:
    """Buka database arsip SQLite dalam mode baca-tulis dan pastikan tabel wa_state tersedia."""
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_WA_STATE)
    conn.commit()
    return conn


_SQL_STASIUN = """SELECT s.imei, s.name, s.region, s.pt, s.estate, s.block,
                  rt.hour_iso AS terakhir, rt.tmat_cm AS nilai_terakhir,
                  rl.hour_iso AS terakhir_telemetri, rl.rain_mm, rl.soil_pct,
                  rl.batt_soc, rl.batt_v, rl.batt_cur, rl.batt_temp,
                  rl.rtt_ms, rl.uplink_mode, rl.sat
           FROM station s
           LEFT JOIN reading rt ON rt.imei = s.imei
             AND rt.hour_iso = (
                 SELECT MAX(hour_iso) FROM reading
                 WHERE imei = s.imei AND tmat_cm IS NOT NULL
             )
           LEFT JOIN reading rl ON rl.imei = s.imei
             AND rl.hour_iso = (
                 SELECT MAX(hour_iso) FROM reading
                 WHERE imei = s.imei
             )"""


def muat_stasiun(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Satu baris per alat: TMAT terakhir yang terisi dan telemetri terbaru."""
    return conn.execute(
        f"{_SQL_STASIUN}\n           ORDER BY s.pt, s.estate, s.name"
    ).fetchall()


def muat_satu_stasiun(conn: sqlite3.Connection, imei: str) -> sqlite3.Row | None:
    """Satu baris untuk satu alat dengan query identik muat_stasiun."""
    return conn.execute(f"{_SQL_STASIUN}\n           WHERE s.imei = ?", (imei,)).fetchone()


def daftar_perlu_dicek(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
) -> list[dict[str, Any]]:
    """Daftar alat yang memiliki masalah Perlu dicek sesuai filter area dan PT."""
    a = aturan if aturan is not None else muat_aturan()
    hasil: list[dict[str, Any]] = []
    for s in stasiun:
        if area and s["region"] != area:
            continue
        if pt and s["pt"] != pt:
            continue
        masalah = masalah_alat(conn, s, sekarang, a)
        if not masalah:
            continue
        hasil.append({"s": s, "masalah": masalah})
    return hasil


def muat_wa_state(conn: sqlite3.Connection, pt: str = "") -> list[sqlite3.Row]:
    """Muat snapshot laporan WA terakhir; kembalikan [] bila tabel wa_state belum ada."""
    try:
        if pt:
            return conn.execute(
                """SELECT imei, kategori, pt, status_terakhir, sejak_iso,
                          terakhir_kirim_iso, batt_soc_terakhir, dilaporkan_pada
                   FROM wa_state
                   WHERE pt = ?""",
                (pt,),
            ).fetchall()
        return conn.execute(
            """SELECT imei, kategori, pt, status_terakhir, sejak_iso,
                      terakhir_kirim_iso, batt_soc_terakhir, dilaporkan_pada
               FROM wa_state"""
        ).fetchall()
    except sqlite3.OperationalError:
        return []


def simpan_wa_state_pt(
    conn: sqlite3.Connection,
    stasiun: Sequence[sqlite3.Row],
    daftar_perlu: Sequence[dict[str, Any]],
    pt: str,
    sekarang: datetime,
) -> int:
    """Perbarui snapshot masalah aktif di tabel wa_state untuk satu PT secara atomik."""
    conn.executescript(SCHEMA_WA_STATE)
    sekarang_utc = (
        sekarang.replace(tzinfo=timezone.utc)
        if sekarang.tzinfo is None
        else sekarang.astimezone(timezone.utc)
    )
    dilaporkan_pada = sekarang_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    imeis_pt = [str(s["imei"]) for s in stasiun if s["pt"] == pt]

    baris_baru: list[tuple[Any, ...]] = []
    for d in daftar_perlu:
        s = d["s"]
        if s["pt"] != pt:
            continue
        imei = str(s["imei"])
        terakhir_kirim = str(s["terakhir"] or "")
        for teks, _kelas, _waktu, _sejak, sejak_iso in d["masalah"]:
            if teks.startswith(KATEGORI_TIDAK_UPLOAD):
                if teks == "Tidak ada data":
                    status_lbl = "Tidak ada data"
                elif teks.startswith("Terlambat"):
                    status_lbl = "Terlambat"
                else:
                    status_lbl = "Tidak kirim"
                baris_baru.append(
                    (
                        imei,
                        "tidak-upload",
                        pt,
                        status_lbl,
                        sejak_iso or "",
                        terakhir_kirim,
                        None,
                        dilaporkan_pada,
                    )
                )
            elif teks.startswith("Baterai lemah"):
                baris_baru.append(
                    (
                        imei,
                        "baterai",
                        pt,
                        "Baterai lemah",
                        sejak_iso or "",
                        terakhir_kirim,
                        float(s["batt_soc"]) if s["batt_soc"] is not None else None,
                        dilaporkan_pada,
                    )
                )

    with conn:
        conn.execute("DELETE FROM wa_state WHERE pt = ?", (pt,))
        if imeis_pt:
            tanda = ",".join("?" for _ in imeis_pt)
            conn.execute(f"DELETE FROM wa_state WHERE imei IN ({tanda})", imeis_pt)
        if baris_baru:
            conn.executemany(
                """INSERT OR REPLACE INTO wa_state
                   (imei, kategori, pt, status_terakhir, sejak_iso,
                    terakhir_kirim_iso, batt_soc_terakhir, dilaporkan_pada)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                baris_baru,
            )
    return len(baris_baru)


def _parse_iso_aman(iso_teks: str | None) -> datetime | None:
    if not iso_teks:
        return None
    try:
        return parse_hour(iso_teks)
    except ValueError:
        return None


def _pilih_collected_pemulihan(
    rows: Sequence[sqlite3.Row], prev_dilaporkan: str
) -> str:
    """Pilih waktu collected_at paling awal saat data hasil backfill mulai masuk arsip."""
    kandidat_sesudah: list[tuple[datetime, str]] = []
    kandidat_semua: list[tuple[datetime, str]] = []
    batas_dt = _parse_iso_aman(prev_dilaporkan)
    for r in rows:
        c_iso = str(r["collected_at"] or "")
        c_dt = _parse_iso_aman(c_iso)
        if c_dt is None:
            continue
        kandidat_semua.append((c_dt, c_iso))
        if batas_dt is not None and c_dt >= batas_dt:
            kandidat_sesudah.append((c_dt, c_iso))
    if kandidat_sesudah:
        return min(kandidat_sesudah, key=lambda item: item[0])[1]
    if kandidat_semua:
        return min(kandidat_semua, key=lambda item: item[0])[1]
    return str(rows[0]["hour_iso"])


def _deteksi_waktu_pulih_upload(
    conn: sqlite3.Connection,
    s: sqlite3.Row | Mapping[str, Any],
    prev: sqlite3.Row | Mapping[str, Any],
    sekarang: datetime,
    aturan: AturanAmbang,
) -> dict[str, Any] | None:
    """Deteksi apakah alat pulih dari gangguan kirim data beserta waktu mulainya."""
    _status, _lama, kelas = status_pengiriman(s["terakhir"], sekarang, aturan)
    if kelas != "s-aktif" or not s["terakhir"]:
        return None

    prev_status = str(prev["status_terakhir"] or "")
    prev_terakhir = str(prev["terakhir_kirim_iso"] or "")
    prev_dilaporkan = str(prev["dilaporkan_pada"] or "")

    rows = conn.execute(
        """SELECT hour_iso, collected_at
           FROM reading
           WHERE imei = ? AND tmat_cm IS NOT NULL AND hour_iso > ?
           ORDER BY hour_iso ASC""",
        (s["imei"], prev_terakhir),
    ).fetchall()
    if not rows:
        return None

    batas_gap = timedelta(hours=aturan.aktif_maks_jam)
    dari_backfill = False

    if not prev_terakhir:
        first_h = _parse_iso_aman(rows[0]["hour_iso"])
        first_c = _parse_iso_aman(rows[0]["collected_at"])
        if (
            first_h is not None
            and first_c is not None
            and (first_c - first_h) > timedelta(hours=aturan.aktif_maks_jam + 1.0)
        ):
            dari_backfill = True
            pulih_iso = _pilih_collected_pemulihan(rows, prev_dilaporkan)
        else:
            pulih_iso = str(rows[0]["hour_iso"])
        ket_bf = " (data susulan)" if dari_backfill else ""
        teks = (
            f"Mulai kirim data sejak {waktu_ringkas(pulih_iso)}{ket_bf}"
            " · sebelumnya belum ada data"
        )
        return {
            "kategori": "tidak-upload",
            "teks": teks,
            "pulih_iso": pulih_iso,
            "dari_backfill": dari_backfill,
        }

    prev_dt = _parse_iso_aman(prev_terakhir)
    if prev_dt is None:
        pulih_iso = str(rows[0]["hour_iso"])
        return {
            "kategori": "tidak-upload",
            "teks": f"Kembali kirim sejak {waktu_ringkas(pulih_iso)}",
            "pulih_iso": pulih_iso,
            "dari_backfill": False,
        }

    last_gap_end_row: sqlite3.Row | None = None
    cur_prev_dt = prev_dt
    for r in rows:
        r_dt = _parse_iso_aman(r["hour_iso"])
        if r_dt is None:
            continue
        if (r_dt - cur_prev_dt) > batas_gap:
            last_gap_end_row = r
        cur_prev_dt = r_dt

    if last_gap_end_row is not None:
        pulih_iso = str(last_gap_end_row["hour_iso"])
        dari_backfill = False
    else:
        pulih_iso = _pilih_collected_pemulihan(rows, prev_dilaporkan)
        dari_backfill = True

    pulih_dt = _parse_iso_aman(pulih_iso)
    jam_gangguan = (
        max(0.0, (pulih_dt - prev_dt).total_seconds() / 3600.0)
        if pulih_dt is not None
        else 0.0
    )
    if jam_gangguan > aturan.terlambat_maks_jam:
        label_prev = "tidak kirim"
    elif prev_status == "Terlambat":
        label_prev = "terlambat"
    else:
        label_prev = "tidak kirim"

    ket_bf = " (data susulan)" if dari_backfill else ""
    ket_lama = (
        f" · sebelumnya {label_prev} {durasi(jam_gangguan)}"
        if jam_gangguan >= 1.0
        else f" · sebelumnya {label_prev}"
    )
    teks = f"Kembali kirim sejak {waktu_ringkas(pulih_iso)}{ket_bf}{ket_lama}"
    return {
        "kategori": "tidak-upload",
        "teks": teks,
        "pulih_iso": pulih_iso,
        "dari_backfill": dari_backfill,
    }


def _deteksi_waktu_pulih_baterai(
    conn: sqlite3.Connection,
    s: sqlite3.Row | Mapping[str, Any],
    prev: sqlite3.Row | Mapping[str, Any],
    aturan: AturanAmbang,
) -> dict[str, Any] | None:
    """Deteksi apakah alat pulih dari baterai lemah (> BATTERY_LOW_MAX) dan sejak kapan."""
    soc = s["batt_soc"]
    if soc is None or float(soc) <= aturan.baterai_lemah_maks:
        return None

    last_low = conn.execute(
        """SELECT MAX(hour_iso) AS h FROM reading
           WHERE imei = ? AND batt_soc IS NOT NULL AND batt_soc <= ?""",
        (s["imei"], aturan.baterai_lemah_maks),
    ).fetchone()["h"]
    pulih_iso = conn.execute(
        """SELECT MIN(hour_iso) AS h FROM reading
           WHERE imei = ? AND batt_soc IS NOT NULL AND batt_soc > ?
             AND hour_iso > COALESCE(?, '')""",
        (s["imei"], aturan.baterai_lemah_maks, last_low),
    ).fetchone()["h"]
    if not pulih_iso:
        pulih_iso = s["terakhir_telemetri"] or s["terakhir"] or ""

    _label_b, kelas_b = status_baterai(soc, aturan)
    soc_teks = f"{num(soc, 0)}%"
    if kelas_b == "s-aktif":
        awalan = f"Baterai normal {soc_teks}"
    else:
        awalan = f"Baterai membaik {soc_teks} (Waspada)"

    sejak_teks = f" sejak {waktu_ringkas(pulih_iso)}" if pulih_iso else ""
    prev_sejak = str(prev["sejak_iso"] or "")
    prev_sejak_dt = _parse_iso_aman(prev_sejak)
    pulih_dt = _parse_iso_aman(pulih_iso)
    ket_lama = ""
    if prev_sejak_dt is not None and pulih_dt is not None:
        jam_lemah = max(0.0, (pulih_dt - prev_sejak_dt).total_seconds() / 3600.0)
        if jam_lemah >= 1.0:
            ket_lama = f" · sebelumnya lemah {durasi(jam_lemah)}"
        elif prev["batt_soc_terakhir"] is not None:
            ket_lama = f" · sebelumnya lemah ({num(prev['batt_soc_terakhir'], 0)}%)"
        else:
            ket_lama = " · sebelumnya lemah"
    elif prev["batt_soc_terakhir"] is not None:
        ket_lama = f" · sebelumnya lemah ({num(prev['batt_soc_terakhir'], 0)}%)"

    return {
        "kategori": "baterai",
        "teks": f"{awalan}{sejak_teks}{ket_lama}",
        "pulih_iso": str(pulih_iso or ""),
        "dari_backfill": False,
    }


def daftar_kembali_normal(
    conn: sqlite3.Connection,
    stasiun: Sequence[sqlite3.Row],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
) -> list[dict[str, Any]]:
    """Daftar alat yang sebelumnya tercatat bermasalah di wa_state dan kini sudah pulih."""
    a = aturan if aturan is not None else muat_aturan()
    state_rows = muat_wa_state(conn)
    if not state_rows:
        return []

    stasiun_by_imei = {str(s["imei"]): s for s in stasiun}
    state_by_imei: dict[str, list[sqlite3.Row]] = {}
    for row in state_rows:
        state_by_imei.setdefault(str(row["imei"]), []).append(row)

    urutan_kat = {"tidak-upload": 0, "baterai": 1}
    hasil: list[dict[str, Any]] = []
    for imei, prev_list in state_by_imei.items():
        s = stasiun_by_imei.get(imei)
        if s is None:
            continue
        if area and s["region"] != area:
            continue
        if pt and s["pt"] != pt:
            continue
        item_pulih: list[dict[str, Any]] = []
        for prev in sorted(prev_list, key=lambda r: urutan_kat.get(str(r["kategori"]), 9)):
            kat = str(prev["kategori"])
            if kat == "tidak-upload":
                det = _deteksi_waktu_pulih_upload(conn, s, prev, sekarang, a)
            elif kat == "baterai":
                det = _deteksi_waktu_pulih_baterai(conn, s, prev, a)
            else:
                det = None
            if det is not None:
                item_pulih.append(det)
        if item_pulih:
            hasil.append({"s": s, "pulih": item_pulih})
    return hasil


def _masuk_kategori(teks: str, kategori: str) -> bool:
    if kategori == "tidak-upload":
        return teks.startswith(KATEGORI_TIDAK_UPLOAD)
    if kategori == "baterai":
        return teks.startswith("Baterai lemah")
    return teks.startswith(KATEGORI_TIDAK_UPLOAD) or teks.startswith("Baterai lemah")


def _masuk_kategori_pulih(item_kat: str, kategori: str) -> bool:
    if kategori == "semua":
        return item_kat in KATEGORI_WA
    return item_kat == kategori


def _nama_pt(pt: str) -> str:
    bersih = (pt or "").strip()
    if not bersih:
        return ""
    if bersih.upper().startswith("PT "):
        return bersih
    return f"PT {bersih}"


def _waktu_kejadian_ts(
    masalah: Sequence[tuple[str, str, str, str, str]],
) -> float | None:
    """Ambil stempel waktu UTC paling awal (detik) dari daftar masalah satu alat."""
    awal: float | None = None
    for teks, _kelas, _waktu, _sejak, sejak_iso in masalah:
        if not sejak_iso or teks == "Tidak ada data":
            continue
        try:
            ts = parse_hour(sejak_iso).timestamp()
        except ValueError:
            continue
        if awal is None or ts < awal:
            awal = ts
    return awal


def _kunci_urut_tidak_kirim(item: dict[str, Any]) -> tuple[int, float, str, str]:
    s = item["s"]
    ts = _waktu_kejadian_ts(item["masalah"])
    nama_pt = str(s["pt"] or "").lower()
    nama = str(s["name"] or "").lower()
    if ts is None:
        return (0, 0.0, nama_pt, nama)
    return (1, ts, nama_pt, nama)


def _kunci_urut_baterai(item: dict[str, Any]) -> tuple[int, float, float, str, str]:
    s = item["s"]
    ts = _waktu_kejadian_ts(item["masalah"])
    soc = float(s["batt_soc"]) if s["batt_soc"] is not None else float("inf")
    nama_pt = str(s["pt"] or "").lower()
    nama = str(s["name"] or "").lower()
    if ts is None:
        return (1, float("inf"), soc, nama_pt, nama)
    return (0, ts, soc, nama_pt, nama)


def _kunci_urut_pulih(item: dict[str, Any]) -> tuple[int, float, str, str]:
    s = item["s"]
    awal: float | None = None
    for p in item["pulih"]:
        dt = _parse_iso_aman(p.get("pulih_iso"))
        if dt is None:
            continue
        ts = dt.timestamp()
        if awal is None or ts < awal:
            awal = ts
    nama_pt = str(s["pt"] or "").lower()
    nama = str(s["name"] or "").lower()
    if awal is None:
        return (1, float("inf"), nama_pt, nama)
    return (0, awal, nama_pt, nama)


def teks_whatsapp(
    daftar: list[dict[str, Any]],
    total: int,
    area: str,
    pt: str,
    sekarang: datetime,
    kategori: str = "semua",
    aturan: AturanAmbang | None = None,
    pulih: Sequence[dict[str, Any]] | None = None,
) -> str:
    """Teks WhatsApp 1 bubble per PT. kategori: semua, tidak-upload, atau baterai.

    Sinyal lemah dan baterai waspada tidak pernah masuk pesan; keduanya hanya di dashboard.
    Parameter opsional pulih menampilkan alat yang baru kembali normal sejak laporan terakhir.
    """
    a = aturan if aturan is not None else muat_aturan()
    saring: list[dict[str, Any]] = []
    for d in daftar:
        masalah = [m for m in d["masalah"] if _masuk_kategori(m[0], kategori)]
        if masalah:
            saring.append({"s": d["s"], "masalah": masalah})

    kelompok_pulih: list[dict[str, Any]] = []
    for d in pulih or ():
        item_p = [
            p for p in d.get("pulih", ()) if _masuk_kategori_pulih(str(p.get("kategori", "")), kategori)
        ]
        if item_p:
            kelompok_pulih.append({"s": d["s"], "pulih": item_p})

    if not saring and not kelompok_pulih:
        return ""

    kelompok_tidak_kirim: list[dict[str, Any]] = []
    kelompok_baterai: list[dict[str, Any]] = []
    for d in saring:
        m_tidak = [m for m in d["masalah"] if m[0].startswith(KATEGORI_TIDAK_UPLOAD)]
        m_bat = [m for m in d["masalah"] if m[0].startswith("Baterai lemah")]
        if m_tidak:
            kelompok_tidak_kirim.append({"s": d["s"], "masalah": m_tidak})
        if m_bat:
            kelompok_baterai.append({"s": d["s"], "masalah": m_bat})

    kelompok_tidak_kirim.sort(key=_kunci_urut_tidak_kirim)
    kelompok_baterai.sort(key=_kunci_urut_baterai)
    kelompok_pulih.sort(key=_kunci_urut_pulih)

    nama_pt = _nama_pt(pt)
    tempat = f" di {nama_pt}" if nama_pt else ""
    batas_bat = num(a.baterai_lemah_maks, 0)
    n_pulih = len(kelompok_pulih)

    if not saring:
        # Tidak ada masalah aktif, tetapi ada alat yang baru kembali normal.
        if kategori == "semua":
            judul = (
                f"✅ *Laporan TMAT — {nama_pt}*"
                if nama_pt
                else "✅ *Laporan TMAT — semua PT*"
            )
            ringkasan = (
                f"Semua {total} alat{tempat} kini normal ({n_pulih} alat baru kembali normal)."
            )
        elif kategori == "tidak-upload":
            judul = (
                f"✅ *TMAT kembali kirim data — {nama_pt}*"
                if nama_pt
                else "✅ *TMAT kembali kirim data*"
            )
            ringkasan = (
                f"Semua {total} alat{tempat} kini aktif mengirim data ({n_pulih} alat baru pulih)."
            )
        else:
            judul = (
                f"✅ *TMAT baterai kembali normal — {nama_pt}*"
                if nama_pt
                else "✅ *TMAT baterai kembali normal*"
            )
            ringkasan = (
                f"Semua {total} alat{tempat} kini tidak baterai lemah ({n_pulih} alat baru pulih)."
            )
        baris = [judul, label_waktu(sekarang)]
        if area:
            saringan = f"Area {area}, {nama_pt}" if nama_pt else f"Area {area}"
            baris.append(f"Filter: {saringan}")
        baris += ["", ringkasan]
    elif kategori == "semua":
        judul = (
            f"⚠️ *Laporan TMAT — {nama_pt}*"
            if nama_pt
            else "⚠️ *Laporan TMAT — semua PT*"
        )
        baris = [judul, label_waktu(sekarang)]
        if area:
            saringan = f"Area {area}, {nama_pt}" if nama_pt else f"Area {area}"
            baris.append(f"Filter: {saringan}")
        baris.append("")
        if kelompok_tidak_kirim and kelompok_baterai:
            if n_pulih:
                baris += [
                    f"Dari {total} alat{tempat}, {len(saring)} alat perlu dicek dan {n_pulih} alat kembali normal:",
                    f"• Tidak kirim data: {len(kelompok_tidak_kirim)} alat",
                    f"• Baterai lemah ({batas_bat}% ke bawah): {len(kelompok_baterai)} alat",
                    f"• Kembali normal: {n_pulih} alat",
                ]
            else:
                baris += [
                    f"Dari {total} alat{tempat}, {len(saring)} alat perlu dicek:",
                    f"• Tidak kirim data: {len(kelompok_tidak_kirim)} alat",
                    f"• Baterai lemah ({batas_bat}% ke bawah): {len(kelompok_baterai)} alat",
                ]
        elif kelompok_tidak_kirim:
            if n_pulih:
                baris += [
                    f"Dari {total} alat{tempat}, {len(kelompok_tidak_kirim)} alat perlu dicek dan {n_pulih} alat kembali normal:",
                    f"• Tidak kirim data: {len(kelompok_tidak_kirim)} alat",
                    f"• Kembali normal: {n_pulih} alat",
                ]
            else:
                baris.append(
                    f"Dari {total} alat{tempat}, {len(kelompok_tidak_kirim)} alat tidak kirim data."
                )
        else:
            if n_pulih:
                baris += [
                    f"Dari {total} alat{tempat}, {len(kelompok_baterai)} alat perlu dicek dan {n_pulih} alat kembali normal:",
                    f"• Baterai lemah ({batas_bat}% ke bawah): {len(kelompok_baterai)} alat",
                    f"• Kembali normal: {n_pulih} alat",
                ]
            else:
                baris.append(
                    f"Dari {total} alat{tempat}, {len(kelompok_baterai)} alat baterai lemah ({batas_bat}% ke bawah)."
                )
    elif kategori == "tidak-upload":
        judul = (
            f"📵 *TMAT tidak kirim data — {nama_pt}*"
            if nama_pt
            else "📵 *TMAT tidak kirim data*"
        )
        ket_pulih = f", dan {n_pulih} alat kembali kirim" if n_pulih else ""
        baris = [
            judul,
            label_waktu(sekarang),
            "",
            f"Dari {total} alat{tempat}, {len(kelompok_tidak_kirim)} alat tidak kirim data{ket_pulih}.",
        ]
    else:
        judul = (
            f"🔋 *TMAT baterai lemah — {nama_pt}*"
            if nama_pt
            else "🔋 *TMAT baterai lemah*"
        )
        ket_pulih = f", dan {n_pulih} alat baterai membaik" if n_pulih else ""
        baris = [
            judul,
            label_waktu(sekarang),
            "",
            f"Dari {total} alat{tempat}, {len(kelompok_baterai)} alat baterai lemah ({batas_bat}% ke bawah){ket_pulih}.",
        ]

    if kelompok_tidak_kirim:
        baris += [
            "",
            PEMISAH_WA,
            f"📵 *Tidak kirim data ({len(kelompok_tidak_kirim)} alat)*",
            "",
        ]
        for i, d in enumerate(kelompok_tidak_kirim, 1):
            s = d["s"]
            lokasi = " · ".join(
                x
                for x in (
                    "" if pt else s["pt"],
                    s["region"],
                    (s["uplink_mode"] or "").upper(),
                )
                if x
            )
            baris.append(f"{i}. *{s['name']}*")
            if lokasi:
                baris.append(f"   {lokasi}")
            for teks, _kelas, _waktu, sejak, sejak_iso in d["masalah"]:
                if not sejak or teks == "Tidak ada data":
                    baris.append("   Belum ada data di arsip")
                else:
                    kapan = waktu_ringkas(sejak_iso) if sejak_iso else sejak
                    baris.append(f"   {teks} (terakhir {kapan})")
            if i < len(kelompok_tidak_kirim):
                baris.append("")

    if kelompok_baterai:
        baris += [
            "",
            PEMISAH_WA,
            f"🔋 *Baterai lemah ({len(kelompok_baterai)} alat)*",
            "",
        ]
        for i, d in enumerate(kelompok_baterai, 1):
            s = d["s"]
            lokasi = " · ".join(
                x
                for x in (
                    "" if pt else s["pt"],
                    s["region"],
                    (s["uplink_mode"] or "").upper(),
                )
                if x
            )
            baris.append(f"{i}. *{s['name']}*")
            if lokasi:
                baris.append(f"   {lokasi}")
            for teks, _kelas, _waktu, sejak, sejak_iso in d["masalah"]:
                if sejak_iso:
                    jam = (sekarang - parse_hour(sejak_iso)).total_seconds() / 3600
                    lama = f" ({durasi(jam)})" if jam >= 1 else ""
                    kapan = waktu_ringkas(sejak_iso)
                    if s["batt_soc"] is None:
                        baris.append(f"   {teks}, sejak {kapan}{lama}")
                    else:
                        baris.append(
                            f"   Baterai {num(s['batt_soc'], 0)}%, lemah sejak {kapan}{lama}"
                        )
                elif sejak:
                    baris.append(f"   {teks}, sejak {sejak}")
                else:
                    baris.append(f"   {teks}")
            if i < len(kelompok_baterai):
                baris.append("")

    if kelompok_pulih:
        baris += [
            "",
            PEMISAH_WA,
            f"✅ *Kembali normal ({len(kelompok_pulih)} alat)*",
            "",
        ]
        for i, d in enumerate(kelompok_pulih, 1):
            s = d["s"]
            lokasi = " · ".join(
                x
                for x in (
                    "" if pt else s["pt"],
                    s["region"],
                    (s["uplink_mode"] or "").upper(),
                )
                if x
            )
            baris.append(f"{i}. *{s['name']}*")
            if lokasi:
                baris.append(f"   {lokasi}")
            for p in d["pulih"]:
                baris.append(f"   {p['teks']}")
            if i < len(kelompok_pulih):
                baris.append("")

    return "\n".join(baris).rstrip()


def daftar_paket_wa(
    stasiun: list[sqlite3.Row],
    daftar: list[dict[str, Any]],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
    pulih: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Bangun paket teks WhatsApp gabungan, per-area, dan per-PT untuk web dan CLI."""
    a = aturan if aturan is not None else muat_aturan()
    stasiun_terfilter = [
        s
        for s in stasiun
        if (not area or s["region"] == area) and (not pt or s["pt"] == pt)
    ]
    daftar_terfilter = [
        d
        for d in daftar
        if (not area or d["s"]["region"] == area) and (not pt or d["s"]["pt"] == pt)
    ]
    pulih_terfilter = [
        d
        for d in (pulih or ())
        if (not area or d["s"]["region"] == area) and (not pt or d["s"]["pt"] == pt)
    ]
    total = len(stasiun_terfilter)
    per_pt_daftar: dict[str, list[dict[str, Any]]] = {}
    per_pt_pulih: dict[str, list[dict[str, Any]]] = {}
    per_area_daftar: dict[str, list[dict[str, Any]]] = {}
    per_area_pulih: dict[str, list[dict[str, Any]]] = {}
    for d in daftar_terfilter:
        per_pt_daftar.setdefault(d["s"]["pt"], []).append(d)
        reg = d["s"]["region"] or ""
        if reg:
            per_area_daftar.setdefault(reg, []).append(d)
    for d in pulih_terfilter:
        per_pt_pulih.setdefault(d["s"]["pt"], []).append(d)
        reg = d["s"]["region"] or ""
        if reg:
            per_area_pulih.setdefault(reg, []).append(d)

    per_pt: list[dict[str, Any]] = []
    for nama_pt in sorted(set(per_pt_daftar) | set(per_pt_pulih)):
        total_pt = sum(1 for s in stasiun_terfilter if s["pt"] == nama_pt)
        item_pt = per_pt_daftar.get(nama_pt, [])
        pulih_pt = per_pt_pulih.get(nama_pt, [])
        semua_pt = teks_whatsapp(
            item_pt, total_pt, area, nama_pt, sekarang, "semua", a, pulih=pulih_pt
        )
        tidak_upload_pt = teks_whatsapp(
            item_pt, total_pt, area, nama_pt, sekarang, "tidak-upload", a, pulih=pulih_pt
        )
        baterai_pt = teks_whatsapp(
            item_pt, total_pt, area, nama_pt, sekarang, "baterai", a, pulih=pulih_pt
        )
        if not (semua_pt or tidak_upload_pt or baterai_pt):
            continue
        per_pt.append(
            {
                "pt": nama_pt,
                "total": total_pt,
                "jumlah_perlu": len(item_pt),
                "jumlah_pulih": len(pulih_pt),
                "semua": semua_pt,
                "tidak_upload": tidak_upload_pt,
                "baterai": baterai_pt,
            }
        )
    per_area: list[dict[str, Any]] = []
    for nama_area in sorted(set(per_area_daftar) | set(per_area_pulih)):
        total_area = sum(1 for s in stasiun_terfilter if s["region"] == nama_area)
        item_area = per_area_daftar.get(nama_area, [])
        pulih_area = per_area_pulih.get(nama_area, [])
        semua_area = teks_whatsapp(
            item_area, total_area, nama_area, "", sekarang, "semua", a, pulih=pulih_area
        )
        tidak_upload_area = teks_whatsapp(
            item_area,
            total_area,
            nama_area,
            "",
            sekarang,
            "tidak-upload",
            a,
            pulih=pulih_area,
        )
        baterai_area = teks_whatsapp(
            item_area, total_area, nama_area, "", sekarang, "baterai", a, pulih=pulih_area
        )
        if not (semua_area or tidak_upload_area or baterai_area):
            continue
        per_area.append(
            {
                "area": nama_area,
                "total": total_area,
                "jumlah_perlu": len(item_area),
                "jumlah_pulih": len(pulih_area),
                "semua": semua_area,
                "tidak_upload": tidak_upload_area,
                "baterai": baterai_area,
            }
        )
    return {
        "semua": teks_whatsapp(
            daftar_terfilter, total, area, pt, sekarang, "semua", a, pulih=pulih_terfilter
        ),
        "tidak_upload": teks_whatsapp(
            daftar_terfilter,
            total,
            area,
            pt,
            sekarang,
            "tidak-upload",
            a,
            pulih=pulih_terfilter,
        ),
        "baterai": teks_whatsapp(
            daftar_terfilter,
            total,
            area,
            pt,
            sekarang,
            "baterai",
            a,
            pulih=pulih_terfilter,
        ),
        "per_pt": per_pt,
        "per_area": per_area,
    }


def status_kesegaran_arsip(
    conn: sqlite3.Connection,
    sekarang: datetime,
    maks_umur_jam: float = 2.5,
) -> dict[str, Any]:
    """Periksa apakah pengarsipan terakhir berhasil dan belum melewati batas umur."""
    run = conn.execute(
        "SELECT run_at, status, reading_count FROM run ORDER BY run_at DESC LIMIT 1"
    ).fetchone()
    latest_row = conn.execute(
        "SELECT MAX(hour_iso) AS h FROM reading WHERE tmat_cm IS NOT NULL"
    ).fetchone()
    latest_tmat_hour = latest_row["h"] if latest_row and latest_row["h"] else None
    run_age_hours: float | None = None
    data_age_hours: float | None = None
    sekarang_utc = (
        sekarang.replace(tzinfo=timezone.utc)
        if sekarang.tzinfo is None
        else sekarang.astimezone(timezone.utc)
    )
    if run and run["run_at"]:
        run_age_hours = max(
            0.0, (sekarang_utc - parse_hour(run["run_at"])).total_seconds() / 3600.0
        )
    if latest_tmat_hour:
        data_age_hours = max(
            0.0, (sekarang_utc - parse_hour(latest_tmat_hour)).total_seconds() / 3600.0
        )

    if run:
        run_status_str = str(run["status"] or "").strip()
        if run_status_str.lower() != "ok":
            segar = False
            alasan = (
                f"Pengarsipan terakhir tidak berhasil (status: {run_status_str}) "
                f"pada {waktu_ringkas(run['run_at'])}."
            )
        elif run_age_hours is not None and run_age_hours > maks_umur_jam:
            segar = False
            alasan = (
                f"Pengarsipan terakhir sudah {durasi(run_age_hours)} lalu "
                f"({waktu_ringkas(run['run_at'])}, batas {num(maks_umur_jam)} jam)."
            )
        else:
            segar = True
            alasan = ""
    else:
        segar = False
        alasan = "Belum ada riwayat pengarsipan di tabel run."

    return {
        "segar": segar,
        "alasan": alasan,
        "maks_umur_jam": float(maks_umur_jam),
        "run_at": run["run_at"] if run else None,
        "run_status": run["status"] if run else None,
        "run_reading_count": int(run["reading_count"]) if run else 0,
        "run_age_hours": round(run_age_hours, 2) if run_age_hours is not None else None,
        "latest_tmat_hour": latest_tmat_hour,
        "data_age_hours": round(data_age_hours, 2) if data_age_hours is not None else None,
    }


BALIK_MENU_WA = "Balas *menu* untuk kembali ke daftar menu."
MAKS_PANJANG_PESAN_WA = 120
_RE_KONTROL_WA = re.compile(r"[\x00-\x1f\x7f]+")
_RE_FORMAT_WA = re.compile(r'[*_~`"]+')


def _normal_kata(teks: str) -> str:
    """Normalisasi teks pencarian: huruf kecil, tanpa tanda baca berulang."""
    return re.sub(r"[^a-z0-9]+", " ", (teks or "").lower()).strip()


def _rapat_kata(teks: str) -> str:
    """Normalisasi teks tanpa spasi/tanda baca (mis. 'EBO-75' -> 'ebo75')."""
    return re.sub(r"[^a-z0-9]+", "", (teks or "").lower())


def _bersihkan_cuplikan_wa(teks: str, maks: int = 40) -> str:
    """Sanitasi teks masukan pengguna sebelum dipantulkan ke balasan WhatsApp."""
    tanpa_kontrol = _RE_KONTROL_WA.sub(" ", teks or "")
    tanpa_format = _RE_FORMAT_WA.sub("", tanpa_kontrol)
    bersih = " ".join(tanpa_format.split())
    if len(bersih) > maks:
        return bersih[: maks - 1].rstrip() + "…"
    return bersih


def validasi_url_http(mentah: str, bawaan: str = "") -> str:
    """Validasi URL http/https tanpa spasi atau karakter kontrol; kembalikan bawaan bila tidak valid."""
    teks = str(mentah or "").strip()
    if not teks or any(ch.isspace() or ord(ch) < 32 for ch in teks):
        return bawaan
    if not teks.startswith(("http://", "https://")):
        return bawaan
    bagian = urlsplit(teks)
    if bagian.scheme not in ("http", "https") or not bagian.hostname:
        return bawaan
    return urlunsplit((bagian.scheme, bagian.netloc, bagian.path.rstrip("/"), "", ""))


def _public_base_url(env: Mapping[str, str] | None = None) -> str:
    """Baca PUBLIC_BASE_URL (opsional) untuk tautan detail stasiun di WhatsApp."""
    sumber = env if env is not None else os.environ
    return validasi_url_http(str(sumber.get("PUBLIC_BASE_URL", "") or ""), "")


def _jendela_24jam_iso(sekarang: datetime) -> tuple[str, str]:
    """Kembalikan rentang 24 jam UTC [awal, akhir) konsisten dengan laporan.py."""
    sekarang_utc = (
        sekarang.replace(tzinfo=timezone.utc)
        if sekarang.tzinfo is None
        else sekarang.astimezone(timezone.utc)
    )
    batas_akhir = sekarang_utc.replace(minute=0, second=0, microsecond=0) + timedelta(
        hours=1
    )
    batas_awal = batas_akhir - timedelta(hours=24)
    return (
        batas_awal.strftime("%Y-%m-%dT%H:%M:%SZ"),
        batas_akhir.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def _banner_data_basi(conn: sqlite3.Connection | None, sekarang: datetime) -> str:
    """Kembalikan banner peringatan singkat bila pengarsipan terakhir gagal atau basi."""
    if conn is None:
        return ""
    info = status_kesegaran_arsip(conn, sekarang, baca_batas_basi())
    if info["segar"] or info["run_at"] is None:
        return ""
    return f"⚠️ *Data belum terbaru:* {info['alasan']}"


def _sisip_banner_basi(
    teks: str, conn: sqlite3.Connection | None, sekarang: datetime
) -> str:
    banner = _banner_data_basi(conn, sekarang)
    if not banner:
        return teks
    return f"{banner}\n\n{teks}"


def _saran_typo(
    kueri: str, kandidat: Sequence[str], maks: int = 1, cutoff: float = 0.6
) -> list[str]:
    """Cari kandidat terdekat untuk saran salah ketik."""
    kunci = _normal_kata(kueri)
    if not kunci:
        return []
    peta_norm: dict[str, str] = {}
    peta_rapat: dict[str, str] = {}
    for item in kandidat:
        n = _normal_kata(item)
        r = _rapat_kata(item)
        if n and n not in peta_norm:
            peta_norm[n] = item
        if r and r not in peta_rapat:
            peta_rapat[r] = item
    cocok = difflib.get_close_matches(kunci, list(peta_norm.keys()), n=maks, cutoff=cutoff)
    if cocok:
        return [peta_norm[c] for c in cocok]
    kunci_rapat = _rapat_kata(kueri)
    if len(kunci_rapat) >= 3:
        cocok_r = difflib.get_close_matches(
            kunci_rapat, list(peta_rapat.keys()), n=maks, cutoff=cutoff
        )
        if cocok_r:
            return [peta_rapat[c] for c in cocok_r]
    return []


def _cocok_pt(stasiun: Sequence[sqlite3.Row], teks: str) -> str | None:
    """Cocokkan nama PT tanpa peka huruf besar/kecil atau awalan 'PT '."""
    bersih = (teks or "").strip()
    if not bersih:
        return None
    if bersih.lower().startswith("pt "):
        bersih = bersih[3:].strip()
    kunci = _normal_kata(bersih)
    if not kunci:
        return None
    for pt in sorted({s["pt"] for s in stasiun if s["pt"]}):
        if _normal_kata(pt) == kunci:
            return pt
    return None


def _cocok_area(stasiun: Sequence[sqlite3.Row], teks: str) -> str | None:
    """Cocokkan nama area termasuk alias Kalimantan Barat -> Kalbar."""
    kunci = _normal_kata(teks)
    if not kunci:
        return None
    alias = {
        "kalimantan barat": "kalbar",
        "kal bar": "kalbar",
    }
    kunci = alias.get(kunci, kunci)
    for area in sorted({s["region"] for s in stasiun if s["region"]}):
        if _normal_kata(area) == kunci:
            return area
    return None


def _cari_alat(stasiun: Sequence[sqlite3.Row], kueri: str) -> list[sqlite3.Row]:
    """Cari alat berdasarkan IMEI atau kata kunci nama (termasuk tanpa spasi/tanda hubung)."""
    mentah = (kueri or "").strip()
    if not mentah:
        return []
    kunci = _normal_kata(mentah)
    if not kunci:
        return []
    for s in stasiun:
        if s["imei"] == mentah:
            return [s]
    sama_persis = [s for s in stasiun if _normal_kata(s["name"]) == kunci]
    if sama_persis:
        return sama_persis
    rapat_kueri = _rapat_kata(mentah)
    if rapat_kueri:
        sama_rapat = [s for s in stasiun if _rapat_kata(s["name"]) == rapat_kueri]
        if sama_rapat:
            return sama_rapat
    if mentah.isdigit() and len(mentah) >= 6:
        cocok_imei = [s for s in stasiun if mentah in s["imei"]]
        if cocok_imei:
            return cocok_imei
    token = kunci.split()
    hasil: list[sqlite3.Row] = []
    for s in stasiun:
        gabung = _normal_kata(f"{s['pt']} {s['name']}")
        if all(t in gabung for t in token):
            hasil.append(s)
    if hasil:
        return hasil
    # Pencocokan rapat agar "EBO75" menemukan "THIP EBO - 75-01" (tidak menyentuh IMEI)
    if len(rapat_kueri) >= 3:
        for s in stasiun:
            gabung_rapat = _rapat_kata(f"{s['pt']} {s['name']}")
            if rapat_kueri in gabung_rapat:
                hasil.append(s)
    return hasil


def _hitung_penyebab_perlu(perlu: Sequence[dict[str, Any]]) -> tuple[int, int]:
    """Hitung jumlah alat unik dengan masalah tidak kirim data dan baterai lemah."""
    n_tidak = 0
    n_bat = 0
    for d in perlu:
        daftar_teks = [m[0] for m in d["masalah"]]
        if any(t.startswith(KATEGORI_TIDAK_UPLOAD) for t in daftar_teks):
            n_tidak += 1
        if any(t.startswith("Baterai lemah") for t in daftar_teks):
            n_bat += 1
    return n_tidak, n_bat


def _pesan_semua_aman(judul: str, jumlah: int, tempat: str, sekarang: datetime) -> str:
    return "\n".join(
        [
            f"✅ *{judul}*",
            label_waktu(sekarang),
            "",
            f"Semua {jumlah} alat{tempat} aktif dan baterai normal. Tidak ada yang perlu dicek.",
        ]
    )


def teks_menu() -> str:
    """Daftar pilihan menu utama bot WhatsApp dalam bahasa Indonesia polos."""
    return "\n".join(
        [
            "📋 *Menu TMAT*",
            "",
            "Pilih info yang ingin dicek. Balas angkanya atau langsung ketik kata kunci:",
            "",
            "1. *Ringkasan* — kondisi semua alat saat ini",
            "2. *Perlu dicek* — daftar alat bermasalah semua PT",
            "3. *Laporan PT* — cek satu PT (contoh: ketik *THIP*)",
            "4. *Laporan area* — cek *Kalbar* atau *Riau*",
            "5. *Zona TMAT* — alat di zona kering atau sangat dangkal",
            "6. *Cek alat* — cari 1 alat (contoh: *cek EBO 75*)",
            "7. *Info data* — kapan data terakhir diperbarui",
            "8. *Rekap data* — ketersediaan data 24 jam per PT",
            "9. *Hujan 24 jam* — curah hujan dan respons TMAT",
            "",
            "Tip: langsung ketik nama PT (misalnya *THIP* atau *GAN*), area (*Riau*), *rekap*, *hujan*, atau nama alat (*EBO 75* / *EBO75*).",
        ]
    )


def teks_ringkasan(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Ringkasan kondisi seluruh alat (piramida terbalik) untuk menu bot WhatsApp."""
    a = aturan if aturan is not None else muat_aturan()
    total = len(stasiun)
    perlu = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", a)
    area_unik = sorted({s["region"] for s in stasiun if s["region"]})

    if not perlu:
        baris = [
            "✅ *Ringkasan TMAT*",
            label_waktu(sekarang),
            "",
            f"Semua {total} alat aktif dan baterai normal. Tidak ada yang perlu dicek.",
        ]
        if area_unik:
            baris.append("")
            for area in area_unik:
                jumlah = sum(1 for s in stasiun if s["region"] == area)
                baris.append(f"• *{area}*: {jumlah} alat")
        baris += ["", "Lanjut: ketik *rekap*, *hujan*, *zona*, atau *menu*."]
        return _sisip_banner_basi("\n".join(baris), conn, sekarang)

    aman = total - len(perlu)
    n_tidak, n_bat = _hitung_penyebab_perlu(perlu)
    batas_bat = num(a.baterai_lemah_maks, 0)
    baris = ["📊 *Ringkasan TMAT*", label_waktu(sekarang), ""]
    if n_tidak and n_bat:
        baris += [
            f"Dari {total} alat, {len(perlu)} perlu dicek dan {aman} aman:",
            f"• Tidak kirim data: {n_tidak} alat",
            f"• Baterai lemah ({batas_bat}% ke bawah): {n_bat} alat",
        ]
    elif n_tidak:
        baris.append(
            f"Dari {total} alat, {n_tidak} perlu dicek (tidak kirim data) dan {aman} aman."
        )
    else:
        baris.append(
            f"Dari {total} alat, {n_bat} perlu dicek (baterai lemah {batas_bat}% ke bawah) dan {aman} aman."
        )

    contoh_pt = ""
    if area_unik:
        baris += ["", PEMISAH_WA, "📍 *Sebaran per area*", ""]
        info_area: list[tuple[int, str, int]] = []
        for area in area_unik:
            jumlah_area = sum(1 for s in stasiun if s["region"] == area)
            kena_area = sum(1 for d in perlu if d["s"]["region"] == area)
            info_area.append((kena_area, area, jumlah_area))
        info_area.sort(key=lambda item: (-item[0], item[1]))
        for kena_area, area, jumlah_area in info_area:
            if kena_area > 0:
                baris.append(
                    f"• *{area}*: {jumlah_area} alat, {kena_area} perlu dicek"
                )
                pt_di_area = sorted(
                    {s["pt"] for s in stasiun if s["region"] == area and s["pt"]}
                )
                rincian_pt: list[tuple[int, str, int]] = []
                for nama_pt in pt_di_area:
                    kena_pt = sum(
                        1
                        for d in perlu
                        if d["s"]["region"] == area and d["s"]["pt"] == nama_pt
                    )
                    if kena_pt > 0:
                        total_pt = sum(
                            1
                            for s in stasiun
                            if s["region"] == area and s["pt"] == nama_pt
                        )
                        rincian_pt.append((kena_pt, nama_pt, total_pt))
                rincian_pt.sort(key=lambda item: (-item[0], item[1]))
                for kena_pt, nama_pt, total_pt in rincian_pt:
                    if not contoh_pt:
                        contoh_pt = nama_pt
                    baris.append(
                        f"  - {_nama_pt(nama_pt)}: {kena_pt} dari {total_pt} alat"
                    )
            else:
                baris.append(f"• *{area}*: {jumlah_area} alat, semua aman")

    if contoh_pt:
        baris += [
            "",
            f"Lanjut: balas *2* untuk rincian semua PT, nama PT (misalnya *{contoh_pt}*), atau *menu*.",
        ]
    else:
        baris += ["", "Lanjut: balas *2* untuk rincian, *rekap*, atau *menu*."]
    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_perlu_dicek(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Laporan alat perlu dicek semua PT, atau pesan tenang bila semua aman."""
    a = aturan if aturan is not None else muat_aturan()
    perlu = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", a)
    isi = teks_whatsapp(perlu, len(stasiun), "", "", sekarang, "semua", a)
    if isi:
        return _sisip_banner_basi(isi, conn, sekarang)
    return _sisip_banner_basi(
        _pesan_semua_aman("Laporan TMAT — semua PT", len(stasiun), "", sekarang),
        conn,
        sekarang,
    )


def teks_daftar_pt(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Daftar pilihan PT dengan sorotan PT yang sedang bermasalah lebih dulu."""
    a = aturan if aturan is not None else muat_aturan()
    perlu = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", a)
    semua_pt = sorted({s["pt"] for s in stasiun if s["pt"]})
    if not semua_pt:
        return "\n".join(
            [
                "🏢 *Pilih PT*",
                "",
                "Belum ada PT terdaftar di arsip.",
                "",
                BALIK_MENU_WA,
            ]
        )
    bermasalah: list[tuple[int, str, int, str]] = []
    aman: list[str] = []
    for pt in semua_pt:
        total_pt = sum(1 for s in stasiun if s["pt"] == pt)
        kena_pt = sum(1 for d in perlu if d["s"]["pt"] == pt)
        area_pt = ", ".join(
            sorted({s["region"] for s in stasiun if s["pt"] == pt and s["region"]})
        )
        if kena_pt > 0:
            bermasalah.append((kena_pt, pt, total_pt, area_pt))
        else:
            aman.append(pt)
    bermasalah.sort(key=lambda item: (-item[0], item[1]))

    baris = ["🏢 *Pilih PT*", ""]
    if bermasalah:
        baris.append("PT dengan alat perlu dicek:")
        for kena_pt, pt, total_pt, area_pt in bermasalah:
            ket_area = f" ({area_pt})" if area_pt else ""
            baris.append(
                f"• *{pt}*{ket_area} — {kena_pt} dari {total_pt} alat perlu dicek"
            )
        if aman:
            baris.append("")
            baris.append("PT lainnya (semua aman):")
            baris.append("• " + ", ".join(f"*{pt}*" for pt in aman))
    else:
        baris.append("Semua PT aman saat ini:")
        baris.append("• " + ", ".join(f"*{pt}*" for pt in aman))

    contoh = bermasalah[0][1] if bermasalah else semua_pt[0]
    baris += [
        "",
        f"Ketik nama PT untuk melihat laporannya, misalnya *{contoh}*.",
        BALIK_MENU_WA,
    ]
    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_laporan_pt(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    nama_pt: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Laporan TMAT khusus satu PT, atau saran/daftar PT bila nama belum cocok."""
    a = aturan if aturan is not None else muat_aturan()
    pt = _cocok_pt(stasiun, nama_pt)
    if not pt:
        semua_pt = sorted({s["pt"] for s in stasiun if s["pt"]})
        daftar_pt = ", ".join(f"*{p}*" for p in semua_pt)
        cuplikan = _bersihkan_cuplikan_wa(nama_pt)
        saran = _saran_typo(nama_pt, semua_pt, maks=1, cutoff=0.6)
        baris = [f'PT "{cuplikan}" belum ditemukan.', ""]
        if saran:
            baris.append(f"Mungkin maksud Anda *{saran[0]}*?")
        baris.append(
            f"Pilihan yang tersedia: {daftar_pt}."
            if daftar_pt
            else "Belum ada PT terdaftar."
        )
        baris.append(BALIK_MENU_WA)
        return "\n".join(baris)
    perlu_pt = daftar_perlu_dicek(conn, stasiun, sekarang, "", pt, a)
    total_pt = sum(1 for s in stasiun if s["pt"] == pt)
    isi = teks_whatsapp(perlu_pt, total_pt, "", pt, sekarang, "semua", a)
    if isi:
        return _sisip_banner_basi(isi, conn, sekarang)
    label_pt = _nama_pt(pt)
    return _sisip_banner_basi(
        _pesan_semua_aman(
            f"Laporan TMAT — {label_pt}", total_pt, f" di {label_pt}", sekarang
        ),
        conn,
        sekarang,
    )


def teks_daftar_area(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Daftar pilihan area beserta jumlah alat dan status perlu dicek."""
    a = aturan if aturan is not None else muat_aturan()
    perlu = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", a)
    semua_area = sorted({s["region"] for s in stasiun if s["region"]})
    if not semua_area:
        return "\n".join(
            [
                "🗺️ *Pilih area*",
                "",
                "Belum ada area terdaftar di arsip.",
                "",
                BALIK_MENU_WA,
            ]
        )
    baris = ["🗺️ *Pilih area*", ""]
    for area in semua_area:
        total_area = sum(1 for s in stasiun if s["region"] == area)
        kena_area = sum(1 for d in perlu if d["s"]["region"] == area)
        if kena_area > 0:
            baris.append(f"• *{area}* — {total_area} alat, {kena_area} perlu dicek")
        else:
            baris.append(f"• *{area}* — {total_area} alat, semua aman")
    pilihan = " atau ".join(f"*{ar}*" for ar in semua_area)
    baris += [
        "",
        f"Ketik {pilihan} untuk melihat laporannya.",
        BALIK_MENU_WA,
    ]
    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_laporan_area(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    nama_area: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Laporan TMAT khusus satu area, atau saran/daftar area bila belum cocok."""
    a = aturan if aturan is not None else muat_aturan()
    area = _cocok_area(stasiun, nama_area)
    if not area:
        semua_area = sorted({s["region"] for s in stasiun if s["region"]})
        pilihan = ", ".join(f"*{ar}*" for ar in semua_area)
        cuplikan = _bersihkan_cuplikan_wa(nama_area)
        saran = _saran_typo(nama_area, semua_area, maks=1, cutoff=0.6)
        baris = [f'Area "{cuplikan}" belum ditemukan.', ""]
        if saran:
            baris.append(f"Mungkin maksud Anda *{saran[0]}*?")
        baris.append(
            f"Pilihan yang tersedia: {pilihan}."
            if pilihan
            else "Belum ada area terdaftar."
        )
        baris.append(BALIK_MENU_WA)
        return "\n".join(baris)
    perlu_area = daftar_perlu_dicek(conn, stasiun, sekarang, area, "", a)
    total_area = sum(1 for s in stasiun if s["region"] == area)
    isi = teks_whatsapp(perlu_area, total_area, area, "", sekarang, "semua", a)
    if isi:
        return _sisip_banner_basi(isi, conn, sekarang)
    return _sisip_banner_basi(
        _pesan_semua_aman(
            f"Laporan TMAT — Area {area}", total_area, f" di Area {area}", sekarang
        ),
        conn,
        sekarang,
    )


def teks_zona(
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Ringkasan zona gambut KPN dan daftar alat di zona kering atau sangat dangkal."""
    a = aturan if aturan is not None else muat_aturan()
    lingkup = [
        s
        for s in stasiun
        if (not area or s["region"] == area) and (not pt or s["pt"] == pt)
    ]
    label_pt = _nama_pt(pt)
    if label_pt and area:
        cakupan = f"{label_pt} (Area {area})"
    elif label_pt:
        cakupan = label_pt
    elif area:
        cakupan = f"Area {area}"
    else:
        cakupan = "semua PT"

    kering: list[sqlite3.Row] = []
    dangkal: list[sqlite3.Row] = []
    ideal = 0
    kosong = 0
    for s in lingkup:
        z = zona(s["nilai_terakhir"], a)
        if z == "kering":
            kering.append(s)
        elif z == "dangkal":
            dangkal.append(s)
        elif z == "ideal":
            ideal += 1
        else:
            kosong += 1

    kering.sort(key=lambda s: (float(s["nilai_terakhir"]), s["name"]))
    dangkal.sort(key=lambda s: (-float(s["nilai_terakhir"]), s["name"]))

    batas_kering = num(a.tmat_kering_batas, 0)
    batas_dangkal = num(a.tmat_dangkal_batas, 0)
    baris = [
        f"💧 *Zona TMAT — {cakupan}*",
        label_waktu(sekarang),
        "",
        f"Dari {len(lingkup)} alat:",
        f"• Ideal ({batas_kering} sampai {batas_dangkal} cm): {ideal} alat",
        f"• Kering (di bawah {batas_kering} cm): {len(kering)} alat",
        f"• Sangat dangkal (di atas {batas_dangkal} cm): {len(dangkal)} alat",
        f"• Tanpa angka: {kosong} alat",
    ]

    if not kering and not dangkal:
        baris.append("")
        if ideal > 0:
            baris.append("Semua alat yang mengirim angka berada di zona Ideal.")
        else:
            baris.append("Belum ada angka TMAT di arsip.")
    else:
        if kering:
            baris += ["", PEMISAH_WA, f"🏜️ *Kering ({len(kering)} alat)*", ""]
            for i, s in enumerate(kering, 1):
                st_lbl = status_pengiriman(s["terakhir"], sekarang, a)[0]
                lokasi = " · ".join(
                    x
                    for x in (
                        "" if pt else s["pt"],
                        "" if area else s["region"],
                        waktu_ringkas(s["terakhir"]) if s["terakhir"] else "",
                        st_lbl if st_lbl != "Aktif" else "",
                    )
                    if x
                )
                baris.append(f"{i}. *{s['name']}* — {num(s['nilai_terakhir'])} cm")
                if lokasi:
                    baris.append(f"   {lokasi}")
                if i < len(kering):
                    baris.append("")

        if dangkal:
            baris += ["", PEMISAH_WA, f"🌊 *Sangat dangkal ({len(dangkal)} alat)*", ""]
            for i, s in enumerate(dangkal, 1):
                st_lbl = status_pengiriman(s["terakhir"], sekarang, a)[0]
                lokasi = " · ".join(
                    x
                    for x in (
                        "" if pt else s["pt"],
                        "" if area else s["region"],
                        waktu_ringkas(s["terakhir"]) if s["terakhir"] else "",
                        st_lbl if st_lbl != "Aktif" else "",
                    )
                    if x
                )
                baris.append(f"{i}. *{s['name']}* — {num(s['nilai_terakhir'])} cm")
                if lokasi:
                    baris.append(f"   {lokasi}")
                if i < len(dangkal):
                    baris.append("")

    if not pt and not area:
        contoh_pt = sorted({s["pt"] for s in stasiun if s["pt"]})
        contoh_ar = sorted({s["region"] for s in stasiun if s["region"]})
        saran_filter = " atau ".join(
            x
            for x in (
                f"*zona {contoh_pt[0]}*" if contoh_pt else "",
                f"*zona {contoh_ar[0]}*" if contoh_ar else "",
            )
            if x
        )
        if saran_filter:
            baris += ["", f"Lanjut: ketik {saran_filter}, *hujan*, atau *menu*."]
        else:
            baris += ["", "Lanjut: ketik *hujan*, *rekap*, atau *menu*."]
    else:
        baris += ["", "Lanjut: ketik *cek <nama alat>*, *zona* untuk semua PT, atau *menu*."]

    return _sisip_banner_basi("\n".join(baris).rstrip(), conn, sekarang)


def _label_ringkas_status_alat(
    masalah: Sequence[tuple[str, str, str, str, str]],
) -> str:
    if not masalah:
        return "✅ Aman"
    rincian: list[str] = []
    for teks, _kelas, _waktu, _sejak, _sejak_iso in masalah:
        if teks.startswith("Baterai lemah"):
            rincian.append("baterai lemah")
        elif teks.startswith("Tidak ada data"):
            rincian.append("belum ada data")
        elif teks.startswith("Tidak kirim"):
            rincian.append("tidak kirim data")
        elif teks.startswith("Terlambat"):
            rincian.append("terlambat")
        else:
            rincian.append(teks.lower())
    return "⚠️ Perlu dicek (" + ", ".join(rincian) + ")"


def _ringkasan_24jam_alat(
    conn: sqlite3.Connection,
    imei: str,
    terakhir_iso: str | None,
    nilai_terakhir: float | None,
    sekarang: datetime,
) -> tuple[str, str]:
    """Hitung tren TMAT 24 jam dan total curah hujan 24 jam untuk 1 stasiun."""
    awal_iso, akhir_iso = _jendela_24jam_iso(sekarang)
    rows = conn.execute(
        """SELECT hour_iso, tmat_cm, rain_mm
           FROM reading
           WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
           ORDER BY hour_iso ASC""",
        (imei, awal_iso, akhir_iso),
    ).fetchall()

    tren_teks = ""
    if terakhir_iso and nilai_terakhir is not None and awal_iso <= terakhir_iso < akhir_iso:
        tmat_valid = [r for r in rows if r["tmat_cm"] is not None]
        if len(tmat_valid) >= 2 and tmat_valid[0]["hour_iso"] < terakhir_iso:
            delta = float(nilai_terakhir) - float(tmat_valid[0]["tmat_cm"])
            if abs(delta) < 0.05:
                tren_teks = "stabil 24 jam"
            elif delta > 0:
                tren_teks = f"naik {num(delta)} cm/24 jam"
            else:
                tren_teks = f"turun {num(abs(delta))} cm/24 jam"

    hujan_vals = [float(r["rain_mm"]) for r in rows if r["rain_mm"] is not None]
    hujan_teks = ""
    if hujan_vals:
        total_hujan = sum(v for v in hujan_vals if v > 0)
        jam_hujan = sum(1 for v in hujan_vals if v > 0)
        if total_hujan > 0:
            hujan_teks = f"{num(total_hujan)} mm ({jam_hujan} jam hujan)"
        else:
            hujan_teks = "0 mm (tidak hujan)"
    return tren_teks, hujan_teks


def _kartu_detail_alat(
    conn: sqlite3.Connection,
    s: sqlite3.Row,
    sekarang: datetime,
    aturan: AturanAmbang,
) -> str:
    status, lama, _kelas = status_pengiriman(s["terakhir"], sekarang, aturan)
    masalah = masalah_alat(conn, s, sekarang, aturan)
    perhatian = indikator_perhatian(conn, s, aturan)
    tren_24j, hujan_24j = _ringkasan_24jam_alat(
        conn, s["imei"], s["terakhir"], s["nilai_terakhir"], sekarang
    )
    lokasi = " · ".join(
        x for x in (s["pt"], s["region"], (s["uplink_mode"] or "").upper()) if x
    )
    baris = [f"📡 *{s['name']}*"]
    if lokasi:
        baris.append(lokasi)
    baris += ["", f"Status: {_label_ringkas_status_alat(masalah)}"]

    if s["terakhir"]:
        baris.append(
            f"• Pengiriman: {status} — {lama} (terakhir {waktu_ringkas(s['terakhir'])})"
        )
    else:
        baris.append("• Pengiriman: belum ada data TMAT di arsip")

    z = zona(s["nilai_terakhir"], aturan)
    if s["nilai_terakhir"] is not None:
        ket_zona = f"{NAMA_ZONA[z]}, {tren_24j}" if tren_24j else NAMA_ZONA[z]
        baris.append(f"• TMAT: {num(s['nilai_terakhir'])} cm ({ket_zona})")
    else:
        baris.append("• TMAT: belum ada angka")

    if hujan_24j:
        baris.append(f"• Hujan 24 jam: {hujan_24j}")

    label_b, kelas_b = status_baterai(s["batt_soc"], aturan)
    if s["batt_soc"] is not None:
        ket_bat = f"{num(s['batt_soc'], 0)}%"
        sejak_iso_bat = ""
        for teks, _k, _w, _sj, sj_iso in (*masalah, *perhatian):
            if teks.startswith("Baterai "):
                sejak_iso_bat = sj_iso
                break
        if kelas_b in ("s-tidak", "s-lambat") and sejak_iso_bat:
            jam = (sekarang - parse_hour(sejak_iso_bat)).total_seconds() / 3600
            lama_bat = f" ({durasi(jam)})" if jam >= 1 else ""
            ket_bat += f" — {label_b.lower()} sejak {waktu_ringkas(sejak_iso_bat)}{lama_bat}"
        else:
            ket_bat += f" ({label_b})"
        baris.append(f"• Baterai: {ket_bat}")
    else:
        baris.append("• Baterai: belum ada data")

    label_s, kelas_s = status_sinyal(s["rtt_ms"], aturan)
    if s["rtt_ms"] is not None:
        ket_sin = f"{label_s} ({num(s['rtt_ms'], 0)} ms)"
        sejak_iso_sin = ""
        for teks, _k, _w, _sj, sj_iso in perhatian:
            if teks.startswith("Sinyal "):
                sejak_iso_sin = sj_iso
                break
        if kelas_s == "s-tidak" and sejak_iso_sin:
            jam = (sekarang - parse_hour(sejak_iso_sin)).total_seconds() / 3600
            lama_sin = f" ({durasi(jam)})" if jam >= 1 else ""
            ket_sin += f" — sejak {waktu_ringkas(sejak_iso_sin)}{lama_sin}"
        baris.append(f"• Sinyal: {ket_sin}")
    else:
        baris.append("• Sinyal: belum ada data")

    base_url = _public_base_url()
    if base_url:
        baris += ["", "🔗 *Buka grafik:*", f"{base_url}/stasiun/{s['imei']}"]

    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_cek_alat(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    kueri: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Cari dan tampilkan status 1 alat (lengkap), 2–3 alat (ringkas), atau daftar pilih."""
    a = aturan if aturan is not None else muat_aturan()
    bersih = (kueri or "").strip()
    if not bersih:
        return "\n".join(
            [
                "🔎 *Cek alat*",
                "",
                "Ketik sebagian nama alat atau nomor IMEI, misalnya *cek EBO 75* atau *EBO75*.",
                BALIK_MENU_WA,
            ]
        )
    cuplikan = _bersihkan_cuplikan_wa(bersih)
    hasil = _cari_alat(stasiun, bersih)
    if not hasil:
        saran = _saran_typo(bersih, [s["name"] for s in stasiun], maks=3, cutoff=0.55)
        baris = [f'Alat "{cuplikan}" belum ditemukan.', ""]
        if saran:
            daftar_saran = ", ".join(f"*{nm}*" for nm in saran)
            baris.append(f"Mungkin maksud Anda: {daftar_saran}?")
        else:
            baris.append(
                "Coba potongan nama yang lebih pendek, misalnya *EBO 75* atau *TAY 28*."
            )
        baris.append(BALIK_MENU_WA)
        return "\n".join(baris)
    if len(hasil) == 1:
        return _kartu_detail_alat(conn, hasil[0], sekarang, a)

    if len(hasil) <= 3:
        blok: list[str] = [f'🔎 Ditemukan {len(hasil)} alat untuk "{cuplikan}":', ""]
        for i, s in enumerate(hasil, 1):
            masalah = masalah_alat(conn, s, sekarang, a)
            lokasi = " · ".join(
                x for x in (s["pt"], s["region"], (s["uplink_mode"] or "").upper()) if x
            )
            tmat_ket = (
                f"TMAT {num(s['nilai_terakhir'])} cm"
                if s["nilai_terakhir"] is not None
                else "TMAT kosong"
            )
            bat_ket = (
                f"baterai {num(s['batt_soc'], 0)}%"
                if s["batt_soc"] is not None
                else "baterai kosong"
            )
            terakhir_ket = (
                waktu_ringkas(s["terakhir"]) if s["terakhir"] else "belum ada data"
            )
            blok.append(f"• *{s['name']}*")
            if lokasi:
                blok.append(f"  {lokasi}")
            blok.append(
                f"  {_label_ringkas_status_alat(masalah)} · {tmat_ket} · {bat_ket}"
            )
            blok.append(f"  Terakhir: {terakhir_ket}")
            if i < len(hasil):
                blok.append("")
        return _sisip_banner_basi("\n".join(blok), conn, sekarang)

    terurut = sorted(
        hasil,
        key=lambda s: (0 if masalah_alat(conn, s, sekarang, a) else 1, s["name"]),
    )
    tampil = terurut[:8]
    baris = [
        f'🔎 Ditemukan {len(hasil)} alat untuk "{cuplikan}". Menampilkan {len(tampil)} alat teratas:',
        "",
    ]
    for s in tampil:
        masalah = masalah_alat(conn, s, sekarang, a)
        tanda = "⚠️" if masalah else "✅"
        baris.append(f"• {tanda} *{s['name']}* ({s['pt']} · {s['region']})")
    if len(hasil) > len(tampil):
        baris.append(f"…dan {len(hasil) - len(tampil)} alat lainnya.")
    baris += [
        "",
        "Ketik nama lebih spesifik untuk melihat detail lengkap, misalnya *cek "
        + tampil[0]["name"]
        + "*.",
        BALIK_MENU_WA,
    ]
    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_rekap(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
) -> str:
    """Rekap ketersediaan data TMAT 24 jam terakhir per PT atau daftar alat terendah."""
    _ = aturan
    lingkup = [
        s
        for s in stasiun
        if (not area or s["region"] == area) and (not pt or s["pt"] == pt)
    ]
    label_pt = _nama_pt(pt)
    if label_pt and area:
        cakupan = f"{label_pt} (Area {area})"
    elif label_pt:
        cakupan = label_pt
    elif area:
        cakupan = f"Area {area}"
    else:
        cakupan = "semua PT"

    if not lingkup:
        return "\n".join(
            [
                f"📈 *Rekap data 24 jam — {cakupan}*",
                label_waktu(sekarang),
                "",
                "Belum ada alat terdaftar pada cakupan ini.",
                "",
                BALIK_MENU_WA,
            ]
        )

    awal_iso, akhir_iso = _jendela_24jam_iso(sekarang)
    jam_target = 24
    rows = conn.execute(
        """SELECT imei,
                  COUNT(DISTINCT CASE WHEN tmat_cm IS NOT NULL THEN hour_iso END) AS jam_tmat
           FROM reading
           WHERE hour_iso >= ? AND hour_iso < ?
           GROUP BY imei""",
        (awal_iso, akhir_iso),
    ).fetchall()
    jam_per_imei = {str(r["imei"]): min(jam_target, int(r["jam_tmat"] or 0)) for r in rows}

    total_jam = sum(jam_per_imei.get(str(s["imei"]), 0) for s in lingkup)
    target_total = len(lingkup) * jam_target
    pct_total = round((total_jam / target_total) * 100.0, 1) if target_total else 0.0
    n_penuh = sum(1 for s in lingkup if jam_per_imei.get(str(s["imei"]), 0) >= jam_target)
    n_kosong = sum(1 for s in lingkup if jam_per_imei.get(str(s["imei"]), 0) == 0)
    n_sebagian = len(lingkup) - n_penuh - n_kosong

    baris = [
        f"📈 *Rekap data 24 jam — {cakupan}*",
        label_waktu(sekarang),
        "",
        f"Ketersediaan TMAT: *{num(pct_total)}%* ({total_jam} dari {target_total} jam)",
        f"• Penuh (24/24 jam): {n_penuh} alat",
        f"• Sebagian: {n_sebagian} alat · Kosong (0 jam): {n_kosong} alat",
    ]

    if not pt and not area:
        semua_pt = sorted({s["pt"] for s in lingkup if s["pt"]})
        ringkas_pt: list[tuple[float, str, str, int, int]] = []
        for nama_pt in semua_pt:
            st_pt = [s for s in lingkup if s["pt"] == nama_pt]
            jam_pt = sum(jam_per_imei.get(str(s["imei"]), 0) for s in st_pt)
            pct_pt = round((jam_pt / (len(st_pt) * jam_target)) * 100.0, 1)
            kosong_pt = sum(
                1 for s in st_pt if jam_per_imei.get(str(s["imei"]), 0) == 0
            )
            area_pt = ", ".join(sorted({s["region"] for s in st_pt if s["region"]}))
            ringkas_pt.append((pct_pt, nama_pt, area_pt, len(st_pt), kosong_pt))
        ringkas_pt.sort(key=lambda item: (item[0], item[1]))
        baris += ["", PEMISAH_WA, "🏢 *Per PT (terendah dulu)*", ""]
        for pct_pt, nama_pt, area_pt, n_alat, kosong_pt in ringkas_pt:
            ket_area = f" ({area_pt})" if area_pt else ""
            ket_kosong = f", {kosong_pt} kosong" if kosong_pt else ""
            baris.append(
                f"• *{nama_pt}*{ket_area}: *{num(pct_pt)}%* ({n_alat} alat{ket_kosong})"
            )
        contoh = ringkas_pt[0][1] if ringkas_pt else "THIP"
        baris += [
            "",
            f"Lanjut: ketik *rekap {contoh}* untuk rincian alat, *2* untuk bermasalah, atau *menu*.",
        ]
    else:
        kurang = [
            (jam_per_imei.get(str(s["imei"]), 0), s)
            for s in lingkup
            if jam_per_imei.get(str(s["imei"]), 0) < jam_target
        ]
        kurang.sort(key=lambda item: (item[0], item[1]["name"]))
        if not kurang:
            baris += ["", f"Semua {len(lingkup)} alat mengirim data penuh 24/24 jam."]
        else:
            tampil = kurang[:10]
            baris += ["", PEMISAH_WA, f"📋 *Belum penuh ({len(kurang)} alat)*", ""]
            for j_valid, s in tampil:
                pct_s = round((j_valid / jam_target) * 100.0, 1)
                ket_pt = f" ({s['pt']})" if not pt and s["pt"] else ""
                baris.append(
                    f"• *{s['name']}*{ket_pt} — {num(pct_s)}% ({j_valid}/{jam_target} jam)"
                )
            if len(kurang) > len(tampil):
                baris.append(f"…dan {len(kurang) - len(tampil)} alat lainnya.")
        baris += [
            "",
            "Lanjut: ketik *cek <nama alat>*, *rekap* untuk semua PT, atau *menu*.",
        ]

    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_hujan(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
) -> str:
    """Ringkasan curah hujan 24 jam terakhir dan respons TMAT per alat."""
    _ = aturan
    lingkup = [
        s
        for s in stasiun
        if (not area or s["region"] == area) and (not pt or s["pt"] == pt)
    ]
    label_pt = _nama_pt(pt)
    if label_pt and area:
        cakupan = f"{label_pt} (Area {area})"
    elif label_pt:
        cakupan = label_pt
    elif area:
        cakupan = f"Area {area}"
    else:
        cakupan = "semua PT"

    if not lingkup:
        return "\n".join(
            [
                f"🌧️ *Hujan 24 jam — {cakupan}*",
                label_waktu(sekarang),
                "",
                "Belum ada alat terdaftar pada cakupan ini.",
                "",
                BALIK_MENU_WA,
            ]
        )

    awal_iso, akhir_iso = _jendela_24jam_iso(sekarang)
    rows = conn.execute(
        """SELECT imei, hour_iso, rain_mm, tmat_cm
           FROM reading
           WHERE hour_iso >= ? AND hour_iso < ?
           ORDER BY imei ASC, hour_iso ASC""",
        (awal_iso, akhir_iso),
    ).fetchall()

    oleh_imei: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        oleh_imei.setdefault(str(r["imei"]), []).append(r)

    ada_hujan: list[tuple[float, int, sqlite3.Row, float | None]] = []
    n_sensor_aktif = 0
    for s in lingkup:
        daftar_r = oleh_imei.get(str(s["imei"]), [])
        rain_vals = [float(r["rain_mm"]) for r in daftar_r if r["rain_mm"] is not None]
        if not rain_vals:
            continue
        n_sensor_aktif += 1
        total_mm = sum(v for v in rain_vals if v > 0)
        jam_mm = sum(1 for v in rain_vals if v > 0)
        if total_mm > 0:
            tmat_vals = [float(r["tmat_cm"]) for r in daftar_r if r["tmat_cm"] is not None]
            delta_tmat = (
                tmat_vals[-1] - tmat_vals[0] if len(tmat_vals) >= 2 else None
            )
            ada_hujan.append((total_mm, jam_mm, s, delta_tmat))

    ada_hujan.sort(key=lambda item: (-item[0], item[2]["name"]))

    baris = [f"🌧️ *Hujan 24 jam — {cakupan}*", label_waktu(sekarang), ""]
    if n_sensor_aktif == 0:
        baris.append("Belum ada data curah hujan di arsip dalam 24 jam terakhir.")
    elif not ada_hujan:
        baris.append(
            f"Tidak ada hujan tercatat di {n_sensor_aktif} alat berdata hujan dalam 24 jam terakhir."
        )
    else:
        maks_mm, _jam_m, s_maks, _d_m = ada_hujan[0]
        baris.append(
            f"Dari {len(lingkup)} alat, {len(ada_hujan)} alat mencatat hujan "
            f"(tertinggi {num(maks_mm)} mm di *{s_maks['name']}*)."
        )
        tampil = ada_hujan[:10]
        baris += ["", PEMISAH_WA, f"💧 *Curah hujan tertinggi ({len(tampil)} alat)*", ""]
        for i, (total_mm, jam_mm, s, delta_tmat) in enumerate(tampil):
            baris.append(f"• *{s['name']}* — {num(total_mm)} mm ({jam_mm} jam)")
            info_bagian: list[str] = []
            if not pt and s["pt"]:
                info_bagian.append(s["pt"])
            if not area and s["region"]:
                info_bagian.append(s["region"])
            if s["nilai_terakhir"] is not None:
                ket_tmat = f"TMAT {num(s['nilai_terakhir'])} cm"
                if delta_tmat is not None:
                    if abs(delta_tmat) < 0.05:
                        ket_tmat += " (stabil)"
                    elif delta_tmat > 0:
                        ket_tmat += f" (naik {num(delta_tmat)} cm)"
                    else:
                        ket_tmat += f" (turun {num(abs(delta_tmat))} cm)"
                info_bagian.append(ket_tmat)
            if info_bagian:
                baris.append("  " + " · ".join(info_bagian))
            if i + 1 < len(tampil):
                baris.append("")
        if len(ada_hujan) > len(tampil):
            baris.append(f"…dan {len(ada_hujan) - len(tampil)} alat lainnya.")

    if not pt and not area:
        baris += [
            "",
            "Lanjut: ketik *hujan <PT|area>* untuk saring, *cek <nama alat>*, atau *menu*.",
        ]
    else:
        baris += [
            "",
            "Lanjut: ketik *cek <nama alat>*, *hujan* untuk semua PT, atau *menu*.",
        ]
    return _sisip_banner_basi("\n".join(baris), conn, sekarang)


def teks_info(conn: sqlite3.Connection, sekarang: datetime | None = None) -> str:
    """Info jam data dan proses pengarsipan terakhir dalam bahasa Indonesia polos."""
    jam = conn.execute("SELECT MAX(hour_iso) AS h FROM reading").fetchone()["h"]
    run = conn.execute(
        "SELECT run_at, status, reading_count FROM run ORDER BY run_at DESC LIMIT 1"
    ).fetchone()
    stat = conn.execute(
        "SELECT COUNT(*) AS n_alat, COUNT(DISTINCT pt) AS n_pt FROM station"
    ).fetchone()
    baris = ["ℹ️ *Info data TMAT*"]
    if sekarang is not None:
        baris.append(label_waktu(sekarang))
    baris.append("")
    if jam:
        baris.append(f"• Data terbaru: {waktu_ringkas(jam)}")
    else:
        baris.append("• Data terbaru: belum ada data di arsip.")
    if run:
        status_mentah = str(run["status"] or "").strip()
        if status_mentah.lower() == "ok":
            status_teks = "berhasil"
        else:
            status_teks = f"perlu dicek ({status_mentah})"
        baris.append(
            f"• Pembaruan arsip terakhir: {waktu_ringkas(run['run_at'])} "
            f"({status_teks}, {run['reading_count']} catatan)"
        )
    if stat and stat["n_alat"]:
        baris.append(
            f"• Jumlah alat terdaftar: {stat['n_alat']} alat di {stat['n_pt']} PT"
        )
    baris += ["", "Lanjut: ketik *1* untuk ringkasan, *8* untuk rekap data, atau *menu*."]
    hasil = "\n".join(baris)
    if sekarang is not None:
        return _sisip_banner_basi(hasil, conn, sekarang)
    return hasil


def _saring_pt_atau_area(
    stasiun: Sequence[sqlite3.Row],
    sisa: str,
    nama_perintah: str,
) -> tuple[str, str, str]:
    """Cocokkan sisa argumen ke PT atau area; kembalikan (area, pt, pesan_galat)."""
    pt_cocok = _cocok_pt(stasiun, sisa)
    if pt_cocok:
        return "", pt_cocok, ""
    area_cocok = _cocok_area(stasiun, sisa)
    if area_cocok:
        return area_cocok, "", ""
    cuplikan = _bersihkan_cuplikan_wa(sisa)
    kandidat = sorted({s["pt"] for s in stasiun if s["pt"]}) + sorted(
        {s["region"] for s in stasiun if s["region"]}
    )
    saran = _saran_typo(sisa, kandidat, maks=1, cutoff=0.6)
    baris = [f'Filter {nama_perintah} "{cuplikan}" belum ditemukan.', ""]
    if saran:
        baris.append(f"Mungkin maksud Anda *{nama_perintah} {saran[0]}*?")
    baris.append(
        f"Ketik *{nama_perintah}* untuk semua PT, atau sertakan nama PT atau area "
        f"(misalnya *{nama_perintah} THIP* atau *{nama_perintah} Riau*)."
    )
    baris.append(BALIK_MENU_WA)
    return "", "", "\n".join(baris)


def jawab_menu_wa(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    pesan: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Router satu pintu untuk balasan menu bot WhatsApp (angka 1–9 dan kata kunci)."""
    a = aturan if aturan is not None else muat_aturan()
    mentah = " ".join(_RE_KONTROL_WA.sub(" ", pesan or "").split())
    while mentah.startswith(("/", "!")):
        mentah = mentah[1:].strip()
    if not mentah:
        return teks_menu()
    if len(mentah) > MAKS_PANJANG_PESAN_WA:
        return "\n".join(
            [
                "Pesan terlalu panjang.",
                "",
                "Ketik angka *1* sampai *9*, nama PT (misalnya *THIP*), area (*Riau*), atau nama alat (*EBO 75*).",
                BALIK_MENU_WA,
            ]
        )

    kecil = " ".join(mentah.lower().split())
    if kecil in (
        "0",
        "menu",
        "bantuan",
        "help",
        "mulai",
        "start",
        "halo",
        "hai",
        "hi",
        "?",
    ):
        return teks_menu()
    if kecil in ("1", "ringkasan", "status"):
        return teks_ringkasan(conn, stasiun, sekarang, a)
    if kecil in ("2", "perlu-dicek", "perlu dicek", "laporan", "masalah", "dicek"):
        return teks_perlu_dicek(conn, stasiun, sekarang, a)
    if kecil in ("3", "pt"):
        return teks_daftar_pt(conn, stasiun, sekarang, a)
    if kecil in ("4", "area", "wilayah"):
        return teks_daftar_area(conn, stasiun, sekarang, a)
    if kecil in ("5", "zona", "tmat", "gambut"):
        return teks_zona(stasiun, sekarang, "", "", a, conn)
    if kecil in ("6", "cek", "alat", "cari"):
        return teks_cek_alat(conn, stasiun, "", sekarang, a)
    if kecil in ("7", "info", "arsip", "update"):
        return teks_info(conn, sekarang)
    if kecil in ("8", "rekap", "ketersediaan", "kelengkapan"):
        return teks_rekap(conn, stasiun, sekarang, "", "", a)
    if kecil in ("9", "hujan", "curah hujan", "rain"):
        return teks_hujan(conn, stasiun, sekarang, "", "", a)

    bagian = mentah.split(None, 1)
    kepala = bagian[0].lower()
    sisa = bagian[1].strip() if len(bagian) > 1 else ""

    if kepala == "pt" and sisa:
        return teks_laporan_pt(conn, stasiun, sisa, sekarang, a)
    if kepala in ("area", "wilayah") and sisa:
        return teks_laporan_area(conn, stasiun, sisa, sekarang, a)
    if kepala in ("zona", "gambut") and sisa:
        ar, pt_f, galat = _saring_pt_atau_area(stasiun, sisa, "zona")
        if galat:
            return galat
        return teks_zona(stasiun, sekarang, ar, pt_f, a, conn)
    if kepala in ("rekap", "ketersediaan", "kelengkapan") and sisa:
        ar, pt_f, galat = _saring_pt_atau_area(stasiun, sisa, "rekap")
        if galat:
            return galat
        return teks_rekap(conn, stasiun, sekarang, ar, pt_f, a)
    if kepala in ("hujan", "rain") and sisa:
        ar, pt_f, galat = _saring_pt_atau_area(stasiun, sisa, "hujan")
        if galat:
            return galat
        return teks_hujan(conn, stasiun, sekarang, ar, pt_f, a)
    if kepala in ("cek", "alat", "cari") and sisa:
        return teks_cek_alat(conn, stasiun, sisa, sekarang, a)

    pt_langsung = _cocok_pt(stasiun, mentah)
    if pt_langsung:
        return teks_laporan_pt(conn, stasiun, pt_langsung, sekarang, a)
    area_langsung = _cocok_area(stasiun, mentah)
    if area_langsung:
        return teks_laporan_area(conn, stasiun, area_langsung, sekarang, a)
    if _cari_alat(stasiun, mentah):
        return teks_cek_alat(conn, stasiun, mentah, sekarang, a)

    cuplikan = _bersihkan_cuplikan_wa(mentah)
    kandidat_cepat = sorted({s["pt"] for s in stasiun if s["pt"]}) + sorted(
        {s["region"] for s in stasiun if s["region"]}
    )
    saran = _saran_typo(mentah, kandidat_cepat, maks=1, cutoff=0.7)
    baris = [f'Pesan "{cuplikan}" belum dikenali.', ""]
    if saran:
        baris.append(f"Mungkin maksud Anda *{saran[0]}*?")
    baris.append(
        "Coba balas angka *1* sampai *9*, nama PT (misalnya *THIP*), area (*Kalbar* atau *Riau*), *rekap*, *hujan*, atau nama alat (*EBO 75*)."
    )
    baris.append(BALIK_MENU_WA)
    return "\n".join(baris)
