from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import rkh_wa  # noqa: E402
from src.rkh_aturan import (  # noqa: E402
    WIB,
    bangun_pengingat_personal,
    bersih,
    hash_baris,
    hitung_progres,
    iso_date,
    libur_set,
    orang_sama,
    teks_pengingat_rekap,
    teks_rekap_status,
    tentukan_tanggal_target,
)
from src.rkh_sheets import (  # noqa: E402
    ambil_tab_sheet,
    ekstrak_spreadsheet_id,
    parse_rkh_sheets,
    pastikan_access_token,
    simpan_json_rahasia,
)
from src.wa_routes import (  # noqa: E402
    konfigurasi_rkh_personal,
    muat_wa_routes,
    normalisasi_no_wa,
    penerima_topik,
    valid_no_wa_id,
)


def _sample_tabs() -> dict[str, list[list]]:
    return {
        "Pengaturan": [
            ["Kunci", "Nilai", "Keterangan"],
            ["Nama area", "THIP", ""],
        ],
        "Referensi": [
            ["Kode", "Estate", "Wilayah", "Region", "Nama"],
            ["01", "KUT", "Wilayah 1", "Region 1", "Kebun KUT"],
            ["02", "PUL", "Wilayah 2", "Region 1", "Kebun PUL"],
        ],
        "Daftar Form": [
            ["Pilihan", "Kode", "Nama", "Sat", "Norma", "Grup", "Contoh", "PIC", "Jabatan", "Estate", "Wilayah"],
            ["Inspeksi", "4320-01", "Inspeksi", "m", 100, "4320", "", "Budi Santoso", "Asisten WM", "KUT", "Wilayah 1"],
            ["", "", "", "", "", "", "", "Citra Dewi", "Asisten WM", "PUL", "Wilayah 2"],
            ["", "", "", "", "", "", "", "Dedi Pratama", "Asisten WM KPP", "KPP", "KPP"],
            ["", "", "", "", "", "", "", "Rina Baru", "Asisten WM", "PUL", "Wilayah 2"],
            ["", "", "", "", "", "", "", "Siti Koord", "Koordinator WM", "Region 1", "Region 1"],
            ["", "", "", "", "", "", "", "Tono Krani", "Krani WM", "KUT", "Wilayah 1"],
        ],
        "Akses": [
            ["Nama", "Email", "Peran", "Lingkup", "Admin", "Kunci", "Verif", "Aktif mulai", "Wilayah induk", "TTD", "No WA"],
            ["Budi Santoso", "budi@example.com", "Asisten", "Wilayah 1", "Tidak", "", "Tidak", "", "", "", "081234567890"],
            ["Citra Dewi", "citra@example.com", "Asisten", "Wilayah 2", "Tidak", "", "Tidak", "", "", "", ""],
            ["Dedi Pratama", "dedi@example.com", "Asisten KPP", "KPP", "Tidak", "", "Tidak", "", "", "", "81298765432"],
            ["Rina Baru", "rina@example.com", "Asisten", "Wilayah 2", "Tidak", "", "Tidak", "15/01/2027", "", "", "081200001111"],
            ["Siti Koord", "siti@example.com", "Koordinator", "Region 1", "Ya", "", "Tidak", "", "Wilayah 1", "", "081233334444"],
            ["Eko Verif", "eko@example.com", "Manager", "Semua", "Ya", "", "Ya", "", "", "", "081255556666"],
        ],
        "Rekap Form Pemetaan": [
            ["C0", "C1", "C2", "Nama", "C4", "C5", "C6", "C7", "C8", "C9", "C10", "C11", "No WA"],
            ["", "", "", "Citra Dewi", "", "", "", "", "", "", "", "", "081377778888"],
        ],
        "Hari Libur": [
            ["Tanggal", "Keterangan", "Sumber", "Abaikan"],
            ["2026-12-31", "Cuti Bersama", "Manual", ""],
            ["2026-12-30", "Bukan libur", "Manual", "Ya"],
        ],
        "RKH Kerja": [
            ["Timestamp", "Tanggal", "Wilayah", "Kebun", "Asisten", "ID baris", "Kode", "Jenis kerja", "HK"],
            ["2026-12-30 08:00", "2026-12-30", "Wilayah 1", "KUT", "Budi Santoso", "RK1", "4320-01", "Inspeksi", 2],
            ["2026-12-30 08:10", "2026-12-30", "Wilayah 1", "KUT", "Budi Santoso", "RK2", "4320-01", "Patroli", 1],
            ["2026-12-30 09:00", "2026-12-30", "Wilayah 2", "PUL", "Citra Dewi", "RK3", "4320-01", "Inspeksi", 1],
        ],
        "RKH Project": [],
        "Real Kerja": [
            ["Timestamp", "Tanggal", "Wilayah", "Kebun", "Asisten", "ID baris RKH", "Kode", "Jenis kerja", "HK"],
            ["2026-12-30 14:00", "2026-12-30", "Wilayah 1", "KUT", "Budi Santoso", "RK1", "4320-01", "Inspeksi", 2],
            ["2026-12-30 14:30", "2026-12-30", "Wilayah 2", "PUL", "Citra Dewi", "RK3", "4320-01", "Inspeksi", 1],
        ],
        "Real Project": [],
        "Verifikasi": [
            ["Timestamp", "Tanggal", "Wilayah", "Asisten", "Data", "Diverifikasi oleh", "Email", "Peran"],
            ["2026-12-30 15:00", "2026-12-30", "Wilayah 2", "(semua)", "Realisasi", "Eko Verif", "eko@example.com", "Manager"],
        ],
        "Tanda Tangan": [],
        "RealisasiEmpty": [],
    }


