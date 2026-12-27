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
    build_analisis_payload,
    build_laporan_payload,
    deteksi_kejadian_hujan,
    kelas_ketersediaan,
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
        self.assertEqual(by_id["A"]["maks_delta_tmat_cm"], 8.0)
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
        self.assertIn("sensor hujan", by_id["C1"]["catatan_teks"].lower())
        self.assertEqual(by_id["C2"]["status"], "Curiga sensor")
        self.assertIn("datar", by_id["C2"]["catatan_teks"].lower())
        self.assertEqual(by_id["K1"]["status"], "Belum ada hujan")
        conn.close()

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

        wb_pt = load_workbook(BytesIO(xlsx_laporan_pt(lp["ringkasan_pt"], lp["ringkasan_global"])))
        self.assertEqual(wb_pt.sheetnames, ["Ringkasan per PT"])
        self.assertEqual(wb_pt.active.max_row, 3)  # header + 1 PT + total

        wb_alat = load_workbook(BytesIO(xlsx_laporan_alat(lp["detail_alat"])))
        self.assertEqual(wb_alat.sheetnames, ["Detail per alat"])

        wb_lengkap = load_workbook(BytesIO(xlsx_laporan_lengkap(lp["ringkasan_pt"], lp["detail_alat"], lp["ringkasan_global"])))
        self.assertEqual(wb_lengkap.sheetnames, ["Ringkasan per PT", "Detail per alat"])

        wb_ana = load_workbook(BytesIO(xlsx_analisis_ringkasan(ap["ringkasan_alat"])))
        self.assertEqual(wb_ana.sheetnames, ["Analisis sensor"])

        wb_kej = load_workbook(BytesIO(xlsx_analisis_kejadian(ap["detail_aktif"]["kejadian"])))
        self.assertEqual(wb_kej.sheetnames, ["Kejadian hujan"])
        self.assertGreaterEqual(wb_kej.active.max_row, 2)
        conn.close()


if __name__ == "__main__":
    unittest.main()
