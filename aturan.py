#!/usr/bin/env python3
"""Satu sumber kebenaran untuk ambang status, daftar perlu dicek, dan format WhatsApp.

Dipakai bersama oleh dashboard web (serve.py), pengiriman cron (wa_harian.py),
dan menu bot WhatsApp (wa_menu.py).
"""

from __future__ import annotations

import math
import os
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


def num(value: float | None, decimals: int = 1) -> str:
    """Format angka dengan koma desimal, atau tanda pisah untuk None."""
    if value is None:
        return "–"
    return f"{value:.{decimals}f}".replace(".", ",")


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
    """Format dd/mm/yyyy HH:MM WIB, untuk teks WhatsApp."""
    dt = parse_hour(nilai) if isinstance(nilai, str) else nilai
    w = dt.astimezone(WIB)
    return f"{w:%d/%m/%Y %H:%M} WIB"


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
    conn.row_factory = sqlite3.Row
    return conn


def muat_stasiun(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Satu baris per alat, ditempel nilai dari jam kirim terakhirnya."""
    return conn.execute(
        """SELECT s.imei, s.name, s.region, s.pt, s.estate, s.block,
                  r.hour_iso AS terakhir, r.tmat_cm AS nilai_terakhir,
                  r.batt_soc, r.batt_v, r.batt_cur, r.batt_temp,
                  r.rtt_ms, r.uplink_mode
           FROM station s
           LEFT JOIN reading r ON r.imei = s.imei
             AND r.hour_iso = (SELECT MAX(hour_iso) FROM reading WHERE imei = s.imei)
           ORDER BY s.pt, s.estate, s.name"""
    ).fetchall()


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


def teks_whatsapp(
    daftar: list[dict[str, Any]],
    total: int,
    area: str,
    pt: str,
    sekarang: datetime,
    kategori: str = "semua",
    aturan: AturanAmbang | None = None,
) -> str:
    """Teks WhatsApp. kategori: semua (gabungan), tidak-upload, atau baterai.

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
    semua = [m for d in saring for m in d["masalah"]]
    tidak = sum(1 for m in semua if m[0].startswith(KATEGORI_TIDAK_UPLOAD))
    baterai = len(semua) - tidak
    judul_pt = f" — {pt}" if pt else ""
    if kategori == "semua":
        judul = "⚠️ *TMAT perlu dicek*"
    elif kategori == "tidak-upload":
        judul = f"📵 *TMAT tidak upload{judul_pt}*"
    else:
        judul = f"🔋 *TMAT baterai lemah{judul_pt}*"
    baris = [judul, waktu_ringkas(sekarang)]
    if kategori == "semua":
        saringan = ", ".join(
            x for x in (f"Area {area}" if area else "", f"PT {pt}" if pt else "") if x
        )
        if saringan:
            baris += [f"Filter: {saringan}", ""]
    di_pt = f" di {pt}" if pt else ""
    if kategori == "tidak-upload":
        baris.append(f"{total} alat{di_pt}, {len(saring)} tidak mengirim.")
    elif kategori == "baterai":
        baris.append(
            f"{total} alat{di_pt}, {len(saring)} baterai di bawah "
            f"{num(a.baterai_lemah_maks, 0)}%."
        )
    else:
        baris.append(f"{total} alat{di_pt}, {len(saring)} perlu dicek.")
        rincian = ", ".join(
            x
            for x in (
                f"tidak upload {tidak}" if tidak else "",
                f"baterai {baterai}" if baterai else "",
            )
            if x
        )
        baris.append(f"Rincian: {rincian}.")
    baris += ["", "*Detail*"]
    for i, d in enumerate(saring, 1):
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
        baris.append(f"Lokasi: {lokasi}")
        for teks, _kelas, _waktu, sejak, sejak_iso in d["masalah"]:
            if not sejak:
                baris.append(f"- {teks}")
                continue
            kapan = waktu_ringkas(sejak_iso) if sejak_iso else sejak
            lama = ""
            if sejak_iso and not teks.startswith(("Tidak kirim", "Terlambat", "Tidak ada")):
                jam = (sekarang - parse_hour(sejak_iso)).total_seconds() / 3600
                if jam >= 1:
                    lama = f" ({durasi(jam)})"
            baris.append(f"- {teks}, sejak {kapan}{lama}")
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
    """Bangun paket teks WhatsApp gabungan dan per-PT untuk web dan CLI."""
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
    for d in daftar_terfilter:
        per_pt_daftar.setdefault(d["s"]["pt"], []).append(d)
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
                "semua": semua_pt,
                "tidak_upload": tidak_upload_pt,
                "baterai": baterai_pt,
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
    }


def teks_ringkasan(
    conn: sqlite3.Connection,
    stasiun: list[sqlite3.Row],
    sekarang: datetime,
    aturan: AturanAmbang | None = None,
) -> str:
    """Ringkasan singkat status seluruh alat untuk menu bot WhatsApp."""
    a = aturan if aturan is not None else muat_aturan()
    hitung: dict[str, int] = {}
    for s in stasiun:
        status = status_pengiriman(s["terakhir"], sekarang, a)[0]
        hitung[status] = hitung.get(status, 0) + 1
    perlu = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", a)
    baris = [
        "*Ringkasan TMAT*",
        waktu_ringkas(sekarang),
        "",
        f"{len(stasiun)} alat terdaftar.",
        f"Aktif: {hitung.get('Aktif', 0)}",
        f"Terlambat: {hitung.get('Terlambat', 0)}",
        f"Tidak kirim: {hitung.get('Tidak kirim', 0)}",
        f"Tidak ada data: {hitung.get('Tidak ada data', 0)}",
        "",
        f"Perlu dicek: {len(perlu)} alat.",
    ]
    for area in sorted({s["region"] for s in stasiun if s["region"]}):
        jumlah = sum(1 for s in stasiun if s["region"] == area)
        kena = sum(1 for d in perlu if d["s"]["region"] == area)
        baris.append(f"- {area}: {jumlah} alat, {kena} perlu dicek")
    return "\n".join(baris)


def teks_info(conn: sqlite3.Connection) -> str:
    """Info jam data dan proses pengarsipan terakhir."""
    jam = conn.execute("SELECT MAX(hour_iso) AS h FROM reading").fetchone()["h"]
    run = conn.execute(
        "SELECT run_at, status, reading_count FROM run ORDER BY run_at DESC LIMIT 1"
    ).fetchone()
    baris = ["*Info data TMAT*"]
    if jam:
        baris.append(f"Data terakhir: {waktu_ringkas(jam)}")
    else:
        baris.append("Belum ada data di arsip.")
    if run:
        baris.append(
            f"Arsip terakhir: {waktu_ringkas(run['run_at'])}, "
            f"{run['status']}, {run['reading_count']} baris"
        )
    return "\n".join(baris)
