from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from archive_hourly import SCHEMA  # noqa: E402
from aturan import (  # noqa: E402
    BALIK_MENU_WA,
    BULAN,
    BULAN_SINGKAT,
    KATEGORI_TIDAK_UPLOAD,
    KATEGORI_WA,
    MAKS_PANJANG_PESAN_WA,
    NAMA_ZONA,
    PEMISAH_WA,
    WIB,
    AturanAmbang,
    _nama_pt,
    daftar_kembali_normal,
    daftar_paket_wa,
    daftar_perlu_dicek,
    durasi,
    indikator_perhatian,
    jawab_menu_wa,
    kategori_masalah,
    label_jam,
    label_lengkap,
    label_singkat,
    label_tanggal,
    label_tanggal_iso,
    label_waktu,
    masalah_alat,
    muat_aturan,
    muat_satu_stasiun,
    muat_stasiun,
    muat_wa_state,
    num,
    open_db,
    open_db_rw,
    parse_hour,
    persen_bulat,
    sejak_masalah,
    simpan_wa_state_pt,
    status_baterai,
    status_pengiriman,
    status_sinyal,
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
    teks_whatsapp,
    teks_zona,
    waktu_ringkas,
    wib,
    zona,
)

CONTOH_DB = PROJECT_ROOT / "contoh" / "tmat.db"


def _buat_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _tambah_stasiun(
    conn: sqlite3.Connection,
    imei: str,
    name: str,
    region: str = "Kalbar",
    pt: str = "BAS",
    estate: str = "SRG",
    block: str = "01",
) -> None:
    conn.execute(
        """INSERT INTO station (imei, name, region, pt, estate, block, seen_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (imei, name, region, pt, estate, block, "2026-12-26T00:00:00Z"),
    )


def _tambah_bacaan(
    conn: sqlite3.Connection,
    imei: str,
    hour_iso: str,
    tmat_cm: float | None = -25.0,
    batt_soc: float | None = 80.0,
    rtt_ms: float | None = 60.0,
    uplink_mode: str = "lte",
    rain_mm: float | None = None,
) -> None:
    conn.execute(
        """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, batt_soc, rtt_ms, uplink_mode, collected_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            imei,
            hour_iso,
            tmat_cm,
            rain_mm,
            batt_soc,
            rtt_ms,
            uplink_mode,
            "2026-12-26T00:00:00Z",
        ),
    )


class AturanKonfigTest(unittest.TestCase):
    def test_konstanta_kontrak(self):
        self.assertEqual(len(BULAN), 13)
        self.assertEqual(len(BULAN_SINGKAT), 13)
        self.assertEqual(WIB.utcoffset(None).total_seconds(), 7 * 3600)
        self.assertEqual(KATEGORI_WA, ("tidak-upload", "baterai"))
        self.assertEqual(
            KATEGORI_TIDAK_UPLOAD, ("Tidak kirim", "Terlambat", "Tidak ada data")
        )
        self.assertEqual(
            set(NAMA_ZONA.keys()), {"dangkal", "ideal", "kering", "kosong"}
        )
        self.assertEqual(PEMISAH_WA, "──────────────────────")
        self.assertEqual(len(PEMISAH_WA), 22)
        self.assertTrue(all(ch == "\u2500" for ch in PEMISAH_WA))
        self.assertEqual(_nama_pt(""), "")
        self.assertEqual(_nama_pt("THIP"), "PT THIP")
        self.assertEqual(_nama_pt("PT THIP"), "PT THIP")
        self.assertEqual(_nama_pt("pt abc"), "pt abc")

    def test_default_dan_ke_dict(self):
        a = muat_aturan({})
        self.assertEqual(
            a.ke_dict(),
            {
                "aktif_maks_jam": 3.0,
                "terlambat_maks_jam": 24.0,
                "baterai_lemah_maks": 30.0,
                "baterai_waspada_maks": 50.0,
                "rtt_baik_maks": 150.0,
                "rtt_waspada_maks": 500.0,
                "tmat_kering_batas": -40.0,
                "tmat_dangkal_batas": -10.0,
            },
        )

    def test_override_dari_env(self):
        a = muat_aturan(
            {
                "ACTIVE_MAX_HOURS": "2",
                "LATE_MAX_HOURS": "12.5",
                "BATTERY_LOW_MAX": "25",
                "BATTERY_WARN_MAX": "45",
                "RTT_GOOD_MAX": "100",
                "RTT_WARN_MAX": "400",
                "TMAT_DRY_MAX": "-50",
                "TMAT_SHALLOW_MIN": "-5",
            }
        )
        self.assertEqual(a.aktif_maks_jam, 2.0)
        self.assertEqual(a.terlambat_maks_jam, 12.5)
        self.assertEqual(a.baterai_lemah_maks, 25.0)
        self.assertEqual(a.baterai_waspada_maks, 45.0)
        self.assertEqual(a.rtt_baik_maks, 100.0)
        self.assertEqual(a.rtt_waspada_maks, 400.0)
        self.assertEqual(a.tmat_kering_batas, -50.0)
        self.assertEqual(a.tmat_dangkal_batas, -5.0)

    def test_fallback_env_kosong_dan_tidak_valid(self):
        a = muat_aturan(
            {
                "ACTIVE_MAX_HOURS": "",
                "LATE_MAX_HOURS": "   ",
                "BATTERY_LOW_MAX": "abc",
                "BATTERY_WARN_MAX": "nan",
                "RTT_GOOD_MAX": "inf",
                "RTT_WARN_MAX": "-inf",
                "TMAT_DRY_MAX": "bukan-angka",
                "TMAT_SHALLOW_MIN": "12,5",
            }
        )
        self.assertEqual(a, AturanAmbang())


class FormatDanStatusTest(unittest.TestCase):
    def test_format_waktu_dan_angka(self):
        self.assertEqual(num(None), "–")
        self.assertEqual(num(-36.64, 1), "-36,6")
        self.assertEqual(num(30.0, 0), "30")
        iso = "2026-12-26T00:00:00Z"
        self.assertEqual(parse_hour(iso).tzinfo, timezone.utc)
        self.assertEqual(wib(iso).hour, 7)
        self.assertEqual(label_jam(iso), "07.00")
        self.assertEqual(label_tanggal(iso), "26 Desember")
        self.assertEqual(label_singkat(iso), "26 Des")
        self.assertEqual(label_lengkap(iso), "26 Desember 2026 pukul 07.00 WIB")
        self.assertEqual(
            label_waktu(parse_hour(iso)), "26 Desember 2026 pukul 07.00 WIB"
        )
        self.assertEqual(label_tanggal_iso("2026-12-10"), "10 Desember 2026")
        self.assertEqual(label_tanggal_iso("invalid"), "invalid")
        self.assertEqual(waktu_ringkas(iso), "26/12/26 07.00 WIB")
        self.assertEqual(waktu_ringkas("2026-03-07T00:00:00Z"), "07/03/26 07.00 WIB")
        self.assertEqual(durasi(0.5), "kurang dari 1 jam")
        self.assertEqual(durasi(5.9), "5 jam")
        self.assertEqual(durasi(49), "2 hari")

    def test_persen_bulat_selalu_100(self):
        self.assertEqual(persen_bulat([38, 5, 12, 2]), [67, 9, 21, 3])
        self.assertEqual(sum(persen_bulat([38, 5, 12, 2])), 100)
        self.assertEqual(persen_bulat([1, 1, 1]), [34, 33, 33])
        self.assertEqual(sum(persen_bulat([1, 1, 1])), 100)
        self.assertEqual(persen_bulat([54, 0, 3, 0]), [95, 0, 5, 0])
        self.assertEqual(persen_bulat([0, 0, 0, 0]), [0, 0, 0, 0])

    def test_status_dengan_ambang_kustom(self):
        a = AturanAmbang(
            aktif_maks_jam=2,
            terlambat_maks_jam=6,
            baterai_lemah_maks=25,
            baterai_waspada_maks=45,
            rtt_baik_maks=100,
            rtt_waspada_maks=400,
            tmat_kering_batas=-50,
            tmat_dangkal_batas=-5,
        )
        sekarang = parse_hour("2026-12-26T10:00:00Z")
        self.assertEqual(zona(None, a), "kosong")
        self.assertEqual(zona(-4.9, a), "dangkal")
        self.assertEqual(zona(-5.0, a), "ideal")
        self.assertEqual(zona(-50.0, a), "ideal")
        self.assertEqual(zona(-50.1, a), "kering")

        self.assertEqual(
            status_pengiriman(None, sekarang, a),
            ("Tidak ada data", "belum ada di arsip", "s-tidak"),
        )
        self.assertEqual(
            status_pengiriman("2026-12-26T08:00:00Z", sekarang, a)[2], "s-aktif"
        )
        self.assertEqual(
            status_pengiriman("2026-12-26T07:00:00Z", sekarang, a)[0], "Terlambat"
        )
        self.assertEqual(
            status_pengiriman("2026-12-26T03:00:00Z", sekarang, a)[0], "Tidak kirim"
        )

        self.assertEqual(status_baterai(None, a), ("–", ""))
        self.assertEqual(status_baterai(25, a), ("Lemah", "s-tidak"))
        self.assertEqual(status_baterai(26, a), ("Waspada", "s-lambat"))
        self.assertEqual(status_baterai(45, a), ("Waspada", "s-lambat"))
        self.assertEqual(status_baterai(46, a), ("Normal", "s-aktif"))

        self.assertEqual(status_sinyal(None, a), ("–", ""))
        self.assertEqual(status_sinyal(99, a), ("Baik", "s-aktif"))
        self.assertEqual(status_sinyal(100, a), ("Waspada", "s-lambat"))
        self.assertEqual(status_sinyal(400, a), ("Waspada", "s-lambat"))
        self.assertEqual(status_sinyal(401, a), ("Lemah", "s-tidak"))

    def test_kategori_masalah(self):
        self.assertEqual(kategori_masalah("Tidak kirim 2 hari"), "tidak-upload")
        self.assertEqual(kategori_masalah("Terlambat 5 jam"), "tidak-upload")
        self.assertEqual(kategori_masalah("Tidak ada data"), "tidak-upload")
        self.assertEqual(kategori_masalah("Baterai lemah 20%"), "baterai")


