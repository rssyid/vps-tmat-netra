from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from archive_hourly import (
    INTERNAL_HOLE_COOLDOWN_HOURS,
    INTERNAL_HOLE_MAX_EMPTY_ATTEMPTS,
    SCHEMA,
    BackfillTarget,
    connect,
    detect_backfill_targets,
    find_internal_hole,
    hour_iso,
    snapshot_last_hours,
    store,
    store_points,
    update_backfill_state,
)
from src.netra_client import (
    WIB,
    HourlyContext,
    HourlyFetch,
    HourlyPoint,
    NetraClient,
    StationMeta,
    _extract_hourly_points,
)


def frame(fields, values):
    return {
        "frames": [
            {
                "schema": {"fields": [{"name": n, "type": t} for n, t in fields]},
                "data": {"values": values},
            }
        ]
    }


HOUR = 3_600_000
T0 = 1_766_000_000_000 // HOUR * HOUR


class ParseHourlyTest(unittest.TestCase):
    def test_columns_matched_by_name_not_order(self):
        payload = frame(
            [("sat", "number"), ("time", "time"), ("rain", "number"),
             ("tmat", "number"), ("soil", "number"), ("lat", "number"), ("lon", "number")],
            [[9, 7], [T0, T0 + HOUR], [1.24, 0.0], [-36.64, -41.0],
             [22.5, 22.6], [-1.1, -1.1], [110.2, 110.2]],
        )
        points = _extract_hourly_points(payload, "867000000000001")
        self.assertEqual(len(points), 2)
        self.assertEqual(points[0].tmat_cm, -36.6)
        self.assertEqual(points[1].tmat_cm, -41.0)
        self.assertEqual(points[0].rain_mm, 1.2)
        self.assertEqual(points[0].sat, 9)
        self.assertEqual(points[1].ts_ms, T0 + HOUR)

    def test_all_null_row_is_dropped_but_partial_row_kept(self):
        payload = frame(
            [("time", "time"), ("tmat", "number"), ("rain", "number")],
            [[T0, T0 + HOUR], [None, -20.0], [None, 3.0]],
        )
        points = _extract_hourly_points(payload, "1")
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].tmat_cm, -20.0)
        self.assertIsNone(points[0].soil_pct)
        payload_kosong = frame(
            [("time", "time"), ("tmat", "number")], [[T0], [None]]
        )
        self.assertEqual(_extract_hourly_points(payload_kosong, "1"), [])

    def test_timestamp_snapped_to_hour_start(self):
        payload = frame(
            [("time", "time"), ("tmat", "number")], [[T0 + 37 * 60_000], [-25.0]]
        )
        self.assertEqual(_extract_hourly_points(payload, "1")[0].ts_ms, T0)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(SCHEMA)
        self.now = "2026-12-23T04:10:00Z"
        self.fetch = HourlyFetch(
            window_from=datetime(2026, 12, 23, 4, 0, tzinfo=WIB),
            window_to=datetime(2026, 12, 23, 5, 0, tzinfo=WIB),
            stations=[
                StationMeta("BAS SRG - 11-01", "111", "Kalbar", "BAS", "BAS - Full"),
                StationMeta("THIP BEL - 49-33", "222", "Riau", "THIP", "THIP - Full"),
            ],
            points=[
                HourlyPoint("111", T0, tmat_cm=-36.6, rain_mm=1.2),
                HourlyPoint("111", T0 + HOUR, tmat_cm=-37.0),
                HourlyPoint("222", T0, tmat_cm=None, rain_mm=0.0),
            ],
            raw={"111": {"frames": []}},
        )

    def test_store_is_idempotent(self):
        self.assertEqual(store(self.conn, self.fetch, self.now), 3)
        store(self.conn, self.fetch, self.now)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM reading").fetchone()[0], 3
        )

    def test_station_labels_parsed(self):
        store(self.conn, self.fetch, self.now)
        row = self.conn.execute(
            "SELECT pt, estate, block FROM station WHERE imei = '222'"
        ).fetchone()
        self.assertEqual(row, ("THIP", "BEL", "49-33"))

    def test_hour_label_is_utc_iso(self):
        self.assertTrue(hour_iso(T0).endswith("Z"))
        self.assertEqual(hour_iso(T0), hour_iso(T0 + 59 * 60_000))