class FakeResp:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class RkhSheetsAndAuthTest(unittest.TestCase):
    def test_parse_rkh_sheets_multi_area_and_urls(self):
        raw = (
            "THIP:1AbCdEfGhIjKlMnOpQrStUvWxYz, "
            "https://docs.google.com/spreadsheets/d/1ZxYwVuTsRqPoNmLkJiHgFeDcBa/edit#gid=0, "
            "SNT:https://docs.google.com/spreadsheets/d/1QAZXSWEDCVFRTGBNHYUJMKIOLP/edit"
        )
        hasil = parse_rkh_sheets(raw)
        self.assertEqual(
            hasil,
            [
                ("THIP", "1AbCdEfGhIjKlMnOpQrStUvWxYz"),
                ("", "1ZxYwVuTsRqPoNmLkJiHgFeDcBa"),
                ("SNT", "1QAZXSWEDCVFRTGBNHYUJMKIOLP"),
            ],
        )
        self.assertEqual(
            ekstrak_spreadsheet_id("1AbCdEfGhIjKlMnOpQrStUvWxYz"),
            "1AbCdEfGhIjKlMnOpQrStUvWxYz",
        )

    def test_oauth_refresh_and_invalid_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "google_oauth_token.json"
            simpan_json_rahasia(
                token_path,
                {
                    "access_token": "old-tok",
                    "refresh_token": "ref-tok",
                    "expires_at": 1000.0,
                    "client_id": "cid",
                    "client_secret": "csec",
                    "token_uri": "https://oauth2.googleapis.com/token",
                },
            )
            mode = stat.S_IMODE(token_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

            session = mock.Mock()
            session.post.return_value = FakeResp(
                200, {"access_token": "new-tok", "expires_in": 3600}
            )
            tok = pastikan_access_token(token_path, session=session, sekarang=2000.0)
            self.assertEqual(tok, "new-tok")
            saved = json.loads(token_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["access_token"], "new-tok")
            self.assertEqual(saved["expires_at"], 5600.0)

            # Still valid -> no HTTP refresh call
            session.post.reset_mock()
            tok2 = pastikan_access_token(token_path, session=session, sekarang=2100.0)
            self.assertEqual(tok2, "new-tok")
            session.post.assert_not_called()

            # Revoked token -> clear error without leaking client_secret
            session.post.return_value = FakeResp(400, {"error": "invalid_grant"})
            with self.assertRaises(RuntimeError) as ctx:
                pastikan_access_token(token_path, session=session, sekarang=9000.0)
            self.assertIn("invalid_grant", str(ctx.exception))
            self.assertNotIn("csec", str(ctx.exception))

    def test_ambil_tab_sheet_skips_missing_optional_tabs(self):
        session = mock.Mock()
        session.get.side_effect = [
            FakeResp(
                200,
                {
                    "properties": {"title": "Master RKH"},
                    "sheets": [
                        {"properties": {"title": "Referensi"}},
                        {"properties": {"title": "Akses"}},
                    ],
                },
            ),
            FakeResp(
                200,
                {
                    "valueRanges": [
                        {"values": [["Kode", "Estate"], ["01", "KUT"]]},
                        {"values": [["Nama"], ["Budi"]]},
                    ]
                },
            ),
        ]
        hasil = ambil_tab_sheet(
            "1AbCdEfGhIjKlMnOpQrStUvWxYz",
            "tok",
            tab_diinginkan=("Referensi", "Akses", "Hari Libur"),
            session=session,
            backoff=(),
        )
        self.assertEqual(len(hasil["Referensi"]), 2)
        self.assertEqual(len(hasil["Akses"]), 2)
        self.assertEqual(hasil["Hari Libur"], [])


class RkhAturanTest(unittest.TestCase):
    def test_date_bool_and_orang_sama(self):
        self.assertEqual(bersih(True), "TRUE")
        self.assertEqual(bersih(False), "FALSE")
        self.assertEqual(iso_date(True), "")
        self.assertEqual(iso_date(46386), "2026-12-30")
        self.assertEqual(iso_date("30/12/2026"), "2026-12-30")
        self.assertTrue(orang_sama("Joni Pembudi S", "Joni Pambudi S"))
        self.assertTrue(orang_sama("Budi", "Budi Santoso"))
        self.assertFalse(orang_sama("Budi Santoso", "Citra Dewi"))

    def test_working_day_and_saturday_shift_over_holiday(self):
        libur = libur_set(
            [
                {"_tgl": "2026-12-31", "Abaikan": ""},
                {"_tgl": "2026-12-30", "Abaikan": "Ya"},
                {"_tgl": "2027-01-04", "Abaikan": ""},
            ]
        )
        self.assertIn("2026-12-31", libur)
        self.assertNotIn("2026-12-30", libur)

        # Saturday 2027-01-02 15:00 WIB; Sun 01-03 + holiday Mon 01-04 -> RKH Tue 01-05
        sabtu = datetime(2027, 1, 2, 15, 0, tzinfo=WIB)
        target = tentukan_tanggal_target(sabtu, libur)
        self.assertTrue(target["hari_kerja"])
        self.assertEqual(target["iso_real"], "2027-01-02")
        self.assertEqual(target["iso_rkh"], "2027-01-05")

        # Sunday -> not working day
        minggu = datetime(2027, 1, 3, 15, 0, tzinfo=WIB)
        self.assertFalse(tentukan_tanggal_target(minggu, libur)["hari_kerja"])

        # Date math sanity
        self.assertEqual(date(2026, 12, 30).isoformat(), "2026-12-30")

    def test_hitung_progres_statuses_md5_and_messages(self):
        tabs = _sample_tabs()
        # Add Koordinator TTD with exact matching MD5 kode_isi for RKH Wilayah 1 (2026-12-30)
        rk_rows = [
            {"Tanggal": "2026-12-30", "Kebun": "KUT", "Asisten": "Budi Santoso", "Kode": "4320-01", "Jenis kerja": "Inspeksi"},
            {"Tanggal": "2026-12-30", "Kebun": "KUT", "Asisten": "Budi Santoso", "Kode": "4320-01", "Jenis kerja": "Patroli"},
        ]
        kode = hash_baris(rk_rows)
        tabs["Tanda Tangan"] = [
            ["Timestamp", "ID", "Tanggal", "Data", "Peran", "Unit", "Asisten", "Nama", "Jabatan", "Email", "Kode"],
            ["2026-12-30 10:00", "Q1", "2026-12-30", "RKH", "Koordinator", "Wilayah 1", "", "Siti Koord", "Koordinator", "siti@example.com", kode],
        ]
        # Morning 10:00 -> iso_rkh = 2026-12-30, iso_real = 2026-12-30
        sekarang = datetime(2026, 12, 30, 10, 0, tzinfo=WIB)
        progres = hitung_progres(tabs, sekarang)
        self.assertEqual(progres["area"], "THIP")
        self.assertEqual(progres["iso_rkh"], "2026-12-30")
        self.assertEqual(progres["iso_real"], "2026-12-30")

        rkh_by_unit = {u["unit"]: u for u in progres["rkh"]}
        real_by_unit = {u["unit"]: u for u in progres["real"]}
        self.assertEqual(rkh_by_unit["Wilayah 1"]["status"], "Terkirim")
        self.assertEqual(rkh_by_unit["Wilayah 1"]["koord"], "Siti Koord")
        self.assertEqual(rkh_by_unit["Wilayah 2"]["status"], "Terkirim")
        self.assertEqual(rkh_by_unit["KPP"]["status"], "Belum")

        # Realisasi Wil 1 only has 1/2 ID baris RKH -> Sebagian
        self.assertEqual(real_by_unit["Wilayah 1"]["status"], "Sebagian")
        self.assertEqual(real_by_unit["Wilayah 2"]["status"], "Diverifikasi")
        self.assertEqual(real_by_unit["KPP"]["status"], "Belum")

        # Rina Baru has Aktif mulai 15/01/2027 -> excluded on 2026-12-30
        w2_names = [p["nama"] for p in rkh_by_unit["Wilayah 2"]["pics"]]
        self.assertIn("Citra Dewi", w2_names)
        self.assertNotIn("Rina Baru", w2_names)
        # Citra Dewi falls back to Rekap Form Pemetaan No WA
        citra = next(p for p in rkh_by_unit["Wilayah 2"]["pics"] if p["nama"] == "Citra Dewi")
        self.assertEqual(citra["no_wa"], "6281377778888")

        # Personal reminder combines Realisasi + RKH KPP into 1 bubble for Dedi
        kirim, tanpa_wa = bangun_pengingat_personal(progres)
        self.assertEqual(tanpa_wa, [])
        self.assertEqual(len(kirim), 1)
        self.assertEqual(kirim[0]["nomor"], "6281298765432")
        self.assertIn("Realisasi KPP (30/12/2026)", kirim[0]["teks"])
        self.assertIn("RKH KPP (30/12/2026)", kirim[0]["teks"])

        rekap_ingat = teks_pengingat_rekap(progres, tanpa_wa)
        self.assertIn("KPP (Dedi)", rekap_ingat)

        rekap = teks_rekap_status(progres, sekarang)
        self.assertIn("*Status RKH & Realisasi WM THIP*", rekap)
        self.assertIn("Wil 2", rekap)
        self.assertIn("Diverifikasi: Wil 2", rekap)

    def test_verifikasi_v632_and_batal(self):
        tabs = _sample_tabs()
        tabs["Tanda Tangan"] = [
            ["Timestamp", "ID", "Tanggal", "Data", "Peran", "Unit", "Asisten", "Nama", "Jabatan", "Email", "Kode"],
            ["2026-12-30 14:40", "Q9", "2026-12-30", "Realisasi", "Verifikator", "Wilayah 2", "", "Eko Verif", "Manager", "eko@example.com", "AAAA"],
        ]
        # Edit after verification -> still Diverifikasi (v6.3.2 rule)
        tabs["Real Kerja"].append(
            ["2026-12-30 15:30", "2026-12-30", "Wilayah 2", "PUL", "Citra Dewi", "RK3", "4320-01", "Inspeksi", 2]
        )
        p1 = hitung_progres(tabs, datetime(2026, 12, 30, 11, 0, tzinfo=WIB))
        w2_1 = next(u for u in p1["real"] if u["unit"] == "Wilayah 2")
        self.assertEqual(w2_1["status"], "Diverifikasi")

        # Cancel verification -> drops back to Terkirim
        tabs["Verifikasi"].append(
            ["2026-12-30 16:00", "2026-12-30", "Wilayah 2", "(semua)", "Realisasi", "Eko Verif", "eko@example.com", "Batal: koreksi"]
        )
        p2 = hitung_progres(tabs, datetime(2026, 12, 30, 11, 0, tzinfo=WIB))
        w2_2 = next(u for u in p2["real"] if u["unit"] == "Wilayah 2")
        self.assertEqual(w2_2["status"], "Terkirim")


class WaRoutesAndDedupTest(unittest.TestCase):
    def test_phone_and_routes_helpers(self):
        self.assertEqual(normalisasi_no_wa("0812-3456-7890"), "6281234567890")
        self.assertEqual(normalisasi_no_wa("8123456789"), "628123456789")
        self.assertTrue(valid_no_wa_id("6281234567890"))
        self.assertFalse(valid_no_wa_id("6221123456"))

        routes = {
            "recipients": [
                {
                    "id": "r1",
                    "name": "A",
                    "phone": "081211112222",
                    "enabled": True,
                    "subscriptions": [{"appId": "tmat", "topicId": "laporan_harian", "filters": ["THIP"]}],
                },
                {
                    "id": "r2",
                    "name": "B",
                    "phone": "081233334444",
                    "enabled": True,
                    "subscriptions": [{"appId": "tmat", "topicId": "laporan_harian", "filters": []}],
                },
                {
                    "id": "r3",
                    "name": "C",
                    "phone": "081255556666",
                    "enabled": False,
                    "subscriptions": [{"appId": "tmat", "topicId": "laporan_harian", "filters": []}],
                },
            ],
            "rkhPersonal": {"mode": "override", "overridePhone": "081299990000", "areas": ["thip"], "exclude": ["Budi"]},
        }
        self.assertEqual([r["phone"] for r in penerima_topik(routes, "tmat", "laporan_harian", "thip")], ["6281211112222", "6281233334444"])
        self.assertEqual([r["phone"] for r in penerima_topik(routes, "tmat", "laporan_harian", "JJP")], ["6281233334444"])

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RKH_WA_OVERRIDE_NOMOR", None)
            cfg = konfigurasi_rkh_personal(routes)
            self.assertEqual(cfg["mode"], "override")
            self.assertEqual(cfg["overridePhone"], "6281299990000")
            self.assertEqual(cfg["areas"], ["THIP"])

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            real = t / "real.json"
            real.write_text("{}", encoding="utf-8")
            link = t / "wa-routes.json"
            link.symlink_to(real)
            with self.assertRaises(ValueError):
                muat_wa_routes(link)

    def test_susun_antrean_dedup_override_and_test_mode(self):
        tabs = _sample_tabs()
        sekarang = datetime(2026, 12, 30, 10, 0, tzinfo=WIB)
        progres = hitung_progres(tabs, sekarang)
        routes = {
            "recipients": [
                {
                    "id": "adm",
                    "name": "Admin",
                    "phone": "6281200009999",
                    "enabled": True,
                    "subscriptions": [
                        {"appId": "rkh", "topicId": "pengingat_rekap", "filters": ["THIP"]},
                        {"appId": "rkh", "topicId": "rekap_status", "filters": []},
                    ],
                }
            ],
            "rkhPersonal": {"mode": "live", "overridePhone": "", "areas": [], "exclude": []},
        }
        with tempfile.TemporaryDirectory() as tmp:
            conn = rkh_wa._buka_db(Path(tmp) / "rkh_wa.db")
            try:
                q1 = rkh_wa.susun_antrean([progres], "pengingat", "1500", sekarang, routes, conn)
                self.assertEqual({x["jenis"] for x in q1}, {"pengingat_personal", "pengingat_rekap"})
                # Simulate sent for first item
                first = q1[0]
                conn.execute(
                    "INSERT INTO rkh_wa_log VALUES (?,?,?,?,?,?,?,?)",
                    (first["area"], first["jenis"], first["slot"], first["target_key"], first["iso_rkh"], first["iso_real"], first["hash"], "2026-12-30T15:00:00+07:00"),
                )
                conn.commit()
                q2 = rkh_wa.susun_antrean([progres], "pengingat", "1500", sekarang, routes, conn)
                self.assertEqual(len(q2), len(q1) - 1)

                # Test mode targets only test phone and sets no_state
                qt = rkh_wa.susun_antrean(
                    [progres],
                    "pengingat",
                    "test",
                    sekarang,
                    routes,
                    conn,
                    test_nomor="081288887777",
                    test_topic="pengingat_rekap",
                )
                self.assertEqual(len(qt), 1)
                self.assertEqual(qt[0]["nomor"], "6281288887777")
                self.assertTrue(qt[0]["no_state"])
                self.assertIn("[TEST]", qt[0]["teks"])
            finally:
                conn.close()


@unittest.skipUnless(shutil.which("bash") and shutil.which("flock"), "bash/flock tidak tersedia")
class KirimWaRkhScriptTest(unittest.TestCase):
    def test_kirim_wa_rkh_dry_and_send(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            mock_py = t / "mock_rkh_wa.py"
            log = t / "calls.log"
            mock_py.write_text(
                f"""#!/usr/bin/env python3
import json, sys
if sys.argv[1] == "rencanakan":
    print(json.dumps([{{
        "area": "THIP",
        "jenis": "rekap_status",
        "slot": "2026-12-30:1715",
        "target_key": "6281234567890",
        "nomor": "6281234567890",
        "nama": "Admin",
        "iso_rkh": "2026-12-31",
        "iso_real": "2026-12-30",
        "hash": "abc123",
        "no_state": False,
        "teks": "Halo rekap RKH"
    }}]))
elif sys.argv[1] == "catat-terkirim":
    with open("{log}", "a", encoding="utf-8") as f:
        f.write("STATE " + " ".join(sys.argv[2:]) + "\\n")
""",
                encoding="utf-8",
            )
            mock_hermes = t / "hermes"
            mock_hermes.write_text(
                f"""#!/usr/bin/env bash
PAYLOAD="$(cat)"
echo "HERMES $* :: $PAYLOAD" >> "{log}"
echo '{{"success": true}}'
""",
                encoding="utf-8",
            )
            mock_hermes.chmod(0o755)
            base_env = {
                **os.environ,
                "RKH_DIR": str(PROJECT_ROOT),
                "PY": sys.executable,
                "RKH_WA_SCRIPT": str(mock_py),
                "HERMES": str(mock_hermes),
                "RKH_WA_JEDA": "0",
                "RKH_WA_RETRY_JEDA": "0",
                "RKH_LOCK_FILE": str(t / "rkh.lock"),
            }
            # Dry run
            rd = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa_rkh.sh"), "rekap", "--slot", "1715"],
                env={**base_env, "RKH_WA_DRY": "1"},
                capture_output=True,
                text=True,
            )
            self.assertEqual(rd.returncode, 0, msg=rd.stderr)
            self.assertIn("Halo rekap RKH", rd.stdout)
            self.assertFalse(log.exists())

            # Real send
            rs = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa_rkh.sh"), "rekap", "--slot", "1715"],
                env={**base_env, "RKH_WA_DRY": "0"},
                capture_output=True,
                text=True,
            )
            self.assertEqual(rs.returncode, 0, msg=rs.stderr)
            logged = log.read_text(encoding="utf-8")
            self.assertIn("HERMES send --to whatsapp:6281234567890 --json :: Halo rekap RKH", logged)
            self.assertIn("STATE --area THIP --jenis rekap_status", logged)


if __name__ == "__main__":
    unittest.main()
