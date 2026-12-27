from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import requests

logger = logging.getLogger(__name__)

WIB = timezone(timedelta(hours=7))
DEFAULT_MEASUREMENT = "new_nsense_2_db"

# One row per station per hour: InfluxDB does the hourly aggregation.
# Sinyal: tidak ada RSSI/CSQ di pengukuran ini, jadi dipakai rtt per antarmuka
# uplink (usb0 untuk GSM, eth0.2 untuk Starlink) lalu diambil yang terisi.
HOURLY_SELECT = (
    'last("calc_water_table_B") * -1 AS "tmat"'
    ', last("rain_mm_delta_hour") AS "rain"'
    ', last("soil_moisture_pct") AS "soil"'
    ', last("latitude") AS "lat"'
    ', last("longitude") AS "lon"'
    ', last("satellites") AS "sat"'
    ', last("battery_voltage_v") AS "bv"'
    ', last("battery_soc") AS "bsoc"'
    ', last("battery_current") AS "bcur"'
    ', last("battery_temperature") AS "btemp"'
    ', last("internet_usb0_rtt_ms") AS "rtt_gsm"'
    ', last("internet_eth0.2_rtt_ms") AS "rtt_sl"'
    ', last("uplink_mode") AS "mode"'
)
_HOURLY_ALIASES = {
    "tmat_cm": ("tmat", "p01"),
    "rain_mm": ("rain",),
    "soil_pct": ("soil",),
    "lat": ("lat",),
    "lon": ("lon",),
    "sat": ("sat",),
    "batt_v": ("bv",),
    "batt_soc": ("bsoc",),
    "batt_cur": ("bcur",),
    "batt_temp": ("btemp",),
    "rtt_gsm": ("rtt_gsm",),
    "rtt_sl": ("rtt_sl",),
    "uplink_mode": ("mode",),
}
_TEKS_FIELDS = {"uplink_mode"}
_HOURLY_DECIMALS = {
    "tmat_cm": 1, "rain_mm": 1, "soil_pct": 1, "lat": 6, "lon": 6, "sat": 0,
    "batt_v": 2, "batt_soc": 1, "batt_cur": 2, "batt_temp": 1,
    "rtt_gsm": 0, "rtt_sl": 0,
}


@dataclass(frozen=True)
class StationMeta:
    name: str
    imei: str
    region: str
    company_code: str
    company_full: str


@dataclass(frozen=True)
class HourlyPoint:
    imei: str
    ts_ms: int
    tmat_cm: float | None = None
    rain_mm: float | None = None
    soil_pct: float | None = None
    lat: float | None = None
    lon: float | None = None
    sat: int | None = None
    batt_v: float | None = None
    batt_soc: float | None = None
    batt_cur: float | None = None
    batt_temp: float | None = None
    rtt_gsm: float | None = None
    rtt_sl: float | None = None
    uplink_mode: str | None = None

    @property
    def rtt_ms(self) -> float | None:
        mode = (self.uplink_mode or "").strip().lower()
        if mode == "starlink" and self.rtt_sl is not None:
            return self.rtt_sl
        if mode == "gsm" and self.rtt_gsm is not None:
            return self.rtt_gsm
        return self.rtt_gsm if self.rtt_gsm is not None else self.rtt_sl


@dataclass(frozen=True)
class HourlyFetch:
    window_from: datetime
    window_to: datetime
    stations: list[StationMeta]
    points: list[HourlyPoint]
    raw: dict[str, Any]


@dataclass(frozen=True)
class HourlyContext:
    session: requests.Session
    stations: list[StationMeta]
    datasource: dict[str, str]
    measurement: str


def _split_grafana_custom_query(query: str) -> list[tuple[str, str]]:
    """Parse Grafana custom variable 'Label : Value, Label2 : Value2' respecting '\\,' escapes."""
    if not query:
        return []
    placeholder = "\x00COMMA\x00"
    escaped = query.replace("\\,", placeholder)
    pairs: list[tuple[str, str]] = []
    for raw_item in escaped.split(","):
        item = raw_item.replace(placeholder, ",").strip()
        if not item:
            continue
        if ":" in item:
            label, value = item.split(":", 1)
            pairs.append((label.strip(), value.strip()))
        else:
            pairs.append((item, item))
    return pairs


