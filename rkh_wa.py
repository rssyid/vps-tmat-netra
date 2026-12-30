#!/usr/bin/env python3
"""Perencana, pratinjau, dan state SQLite anti-duplikat notifikasi WA RKH WM.

Membaca Google Sheets (read-only via OAuth 2.0) dan ~/.hermes/wa-routes.json
tanpa mengubah Google Apps Script. Dipanggil oleh kirim_wa_rkh.sh dan
server-monitor (tombol Preview Dry-Run / Test Kirim Nyata).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aturan import muat_env  # noqa: E402
from src.rkh_aturan import (  # noqa: E402
    WIB,
    bangun_pengingat_personal,
    hitung_progres,
    teks_pengingat_rekap,
    teks_rekap_status,
)
from src.rkh_sheets import (  # noqa: E402
    TAB_RKH,
    ambil_tab_sheet,
    parse_rkh_sheets,
    pastikan_access_token,
)
from src.wa_routes import (  # noqa: E402
    konfigurasi_rkh_personal,
    muat_wa_routes,
    normalisasi_no_wa,
    penerima_topik,
    valid_no_wa_id,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rkh_wa_log (
    area TEXT NOT NULL,
    jenis TEXT NOT NULL,
    slot TEXT NOT NULL,
    target_key TEXT NOT NULL,
    iso_rkh TEXT NOT NULL,
    iso_real TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (area, jenis, slot, target_key)
);
"""


def _buka_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA_SQL)
    return conn


def _sudah_terkirim(
    conn: sqlite3.Connection,
    area: str,
    jenis: str,
    slot: str,
    target_key: str,
) -> bool:
    row = conn.execute(
        "SELECT 1 FROM rkh_wa_log WHERE area=? AND jenis=? AND slot=? AND target_key=?",
        (area, jenis, slot, target_key),
    ).fetchone()
    return row is not None


def _hash_teks(teks: str) -> str:
    return hashlib.sha256(teks.encode("utf-8")).hexdigest()[:16]


def _baca_env_rekap_fallback() -> list[dict]:
    """Fallback daftar nomor admin saat ~/.hermes/wa-routes.json belum ada."""
    raw = os.getenv("RKH_WA_REKAP", "").strip()
    if not raw:
        hermes_env = Path(os.getenv("HERMES_ENV", Path.home() / ".hermes" / ".env"))
        if hermes_env.exists():
            for line in hermes_env.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("WHATSAPP_ALLOWED_USERS="):
                    raw = line.split("=", 1)[1].strip().strip("\"'")
                    break
    hasil: list[dict] = []
    sudah: set[str] = set()
    for tok in re.split(r"[\s,;]+", raw):
        no = normalisasi_no_wa(tok)
        if valid_no_wa_id(no) and no not in sudah:
            sudah.add(no)
            hasil.append({"id": "", "name": no, "phone": no})
    return hasil


def _waktu_simulasi(tanggal: str, jam: str) -> datetime:
    sekarang = datetime.now(WIB)
    if tanggal:
        y, m, d = map(int, tanggal.split("-"))
        sekarang = sekarang.replace(year=y, month=m, day=d)
    if jam != "":
        sekarang = sekarang.replace(hour=int(jam), minute=0, second=0, microsecond=0)
    return sekarang


def _muat_semua_progres(
    area_filter: str,
    sekarang_wib: datetime,
    token_path: Path,
) -> list[dict]:
    raw_sheets = os.getenv("RKH_SHEETS", "").strip()
    if not raw_sheets:
        raise RuntimeError("RKH_SHEETS belum diisi di .env.")
    sheets = parse_rkh_sheets(raw_sheets)
    if not sheets:
        raise RuntimeError("Tidak ada Spreadsheet ID valid di RKH_SHEETS.")
    token = pastikan_access_token(token_path)
    filter_key = area_filter.strip().upper()
    hasil: list[dict] = []
    for area_label, sid in sheets:
        if filter_key and area_label and area_label.upper() != filter_key:
            continue
        tabs = ambil_tab_sheet(sid, token, TAB_RKH)
        progres = hitung_progres(tabs, sekarang_wib, area_fallback=area_label or "THIP")
        if area_label:
            progres["area"] = area_label
        if filter_key and progres["area"].upper() != filter_key:
            continue
        hasil.append(progres)
    return hasil


