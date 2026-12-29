from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO

from openpyxl import load_workbook

from ekspor import (
    xlsx_analisis_kejadian,
    xlsx_analisis_ringkasan,
    xlsx_laporan_alat,
    xlsx_laporan_lengkap,
    xlsx_laporan_pt,
)
from laporan import (
    _durasi_rinci,
    _label_uplink,
    bersihkan_seri_sensor,
    build_analisis_payload,
    build_laporan_payload,
    deteksi_kejadian_hujan,
    hitung_profil_diurnal,
    kelas_ketersediaan,
    korelasi_terbaik,
    pilih_tetangga_hujan,
    rentang_efektif,
)

SCHEMA_SQL = """
CREATE TABLE station (
    imei TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT, pt TEXT,
    estate TEXT, block TEXT, seen_at TEXT NOT NULL
);
CREATE TABLE reading (
    imei TEXT NOT NULL, hour_iso TEXT NOT NULL, tmat_cm REAL, rain_mm REAL,
    soil_pct REAL, lat REAL, lon REAL, sat INTEGER, batt_v REAL, batt_soc REAL,
    batt_cur REAL, batt_temp REAL, rtt_ms REAL, uplink_mode TEXT,
    collected_at TEXT NOT NULL, PRIMARY KEY (imei, hour_iso)
);
CREATE TABLE run (
    run_at TEXT PRIMARY KEY, window_from TEXT NOT NULL, window_to TEXT NOT NULL,
    status TEXT NOT NULL, reading_count INTEGER NOT NULL, payload_json TEXT
);
"""


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _buat_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return conn


