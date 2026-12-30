from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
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


def _write_mock_hermes(path: Path, log_file: Path) -> None:
    path.write_text(
        f"""#!/usr/bin/env bash
PAYLOAD="$(cat)"
{{
    echo "---CALL $*---"
    printf '%s\\n' "$PAYLOAD"
}} >> "{log_file}"
if [[ "$*" == *"whatsapp:"* ]]; then
    echo '{{"success": true}}'
fi
exit 0
""",
        encoding="utf-8",
    )
    path.chmod(0o755)


def _create_db(db_path: Path, run_offset_hours: float, run_status: str = "ok") -> None:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    run_iso = (now - timedelta(hours=run_offset_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_iso = (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.execute(
        "INSERT INTO station VALUES (?,?,?,?,?,?,?)",
        ("1", "THIP UJI - 01", "Riau", "THIP", "UJI", "01", run_iso),
    )
    conn.execute(
        "INSERT INTO reading (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, collected_at) VALUES (?,?,?,?,?,?,?)",
        ("1", old_iso, -25.0, 80.0, 40.0, "gsm", old_iso),
    )
    conn.execute(
        "INSERT INTO run VALUES (?,?,?,?,?,?)",
        (run_iso, old_iso, run_iso, run_status, 1, None),
    )
    conn.commit()
    conn.close()


@unittest.skipUnless(shutil.which("bash") and shutil.which("flock"), "bash/flock tidak tersedia")
class KirimWaScriptTest(unittest.TestCase):
    def _base_env(self, tmp_path: Path, db_path: Path, hermes_path: Path, env_file: Path) -> dict[str, str]:
        return {
            **os.environ,
            "TMAT_DIR": str(PROJECT_ROOT),
            "TMAT_DB": str(db_path),
            "HERMES": str(hermes_path),
            "HERMES_ENV": str(env_file),
            "PY": sys.executable,
            "WA_JEDA": "0",
            "WA_LOCK_FILE": str(tmp_path / "kirim.lock"),
            # isolasi dari wa-routes.json asli di ~/.hermes supaya fallback .env teruji
            "WA_ROUTES_FILE": str(tmp_path / "wa-routes-tidak-ada.json"),
        }

    def test_stale_db_holds_wa_and_alerts_telegram(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            env_file.write_text("WHATSAPP_ALLOWED_USERS=628123456789\n", encoding="utf-8")
            _write_mock_hermes(hermes, log)
            _create_db(db, run_offset_hours=5.0, run_status="ok")

            env = self._base_env(t, db, hermes, env_file)
            env["WA_DRY"] = "0"
            r = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 1)
            logged = log.read_text(encoding="utf-8") if log.exists() else ""
            self.assertIn("send --to telegram", logged)
            self.assertNotIn("whatsapp:", logged)

    def test_missing_allowed_users_alerts_telegram(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            env_file.write_text("OTHER_VAR=1\n", encoding="utf-8")
            _write_mock_hermes(hermes, log)
            _create_db(db, run_offset_hours=0.5, run_status="ok")

            env = self._base_env(t, db, hermes, env_file)
            env["WA_DRY"] = "0"
            r = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 1)
            logged = log.read_text(encoding="utf-8") if log.exists() else ""
            self.assertIn("WHATSAPP_ALLOWED_USERS kosong", logged)
            self.assertNotIn("whatsapp:", logged)

    def test_fresh_db_sends_one_bubble_per_pt(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            env_file.write_text('WHATSAPP_ALLOWED_USERS="628111, 628222"\n', encoding="utf-8")
            _write_mock_hermes(hermes, log)
            _create_db(db, run_offset_hours=0.5, run_status="ok")

            env = self._base_env(t, db, hermes, env_file)
            env["WA_DRY"] = "0"
            r = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 0, msg=r.stderr)
            logged = log.read_text(encoding="utf-8")
            self.assertIn("whatsapp:628111", logged)
            self.assertIn("whatsapp:628222", logged)
            self.assertIn("THIP UJI - 01", logged)

    def test_dry_run_skips_hermes(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            env_file.write_text("WHATSAPP_ALLOWED_USERS=628111\n", encoding="utf-8")
            _write_mock_hermes(hermes, log)
            _create_db(db, run_offset_hours=0.5, run_status="ok")

            env = self._base_env(t, db, hermes, env_file)
            env["WA_DRY"] = "1"
            r = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 0, msg=r.stderr)
            self.assertIn("=== PT THIP ===", r.stdout)
            self.assertFalse(log.exists())
            # WA_DRY=1 tidak boleh membuat atau mengubah tabel wa_state
            conn = sqlite3.connect(db)
            ada = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='wa_state'"
            ).fetchone()
            conn.close()
            self.assertIsNone(ada)

    def test_multi_cycle_recovery_and_cleared_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            env_file.write_text("WHATSAPP_ALLOWED_USERS=628111\n", encoding="utf-8")
            _write_mock_hermes(hermes, log)
            _create_db(db, run_offset_hours=0.5, run_status="ok")

            env = self._base_env(t, db, hermes, env_file)
            env["WA_DRY"] = "0"
            env["WA_RETRY_JEDA"] = "0"

            # Siklus 1: alat tidak kirim -> kirim laporan bermasalah & catat wa_state
            r1 = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r1.returncode, 0, msg=r1.stderr)
            conn = sqlite3.connect(db)
            rows1 = conn.execute("SELECT imei, kategori, pt FROM wa_state").fetchall()
            self.assertEqual(rows1, [("1", "tidak-upload", "THIP")])

            # Alat kembali aktif mengirim data 1 jam lalu
            now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
            baru_iso = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            run_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                """INSERT OR REPLACE INTO reading
                   (imei, hour_iso, tmat_cm, batt_soc, rtt_ms, uplink_mode, collected_at)
                   VALUES (?,?,?,?,?,?,?)""",
                ("1", baru_iso, -20.0, 82.0, 40.0, "gsm", run_iso),
            )
            conn.execute(
                "INSERT OR REPLACE INTO run VALUES (?,?,?,?,?,?)",
                (run_iso, baru_iso, run_iso, "ok", 1, None),
            )
            conn.commit()
            conn.close()

            # Siklus 2: semua alat PT THIP normal -> tetap kirim 1 pesan positif berisi Kembali normal
            log.unlink()
            r2 = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r2.returncode, 0, msg=r2.stderr)
            logged2 = log.read_text(encoding="utf-8")
            self.assertIn("✅ *Laporan TMAT — PT THIP*", logged2)
            self.assertIn("Kembali normal (1 alat)", logged2)
            self.assertIn("Kembali kirim sejak", logged2)

            conn = sqlite3.connect(db)
            rows2 = conn.execute("SELECT imei, kategori FROM wa_state").fetchall()
            conn.close()
            self.assertEqual(rows2, [])

            # Siklus 3: tidak ada masalah dan tidak ada yang baru pulih -> tidak kirim
            log.unlink()
            r3 = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r3.returncode, 0, msg=r3.stderr)
            self.assertFalse(log.exists())

    def test_wa_routes_per_pt_zero_recipient_and_no_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            routes_file = t / "wa-routes.json"
            env_file.write_text("WHATSAPP_ALLOWED_USERS=628999999999\n", encoding="utf-8")
            _write_mock_hermes(hermes, log)
            _create_db(db, run_offset_hours=0.5, run_status="ok")

            # Case 1: PT THIP has 0 matching recipients -> skip sending AND skip wa_state
            routes_file.write_text(
                '{"version":1,"recipients":[{"id":"r1","name":"Other","phone":"628111222333","enabled":true,'
                '"subscriptions":[{"appId":"tmat","topicId":"laporan_harian","filters":["JJP"]}]}]}',
                encoding="utf-8",
            )
            env = self._base_env(t, db, hermes, env_file)
            env["WA_ROUTES_FILE"] = str(routes_file)
            env["WA_DRY"] = "0"
            r1 = subprocess.run(["bash", str(PROJECT_ROOT / "kirim_wa.sh")], env=env, capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, msg=r1.stderr)
            self.assertFalse(log.exists())
            conn = sqlite3.connect(db)
            ada = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='wa_state'").fetchone()
            conn.close()
            self.assertIsNone(ada)

            # Case 2: Matching PT recipient with WA_NO_STATE=1 -> sends, does not write wa_state
            routes_file.write_text(
                '{"version":1,"recipients":[{"id":"r1","name":"Rasyid","phone":"6281234567890","enabled":true,'
                '"subscriptions":[{"appId":"tmat","topicId":"laporan_harian","filters":["thip"]}]}]}',
                encoding="utf-8",
            )
            env["WA_NO_STATE"] = "1"
            r2 = subprocess.run(["bash", str(PROJECT_ROOT / "kirim_wa.sh")], env=env, capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, msg=r2.stderr)
            logged = log.read_text(encoding="utf-8")
            self.assertIn("whatsapp:6281234567890", logged)
            self.assertNotIn("628999999999", logged)
            conn = sqlite3.connect(db)
            ada2 = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='wa_state'").fetchone()
            conn.close()
            self.assertIsNone(ada2)

    def test_partial_recipient_failure_holds_wa_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db = t / "tmat.db"
            log = t / "hermes.log"
            hermes = t / "hermes"
            env_file = t / "hermes.env"
            env_file.write_text('WHATSAPP_ALLOWED_USERS="628111,628999"\n', encoding="utf-8")
            hermes.write_text(
                f"""#!/usr/bin/env bash
PAYLOAD="$(cat)"
echo "---CALL $*---" >> "{log}"
if [[ "$*" == *"whatsapp:628111"* ]]; then
    echo '{{"success": true}}'
    exit 0
fi
if [[ "$*" == *"whatsapp:628999"* ]]; then
    echo '{{"success": false, "error": "timeout"}}'
    exit 1
fi
exit 0
""",
                encoding="utf-8",
            )
            hermes.chmod(0o755)
            _create_db(db, run_offset_hours=0.5, run_status="ok")

            env = self._base_env(t, db, hermes, env_file)
            env["WA_DRY"] = "0"
            env["WA_RETRY_JEDA"] = "0"
            r = subprocess.run(
                ["bash", str(PROJECT_ROOT / "kirim_wa.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 1)
            conn = sqlite3.connect(db)
            ada = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='wa_state'"
            ).fetchone()
            conn.close()
            self.assertIsNone(ada)


@unittest.skipUnless(shutil.which("node"), "node tidak terpasang")
class JsChecksTest(unittest.TestCase):
    def test_js_syntax_and_wa_quick_copy_no_fallback(self):
        for rel in (
            "assets/dashboard.js",
            "assets/grafik.js",
            "assets/tabel_gambar.js",
            "assets/laporan.js",
            "assets/analisis.js",
        ):
            r = subprocess.run(
                ["node", "--check", str(PROJECT_ROOT / rel)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 0, msg=r.stderr)

        # Verify getWaText/btnSalinWaCepat in dashboard.js never falls back to paket.semua for a healthy PT
        script = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const m = src.match(/var WA_AREA_PREFIX = '__area__:';[\s\S]*?function renderWaPreview\(/);
if (!m) throw new Error('WA helper block not found');
if (src.includes("getWaText('semua', state.pt) : '') || paket.semua")) {
  throw new Error('Old fallback to paket.semua still present');
}
const snippet = m[0].replace(/function renderWaPreview\($/, '');
const fn = new Function('state', snippet + '\nreturn { getWaText };');
const api = fn({
  data: {
    paket_wa: {
      semua: 'SEMUA_PT',
      per_pt: [{ pt: 'THIP', semua: 'THIP_MSG', tidak_upload: 'THIP_UP', baterai: '' }],
      per_area: [{ area: 'Riau', semua: 'RIAU_MSG', tidak_upload: 'RIAU_UP', baterai: '' }]
    }
  }
});
if (api.getWaText('semua', 'BAS') !== '') throw new Error('Healthy PT leaked fallback');
if (api.getWaText('semua', '__area__:Kalbar') !== '') throw new Error('Healthy area leaked fallback');
if (api.getWaText('semua', 'THIP') !== 'THIP_MSG') throw new Error('PT lookup wrong');
if (api.getWaText('semua', '__area__:Riau') !== 'RIAU_MSG') throw new Error('Area lookup wrong');
console.log('OK');
"""
        r = subprocess.run(
            ["node", "-e", script, str(PROJECT_ROOT / "assets" / "dashboard.js")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, msg=r.stderr)
        self.assertEqual(r.stdout.strip(), "OK")

    def test_png_export_uses_fixed_desktop_16_9_and_table_min_width(self):
        grafik_src = (PROJECT_ROOT / "assets" / "grafik.js").read_text(encoding="utf-8")
        analisis_src = (PROJECT_ROOT / "assets" / "analisis.js").read_text(encoding="utf-8")
        tabel_src = (PROJECT_ROOT / "assets" / "tabel_gambar.js").read_text(encoding="utf-8")

        # Grafik stasiun dan analisis sama-sama ekspor 16:9 desktop (1200x675 logis)
        for nama, src in (("grafik.js", grafik_src), ("analisis.js", analisis_src)):
            self.assertIn("var EXPORT_TOTAL_W = 1200;", src, msg=nama)
            self.assertIn("var EXPORT_TOTAL_H = 675;", src, msg=nama)
            self.assertEqual(1200 * 9, 675 * 16)

        # buatPng di grafik.js harus merender offscreen, bukan getBoundingClientRect() layar HP
        buat_png_idx = grafik_src.index("function buatPng(")
        buat_png_end = grafik_src.index("function beriStatus(", buat_png_idx)
        buat_png_body = grafik_src[buat_png_idx:buat_png_end]
        self.assertNotIn("svg.getBoundingClientRect()", buat_png_body)
        self.assertIn("renderGrafikKeSvg(eksporSvg, W, H)", buat_png_body)

        # Tabel gambar memakai lebar minimum desktop >= 960 dan distribusi proporsional
        self.assertIn("spec.minWidth || 960", tabel_src)
        self.assertNotIn("Math.max(tableW, 560)", tabel_src)

    def test_tmat_axis_bounds_and_rain_anti_overlap(self):
        script = r"""
const fs = require('fs');
function loadHelpers(filePath) {
  const src = fs.readFileSync(filePath, 'utf8');
  const mRain = src.match(/function batasHujan\(max\) \{[\s\S]*?\n  \}/);
  const mTmat = src.match(/var FRAKSI_HUJAN = 0\.30;[\s\S]*?function ticksTmat\(lo, hi\) \{[\s\S]*?\n  \}/);
  if (!mRain || !mTmat) throw new Error('Helper hujan/TMAT tidak ditemukan di ' + filePath);
  const mTickH = src.match(/function ticksHujan\(hujanHi\) \{[\s\S]*?\n  \}/);
  const code = mRain[0] + '\n' + (mTickH ? mTickH[0] + '\n' : '') + mTmat[0]
    + '\nreturn { batasHujan, hitungRentangTmat, ticksTmat, ticksHujan: typeof ticksHujan === "function" ? ticksHujan : null };';
  const fn = new Function('ticks', code);
  return fn((lo, hi) => [lo, hi]);
}

for (const rel of ['assets/grafik.js', 'assets/analisis.js']) {
  const api = loadHelpers(rel);

  // Skala atas hujan rapat kelipatan 5 mm (<=50) dan 10 mm (<=100)
  for (const [inp, exp] of [[0, 5], [3.2, 5], [14, 15], [26, 30], [38, 40], [46, 50], [62, 70]]) {
    const got = api.batasHujan(inp);
    if (got !== exp) throw new Error(rel + ' batasHujan(' + inp + ')=' + got + ', harus ' + exp);
  }
  if (api.ticksHujan) {
    if (JSON.stringify(api.ticksHujan(40)) !== JSON.stringify([0, 20, 40])) throw new Error('ticksHujan(40) salah');
    if (JSON.stringify(api.ticksHujan(15)) !== JSON.stringify([0, 5, 10, 15])) throw new Error('ticksHujan(15) salah');
  }

  // 1. THIP PUL - 31-16 (-23.1..9.2, hujan aktif) -> -50..10 agar >=35% di atas dasar
  const r1 = api.hitungRentangTmat([-23.1, 9.2], true, -40);
  if (r1.lo !== -50 || r1.hi !== 10) throw new Error(rel + ' r1 salah: ' + JSON.stringify(r1));
  if ((-23.1 - r1.lo) / (r1.hi - r1.lo) < 0.35) throw new Error(rel + ' r1 overlap');

  // 2. GAN1 - M127 (-46..-14, hujan aktif) -> -80..10 & tick kelipatan 10 cm sampai 10
  const r2 = api.hitungRentangTmat([-46, -14], true, -40);
  if (r2.lo !== -80 || r2.hi !== 10) throw new Error(rel + ' r2 salah: ' + JSON.stringify(r2));
  if ((-46 - r2.lo) / (r2.hi - r2.lo) < 0.35) throw new Error(rel + ' r2 overlap');
  const t2 = api.ticksTmat(r2.lo, r2.hi);
  if (JSON.stringify(t2) !== JSON.stringify([-80, -70, -60, -50, -40, -30, -20, -10, 0, 10])) {
    throw new Error(rel + ' t2 salah: ' + JSON.stringify(t2));
  }

  // 3. Alat kering TANPA hujan (-38..-15) -> tetap -40..10
  const r3 = api.hitungRentangTmat([-38, -15], false, -40);
  if (r3.lo !== -40 || r3.hi !== 10) throw new Error(rel + ' r3 salah: ' + JSON.stringify(r3));
  const t3 = api.ticksTmat(r3.lo, r3.hi);
  if (JSON.stringify(t3) !== JSON.stringify([-40, -30, -20, -10, 0, 10])) {
    throw new Error(rel + ' t3 salah: ' + JSON.stringify(t3));
  }

  // 4. Alat kering ekstrem + hujan (-55..-20) -> -90..10 (span 100 -> tick kelipatan 20)
  const r4 = api.hitungRentangTmat([-55, -20], true, -40);
  if (r4.lo !== -90 || r4.hi !== 10) throw new Error(rel + ' r4 salah: ' + JSON.stringify(r4));
  if ((-55 - r4.lo) / (r4.hi - r4.lo) < 0.35) throw new Error(rel + ' r4 overlap');

  // 5. Alat banjir (-15..14.5, hujan aktif) -> meluas ke -40..20
  const r5 = api.hitungRentangTmat([-15, 14.5], true, -40);
  if (r5.lo !== -40 || r5.hi !== 20) throw new Error(rel + ' r5 salah: ' + JSON.stringify(r5));
}

const dashSrc = fs.readFileSync('assets/dashboard.js', 'utf8');
if (!dashSrc.includes('var rainH = Math.round(plotH * 0.30);') || !dashSrc.includes('var tmatH = plotH;')) {
  throw new Error('dashboard.js mini-chart belum memakai pita hujan 30% satu kanvas penuh');
}
console.log('OK');
"""
        r = subprocess.run(
            ["node", "-e", script],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, msg=r.stderr)
        self.assertEqual(r.stdout.strip(), "OK")

    def test_safe_external_url_and_svg_threshold_css(self):
        script = r"""
const fs = require('fs');
const src = fs.readFileSync('assets/dashboard.js', 'utf8');
const m = src.match(/function safeExternalUrl\(raw\) \{[\s\S]*?\n  \}/);
if (!m) throw new Error('safeExternalUrl not found');
const fn = new Function('window', m[0] + '\nreturn safeExternalUrl;');
const safeUrl = fn({ location: { origin: 'http://127.0.0.1:3002' } });
if (safeUrl('https://datalab.netra360.id/d/x') !== 'https://datalab.netra360.id/d/x') {
  throw new Error('HTTPS URL rejected');
}
if (safeUrl('http://localhost:3002/a') !== 'http://localhost:3002/a') {
  throw new Error('HTTP URL rejected');
}
for (const bad of ['javascript:alert(1)', 'data:text/html,<script>', 'vbscript:msgbox']) {
  if (safeUrl(bad) !== '') throw new Error('Unsafe URL allowed: ' + bad);
}
console.log('OK');
"""
        r = subprocess.run(
            ["node", "-e", script],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, msg=r.stderr)
        self.assertEqual(r.stdout.strip(), "OK")

        css_src = (PROJECT_ROOT / "assets" / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css_src, r"\.grafik\s+\.g-batas-baterai-waspada\s*\{\s*stroke:\s*var\(--warn\);")
        self.assertRegex(css_src, r"\.grafik\s+\.g-batas-rtt-baik\s*\{\s*stroke:\s*var\(--ok\);")
        for selector in (".skip-link", ".offline-banner", ".filter-primary", ".filter-more-btn", ".active-filters", ".filter-pill", ".skeleton", ".is-busy"):
            self.assertIn(selector, css_src, msg=f"Missing CSS rule {selector}")


if __name__ == "__main__":
    unittest.main()