def susun_antrean(
    daftar_progres: list[dict],
    mode: str,
    slot_label: str,
    sekarang_wib: datetime,
    routes: dict | None,
    conn: sqlite3.Connection | None,
    *,
    paksa: bool = False,
    abaikan_libur: bool = False,
    test_nomor: str = "",
    test_topic: str = "",
) -> list[dict]:
    """Susun daftar pesan WA yang siap dikirim."""
    antrean: list[dict] = []
    test_no_norm = normalisasi_no_wa(test_nomor) if test_nomor else ""
    if test_nomor and not valid_no_wa_id(test_no_norm):
        raise ValueError(f"Nomor uji tidak valid (harus format Indonesia 628...): {test_nomor}")

    if test_no_norm:
        paksa = True
        abaikan_libur = True

    personal_cfg = konfigurasi_rkh_personal(routes)

    for progres in daftar_progres:
        area = str(progres["area"]).strip()
        if not abaikan_libur and not progres.get("hari_kerja", True):
            continue

        slot_key = f"{progres['hari']}:{slot_label}"
        iso_rkh = progres["iso_rkh"]
        iso_real = progres["iso_real"]

        def tambah_item(
            jenis: str,
            target_key: str,
            nomor: str,
            nama: str,
            teks: str,
            no_state: bool = False,
        ) -> None:
            if not teks or not valid_no_wa_id(nomor):
                return
            if (
                not paksa
                and not no_state
                and conn is not None
                and _sudah_terkirim(conn, area, jenis, slot_key, target_key)
            ):
                return
            antrean.append(
                {
                    "area": area,
                    "jenis": jenis,
                    "slot": slot_key,
                    "target_key": target_key,
                    "nomor": nomor,
                    "nama": nama,
                    "iso_rkh": iso_rkh,
                    "iso_real": iso_real,
                    "hash": _hash_teks(teks),
                    "no_state": bool(no_state),
                    "teks": teks,
                }
            )

        # Mode Test Kirim Nyata dari server-monitor (1 nomor saja, tanpa ubah state)
        if test_no_norm:
            topik = (test_topic or ("rekap_status" if mode == "rekap" else "pengingat_rekap")).strip().lower()
            if topik == "rekap_status":
                teks = f"[TEST] {teks_rekap_status(progres, sekarang_wib)}"
                tambah_item("rekap_status", f"test:{test_no_norm}", test_no_norm, "Test", teks, no_state=True)
            elif topik == "pengingat_personal":
                kirim_list, tanpa_wa = bangun_pengingat_personal(progres, personal_cfg["exclude"])
                if kirim_list:
                    contoh = kirim_list[0]
                    teks = (
                        f"[TEST — contoh untuk: {contoh['nama']} ({contoh['nomor']})]\n"
                        f"{contoh['teks']}"
                    )
                else:
                    note = ""
                    if tanpa_wa:
                        note = f"\nCatatan No. WA belum terisi: {', '.join(x['nama'] for x in tanpa_wa)}."
                    teks = f"[TEST] Pengingat Personal WM {area}: saat ini seluruh unit sudah mengirim RKH & Realisasi.{note}"
                tambah_item("pengingat_personal", f"test:{test_no_norm}", test_no_norm, "Test", teks, no_state=True)
            else:
                _, tanpa_wa = bangun_pengingat_personal(progres, personal_cfg["exclude"])
                isi = teks_pengingat_rekap(progres, tanpa_wa)
                if isi:
                    teks = f"[TEST] {isi}"
                else:
                    teks = f"[TEST] RKH WM {area}: saat ini seluruh unit sudah mengirim RKH & Realisasi."
                tambah_item("pengingat_rekap", f"test:{test_no_norm}", test_no_norm, "Test", teks, no_state=True)
            continue

        if mode == "rekap":
            penerima = (
                penerima_topik(routes, "rkh", "rekap_status", area)
                if routes is not None
                else _baca_env_rekap_fallback()
            )
            teks = teks_rekap_status(progres, sekarang_wib)
            for rcpt in penerima:
                tambah_item("rekap_status", rcpt["phone"], rcpt["phone"], rcpt["name"], teks)
            continue

        # mode == "pengingat"
        kirim_list, tanpa_wa = bangun_pengingat_personal(progres, personal_cfg["exclude"])
        p_areas = personal_cfg["areas"]
        area_diizinkan = (not p_areas) or (area.upper() in p_areas)
        if area_diizinkan and personal_cfg["mode"] == "live":
            for item in kirim_list:
                tambah_item(
                    "pengingat_personal",
                    item["target_key"],
                    item["nomor"],
                    item["nama"],
                    item["teks"],
                )
        elif area_diizinkan and personal_cfg["mode"] == "override" and personal_cfg["overridePhone"]:
            ov = personal_cfg["overridePhone"]
            for item in kirim_list:
                teks_ov = (
                    f"[MODE UJI — tujuan asli: {item['nama']} ({item['nomor']})]\n"
                    f"{item['teks']}"
                )
                tambah_item(
                    "pengingat_personal",
                    item["target_key"],
                    ov,
                    f"{item['nama']} (override)",
                    teks_ov,
                    no_state=True,
                )

        teks_rekap = teks_pengingat_rekap(progres, tanpa_wa)
        if teks_rekap:
            penerima_rekap = (
                penerima_topik(routes, "rkh", "pengingat_rekap", area)
                if routes is not None
                else _baca_env_rekap_fallback()
            )
            for rcpt in penerima_rekap:
                tambah_item("pengingat_rekap", rcpt["phone"], rcpt["phone"], rcpt["name"], teks_rekap)

    return antrean