class RentangDanKetersediaanTest(unittest.TestCase):
    def test_rentang_efektif_tidak_menghitung_jam_masa_depan(self):
        conn = _buat_db()
        # 26 Des 2026 10.15 WIB = 03.15 UTC -> hari ini baru 11 jam penuh (00..10 WIB)
        now = datetime(2026, 12, 26, 3, 15, tzinfo=timezone.utc)
        dari_iso, sampai_iso, dari_s, sampai_s, jam_target = rentang_efektif(
            conn, hari=7, sekarang=now
        )
        self.assertEqual(dari_s, "2026-12-20")
        self.assertEqual(sampai_s, "2026-12-26")
        self.assertEqual(jam_target, 6 * 24 + 11)
        self.assertLess(dari_iso, sampai_iso)

        # Preset 24 jam tepat menghasilkan 24 jam target
        _, _, _, _, target_24 = rentang_efektif(conn, hari=1, sekarang=now)
        self.assertEqual(target_24, 24)
        conn.close()

    def test_kelas_ketersediaan_ambang_90_dan_70(self):
        self.assertEqual(kelas_ketersediaan(95.0), ("Baik", "s-aktif"))
        self.assertEqual(kelas_ketersediaan(90.0), ("Baik", "s-aktif"))
        self.assertEqual(kelas_ketersediaan(89.9), ("Perhatian", "s-lambat"))
        self.assertEqual(kelas_ketersediaan(70.0), ("Perhatian", "s-lambat"))
        self.assertEqual(kelas_ketersediaan(69.9), ("Rendah", "s-tidak"))

    def test_laporan_abaikan_tmat_null_dan_bobot_pt(self):
        conn = _buat_db()
        now = datetime(2026, 12, 26, 16, 30, tzinfo=timezone.utc)
        for imei, nama, pt, reg in (
            ("1", "THIP - A1", "THIP", "Riau"),
            ("2", "THIP - A2", "THIP", "Riau"),
            ("3", "PTW - B1", "PTW", "Kalbar"),
        ):
            conn.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                (imei, nama, reg, pt, pt, "01", _iso(now)),
            )

        # Alat 1: 24 jam TMAT valid (100%), baterai lemah 20%
        # Alat 2: 12 jam TMAT valid + 12 jam tmat_cm NULL (50%), baterai waspada 40%, RTT 800 ms
        # Alat 3: tanpa data sama sekali (0%)
        rows = []
        for h in range(24):
            dt_iso = _iso(datetime(2026, 12, 26, 16, 0, tzinfo=timezone.utc) - timedelta(hours=h))
            rows.append(("1", dt_iso, -25.0, 0.0, 75.0, None, None, 8, 12.1, 20.0, 0.1, 28.0, 40.0, "gsm", dt_iso))
            tmat2 = -30.0 if h < 12 else None
            rows.append(("2", dt_iso, tmat2, 0.0, 70.0, None, None, 8, 12.6, 40.0, 0.1, 28.0, 800.0, "starlink", dt_iso))
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon,
               sat, batt_v, batt_soc, batt_cur, batt_temp, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )

        p = build_laporan_payload(conn, hari=1, sekarang=now)
        self.assertEqual(p["jam_target"], 24)
        by_pt = {r["pt"]: r for r in p["ringkasan_pt"]}
        # THIP: (24 + 12) / (24 + 24) = 75.0%
        self.assertEqual(by_pt["THIP"]["ketersediaan_pct"], 75.0)
        self.assertEqual(by_pt["THIP"]["ketersediaan_label"], "Perhatian")
        self.assertEqual(by_pt["THIP"]["baterai_lemah"], 1)
        self.assertEqual(by_pt["THIP"]["perlu_dicek"], 1)
        self.assertEqual(by_pt["THIP"]["baterai_waspada"], 1)
        self.assertEqual(by_pt["THIP"]["sinyal_lemah"], 1)
        # Baterai waspada dan sinyal lemah TIDAK masuk ringkasan_masalah
        self.assertNotIn("waspada", by_pt["THIP"]["ringkasan_masalah"].lower())
        self.assertNotIn("sinyal", by_pt["THIP"]["ringkasan_masalah"].lower())
        self.assertIn("baterai waspada", by_pt["THIP"]["ringkasan_perhatian"])
        self.assertIn("sinyal lemah", by_pt["THIP"]["ringkasan_perhatian"])
        self.assertEqual(by_pt["PTW"]["ketersediaan_pct"], 0.0)
        self.assertEqual(by_pt["PTW"]["tidak_ada_data"], 1)
        self.assertIn("baterai lemah", by_pt["THIP"]["ringkasan_bermasalah_rincian"])
        self.assertNotIn("terlambat", by_pt["THIP"]["ringkasan_bermasalah_rincian"])
        self.assertNotIn("tidak kirim", by_pt["THIP"]["ringkasan_bermasalah_rincian"])
        conn.close()

    def test_metrik_periode_outlier_blok_kering_dan_bobot_alat(self):
        conn = _buat_db()
        now = datetime(2026, 12, 26, 16, 30, tzinfo=timezone.utc)
        for imei, nama, pt, reg in (
            ("A1", "PT1 - A1", "PT1", "Kalbar"),
            ("A2", "PT1 - A2", "PT1", "Kalbar"),
            ("B1", "PT2 - B1", "PT2", "Riau"),
        ):
            conn.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                (imei, nama, reg, pt, pt, "01", _iso(now)),
            )

        # A1: rata-rata periode di atas -40 (-30.0) TAPI TMAT terakhir -45.0 -> blok_kering = True
        # Outlier disaring: TMAT +355 dan -250, hujan -5.0, soil 120 dan -1
        # A2: rata-rata periode -45.0 TAPI TMAT terakhir -35.0 -> blok_kering = False
        # B1 (1 alat): TMAT -10.0, hujan total 10.0 mm, soil 100.0
        h0 = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        rows = [
            # A1: TMAT valid = [-20, -25, -45] (rata -30.0); hujan valid = [2.0, 4.0] (total 6.0); soil valid = [80, 90] (rata 85.0)
            ("A1", _iso(h0), -20.0, 2.0, 80.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0)),
            ("A1", _iso(h0 + timedelta(hours=1)), 355.0, -5.0, 120.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=1))),
            ("A1", _iso(h0 + timedelta(hours=2)), -250.0, None, -1.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=2))),
            ("A1", _iso(h0 + timedelta(hours=3)), -25.0, 4.0, 90.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=3))),
            ("A1", _iso(h0 + timedelta(hours=4)), -45.0, 0.0, None, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=4))),
            # A2: TMAT valid = [-50, -50, -35] (rata -45.0); hujan valid = [0.0, 0.0] (total 0.0); soil valid = [60, 70] (rata 65.0)
            ("A2", _iso(h0), -50.0, 0.0, 60.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0)),
            ("A2", _iso(h0 + timedelta(hours=1)), -50.0, 0.0, 70.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=1))),
            ("A2", _iso(h0 + timedelta(hours=4)), -35.0, None, None, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=4))),
            # B1: TMAT valid = [-10, -10] (rata -10.0); hujan valid = [10.0] (total 10.0); soil valid = [100] (rata 100.0)
            ("B1", _iso(h0 + timedelta(hours=3)), -10.0, 10.0, 100.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=3))),
            ("B1", _iso(h0 + timedelta(hours=4)), -10.0, 0.0, 100.0, None, None, 8, 12.6, 90.0, 0.1, 28.0, 40.0, "gsm", _iso(h0 + timedelta(hours=4))),
        ]
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon,
               sat, batt_v, batt_soc, batt_cur, batt_temp, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )

        p1 = build_laporan_payload(conn, hari=1, sekarang=now)
        self.assertEqual(p1["periode_label"], "24 jam")
        self.assertEqual(p1["batas_kering_label"], "<40 cm")
        self.assertEqual(p1["last_update_tanggal"], "26/12/2026")

        by_pt = {r["pt"]: r for r in p1["ringkasan_pt"]}
        by_alat = {d["imei"]: d for d in p1["detail_alat"]}
        self.assertTrue(by_alat["A1"]["blok_kering"])
        self.assertEqual(by_alat["A1"]["tmat_rata_cm"], -30.0)
        self.assertEqual(by_alat["A1"]["hujan_total_mm"], 6.0)
        self.assertEqual(by_alat["A1"]["kelembapan_rata_pct"], 85.0)
        self.assertFalse(by_alat["A2"]["blok_kering"])
        self.assertEqual(by_alat["A2"]["tmat_rata_cm"], -45.0)

        # PT1: rata-rata dari 2 alat -> TMAT (-30 + -45)/2 = -37.5, Hujan (6 + 0)/2 = 3.0, Soil (85 + 65)/2 = 75.0
        self.assertEqual(by_pt["PT1"]["blok_kering"], 1)
        self.assertEqual(by_pt["PT1"]["tmat_rata_cm"], -37.5)
        self.assertEqual(by_pt["PT1"]["hujan_rata_mm"], 3.0)
        self.assertEqual(by_pt["PT1"]["kelembapan_rata_pct"], 75.0)
        self.assertEqual(by_pt["PT2"]["blok_kering"], 0)
        self.assertEqual(by_pt["PT2"]["tmat_rata_cm"], -10.0)

        # Global tertimbang per alat (3 alat):
        # TMAT = (-30 + -45 + -10) / 3 = -28.3 (bukan rata-rata PT (-37.5 + -10)/2 = -23.8)
        # Hujan = (6 + 0 + 10) / 3 = 5.3 (bukan (3 + 10)/2 = 6.5)
        # Kelembapan = (85 + 65 + 100) / 3 = 83.3 (bukan (75 + 100)/2 = 87.5)
        g = p1["ringkasan_global"]
        self.assertEqual(g["blok_kering"], 1)
        self.assertEqual(g["tmat_rata_cm"], -28.3)
        self.assertEqual(g["hujan_rata_mm"], 5.3)
        self.assertEqual(g["kelembapan_rata_pct"], 83.3)

        # Label periode dinamis untuk 7 hari dan rentang kustom
        p7 = build_laporan_payload(conn, hari=7, sekarang=now)
        self.assertEqual(p7["periode_label"], "7 hari")
        pc = build_laporan_payload(conn, dari="2026-12-20", sampai="2026-12-24", sekarang=now)
        self.assertEqual(pc["periode_label"], "5 hari")
        conn.close()

    def test_alat_bermasalah_urut_durasi_dan_format_eyd(self):
        self.assertEqual(_durasi_rinci(None), "Belum ada data")
        self.assertEqual(_durasi_rinci(5.0), "5 jam")
        self.assertEqual(_durasi_rinci(51.0), "2 hari 3 jam")

        conn = _buat_db()
        now = datetime(2026, 12, 26, 16, 30, tzinfo=timezone.utc)
        for imei, nama, pt, reg in (
            ("TD", "PT1 - Tanpa Data", "PT1", "Kalbar"),
            ("TK", "PT1 - Tidak Kirim", "PT1", "Kalbar"),
            ("TL", "PT2 - Terlambat", "PT2", "Riau"),
            ("BL", "PT2 - Baterai Lemah", "PT2", "Riau"),
        ):
            conn.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                (imei, nama, reg, pt, pt, "01", _iso(now)),
            )

        rows = [
            # tidak-kirim: 48 jam lalu
            ("TK", _iso(now - timedelta(hours=48)), -30.0, 0.0, 75.0, None, None, 8, 12.6, 80.0, 0.1, 28.0, 40.0, "gsm", _iso(now)),
            # terlambat: 10 jam lalu
            ("TL", _iso(now - timedelta(hours=10)), -30.0, 0.0, 75.0, None, None, 8, 12.6, 80.0, 0.1, 28.0, 40.0, "gsm", _iso(now)),
            # baterai-lemah: aktif (1 jam lalu), tetapi SOC 20%
            ("BL", _iso(now - timedelta(hours=1)), -30.0, 0.0, 75.0, None, None, 8, 12.0, 20.0, 0.1, 28.0, 40.0, "gsm", _iso(now)),
        ]
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon,
               sat, batt_v, batt_soc, batt_cur, batt_temp, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )

        p = build_laporan_payload(conn, hari=7, sekarang=now)
        self.assertEqual([x["imei"] for x in p["alat_bermasalah"]], ["TD", "TK", "TL", "BL"])
        self.assertEqual(
            [x["gangguan_kode"] for x in p["alat_bermasalah"]],
            ["tanpa-data", "tidak-kirim", "terlambat", "baterai-lemah"],
        )
        self.assertEqual(p["last_update_eyd"], "26 Desember 2026")
        self.assertEqual(p["ringkasan_global"]["last_update_eyd"], p["last_update_eyd"])
        self.assertIn("30%", p["catatan_ambang"])
        self.assertIn("24 jam", p["catatan_ambang"])
        self.assertIn("3 sampai 24 jam", p["catatan_ambang"])
        conn.close()

    def test_strip_status_dan_label_uplink(self):
        self.assertEqual(_label_uplink("gsm"), ("GSM", "gsm"))
        self.assertEqual(_label_uplink("Starlink"), ("Starlink", "starlink"))
        self.assertEqual(_label_uplink(None), ("Tidak tercatat", "kosong"))
        self.assertEqual(_label_uplink(""), ("Tidak tercatat", "kosong"))

        conn = _buat_db()
        # 26 Des 2026 16:30 UTC = 23:30 WIB (24 jam penuh hari berjalan)
        now = datetime(2026, 12, 26, 16, 30, tzinfo=timezone.utc)
        conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", ("S1", "THIP - GSM", "Riau", "THIP", "THIP", "01", _iso(now)))
        conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", ("S2", "PTW - SLK", "Kalbar", "PTW", "PTW", "02", _iso(now)))
        conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", ("S3", "BAS - EMPTY", "Kalbar", "BAS", "BAS", "03", _iso(now)))

        rows = []
        # S1 (gsm): 20-21 Des 0 jam (off), 22 Des 24 jam (ok), 23 Des 10 jam (partial), 24-26 Des 0 jam (off)
        d22 = datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc)  # 22 Des 00:00 WIB
        for h in range(24):
            iso = _iso(d22 + timedelta(hours=h))
            rows.append(("S1", iso, -25.0, 0.0, 75.0, None, None, 8, 12.6, 80.0, 0.1, 28.0, 40.0, "gsm", iso))
        d23 = datetime(2026, 12, 22, 17, 0, tzinfo=timezone.utc)  # 23 Des 00:00 WIB
        for h in range(10):
            iso = _iso(d23 + timedelta(hours=h))
            rows.append(("S1", iso, -25.0, 0.0, 75.0, None, None, 8, 12.6, 80.0, 0.1, 28.0, 40.0, "gsm", iso))
        # S2 (starlink): hanya 2 jam pada 26 Des (sebagian) + baterai lemah
        d26 = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)  # 26 Des 22:00 WIB
        for h in range(2):
            iso = _iso(d26 + timedelta(hours=h))
            rows.append(("S2", iso, -30.0, 0.0, 70.0, None, None, 8, 12.0, 20.0, 0.1, 28.0, 40.0, "starlink", iso))
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon,
               sat, batt_v, batt_soc, batt_cur, batt_temp, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )

        # Preset 7 hari -> 7 kotak harian
        p7 = build_laporan_payload(conn, hari=7, sekarang=now)
        self.assertEqual(p7["strip_meta"]["mode"], "harian")
        self.assertEqual(p7["strip_meta"]["jumlah"], 7)
        self.assertFalse(p7["strip_meta"]["dipotong"])
        by_im = {x["imei"]: x for x in p7["alat_bermasalah"]}
        self.assertEqual(by_im["S1"]["uplink_label"], "GSM")
        self.assertEqual(by_im["S1"]["uplink_kode"], "gsm")
        self.assertEqual(
            [c["s"] for c in by_im["S1"]["strip"]],
            ["off", "off", "ok", "partial", "off", "off", "off"],
        )
        self.assertEqual(by_im["S2"]["uplink_label"], "Starlink")
        self.assertEqual(by_im["S2"]["uplink_kode"], "starlink")
        self.assertEqual(by_im["S3"]["uplink_label"], "Tidak tercatat")
        self.assertEqual(by_im["S3"]["uplink_kode"], "kosong")

        # Preset 24 jam -> 8 kotak per 3 jam
        p1 = build_laporan_payload(conn, hari=1, sekarang=now)
        self.assertEqual(p1["strip_meta"]["mode"], "3jam")
        self.assertEqual(p1["strip_meta"]["jumlah"], 8)
        by_im1 = {x["imei"]: x for x in p1["alat_bermasalah"]}
        self.assertEqual(len(by_im1["S2"]["strip"]), 8)
        self.assertEqual(by_im1["S2"]["strip"][-1]["s"], "partial")
        self.assertEqual(by_im1["S2"]["strip"][-1]["j"], 2)
        self.assertEqual(by_im1["S2"]["strip"][-1]["t"], 3)

        # Rentang >30 hari -> dipotong ke 30 kotak terakhir
        p40 = build_laporan_payload(conn, dari="2026-11-10", sampai="2026-12-26", sekarang=now)
        self.assertEqual(p40["strip_meta"]["mode"], "harian")
        self.assertEqual(p40["strip_meta"]["jumlah"], 30)
        self.assertTrue(p40["strip_meta"]["dipotong"])
        conn.close()


