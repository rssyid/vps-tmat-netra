#!/usr/bin/env python3
"""Arsip TMAT per jam ke SQLite.

Dijalankan tiap jam lewat cron (menit :10). Jendela default 3 jam terakhir dan
semua penulisan pakai INSERT OR REPLACE, jadi run susulan menambal jam yang
telat naik di Netra tanpa data dobel.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.netra_client import NetraClient, WIB  # noqa: E402
from src.parser import parse_station_name  # noqa: E402

logger = logging.getLogger("arsip-tmat")

DEFAULT_DB = ROOT / "data" / "tmat.db"
DEFAULT_BACKFILL_DAYS = 14
INTERNAL_HOLE_COOLDOWN_HOURS = 3
INTERNAL_HOLE_MAX_EMPTY_ATTEMPTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS station (
    imei     TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    region   TEXT,
    pt       TEXT,
    estate   TEXT,
    block    TEXT,
    seen_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reading (
    imei         TEXT NOT NULL,
    hour_iso     TEXT NOT NULL,   -- UTC, awal bucket jam
    tmat_cm      REAL,
    rain_mm      REAL,
    soil_pct     REAL,
    lat          REAL,
    lon          REAL,
    sat          INTEGER,
    batt_v       REAL,
    batt_soc     REAL,
    batt_cur     REAL,
    batt_temp    REAL,
    rtt_ms       REAL,
    uplink_mode  TEXT,
    collected_at TEXT NOT NULL,
    PRIMARY KEY (imei, hour_iso)
);
CREATE INDEX IF NOT EXISTS reading_hour ON reading (hour_iso);
CREATE INDEX IF NOT EXISTS reading_imei_tmat ON reading (imei, hour_iso) WHERE tmat_cm IS NOT NULL;
CREATE TABLE IF NOT EXISTS run (
    run_at        TEXT PRIMARY KEY,
    window_from   TEXT NOT NULL,
    window_to     TEXT NOT NULL,
    status        TEXT NOT NULL,
    reading_count INTEGER NOT NULL,
    payload_json  TEXT
);
CREATE TABLE IF NOT EXISTS backfill_state (
    imei            TEXT PRIMARY KEY,
    last_checked_at TEXT NOT NULL,
    last_gap_from   TEXT,
    last_gap_to     TEXT,
    empty_attempts  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS wa_state (
    imei               TEXT NOT NULL,
    kategori           TEXT NOT NULL,
    pt                 TEXT NOT NULL,
    status_terakhir    TEXT NOT NULL,
    sejak_iso          TEXT,
    terakhir_kirim_iso TEXT,
    batt_soc_terakhir  REAL,
    dilaporkan_pada    TEXT NOT NULL,
    PRIMARY KEY (imei, kategori)
);
CREATE INDEX IF NOT EXISTS wa_state_pt ON wa_state (pt);
"""


@dataclass(frozen=True)
class BackfillTarget:
    imei: str
    start_dt: datetime
    end_dt: datetime
    reason: str  # "pulih", "baru_kirim", "lubang_internal", "paksa"
    segments: tuple[tuple[datetime, datetime], ...] = ()

    @property
    def effective_segments(self) -> tuple[tuple[datetime, datetime], ...]:
        return self.segments if self.segments else ((self.start_dt, self.end_dt),)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_iso(dt: datetime) -> str:
    return _to_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(iso_str: str) -> datetime:
    text = iso_str.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return _to_utc(datetime.fromisoformat(text))


def _parse_int_env(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, val)


def _parse_backoff(
    raw: str | None, default: tuple[int, ...] = (15, 30, 60)
) -> tuple[int, ...]:
    if raw is None or not raw.strip():
        return default
    values: list[int] = []
    for part in raw.split(","):
        text = part.strip()
        if not text:
            continue
        try:
            num_val = int(text)
        except ValueError:
            return default
        if num_val < 0:
            return default
        values.append(num_val)
    return tuple(values) if values else default


