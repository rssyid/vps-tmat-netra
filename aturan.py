#!/usr/bin/env python3
"""Satu sumber kebenaran untuk ambang status, daftar perlu dicek, dan format WhatsApp.

Dipakai bersama oleh dashboard web (serve.py), pengiriman cron (wa_harian.py),
dan menu bot WhatsApp (wa_menu.py).
"""

from __future__ import annotations

import math
import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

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


def sejak_masalah(
    conn: sqlite3.Connection,
    imei: str,
    syarat_ok: str,
    syarat_masalah: str,
    params_ok: Sequence[Any] = (),
    params_masalah: Sequence[Any] = (),
) -> str | None:
    """Jam pertama masalah beruntun yang sedang terjadi sekarang."""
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


def open_db(path: Path) -> sqlite3.Connection:
    """Buka database arsip SQLite dalam mode baca-saja."""
    uri = f"{Path(path).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.execute("PRAGMA busy_timeout=10000")
    conn.row_factory = sqlite3.Row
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


def _masuk_kategori(teks: str, kategori: str) -> bool:
    if kategori == "tidak-upload":
        return teks.startswith(KATEGORI_TIDAK_UPLOAD)
    if kategori == "baterai":
        return teks.startswith("Baterai lemah")
    return teks.startswith(KATEGORI_TIDAK_UPLOAD) or teks.startswith("Baterai lemah")


def _nama_pt(pt: str) -> str:
    bersih = (pt or "").strip()
    if not bersih:
        return ""
    if bersih.upper().startswith("PT "):
        return bersih
    return f"PT {bersih}"


