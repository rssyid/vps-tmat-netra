from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from archive_hourly import SCHEMA  # noqa: E402
from aturan import (  # noqa: E402
    BULAN,
    BULAN_SINGKAT,
    KATEGORI_TIDAK_UPLOAD,
    KATEGORI_WA,
    NAMA_ZONA,
    PEMISAH_WA,
    WIB,
    AturanAmbang,
    _nama_pt,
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
    muat_stasiun,
    num,
    open_db,
    parse_hour,
    sejak_masalah,
    status_baterai,
    status_pengiriman,
    status_sinyal,
    teks_info,
    teks_ringkasan,
    teks_whatsapp,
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
) -> None:
    conn.execute(
        """INSERT INTO reading (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, collected_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, "2026-12-26T00:00:00Z"),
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
        self.assertEqual(waktu_ringkas(iso), "26/12/2026 07:00 WIB")
        self.assertEqual(durasi(0.5), "kurang dari 1 jam")
        self.assertEqual(durasi(5.9), "5 jam")
        self.assertEqual(durasi(49), "2 hari")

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
        self.assertIn("Perlu dicek: 3 alat.", ringkasan)
        self.assertIn("- Kalbar: 3 alat, 1 perlu dicek", ringkasan)
        self.assertIn("- Riau: 2 alat, 2 perlu dicek", ringkasan)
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

        # Cek onset baterai dan keterangan tidak kirim di WA
        self.assertIn(
            "Baterai 20%, lemah sejak 26 Desember 2026 pukul 13.00 WIB (4 jam)",
            paket["baterai"],
        )
        self.assertIn("30% ke bawah", paket["baterai"])
        self.assertNotIn("di bawah 30%", paket["baterai"])
        self.assertIn("MATI", paket["tidak_upload"])
        self.assertIn(
            "Tidak kirim 2 hari (terakhir 24 Desember 2026 pukul 15.00 WIB)",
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
        info = teks_info(self.conn)
        self.assertIn("Data terakhir: 26/12/2026 16:00 WIB", info)
        self.assertIn("Arsip terakhir: 26/12/2026 16:10 WIB, ok, 6 baris", info)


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

            r_menu = subprocess.run(
                [sys.executable, "wa_menu.py", "ringkasan"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_menu.returncode, 0)
            self.assertIn("Perlu dicek: 0 alat.", r_menu.stdout)

            r_info = subprocess.run(
                [sys.executable, "wa_menu.py", "info"],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_info.returncode, 0)
            self.assertIn("*Info data TMAT*", r_info.stdout)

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
            self.assertIn(f"Perlu dicek: {len(perlu)} alat.", ringkasan)

            paket = daftar_paket_wa(stasiun, perlu, sekarang)
            for isi in (paket["semua"], paket["tidak_upload"], paket["baterai"]):
                self.assertNotIn("Baterai waspada", isi)
                self.assertNotIn("Sinyal lemah", isi)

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


if __name__ == "__main__":
    unittest.main()