def kirim_alert_gagal(pesan: str) -> None:
    """Kirim peringatan kegagalan ke Telegram jika ARCHIVE_ALERT_TELEGRAM=1."""
    if os.getenv("ARCHIVE_ALERT_TELEGRAM", "0").strip() != "1":
        return
    hermes = os.getenv("HERMES_BIN", str(Path.home() / ".local" / "bin" / "hermes"))
    waktu = datetime.now(WIB).strftime("%d/%m/%Y %H.%M WIB")
    teks = f"Gagal menjalankan arsip TMAT pukul {waktu}.\n{pesan}\n"
    try:
        subprocess.run(
            [hermes, "send", "--to", "telegram"],
            input=teks,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except Exception as exc:
        logger.warning("Notifikasi Telegram gagal dikirim: %s", exc)


def hour_iso(ts_ms: int) -> str:
    dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    return dt.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


KOLOM_TAMBAHAN = {
    "batt_v": "REAL",
    "batt_soc": "REAL",
    "batt_cur": "REAL",
    "batt_temp": "REAL",
    "rtt_ms": "REAL",
    "uplink_mode": "TEXT",
}


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    # Arsip lama belum punya kolom baterai dan sinyal.
    ada = {r[1] for r in conn.execute("PRAGMA table_info(reading)")}
    for nama, tipe in KOLOM_TAMBAHAN.items():
        if nama not in ada:
            conn.execute(f"ALTER TABLE reading ADD COLUMN {nama} {tipe}")
    conn.commit()
    return conn


def snapshot_last_hours(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT imei, MAX(hour_iso) FROM reading WHERE tmat_cm IS NOT NULL GROUP BY imei"
    ).fetchall()
    return {imei: last_iso for imei, last_iso in rows if last_iso is not None}


def find_internal_holes(
    hours_sorted: list[datetime], max_merge_gap_hours: int = 2
) -> list[tuple[datetime, datetime]]:
    if len(hours_sorted) < 2:
        return []
    ordered = sorted({_to_utc(h) for h in hours_sorted})
    one_hour = timedelta(hours=1)
    merge_gap = timedelta(hours=max(0, max_merge_gap_hours))
    raw_holes: list[tuple[datetime, datetime]] = []
    for prev_dt, curr_dt in zip(ordered, ordered[1:]):
        if curr_dt - prev_dt > one_hour:
            raw_holes.append((prev_dt + one_hour, curr_dt))
    if not raw_holes:
        return []
    merged: list[tuple[datetime, datetime]] = [raw_holes[0]]
    for start_dt, end_dt in raw_holes[1:]:
        prev_start, prev_end = merged[-1]
        if start_dt - prev_end <= merge_gap:
            merged[-1] = (prev_start, max(prev_end, end_dt))
        else:
            merged.append((start_dt, end_dt))
    return merged


def _merge_intervals(
    intervals: list[tuple[datetime, datetime]], max_merge_gap_hours: int = 2
) -> tuple[tuple[datetime, datetime], ...]:
    bersih = sorted((_to_utc(s), _to_utc(e)) for s, e in intervals if s < e)
    if not bersih:
        return ()
    merge_gap = timedelta(hours=max(0, max_merge_gap_hours))
    merged: list[tuple[datetime, datetime]] = [bersih[0]]
    for start_dt, end_dt in bersih[1:]:
        prev_start, prev_end = merged[-1]
        if start_dt - prev_end <= merge_gap:
            merged[-1] = (prev_start, max(prev_end, end_dt))
        else:
            merged.append((start_dt, end_dt))
    return tuple(merged)


def find_internal_hole(hours_sorted: list[datetime]) -> tuple[datetime, datetime] | None:
    if len(hours_sorted) < 2:
        return None
    ordered = sorted({_to_utc(h) for h in hours_sorted})
    one_hour = timedelta(hours=1)
    hole_start: datetime | None = None
    hole_end: datetime | None = None
    for prev_dt, curr_dt in zip(ordered, ordered[1:]):
        if curr_dt - prev_dt > one_hour:
            if hole_start is None:
                hole_start = prev_dt + one_hour
            hole_end = curr_dt
    if hole_start is None or hole_end is None:
        return None
    return (hole_start, hole_end)


def detect_backfill_targets(
    conn: sqlite3.Connection,
    imeis: list[str] | set[str],
    prev_last_hours: dict[str, str],
    active_now_imeis: set[str],
    window_from_dt: datetime,
    window_to_dt: datetime,
    max_days: int = DEFAULT_BACKFILL_DAYS,
    force: bool = False,
    now_dt: datetime | None = None,
) -> list[BackfillTarget]:
    if max_days <= 0:
        return []

    win_from = _to_utc(window_from_dt)
    win_to = _to_utc(window_to_dt)
    now_utc = _to_utc(now_dt) if now_dt is not None else datetime.now(timezone.utc)
    cutoff_dt = win_to - timedelta(days=max_days)
    cutoff_iso = _fmt_iso(cutoff_dt)
    win_to_iso = _fmt_iso(win_to)
    one_hour = timedelta(hours=1)
    cooldown = timedelta(hours=INTERNAL_HOLE_COOLDOWN_HOURS)

    state_rows = {
        row[0]: (row[1], row[2], row[3], int(row[4]))
        for row in conn.execute(
            """SELECT imei, last_checked_at, last_gap_from, last_gap_to, empty_attempts
               FROM backfill_state"""
        ).fetchall()
    }

    seen: set[str] = set()
    targets: list[BackfillTarget] = []
    for imei in imeis:
        if imei in seen:
            continue
        seen.add(imei)

        is_active = imei in active_now_imeis
        if not is_active and not force:
            continue

        prev_iso = prev_last_hours.get(imei)
        tail_start: datetime | None = None
        tail_end: datetime | None = None
        reason: str | None = None

        if prev_iso is None:
            if cutoff_dt < win_from:
                tail_start = cutoff_dt
                tail_end = win_from
                reason = "baru_kirim" if is_active else "paksa"
        else:
            prev_dt = _parse_iso(prev_iso)
            if prev_dt < win_from:
                candidate_start = max(cutoff_dt, prev_dt + one_hour)
                if candidate_start < win_from:
                    tail_start = candidate_start
                    tail_end = win_from
                    reason = "pulih" if is_active else "paksa"

        hour_rows = conn.execute(
            """SELECT hour_iso FROM reading
               WHERE imei = ? AND hour_iso >= ? AND hour_iso < ? AND tmat_cm IS NOT NULL
               ORDER BY hour_iso""",
            (imei, cutoff_iso, win_to_iso),
        ).fetchall()
        holes = find_internal_holes([_parse_iso(r[0]) for r in hour_rows])

        if tail_start is not None and tail_end is not None and reason is not None:
            combined = _merge_intervals([(tail_start, tail_end), *holes])
            if combined:
                targets.append(
                    BackfillTarget(
                        imei=imei,
                        start_dt=combined[0][0],
                        end_dt=combined[-1][1],
                        reason=reason,
                        segments=combined,
                    )
                )
            continue

        if not holes:
            continue

        hole_from = holes[0][0]
        hole_to = holes[-1][1]
        hole_segments = tuple(holes)
        if not is_active:
            targets.append(
                BackfillTarget(
                    imei=imei,
                    start_dt=hole_from,
                    end_dt=hole_to,
                    reason="paksa",
                    segments=hole_segments,
                )
            )
            continue

        if force:
            targets.append(
                BackfillTarget(
                    imei=imei,
                    start_dt=hole_from,
                    end_dt=hole_to,
                    reason="lubang_internal",
                    segments=hole_segments,
                )
            )
            continue

        hole_from_iso = _fmt_iso(hole_from)
        hole_to_iso = _fmt_iso(hole_to)
        state = state_rows.get(imei)
        should_run = False
        if state is None:
            should_run = True
        else:
            last_checked_at, last_gap_from, last_gap_to, empty_attempts = state
            if last_gap_from != hole_from_iso or last_gap_to != hole_to_iso:
                should_run = True
            elif (
                empty_attempts < INTERNAL_HOLE_MAX_EMPTY_ATTEMPTS
                and (now_utc - _parse_iso(last_checked_at)) >= cooldown
            ):
                should_run = True

        if should_run:
            targets.append(
                BackfillTarget(
                    imei=imei,
                    start_dt=hole_from,
                    end_dt=hole_to,
                    reason="lubang_internal",
                    segments=hole_segments,
                )
            )

    return targets


def store_points(conn: sqlite3.Connection, points, now_iso: str) -> int:
    rows = [
        (
            p.imei,
            hour_iso(p.ts_ms),
            p.tmat_cm,
            p.rain_mm,
            p.soil_pct,
            p.lat,
            p.lon,
            p.sat,
            p.batt_v,
            p.batt_soc,
            p.batt_cur,
            p.batt_temp,
            p.rtt_ms,
            p.uplink_mode,
            now_iso,
        )
        for p in points
    ]
    if not rows:
        return 0
    conn.executemany(
        """INSERT INTO reading
           (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon, sat,
            batt_v, batt_soc, batt_cur, batt_temp, rtt_ms, uplink_mode, collected_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(imei, hour_iso) DO UPDATE SET
               tmat_cm = COALESCE(excluded.tmat_cm, reading.tmat_cm),
               rain_mm = COALESCE(excluded.rain_mm, reading.rain_mm),
               soil_pct = COALESCE(excluded.soil_pct, reading.soil_pct),
               lat = COALESCE(excluded.lat, reading.lat),
               lon = COALESCE(excluded.lon, reading.lon),
               sat = COALESCE(excluded.sat, reading.sat),
               batt_v = COALESCE(excluded.batt_v, reading.batt_v),
               batt_soc = COALESCE(excluded.batt_soc, reading.batt_soc),
               batt_cur = COALESCE(excluded.batt_cur, reading.batt_cur),
               batt_temp = COALESCE(excluded.batt_temp, reading.batt_temp),
               rtt_ms = COALESCE(excluded.rtt_ms, reading.rtt_ms),
               uplink_mode = COALESCE(excluded.uplink_mode, reading.uplink_mode),
               collected_at = excluded.collected_at""",
        rows,
    )
    return len(rows)


def update_backfill_state(
    conn: sqlite3.Connection,
    target: BackfillTarget,
    now_iso: str,
    added_rows: int,
) -> None:
    gap_from = _fmt_iso(target.start_dt)
    gap_to = _fmt_iso(target.end_dt)
    if added_rows > 0:
        empty_attempts = 0
    else:
        row = conn.execute(
            """SELECT last_gap_from, last_gap_to, empty_attempts
               FROM backfill_state WHERE imei = ?""",
            (target.imei,),
        ).fetchone()
        if row is not None and row[0] == gap_from and row[1] == gap_to:
            empty_attempts = int(row[2]) + 1
        else:
            empty_attempts = 1
    conn.execute(
        """INSERT OR REPLACE INTO backfill_state
           (imei, last_checked_at, last_gap_from, last_gap_to, empty_attempts)
           VALUES (?, ?, ?, ?, ?)""",
        (target.imei, now_iso, gap_from, gap_to, empty_attempts),
    )


def store(conn: sqlite3.Connection, fetch, now_iso: str) -> int:
    known_codes = {s.company_code for s in fetch.stations if s.company_code}
    conn.executemany(
        """INSERT OR REPLACE INTO station (imei, name, region, pt, estate, block, seen_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            (st.imei, st.name, st.region, pt, estate, block, now_iso)
            for st in fetch.stations
            for pt, estate, block in [
                parse_station_name(st.name, st.company_code, known_codes)
            ]
        ],
    )
    return store_points(conn, fetch.points, now_iso)


def record_run(
    conn: sqlite3.Connection, fetch, now_iso: str, status: str, count: int
) -> None:
    ringkas = {
        "stations": len(fetch.stations),
        "points": len(fetch.points),
        "raw_keys": len(fetch.raw) if isinstance(fetch.raw, dict) else 0,
    }
    conn.execute(
        """INSERT OR REPLACE INTO run
           (run_at, window_from, window_to, status, reading_count, payload_json)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            now_iso,
            hour_iso(int(fetch.window_from.timestamp() * 1000)),
            hour_iso(int(fetch.window_to.timestamp() * 1000)),
            status,
            count,
            json.dumps(ringkas, separators=(",", ":")),
        ),
    )