def teks_whatsapp(
    daftar: list[dict[str, Any]],
    total: int,
    area: str,
    pt: str,
    sekarang: datetime,
    kategori: str = "semua",
    aturan: AturanAmbang | None = None,
) -> str:
    """Teks WhatsApp 1 bubble per PT. kategori: semua, tidak-upload, atau baterai.

    Sinyal lemah dan baterai waspada tidak pernah masuk pesan; keduanya hanya di dashboard.
    """
    a = aturan if aturan is not None else muat_aturan()
    saring: list[dict[str, Any]] = []
    for d in daftar:
        masalah = [m for m in d["masalah"] if _masuk_kategori(m[0], kategori)]
        if masalah:
            saring.append({"s": d["s"], "masalah": masalah})
    if not saring:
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

    nama_pt = _nama_pt(pt)
    tempat = f" di {nama_pt}" if nama_pt else ""
    batas_bat = num(a.baterai_lemah_maks, 0)

    if kategori == "semua":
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
            baris += [
                f"Dari {total} alat{tempat}, {len(saring)} alat perlu dicek:",
                f"• Tidak kirim data: {len(kelompok_tidak_kirim)} alat",
                f"• Baterai lemah ({batas_bat}% ke bawah): {len(kelompok_baterai)} alat",
            ]
        elif kelompok_tidak_kirim:
            baris.append(
                f"Dari {total} alat{tempat}, {len(kelompok_tidak_kirim)} alat tidak kirim data."
            )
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
        baris = [
            judul,
            label_waktu(sekarang),
            "",
            f"Dari {total} alat{tempat}, {len(kelompok_tidak_kirim)} alat tidak kirim data.",
        ]
    else:
        judul = (
            f"🔋 *TMAT baterai lemah — {nama_pt}*"
            if nama_pt
            else "🔋 *TMAT baterai lemah*"
        )
        baris = [
            judul,
            label_waktu(sekarang),
            "",
            f"Dari {total} alat{tempat}, {len(kelompok_baterai)} alat baterai lemah ({batas_bat}% ke bawah).",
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

    return "\n".join(baris).rstrip()


def daftar_paket_wa(
    stasiun: list[sqlite3.Row],
    daftar: list[dict[str, Any]],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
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
    total = len(stasiun_terfilter)
    per_pt_daftar: dict[str, list[dict[str, Any]]] = {}
    per_area_daftar: dict[str, list[dict[str, Any]]] = {}
    for d in daftar_terfilter:
        per_pt_daftar.setdefault(d["s"]["pt"], []).append(d)
        reg = d["s"]["region"] or ""
        if reg:
            per_area_daftar.setdefault(reg, []).append(d)
    per_pt: list[dict[str, Any]] = []
    for nama_pt in sorted(per_pt_daftar):
        total_pt = sum(1 for s in stasiun_terfilter if s["pt"] == nama_pt)
        item_pt = per_pt_daftar[nama_pt]
        semua_pt = teks_whatsapp(item_pt, total_pt, area, nama_pt, sekarang, "semua", a)
        tidak_upload_pt = teks_whatsapp(
            item_pt, total_pt, area, nama_pt, sekarang, "tidak-upload", a
        )
        baterai_pt = teks_whatsapp(
            item_pt, total_pt, area, nama_pt, sekarang, "baterai", a
        )
        if not (semua_pt or tidak_upload_pt or baterai_pt):
            continue
        per_pt.append(
            {
                "pt": nama_pt,
                "total": total_pt,
                "jumlah_perlu": len(item_pt),
                "semua": semua_pt,
                "tidak_upload": tidak_upload_pt,
                "baterai": baterai_pt,
            }
        )
    per_area: list[dict[str, Any]] = []
    for nama_area in sorted(per_area_daftar):
        total_area = sum(1 for s in stasiun_terfilter if s["region"] == nama_area)
        item_area = per_area_daftar[nama_area]
        semua_area = teks_whatsapp(
            item_area, total_area, nama_area, "", sekarang, "semua", a
        )
        tidak_upload_area = teks_whatsapp(
            item_area, total_area, nama_area, "", sekarang, "tidak-upload", a
        )
        baterai_area = teks_whatsapp(
            item_area, total_area, nama_area, "", sekarang, "baterai", a
        )
        if not (semua_area or tidak_upload_area or baterai_area):
            continue
        per_area.append(
            {
                "area": nama_area,
                "total": total_area,
                "jumlah_perlu": len(item_area),
                "semua": semua_area,
                "tidak_upload": tidak_upload_area,
                "baterai": baterai_area,
            }
        )
    return {
        "semua": teks_whatsapp(daftar_terfilter, total, area, pt, sekarang, "semua", a),
        "tidak_upload": teks_whatsapp(
            daftar_terfilter, total, area, pt, sekarang, "tidak-upload", a
        ),
        "baterai": teks_whatsapp(
            daftar_terfilter, total, area, pt, sekarang, "baterai", a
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


def _normal_kata(teks: str) -> str:
    """Normalisasi teks pencarian: huruf kecil, tanpa tanda baca berulang."""
    return re.sub(r"[^a-z0-9]+", " ", (teks or "").lower()).strip()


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
    """Cari alat berdasarkan IMEI atau kata kunci nama (abaikan huruf besar dan tanda hubung)."""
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
            "",
            "Tip: langsung ketik nama PT (misalnya *THIP* atau *GAN*), area (*Riau*), atau nama alat (*EBO 75*) tanpa perlu pilih angka dulu.",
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
        return "\n".join(baris)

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
                    baris.append(
                        f"  - {_nama_pt(nama_pt)}: {kena_pt} dari {total_pt} alat"
                    )
            else:
                baris.append(f"• *{area}*: {jumlah_area} alat, semua aman")
    return "\n".join(baris)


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
        return isi
    return _pesan_semua_aman("Laporan TMAT — semua PT", len(stasiun), "", sekarang)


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
    return "\n".join(baris)


def teks_laporan_pt(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    nama_pt: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Laporan TMAT khusus satu PT, atau daftar PT bila nama belum cocok."""
    a = aturan if aturan is not None else muat_aturan()
    pt = _cocok_pt(stasiun, nama_pt)
    if not pt:
        daftar_pt = ", ".join(
            f"*{p}*" for p in sorted({s["pt"] for s in stasiun if s["pt"]})
        )
        return "\n".join(
            [
                f"PT \"{nama_pt.strip()}\" belum ditemukan.",
                "",
                f"Pilihan yang tersedia: {daftar_pt}." if daftar_pt else "Belum ada PT terdaftar.",
                BALIK_MENU_WA,
            ]
        )
    perlu_pt = daftar_perlu_dicek(conn, stasiun, sekarang, "", pt, a)
    total_pt = sum(1 for s in stasiun if s["pt"] == pt)
    isi = teks_whatsapp(perlu_pt, total_pt, "", pt, sekarang, "semua", a)
    if isi:
        return isi
    label_pt = _nama_pt(pt)
    return _pesan_semua_aman(
        f"Laporan TMAT — {label_pt}", total_pt, f" di {label_pt}", sekarang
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
    return "\n".join(baris)


def teks_laporan_area(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    nama_area: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Laporan TMAT khusus satu area, atau daftar area bila belum cocok."""
    a = aturan if aturan is not None else muat_aturan()
    area = _cocok_area(stasiun, nama_area)
    if not area:
        pilihan = ", ".join(
            f"*{ar}*" for ar in sorted({s["region"] for s in stasiun if s["region"]})
        )
        return "\n".join(
            [
                f"Area \"{nama_area.strip()}\" belum ditemukan.",
                "",
                f"Pilihan yang tersedia: {pilihan}." if pilihan else "Belum ada area terdaftar.",
                BALIK_MENU_WA,
            ]
        )
    perlu_area = daftar_perlu_dicek(conn, stasiun, sekarang, area, "", a)
    total_area = sum(1 for s in stasiun if s["region"] == area)
    isi = teks_whatsapp(perlu_area, total_area, area, "", sekarang, "semua", a)
    if isi:
        return isi
    return _pesan_semua_aman(
        f"Laporan TMAT — Area {area}", total_area, f" di Area {area}", sekarang
    )


def teks_zona(
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    area: str = "",
    pt: str = "",
    aturan: AturanAmbang | None = None,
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
        return "\n".join(baris)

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

    return "\n".join(baris).rstrip()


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


def _kartu_detail_alat(
    conn: sqlite3.Connection,
    s: sqlite3.Row,
    sekarang: datetime,
    aturan: AturanAmbang,
) -> str:
    status, lama, _kelas = status_pengiriman(s["terakhir"], sekarang, aturan)
    masalah = masalah_alat(conn, s, sekarang, aturan)
    perhatian = indikator_perhatian(conn, s, aturan)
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
        baris.append(f"• TMAT: {num(s['nilai_terakhir'])} cm ({NAMA_ZONA[z]})")
    else:
        baris.append("• TMAT: belum ada angka")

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

    return "\n".join(baris)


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
                "Ketik sebagian nama alat atau nomor IMEI, misalnya *cek EBO 75* atau *EBO 75*.",
                BALIK_MENU_WA,
            ]
        )
    hasil = _cari_alat(stasiun, bersih)
    if not hasil:
        return "\n".join(
            [
                f"Alat \"{bersih}\" belum ditemukan.",
                "",
                "Coba potongan nama yang lebih pendek, misalnya *EBO 75* atau *TAY 28*.",
                BALIK_MENU_WA,
            ]
        )
    if len(hasil) == 1:
        return _kartu_detail_alat(conn, hasil[0], sekarang, a)

    if len(hasil) <= 3:
        blok: list[str] = [f"🔎 Ditemukan {len(hasil)} alat untuk \"{bersih}\":", ""]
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
            blok.append(f"{i}. *{s['name']}*")
            if lokasi:
                blok.append(f"   {lokasi}")
            blok.append(
                f"   {_label_ringkas_status_alat(masalah)} · {tmat_ket} · {bat_ket}"
            )
            blok.append(f"   Terakhir: {terakhir_ket}")
            if i < len(hasil):
                blok.append("")
        return "\n".join(blok)

    terurut = sorted(
        hasil,
        key=lambda s: (0 if masalah_alat(conn, s, sekarang, a) else 1, s["name"]),
    )
    tampil = terurut[:8]
    baris = [
        f"🔎 Ditemukan {len(hasil)} alat untuk \"{bersih}\". Menampilkan {len(tampil)} alat teratas:",
        "",
    ]
    for i, s in enumerate(tampil, 1):
        masalah = masalah_alat(conn, s, sekarang, a)
        tanda = "⚠️" if masalah else "✅"
        baris.append(f"{i}. {tanda} *{s['name']}* ({s['pt']} · {s['region']})")
    if len(hasil) > len(tampil):
        baris.append(f"…dan {len(hasil) - len(tampil)} alat lainnya.")
    baris += [
        "",
        "Ketik nama lebih spesifik untuk melihat detail lengkap, misalnya *cek "
        + tampil[0]["name"]
        + "*.",
        BALIK_MENU_WA,
    ]
    return "\n".join(baris)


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
    return "\n".join(baris)


def jawab_menu_wa(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    pesan: str,
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Router satu pintu untuk balasan menu bot WhatsApp (angka 1–7 dan kata kunci)."""
    a = aturan if aturan is not None else muat_aturan()
    mentah = (pesan or "").strip()
    while mentah.startswith(("/", "!")):
        mentah = mentah[1:].strip()
    if not mentah:
        return teks_menu()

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
    if kecil in ("1", "ringkasan", "rekap", "status"):
        return teks_ringkasan(conn, stasiun, sekarang, a)
    if kecil in ("2", "perlu-dicek", "perlu dicek", "laporan", "masalah", "dicek"):
        return teks_perlu_dicek(conn, stasiun, sekarang, a)
    if kecil in ("3", "pt"):
        return teks_daftar_pt(conn, stasiun, sekarang, a)
    if kecil in ("4", "area", "wilayah"):
        return teks_daftar_area(conn, stasiun, sekarang, a)
    if kecil in ("5", "zona", "tmat", "gambut"):
        return teks_zona(stasiun, sekarang, "", "", a)
    if kecil in ("6", "cek", "alat", "cari"):
        return teks_cek_alat(conn, stasiun, "", sekarang, a)
    if kecil in ("7", "info", "arsip", "update"):
        return teks_info(conn, sekarang)

    bagian = mentah.split(None, 1)
    kepala = bagian[0].lower()
    sisa = bagian[1].strip() if len(bagian) > 1 else ""

    if kepala == "pt" and sisa:
        return teks_laporan_pt(conn, stasiun, sisa, sekarang, a)
    if kepala in ("area", "wilayah") and sisa:
        return teks_laporan_area(conn, stasiun, sisa, sekarang, a)
    if kepala in ("zona", "gambut") and sisa:
        pt_cocok = _cocok_pt(stasiun, sisa)
        if pt_cocok:
            return teks_zona(stasiun, sekarang, "", pt_cocok, a)
        area_cocok = _cocok_area(stasiun, sisa)
        if area_cocok:
            return teks_zona(stasiun, sekarang, area_cocok, "", a)
        return "\n".join(
            [
                f"Filter zona \"{sisa}\" belum ditemukan.",
                "",
                "Ketik *zona* untuk semua PT, atau sertakan nama PT atau area (misalnya *zona THIP* atau *zona Riau*).",
                BALIK_MENU_WA,
            ]
        )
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

    return "\n".join(
        [
            f"Pesan \"{mentah}\" belum dikenali.",
            "",
            "Coba balas angka *1* sampai *7*, nama PT (misalnya *THIP*), area (*Kalbar* atau *Riau*), atau nama alat (*EBO 75*).",
            BALIK_MENU_WA,
        ]
    )
