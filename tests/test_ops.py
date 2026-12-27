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


if __name__ == "__main__":
    unittest.main()