class PemisahanPerluDicekTest(unittest.TestCase):
    def setUp(self):
        self.conn = _buat_db()
        self.sekarang = parse_hour("2026-12-26T10:00:00Z")
        # 1. Aktif + baterai normal + sinyal baik => aman
        _tambah_stasiun(self.conn, "1", "AMAN", "Kalbar", "BAS")
        _tambah_bacaan(
            self.conn, "1", "2026-12-26T09:00:00Z", -25.0, batt_soc=80.0, rtt_ms=50.0
        )
        # 2. Aktif + baterai waspada (40%) + sinyal lemah (700ms) => indikator saja, BUKAN Perlu dicek
        _tambah_stasiun(self.conn, "2", "INDIKATOR", "Kalbar", "BAS")
        _tambah_bacaan(
            self.conn, "2", "2026-12-26T07:00:00Z", -25.0, batt_soc=55.0, rtt_ms=400.0
        )
        _tambah_bacaan(
            self.conn, "2", "2026-12-26T08:00:00Z", -25.0, batt_soc=44.0, rtt_ms=650.0
        )
        _tambah_bacaan(
            self.conn, "2", "2026-12-26T09:00:00Z", -25.0, batt_soc=40.0, rtt_ms=700.0
        )
        # 3. Aktif + baterai lemah (<=30%) => masuk Perlu dicek (kategori baterai)
        _tambah_stasiun(self.conn, "3", "BAT_LEMAH", "Riau", "THIP")
        _tambah_bacaan(
            self.conn, "3", "2026-12-26T05:00:00Z", -25.0, batt_soc=35.0, rtt_ms=60.0
        )
        _tambah_bacaan(
            self.conn, "3", "2026-12-26T06:00:00Z", -25.0, batt_soc=28.0, rtt_ms=60.0
        )
        _tambah_bacaan(
            self.conn, "3", "2026-12-26T09:00:00Z", -25.0, batt_soc=20.0, rtt_ms=60.0
        )
        # 4. Tidak kirim >24 jam => masuk Perlu dicek (kategori tidak-upload)
        _tambah_stasiun(self.conn, "4", "MATI", "Kalbar", "AAJ")
        _tambah_bacaan(
            self.conn, "4", "2026-12-24T08:00:00Z", -30.0, batt_soc=90.0, rtt_ms=80.0
        )
        # 5. Belum ada bacaan => Tidak ada data
        _tambah_stasiun(self.conn, "5", "KOSONG", "Riau", "THIP")

    def tearDown(self):
        self.conn.close()

    def test_sejak_masalah_parameterized(self):
        mulai_bat = sejak_masalah(
            self.conn, "3", "batt_soc > ?", "batt_soc <= ?", (30.0,), (30.0,)
        )
        self.assertEqual(mulai_bat, "2026-12-26T06:00:00Z")
        mulai_sinyal = sejak_masalah(
            self.conn, "2", "rtt_ms <= ?", "rtt_ms > ?", (500.0,), (500.0,)
        )
        self.assertEqual(mulai_sinyal, "2026-12-26T08:00:00Z")

    def test_baterai_waspada_dan_sinyal_lemah_tidak_masuk_perlu_dicek_maupun_wa(self):
        stasiun = muat_stasiun(self.conn)
        by_imei = {s["imei"]: s for s in stasiun}

        self.assertEqual(masalah_alat(self.conn, by_imei["1"], self.sekarang), [])
        self.assertEqual(indikator_perhatian(self.conn, by_imei["1"]), [])

        # Alat 2: hanya indikator, TIDAK di masalah_alat
        self.assertEqual(masalah_alat(self.conn, by_imei["2"], self.sekarang), [])
        ind = indikator_perhatian(self.conn, by_imei["2"])
        self.assertEqual(len(ind), 2)
        self.assertTrue(ind[0][0].startswith("Baterai waspada 40%"))
        self.assertEqual(ind[0][4], "2026-12-26T08:00:00Z")
        self.assertTrue(ind[1][0].startswith("Sinyal lemah 700 ms"))
        self.assertEqual(ind[1][4], "2026-12-26T08:00:00Z")

        # Daftar perlu dicek hanya berisi alat 3, 4, 5
        perlu = daftar_perlu_dicek(self.conn, stasiun, self.sekarang)
        self.assertEqual({d["s"]["imei"] for d in perlu}, {"3", "4", "5"})

        # Ringkasan konsisten dengan daftar_perlu_dicek
        ringkasan = teks_ringkasan(self.conn, stasiun, self.sekarang)
        self.assertIn("26 Desember 2026 pukul 17.00 WIB", ringkasan)
        self.assertIn("Dari 5 alat, 3 perlu dicek dan 2 aman:", ringkasan)
        self.assertIn("• Tidak kirim data: 2 alat", ringkasan)
        self.assertIn("• Baterai lemah (30% ke bawah): 1 alat", ringkasan)
        self.assertIn("• *Riau*: 2 alat, 2 perlu dicek", ringkasan)
        self.assertIn("  - PT THIP: 2 dari 2 alat", ringkasan)
        self.assertIn("• *Kalbar*: 3 alat, 1 perlu dicek", ringkasan)
        self.assertIn("  - PT AAJ: 1 dari 1 alat", ringkasan)
        self.assertNotIn("waspada", ringkasan.lower())
        self.assertNotIn("sinyal lemah", ringkasan.lower())

        # WA gabungan & per-PT
        paket = daftar_paket_wa(stasiun, perlu, self.sekarang)
        semua_wa = paket["semua"]
        self.assertIn("⚠️ *Laporan TMAT — semua PT*", semua_wa)
        self.assertIn("26 Desember 2026 pukul 17.00 WIB", semua_wa)
        self.assertIn("Dari 5 alat, 3 alat perlu dicek:", semua_wa)
        self.assertIn("• Tidak kirim data: 2 alat", semua_wa)
        self.assertIn("• Baterai lemah (30% ke bawah): 1 alat", semua_wa)
        self.assertNotIn("di bawah 30%", semua_wa)
        self.assertIn(PEMISAH_WA, semua_wa)
        idx_tidak = semua_wa.index("📵 *Tidak kirim data (2 alat)*")
        idx_bat = semua_wa.index("🔋 *Baterai lemah (1 alat)*")
        self.assertLess(idx_tidak, idx_bat)
        self.assertNotIn("INDIKATOR", semua_wa)
        self.assertNotIn("waspada", semua_wa.lower())
        self.assertNotIn("sinyal lemah", semua_wa.lower())
        self.assertEqual([p["pt"] for p in paket["per_pt"]], ["AAJ", "THIP"])
        self.assertEqual(
            {p["pt"]: p["jumlah_perlu"] for p in paket["per_pt"]},
            {"AAJ": 1, "THIP": 2},
        )

        # Cek onset baterai dan keterangan tidak kirim di WA (dd/mm/yy HH.MM WIB)
        self.assertIn(
            "Baterai 20%, lemah sejak 26/12/26 13.00 WIB (4 jam)",
            paket["baterai"],
        )
        self.assertIn("30% ke bawah", paket["baterai"])
        self.assertNotIn("di bawah 30%", paket["baterai"])
        self.assertIn("MATI", paket["tidak_upload"])
        self.assertIn(
            "Tidak kirim 2 hari (terakhir 24/12/26 15.00 WIB)",
            paket["tidak_upload"],
        )
        self.assertIn("KOSONG", paket["tidak_upload"])
        self.assertIn("Belum ada data di arsip", paket["tidak_upload"])

    def test_alat_dua_masalah_tampil_di_kedua_kelompok(self):
        conn = _buat_db()
        try:
            _tambah_stasiun(conn, "10", "GANDA", "Riau", "THIP")
            _tambah_bacaan(
                conn,
                "10",
                "2026-12-24T08:00:00Z",
                -25.0,
                batt_soc=15.0,
                rtt_ms=60.0,
            )
            stasiun = muat_stasiun(conn)
            perlu = daftar_perlu_dicek(conn, stasiun, self.sekarang)
            teks = teks_whatsapp(perlu, len(stasiun), "", "THIP", self.sekarang, "semua")
            self.assertIn("⚠️ *Laporan TMAT — PT THIP*", teks)
            self.assertIn("Dari 1 alat di PT THIP, 1 alat perlu dicek:", teks)
            self.assertIn("• Tidak kirim data: 1 alat", teks)
            self.assertIn("• Baterai lemah (30% ke bawah): 1 alat", teks)
            self.assertEqual(teks.count(PEMISAH_WA), 2)
            bagian_tidak, bagian_bat = teks.split("🔋 *Baterai lemah (1 alat)*")
            self.assertIn("1. *GANDA*", bagian_tidak)
            self.assertIn("1. *GANDA*", bagian_bat)
            self.assertIn("Tidak kirim 2 hari", bagian_tidak)
            self.assertIn("Baterai 15%, lemah sejak", bagian_bat)
        finally:
            conn.close()

    def test_satu_pt_satu_kategori_hanya_satu_kelompok(self):
        stasiun = muat_stasiun(self.conn)
        perlu_aaj = daftar_perlu_dicek(self.conn, stasiun, self.sekarang, pt="AAJ")
        teks_aaj = teks_whatsapp(perlu_aaj, 1, "", "AAJ", self.sekarang, "semua")
        self.assertIn("⚠️ *Laporan TMAT — PT AAJ*", teks_aaj)
        self.assertIn("Dari 1 alat di PT AAJ, 1 alat tidak kirim data.", teks_aaj)
        self.assertIn("📵 *Tidak kirim data (1 alat)*", teks_aaj)
        self.assertNotIn("Baterai lemah", teks_aaj)
        self.assertEqual(teks_aaj.count(PEMISAH_WA), 1)

        conn = _buat_db()
        try:
            _tambah_stasiun(conn, "20", "BAT_ONLY", "Riau", "PT CONTOH")
            _tambah_bacaan(
                conn,
                "20",
                "2026-12-26T09:00:00Z",
                -25.0,
                batt_soc=22.0,
                rtt_ms=60.0,
            )
            stasiun_b = muat_stasiun(conn)
            perlu_b = daftar_perlu_dicek(conn, stasiun_b, self.sekarang)
            teks_b = teks_whatsapp(
                perlu_b, 1, "", "PT CONTOH", self.sekarang, "semua"
            )
            self.assertIn("⚠️ *Laporan TMAT — PT CONTOH*", teks_b)
            self.assertNotIn("PT PT CONTOH", teks_b)
            self.assertIn(
                "Dari 1 alat di PT CONTOH, 1 alat baterai lemah (30% ke bawah).",
                teks_b,
            )
            self.assertIn("🔋 *Baterai lemah (1 alat)*", teks_b)
            self.assertNotIn("Tidak kirim data", teks_b)
            self.assertEqual(teks_b.count(PEMISAH_WA), 1)
        finally:
            conn.close()

    def test_ambang_baterai_kustom_di_wa(self):
        stasiun = muat_stasiun(self.conn)
        a = AturanAmbang(baterai_lemah_maks=45, baterai_waspada_maks=60)
        perlu = daftar_perlu_dicek(self.conn, stasiun, self.sekarang, aturan=a)
        self.assertIn("2", {d["s"]["imei"] for d in perlu})
        teks = teks_whatsapp(perlu, len(stasiun), "", "", self.sekarang, "baterai", a)
        self.assertIn("45% ke bawah", teks)
        self.assertNotIn("di bawah 45%", teks)
        self.assertIn("INDIKATOR", teks)
        self.assertIn("BAT_LEMAH", teks)

    def test_teks_whatsapp_saring_indikator_liar(self):
        stasiun = muat_stasiun(self.conn)
        palsu = [
            {
                "s": stasiun[0],
                "masalah": [
                    ("Baterai waspada 40%", "s-lambat", "", "", ""),
                    ("Sinyal lemah 700 ms", "s-tidak", "", "", ""),
                ],
            }
        ]
        self.assertEqual(
            teks_whatsapp(palsu, len(stasiun), "", "", self.sekarang, "semua"), ""
        )

    def test_teks_whatsapp_filter_dan_kosong(self):
        stasiun = muat_stasiun(self.conn)
        perlu = daftar_perlu_dicek(self.conn, stasiun, self.sekarang, area="Kalbar")
        teks = teks_whatsapp(perlu, 3, "Kalbar", "", self.sekarang, "semua")
        self.assertIn("Filter: Area Kalbar", teks)
        self.assertIn("Dari 3 alat, 1 alat tidak kirim data.", teks)
        self.assertNotIn("Location", teks)
        self.assertNotIn("Lokasi:", teks)
        teks_pt = teks_whatsapp(perlu, 1, "Kalbar", "AAJ", self.sekarang, "semua")
        self.assertIn("Filter: Area Kalbar, PT AAJ", teks_pt)

    def test_urutan_wa_kejadian_paling_lama_tiap_bagian(self):
        conn = _buat_db()
        try:
            sekarang = parse_hour("2026-12-26T10:00:00Z")

            # Sengaja beri nama terbalik secara alfabet agar urutan hanya ditentukan oleh waktu kejadian
            # 1. Belum ada data di arsip (harus paling atas di Tidak kirim data)
            _tambah_stasiun(conn, "101", "Z_KOSONG", "Riau", "THIP")
            _tambah_stasiun(conn, "102", "A_KOSONG", "Riau", "THIP")

            # 2. Tidak kirim 5 hari (paling lama berstempel waktu)
            _tambah_stasiun(conn, "103", "Y_MATI_5H", "Riau", "THIP")
            _tambah_bacaan(conn, "103", "2026-12-21T08:00:00Z", -25.0, batt_soc=85.0)

            # 3. Tidak kirim 2 hari
            _tambah_stasiun(conn, "104", "B_MATI_2H", "Riau", "THIP")
            _tambah_bacaan(conn, "104", "2026-12-24T08:00:00Z", -25.0, batt_soc=85.0)

            # 4. Terlambat 8 jam
            _tambah_stasiun(conn, "105", "X_TELAT_8J", "Riau", "THIP")
            _tambah_bacaan(conn, "105", "2026-12-26T02:00:00Z", -25.0, batt_soc=85.0)

            # 5. Ganda: baru terlambat 4 jam (paling bawah di Tidak kirim), tapi baterai lemah sejak 3 hari lalu (paling atas di Baterai lemah)
            _tambah_stasiun(conn, "106", "A_GANDA_TELAT4J_BAT3H", "Riau", "THIP")
            _tambah_bacaan(conn, "106", "2026-12-23T06:00:00Z", -25.0, batt_soc=25.0)
            _tambah_bacaan(conn, "106", "2026-12-26T06:00:00Z", -25.0, batt_soc=22.0)

            # 6. Baterai lemah sejak 6 jam lalu, SOC 28% vs 15% di jam onset sama (15% harus lebih dulu)
            _tambah_stasiun(conn, "107", "A_BAT_6J_28", "Riau", "THIP")
            _tambah_bacaan(conn, "107", "2026-12-26T03:00:00Z", -25.0, batt_soc=40.0)
            _tambah_bacaan(conn, "107", "2026-12-26T04:00:00Z", -25.0, batt_soc=29.0)
            _tambah_bacaan(conn, "107", "2026-12-26T09:00:00Z", -25.0, batt_soc=28.0)

            _tambah_stasiun(conn, "108", "Z_BAT_6J_15", "Riau", "THIP")
            _tambah_bacaan(conn, "108", "2026-12-26T03:00:00Z", -25.0, batt_soc=40.0)
            _tambah_bacaan(conn, "108", "2026-12-26T04:00:00Z", -25.0, batt_soc=20.0)
            _tambah_bacaan(conn, "108", "2026-12-26T09:00:00Z", -25.0, batt_soc=15.0)

            # 7. Baterai lemah terbaru (1 jam lalu)
            _tambah_stasiun(conn, "109", "A_BAT_1J", "Riau", "THIP")
            _tambah_bacaan(conn, "109", "2026-12-26T08:00:00Z", -25.0, batt_soc=50.0)
            _tambah_bacaan(conn, "109", "2026-12-26T09:00:00Z", -25.0, batt_soc=10.0)

            stasiun = muat_stasiun(conn)
            perlu = daftar_perlu_dicek(conn, stasiun, sekarang)
            semua = teks_whatsapp(perlu, len(stasiun), "", "THIP", sekarang, "semua")
            bagian_tidak, bagian_bat = semua.split("🔋 *Baterai lemah")

            urutan_tidak = [
                "1. *A_KOSONG*",
                "2. *Z_KOSONG*",
                "3. *Y_MATI_5H*",
                "4. *B_MATI_2H*",
                "5. *X_TELAT_8J*",
                "6. *A_GANDA_TELAT4J_BAT3H*",
            ]
            pos_tidak = [bagian_tidak.index(item) for item in urutan_tidak]
            self.assertEqual(pos_tidak, sorted(pos_tidak))

            urutan_bat = [
                "1. *A_GANDA_TELAT4J_BAT3H*",
                "2. *Z_BAT_6J_15*",
                "3. *A_BAT_6J_28*",
                "4. *A_BAT_1J*",
            ]
            pos_bat = [bagian_bat.index(item) for item in urutan_bat]
            self.assertEqual(pos_bat, sorted(pos_bat))

            # Konsisten di kategori terpisah dan daftar_paket_wa
            paket = daftar_paket_wa(stasiun, perlu, sekarang, "", "THIP")
            for item in urutan_tidak:
                self.assertIn(item, paket["tidak_upload"])
            self.assertEqual(
                [paket["tidak_upload"].index(item) for item in urutan_tidak],
                sorted(paket["tidak_upload"].index(item) for item in urutan_tidak),
            )
            for item in urutan_bat:
                self.assertIn(item, paket["baterai"])
            self.assertEqual(
                [paket["baterai"].index(item) for item in urutan_bat],
                sorted(paket["baterai"].index(item) for item in urutan_bat),
            )

            # Data sintetis baterai tanpa sejak_iso diletakkan di akhir bagian baterai
            tanpa_ts = [
                {
                    "s": {
                        "name": "AAA_TANPA_TS",
                        "pt": "THIP",
                        "region": "Riau",
                        "uplink_mode": "gsm",
                        "batt_soc": 5.0,
                    },
                    "masalah": [("Baterai lemah 5%", "s-tidak", "", "", "")],
                },
                {
                    "s": {
                        "name": "ZZZ_ADA_TS",
                        "pt": "THIP",
                        "region": "Riau",
                        "uplink_mode": "gsm",
                        "batt_soc": 28.0,
                    },
                    "masalah": [
                        (
                            "Baterai lemah 28%",
                            "s-tidak",
                            "",
                            "",
                            "2026-12-26T09:00:00Z",
                        )
                    ],
                },
            ]
            wa_bat = teks_whatsapp(tanpa_ts, 2, "", "THIP", sekarang, "baterai")
            self.assertLess(wa_bat.index("1. *ZZZ_ADA_TS*"), wa_bat.index("2. *AAA_TANPA_TS*"))
        finally:
            conn.close()

    def test_teks_info(self):
        self.conn.execute(
            "INSERT INTO run (run_at, window_from, window_to, status, reading_count) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "2026-12-26T09:10:00Z",
                "2026-12-26T08:00:00Z",
                "2026-12-26T09:00:00Z",
                "ok",
                6,
            ),
        )
        info = teks_info(self.conn, self.sekarang)
        self.assertIn("ℹ️ *Info data TMAT*", info)
        self.assertIn("26 Desember 2026 pukul 17.00 WIB", info)
        self.assertIn("• Data terbaru: 26/12/26 16.00 WIB", info)
        self.assertIn(
            "• Pembaruan arsip terakhir: 26/12/26 16.10 WIB (berhasil, 6 catatan)", info
        )
        self.assertIn("• Jumlah alat terdaftar: 5 alat di 3 PT", info)