class AnalisisSensorTest(unittest.TestCase):
    def _insert_series(
        self,
        conn: sqlite3.Connection,
        imei: str,
        nama: str,
        pt: str,
        reg: str,
        points: list[tuple[float | None, float | None, float | None]],
    ) -> datetime:
        start = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=len(points) - 1)
        conn.execute(
            "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
            (imei, nama, reg, pt, pt, "01", _iso(end)),
        )
        rows = []
        for idx, (tmat, rain, soil) in enumerate(points):
            t_iso = _iso(start + timedelta(hours=idx))
            rows.append((imei, t_iso, tmat, rain, soil, 12.8, 80.0, 50.0, "gsm", t_iso))
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct,
               batt_v, batt_soc, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        return end

    def test_respons_jelas_dan_jenuh_alami_bukan_false_positive(self):
        conn = _buat_db()
        # Hujan 20 mm di jam 5 -> TMAT naik +8 cm di jam 6-7, kelembapan naik +6%
        pts_normal = [
            (-30.0, 0.0, 65.0),
            (-30.2, 0.0, 64.8),
            (-30.4, 0.0, 64.6),
            (-30.5, 0.0, 64.5),
            (-30.6, 0.0, 64.5),
            (-28.0, 12.0, 67.0),
            (-24.0, 8.0, 70.0),
            (-22.6, 0.0, 71.0),
            (-22.9, 0.0, 70.5),
            (-23.2, 0.0, 70.2),
        ]
        # Gambut jenuh alami (>= 92% konstan) tapi TMAT naik saat hujan
        pts_jenuh = [
            (-20.0, 0.0, 95.0),
            (-20.1, 0.0, 95.0),
            (-20.2, 0.0, 95.0),
            (-20.2, 0.0, 95.0),
            (-20.3, 0.0, 95.0),
            (-15.0, 10.0, 95.0),
            (-12.5, 4.0, 95.0),
            (-12.8, 0.0, 95.0),
            (-13.1, 0.0, 95.0),
            (-13.4, 0.0, 95.0),
        ]
        self._insert_series(conn, "A", "ALAT - NORMAL", "THIP", "Riau", pts_normal)
        end = self._insert_series(conn, "B", "ALAT - JENUH", "THIP", "Riau", pts_jenuh)

        p = build_analisis_payload(conn, dari="2026-12-25", sampai="2026-12-26", sekarang=end + timedelta(minutes=30))
        by_id = {r["imei"]: r for r in p["ringkasan_alat"]}
        self.assertEqual(by_id["A"]["status"], "Merespons jelas")
        # Baseline median 3 jam pra-hujan (-30.4, -30.5, -30.6) = -30.5; puncak -22.6 -> +7.9 cm
        self.assertEqual(by_id["A"]["maks_delta_tmat_cm"], 7.9)
        self.assertEqual(by_id["B"]["status"], "Merespons jelas")
        self.assertIn("jenuh alami", by_id["B"]["catatan_teks"].lower())
        conn.close()

    def test_deteksi_curiga_sensor_dan_belum_ada_hujan(self):
        conn = _buat_db()
        # Tetangga mencatat hujan 15 mm
        pts_peer = [(-25.0, 15.0 if i == 5 else 0.0, 70.0) for i in range(10)]
        # Alat curiga hujan: 0 mm padahal TMAT melonjak +6 cm dan tetangga PT sama hujan
        pts_curiga_hujan = [(-30.0 if i < 6 else -24.0, 0.0, 70.0) for i in range(10)]
        # Alat curiga TMAT datar: hujan 12 mm tapi TMAT tetap -30.0
        pts_datar = [(-30.0, 12.0 if i == 5 else 0.0, 70.0) for i in range(10)]
        # Alat tanpa hujan (di PT lain agar tidak dibanding dengan peer THIP)
        pts_kering = [(-35.0 - 0.1 * i, 0.0, 60.0) for i in range(10)]

        self._insert_series(conn, "P1", "PEER - 1", "THIP", "Riau", pts_peer)
        self._insert_series(conn, "C1", "CURIGA - HUJAN", "THIP", "Riau", pts_curiga_hujan)
        self._insert_series(conn, "C2", "CURIGA - DATAR", "THIP", "Riau", pts_datar)
        end = self._insert_series(conn, "K1", "KERING - 1", "PTW", "Kalbar", pts_kering)

        p = build_analisis_payload(conn, dari="2026-12-25", sampai="2026-12-26", sekarang=end + timedelta(minutes=30))
        by_id = {r["imei"]: r for r in p["ringkasan_alat"]}
        self.assertEqual(by_id["C1"]["status"], "Curiga sensor")
        self.assertEqual(by_id["C1"]["sensor"]["hujan"]["status"], "Bermasalah")
        self.assertIn("hujan", by_id["C1"]["catatan_teks"].lower())
        self.assertEqual(by_id["C2"]["status"], "Curiga sensor")
        self.assertEqual(by_id["C2"]["sensor"]["tmat"]["status"], "Bermasalah")
        self.assertIn("datar", by_id["C2"]["catatan_teks"].lower())
        self.assertEqual(by_id["K1"]["status_respons"], "Belum ada hujan")
        conn.close()

    def test_outlier_fisik_spike_dan_glitch_soil_disaring(self):
        conn = _buat_db()
        start = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        n = 48
        end = start + timedelta(hours=n - 1)
        conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", ("O1", "THIP CEN - TEST", "Riau", "THIP", "CEN", "01", _iso(end)))
        rows = []
        for h in range(n):
            t_iso = _iso(start + timedelta(hours=h))
            tmat = -30.0
            rain = 10.0 if h == 20 else 0.0
            soil = 80.0
            if h == 5:
                tmat = 355.0  # outlier fisik
            elif h == 12:
                tmat = -15.0  # V-spike (+15 cm lalu -15 cm)
            if h in (2, 3, 4, 6, 7, 8, 9, 10, 11, 13, 14):
                soil = 0.0  # 11 jam glitch 0%
            rows.append(("O1", t_iso, tmat, rain, soil, 12.8, 80.0, 50.0, "gsm", t_iso))
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct,
               batt_v, batt_soc, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        p = build_analisis_payload(conn, dari="2026-12-24", sampai="2026-12-25", imei_aktif="O1", sekarang=end + timedelta(minutes=30))
        rk = p["detail_aktif"]["ringkasan"]
        self.assertEqual(rk["outlier"]["tmat_fisik"], 1)
        self.assertEqual(rk["outlier"]["tmat_spike"], 1)
        self.assertEqual(rk["outlier"]["soil_glitch"], 11)
        self.assertEqual(rk["sensor"]["soil"]["status"], "Bermasalah")
        self.assertEqual(rk["sensor"]["tmat"]["status"], "Bermasalah")
        # Nilai +355 dan -15 tidak boleh muncul di rows bersih grafik
        clean_tmats = [r[1] for r in p["detail_aktif"]["rows"] if r[1] is not None]
        self.assertLess(max(clean_tmats), 0.0)
        self.assertGreaterEqual(len(p["detail_aktif"]["outliers"]), 13)
        conn.close()

    def test_diurnal_termal_terdeteksi_dan_tidak_salah_tuduh_hujan(self):
        import math
        conn = _buat_db()
        start = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
        n = 120
        end = start + timedelta(hours=n - 1)
        conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", ("D1", "THIP PUL - DIU", "Riau", "THIP", "PUL", "01", _iso(end)))
        rows = []
        for h in range(n):
            dt = start + timedelta(hours=h)
            wib_h = (dt.hour + 7) % 24
            # Pola siang turun -4 cm, malam naik +4 cm (amplitudo 8 cm) berkorelasi negatif kuat dengan suhu
            wave = math.cos((wib_h - 1.0) * 2.0 * math.pi / 24.0)
            tmat = round(-22.0 + 4.0 * wave, 1)
            temp = round(34.0 - 8.0 * wave, 1)
            rows.append(("D1", _iso(dt), tmat, 0.0, 88.5, 12.8, 80.0, temp, 50.0, "gsm", _iso(dt)))
        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct,
               batt_v, batt_soc, batt_temp, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        p = build_analisis_payload(conn, dari="2026-12-20", sampai="2026-12-24", imei_aktif="D1", sekarang=end + timedelta(minutes=30))
        rk = p["detail_aktif"]["ringkasan"]
        self.assertTrue(rk["diurnal"]["koreksi_aktif"])
        self.assertTrue(rk["diurnal"]["peringatan"])
        self.assertGreaterEqual(rk["diurnal"]["amplitudo_cm"], 6.0)
        self.assertLessEqual(rk["diurnal"]["r_suhu"], -0.8)
        self.assertEqual(rk["sensor"]["tmat"]["status"], "Perhatian")
        # Tanpa pembanding hujan, tidak boleh menuduh sensor hujan bermasalah hanya karena osilasi diurnal
        self.assertEqual(rk["sensor"]["hujan"]["status"], "Normal")
        self.assertEqual(rk["status_respons"], "Belum ada hujan")
        self.assertGreater(len(p["detail_aktif"]["rows_adj"]), 0)
        conn.close()

    def test_tetangga_gps_estate_pt_dan_abaikan_nol(self):
        peer_map = {
            "TARGET": {"lat": 0.0, "lon": 0.0, "pt": "THIP", "estate": "PUL", "total_hujan": 0.0, "jam_rain": 100},
            "EST_PEER": {"lat": 0.0, "lon": 0.0, "pt": "THIP", "estate": "PUL", "total_hujan": 90.0, "jam_rain": 100},
            "PT_PEER": {"lat": 0.5, "lon": 102.5, "pt": "THIP", "estate": "LAIN", "total_hujan": 40.0, "jam_rain": 100},
        }
        # Target (0,0) harus mengabaikan GPS dan jatuh ke Estate PUL
        info_est = pilih_tetangga_hujan("TARGET", "THIP", "PUL", peer_map)
        self.assertEqual(info_est["tingkat"], "estate")
        self.assertEqual(info_est["median_hujan_mm"], 90.0)

        # Jika target & tetangga punya GPS valid <= 15 km, pakai GPS
        peer_map["TARGET"]["lat"], peer_map["TARGET"]["lon"] = 0.51, 102.51
        info_gps = pilih_tetangga_hujan("TARGET", "THIP", "PUL", peer_map)
        self.assertEqual(info_gps["tingkat"], "gps")
        self.assertEqual(info_gps["median_hujan_mm"], 40.0)

        # Jika estate berbeda & tidak ada GPS dekat, jatuh ke PT
        peer_map["TARGET"]["lat"], peer_map["TARGET"]["lon"] = None, None
        info_pt = pilih_tetangga_hujan("TARGET", "THIP", "KOSONG", peer_map)
        self.assertEqual(info_pt["tingkat"], "pt")
        self.assertEqual(info_pt["jumlah"], 2)

        # Tetangga dengan jam_rain=0 (NULL penuh) tidak boleh dipakai sebagai pembanding 0 mm
        peer_map["PT_PEER"]["jam_rain"] = 0
        peer_map["EST_PEER"]["jam_rain"] = 0
        info_none = pilih_tetangga_hujan("TARGET", "THIP", "PUL", peer_map)
        self.assertEqual(info_none["tingkat"], "none")

    def test_cakupan_rendah_gerimis_tanah_datar_dan_lag_none(self):
        conn = _buat_db()
        start = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        n = 48
        end = start + timedelta(hours=n - 1)
        for im, nama, pt, est in (
            ("LOW", "THIP MHO - LOW", "THIP", "MHO"),
            ("DRZ", "PTW2 - DRZ", "PTW", "PTW2"),
            ("FLT", "THIP PUL - FLT", "THIP", "PUL"),
            ("NEG", "THIP MAG - NEG", "THIP", "MAG"),
        ):
            conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", (im, nama, "Riau", pt, est, "01", _iso(end)))

        rows = []
        for h in range(n):
            t_iso = _iso(start + timedelta(hours=h))
            # LOW: hanya 6 jam TMAT valid (12.5%) walau hujan 12 mm
            rows.append(("LOW", t_iso, -20.0 if h < 6 else None, 6.0 if h in (20, 21) else 0.0, 94.0, 12.8, 80.0, 50.0, "gsm", t_iso))
            # DRZ: gerimis tersebar total 1.4 mm (tidak ada episode >= 2.0 mm)
            rows.append(("DRZ", t_iso, -30.0, 0.2 if h in (2, 12, 20, 28, 34, 40, 46) else 0.0, 70.0, 12.8, 80.0, 50.0, "gsm", t_iso))
            # FLT: hujan 20 mm, TMAT naik, tapi tanah datar 80.4-80.9 (< 90%, rentang < 1%)
            tmat_flt = -25.0 if h < 20 else -15.0
            soil_flt = 80.4 if h % 2 == 0 else 80.9
            rows.append(("FLT", t_iso, tmat_flt, 10.0 if h in (20, 21) else 0.0, soil_flt, 12.8, 80.0, 50.0, "gsm", t_iso))
            # NEG: hujan 12 mm, TMAT tetap -30 (tidak naik -> lag None), tanah justru turun (korelasi negatif)
            rows.append(("NEG", t_iso, -30.0, 6.0 if h in (20, 21) else 0.0, 80.0 - 0.1 * h, 12.8, 80.0, 50.0, "gsm", t_iso))

        conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct,
               batt_v, batt_soc, rtt_ms, uplink_mode, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        p = build_analisis_payload(conn, dari="2026-12-24", sampai="2026-12-25", sekarang=end + timedelta(minutes=30))
        by_id = {r["imei"]: r for r in p["ringkasan_alat"]}

        self.assertEqual(by_id["LOW"]["status_respons"], "Data belum cukup")
        self.assertEqual(by_id["LOW"]["sensor"]["tmat"]["status"], "Bermasalah")

        self.assertEqual(by_id["DRZ"]["status_respons"], "Belum ada hujan")
        self.assertIn("gerimis", by_id["DRZ"]["kesimpulan"].lower())

        self.assertEqual(by_id["FLT"]["sensor"]["soil"]["status"], "Bermasalah")
        self.assertEqual(by_id["FLT"]["status_respons"], "Respons sebagian")

        self.assertIsNone(by_id["NEG"]["median_lag_tmat_jam"])
        self.assertEqual(by_id["NEG"]["status_respons"], "Tidak merespons")

        # Pastikan korelasi negatif tidak pernah dipilih di korelasi_terbaik default
        sx = {i: float(i) for i in range(12)}
        sy = {i: float(20 - i) for i in range(12)}
        r_best, _, _ = korelasi_terbaik(sx, sy, 0, 2, pilih_abs=False)
        self.assertIsNotNone(r_best)
        self.assertLess(r_best, 0.0)
        conn.close()

    def test_jendela_eksklusif_dan_lag_none_episode_datar(self):
        start_ms = int(datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
        rows = []
        for h in range(24):
            ts_ms = start_ms + h * 3600000
            iso = _iso(datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc))
            # Ep1 di jam 2 (4 mm), Ep2 di jam 12 (5 mm) yang menaikkan TMAT di jam 12
            rain = 4.0 if h == 2 else (5.0 if h == 12 else 0.0)
            tmat = -30.0 if h < 12 else -20.0
            rows.append({"hour_iso": iso, "ts_ms": ts_ms, "tmat_cm": tmat, "rain_mm": rain, "soil_pct": 70.0})
        kej = deteksi_kejadian_hujan(rows)
        self.assertEqual(len(kej), 2)
        # Ep1 tidak boleh menyerempet lonjakan di jam 12 milik Ep2
        self.assertEqual(kej[0]["delta_tmat_bersih_cm"], 0.0)
        self.assertIsNone(kej[0]["lag_tmat_jam"])
        self.assertEqual(kej[1]["delta_tmat_bersih_cm"], 10.0)
        self.assertIsNotNone(kej[1]["lag_tmat_jam"])

    def test_ekspor_excel_semua_varian_valid(self):
        conn = _buat_db()
        now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
        conn.execute("INSERT INTO station VALUES (?,?,?,?,?,?,?)", ("1", "THIP - 01", "Riau", "THIP", "THIP", "01", _iso(now)))
        for h in range(10):
            t_iso = _iso(now - timedelta(hours=9 - h))
            rain = 10.0 if h == 5 else 0.0
            tmat = -30.0 if h < 5 else -24.0
            soil = 65.0 if h < 5 else 72.0
            conn.execute(
                "INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, batt_soc, rtt_ms, uplink_mode, collected_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("1", t_iso, tmat, rain, soil, 80.0, 40.0, "gsm", t_iso),
            )

        lp = build_laporan_payload(conn, hari=1, sekarang=now)
        ap = build_analisis_payload(conn, hari=1, sekarang=now)

        wb_pt = load_workbook(BytesIO(xlsx_laporan_pt(
            lp["ringkasan_pt"],
            lp["ringkasan_global"],
            periode_label=lp["periode_label"],
            batas_kering_label=lp["batas_kering_label"],
            last_update=lp["last_update_eyd"],
            catatan_ambang=lp["catatan_ambang"],
        )))
        self.assertEqual(wb_pt.sheetnames, ["Ringkasan per PT"])
        ws_pt = wb_pt.active
        self.assertEqual(ws_pt.max_row, 5)  # pembaruan + header + 1 PT + total + catatan_ambang
        self.assertTrue(str(ws_pt["A1"].value).startswith("Pembaruan terakhir: "))
        self.assertTrue(str(ws_pt["A2"].fill.fgColor.rgb).endswith("A61414"))
        self.assertEqual(
            [c.value for c in ws_pt[2]],
            [
                "PT",
                "Area",
                "Alat",
                "Bermasalah",
                "Rata-rata\nTMAT",
                "Blok Kering\n(<40 cm)",
                "Rata-rata\nHujan 24 jam",
                "Kelembapan",
                "Ketersediaan\n24 jam",
            ],
        )
        self.assertEqual(ws_pt["A4"].value, "Total / Rata-rata")
        self.assertIn("A4:B4", {str(r) for r in ws_pt.merged_cells.ranges})
        self.assertEqual(ws_pt["A5"].value, lp["catatan_ambang"])
        self.assertIsInstance(ws_pt["E3"].value, (int, float))
        self.assertIsInstance(ws_pt["G3"].value, (int, float))
        self.assertIsInstance(ws_pt["H3"].value, (int, float))

        wb_alat = load_workbook(BytesIO(xlsx_laporan_alat(
            lp["detail_alat"],
            periode_label=lp["periode_label"],
            last_update=lp["last_update_eyd"],
        )))
        self.assertEqual(wb_alat.sheetnames, ["Detail per alat"])
        ws_alat = wb_alat.active
        self.assertTrue(str(ws_alat["A1"].value).startswith("Pembaruan terakhir: "))
        self.assertTrue(str(ws_alat["A2"].fill.fgColor.rgb).endswith("A61414"))
        headers_alat = [c.value for c in ws_alat[2]]
        self.assertEqual(len(headers_alat), 19)
        self.assertIn("Rata-rata\nTMAT", headers_alat)
        self.assertIn("Total Hujan\n24 jam", headers_alat)
        self.assertIn("Kelembapan", headers_alat)
        self.assertIn("Zona TMAT", headers_alat)

        wb_lengkap = load_workbook(BytesIO(xlsx_laporan_lengkap(
            lp["ringkasan_pt"],
            lp["detail_alat"],
            lp["ringkasan_global"],
            periode_label=lp["periode_label"],
            batas_kering_label=lp["batas_kering_label"],
            last_update=lp["last_update_eyd"],
            catatan_ambang=lp["catatan_ambang"],
            alat_bermasalah=lp["alat_bermasalah"],
        )))
        self.assertEqual(wb_lengkap.sheetnames, ["Ringkasan per PT", "Detail per alat", "Alat bermasalah"])
        for ws_name in wb_lengkap.sheetnames:
            ws_k = wb_lengkap[ws_name]
            self.assertTrue(str(ws_k["A1"].value).startswith("Pembaruan terakhir: "))
            self.assertTrue(str(ws_k["A2"].fill.fgColor.rgb).endswith("A61414"))
        self.assertEqual(wb_lengkap["Alat bermasalah"].max_column, 14)
        self.assertEqual(wb_lengkap["Alat bermasalah"]["E2"].value, "Uplink")
        self.assertEqual(wb_lengkap["Alat bermasalah"]["B3"].value, "Semua alat normal")

        wb_bermasalah = load_workbook(BytesIO(xlsx_laporan_lengkap(
            lp["ringkasan_pt"],
            lp["detail_alat"],
            lp["ringkasan_global"],
            periode_label=lp["periode_label"],
            batas_kering_label=lp["batas_kering_label"],
            last_update=lp["last_update_eyd"],
            catatan_ambang=lp["catatan_ambang"],
            alat_bermasalah=[{
                "name": "THIP - 01", "pt": "THIP", "region": "Riau",
                "uplink_label": "Starlink", "gangguan_kode": "tidak-kirim",
                "gangguan_label": "Tidak kirim", "durasi_teks": "2 hari 1 jam",
                "durasi_jam": 49.0, "kirim_terakhir_label": "24 Des 2026 pukul 10.00 WIB",
                "tmat_cm": -30.0, "zona_label": "Aman", "batt_soc": 80.0,
                "ketersediaan_pct": 50.0, "masalah_teks": "Tidak kirim",
            }],
        )))
        self.assertEqual(wb_bermasalah["Alat bermasalah"]["E3"].value, "Starlink")

        wb_ana = load_workbook(BytesIO(xlsx_analisis_ringkasan(ap["ringkasan_alat"])))
        self.assertEqual(wb_ana.sheetnames, ["Analisis sensor"])
        self.assertIn("Kesehatan sensor", [c.value for c in wb_ana.active[1]])

        wb_kej = load_workbook(BytesIO(xlsx_analisis_kejadian(ap["detail_aktif"]["kejadian"])))
        self.assertEqual(wb_kej.sheetnames, ["Kejadian hujan"])
        self.assertIn("Naik TMAT bersih cm", [c.value for c in wb_kej.active[1]])
        self.assertGreaterEqual(wb_kej.active.max_row, 2)
        conn.close()

    def test_rentang_kustom_dibatasi_90_hari(self):
        from laporan import MAX_RANGE_DAYS, rentang_efektif

        _awal_iso, _akhir_iso, dari_s, sampai_s, _jam_target = rentang_efektif(
            None, dari="2025-01-01", sampai="2026-12-31"
        )
        awal_dt = datetime.fromisoformat(dari_s)
        akhir_dt = datetime.fromisoformat(sampai_s)
        rentang_hari = (akhir_dt - awal_dt).days + 1
        self.assertLessEqual(rentang_hari, MAX_RANGE_DAYS)
        self.assertEqual(sampai_s, "2026-12-31")

    def test_netralisasi_rumus_excel(self):
        from ekspor import _aman_excel, _tulis_sheet
        from openpyxl import Workbook

        for berbahaya in ("=SUM(A1)", "+cmd|' /C calc'!A0", "-1+1", "@SUM(1)", "\t=1", "\r=1"):
            self.assertEqual(_aman_excel(berbahaya), "'" + berbahaya)

        self.assertEqual(_aman_excel("-"), "-")
        self.assertEqual(_aman_excel("–"), "–")
        self.assertEqual(_aman_excel(-42.5), -42.5)
        self.assertEqual(_aman_excel(12), 12)

        wb = Workbook()
        ws = wb.active
        _tulis_sheet(ws, [("Nama", 16, None), ("Nilai", 10, "0.0")], [["=1+1", -42.5], ["-", 0.0]])
        self.assertEqual(ws["A2"].value, "'=1+1")
        self.assertEqual(ws["B2"].value, -42.5)
        self.assertEqual(ws["A3"].value, "-")


if __name__ == "__main__":
    unittest.main()