def cmd_daftar_area() -> int:
    raw = os.getenv("RKH_SHEETS", "").strip()
    if not raw:
        return 0
    sudah: set[str] = set()
    for area, _ in parse_rkh_sheets(raw):
        if area and area not in sudah:
            sudah.add(area)
            print(area)
    return 0


def cmd_catat_terkirim(args: argparse.Namespace) -> int:
    db_path = Path(os.getenv("RKH_WA_DB") or (ROOT / "data" / "rkh_wa.db"))
    conn = _buka_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO rkh_wa_log (area, jenis, slot, target_key, iso_rkh, iso_real, payload_hash, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(area, jenis, slot, target_key) DO UPDATE SET
                iso_rkh=excluded.iso_rkh,
                iso_real=excluded.iso_real,
                payload_hash=excluded.payload_hash,
                sent_at=excluded.sent_at
            """,
            (
                args.area,
                args.jenis,
                args.slot,
                args.target_key,
                args.iso_rkh,
                args.iso_real,
                args.hash,
                datetime.now(WIB).isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    print(f"OK: log WA RKH disimpan ({args.area} / {args.jenis} / {args.slot})")
    return 0


def cmd_rencanakan(args: argparse.Namespace) -> int:
    sekarang = _waktu_simulasi(args.tanggal, args.jam)
    token_path = Path(os.getenv("RKH_OAUTH_TOKEN_FILE") or (ROOT / "data" / "google_oauth_token.json"))
    db_path = Path(os.getenv("RKH_WA_DB") or (ROOT / "data" / "rkh_wa.db"))
    routes = muat_wa_routes()
    daftar_progres = _muat_semua_progres(args.area, sekarang, token_path)
    test_nomor = args.test_nomor or os.getenv("RKH_WA_TEST_NOMOR", "").strip()
    test_topic = args.test_topic or os.getenv("RKH_WA_TEST_TOPIC", "").strip()

    conn = None
    if not test_nomor and not args.paksa:
        conn = _buka_db(db_path)
    try:
        antrean = susun_antrean(
            daftar_progres,
            args.mode,
            args.slot or ("1500" if args.mode == "pengingat" else "1715"),
            sekarang,
            routes,
            conn,
            paksa=args.paksa,
            abaikan_libur=args.abaikan_libur,
            test_nomor=test_nomor,
            test_topic=test_topic,
        )
    finally:
        if conn is not None:
            conn.close()

    if not antrean:
        return 1
    print(json.dumps(antrean, ensure_ascii=False))
    return 0


def cmd_pratinjau(args: argparse.Namespace) -> int:
    sekarang = _waktu_simulasi(args.tanggal, args.jam)
    token_path = Path(os.getenv("RKH_OAUTH_TOKEN_FILE") or (ROOT / "data" / "google_oauth_token.json"))
    routes = muat_wa_routes()
    personal_cfg = konfigurasi_rkh_personal(routes)
    daftar_progres = _muat_semua_progres(args.area, sekarang, token_path)

    print(f"Mode: {args.mode} | Waktu: {sekarang.strftime('%d/%m/%Y %H.%M WIB')}")
    print(
        f"RKH Personal: mode={personal_cfg['mode']}"
        + (f", override={personal_cfg['overridePhone']}" if personal_cfg["overridePhone"] else "")
        + (f", areas={','.join(personal_cfg['areas'])}" if personal_cfg["areas"] else ", areas=SEMUA")
        + (f", exclude={','.join(personal_cfg['exclude'])}" if personal_cfg["exclude"] else "")
    )
    print(f"Sumber penerima: {'wa-routes.json' if routes is not None else '.env fallback'}")

    for progres in daftar_progres:
        print(f"\n=== AREA {progres['area']} (hari kerja: {'Ya' if progres['hari_kerja'] else 'Tidak'}) ===")
        print(f"Target RKH: {progres['iso_rkh']} | Target Realisasi: {progres['iso_real']}")
        if not args.abaikan_libur and not progres["hari_kerja"]:
            print("(Dilewati karena hari Minggu / Hari Libur. Pakai --abaikan-libur untuk melihat pratinjau.)")
            continue
        if args.mode == "rekap":
            print(teks_rekap_status(progres, sekarang))
        else:
            kirim_list, tanpa_wa = bangun_pengingat_personal(progres, personal_cfg["exclude"])
            print(f"PIC belum kirim (punya No WA): {len(kirim_list)} | tanpa No WA: {len(tanpa_wa)}")
            for item in kirim_list:
                tujuan = (
                    f"{personal_cfg['overridePhone']} (override dari {item['nomor']})"
                    if personal_cfg["mode"] == "override" and personal_cfg["overridePhone"]
                    else item["nomor"]
                )
                print(f"\n--- Personal -> {item['nama']} [{tujuan}] ---")
                print(item["teks"])
            if tanpa_wa:
                print("\n--- PIC tanpa No. WA ---")
                for tw in tanpa_wa:
                    print(f"- {tw['nama']} ({tw['unit']}): {', '.join(tw['dokumen'])}")
            rekap = teks_pengingat_rekap(progres, tanpa_wa)
            print("\n--- Rekap Pengingat (Admin) ---")
            print(rekap if rekap else "(Semua unit sudah mengirim RKH & Realisasi.)")
    return 0


def main() -> int:
    muat_env()
    parser = argparse.ArgumentParser(description="Perencana dan state notifikasi WA RKH & Realisasi WM.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ren = sub.add_parser("rencanakan", help="Hasilkan JSON antrean kirim WA.")
    p_ren.add_argument("mode", choices=("pengingat", "rekap"))
    p_ren.add_argument("--slot", default="")
    p_ren.add_argument("--area", default="")
    p_ren.add_argument("--paksa", action="store_true")
    p_ren.add_argument("--abaikan-libur", action="store_true")
    p_ren.add_argument("--tanggal", default="")
    p_ren.add_argument("--jam", default="")
    p_ren.add_argument("--test-nomor", default="")
    p_ren.add_argument("--test-topic", default="")

    p_cat = sub.add_parser("catat-terkirim", help="Simpan status sukses kirim ke rkh_wa_log.")
    p_cat.add_argument("--area", required=True)
    p_cat.add_argument("--jenis", required=True)
    p_cat.add_argument("--slot", required=True)
    p_cat.add_argument("--target-key", required=True)
    p_cat.add_argument("--iso-rkh", required=True)
    p_cat.add_argument("--iso-real", required=True)
    p_cat.add_argument("--hash", required=True)

    p_prev = sub.add_parser("pratinjau", help="Tampilkan pratinjau pesan tanpa mengirim WA.")
    p_prev.add_argument("mode", choices=("pengingat", "rekap"))
    p_prev.add_argument("--area", default="")
    p_prev.add_argument("--tanggal", default="")
    p_prev.add_argument("--jam", default="")
    p_prev.add_argument("--abaikan-libur", action="store_true")

    sub.add_parser("daftar-area", help="Cetak daftar label area dari RKH_SHEETS.")

    args = parser.parse_args()
    try:
        if args.cmd == "daftar-area":
            return cmd_daftar_area()
        if args.cmd == "catat-terkirim":
            return cmd_catat_terkirim(args)
        if args.cmd == "rencanakan":
            return cmd_rencanakan(args)
        if args.cmd == "pratinjau":
            return cmd_pratinjau(args)
        return 2
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