class NullTmatDanMenuWhatsAppTest(unittest.TestCase):
    def setUp(self):
        self.conn = _buat_db()
        self.sekarang = parse_hour("2026-12-26T18:37:00Z")
        # 1. THIP MHO - 40-09: TMAT terakhir 11 hari lalu, telemetri terbaru dengan tmat_cm=None
        _tambah_stasiun(self.conn, "867573071858086", "THIP MHO - 40-09", "Riau", "THIP")
        _tambah_bacaan(
            self.conn, "867573071858086", "2026-12-15T03:00:00Z", -23.4, 100.0, 35.0, "starlink"
        )
        _tambah_bacaan(
            self.conn, "867573071858086", "2026-12-26T18:00:00Z", None, 67.0, 51.0, "starlink"
        )
        # 2. THIP CEN - 7-22: 1 jam lalu ada TMAT valid, jam terbaru tmat_cm=None => tetap Aktif
        _tambah_stasiun(self.conn, "867573071921256", "THIP CEN - 7-22", "Riau", "THIP")
        _tambah_bacaan(
            self.conn, "867573071921256", "2026-12-26T17:00:00Z", -34.5, 70.0, 64.0, "gsm"
        )
        _tambah_bacaan(
            self.conn, "867573071921256", "2026-12-26T18:00:00Z", None, 69.0, 575.0, "gsm"
        )
        # 3. Hanya telemetri tanpa pernah mengirim TMAT => Tidak ada data
        _tambah_stasiun(self.conn, "333", "THIP ONLY - TELE", "Riau", "THIP")
        _tambah_bacaan(
            self.conn, "333", "2026-12-26T18:00:00Z", None, 80.0, 40.0, "gsm"
        )
        # 4. Alat Kalbar aman & zona kering (-53,0 cm)
        _tambah_stasiun(self.conn, "444", "GAN1 - K01", "Kalbar", "GAN")
        _tambah_bacaan(
            self.conn, "444", "2026-12-26T18:00:00Z", -53.0, 88.0, 45.0, "starlink"
        )
        # 5. Alat Kalbar aman & zona sangat dangkal (12,5 cm) + baterai waspada (40%)
        _tambah_stasiun(self.conn, "555", "GAN1 - D02", "Kalbar", "GAN")
        _tambah_bacaan(
            self.conn, "555", "2026-12-26T16:00:00Z", 12.5, 60.0, 40.0, "gsm"
        )
        _tambah_bacaan(
            self.conn, "555", "2026-12-26T17:00:00Z", 12.5, 42.0, 40.0, "gsm"
        )
        _tambah_bacaan(
            self.conn, "555", "2026-12-26T18:00:00Z", 12.5, 40.0, 40.0, "gsm"
        )
        # 6-7. Tambahan alat THIP untuk uji pencarian >3 hasil
        for i in range(1, 5):
            _tambah_stasiun(self.conn, f"60{i}", f"THIP EBO - 75-0{i}", "Riau", "THIP")
            _tambah_bacaan(
                self.conn, f"60{i}", "2026-12-26T18:00:00Z", -20.0, 85.0, 50.0, "gsm"
            )

    def tearDown(self):
        self.conn.close()

    def test_tmat_null_telemetri_baru_terdeteksi_tidak_kirim(self):
        st = muat_stasiun(self.conn)
        by_id = {s["imei"]: s for s in st}

        # THIP MHO - 40-09 harus Tidak kirim 11 hari, bukan Aktif
        mho = by_id["867573071858086"]
        self.assertEqual(mho["terakhir"], "2026-12-15T03:00:00Z")
        self.assertEqual(mho["nilai_terakhir"], -23.4)
        self.assertEqual(mho["batt_soc"], 67.0)
        self.assertEqual(mho["rtt_ms"], 51.0)
        self.assertEqual(status_pengiriman(mho["terakhir"], self.sekarang)[0], "Tidak kirim")
        self.assertEqual(muat_satu_stasiun(self.conn, mho["imei"])["nilai_terakhir"], -23.4)

        # THIP CEN - 7-22 tetap Aktif dengan TMAT terakhir -34,5 cm
        cen = by_id["867573071921256"]
        self.assertEqual(cen["terakhir"], "2026-12-26T17:00:00Z")
        self.assertEqual(cen["nilai_terakhir"], -34.5)
        self.assertEqual(status_pengiriman(cen["terakhir"], self.sekarang)[0], "Aktif")
        self.assertEqual(masalah_alat(self.conn, cen, self.sekarang), [])

        # Alat yang hanya mengirim tmat_cm=None => Tidak ada data
        tele = by_id["333"]
        self.assertIsNone(tele["terakhir"])
        self.assertIsNone(tele["nilai_terakhir"])
        self.assertEqual(masalah_alat(self.conn, tele, self.sekarang)[0][0], "Tidak ada data")

        perlu = daftar_perlu_dicek(self.conn, st, self.sekarang)
        self.assertEqual({d["s"]["imei"] for d in perlu}, {"867573071858086", "333"})
        wa = teks_whatsapp(perlu, len(st), "", "THIP", self.sekarang, "semua")
        self.assertIn("THIP MHO - 40-09", wa)
        self.assertIn("Tidak kirim 11 hari (terakhir 15/12/26 10.00 WIB)", wa)
        self.assertIn("THIP ONLY - TELE", wa)
        self.assertIn("Belum ada data di arsip", wa)
        self.assertNotIn("THIP CEN - 7-22", wa)

    def test_menu_ringkasan_dan_perlu_dicek(self):
        st = muat_stasiun(self.conn)
        menu = teks_menu()
        self.assertIn("📋 *Menu TMAT*", menu)
        for item in ("1. *Ringkasan*", "2. *Perlu dicek*", "3. *Laporan PT*", "4. *Laporan area*", "5. *Zona TMAT*", "6. *Cek alat*", "7. *Info data*"):
            self.assertIn(item, menu)

        ringkasan = teks_ringkasan(self.conn, st, self.sekarang)
        self.assertIn("Dari 9 alat, 2 perlu dicek (tidak kirim data) dan 7 aman.", ringkasan)
        self.assertIn("• *Riau*: 7 alat, 2 perlu dicek", ringkasan)
        self.assertIn("  - PT THIP: 2 dari 7 alat", ringkasan)
        self.assertIn("• *Kalbar*: 2 alat, semua aman", ringkasan)
        self.assertNotIn(BALIK_MENU_WA, ringkasan)

        perlu_teks = teks_perlu_dicek(self.conn, st, self.sekarang)
        self.assertIn("THIP MHO - 40-09", perlu_teks)
        self.assertNotIn(BALIK_MENU_WA, perlu_teks)

        # Kondisi semua aman
        st_aman = [s for s in st if s["pt"] == "GAN"]
        aman_teks = teks_ringkasan(self.conn, st_aman, self.sekarang)
        self.assertIn("✅ *Ringkasan TMAT*", aman_teks)
        self.assertIn("Semua 2 alat aktif dan baterai normal. Tidak ada yang perlu dicek.", aman_teks)
        self.assertIn("Tidak ada yang perlu dicek.", teks_perlu_dicek(self.conn, st_aman, self.sekarang))

    def test_menu_pt_dan_area(self):
        st = muat_stasiun(self.conn)
        daftar_pt = teks_daftar_pt(self.conn, st, self.sekarang)
        self.assertIn("• *THIP* (Riau) — 2 dari 7 alat perlu dicek", daftar_pt)
        self.assertIn("• *GAN*", daftar_pt)
        self.assertIn(BALIK_MENU_WA, daftar_pt)

        self.assertIn("THIP MHO - 40-09", teks_laporan_pt(self.conn, st, "pt thip", self.sekarang))
        gan_teks = teks_laporan_pt(self.conn, st, "gan", self.sekarang)
        self.assertIn("✅ *Laporan TMAT — PT GAN*", gan_teks)
        self.assertIn("Semua 2 alat di PT GAN aktif dan baterai normal.", gan_teks)
        self.assertNotIn(BALIK_MENU_WA, gan_teks)
        tidak_ada_pt = teks_laporan_pt(self.conn, st, "XYZ", self.sekarang)
        self.assertIn('PT "XYZ" belum ditemukan.', tidak_ada_pt)
        self.assertIn(BALIK_MENU_WA, tidak_ada_pt)

        daftar_ar = teks_daftar_area(self.conn, st, self.sekarang)
        self.assertIn("• *Riau* — 7 alat, 2 perlu dicek", daftar_ar)
        self.assertIn("• *Kalbar* — 2 alat, semua aman", daftar_ar)
        self.assertIn(BALIK_MENU_WA, daftar_ar)

        kalbar = teks_laporan_area(self.conn, st, "Kalimantan Barat", self.sekarang)
        self.assertIn("✅ *Laporan TMAT — Area Kalbar*", kalbar)
        self.assertIn("THIP MHO - 40-09", teks_laporan_area(self.conn, st, "riau", self.sekarang))
        tidak_ada_ar = teks_laporan_area(self.conn, st, "Papua", self.sekarang)
        self.assertIn('Area "Papua" belum ditemukan.', tidak_ada_ar)
        self.assertIn(BALIK_MENU_WA, tidak_ada_ar)

    def test_menu_zona_dan_cek_alat(self):
        st = muat_stasiun(self.conn)
        z_all = teks_zona(st, self.sekarang)
        self.assertIn("💧 *Zona TMAT — semua PT*", z_all)
        self.assertIn("🏜️ *Kering (1 alat)*", z_all)
        self.assertIn("*GAN1 - K01* — -53,0 cm", z_all)
        self.assertIn("🌊 *Sangat dangkal (1 alat)*", z_all)
        self.assertIn("*GAN1 - D02* — 12,5 cm", z_all)
        self.assertNotIn(BALIK_MENU_WA, z_all)

        z_thip = teks_zona(st, self.sekarang, "", "THIP")
        self.assertIn("💧 *Zona TMAT — PT THIP*", z_thip)
        self.assertIn("Semua alat yang mengirim angka berada di zona Ideal.", z_thip)

        # 0 hasil
        c0 = teks_cek_alat(self.conn, st, "ZZZ999", self.sekarang)
        self.assertIn('Alat "ZZZ999" belum ditemukan.', c0)
        self.assertIn(BALIK_MENU_WA, c0)

        # 1 hasil lengkap (termasuk indikator waspada baterai & tanpa footer)
        c1 = teks_cek_alat(self.conn, st, "d02", self.sekarang)
        self.assertIn("📡 *GAN1 - D02*", c1)
        self.assertIn("Status: ✅ Aman", c1)
        self.assertIn("• Baterai: 40% — waspada sejak 27/12/26 00.00 WIB", c1)
        self.assertNotIn(BALIK_MENU_WA, c1)

        # 1 hasil untuk THIP MHO - 40-09
        cmho = teks_cek_alat(self.conn, st, "mho 40", self.sekarang)
        self.assertIn("Status: ⚠️ Perlu dicek (tidak kirim data)", cmho)
        self.assertIn("terakhir 15/12/26 10.00 WIB", cmho)
        self.assertIn("• TMAT: -23,4 cm (Ideal)", cmho)
        self.assertIn("• Baterai: 67% (Normal)", cmho)

        # 2–3 hasil => kartu ringkas semua
        c2 = teks_cek_alat(self.conn, st, "GAN1", self.sekarang)
        self.assertIn('Ditemukan 2 alat untuk "GAN1":', c2)
        self.assertIn("GAN1 - K01", c2)
        self.assertIn("GAN1 - D02", c2)
        self.assertNotIn(BALIK_MENU_WA, c2)

        # >3 hasil => daftar pilih maks 8 + footer
        c4 = teks_cek_alat(self.conn, st, "EBO", self.sekarang)
        self.assertIn('Ditemukan 4 alat untuk "EBO". Menampilkan 4 alat teratas:', c4)
        self.assertIn(BALIK_MENU_WA, c4)

        # Token angka pendek ('75') tidak boleh ikut mencocokkan awalan IMEI (867573...)
        c_no_imei = teks_cek_alat(self.conn, st, "mho 75", self.sekarang)
        self.assertIn('Alat "mho 75" belum ditemukan.', c_no_imei)

    def test_jawab_menu_wa_hybrid(self):
        st = muat_stasiun(self.conn)
        self.assertIn("📋 *Menu TMAT*", jawab_menu_wa(self.conn, st, "0", self.sekarang))
        self.assertIn("📋 *Menu TMAT*", jawab_menu_wa(self.conn, st, "/menu", self.sekarang))
        self.assertIn("📋 *Menu TMAT*", jawab_menu_wa(self.conn, st, "halo", self.sekarang))
        self.assertIn("📊 *Ringkasan TMAT*", jawab_menu_wa(self.conn, st, "1", self.sekarang))
        self.assertIn("THIP MHO - 40-09", jawab_menu_wa(self.conn, st, "2", self.sekarang))
        self.assertIn("🏢 *Pilih PT*", jawab_menu_wa(self.conn, st, "3", self.sekarang))
        self.assertIn("THIP MHO - 40-09", jawab_menu_wa(self.conn, st, "THIP", self.sekarang))
        self.assertIn("🗺️ *Pilih area*", jawab_menu_wa(self.conn, st, "4", self.sekarang))
        self.assertIn("Area Kalbar", jawab_menu_wa(self.conn, st, "kalimantan barat", self.sekarang))
        self.assertIn("💧 *Zona TMAT — semua PT*", jawab_menu_wa(self.conn, st, "5", self.sekarang))
        self.assertIn("💧 *Zona TMAT — PT THIP*", jawab_menu_wa(self.conn, st, "zona THIP", self.sekarang))
        self.assertIn("🔎 *Cek alat*", jawab_menu_wa(self.conn, st, "6", self.sekarang))
        self.assertIn("📡 *THIP MHO - 40-09*", jawab_menu_wa(self.conn, st, "mho 40", self.sekarang))
        self.assertIn("ℹ️ *Info data TMAT*", jawab_menu_wa(self.conn, st, "7", self.sekarang))
        self.assertIn("📈 *Rekap data 24 jam — semua PT*", jawab_menu_wa(self.conn, st, "8", self.sekarang))
        self.assertIn("📈 *Rekap data 24 jam — PT THIP*", jawab_menu_wa(self.conn, st, "rekap THIP", self.sekarang))
        self.assertIn("🌧️ *Hujan 24 jam — semua PT*", jawab_menu_wa(self.conn, st, "9", self.sekarang))
        self.assertIn("🌧️ *Hujan 24 jam — Area Kalbar*", jawab_menu_wa(self.conn, st, "hujan Kalbar", self.sekarang))
        fallback = jawab_menu_wa(self.conn, st, "asal ketik", self.sekarang)
        self.assertIn('Pesan "asal ketik" belum dikenali.', fallback)
        self.assertIn(BALIK_MENU_WA, fallback)

    def test_ux_pencarian_rapat_typo_bullet_dan_footer(self):
        st = muat_stasiun(self.conn)
        menu = teks_menu()
        self.assertIn("8. *Rekap data*", menu)
        self.assertIn("9. *Hujan 24 jam*", menu)

        # Pencarian rapat tanpa spasi/tanda hubung: EBO75 -> 4 alat THIP EBO - 75-0x
        c_rapat = teks_cek_alat(self.conn, st, "EBO75", self.sekarang)
        self.assertIn('Ditemukan 4 alat untuk "EBO75"', c_rapat)
        # Daftar pilih memakai bullet, bukan angka 1..8 agar tidak menipu balasan angka
        self.assertIn("• ✅ *THIP EBO - 75-01*", c_rapat)
        self.assertNotIn("1. ✅", c_rapat)

        # Pencarian rapat langsung 1 alat
        c_satu = jawab_menu_wa(self.conn, st, "GAN1D02", self.sekarang)
        self.assertIn("📡 *GAN1 - D02*", c_satu)

        # Saran typo untuk PT, area, filter zona, dan fallback
        self.assertIn("Mungkin maksud Anda *THIP*?", teks_laporan_pt(self.conn, st, "THPI", self.sekarang))
        self.assertIn("Mungkin maksud Anda *Kalbar*?", teks_laporan_area(self.conn, st, "Kalbarr", self.sekarang))
        self.assertIn("Mungkin maksud Anda *zona THIP*?", jawab_menu_wa(self.conn, st, "zona THPI", self.sekarang))
        self.assertIn("Mungkin maksud Anda *THIP*?", jawab_menu_wa(self.conn, st, "THPI", self.sekarang))

        # Footer langkah berikutnya pada ringkasan, zona, info
        self.assertIn("Lanjut:", teks_ringkasan(self.conn, st, self.sekarang))
        self.assertIn("Lanjut:", teks_zona(st, self.sekarang))
        self.assertIn("Lanjut:", teks_info(self.conn, self.sekarang))

    def test_keamanan_panjang_input_dan_sanitasi_echo(self):
        st = muat_stasiun(self.conn)
        panjang = "A" * (MAKS_PANJANG_PESAN_WA + 25)
        balasan_panjang = jawab_menu_wa(self.conn, st, panjang, self.sekarang)
        self.assertIn("Pesan terlalu panjang.", balasan_panjang)
        self.assertNotIn("AAAA", balasan_panjang)

        kotor = "*injeksi* _miring_ ~coret~ `kode` \"kutip\"\x07"
        balasan_kotor = jawab_menu_wa(self.conn, st, kotor, self.sekarang)
        self.assertIn('Pesan "injeksi miring coret kode kutip" belum dikenali.', balasan_kotor)
        self.assertNotIn("*injeksi*", balasan_kotor)
        self.assertNotIn("\x07", balasan_kotor)

    def test_banner_basi_tren_24jam_hujan_rekap_dan_tautan(self):
        # Tambah riwayat 24 jam untuk GAN1 - K01 (naik 4,5 cm, hujan 18,4 mm dalam 2 jam)
        _tambah_bacaan(
            self.conn, "444", "2026-12-26T06:00:00Z", -57.5, 90.0, 45.0, "starlink", rain_mm=10.2
        )
        _tambah_bacaan(
            self.conn, "444", "2026-12-26T12:00:00Z", -55.0, 89.0, 45.0, "starlink", rain_mm=8.2
        )
        # Update jam terakhir GAN1 - K01 dengan rain_mm=0
        self.conn.execute(
            "UPDATE reading SET rain_mm = 0.0 WHERE imei = '444' AND hour_iso = '2026-12-26T18:00:00Z'"
        )
        # Run basi (5 jam lalu)
        self.conn.execute(
            "INSERT INTO run (run_at, window_from, window_to, status, reading_count) VALUES (?, ?, ?, ?, ?)",
            ("2026-12-26T13:30:00Z", "2026-12-26T11:00:00Z", "2026-12-26T13:00:00Z", "ok", 5),
        )
        self.conn.commit()
        st = muat_stasiun(self.conn)

        old_url = os.environ.get("PUBLIC_BASE_URL")
        try:
            os.environ["PUBLIC_BASE_URL"] = "https://web-iot.duckdns.org/?foo=1#frag"
            detail = teks_cek_alat(self.conn, st, "GAN1 - K01", self.sekarang)
            self.assertIn("⚠️ *Data belum terbaru:*", detail)
            self.assertIn("• TMAT: -53,0 cm (Kering, naik 4,5 cm/24 jam)", detail)
            self.assertIn("• Hujan 24 jam: 18,4 mm (2 jam hujan)", detail)
            self.assertIn(
                "\n\n🔗 *Buka grafik:*\nhttps://web-iot.duckdns.org/stasiun/444",
                detail,
            )

            # Skema non-http dan URL tanpa host harus ditolak
            for buruk in ("javascript:alert(1)", "https://", "http:///path"):
                os.environ["PUBLIC_BASE_URL"] = buruk
                detail_bad = teks_cek_alat(self.conn, st, "GAN1 - K01", self.sekarang)
                self.assertNotIn("Buka grafik", detail_bad)
        finally:
            if old_url is None:
                os.environ.pop("PUBLIC_BASE_URL", None)
            else:
                os.environ["PUBLIC_BASE_URL"] = old_url

        # Banner basi tampil di ringkasan, zona, rekap, hujan, info
        self.assertIn("⚠️ *Data belum terbaru:*", teks_ringkasan(self.conn, st, self.sekarang))
        self.assertIn("⚠️ *Data belum terbaru:*", teks_zona(st, self.sekarang, conn=self.conn))
        self.assertIn("⚠️ *Data belum terbaru:*", teks_info(self.conn, self.sekarang))

        rekap_all = teks_rekap(self.conn, st, self.sekarang)
        self.assertIn("⚠️ *Data belum terbaru:*", rekap_all)
        self.assertIn("📈 *Rekap data 24 jam — semua PT*", rekap_all)
        self.assertIn("🏢 *Per PT (terendah dulu)*", rekap_all)
        self.assertIn("*THIP*", rekap_all)
        self.assertIn("*GAN*", rekap_all)

        rekap_thip = teks_rekap(self.conn, st, self.sekarang, pt="THIP")
        self.assertIn("📈 *Rekap data 24 jam — PT THIP*", rekap_thip)
        self.assertIn("*THIP MHO - 40-09* — 0,0% (0/24 jam)", rekap_thip)

        hujan_all = teks_hujan(self.conn, st, self.sekarang)
        self.assertIn("⚠️ *Data belum terbaru:*", hujan_all)
        self.assertIn("🌧️ *Hujan 24 jam — semua PT*", hujan_all)
        self.assertIn("18,4 mm", hujan_all)
        self.assertIn("*GAN1 - K01*", hujan_all)
        self.assertIn("naik 4,5 cm", hujan_all)

        hujan_thip = teks_hujan(self.conn, st, self.sekarang, pt="THIP")
        self.assertIn("Belum ada data curah hujan di arsip dalam 24 jam terakhir.", hujan_thip)

        # Jika run segar, banner basi tidak boleh muncul
        self.conn.execute("UPDATE run SET run_at = '2026-12-26T18:10:00Z'")
        self.conn.commit()
        self.assertNotIn("⚠️ *Data belum terbaru:*", teks_ringkasan(self.conn, st, self.sekarang))
        self.assertNotIn("⚠️ *Data belum terbaru:*", teks_rekap(self.conn, st, self.sekarang))
        self.assertNotIn("⚠️ *Data belum terbaru:*", teks_hujan(self.conn, st, self.sekarang))


