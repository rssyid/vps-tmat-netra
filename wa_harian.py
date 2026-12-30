#!/usr/bin/env python3
"""Cetak teks WhatsApp TMAT ke stdout. Dipakai cron dan plugin iot-netra.

Tanpa argumen: satu pesan gabungan semua PT (untuk menu).
"daftar": satu baris per PT yang perlu dicek atau punya alat baru kembali normal.
"<PT>": satu pesan gabungan (1 bubble) untuk PT tersebut.
"<kategori> <PT>": teks pesan kategori itu untuk PT tersebut (kompatibel mundur).
"catat-terkirim <PT>": simpan snapshot masalah aktif PT ke tabel wa_state setelah kirim sukses.
"penerima <PT>": cetak daftar nomor aktif dari ~/.hermes/wa-routes.json (kode 4 bila file belum ada).
"daftar-pt": cetak seluruh nama PT unik dari tabel station.

Keluar dengan kode 1 kalau tidak ada yang perlu dikirim, supaya cron tidak mengirim
pesan kosong.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aturan import (  # noqa: E402
    KATEGORI_WA,
    baca_batas_basi,
    daftar_kembali_normal,
    daftar_perlu_dicek,
    muat_aturan,
    muat_env,
    muat_stasiun,
    muat_wa_state,
    open_db,
    open_db_rw,
    simpan_wa_state_pt,
    status_kesegaran_arsip,
    teks_whatsapp,
)
from src.wa_routes import muat_wa_routes, penerima_topik  # noqa: E402

KATEGORI = KATEGORI_WA


def main() -> int:
    muat_env()
    arg = sys.argv[1:]

    if arg and arg[0] == "penerima":
        if len(arg) != 2 or not arg[1].strip():
            print("Pemakaian: wa_harian.py penerima <PT>", file=sys.stderr)
            return 2
        try:
            routes = muat_wa_routes()
        except Exception as exc:
            print(f"Gagal membaca wa-routes.json: {exc}", file=sys.stderr)
            return 2
        if routes is None:
            # Kode 4 menandakan wa-routes.json belum ada -> fallback ke WHATSAPP_ALLOWED_USERS.
            return 4
        for rcpt in penerima_topik(routes, "tmat", "laporan_harian", arg[1].strip()):
            print(rcpt["phone"])
        return 0

    aturan = muat_aturan()
    db = Path(os.getenv("TMAT_DB", ROOT / "data" / "tmat.db"))
    if not db.exists():
        print("Arsip belum ada di " + str(db), file=sys.stderr)
        return 2
    sekarang = datetime.now(timezone.utc)

    if arg and arg[0] == "catat-terkirim":
        if len(arg) != 2 or not arg[1].strip():
            print(
                "Pemakaian: wa_harian.py catat-terkirim <PT|--semua>",
                file=sys.stderr,
            )
            return 2
        target_pt = arg[1].strip()
        conn_rw = open_db_rw(db)
        try:
            stasiun = muat_stasiun(conn_rw)
            daftar = daftar_perlu_dicek(conn_rw, stasiun, sekarang, "", "", aturan)
            semua_pt = sorted(
                {s["pt"] for s in stasiun if s["pt"]}
                | {r["pt"] for r in muat_wa_state(conn_rw) if r["pt"]}
            )
            if target_pt == "--semua":
                total_tersimpan = 0
                for pt_item in semua_pt:
                    total_tersimpan += simpan_wa_state_pt(
                        conn_rw, stasiun, daftar, pt_item, sekarang
                    )
                print(
                    f"OK: wa_state diperbarui untuk {len(semua_pt)} PT ({total_tersimpan} masalah aktif)"
                )
                return 0
            if target_pt not in semua_pt:
                print(f"PT tidak ditemukan: {target_pt}", file=sys.stderr)
                return 2
            tersimpan = simpan_wa_state_pt(
                conn_rw, stasiun, daftar, target_pt, sekarang
            )
            print(f"OK: wa_state PT {target_pt} diperbarui ({tersimpan} masalah aktif)")
            return 0
        finally:
            conn_rw.close()

    conn = open_db(db)
    try:
        if arg == ["cek-segar"]:
            info = status_kesegaran_arsip(conn, sekarang, baca_batas_basi())
            if info["segar"]:
                print(
                    f"OK: pengarsipan terakhir {info['run_at']} "
                    f"(umur {info['run_age_hours']} jam)"
                )
                return 0
            print(info["alasan"], file=sys.stderr)
            return 3
        stasiun = muat_stasiun(conn)
        if arg == ["daftar-pt"]:
            for pt_nama in sorted({s["pt"] for s in stasiun if s["pt"]}):
                print(pt_nama)
            return 0
        daftar = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", aturan)
        pulih = daftar_kembali_normal(conn, stasiun, sekarang, "", "", aturan)
        per_pt: dict[str, list[dict]] = {}
        for d in daftar:
            per_pt.setdefault(d["s"]["pt"], []).append(d)
        pulih_per_pt: dict[str, list[dict]] = {}
        for d in pulih:
            pulih_per_pt.setdefault(d["s"]["pt"], []).append(d)
        semua_pt_relevan = set(per_pt) | set(pulih_per_pt)
        total_pt: dict[str, int] = {}
        for s in stasiun:
            pt_s = s["pt"]
            if pt_s:
                total_pt[pt_s] = total_pt.get(pt_s, 0) + 1

        def teks(pt: str, kategori: str) -> str:
            return teks_whatsapp(
                per_pt.get(pt, []),
                total_pt.get(pt, 0),
                "",
                pt,
                sekarang,
                kategori,
                aturan,
                pulih=pulih_per_pt.get(pt, []),
            )

        if not arg:
            gabungan = teks_whatsapp(
                daftar, len(stasiun), "", "", sekarang, "semua", aturan, pulih=pulih
            )
            if not gabungan:
                return 1
            print(gabungan)
            return 0
        if arg == ["daftar"]:
            baris = [pt for pt in sorted(semua_pt_relevan) if teks(pt, "semua")]
            if not baris:
                return 1
            print("\n".join(baris))
            return 0
        if len(arg) == 1:
            if arg[0] in ("semua", *KATEGORI):
                print(
                    f"Kategori '{arg[0]}' harus disertai nama PT.",
                    file=sys.stderr,
                )
                return 2
            isi = teks(arg[0], "semua")
            if not isi:
                return 1
            print(isi)
            return 0
        if len(arg) == 2 and arg[0] in ("semua", *KATEGORI):
            isi = teks(arg[1], arg[0])
            if not isi:
                return 1
            print(isi)
            return 0
        print("Pilihan tidak dikenal: " + " ".join(arg), file=sys.stderr)
        return 2
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
