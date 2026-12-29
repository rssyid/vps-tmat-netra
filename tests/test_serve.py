from __future__ import annotations

import gzip
import json
import re
import sqlite3
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from openpyxl import load_workbook

from archive_hourly import SCHEMA
from ekspor import xlsx_matriks, xlsx_stasiun
from serve import (
    PEMISAH_WA,
    WIB,
    Handler,
    build_matriks_payload,
    build_stasiun_payload,
    daftar_perlu_dicek,
    halaman_matriks,
    halaman_stasiun,
    indikator_perhatian,
    label_jam,
    masalah_alat,
    muat_aturan,
    muat_stasiun,
    open_db,
    render_dashboard_overlays,
    rentang_hari,
    status_baterai,
    status_pengiriman,
    status_sinyal,
    teks_info,
    teks_ringkasan,
    teks_whatsapp,
)

SEKARANG = datetime(2026, 12, 23, 16, 10, tzinfo=timezone.utc)
AWAL_JAM = "2026-12-23T15:00:00Z"


def jam_mundur(jam: int) -> str:
    return (SEKARANG - timedelta(hours=jam)).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_json_scripts(markup: str) -> str:
    return re.sub(
        r'<script[^>]*type="application/json"[^>]*>.*?</script>',
        "",
        markup,
        flags=re.DOTALL,
    )


class StatusTest(unittest.TestCase):
    def test_ambang_status(self):
        self.assertEqual(status_pengiriman(jam_mundur(3), SEKARANG)[0], "Aktif")
        self.assertEqual(status_pengiriman(jam_mundur(4), SEKARANG)[0], "Terlambat")
        self.assertEqual(status_pengiriman(jam_mundur(24), SEKARANG)[0], "Terlambat")
        self.assertEqual(status_pengiriman(jam_mundur(25), SEKARANG)[0], "Tidak kirim")

    def test_ambang_baterai_dan_sinyal(self):
        self.assertEqual(status_baterai(20.0)[0], "Lemah")
        self.assertEqual(status_baterai(30.0)[0], "Lemah")
        self.assertEqual(status_baterai(31.0)[0], "Waspada")
        self.assertEqual(status_baterai(40.0)[0], "Waspada")
        self.assertEqual(status_baterai(80.0)[0], "Normal")
        self.assertEqual(status_baterai(None)[0], "–")
        self.assertEqual(status_sinyal(90.0)[0], "Baik")
        self.assertEqual(status_sinyal(300.0)[0], "Waspada")
        self.assertEqual(status_sinyal(900.0)[0], "Lemah")
        self.assertEqual(status_sinyal(None)[0], "–")

    def test_tanpa_data_dan_durasi(self):
        status, lama, kelas = status_pengiriman(None, SEKARANG)
        self.assertEqual((status, kelas), ("Tidak ada data", "s-tidak"))
        self.assertEqual(status_pengiriman(jam_mundur(50), SEKARANG)[1], "2 hari")
        self.assertEqual(status_pengiriman(jam_mundur(6), SEKARANG)[1], "6 jam")


class HalamanTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        for imei, nama, pt, region in (
            ("111", "BAS - A07", "BAS", "Kalbar"),
            ("222", "THIP - BEL-49", "THIP", "Riau"),
        ):
            self.conn.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                (imei, nama, region, pt, pt, "A07", AWAL_JAM),
            )
        baris = [
            ("111", AWAL_JAM, -36.6, 0.0, 20.0, None, None, 9, AWAL_JAM, 68.0, 12.98, -0.2, 27.1, 44.0, "gsm")
        ]
        for i in range(1, 24):
            jam = (SEKARANG - timedelta(hours=i + 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            baris.append(
                ("111", jam, -30.0 - i, 0.0, 20.0, None, None, 9, AWAL_JAM, 68.0, 12.98, -0.2, 27.1, 44.0, "gsm")
            )
        baris.append(
            ("222", "2026-12-18T03:00:00Z", -44.9, 0.0, 20.0, None, None, 0, AWAL_JAM, 12.0, 11.9, -0.4, 31.0, 900.0, "starlink")
        )
        self.conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon,
               sat, collected_at, batt_soc, batt_v, batt_cur, batt_temp, rtt_ms, uplink_mode)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            baris,
        )

    def tearDown(self):
        self.conn.close()

    def test_matriks_punya_status_dan_caption(self):
        isi, sub, judul = halaman_matriks(self.conn, "", "", False, SEKARANG)
        self.assertIn('scope="col"', isi)
        self.assertIn('<caption id="tabel-matriks-caption">', isi)
        self.assertIn("Tidak kirim", isi)
        self.assertIn("Perlu dicek", isi)
        self.assertIn("cm, nilai terakhir", isi)
        self.assertEqual(judul, "Arsip TMAT per jam")
        self.assertNotIn("—", strip_json_scripts(isi))

    def test_matriks_punya_kolom_baterai_dan_jaringan(self):
        isi, sub, _ = halaman_matriks(self.conn, "", "", False, SEKARANG)
        self.assertIn(">Baterai</th>", isi)
        self.assertIn(">Jaringan</th>", isi)
        self.assertIn("68%", isi)
        self.assertIn("44 ms", isi)
        self.assertIn("900 ms", isi)

    def test_perlu_dicek_memuat_baterai_lemah(self):
        isi, _, _ = halaman_matriks(self.conn, "", "", False, SEKARANG)
        # Baterai lemah masuk Perlu dicek, sedangkan Sinyal lemah hanya di indikator perhatian tabel
        perlu_start = isi.index('id="list-perlu-dicek"')
        perlu_end = isi.index("</section>", perlu_start)
        blok_perlu = isi[perlu_start:perlu_end]
        self.assertIn("Baterai lemah 12%", blok_perlu)
        self.assertNotIn("Sinyal lemah", blok_perlu)
        # Tetap terlihat di tabel dasbor sebagai lencana perhatian
        self.assertIn("Sinyal lemah 900 ms", isi)
        st222 = [s for s in muat_stasiun(self.conn) if s["imei"] == "222"][0]
        masalah_teks = [m[0] for m in masalah_alat(self.conn, st222, SEKARANG)]
        perhatian_teks = [p[0] for p in indikator_perhatian(self.conn, st222)]
        self.assertTrue(any("Baterai lemah 12%" in t for t in masalah_teks))
        self.assertFalse(any("Sinyal lemah" in t for t in masalah_teks))
        self.assertEqual(perhatian_teks, ["Sinyal lemah 900 ms"])

    def test_filter_area(self):
        isi, sub, _ = halaman_matriks(self.conn, "Riau", "", False, SEKARANG)
        isi_ui = strip_json_scripts(isi)
        self.assertIn("THIP - BEL-49", isi_ui)
        self.assertNotIn("BAS - A07", isi_ui)
        self.assertIn("1 alat", sub)
        isi, _, _ = halaman_matriks(self.conn, "Kalbar", "", False, SEKARANG)
        isi_ui = strip_json_scripts(isi)
        self.assertIn("BAS - A07", isi_ui)
        self.assertNotIn("THIP - BEL-49", isi_ui)

    def test_waktu_muncul_di_perlu_dicek(self):
        isi, _, _ = halaman_matriks(self.conn, "", "", False, SEKARANG)
        self.assertIn("<time>", isi)
        self.assertIn("18 Desember 2026 pukul 10.00 WIB", isi)

    def test_filter_masalah_dan_hitungan(self):
        isi, sub, _ = halaman_matriks(self.conn, "", "", True, SEKARANG)
        isi_ui = strip_json_scripts(isi)
        self.assertIn("THIP - BEL-49", isi_ui)
        self.assertNotIn("BAS - A07", isi_ui)
        self.assertIn("1 alat", sub)

    def test_urut_dan_halaman(self):
        isi, _, _ = halaman_stasiun(
            self.conn, "111", "", "", SEKARANG, urut="tmat", arah="asc", hal=1, per=25
        )
        self.assertIn("urut=tmat&amp;arah=asc", isi)
        self.assertIn("Halaman 1 dari 1", isi)

    def test_rentang_tanggal_default_14_hari(self):
        dari_iso, sampai_iso, dari_s, sampai_s = rentang_hari("", "")
        self.assertLess(dari_iso, sampai_iso)
        self.assertEqual(sampai_s, datetime.now(WIB).date().isoformat())

    def test_excel_stasiun_dan_matriks(self):
        data = xlsx_stasiun(self.conn, "111", "2020-01-01T00:00:00Z", "2030-01-01T00:00:00Z")
        self.assertTrue(data.startswith(b"PK"))
        wb = load_workbook(BytesIO(data))
        ws = wb.active
        self.assertEqual(ws["A1"].value, "Waktu (WIB)")
        self.assertGreater(ws.max_row, 2)
        data = xlsx_matriks(
            [AWAL_JAM],
            [("A", "111", "BAS", "Kalbar", "GSM", "Aktif", "-", -30.0, 68.0, 44.0, -30.0)],
        )
        self.assertTrue(data.startswith(b"PK"))

    def test_detail_alat_mati_menyebut_sejak_kapan(self):
        isi, sub, judul = halaman_stasiun(self.conn, "222", "", "", SEKARANG)
        self.assertIn("Tidak kirim", isi)
        self.assertIn("5 hari", isi)
        self.assertIn("Netra360", isi)
        self.assertIn("THIP", judul)
        self.assertNotIn("—", strip_json_scripts(isi))

    def test_teks_ringkasan_menu(self):
        teks = teks_ringkasan(self.conn, muat_stasiun(self.conn), SEKARANG)
        self.assertIn("23 Desember 2026 pukul 23.10 WIB", teks)
        self.assertIn("Dari 2 alat, 1 perlu dicek dan 1 aman:", teks)
        self.assertIn("• Tidak kirim data: 1 alat", teks)
        self.assertIn("• Baterai lemah (30% ke bawah): 1 alat", teks)
        self.assertIn("• *Riau*: 1 alat, 1 perlu dicek", teks)
        self.assertIn("  - PT THIP: 1 dari 1 alat", teks)
        self.assertIn("• *Kalbar*: 1 alat, semua aman", teks)

    def test_teks_info_menu(self):
        teks = teks_info(self.conn, SEKARANG)
        self.assertIn("ℹ️ *Info data TMAT*", teks)
        self.assertIn("23 Desember 2026 pukul 23.10 WIB", teks)
        self.assertIn("• Data terbaru: 23/12/26 22.00 WIB", teks)
        self.assertIn("• Jumlah alat terdaftar: 2 alat di 2 PT", teks)
        self.assertNotIn("Pembaruan arsip terakhir", teks)
        self.conn.execute(
            "INSERT INTO run VALUES (?,?,?,?,?,?)",
            (AWAL_JAM, "2026-12-23T12:00:00Z", AWAL_JAM, "ok", 1, None),
        )
        teks = teks_info(self.conn)
        self.assertIn(
            "• Pembaruan arsip terakhir: 23/12/26 22.00 WIB (berhasil, 1 catatan)", teks
        )

    def test_detail_alat_hidup_punya_grafik_dan_metrik(self):
        isi, sub, _ = halaman_stasiun(self.conn, "111", "", "", SEKARANG)
        self.assertIn('id="grafik-tmat"', isi)
        self.assertIn('id="data-grafik"', isi)
        self.assertIn('id="meta-grafik"', isi)
        self.assertIn('id="grafik-tabs"', isi)
        self.assertIn("Terakhir kirim", isi)
        self.assertIn("Aktif", isi)
        self.assertIn("Kelembapan tanah (%)", isi)
        self.assertIn("Kembalikan tampilan", isi)
        self.assertNotIn("Reset zoom", isi)
        self.assertNotIn("Kelembaban", isi)

    def test_matriks_punya_pita_24_jam_dan_bahasa_polos(self):
        isi, _, _ = halaman_matriks(self.conn, "", "", False, SEKARANG)
        self.assertIn('class="pita-24"', isi)
        self.assertIn('data-label="Jaringan"', isi)
        self.assertIn("Salin teks WhatsApp", isi)
        self.assertNotIn("Copy untuk WhatsApp", isi)
        self.assertIn("hujan 24 jam", isi.lower())
        self.assertIn("zona kering", isi.lower())
        self.assertIn("overview-grid", isi)
        self.assertIn("stacked-bar", isi)
        self.assertIn('id="data-matriks"', isi)

    def test_teks_wa_pisah_kategori_dan_pt(self):
        stasiun = muat_stasiun(self.conn)
        daftar = daftar_perlu_dicek(self.conn, stasiun, SEKARANG, "", "")
        upload = teks_whatsapp(daftar, 1, "", "THIP", SEKARANG, "tidak-upload")
        self.assertIn("📵 *TMAT tidak kirim data — PT THIP*", upload)
        self.assertIn("Dari 1 alat di PT THIP, 1 alat tidak kirim data.", upload)
        self.assertIn(PEMISAH_WA, upload)
        self.assertIn("Tidak kirim data (1 alat)", upload)
        self.assertIn("Tidak kirim", upload)
        self.assertNotIn("Baterai", upload)
        self.assertNotIn("Sinyal", upload)
        baterai = teks_whatsapp(daftar, 1, "", "THIP", SEKARANG, "baterai")
        self.assertIn("🔋 *TMAT baterai lemah — PT THIP*", baterai)
        self.assertIn("Dari 1 alat di PT THIP, 1 alat baterai lemah (30% ke bawah).", baterai)
        self.assertIn(PEMISAH_WA, baterai)
        self.assertIn("Baterai lemah (1 alat)", baterai)
        self.assertIn("Baterai 12%, lemah sejak", baterai)
        self.assertNotIn("Tidak kirim", baterai)
        gabungan = teks_whatsapp(daftar, 2, "", "", SEKARANG)
        self.assertIn("⚠️ *Laporan TMAT — semua PT*", gabungan)
        self.assertIn("Dari 2 alat, 1 alat perlu dicek:", gabungan)
        self.assertIn(PEMISAH_WA, gabungan)
        self.assertIn("Tidak kirim data (1 alat)", gabungan)
        self.assertIn("Baterai lemah (1 alat)", gabungan)
        self.assertNotIn("Sinyal", gabungan)
        self.assertNotIn("Baterai waspada", gabungan)
        lain = [d for d in daftar if d["s"]["pt"] == "BAS"]
        self.assertEqual(teks_whatsapp(lain, 1, "", "BAS", SEKARANG, "baterai"), "")
        self.assertEqual(teks_whatsapp([], 1, "", "BAS", SEKARANG, "tidak-upload"), "")

    def test_regresi_tab_wa_in_memory(self):
        overlays = render_dashboard_overlays()
        tab_keys = re.findall(r'data-wa-kat="([^"]+)"', overlays)
        self.assertEqual(tab_keys, ["semua", "tidak_upload", "baterai"])
        self.assertIn("Tidak kirim data", overlays)
        self.assertNotIn("—", overlays)
        payload = build_matriks_payload(self.conn, SEKARANG)
        paket = payload["paket_wa"]
        for key in tab_keys:
            self.assertIn(key, paket)
            for item in paket["per_pt"]:
                self.assertIn(key, item)
        self.assertTrue(paket["tidak_upload"])
        self.assertIn("THIP - BEL-49", paket["tidak_upload"])
        self.assertEqual(len(paket["per_pt"]), 1)
        self.assertEqual(paket["per_pt"][0]["pt"], "THIP")
        self.assertEqual(paket["per_pt"][0]["jumlah_perlu"], 1)

    def test_baterai_waspada_catat_sejak_turun_ke_50(self):
        self.conn.execute(
            "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
            ("333", "GAN - B01", "Kalbar", "GAN", "GAN", "B01", AWAL_JAM),
        )
        t_ok = jam_mundur(3)
        t_mulai = jam_mundur(2)
        t_akhir = jam_mundur(1)
        self.conn.executemany(
            """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon,
               sat, collected_at, batt_soc, batt_v, batt_cur, batt_temp, rtt_ms, uplink_mode)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                ("333", t_ok, -25.0, 0.0, 40.0, None, None, 8, AWAL_JAM, 62.0, 12.8, 0.0, 27.0, 60.0, "gsm"),
                ("333", t_mulai, -26.0, 0.0, 40.0, None, None, 8, AWAL_JAM, 45.0, 12.5, -0.1, 27.0, 60.0, "gsm"),
                ("333", t_akhir, -27.0, 0.0, 40.0, None, None, 8, AWAL_JAM, 42.0, 12.4, -0.1, 27.0, 60.0, "gsm"),
            ],
        )
        st = [s for s in muat_stasiun(self.conn) if s["imei"] == "333"][0]
        # Baterai waspada bukan bagian dari masalah_alat / Perlu dicek / WA
        self.assertEqual(masalah_alat(self.conn, st, SEKARANG), [])
        # Tetap dicatat sejak turun ke <= 50% di indikator_perhatian
        perhatian = indikator_perhatian(self.conn, st)
        self.assertEqual(len(perhatian), 1)
        self.assertEqual(perhatian[0][0], "Baterai waspada 42%")
        self.assertEqual(perhatian[0][4], t_mulai)
        # Muncul di payload JSON sebagai perhatian, bukan perlu_dicek
        payload = build_matriks_payload(self.conn, SEKARANG)
        s333 = next(x for x in payload["stations"] if x["imei"] == "333")
        self.assertFalse(s333["perlu_dicek"])
        self.assertEqual(s333["perhatian"][0]["teks"], "Baterai waspada 42%")
        self.assertEqual(s333["perhatian"][0]["jenis"], "baterai-waspada")
        self.assertNotIn("GAN - B01", payload["paket_wa"]["semua"])

    def test_script_embed_escapes_closing_tag(self):
        self.conn.execute(
            "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
            ("999", "PT </script> Uji", "Kalbar", "UJI", "UJI", "X1", AWAL_JAM),
        )
        isi, _, _ = halaman_matriks(self.conn, "", "", False, SEKARANG)
        m = re.search(
            r'<script id="data-matriks" type="application/json">(.*?)</script>',
            isi,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(m)
        self.assertNotIn("</script>", m.group(1))
        parsed = json.loads(m.group(1))
        self.assertTrue(any(s["name"] == "PT </script> Uji" for s in parsed["stations"]))


class ServerHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_path = PROJECT_ROOT / "contoh" / "tmat.db"
        cls.prev_db = Handler.db_path
        Handler.db_path = cls.db_path
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        Handler.db_path = cls.prev_db

    def _get(self, path: str, headers: dict[str, str] | None = None):
        req = Request(f"http://127.0.0.1:{self.port}{path}", headers=headers or {})
        with urlopen(req, timeout=10) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            return resp.status, resp.headers, raw.decode("utf-8")

    def test_dashboard_ssr_markers_and_no_em_dash(self):
        status, headers, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        for marker in (
            'class="sidebar"',
            'class="overview-grid"',
            'class="stacked-bar"',
            'id="data-matriks"',
            'id="station-drawer"',
            'id="wa-modal"',
            'id="cmd-dialog"',
            'id="matriks-tip"',
            'rel="icon" type="image/svg+xml" href="data:image/svg+xml,',
            "/assets/app.css?v=",
            "/assets/dashboard.js?v=",
        ):
            self.assertIn(marker, body)
        self.assertNotIn("—", strip_json_scripts(body))

    def test_api_matriks_json_and_gzip(self):
        status, headers, body = self._get(
            "/api/matriks.json", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertEqual(headers.get("Content-Encoding"), "gzip")
        data = json.loads(body)
        for key in (
            "generated_at",
            "generated_label",
            "latest_hour",
            "latest_label",
            "aturan",
            "jam",
            "jam_labels",
            "area_list",
            "pt_list",
            "stations",
            "paket_wa",
        ):
            self.assertIn(key, data)
        self.assertEqual(len(data["stations"]), 57)

    def test_api_stasiun_json_and_404(self):
        _, _, body = self._get("/api/matriks.json")
        imei = json.loads(body)["stations"][0]["imei"]
        status, headers, sbody = self._get(f"/api/stasiun/{imei}.json?hari=3")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        sdata = json.loads(sbody)
        for key in ("station", "status", "aturan", "rentang", "terakhir", "masalah", "perhatian", "rows"):
            self.assertIn(key, sdata)
        self.assertEqual(sdata["station"]["imei"], imei)
        if sdata["rows"]:
            self.assertEqual(len(sdata["rows"][0]), 10)

        with self.assertRaises(HTTPError) as ctx:
            self._get("/api/stasiun/TIDAK-ADA-999.json")
        self.assertEqual(ctx.exception.code, 404)
        err_body = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertIn("error", err_body)

    def test_halaman_stasiun_ssr_markers_and_assets(self):
        _, _, body = self._get("/api/matriks.json")
        imei = json.loads(body)["stations"][0]["imei"]
        status, _, page = self._get(f"/stasiun/{imei}")
        self.assertEqual(status, 200)
        for marker in (
            'class="sidebar"',
            'class="sorot-grid"',
            'id="grafik-tabs"',
            'id="data-grafik"',
            'id="meta-grafik"',
            'id="tabel-jam"',
            "/assets/app.css?v=",
            "/assets/grafik.js?v=",
            "/assets/dashboard.js?v=",
        ):
            self.assertIn(marker, page)
        self.assertNotIn("—", strip_json_scripts(page))

        for path, mime in (
            ("/assets/app.css", "text/css"),
            ("/assets/dashboard.js", "application/javascript"),
            ("/assets/grafik.js", "application/javascript"),
        ):
            st, hdrs, _ = self._get(path)
            self.assertEqual(st, 200)
            self.assertIn(mime, hdrs.get("Content-Type", ""))
            self.assertEqual(hdrs.get("Cache-Control"), "public, max-age=86400")

    def test_parity_contoh_db_web_ringkasan_wa(self):
        conn = open_db(self.db_path)
        try:
            aturan = muat_aturan()
            stasiun = muat_stasiun(conn)
            latest = conn.execute("SELECT MAX(hour_iso) AS h FROM reading").fetchone()["h"]
            ref_time = datetime.strptime(latest, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            ) + timedelta(minutes=10)
            payload = build_matriks_payload(conn, ref_time, aturan)
            perlu_web = {s["name"] for s in payload["stations"] if s["perlu_dicek"]}
            perlu_aturan = {
                d["s"]["name"]
                for d in daftar_perlu_dicek(conn, stasiun, ref_time, "", "", aturan)
            }
            ringkasan = teks_ringkasan(conn, stasiun, ref_time, aturan)
            paket = payload["paket_wa"]
            wa_semua = paket["semua"]

            self.assertEqual(perlu_web, perlu_aturan)
            if perlu_web:
                self.assertIn(f"{len(perlu_web)} perlu dicek", ringkasan)
                self.assertIn("Laporan TMAT", wa_semua)
                self.assertIn(PEMISAH_WA, wa_semua)
                if paket["tidak_upload"] and paket["baterai"]:
                    self.assertIn(f"{len(perlu_web)} alat perlu dicek:", wa_semua)
                    self.assertIn("Tidak kirim data", wa_semua)
                    self.assertIn("Baterai lemah", wa_semua)
                elif paket["tidak_upload"]:
                    self.assertIn("Tidak kirim data", wa_semua)
                else:
                    self.assertIn("Baterai lemah", wa_semua)
                for nama in perlu_web:
                    self.assertIn(nama, wa_semua)
                for item in paket["per_pt"]:
                    expected_pt = sum(
                        1
                        for s in payload["stations"]
                        if s["pt"] == item["pt"] and s["perlu_dicek"]
                    )
                    self.assertEqual(item["jumlah_perlu"], expected_pt)
            else:
                self.assertIn("Tidak ada yang perlu dicek.", ringkasan)
                self.assertEqual(wa_semua, "")
            self.assertNotIn("Baterai waspada", wa_semua)
            self.assertNotIn("Sinyal lemah", wa_semua)
        finally:
            conn.close()

    def test_tally_kartu_ringkasan_selalu_100_persen(self):
        _, _, body = self._get("/")
        self.assertIn('data-dist-total="status"', body)
        self.assertIn('data-dist-total="zona"', body)
        self.assertIn('class="dist-extra"', body)
        self.assertIn("Filter tambahan (di luar total di atas)", body)

        def _extract_rows(card_id: str, attr: str):
            m = re.search(rf'id="{card_id}".*?</article>', body, re.S)
            self.assertIsNotNone(m)
            block = m.group(0)
            vals = [
                int(x)
                for x in re.findall(
                    rf'{attr}="[^"]+".*?<span class="dist-val">(\d+)</span>',
                    block,
                    re.S,
                )
            ]
            pcts = [
                int(x)
                for x in re.findall(
                    rf'{attr}="[^"]+".*?<span class="dist-pct">(\d+)%</span>',
                    block,
                    re.S,
                )
            ]
            tot_m = re.search(
                r'data-dist-total="[^"]+">.*?<span class="dist-val">(\d+)</span>'
                r'.*?<span class="dist-pct">(\d+)%</span>',
                block,
                re.S,
            )
            self.assertIsNotNone(tot_m)
            return vals, pcts, int(tot_m.group(1)), int(tot_m.group(2))

        s_vals, s_pcts, s_tot, s_tot_pct = _extract_rows(
            "card-status-alat", "data-quick-status"
        )
        self.assertEqual(len(s_vals), 4)
        self.assertEqual(sum(s_vals), s_tot)
        self.assertEqual(s_tot, 57)
        self.assertEqual(sum(s_pcts), 100)
        self.assertEqual(s_tot_pct, 100)

        z_vals, z_pcts, z_tot, z_tot_pct = _extract_rows(
            "card-kondisi-gambut", "data-quick-zona"
        )
        self.assertEqual(len(z_vals), 4)
        self.assertEqual(sum(z_vals), z_tot)
        self.assertEqual(z_tot, 57)
        self.assertEqual(sum(z_pcts), 100)
        self.assertEqual(z_tot_pct, 100)

        # Pastikan filter tambahan (Perlu dicek & Baterai lemah) berada di luar dist-rows utama
        status_card = re.search(r'id="card-status-alat".*?</article>', body, re.S).group(0)
        dist_rows_only = re.search(r'<div class="dist-rows">(.*?)</div>\s*<div class="dist-extra">', status_card, re.S).group(1)
        self.assertNotIn("data-quick-masalah", dist_rows_only)
        self.assertNotIn("data-quick-baterai", dist_rows_only)

    def test_tmat_null_telemetri_baru_di_web_dan_wa(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        try:
            conn.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                ("867573071858086", "THIP MHO - 40-09", "Riau", "THIP", "MHO", "40-09", "2026-12-26T18:00:00Z"),
            )
            conn.execute(
                """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct,
                   batt_soc, batt_v, batt_temp, rtt_ms, uplink_mode, sat, collected_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("867573071858086", "2026-12-15T03:00:00Z", -23.4, 0.0, 94.2, 100.0, 14.1, 41.1, 35.0, "starlink", 5, "2026-12-15T03:10:00Z"),
            )
            conn.execute(
                """INSERT INTO reading (imei, hour_iso, tmat_cm, rain_mm, soil_pct,
                   batt_soc, batt_v, batt_temp, rtt_ms, uplink_mode, sat, collected_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("867573071858086", "2026-12-26T18:00:00Z", None, 0.0, 94.0, 67.0, 13.01, 27.3, 51.0, "starlink", 4, "2026-12-26T18:10:00Z"),
            )
            ref = datetime(2026, 12, 26, 18, 37, tzinfo=timezone.utc)
            isi, _, _ = halaman_stasiun(conn, "867573071858086", "", "THIP", ref)
            self.assertIn("Tidak kirim", isi)
            self.assertIn("-23,4 cm", isi)
            self.assertIn("11 hari", isi)
            self.assertIn("15 Desember 2026 pukul 10.00 WIB", isi)
            self.assertIn("67%", isi)
            self.assertIn("51 ms", isi)
            self.assertIn("STARLINK", isi)

            s_payload = build_stasiun_payload(conn, "867573071858086", sekarang=ref)
            self.assertEqual(s_payload["status"]["label"], "Tidak kirim")
            self.assertEqual(s_payload["terakhir"]["tmat_cm"], -23.4)
            self.assertEqual(s_payload["terakhir"]["batt_soc"], 67.0)
            self.assertEqual(s_payload["terakhir"]["rtt_ms"], 51.0)

            mat_payload = build_matriks_payload(conn, ref)
            st_item = mat_payload["stations"][0]
            self.assertTrue(st_item["perlu_dicek"])
            self.assertEqual(st_item["status"], "Tidak kirim")
            self.assertIn("THIP MHO - 40-09", mat_payload["paket_wa"]["tidak_upload"])
            self.assertIn("15/12/26 10.00 WIB", mat_payload["paket_wa"]["tidak_upload"])
        finally:
            conn.close()

    def test_regresi_tab_tidak_upload_html_dan_api(self):
        status, _, body = self._get("/")
        self.assertEqual(status, 200)
        tab_keys = re.findall(r'data-wa-kat="([^"]+)"', body)
        self.assertGreaterEqual(len(tab_keys), 3)
        self.assertIn("tidak_upload", tab_keys)
        self.assertNotIn("tidak-upload", tab_keys)
        self.assertIn("Tidak kirim data", body)
        self.assertNotIn("—", strip_json_scripts(body))

        api_status, _, api_body = self._get("/api/matriks.json")
        self.assertEqual(api_status, 200)
        api_payload = json.loads(api_body)
        api_paket = api_payload["paket_wa"]
        for key in tab_keys:
            self.assertIn(key, api_paket)
            for item in api_paket["per_pt"]:
                self.assertIn(key, item)

        # Pastikan pada contoh/tmat.db pada waktu referensi data, tab tidak_upload tidak kosong
        # dan memuat alat yang benar-benar tidak kirim / terlambat / tanpa data.
        conn = open_db(self.db_path)
        try:
            aturan = muat_aturan()
            stasiun = muat_stasiun(conn)
            latest = conn.execute("SELECT MAX(hour_iso) AS h FROM reading").fetchone()["h"]
            ref_time = datetime.strptime(latest, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            ) + timedelta(minutes=10)
            payload = build_matriks_payload(conn, ref_time, aturan)
            paket = payload["paket_wa"]
            for key in tab_keys:
                self.assertIn(key, paket)
                for item in paket["per_pt"]:
                    self.assertIn(key, item)
            tidak_kirim_nama = [
                d["s"]["name"]
                for d in daftar_perlu_dicek(conn, stasiun, ref_time, "", "", aturan)
                if any(
                    m[0].startswith(("Tidak kirim", "Terlambat", "Tidak ada data"))
                    for m in d["masalah"]
                )
            ]
            self.assertTrue(tidak_kirim_nama)
            self.assertTrue(paket["tidak_upload"])
            for nama in tidak_kirim_nama:
                self.assertIn(nama, paket["tidak_upload"])
        finally:
            conn.close()

    def test_head_healthz_and_asset_gzip_caching(self):
        # HEAD / and HEAD /assets/app.css
        for path in ("/", "/assets/app.css"):
            req = Request(f"http://127.0.0.1:{self.port}{path}", method="HEAD")
            with urlopen(req, timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.read(), b"")

        # /healthz default 200, strict=1 -> 503 because contoh/tmat.db has no fresh run
        st, hdrs, body = self._get("/healthz")
        self.assertEqual(st, 200)
        hdata = json.loads(body)
        self.assertIn("segar", hdata)
        self.assertEqual(hdata["station_count"], 57)
        with self.assertRaises(HTTPError) as ctx:
            self._get("/healthz?strict=1")
        self.assertEqual(ctx.exception.code, 503)

        # Static asset gzip + Vary + Cache-Control based on ?v=
        st, hdrs, _ = self._get("/assets/app.css", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Content-Encoding"), "gzip")
        self.assertEqual(hdrs.get("Vary"), "Accept-Encoding")
        self.assertEqual(hdrs.get("Cache-Control"), "public, max-age=86400")

        st2, hdrs2, _ = self._get(
            "/assets/app.css?v=123", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(st2, 200)
        self.assertEqual(hdrs2.get("Content-Encoding"), "gzip")
        self.assertEqual(hdrs2.get("Cache-Control"), "public, max-age=31536000, immutable")

        # Dashboard HTML renders honest freshness badge (not green Data terbaru on stale db)
        _, _, dash = self._get("/")
        self.assertIn('id="badge-freshness"', dash)
        self.assertIn("live-badge is-warn", dash)

    def test_xlsx_filters_datetime_and_station_formatting(self):
        # Filtered matrix XLSX with uplink & status & sort
        req = Request(
            f"http://127.0.0.1:{self.port}/unduh/matriks.xlsx?area=Riau&uplink=starlink&sort=nama"
        )
        with urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            raw = resp.read()
        wb = load_workbook(BytesIO(raw))
        ws = wb.active
        self.assertGreater(ws.max_row, 1)
        for row in ws.iter_rows(min_row=2, values_only=True):
            self.assertEqual(row[3], "Riau")
            self.assertEqual(row[4], "STARLINK")
            if row[6] is not None:
                self.assertIsInstance(row[6], datetime)

        # Station XLSX formatting (Voltase V / Arus A -> 0.00) and filename sanitization
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        try:
            conn.execute(
                "INSERT INTO reading (imei, hour_iso, tmat_cm, batt_v, batt_cur, collected_at) VALUES (?,?,?,?,?,?)",
                ("999", AWAL_JAM, -20.5, 12.34, -0.56, AWAL_JAM),
            )
            data = xlsx_stasiun(conn, "999", "2020-01-01T00:00:00Z", "2030-01-01T00:00:00Z")
            swb = load_workbook(BytesIO(data))
            sws = swb.active
            self.assertEqual(sws["F2"].number_format, "0.00")
            self.assertEqual(sws["G2"].number_format, "0.00")
            self.assertEqual(sws["B2"].number_format, "0.0")
        finally:
            conn.close()

        # Check filename sanitization on HTTP response
        _, _, api_body = self._get("/api/matriks.json")
        imei = json.loads(api_body)["stations"][0]["imei"]
        with urlopen(f"http://127.0.0.1:{self.port}/unduh/stasiun/{imei}.xlsx", timeout=10) as resp:
            disp = resp.headers.get("Content-Disposition", "")
            self.assertTrue(disp.startswith('attachment; filename="tmat-'))
            self.assertNotIn(" ", disp.split('filename="', 1)[1])

    def test_halaman_stasiun_no_duplicate_pill_and_empty_range_kpis(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        try:
            conn.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                ("555", "THIP LAMA - 01", "Riau", "THIP", "LAMA", "01", "2026-10-01T00:00:00Z"),
            )
            conn.execute(
                "INSERT INTO reading (imei, hour_iso, tmat_cm, batt_soc, batt_v, batt_temp, rtt_ms, uplink_mode, collected_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("555", "2026-10-01T00:00:00Z", -35.2, 81.0, 12.9, 28.0, 42.0, "gsm", "2026-10-01T00:10:00Z"),
            )
            isi, _, _ = halaman_stasiun(
                conn,
                "555",
                "",
                "THIP",
                datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc),
                dari="2026-12-13",
                sampai="2026-12-26",
            )
            # Only one offline pill in title row
            title_row = re.search(r'<div class="page-title-row">(.*?)</div>', isi, re.S).group(1)
            self.assertEqual(title_row.count("Tidak kirim"), 1)
            # KPIs still visible and jump link present
            self.assertIn('class="sorot-grid"', isi)
            self.assertIn("-35,2 cm", isi)
            self.assertIn("Lihat 14 hari terakhir saat alat aktif", isi)
            self.assertIn("dari=2026-09-18&amp;sampai=2026-10-01", isi)
            self.assertNotIn("—", strip_json_scripts(isi))
        finally:
            conn.close()

    def test_laporan_dan_analisis_http_dan_xlsx(self):
        # Halaman beranda & stasiun punya tombol salin gambar + modal pratinjau
        status_home, _, body_home = self._get("/")
        self.assertEqual(status_home, 200)
        self.assertIn('id="btn-salin-matriks-img"', body_home)
        self.assertIn('id="btn-unduh-matriks-tbl"', body_home)
        self.assertIn('id="img-copy-modal"', body_home)
        self.assertNotIn("—", strip_json_scripts(body_home))

        # /laporan + API + 3 Excel
        status_lap, _, body_lap = self._get("/laporan")
        self.assertEqual(status_lap, 200)
        self.assertIn('id="tabel-lap-pt"', body_lap)
        self.assertIn('id="tabel-lap-alat"', body_lap)
        self.assertIn('id="seksi-lap-masalah"', body_lap)
        self.assertIn('id="lap-masalah-legend"', body_lap)
        self.assertIn('uplink-pill', body_lap)
        self.assertIn('masalah-strip', body_lap)
        self.assertIn('id="btn-salin-lap-pt"', body_lap)
        self.assertIn('id="btn-salin-lap-masalah"', body_lap)
        self.assertIn('id="btn-salin-lap-slide"', body_lap)
        self.assertIn('id="btn-salin-lap-alat"', body_lap)
        self.assertIn('id="lap-catatan-ambang"', body_lap)
        self.assertIn('id="img-copy-modal"', body_lap)
        self.assertIn('Unduh Excel lengkap (3 sheet)', body_lap)
        self.assertIn('Blok Kering (&lt;40 cm)', body_lap)
        self.assertIn('Rata-rata TMAT', body_lap)
        self.assertIn('Rata-rata Hujan 7 hari', body_lap)
        self.assertIn('Kelembapan', body_lap)
        self.assertIn('Ketersediaan 7 hari', body_lap)
        self.assertIn('colspan="2">Total / Rata-rata', body_lap)
        self.assertNotIn("—", strip_json_scripts(body_lap))

        status_lapi, _, body_lapi = self._get("/api/laporan.json?hari=7")
        self.assertEqual(status_lapi, 200)
        l_json = json.loads(body_lapi)
        self.assertEqual(l_json["ringkasan_global"]["total"], 57)
        self.assertEqual(l_json["periode_label"], "7 hari")
        self.assertIn("blok_kering", l_json["ringkasan_global"])
        self.assertIn("alat_bermasalah", l_json)
        self.assertIn("strip_meta", l_json)
        self.assertEqual(l_json["strip_meta"]["jumlah"], 7)
        self.assertIn("catatan_ambang", l_json)
        self.assertIn("last_update_eyd", l_json)
        if l_json["alat_bermasalah"]:
            item0 = l_json["alat_bermasalah"][0]
            self.assertIn("uplink_label", item0)
            self.assertIn("strip", item0)
            self.assertEqual(len(item0["strip"]), 7)

        for path_xlsx, expected_sheets in (
            ("/unduh/laporan-pt.xlsx?hari=7", ["Ringkasan per PT"]),
            ("/unduh/laporan-alat.xlsx?hari=7&area=Riau", ["Detail per alat"]),
            ("/unduh/laporan-lengkap.xlsx?hari=7", ["Ringkasan per PT", "Detail per alat", "Alat bermasalah"]),
        ):
            with urlopen(f"http://127.0.0.1:{self.port}{path_xlsx}", timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                wb = load_workbook(BytesIO(resp.read()))
                self.assertEqual(wb.sheetnames, expected_sheets)
                for ws_name in expected_sheets:
                    ws = wb[ws_name]
                    a1_val = str(ws["A1"].value)
                    self.assertTrue(a1_val.startswith("Pembaruan terakhir: "))
                    self.assertIsNotNone(re.search(r" \d{2}:\d{2} WIB$", a1_val), a1_val)
                    self.assertTrue(str(ws["A2"].fill.fgColor.rgb).endswith("A61414"))
                if "Ringkasan per PT" in expected_sheets:
                    self.assertEqual(wb["Ringkasan per PT"].max_column, 9)
                if "Detail per alat" in expected_sheets:
                    self.assertEqual(wb["Detail per alat"].max_column, 19)
                if "Alat bermasalah" in expected_sheets:
                    ws_b = wb["Alat bermasalah"]
                    self.assertEqual(ws_b.max_column, 14)
                    self.assertEqual(ws_b["E2"].value, "Uplink")

        _, _, lap_js = self._get("/assets/laporan.js")
        self.assertIn("formatJamWibSekarang", lap_js)

        # /analisis + API + 2 Excel + 404
        status_ana, _, body_ana = self._get("/analisis")
        self.assertEqual(status_ana, 200)
        self.assertIn('id="tabel-ana-ringkasan"', body_ana)
        self.assertIn('id="tabel-ana-kejadian"', body_ana)
        self.assertIn('id="ana-health"', body_ana)
        self.assertIn('id="ana-sensor-grid"', body_ana)
        self.assertIn('id="btn-salin-ana-ringkasan"', body_ana)
        self.assertIn('id="btn-salin-ana-grafik"', body_ana)
        self.assertIn('id="btn-salin-ana-kejadian"', body_ana)
        self.assertIn('id="img-copy-modal"', body_ana)
        self.assertNotIn("—", strip_json_scripts(body_ana))

        status_aapi, _, body_aapi = self._get("/api/analisis.json?hari=14")
        self.assertEqual(status_aapi, 200)
        a_json = json.loads(body_aapi)
        imei_aktif = a_json["imei_aktif"]
        self.assertTrue(imei_aktif)
        self.assertIn("hitung_respons", a_json)
        self.assertIn("hitung_kesehatan", a_json)
        self.assertIn("hitung_sensor_bermasalah", a_json)
        rk0 = a_json["detail_aktif"]["ringkasan"]
        for kunci in ("status_respons", "kesehatan_sensor", "sensor", "diurnal", "outlier", "peer"):
            self.assertIn(kunci, rk0)

        status_det, _, body_det = self._get(f"/api/analisis/{imei_aktif}.json?hari=14")
        self.assertEqual(status_det, 200)
        det_json = json.loads(body_det)
        self.assertEqual(det_json["ringkasan"]["imei"], imei_aktif)
        self.assertIn("outliers", det_json)
        self.assertIn("rows_adj", det_json)

        from urllib.error import HTTPError
        with self.assertRaises(HTTPError) as ctx:
            self._get("/api/analisis/TIDAK-ADA-999.json")
        self.assertEqual(ctx.exception.code, 404)

        with urlopen(f"http://127.0.0.1:{self.port}/unduh/analisis.xlsx?hari=14", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            wb = load_workbook(BytesIO(resp.read()))
            self.assertEqual(wb.sheetnames, ["Analisis sensor"])

        with urlopen(f"http://127.0.0.1:{self.port}/unduh/analisis.xlsx?hari=14&health=Bermasalah", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            wb = load_workbook(BytesIO(resp.read()))
            self.assertEqual(wb.sheetnames, ["Analisis sensor"])

        with urlopen(f"http://127.0.0.1:{self.port}/unduh/analisis/{imei_aktif}.xlsx?hari=14", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            wb = load_workbook(BytesIO(resp.read()))
            self.assertEqual(wb.sheetnames, ["Kejadian hujan"])

        # Halaman stasiun punya tombol salin tabel jam + modal pratinjau
        status_st, _, body_st = self._get(f"/stasiun/{imei_aktif}")
        self.assertEqual(status_st, 200)
        self.assertIn('id="btn-salin-tabel-jam"', body_st)
        self.assertIn('id="img-copy-modal"', body_st)
        self.assertNotIn("—", strip_json_scripts(body_st))

        # Aset JS baru tersedia HTTP 200
        for js_name in ("tabel_gambar.js", "laporan.js", "analisis.js"):
            status_js, _, _ = self._get(f"/assets/{js_name}")
            self.assertEqual(status_js, 200)


class SecurityAndUxHardeningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import serve as serve_mod

        cls.serve_mod = serve_mod
        cls.db_path = PROJECT_ROOT / "contoh" / "tmat.db"
        cls.handler_cls = type(
            "SecHandler",
            (serve_mod.Handler,),
            {"db_path": str(cls.db_path), "db_uri": ""},
        )
        cls.server = serve_mod.ServerTMAT(
            ("127.0.0.1", 0),
            cls.handler_cls,
            max_concurrent=16,
            rate_limiter=serve_mod._RateLimiter(general_rpm=0, heavy_rpm=0, asset_rpm=0),
        )
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _raw_request(self, method: str, path: str, headers: dict[str, str] | None = None, port: int | None = None):
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=10)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", errors="replace")
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, hdrs, body
        finally:
            conn.close()

    def test_security_headers_and_strict_hash_csp(self):
        import base64
        import hashlib

        status, hdrs, api_body = self._raw_request("GET", "/api/matriks.json")
        self.assertEqual(status, 200)
        imei = json.loads(api_body)["stations"][0]["imei"]

        for path in ("/", "/laporan", "/analisis", f"/stasiun/{imei}", "/api/matriks.json", "/assets/app.css", "/assets/dashboard.js"):
            st, h, body = self._raw_request("GET", path)
            self.assertEqual(st, 200, msg=path)
            self.assertEqual(h.get("x-content-type-options"), "nosniff", msg=path)
            self.assertEqual(h.get("x-frame-options"), "DENY", msg=path)
            self.assertEqual(h.get("referrer-policy"), "same-origin", msg=path)
            self.assertIn("permissions-policy", h, msg=path)
            self.assertEqual(h.get("cross-origin-opener-policy"), "same-origin", msg=path)
            self.assertEqual(h.get("cross-origin-resource-policy"), "same-origin", msg=path)
            self.assertEqual(h.get("server"), "tmat", msg=path)
            self.assertNotIn("strict-transport-security", h, msg=path)

            if path in ("/", "/laporan", "/analisis", f"/stasiun/{imei}"):
                csp = h.get("content-security-policy", "")
                m_script = re.search(r"script-src\s+([^;]+)", csp)
                self.assertIsNotNone(m_script, msg=f"{path}: {csp}")
                script_src = m_script.group(1)
                self.assertIn("'self'", script_src)
                self.assertIn("'sha256-", script_src)
                self.assertNotIn("'unsafe-inline'", script_src)

                # Verify every inline non-JSON script matches a sha256 hash in CSP
                inline_scripts = re.findall(r"<script([^>]*)>([\s\S]*?)</script>", body, re.I)
                checked = 0
                for attrs, content in inline_scripts:
                    attrs_l = attrs.lower()
                    if "src=" in attrs_l or 'type="application/json"' in attrs_l:
                        continue
                    digest = base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode("ascii")
                    self.assertIn(f"'sha256-{digest}'", script_src, msg=f"{path}: inline script hash missing")
                    checked += 1
                self.assertGreaterEqual(checked, 1, msg=path)

    def test_conditional_hsts(self):
        from unittest.mock import patch

        with patch.dict("os.environ", {"TRUST_PROXY": "1", "WEB_HSTS": "0"}):
            st, h, _ = self._raw_request("GET", "/", headers={"X-Forwarded-Proto": "https"})
            self.assertEqual(st, 200)
            self.assertIn("max-age=", h.get("strict-transport-security", ""))

        with patch.dict("os.environ", {"TRUST_PROXY": "0", "WEB_HSTS": "1"}):
            st, h, _ = self._raw_request("GET", "/")
            self.assertEqual(st, 200)
            self.assertIn("max-age=", h.get("strict-transport-security", ""))

    def test_method_enforcement_405(self):
        for method, path in (("POST", "/"), ("DELETE", "/api/matriks.json"), ("OPTIONS", "/")):
            st, h, _ = self._raw_request(method, path)
            self.assertEqual(st, 405, msg=f"{method} {path}")
            self.assertEqual(h.get("allow"), "GET, HEAD")

    def test_oversized_url_414_and_path_traversal_and_invalid_imei(self):
        st_long, _, _ = self._raw_request("GET", "/" + ("a" * 2100))
        self.assertEqual(st_long, 414)

        for trav in ("/assets/..%2fserve.py", "/assets/%2e%2e/serve.py"):
            st, _, body = self._raw_request("GET", trav)
            self.assertIn(st, (400, 404), msg=trav)
            self.assertNotIn("def main(", body)

        for bad_imei_path in ("/stasiun/a/b", "/api/stasiun/bad%20imei!.json", "/unduh/stasiun/..xlsx"):
            st, _, _ = self._raw_request("GET", bad_imei_path)
            self.assertEqual(st, 404, msg=bad_imei_path)

    def test_rate_limiter_and_trust_proxy(self):
        from unittest.mock import patch

        serve_mod = self.serve_mod
        rl = serve_mod._RateLimiter(general_rpm=3, heavy_rpm=2, asset_rpm=10)
        srv = serve_mod.ServerTMAT(("127.0.0.1", 0), self.handler_cls, max_concurrent=8, rate_limiter=rl)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            p = srv.server_address[1]
            with patch.dict("os.environ", {"TRUST_PROXY": "0"}):
                statuses = [
                    self._raw_request("GET", "/healthz", headers={"X-Forwarded-For": f"10.0.0.{i}"}, port=p)[0]
                    for i in range(1, 4)
                ]
                self.assertEqual(statuses, [200, 200, 200])
                st4, h4, _ = self._raw_request("GET", "/healthz", headers={"X-Forwarded-For": "10.0.0.99"}, port=p)
                self.assertEqual(st4, 429)
                self.assertTrue(h4.get("retry-after", "").isdigit())

            with patch.dict("os.environ", {"TRUST_PROXY": "1"}):
                st_ok, _, _ = self._raw_request("GET", "/healthz", headers={"X-Forwarded-For": "203.0.113.7"}, port=p)
                self.assertEqual(st_ok, 200)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_malicious_netra_url_and_sejak_masalah_allowlist(self):
        from unittest.mock import patch
        import aturan

        self.assertEqual(aturan.validasi_url_http("javascript:alert(1)", "https://ok.example"), "https://ok.example")
        self.assertEqual(aturan.validasi_url_http("data:text/html,hi", ""), "")
        self.assertEqual(aturan.validasi_url_http("https://datalab.netra360.id/"), "https://datalab.netra360.id")

        with patch.dict("os.environ", {"NETRA_BASE_URL": "javascript:alert(1)"}):
            _, _, body_html = self._raw_request("GET", "/")
            _, _, body_api = self._raw_request("GET", "/api/matriks.json")
            self.assertNotIn("javascript:", body_html.lower())
            self.assertNotIn("javascript:", body_api.lower())

        conn = sqlite3.connect(":memory:")
        try:
            with self.assertRaises(ValueError):
                aturan.sejak_masalah(conn, "123", "1=1; DROP TABLE reading;--", 0)
        finally:
            conn.close()

    def test_log_crlf_scrubbing(self):
        import io
        from unittest.mock import patch

        dummy = object.__new__(self.serve_mod.Handler)
        dummy.client_address = ("127.0.0.1", 5555)
        buf = io.StringIO()
        with patch.object(sys, "stdout", buf):
            dummy.log_message('"%s" %s %s', "GET /\r\nFAKE LOG\x00INJECT HTTP/1.1", "200", "-")
        out = buf.getvalue()
        self.assertIn("FAKE LOG", out)
        # Only the trailing newline added by print/write should exist
        self.assertEqual(len(out.rstrip("\n").splitlines()), 1)
        self.assertNotIn("\r", out)
        self.assertNotIn("\x00", out)

    def test_ssr_ux_a11y_markers_and_no_emdash(self):
        _, _, api_body = self._raw_request("GET", "/api/matriks.json")
        imei = json.loads(api_body)["stations"][0]["imei"]

        checks = {
            "/": ['class="skip-link"', 'id="main-content"', 'id="offline-banner"', 'id="btn-filter-more"', 'id="dashboard-active-filters"'],
            "/laporan": ['class="skip-link"', 'id="main-content"', 'id="offline-banner"', 'id="lap-btn-filter-more"', 'id="lap-active-filters"'],
            "/analisis": ['class="skip-link"', 'id="main-content"', 'id="offline-banner"', 'id="ana-btn-filter-more"', 'id="ana-active-filters"'],
            f"/stasiun/{imei}": ['class="skip-link"', 'id="main-content"', 'id="offline-banner"', 'id="btn-salin-imei"', 'id="grafik-zoom-in"', 'id="grafik-zoom-out"'],
        }
        for path, markers in checks.items():
            st, _, body = self._raw_request("GET", path)
            self.assertEqual(st, 200, msg=path)
            for mk in markers:
                self.assertIn(mk, body, msg=f"{path} missing {mk}")
            self.assertNotIn("—", strip_json_scripts(body), msg=f"{path} contains em-dash")

    def test_matriks_paket_wa_menyertakan_alat_kembali_normal(self):
        import tempfile
        import aturan

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "pulih.db"
            conn_rw = aturan.open_db_rw(db_path)
            conn_rw.executescript(
                """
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
            )
            t0 = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
            t1 = datetime(2026, 12, 29, 9, 0, tzinfo=timezone.utc)
            conn_rw.execute(
                "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
                ("9001", "BAS UJI - 01", "Riau", "BAS", "UJI", "01", "2026-12-29T09:00:00Z"),
            )
            conn_rw.execute(
                """INSERT INTO reading
                   (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, collected_at)
                   VALUES (?,?,?,?,?,?,?)""",
                ("9001", "2026-12-27T00:00:00Z", -22.0, 80.0, 60.0, "gsm", "2026-12-27T00:10:00Z"),
            )
            stasiun_t0 = aturan.muat_stasiun(conn_rw)
            perlu_t0 = aturan.daftar_perlu_dicek(
                conn_rw, stasiun_t0, t0 + timedelta(hours=30), "", "BAS"
            )
            aturan.simpan_wa_state_pt(conn_rw, stasiun_t0, perlu_t0, "BAS", t0 + timedelta(hours=30))

            conn_rw.execute(
                """INSERT INTO reading
                   (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, collected_at)
                   VALUES (?,?,?,?,?,?,?)""",
                ("9001", "2026-12-29T08:00:00Z", -21.0, 81.0, 55.0, "gsm", "2026-12-29T08:10:00Z"),
            )
            conn_rw.execute(
                "INSERT INTO run VALUES (?,?,?,?,?,?)",
                ("2026-12-29T08:10:00Z", "2026-12-29T06:00:00Z", "2026-12-29T09:00:00Z", "ok", 1, None),
            )
            conn_rw.commit()
            conn_rw.close()

            conn_ro = aturan.open_db(db_path)
            try:
                payload = self.serve_mod.build_matriks_payload(conn_ro, sekarang=t1)
            finally:
                conn_ro.close()

            paket = payload["paket_wa"]
            self.assertIn("Kembali normal (1 alat)", paket["semua"])
            self.assertEqual(len(paket["per_pt"]), 1)
            self.assertEqual(paket["per_pt"][0]["pt"], "BAS")
            self.assertEqual(paket["per_pt"][0]["jumlah_perlu"], 0)
            self.assertEqual(paket["per_pt"][0]["jumlah_pulih"], 1)
            self.assertIn("✅ *Laporan TMAT — PT BAS*", paket["per_pt"][0]["semua"])


if __name__ == "__main__":
    unittest.main()