class CliDanContohDbTest(unittest.TestCase):
    def test_cli_wa_harian_dan_wa_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "tmat.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(SCHEMA)
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:00:00Z")
            _tambah_stasiun(conn, "1", "AMAN", "Kalbar", "BAS")
            _tambah_bacaan(conn, "1", now_iso, -20.0, batt_soc=85.0, rtt_ms=40.0)
            conn.commit()
            conn.close()

            env = {**os.environ, "TMAT_DB": str(db_path)}
            # Tidak ada perlu dicek => exit 1
            r = subprocess.run(
                [sys.executable, "wa_harian.py"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout, "")

            r_daftar = subprocess.run(
                [sys.executable, "wa_harian.py", "daftar"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_daftar.returncode, 1)

            r_default_menu = subprocess.run(
                [sys.executable, "wa_menu.py"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_default_menu.returncode, 0)
            self.assertIn("📋 *Menu TMAT*", r_default_menu.stdout)

            r_menu = subprocess.run(
                [sys.executable, "wa_menu.py", "ringkasan"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu.returncode, 0)
            self.assertIn("Tidak ada yang perlu dicek.", r_menu.stdout)

            r_perlu = subprocess.run(
                [sys.executable, "wa_menu.py", "perlu-dicek"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_perlu.returncode, 0)
            self.assertIn("Tidak ada yang perlu dicek.", r_perlu.stdout)

            r_info = subprocess.run(
                [sys.executable, "wa_menu.py", "info"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_info.returncode, 0)
            self.assertIn("ℹ️ *Info data TMAT*", r_info.stdout)

            r_jawab = subprocess.run(
                [sys.executable, "wa_menu.py", "jawab", "asal", "ketik"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_jawab.returncode, 0)
            self.assertIn("belum dikenali", r_jawab.stdout)

            r_bad = subprocess.run(
                [sys.executable, "wa_harian.py", "argumen", "salah", "banget"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_bad.returncode, 2)

            r_bad_menu = subprocess.run(
                [sys.executable, "wa_menu.py", "salah"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_bad_menu.returncode, 2)

            # DB tidak ada => exit 2
            r_missing = subprocess.run(
                [sys.executable, "wa_harian.py"],
                cwd=PROJECT_ROOT,
                env={**os.environ, "TMAT_DB": str(Path(tmp) / "tidak-ada.db")},
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_missing.returncode, 2)

            # Tambah alat baterai lemah + indikator sinyal lemah, verifikasi daftar & kategori
            conn = sqlite3.connect(db_path)
            _tambah_stasiun(conn, "2", "LOWBAT", "Riau", "THIP")
            _tambah_bacaan(conn, "2", now_iso, -20.0, batt_soc=20.0, rtt_ms=40.0)
            _tambah_stasiun(conn, "3", "SINYAL", "Kalbar", "BAS")
            _tambah_bacaan(conn, "3", now_iso, -20.0, batt_soc=40.0, rtt_ms=900.0)
            conn.commit()
            conn.close()

            r_list_ok = subprocess.run(
                [sys.executable, "wa_harian.py", "daftar"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_list_ok.returncode, 0)
            self.assertEqual(r_list_ok.stdout.strip(), "THIP")

            r_pt_ok = subprocess.run(
                [sys.executable, "wa_harian.py", "THIP"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_pt_ok.returncode, 0)
            self.assertIn("⚠️ *Laporan TMAT — PT THIP*", r_pt_ok.stdout)
            self.assertIn("LOWBAT", r_pt_ok.stdout)
            self.assertNotIn("SINYAL", r_pt_ok.stdout)

            r_kat_ok = subprocess.run(
                [sys.executable, "wa_harian.py", "baterai", "THIP"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_kat_ok.returncode, 0)
            self.assertIn("LOWBAT", r_kat_ok.stdout)
            self.assertNotIn("SINYAL", r_kat_ok.stdout)

            r_menu_pt = subprocess.run(
                [sys.executable, "wa_menu.py", "pt", "THIP"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu_pt.returncode, 0)
            self.assertIn("LOWBAT", r_menu_pt.stdout)

            r_menu_area = subprocess.run(
                [sys.executable, "wa_menu.py", "area", "Kalbar"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu_area.returncode, 0)
            self.assertIn("Area Kalbar", r_menu_area.stdout)

            r_menu_zona = subprocess.run(
                [sys.executable, "wa_menu.py", "zona", "THIP"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu_zona.returncode, 0)
            self.assertIn("Zona TMAT — PT THIP", r_menu_zona.stdout)

            r_menu_cek = subprocess.run(
                [sys.executable, "wa_menu.py", "cek", "LOWBAT"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu_cek.returncode, 0)
            self.assertIn("📡 *LOWBAT*", r_menu_cek.stdout)

            r_menu_rekap = subprocess.run(
                [sys.executable, "wa_menu.py", "rekap", "THIP"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu_rekap.returncode, 0)
            self.assertIn("Rekap data 24 jam — PT THIP", r_menu_rekap.stdout)

            r_menu_hujan = subprocess.run(
                [sys.executable, "wa_menu.py", "hujan"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu_hujan.returncode, 0)
            self.assertIn("Hujan 24 jam — semua PT", r_menu_hujan.stdout)

            for kat_telanjang in ("semua", "baterai", "tidak-upload"):
                r_telanjang = subprocess.run(
                    [sys.executable, "wa_harian.py", kat_telanjang],
                    cwd=PROJECT_ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(r_telanjang.returncode, 2)

    @unittest.skipUnless(CONTOH_DB.exists(), "contoh/tmat.db tidak ada")
    def test_paritas_contoh_db(self):
        conn = open_db(CONTOH_DB)
        try:
            stasiun = muat_stasiun(conn)
            max_h = conn.execute("SELECT MAX(hour_iso) AS h FROM reading").fetchone()["h"]
            sekarang = parse_hour(max_h)
            perlu = daftar_perlu_dicek(conn, stasiun, sekarang)
            ringkasan = teks_ringkasan(conn, stasiun, sekarang)
            self.assertIn(f"{len(perlu)} perlu dicek", ringkasan)

            paket = daftar_paket_wa(stasiun, perlu, sekarang)
            for isi in (paket["semua"], paket["tidak_upload"], paket["baterai"]):
                self.assertNotIn("Baterai waspada", isi)
                self.assertNotIn("Sinyal lemah", isi)

            # Urutan pada contoh/tmat.db: Belum ada data di arsip dulu, lalu Terlambat;
            # di bagian baterai, THIP TAY - 28 (6 jam) sebelum THIP MER - 71-03 (1 jam).
            self.assertLess(
                paket["tidak_upload"].index("THIP EBO - 75-11"),
                paket["tidak_upload"].index("THIP BEL - 49-33"),
            )
            self.assertLess(
                paket["baterai"].index("THIP TAY - 28"),
                paket["baterai"].index("THIP MER - 71-03"),
            )

            for p in paket["per_pt"]:
                self.assertIn("jumlah_perlu", p)
                self.assertGreaterEqual(p["jumlah_perlu"], 1)
                self.assertTrue(p["semua"] or p["tidak_upload"] or p["baterai"])
                self.assertNotIn("Baterai waspada", p["semua"])
                self.assertNotIn("Sinyal lemah", p["semua"])

            # Pastikan tidak ada indikator perhatian yang bocor ke masalah_alat
            for s in stasiun:
                for m in masalah_alat(conn, s, sekarang):
                    self.assertFalse(m[0].startswith("Baterai waspada"))
                    self.assertFalse(m[0].startswith("Sinyal lemah"))
        finally:
            conn.close()

    def test_kesegaran_arsip_per_area_dan_zona_basi(self):
        from aturan import status_kesegaran_arsip

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "fresh.db"
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            conn.executescript(SCHEMA)
            try:
                sekarang = datetime.now(timezone.utc).replace(second=0, microsecond=0)
                baru_iso = (sekarang - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
                basi_iso = (sekarang - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
                stale_tmat_iso = (sekarang - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")

                # Empty run table -> not fresh
                kosong = status_kesegaran_arsip(conn, sekarang, 2.5)
                self.assertFalse(kosong["segar"])
                self.assertIn("Belum ada riwayat", kosong["alasan"])

                # Add stations and readings for per_area + teks_zona
                _tambah_stasiun(conn, "1", "AKTIF_KERING", "Kalbar", "BAS")
                _tambah_bacaan(conn, "1", baru_iso, tmat_cm=-55.0, batt_soc=80.0, rtt_ms=50.0)
                _tambah_stasiun(conn, "2", "MATI_KERING", "Riau", "THIP")
                _tambah_bacaan(conn, "2", stale_tmat_iso, tmat_cm=-60.0, batt_soc=80.0, rtt_ms=50.0)
                conn.execute(
                    "INSERT INTO run VALUES (?,?,?,?,?,?)",
                    (baru_iso, basi_iso, baru_iso, "ok", 2, None),
                )
                conn.commit()

                segar = status_kesegaran_arsip(conn, sekarang, 2.5)
                self.assertTrue(segar["segar"])
                self.assertEqual(segar["alasan"], "")

                stasiun = muat_stasiun(conn)
                perlu = daftar_perlu_dicek(conn, stasiun, sekarang)
                paket = daftar_paket_wa(stasiun, perlu, sekarang)
                self.assertIn("per_area", paket)
                self.assertEqual([a["area"] for a in paket["per_area"]], ["Riau"])
                self.assertIn("MATI_KERING", paket["per_area"][0]["semua"])

                zona_txt = teks_zona(stasiun, sekarang)
                self.assertIn("MATI_KERING", zona_txt)
                self.assertIn("Tidak kirim", zona_txt)
                for line in zona_txt.splitlines():
                    if "Kalbar" in line and "BAS" in line:
                        self.assertNotIn("Tidak kirim", line)
            finally:
                conn.close()

            env = {**os.environ, "TMAT_DB": str(db_path)}
            r_ok = subprocess.run(
                [sys.executable, "wa_harian.py", "cek-segar"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_ok.returncode, 0)
            self.assertIn("OK:", r_ok.stdout)

            # Mark run as failed -> cek-segar exit 3
            conn = sqlite3.connect(db_path)
            conn.execute("UPDATE run SET status = 'kosong'")
            conn.commit()
            conn.close()

            r_fail = subprocess.run(
                [sys.executable, "wa_harian.py", "cek-segar"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_fail.returncode, 3)
            self.assertIn("tidak berhasil", r_fail.stderr)


class WaRecoveryTest(unittest.TestCase):
    def _tambah_stasiun(
        self,
        conn: sqlite3.Connection,
        imei: str,
        name: str,
        region: str = "Riau",
        pt: str = "THIP",
    ) -> None:
        conn.execute(
            "INSERT INTO station VALUES (?, ?, ?, ?, 'EBO', '01', '2026-12-26T00:00:00Z')",
            (imei, name, region, pt),
        )

    def _tambah_reading(
        self,
        conn: sqlite3.Connection,
        imei: str,
        hour_iso: str,
        tmat: float | None = -20.0,
        batt_soc: float | None = 80.0,
        uplink: str = "gsm",
        collected_at: str | None = None,
    ) -> None:
        conn.execute(
            """INSERT OR REPLACE INTO reading
               (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, collected_at)
               VALUES (?, ?, ?, ?, 40.0, ?, ?)""",
            (imei, hour_iso, tmat, batt_soc, uplink, collected_at or hour_iso),
        )

    def test_cold_start_tanpa_tabel_wa_state_aman(self):
        conn = open_db(CONTOH_DB)
        try:
            self.assertEqual(muat_wa_state(conn), [])
            stasiun = muat_stasiun(conn)
            sekarang = datetime(2026, 12, 26, 16, 30, tzinfo=timezone.utc)
            self.assertEqual(daftar_kembali_normal(conn, stasiun, sekarang), [])
        finally:
            conn.close()

    def test_pulih_upload_gap_nyata_dan_backfill(self):
        conn = _buat_db()
        try:
            self._tambah_stasiun(conn, "101", "THIP EBO - 01")
            self._tambah_stasiun(conn, "102", "THIP EBO - 02")
            self._tambah_stasiun(conn, "103", "THIP EBO - 03")
            # 101: terakhir kirim 27 Des 05:00Z (12:00 WIB) -> Tidak kirim di siklus 1
            self._tambah_reading(
                conn, "101", "2026-12-27T05:00:00Z", collected_at="2026-12-27T05:10:00Z"
            )
            # 102: terakhir kirim 27 Des 05:00Z -> nanti ter-backfill penuh
            self._tambah_reading(
                conn, "102", "2026-12-27T05:00:00Z", collected_at="2026-12-27T05:10:00Z"
            )
            # 103: belum ada data sama sekali di siklus 1

            t_siklus1 = datetime(2026, 12, 29, 0, 15, tzinfo=timezone.utc)  # 07.15 WIB
            st1 = muat_stasiun(conn)
            perlu1 = daftar_perlu_dicek(conn, st1, t_siklus1, "", "THIP")
            self.assertEqual(len(perlu1), 3)
            tersimpan = simpan_wa_state_pt(conn, st1, perlu1, "THIP", t_siklus1)
            self.assertEqual(tersimpan, 3)

            # 101 pulih dengan gap nyata: data masuk kontinu mulai 29 Des 02:00Z (09.00 WIB)
            for jam_utc in range(2, 9):
                self._tambah_reading(
                    conn,
                    "101",
                    f"2026-12-29T{jam_utc:02d}:00:00Z",
                    collected_at=f"2026-12-29T{jam_utc:02d}:10:00Z",
                )
            # 102 pulih tetapi semua jam 27 Des 06:00Z..29 Des 08:00Z ter-backfill saat 29 Des 02:10Z
            cur = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
            end = datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc)
            while cur <= end:
                h_iso = cur.strftime("%Y-%m-%dT%H:%M:%SZ")
                c_iso = (
                    "2026-12-29T02:10:00Z"
                    if cur <= datetime(2026, 12, 29, 2, 0, tzinfo=timezone.utc)
                    else (cur + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
                )
                self._tambah_reading(conn, "102", h_iso, collected_at=c_iso)
                cur += timedelta(hours=1)
            # 103 mulai mengirim data pertama kali pada 29 Des 07:00Z (14.00 WIB)
            self._tambah_reading(
                conn, "103", "2026-12-29T07:00:00Z", collected_at="2026-12-29T07:10:00Z"
            )

            t_siklus2 = datetime(2026, 12, 29, 9, 15, tzinfo=timezone.utc)  # 16.15 WIB
            st2 = muat_stasiun(conn)
            perlu2 = daftar_perlu_dicek(conn, st2, t_siklus2, "", "THIP")
            pulih2 = daftar_kembali_normal(conn, st2, t_siklus2, "", "THIP")
            self.assertEqual(perlu2, [])
            self.assertEqual(len(pulih2), 3)

            by_imei = {d["s"]["imei"]: d["pulih"][0] for d in pulih2}
            # 101: gap nyata -> hour_iso 02:00Z = 29/12/26 09.00 WIB
            self.assertEqual(by_imei["101"]["pulih_iso"], "2026-12-29T02:00:00Z")
            self.assertFalse(by_imei["101"]["dari_backfill"])
            self.assertIn("Kembali kirim sejak 29/12/26 09.00 WIB", by_imei["101"]["teks"])
            self.assertIn("sebelumnya tidak kirim 1 hari", by_imei["101"]["teks"])

            # 102: backfill penuh -> collected_at 02:10Z = 29/12/26 09.10 WIB + (data susulan)
            self.assertEqual(by_imei["102"]["pulih_iso"], "2026-12-29T02:10:00Z")
            self.assertTrue(by_imei["102"]["dari_backfill"])
            self.assertIn("29/12/26 09.10 WIB (data susulan)", by_imei["102"]["teks"])

            # 103: sebelumnya belum ada data
            self.assertIn(
                "Mulai kirim data sejak 29/12/26 14.00 WIB · sebelumnya belum ada data",
                by_imei["103"]["teks"],
            )

            # Pesan WA PT THIP dengan 0 masalah aktif tetap memakai header positif
            pesan = teks_whatsapp(perlu2, len(st2), "", "THIP", t_siklus2, "semua", pulih=pulih2)
            self.assertIn("✅ *Laporan TMAT — PT THIP*", pesan)
            self.assertIn("Semua 3 alat di PT THIP kini normal (3 alat baru kembali normal).", pesan)
            self.assertIn("✅ *Kembali normal (3 alat)*", pesan)

            # Paket WA menyertakan PT dengan jumlah_perlu=0 dan jumlah_pulih=3
            paket = daftar_paket_wa(st2, perlu2, t_siklus2, pulih=pulih2)
            self.assertEqual(len(paket["per_pt"]), 1)
            self.assertEqual(paket["per_pt"][0]["jumlah_perlu"], 0)
            self.assertEqual(paket["per_pt"][0]["jumlah_pulih"], 3)
        finally:
            conn.close()

    def test_pulih_baterai_waspada_normal_dan_parsial(self):
        conn = _buat_db()
        try:
            self._tambah_stasiun(conn, "201", "THIP BAT - Normal")
            self._tambah_stasiun(conn, "202", "THIP BAT - Waspada")
            self._tambah_stasiun(conn, "203", "THIP DUAL - Parsial")
            # 201: baterai lemah sejak 28 Des 18:00Z (01.00 WIB)
            self._tambah_reading(conn, "201", "2026-12-28T17:00:00Z", batt_soc=55.0)
            self._tambah_reading(conn, "201", "2026-12-28T18:00:00Z", batt_soc=26.0)
            self._tambah_reading(conn, "201", "2026-12-29T00:00:00Z", batt_soc=24.0)
            # 202: baterai lemah sejak 28 Des 22:00Z
            self._tambah_reading(conn, "202", "2026-12-28T21:00:00Z", batt_soc=40.0)
            self._tambah_reading(conn, "202", "2026-12-28T22:00:00Z", batt_soc=28.0)
            self._tambah_reading(conn, "202", "2026-12-29T00:00:00Z", batt_soc=25.0)
            # 203: kena dua masalah sekaligus (tidak kirim + baterai lemah)
            self._tambah_reading(conn, "203", "2026-12-27T05:00:00Z", batt_soc=22.0)

            t_siklus1 = datetime(2026, 12, 29, 0, 15, tzinfo=timezone.utc)
            st1 = muat_stasiun(conn)
            perlu1 = daftar_perlu_dicek(conn, st1, t_siklus1, "", "THIP")
            simpan_wa_state_pt(conn, st1, perlu1, "THIP", t_siklus1)

            # 201 naik ke 68% (Normal) mulai 29 Des 04:00Z (11.00 WIB)
            self._tambah_reading(conn, "201", "2026-12-29T04:00:00Z", batt_soc=42.0)
            self._tambah_reading(conn, "201", "2026-12-29T08:00:00Z", batt_soc=68.0)
            # 202 naik ke 42% (Waspada > 30%) mulai 29 Des 05:00Z (12.00 WIB)
            self._tambah_reading(conn, "202", "2026-12-29T05:00:00Z", batt_soc=36.0)
            self._tambah_reading(conn, "202", "2026-12-29T08:00:00Z", batt_soc=42.0)
            # 203 kembali kirim di 29 Des 08:00Z, tetapi baterai masih 25% (Lemah)
            self._tambah_reading(conn, "203", "2026-12-29T08:00:00Z", batt_soc=25.0)

            t_siklus2 = datetime(2026, 12, 29, 9, 15, tzinfo=timezone.utc)
            st2 = muat_stasiun(conn)
            perlu2 = daftar_perlu_dicek(conn, st2, t_siklus2, "", "THIP")
            pulih2 = daftar_kembali_normal(conn, st2, t_siklus2, "", "THIP")

            # 203 masih bermasalah di kategori baterai, tapi upload-nya masuk pulih
            self.assertEqual([d["s"]["imei"] for d in perlu2], ["203"])
            by_imei = {d["s"]["imei"]: d["pulih"] for d in pulih2}
            self.assertIn("201", by_imei)
            self.assertIn("202", by_imei)
            self.assertIn("203", by_imei)

            self.assertIn("Baterai normal 68% sejak 29/12/26 11.00 WIB", by_imei["201"][0]["teks"])
            self.assertIn("sebelumnya lemah 10 jam", by_imei["201"][0]["teks"])
            self.assertIn(
                "Baterai membaik 42% (Waspada) sejak 29/12/26 12.00 WIB",
                by_imei["202"][0]["teks"],
            )
            self.assertEqual(by_imei["203"][0]["kategori"], "tidak-upload")
            self.assertIn("Kembali kirim sejak 29/12/26 15.00 WIB", by_imei["203"][0]["teks"])

            pesan = teks_whatsapp(perlu2, len(st2), "", "THIP", t_siklus2, "semua", pulih=pulih2)
            self.assertIn("⚠️ *Laporan TMAT — PT THIP*", pesan)
            self.assertIn("1 alat perlu dicek dan 3 alat kembali normal:", pesan)
            self.assertIn("🔋 *Baterai lemah (1 alat)*", pesan)
            self.assertIn("✅ *Kembali normal (3 alat)*", pesan)

            # Filter kategori baterai hanya menampilkan pulih baterai (201 & 202), bukan 203
            pesan_bat = teks_whatsapp(perlu2, len(st2), "", "THIP", t_siklus2, "baterai", pulih=pulih2)
            self.assertIn("THIP BAT - Normal", pesan_bat)
            self.assertIn("THIP BAT - Waspada", pesan_bat)
            self.assertIn("Kembali normal (2 alat)", pesan_bat)
            # Filter kategori tidak-upload menampilkan 203 saja dengan header positif
            pesan_up = teks_whatsapp(
                perlu2, len(st2), "", "THIP", t_siklus2, "tidak-upload", pulih=pulih2
            )
            self.assertIn("✅ *TMAT kembali kirim data — PT THIP*", pesan_up)
            self.assertIn("THIP DUAL - Parsial", pesan_up)
        finally:
            conn.close()

    def test_cli_wa_harian_catat_terkirim(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cli_state.db"
            conn = open_db_rw(db_path)
            conn.executescript(SCHEMA)
            now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
            old_iso = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
            self._tambah_stasiun(conn, "301", "THIP CLI - 01")
            self._tambah_reading(conn, "301", old_iso)
            conn.commit()
            conn.close()

            env = {**os.environ, "TMAT_DB": str(db_path)}
            r_save = subprocess.run(
                [sys.executable, "wa_harian.py", "catat-terkirim", "THIP"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_save.returncode, 0, msg=r_save.stderr)
            self.assertIn("1 masalah aktif", r_save.stdout)

            r_bad = subprocess.run(
                [sys.executable, "wa_harian.py", "catat-terkirim", "PT_TIDAK_ADA"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
