#!/usr/bin/env python3
"""Cetak teks WhatsApp untuk menu TMAT. Dipanggil plugin iot-netra.

Pakai:
  wa_menu.py [menu]
  wa_menu.py ringkasan
  wa_menu.py perlu-dicek
  wa_menu.py pt [nama PT...]
  wa_menu.py area [nama area...]
  wa_menu.py zona [PT|area]
  wa_menu.py cek [kata kunci...]
  wa_menu.py info
  wa_menu.py rekap [PT|area]
  wa_menu.py hujan [PT|area]
  wa_menu.py jawab [pesan pengguna...]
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
    _saring_pt_atau_area,
    jawab_menu_wa,
    muat_aturan,
    muat_env,
    muat_stasiun,
    open_db,
    teks_cek_alat,
    teks_daftar_area,
    teks_daftar_pt,
    teks_hujan,
    teks_info,
    teks_laporan_area,
    teks_laporan_pt,
    teks_menu,
    teks_perlu_dicek,
    teks_rekap,
    teks_ringkasan,
    teks_zona,
)

SUBPERINTAH = (
    "menu",
    "ringkasan",
    "perlu-dicek",
    "pt",
    "area",
    "zona",
    "cek",
    "info",
    "rekap",
    "hujan",
    "jawab",
)


def main() -> int:
    muat_env()
    aturan = muat_aturan()
    arg = sys.argv[1:]
    if not arg or arg[0] == "menu":
        print(teks_menu())
        return 0
    pilihan = arg[0]
    sisa = " ".join(arg[1:]).strip()
    if pilihan not in SUBPERINTAH:
        print("Pilihan tidak dikenal: " + pilihan, file=sys.stderr)
        return 2
    db = Path(os.getenv("TMAT_DB", ROOT / "data" / "tmat.db"))
    if not db.exists():
        print("Arsip TMAT belum tersedia.", file=sys.stderr)
        return 2
    sekarang = datetime.now(timezone.utc)
    conn = open_db(db)
    try:
        if pilihan == "info":
            print(teks_info(conn, sekarang))
            return 0
        stasiun = muat_stasiun(conn)
        if pilihan == "ringkasan":
            print(teks_ringkasan(conn, stasiun, sekarang, aturan))
        elif pilihan == "perlu-dicek":
            print(teks_perlu_dicek(conn, stasiun, sekarang, aturan))
        elif pilihan == "pt":
            if sisa:
                print(teks_laporan_pt(conn, stasiun, sisa, sekarang, aturan))
            else:
                print(teks_daftar_pt(conn, stasiun, sekarang, aturan))
        elif pilihan == "area":
            if sisa:
                print(teks_laporan_area(conn, stasiun, sisa, sekarang, aturan))
            else:
                print(teks_daftar_area(conn, stasiun, sekarang, aturan))
        elif pilihan == "zona":
            if not sisa:
                print(teks_zona(stasiun, sekarang, "", "", aturan, conn))
            else:
                ar, pt_f, galat = _saring_pt_atau_area(stasiun, sisa, "zona")
                print(
                    galat
                    if galat
                    else teks_zona(stasiun, sekarang, ar, pt_f, aturan, conn)
                )
        elif pilihan == "rekap":
            if not sisa:
                print(teks_rekap(conn, stasiun, sekarang, "", "", aturan))
            else:
                ar, pt_f, galat = _saring_pt_atau_area(stasiun, sisa, "rekap")
                print(
                    galat
                    if galat
                    else teks_rekap(conn, stasiun, sekarang, ar, pt_f, aturan)
                )
        elif pilihan == "hujan":
            if not sisa:
                print(teks_hujan(conn, stasiun, sekarang, "", "", aturan))
            else:
                ar, pt_f, galat = _saring_pt_atau_area(stasiun, sisa, "hujan")
                print(
                    galat
                    if galat
                    else teks_hujan(conn, stasiun, sekarang, ar, pt_f, aturan)
                )
        elif pilihan == "cek":
            print(teks_cek_alat(conn, stasiun, sisa, sekarang, aturan))
        elif pilihan == "jawab":
            print(jawab_menu_wa(conn, stasiun, sisa, sekarang, aturan))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
