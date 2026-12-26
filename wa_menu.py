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
    BALIK_MENU_WA,
    _cocok_area,
    _cocok_pt,
    jawab_menu_wa,
    muat_aturan,
    muat_env,
    muat_stasiun,
    open_db,
    teks_cek_alat,
    teks_daftar_area,
    teks_daftar_pt,
    teks_info,
    teks_laporan_area,
    teks_laporan_pt,
    teks_menu,
    teks_perlu_dicek,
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
        print("Arsip belum ada di " + str(db), file=sys.stderr)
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
                print(teks_zona(stasiun, sekarang, "", "", aturan))
            else:
                pt_cocok = _cocok_pt(stasiun, sisa)
                if pt_cocok:
                    print(teks_zona(stasiun, sekarang, "", pt_cocok, aturan))
                else:
                    area_cocok = _cocok_area(stasiun, sisa)
                    if area_cocok:
                        print(teks_zona(stasiun, sekarang, area_cocok, "", aturan))
                    else:
                        print(
                            "\n".join(
                                [
                                    f'Filter zona "{sisa}" belum ditemukan.',
                                    "",
                                    "Ketik *zona* untuk semua PT, atau sertakan nama PT atau area (misalnya *zona THIP* atau *zona Riau*).",
                                    BALIK_MENU_WA,
                                ]
                            )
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