def prune_old_run_payloads(
    conn: sqlite3.Connection, now_dt: datetime, keep_days: int = 7
) -> int:
    """Pangkas payload_json lama yang besar (>512 byte) agar ukuran SQLite tetap ramping."""
    cutoff_iso = _fmt_iso(_to_utc(now_dt) - timedelta(days=keep_days))
    cur = conn.execute(
        """UPDATE run SET payload_json = NULL
           WHERE payload_json IS NOT NULL AND length(payload_json) > 512 AND run_at < ?""",
        (cutoff_iso,),
    )
    return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0


def build_client() -> NetraClient:
    return NetraClient(
        base_url=os.getenv("NETRA_BASE_URL", "https://datalab.netra360.id"),
        org_id=os.getenv("NETRA_ORG_ID", "19"),
        dashboard_uid=os.getenv("NETRA_DASHBOARD_UID", "tmat-kpn-multi"),
        username=os.getenv("NETRA_USERNAME", ""),
        password=os.getenv("NETRA_PASSWORD", ""),
        max_retries=_parse_int_env("MAX_RETRIES", 3, minimum=1),
        retry_backoff=_parse_backoff(os.getenv("RETRY_BACKOFF_SECONDS"), (15, 30, 60)),
    )


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    load_dotenv(ROOT / ".env")

    parser = argparse.ArgumentParser(description="Arsip TMAT per jam ke SQLite")
    parser.add_argument(
        "--hours", type=int, default=3, help="jendela mundur dalam jam (default 3)"
    )
    parser.add_argument("--db", type=Path, default=Path(os.getenv("TMAT_DB", DEFAULT_DB)))
    parser.add_argument(
        "--backfill-days",
        type=int,
        default=_parse_int_env("ARCHIVE_BACKFILL_MAX_DAYS", DEFAULT_BACKFILL_DAYS, minimum=0),
        help="batas mundur backfill otomatis dalam hari (0 untuk menonaktifkan)",
    )
    parser.add_argument(
        "--backfill-force",
        action="store_true",
        help="paksa backfill termasuk stasiun tidak aktif dan abaikan cooldown",
    )
    parser.add_argument(
        "--backfill-chunk-stations",
        type=int,
        default=10,
        help="jumlah maksimal query backfill per batch (default 10)",
    )
    parser.add_argument(
        "--no-lock",
        action="store_true",
        help="lewati penguncian proses flock",
    )
    args = parser.parse_args()

    if not os.getenv("NETRA_USERNAME") or not os.getenv("NETRA_PASSWORD"):
        pesan = f"NETRA_USERNAME / NETRA_PASSWORD kosong di {ROOT / '.env'}"
        logger.error("%s", pesan)
        kirim_alert_gagal(pesan)
        return 2

    lock_fp = None
    if not args.no_lock and str(args.db) != ":memory:":
        args.db.parent.mkdir(parents=True, exist_ok=True)
        lock_path = Path(f"{args.db}.lock")
        lock_fp = lock_path.open("w")
        try:
            fcntl.flock(lock_fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logger.warning("Proses arsip lain masih berjalan (%s), melewati.", lock_path)
            lock_fp.close()
            return 0

    now_wib = datetime.now(WIB)
    now_iso = _fmt_iso(now_wib)

    client = build_client()
    conn = None
    try:
        conn = connect(args.db)
        prev_last_hours = snapshot_last_hours(conn)
        context = client.open_hourly_context()
        fetch = client.fetch_hourly_series(
            hours=args.hours, now_wib=now_wib, context=context
        )
        count = store(conn, fetch, now_iso)

        window_from = hour_iso(int(fetch.window_from.timestamp() * 1000))
        window_to = hour_iso(int(fetch.window_to.timestamp() * 1000))
        filled = conn.execute(
            """SELECT COUNT(*) FROM reading
               WHERE hour_iso >= ? AND hour_iso < ? AND tmat_cm IS NOT NULL""",
            (window_from, window_to),
        ).fetchone()[0]

        # A renamed InfluxDB field still answers HTTP 200 with all-NULL metrics.
        status = "ok" if filled else "kosong"
        record_run(conn, fetch, now_iso, status, count)
        pruned = prune_old_run_payloads(conn, now_wib)
        conn.commit()
        if pruned:
            logger.info("Memangkas %d payload_json lama pada tabel run", pruned)

        logger.info(
            "Jendela %s sampai %s: %d baris, %d berisi TMAT, %d stasiun",
            window_from,
            window_to,
            count,
            filled,
            len(fetch.stations),
        )

        if args.backfill_days > 0:
            active_now_imeis = {p.imei for p in fetch.points if p.tmat_cm is not None}
            targets = detect_backfill_targets(
                conn=conn,
                imeis=[st.imei for st in fetch.stations],
                prev_last_hours=prev_last_hours,
                active_now_imeis=active_now_imeis,
                window_from_dt=fetch.window_from,
                window_to_dt=fetch.window_to,
                max_days=args.backfill_days,
                force=args.backfill_force,
                now_dt=now_wib,
            )
            if targets:
                ranges = [
                    (t.imei, seg_s, seg_e)
                    for t in targets
                    for seg_s, seg_e in t.effective_segments
                ]
                failed_imeis: set[str] = set()
                bf_points, bf_errors = client.fetch_hourly_ranges(
                    context,
                    ranges,
                    chunk_size=args.backfill_chunk_stations,
                    max_span_days=7,
                    failed_imeis=failed_imeis,
                )
                added_total = store_points(conn, bf_points, now_iso)
                added_by_imei: dict[str, int] = {}
                for p in bf_points:
                    added_by_imei[p.imei] = added_by_imei.get(p.imei, 0) + 1
                for target in targets:
                    if target.imei in failed_imeis:
                        continue
                    update_backfill_state(
                        conn, target, now_iso, added_by_imei.get(target.imei, 0)
                    )
                conn.commit()
                for err in bf_errors:
                    logger.warning("Backfill parsial gagal: %s", err)
                logger.info(
                    "Backfill: %d stasiun dicek, %d segmen, %d baris ditambahkan, %d stasiun gagal",
                    len(targets),
                    len(ranges),
                    added_total,
                    len(failed_imeis),
                )

        if not filled:
            pesan = "Semua TMAT kosong. Cek nama field InfluxDB atau panel dashboard."
            logger.error("%s", pesan)
            kirim_alert_gagal(pesan)
            return 3
    except Exception as exc:
        logger.exception("Pengarsipan gagal: %s", exc)
        kirim_alert_gagal(f"Kesalahan tak terduga: {exc}")
        return 1
    finally:
        if conn is not None:
            conn.close()
        if lock_fp is not None:
            lock_fp.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

