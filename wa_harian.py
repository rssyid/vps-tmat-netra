#!/usr/bin/env python3
"""Cetak teks WhatsApp TMAT ke stdout. Dipakai cron dan plugin iot-netra.

Tanpa argumen: satu pesan gabungan semua PT (untuk menu).
"daftar": satu baris per PT yang perlu dicek, satu bubble per PT.
"<PT>": satu pesan gabungan (1 bubble) untuk PT tersebut.
"<kategori> <PT>": teks pesan kategori itu untuk PT tersebut (kompatibel mundur).

Keluar dengan kode 1 kalau tidak ada yang perlu dicek, supaya cron tidak mengirim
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
    daftar_perlu_dicek,
    muat_aturan,
    muat_env,
    muat_stasiun,
    open_db,
    status_kesegaran_arsip,
    teks_whatsapp,
)

KATEGORI = KATEGORI_WA


def main() -> int:
    muat_env()
    aturan = muat_aturan()
    db = Path(os.getenv("TMAT_DB", ROOT / "data" / "tmat.db"))
    if not db.exists():
        print("Arsip belum ada di " + str(db), file=sys.stderr)
        return 2
    conn = open_db(db)
    try:
        sekarang = datetime.now(timezone.utc)
        arg = sys.argv[1:]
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
        daftar = daftar_perlu_dicek(conn, stasiun, sekarang, "", "", aturan)
        per_pt: dict[str, list[dict]] = {}
        for d in daftar:
            per_pt.setdefault(d["s"]["pt"], []).append(d)
        total_pt = {pt: sum(1 for s in stasiun if s["pt"] == pt) for pt in per_pt}

        def teks(pt: str, kategori: str) -> str:
            return teks_whatsapp(
                per_pt.get(pt, []),
                total_pt.get(pt, 0),
                "",
                pt,
                sekarang,
                kategori,
                aturan,
            )

        if not arg:
            gabungan = teks_whatsapp(
                daftar, len(stasiun), "", "", sekarang, "semua", aturan
            )
            if not gabungan:
                return 1
            print(gabungan)
            return 0
        if arg == ["daftar"]:
            baris = [pt for pt in sorted(per_pt) if teks(pt, "semua")]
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