def _extract_hourly_points(result_obj: dict[str, Any], imei: str) -> list[HourlyPoint]:
    """Turn one Grafana InfluxDB table frame set into hourly points keyed by bucket start."""
    by_ms: dict[int, HourlyPoint] = {}
    for frame in result_obj.get("frames") or []:
        fields = (frame.get("schema") or {}).get("fields") or []
        values = (frame.get("data") or {}).get("values") or []
        if not fields or len(values) < 2:
            continue

        time_idx = -1
        col_idx: dict[str, int] = {}
        for idx, field in enumerate(fields):
            fname = str(field.get("name", "")).lower()
            if fname == "time" or str(field.get("type", "")).lower() == "time":
                time_idx = idx
                continue
            for key, aliases in _HOURLY_ALIASES.items():
                if fname in aliases and key not in col_idx:
                    col_idx[key] = idx
        if time_idx < 0 or time_idx >= len(values):
            continue

        times = values[time_idx] or []
        for i, raw_ts in enumerate(times):
            if raw_ts is None:
                continue
            try:
                ts_ms = int(raw_ts)
            except (TypeError, ValueError):
                continue
            bucket_ms = (ts_ms // 3_600_000) * 3_600_000

            picked: dict[str, Any] = {}
            for key, idx in col_idx.items():
                seq = values[idx] if idx < len(values) else []
                raw = seq[i] if i < len(seq) else None
                if raw is None:
                    picked[key] = None
                    continue
                if key in _TEKS_FIELDS:
                    picked[key] = str(raw)
                    continue
                try:
                    num = round(float(raw), _HOURLY_DECIMALS[key])
                except (TypeError, ValueError):
                    picked[key] = None
                    continue
                picked[key] = int(num) if key == "sat" else num

            if all(v is None for v in picked.values()):
                continue
            by_ms[bucket_ms] = HourlyPoint(imei=imei, ts_ms=bucket_ms, **picked)

    return [by_ms[k] for k in sorted(by_ms)]


class NetraClient:
    def __init__(
        self,
        base_url: str,
        org_id: str,
        dashboard_uid: str,
        username: str,
        password: str,
        max_retries: int = 3,
        retry_backoff: tuple[int, ...] = (15, 30, 60),
        timeout_sec: int = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.org_id = str(org_id)
        self.dashboard_uid = dashboard_uid
        self.username = username
        self.password = password
        self.max_retries = max(1, max_retries)
        self.retry_backoff = retry_backoff
        self.timeout_sec = timeout_sec
        self.last_failed_imeis: set[str] = set()

    def _run_with_retry(
        self,
        action_name: str,
        fn,
        on_retry: Callable[[int, int, int], None] | None = None,
    ):
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "%s gagal (percobaan %d/%d): %s",
                    action_name,
                    attempt,
                    self.max_retries,
                    exc,
                )
                if attempt < self.max_retries:
                    delay = self.retry_backoff[min(attempt - 1, len(self.retry_backoff) - 1)]
                    if on_retry is not None:
                        try:
                            on_retry(attempt + 1, self.max_retries, delay)
                        except Exception:
                            pass
                    if delay > 0:
                        time.sleep(delay)
        raise RuntimeError(
            f"{action_name} gagal setelah {self.max_retries} percobaan: {last_exc}"
        ) from last_exc

    def _create_authenticated_session(self) -> requests.Session:
        session = requests.Session()
        resp = session.post(
            f"{self.base_url}/login",
            json={"user": self.username, "password": self.password},
            timeout=self.timeout_sec,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Login gagal (HTTP {resp.status_code}): {resp.text[:200]}")
        session.headers.update({"X-Grafana-Org-Id": self.org_id})
        return session

    def _load_dashboard(self, session: requests.Session) -> dict[str, Any]:
        dash_resp = session.get(
            f"{self.base_url}/api/dashboards/uid/{self.dashboard_uid}",
            timeout=self.timeout_sec,
        )
        if dash_resp.status_code != 200:
            raise RuntimeError(
                f"Gagal mengambil dashboard {self.dashboard_uid} (HTTP {dash_resp.status_code})"
            )
        return dash_resp.json()["dashboard"]

    def _parse_dashboard(
        self, dashboard: dict[str, Any]
    ) -> tuple[list[StationMeta], dict[str, str], str]:
        templating = {
            v.get("name"): v for v in (dashboard.get("templating") or {}).get("list", [])
        }

        imei_to_region: dict[str, str] = {}
        for region_label, imei_pipe in _split_grafana_custom_query(
            str((templating.get("region") or {}).get("query", ""))
        ):
            for imei in imei_pipe.split("|"):
                cleaned = imei.strip()
                if cleaned:
                    imei_to_region[cleaned] = region_label

        imei_to_company_code: dict[str, str] = {}
        imei_to_company_full: dict[str, str] = {}
        for comp_label, imei_pipe in _split_grafana_custom_query(
            str((templating.get("company") or {}).get("query", ""))
        ):
            comp_code = comp_label.split(" - ", 1)[0].strip()
            for imei in imei_pipe.split("|"):
                cleaned = imei.strip()
                if cleaned:
                    imei_to_company_code[cleaned] = comp_code
                    imei_to_company_full[cleaned] = comp_label

        stations: list[StationMeta] = []
        for st_name, imei in _split_grafana_custom_query(
            str((templating.get("station") or {}).get("query", ""))
        ):
            if not imei:
                continue
            stations.append(
                StationMeta(
                    name=st_name,
                    imei=imei,
                    region=imei_to_region.get(imei, "-"),
                    company_code=imei_to_company_code.get(imei, ""),
                    company_full=imei_to_company_full.get(imei, ""),
                )
            )

        if not stations:
            raise RuntimeError("Daftar stasiun kosong pada metadata dashboard Grafana.")

        panel60 = None
        for panel in dashboard.get("panels") or []:
            if panel.get("id") == 60:
                panel60 = panel
                break
        if panel60 is None:
            for panel in dashboard.get("panels") or []:
                if panel.get("type") == "table" and "Historical" in str(panel.get("title", "")):
                    panel60 = panel
                    break

        if panel60 is None or not panel60.get("datasource"):
            raise RuntimeError("Panel tabel Historical TMAT (ID 60) tidak ditemukan di dashboard.")

        datasource = panel60["datasource"]
        if isinstance(datasource, str):
            datasource = {"type": "influxdb", "uid": datasource}

        measurement = DEFAULT_MEASUREMENT
        targets = panel60.get("targets") or []
        if targets:
            match = re.search(r'FROM\s+"([^"]+)"', str(targets[0].get("query", "")), re.IGNORECASE)
            if match:
                measurement = match.group(1)

        return stations, datasource, measurement

    def _query_batch(
        self,
        session: requests.Session,
        datasource: dict[str, str],
        from_ms: int,
        to_ms: int,
        queries: list[dict[str, Any]],
    ) -> dict[str, Any]:
        payload = {
            "from": str(from_ms),
            "to": str(to_ms),
            "queries": [
                {
                    "refId": q["refId"],
                    "datasource": datasource,
                    "rawQuery": True,
                    "policy": "default",
                    "resultFormat": "table",
                    "query": q["query"],
                }
                for q in queries
            ],
        }
        resp = session.post(
            f"{self.base_url}/api/ds/query?ds_type=influxdb",
            json=payload,
            timeout=self.timeout_sec,
        )
        if resp.status_code != 200:
            raise RuntimeError(
                f"Query InfluxDB gagal (HTTP {resp.status_code}): {resp.text[:300]}"
            )
        data = resp.json()
        if "results" not in data:
            raise RuntimeError(f"Respons /api/ds/query tidak memiliki 'results': {str(data)[:200]}")
        return data["results"]

    def open_hourly_context(
        self,
        on_retry: Callable[[int, int, int], None] | None = None,
    ) -> HourlyContext:
        """Authenticate once and load dashboard metadata for reuse across hourly queries."""

        def _execute() -> HourlyContext:
            session = self._create_authenticated_session()
            dashboard = self._load_dashboard(session)
            stations, datasource, measurement = self._parse_dashboard(dashboard)
            return HourlyContext(
                session=session,
                stations=stations,
                datasource=datasource,
                measurement=measurement,
            )

        return self._run_with_retry(
            "Buka konteks dashboard Grafana Netra360", _execute, on_retry=on_retry
        )

    def fetch_hourly_series(
        self,
        hours: int = 3,
        now_wib: datetime | None = None,
        on_retry: Callable[[int, int, int], None] | None = None,
        context: HourlyContext | None = None,
    ) -> HourlyFetch:
        """Fetch one row per station per hour for the last `hours` full hours.

        The window is aligned to WIB hour boundaries so bucket labels match the
        upstream hourly dump. Only finished buckets are requested: the current
        (partial) hour is excluded.
        """
        now_dt = (now_wib or datetime.now(WIB)).astimezone(WIB)
        end_dt = now_dt.replace(minute=0, second=0, microsecond=0)
        start_dt = end_dt - timedelta(hours=max(1, hours))

        def _execute() -> HourlyFetch:
            ctx = context
            if ctx is None:
                session = self._create_authenticated_session()
                dashboard = self._load_dashboard(session)
                stations, datasource, measurement = self._parse_dashboard(dashboard)
                ctx = HourlyContext(
                    session=session,
                    stations=stations,
                    datasource=datasource,
                    measurement=measurement,
                )

            queries = [
                {
                    "refId": st.imei,
                    "query": (
                        f'SELECT {HOURLY_SELECT} FROM "{ctx.measurement}" '
                        f'WHERE ("imei"::tag = \'{st.imei}\') AND $timeFilter '
                        f"GROUP BY time(1h) fill(none)"
                    ),
                }
                for st in ctx.stations
            ]
            results = self._query_batch(
                ctx.session,
                ctx.datasource,
                int(start_dt.timestamp() * 1000),
                int(end_dt.timestamp() * 1000),
                queries,
            )

            points: list[HourlyPoint] = []
            for st in ctx.stations:
                points.extend(_extract_hourly_points(results.get(st.imei, {}), st.imei))
            return HourlyFetch(start_dt, end_dt, ctx.stations, points, results)

        return self._run_with_retry(
            "Ambil deret per jam Grafana Netra360", _execute, on_retry=on_retry
        )

    def fetch_hourly_ranges(
        self,
        context: HourlyContext,
        ranges: list[tuple[str, datetime, datetime]],
        chunk_size: int = 10,
        max_span_days: int = 7,
        on_retry: Callable[[int, int, int], None] | None = None,
        failed_imeis: set[str] | None = None,
    ) -> tuple[list[HourlyPoint], list[str]]:
        """Fetch hourly points for arbitrary (imei, start_dt, end_dt) ranges.

        Each range is split into consecutive segments of at most `max_span_days`
        days and executed in batches of at most `chunk_size` queries using
        explicit InfluxQL time bounds. Failed batches are recorded in `errors`
        without aborting the remaining batches.
        """
        chunk_size = max(1, chunk_size)
        max_span_days = max(1, max_span_days)
        span = timedelta(days=max_span_days)
        self.last_failed_imeis = set()

        segments: list[tuple[str, int, int, str]] = []
        idx = 0
        for imei, start_dt, end_dt in ranges:
            start_utc = (
                start_dt.replace(tzinfo=timezone.utc)
                if start_dt.tzinfo is None
                else start_dt.astimezone(timezone.utc)
            )
            end_utc = (
                end_dt.replace(tzinfo=timezone.utc)
                if end_dt.tzinfo is None
                else end_dt.astimezone(timezone.utc)
            )
            if start_utc >= end_utc:
                continue
            cur = start_utc
            while cur < end_utc:
                nxt = min(cur + span, end_utc)
                from_ms = int(cur.timestamp() * 1000)
                to_ms = int(nxt.timestamp() * 1000)
                if from_ms < to_ms:
                    segments.append((imei, from_ms, to_ms, f"{imei}__{idx}"))
                    idx += 1
                cur = nxt

        dedup: dict[tuple[str, int], HourlyPoint] = {}
        errors: list[str] = []

        for offset in range(0, len(segments), chunk_size):
            batch = segments[offset : offset + chunk_size]
            batch_from_ms = min(s[1] for s in batch)
            batch_to_ms = max(s[2] for s in batch)
            queries = [
                {
                    "refId": ref_id,
                    "query": (
                        f'SELECT {HOURLY_SELECT} FROM "{context.measurement}" '
                        f'WHERE ("imei"::tag = \'{imei}\') '
                        f"AND time >= {from_ms}ms AND time < {to_ms}ms "
                        f"GROUP BY time(1h) fill(none)"
                    ),
                }
                for imei, from_ms, to_ms, ref_id in batch
            ]
            batch_no = offset // chunk_size + 1
            try:
                results = self._run_with_retry(
                    f"Backfill batch {batch_no} Grafana Netra360",
                    lambda bf=batch_from_ms, bt=batch_to_ms, qs=queries: self._query_batch(
                        context.session, context.datasource, bf, bt, qs
                    ),
                    on_retry=on_retry,
                )
            except Exception as exc:
                msg = f"Backfill batch {batch_no} ({len(batch)} segmen) gagal: {exc}"
                logger.warning(msg)
                errors.append(msg)
                batch_imeis = {imei for imei, _f, _t, _ref in batch}
                self.last_failed_imeis.update(batch_imeis)
                if failed_imeis is not None:
                    failed_imeis.update(batch_imeis)
                continue

            for imei, _from_ms, _to_ms, ref_id in batch:
                for point in _extract_hourly_points(results.get(ref_id, {}), imei):
                    dedup[(point.imei, point.ts_ms)] = point

        points = sorted(dedup.values(), key=lambda p: (p.imei, p.ts_ms))
        return points, errors