def _insert_reading(conn: sqlite3.Connection, imei: str, dt_utc: datetime, tmat: float = -30.0):
    iso = dt_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        """INSERT OR REPLACE INTO reading (imei, hour_iso, tmat_cm, collected_at)
           VALUES (?, ?, ?, ?)""",
        (imei, iso, tmat, iso),
    )


class BackfillLogicTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(SCHEMA)
        self.win_to = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        self.win_from = self.win_to - timedelta(hours=3)  # 09:00Z
        self.now_dt = self.win_to + timedelta(minutes=10)
        self.now_iso = self.now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_recovered_device_after_5_days(self):
        prev_dt = self.win_from - timedelta(days=5)
        _insert_reading(self.conn, "A", prev_dt)
        prev = snapshot_last_hours(self.conn)
        # Regular window saved current hour 09:00Z (no gap inside current window)
        _insert_reading(self.conn, "A", self.win_from)

        targets = detect_backfill_targets(
            self.conn,
            ["A"],
            prev,
            active_now_imeis={"A"},
            window_from_dt=self.win_from,
            window_to_dt=self.win_to,
            max_days=14,
            now_dt=self.now_dt,
        )
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].imei, "A")
        self.assertEqual(targets[0].reason, "pulih")
        self.assertEqual(targets[0].start_dt, prev_dt + timedelta(hours=1))
        self.assertEqual(targets[0].end_dt, self.win_from)

    def test_new_device_first_transmission(self):
        prev = snapshot_last_hours(self.conn)
        _insert_reading(self.conn, "NEW1", self.win_from)

        targets = detect_backfill_targets(
            self.conn,
            ["NEW1"],
            prev,
            active_now_imeis={"NEW1"},
            window_from_dt=self.win_from,
            window_to_dt=self.win_to,
            max_days=14,
            now_dt=self.now_dt,
        )
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].reason, "baru_kirim")
        self.assertEqual(targets[0].start_dt, self.win_to - timedelta(days=14))
        self.assertEqual(targets[0].end_dt, self.win_from)

    def test_dead_30_days_capped_to_max_days_14(self):
        old_dt = self.win_to - timedelta(days=30)
        _insert_reading(self.conn, "OLD", old_dt)
        prev = snapshot_last_hours(self.conn)
        _insert_reading(self.conn, "OLD", self.win_from)

        targets = detect_backfill_targets(
            self.conn,
            ["OLD"],
            prev,
            active_now_imeis={"OLD"},
            window_from_dt=self.win_from,
            window_to_dt=self.win_to,
            max_days=14,
            now_dt=self.now_dt,
        )
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].reason, "pulih")
        self.assertEqual(targets[0].start_dt, self.win_to - timedelta(days=14))
        self.assertEqual(targets[0].end_dt, self.win_from)

    def test_inactive_device_skipped_normal_mode_and_included_on_force(self):
        old_dt = self.win_from - timedelta(days=3)
        _insert_reading(self.conn, "DEAD", old_dt)
        prev = snapshot_last_hours(self.conn)

        normal = detect_backfill_targets(
            self.conn,
            ["DEAD"],
            prev,
            active_now_imeis=set(),
            window_from_dt=self.win_from,
            window_to_dt=self.win_to,
            max_days=14,
            force=False,
            now_dt=self.now_dt,
        )
        self.assertEqual(normal, [])

        forced = detect_backfill_targets(
            self.conn,
            ["DEAD"],
            prev,
            active_now_imeis=set(),
            window_from_dt=self.win_from,
            window_to_dt=self.win_to,
            max_days=14,
            force=True,
            now_dt=self.now_dt,
        )
        self.assertEqual(len(forced), 1)
        self.assertEqual(forced[0].reason, "paksa")
        self.assertEqual(forced[0].start_dt, old_dt + timedelta(hours=1))
        self.assertEqual(forced[0].end_dt, self.win_from)

    def test_disabled_when_max_days_zero(self):
        targets = detect_backfill_targets(
            self.conn,
            ["A"],
            {},
            active_now_imeis={"A"},
            window_from_dt=self.win_from,
            window_to_dt=self.win_to,
            max_days=0,
            now_dt=self.now_dt,
        )
        self.assertEqual(targets, [])

    def test_find_internal_hole_spans_multiple_gaps(self):
        base = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
        contiguous = [base + timedelta(hours=i) for i in range(5)]
        self.assertIsNone(find_internal_hole(contiguous))

        hours = [
            base,
            base + timedelta(hours=3),
            base + timedelta(hours=4),
            base + timedelta(hours=7),
        ]
        self.assertEqual(
            find_internal_hole(hours),
            (base + timedelta(hours=1), base + timedelta(hours=7)),
        )

    def test_internal_hole_cooldown_max_attempts_reset_and_force(self):
        # Continuous from win_from - 6h to win_from - 1h except a hole at win_from - 4h
        for offset_h in (6, 5, 3, 2, 1):
            _insert_reading(self.conn, "H1", self.win_from - timedelta(hours=offset_h))
        prev = snapshot_last_hours(self.conn)
        _insert_reading(self.conn, "H1", self.win_from)

        hole_start = self.win_from - timedelta(hours=4)
        hole_end = self.win_from - timedelta(hours=3)

        # First check -> detected
        t1 = detect_backfill_targets(
            self.conn, ["H1"], prev, {"H1"}, self.win_from, self.win_to,
            max_days=14, now_dt=self.now_dt,
        )
        self.assertEqual(len(t1), 1)
        self.assertEqual(t1[0].reason, "lubang_internal")
        self.assertEqual(t1[0].start_dt, hole_start)
        self.assertEqual(t1[0].end_dt, hole_end)

        # Empty attempt #1
        update_backfill_state(self.conn, t1[0], self.now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), 0)

        # Within cooldown (1h later) -> skipped
        t_cool = detect_backfill_targets(
            self.conn, ["H1"], prev, {"H1"}, self.win_from, self.win_to,
            max_days=14, now_dt=self.now_dt + timedelta(hours=1),
        )
        self.assertEqual(t_cool, [])

        # After cooldown (3h later) -> retried (attempt #2)
        t2_dt = self.now_dt + timedelta(hours=INTERNAL_HOLE_COOLDOWN_HOURS)
        t2 = detect_backfill_targets(
            self.conn, ["H1"], prev, {"H1"}, self.win_from, self.win_to,
            max_days=14, now_dt=t2_dt,
        )
        self.assertEqual(len(t2), 1)
        update_backfill_state(self.conn, t2[0], t2_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), 0)

        # After another cooldown -> attempt #3
        t3_dt = t2_dt + timedelta(hours=INTERNAL_HOLE_COOLDOWN_HOURS)
        t3 = detect_backfill_targets(
            self.conn, ["H1"], prev, {"H1"}, self.win_from, self.win_to,
            max_days=14, now_dt=t3_dt,
        )
        self.assertEqual(len(t3), 1)
        update_backfill_state(self.conn, t3[0], t3_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), 0)

        attempts = self.conn.execute(
            "SELECT empty_attempts FROM backfill_state WHERE imei = 'H1'"
        ).fetchone()[0]
        self.assertEqual(attempts, INTERNAL_HOLE_MAX_EMPTY_ATTEMPTS)

        # After reaching max empty attempts, skipped even past cooldown
        t4_dt = t3_dt + timedelta(hours=24)
        self.assertEqual(
            detect_backfill_targets(
                self.conn, ["H1"], prev, {"H1"}, self.win_from, self.win_to,
                max_days=14, now_dt=t4_dt,
            ),
            [],
        )

        # Bypassed with force=True
        t_force = detect_backfill_targets(
            self.conn, ["H1"], prev, {"H1"}, self.win_from, self.win_to,
            max_days=14, force=True, now_dt=t4_dt,
        )
        self.assertEqual(len(t_force), 1)
        self.assertEqual(t_force[0].reason, "lubang_internal")

        # When data is found, empty_attempts resets to 0
        update_backfill_state(self.conn, t_force[0], t4_dt.strftime("%Y-%m-%dT%H:%M:%SZ"), 2)
        reset_attempts = self.conn.execute(
            "SELECT empty_attempts FROM backfill_state WHERE imei = 'H1'"
        ).fetchone()[0]
        self.assertEqual(reset_attempts, 0)

    def test_store_points_and_update_state_idempotency_and_migration(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "legacy.db"
            raw_conn = sqlite3.connect(db_path)
            raw_conn.execute(
                """CREATE TABLE reading (
                    imei TEXT NOT NULL,
                    hour_iso TEXT NOT NULL,
                    tmat_cm REAL,
                    rain_mm REAL,
                    soil_pct REAL,
                    lat REAL,
                    lon REAL,
                    sat INTEGER,
                    collected_at TEXT NOT NULL,
                    PRIMARY KEY (imei, hour_iso)
                )"""
            )
            raw_conn.commit()
            raw_conn.close()

            conn = connect(db_path)
            try:
                tables = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                self.assertIn("backfill_state", tables)

                pts = [
                    HourlyPoint("111", T0, tmat_cm=-30.0),
                    HourlyPoint("111", T0, tmat_cm=-31.5),
                ]
                self.assertEqual(store_points(conn, pts, self.now_iso), 2)
                row = conn.execute(
                    "SELECT COUNT(*), MIN(tmat_cm) FROM reading WHERE imei='111'"
                ).fetchone()
                self.assertEqual(row, (1, -31.5))

                t_a = BackfillTarget("111", self.win_from - timedelta(hours=5), self.win_from, "pulih")
                t_b = BackfillTarget("111", self.win_from - timedelta(hours=6), self.win_from, "pulih")
                update_backfill_state(conn, t_a, self.now_iso, 0)
                update_backfill_state(conn, t_a, self.now_iso, 0)
                self.assertEqual(
                    conn.execute("SELECT empty_attempts FROM backfill_state WHERE imei='111'").fetchone()[0],
                    2,
                )
                # Different range resets counter to 1
                update_backfill_state(conn, t_b, self.now_iso, 0)
                self.assertEqual(
                    conn.execute("SELECT empty_attempts FROM backfill_state WHERE imei='111'").fetchone()[0],
                    1,
                )
            finally:
                conn.close()


class NetraClientRangesTest(unittest.TestCase):
    def _make_client(self) -> NetraClient:
        return NetraClient(
            base_url="https://example.test",
            org_id="1",
            dashboard_uid="uid",
            username="u",
            password="p",
            max_retries=1,
            retry_backoff=(0,),
        )

    def _make_context(self) -> HourlyContext:
        return HourlyContext(
            session=MagicMock(),
            stations=[
                StationMeta("S1", "111", "R", "C", "C - Full"),
                StationMeta("S2", "222", "R", "C", "C - Full"),
            ],
            datasource={"type": "influxdb", "uid": "ds1"},
            measurement="new_nsense_2_db",
        )

    def test_fetch_hourly_series_reuses_context_without_login(self):
        client = self._make_client()
        ctx = self._make_context()
        with (
            patch.object(client, "_create_authenticated_session") as mock_login,
            patch.object(client, "_load_dashboard") as mock_dash,
            patch.object(client, "_query_batch") as mock_query,
        ):
            mock_query.return_value = {
                "111": frame([("time", "time"), ("tmat", "number")], [[T0], [-10.0]])
            }
            res = client.fetch_hourly_series(hours=2, context=ctx)
            mock_login.assert_not_called()
            mock_dash.assert_not_called()
            self.assertEqual(len(res.points), 1)
            self.assertEqual(res.points[0].imei, "111")

    def test_fetch_hourly_ranges_splits_14d_respects_chunk_size_and_dedups(self):
        client = self._make_client()
        ctx = self._make_context()
        end_dt = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        start_dt = end_dt - timedelta(days=14)
        p_ms = int((start_dt + timedelta(hours=1)).timestamp() * 1000)

        calls = []

        def fake_query_batch(session, datasource, from_ms, to_ms, queries):
            calls.append((from_ms, to_ms, queries))
            out = {}
            for q in queries:
                out[q["refId"]] = frame(
                    [("time", "time"), ("tmat", "number")],
                    [[p_ms], [-22.5]],
                )
            return out

        with patch.object(client, "_query_batch", side_effect=fake_query_batch):
            points, errors = client.fetch_hourly_ranges(
                ctx,
                [
                    ("111", start_dt, end_dt),
                    ("222", start_dt, end_dt - timedelta(days=7)),
                ],
                chunk_size=2,
                max_span_days=7,
            )

        self.assertEqual(errors, [])
        # 14d -> 2 segments for 111, 7d -> 1 segment for 222 => 3 segments total, chunk_size=2 => 2 batches
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(calls[0][2]), 2)
        self.assertEqual(len(calls[1][2]), 1)
        # Explicit InfluxQL bounds present
        q0 = calls[0][2][0]["query"]
        self.assertIn("time >= ", q0)
        self.assertIn("ms AND time < ", q0)
        self.assertIn('"new_nsense_2_db"', q0)
        # Deduplicated by (imei, ts_ms): 1 unique point for 111 + 1 for 222
        self.assertEqual(len(points), 2)
        self.assertEqual({p.imei for p in points}, {"111", "222"})

    def test_fetch_hourly_ranges_partial_batch_failure(self):
        client = self._make_client()
        ctx = self._make_context()
        end_dt = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        start_dt = end_dt - timedelta(days=14)
        p_ms = int((end_dt - timedelta(hours=2)).timestamp() * 1000)

        attempt = {"n": 0}

        def flaky_batch(session, datasource, from_ms, to_ms, queries):
            attempt["n"] += 1
            if attempt["n"] == 1:
                raise RuntimeError("timeout")
            return {
                q["refId"]: frame([("time", "time"), ("tmat", "number")], [[p_ms], [-15.0]])
                for q in queries
            }

        with patch.object(client, "_query_batch", side_effect=flaky_batch):
            points, errors = client.fetch_hourly_ranges(
                ctx,
                [("111", start_dt, end_dt)],
                chunk_size=1,
                max_span_days=7,
            )

        self.assertEqual(len(errors), 1)
        self.assertIn("timeout", errors[0])
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].tmat_cm, -15.0)


