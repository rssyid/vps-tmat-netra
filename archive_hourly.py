#!/usr/bin/env python3
"""Arsip TMAT per jam ke SQLite.

Dijalankan tiap jam lewat cron (menit :10). Jendela default 3 jam terakhir dan
semua penulisan pakai INSERT OR REPLACE, jadi run susulan menambal jam yang
telat naik di Netra tanpa data dobel.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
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
"""


@dataclass(frozen=True)
class BackfillTarget:
    imei: str
    start_dt: datetime
    end_dt: datetime
    reason: str  # "pulih", "baru_kirim", "lubang_internal", "paksa"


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
        "SELECT imei, MAX(hour_iso) FROM reading GROUP BY imei"
    ).fetchall()
    return {imei: last_iso for imei, last_iso in rows if last_iso is not None}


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
               WHERE imei = ? AND hour_iso >= ? AND hour_iso < ?
               ORDER BY hour_iso""",
            (imei, cutoff_iso, win_to_iso),
        ).fetchall()
        hole = find_internal_hole([_parse_iso(r[0]) for r in hour_rows])

        if tail_start is not None and tail_end is not None and reason is not None:
            start_dt = tail_start
            end_dt = tail_end
            if hole is not None:
                start_dt = min(start_dt, hole[0])
                end_dt = max(end_dt, hole[1])
            if start_dt < end_dt:
                targets.append(
                    BackfillTarget(
                        imei=imei,
                        start_dt=start_dt,
                        end_dt=end_dt,
                        reason=reason,
                    )
                )
            continue

        if hole is None:
            continue

        hole_from, hole_to = hole
        if not is_active:
            targets.append(
                BackfillTarget(
                    imei=imei,
                    start_dt=hole_from,
                    end_dt=hole_to,
                    reason="paksa",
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
        """INSERT OR REPLACE INTO reading
           (imei, hour_iso, tmat_cm, rain_mm, soil_pct, lat, lon, sat,
            batt_v, batt_soc, batt_cur, batt_temp, rtt_ms, uplink_mode, collected_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
            json.dumps(fetch.raw, separators=(",", ":")),
        ),
    )


def build_client() -> NetraClient:
    return NetraClient(
        base_url=os.getenv("NETRA_BASE_URL", "https://datalab.netra360.id"),
        org_id=os.getenv("NETRA_ORG_ID", "19"),
        dashboard_uid=os.getenv("NETRA_DASHBOARD_UID", "tmat-kpn-multi"),
        username=os.getenv("NETRA_USERNAME", ""),
        password=os.getenv("NETRA_PASSWORD", ""),
        max_retries=int(os.getenv("MAX_RETRIES", "3")),
        retry_backoff=(15, 30, 60),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Arsip TMAT per jam ke SQLite")
    parser.add_argument(
        "--hours", type=int, default=3, help="jendela mundur dalam jam (default 3)"
    )
    parser.add_argument("--db", type=Path, default=Path(os.getenv("TMAT_DB", DEFAULT_DB)))
    parser.add_argument(
        "--backfill-days",
        type=int,
        default=int(os.getenv("ARCHIVE_BACKFILL_MAX_DAYS", str(DEFAULT_BACKFILL_DAYS))),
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
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    load_dotenv(ROOT / ".env")

    if not os.getenv("NETRA_USERNAME") or not os.getenv("NETRA_PASSWORD"):
        logger.error("NETRA_USERNAME / NETRA_PASSWORD kosong di %s", ROOT / ".env")
        return 2

    now_wib = datetime.now(WIB)
    now_iso = _fmt_iso(now_wib)

    client = build_client()
    conn = connect(args.db)
    try:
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
        conn.commit()

        logger.info(
            "Jendela %s sampai %s: %d baris, %d berisi TMAT, %d stasiun",
            window_from,
            window_to,
            count,
            filled,
            len(fetch.stations),
        )

        if args.backfill_days > 0:
            active_now_imeis = {p.imei for p in fetch.points}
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
                bf_points, bf_errors = client.fetch_hourly_ranges(
                    context,
                    [(t.imei, t.start_dt, t.end_dt) for t in targets],
                    chunk_size=args.backfill_chunk_stations,
                    max_span_days=7,
                )
                added_total = store_points(conn, bf_points, now_iso)
                added_by_imei: dict[str, int] = {}
                for p in bf_points:
                    added_by_imei[p.imei] = added_by_imei.get(p.imei, 0) + 1
                for target in targets:
                    update_backfill_state(
                        conn, target, now_iso, added_by_imei.get(target.imei, 0)
                    )
                conn.commit()
                for err in bf_errors:
                    logger.warning("Backfill parsial gagal: %s", err)
                logger.info(
                    "Backfill: %d stasiun dicek, %d baris ditambahkan",
                    len(targets),
                    added_total,
                )

        if not filled:
            logger.error(
                "Semua TMAT kosong. Cek nama field InfluxDB atau panel dashboard."
            )
            return 3
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