class PaketABCArchiveTest(unittest.TestCase):
    def test_parse_backoff_and_uplink_rtt_ms(self):
        from archive_hourly import _parse_backoff, _parse_int_env

        self.assertEqual(_parse_backoff("5, 10, 20"), (5, 10, 20))
        self.assertEqual(_parse_backoff(""), (15, 30, 60))
        self.assertEqual(_parse_backoff("abc"), (15, 30, 60))
        self.assertEqual(_parse_backoff("-5,10"), (15, 30, 60))
        with patch.dict("os.environ", {"MAX_RETRIES": "5"}):
            self.assertEqual(_parse_int_env("MAX_RETRIES", 3, minimum=1), 5)
        with patch.dict("os.environ", {"MAX_RETRIES": "0"}):
            self.assertEqual(_parse_int_env("MAX_RETRIES", 3, minimum=1), 1)

        p_sl = HourlyPoint("1", T0, rtt_gsm=250.0, rtt_sl=45.0, uplink_mode="starlink")
        self.assertEqual(p_sl.rtt_ms, 45.0)
        p_gsm = HourlyPoint("1", T0, rtt_gsm=120.0, rtt_sl=45.0, uplink_mode="gsm")
        self.assertEqual(p_gsm.rtt_ms, 120.0)
        p_fb = HourlyPoint("1", T0, rtt_gsm=None, rtt_sl=45.0, uplink_mode="gsm")
        self.assertEqual(p_fb.rtt_ms, 45.0)
        p_fb2 = HourlyPoint("1", T0, rtt_gsm=120.0, rtt_sl=None, uplink_mode="starlink")
        self.assertEqual(p_fb2.rtt_ms, 120.0)

    def test_snapshot_and_backfill_ignore_null_tmat_and_split_distant_holes(self):
        from archive_hourly import find_internal_holes

        conn = sqlite3.connect(":memory:")
        conn.executescript(SCHEMA)
        try:
            win_to = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
            win_from = win_to - timedelta(hours=3)
            # Last valid TMAT 5 days ago, plus telemetry-only rows yesterday
            t_valid = win_from - timedelta(days=5)
            _insert_reading(conn, "A", t_valid, tmat=-20.0)
            t_null = (win_from - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                "INSERT INTO reading (imei, hour_iso, tmat_cm, batt_soc, collected_at) VALUES (?,?,?,?,?)",
                ("A", t_null, None, 70.0, t_null),
            )
            prev = snapshot_last_hours(conn)
            self.assertEqual(prev["A"], _insert_iso(t_valid))

            _insert_reading(conn, "A", win_from, tmat=-21.0)
            targets = detect_backfill_targets(
                conn, ["A"], prev, {"A"}, win_from, win_to, max_days=14, now_dt=win_to
            )
            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0].reason, "pulih")
            self.assertEqual(targets[0].start_dt, t_valid + timedelta(hours=1))

            # Distant holes stay separate; adjacent gaps merge
            base = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
            hours = [
                base,
                base + timedelta(hours=2),  # hole 1: [01, 02)
                base + timedelta(hours=4),  # hole 2: [03, 04) -> merged with hole 1 (gap 1h <= 2h)
                *[base + timedelta(hours=h) for h in range(5, 30)],
                base + timedelta(hours=33),  # distant hole: [30, 33)
            ]
            holes = find_internal_holes(hours, max_merge_gap_hours=2)
            self.assertEqual(
                holes,
                [
                    (base + timedelta(hours=1), base + timedelta(hours=4)),
                    (base + timedelta(hours=30), base + timedelta(hours=33)),
                ],
            )
        finally:
            conn.close()

    def test_store_points_coalesce_preserves_existing_non_null(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(SCHEMA)
        try:
            store_points(
                conn,
                [HourlyPoint("1", T0, tmat_cm=-30.0, rain_mm=2.5, batt_soc=80.0)],
                "2026-12-26T01:00:00Z",
            )
            # Partial telemetry update with tmat_cm=None must NOT erase -30.0
            store_points(
                conn,
                [HourlyPoint("1", T0, tmat_cm=None, rain_mm=None, batt_soc=75.0)],
                "2026-12-26T02:00:00Z",
            )
            row = conn.execute(
                "SELECT tmat_cm, rain_mm, batt_soc, collected_at FROM reading WHERE imei='1'"
            ).fetchone()
            self.assertEqual(row, (-30.0, 2.5, 75.0, "2026-12-26T02:00:00Z"))
        finally:
            conn.close()

    def test_fetch_hourly_ranges_populates_failed_imeis(self):
        client = NetraClient("https://example.test", "1", "uid", "u", "p", max_retries=1, retry_backoff=(0,))
        ctx = HourlyContext(
            session=MagicMock(),
            stations=[StationMeta("S1", "111", "R", "C", "C - Full")],
            datasource={"type": "influxdb", "uid": "ds1"},
            measurement="new_nsense_2_db",
        )
        start_dt = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)
        end_dt = datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc)
        failed: set[str] = set()
        with patch.object(client, "_query_batch", side_effect=RuntimeError("boom")):
            pts, errs = client.fetch_hourly_ranges(
                ctx, [("111", start_dt, end_dt)], failed_imeis=failed
            )
        self.assertEqual(pts, [])
        self.assertEqual(len(errs), 1)
        self.assertEqual(failed, {"111"})
        self.assertEqual(client.last_failed_imeis, {"111"})

    def test_connect_enables_wal_partial_index_and_prunes_old_payloads(self):
        from archive_hourly import prune_old_run_payloads

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "wal.db"
            conn = connect(db_path)
            try:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                self.assertEqual(mode.lower(), "wal")
                indexes = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='index'"
                    ).fetchall()
                }
                self.assertIn("reading_imei_tmat", indexes)

                big_json = "{" + '"x":' + '"a"' * 200 + "}"
                conn.execute(
                    "INSERT INTO run VALUES (?,?,?,?,?,?)",
                    ("2026-12-01T00:00:00Z", "2026-11-30T21:00:00Z", "2026-12-01T00:00:00Z", "ok", 1, big_json),
                )
                conn.execute(
                    "INSERT INTO run VALUES (?,?,?,?,?,?)",
                    ("2026-12-25T00:00:00Z", "2026-12-24T21:00:00Z", "2026-12-25T00:00:00Z", "ok", 1, big_json),
                )
                conn.execute(
                    "INSERT INTO run VALUES (?,?,?,?,?,?)",
                    ("2026-12-02T00:00:00Z", "2026-12-01T21:00:00Z", "2026-12-02T00:00:00Z", "ok", 1, '{"stations":57}'),
                )
                pruned = prune_old_run_payloads(
                    conn, datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc), keep_days=7
                )
                self.assertEqual(pruned, 1)
                rows = dict(conn.execute("SELECT run_at, payload_json FROM run").fetchall())
                self.assertIsNone(rows["2026-12-01T00:00:00Z"])
                self.assertEqual(rows["2026-12-25T00:00:00Z"], big_json)
                self.assertEqual(rows["2026-12-02T00:00:00Z"], '{"stations":57}')
            finally:
                conn.close()


def _insert_iso(dt_utc: datetime) -> str:
    return dt_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    unittest.main()

