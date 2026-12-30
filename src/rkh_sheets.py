"""Klien OAuth 2.0 (auto-refresh) dan Google Sheets API v4 (read-only).

Hanya menggunakan pustaka standar Python dan ``requests`` yang sudah ada
di requirements.txt. Tidak ada ketergantungan Google SDK tambahan.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Iterable

import requests

SCOPE_READONLY = "https://www.googleapis.com/auth/spreadsheets.readonly"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

TAB_RKH = (
    "Pengaturan",
    "Referensi",
    "Daftar Form",
    "Akses",
    "RKH Kerja",
    "RKH Project",
    "Real Kerja",
    "Real Project",
    "Verifikasi",
    "Tanda Tangan",
    "Hari Libur",
    "Rekap Form Pemetaan",
)

_SHEET_URL_RE = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]{15,})")
_SHEET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{15,}$")
_AREA_PREFIX_RE = re.compile(r"^([A-Za-z0-9_-]{1,24}):(?!//)(.+)$")


def ekstrak_spreadsheet_id(raw: str) -> str:
    """Ambil ID Google Spreadsheet dari ID murni atau URL penuh."""
    s = str(raw or "").strip()
    if not s:
        raise ValueError("ID atau URL Google Spreadsheet kosong.")
    m = _SHEET_URL_RE.search(s)
    if m:
        return m.group(1)
    if _SHEET_ID_RE.match(s):
        return s
    raise ValueError(f"Format ID/URL Google Spreadsheet tidak dikenali: {s[:60]}")


def parse_rkh_sheets(raw: str) -> list[tuple[str, str]]:
    """Parse env RKH_SHEETS menjadi daftar (label_area, spreadsheet_id).

    Mendukung format:
    - ``THIP:<ID>,SNT:<ID>``
    - ``<ID>`` tanpa prefix
    - URL penuh ``https://docs.google.com/spreadsheets/d/<ID>/edit``
    - ``THIP:https://docs.google.com/spreadsheets/d/<ID>/edit``
    """
    hasil: list[tuple[str, str]] = []
    for bagian in re.split(r"[,;\n]+", str(raw or "")):
        item = bagian.strip()
        if not item:
            continue
        area = ""
        target = item
        m = _AREA_PREFIX_RE.match(item)
        if m:
            area = m.group(1).strip().upper()
            target = m.group(2).strip()
        sid = ekstrak_spreadsheet_id(target)
        hasil.append((area, sid))
    return hasil


def simpan_json_rahasia(path: Path, data: dict) -> None:
    """Tulis file JSON rahasia secara atomik dengan izin 0600."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError(f"Menolak menulis ke symlink: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        dir=str(target.parent),
    )
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def muat_token_oauth(token_path: Path) -> dict:
    """Baca file token OAuth JSON (tolak symlink)."""
    target = Path(token_path)
    if target.is_symlink():
        raise ValueError(f"File token OAuth tidak boleh berupa symlink: {target}")
    if not target.exists():
        raise FileNotFoundError(
            f"Token OAuth Google belum ada di {target}. "
            "Jalankan 'python rkh_auth.py login' terlebih dahulu."
        )
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Format token OAuth tidak valid: {target}")
    return data


def pastikan_access_token(
    token_path: Path,
    session: requests.Session | None = None,
    sekarang: float | None = None,
) -> str:
    """Kembalikan access_token yang masih berlaku; refresh otomatis jika perlu."""
    now = time.time() if sekarang is None else float(sekarang)
    tok = muat_token_oauth(token_path)
    access_token = str(tok.get("access_token") or "").strip()
    expires_at = float(tok.get("expires_at") or 0)
    if access_token and (expires_at - 60.0) > now:
        return access_token

    refresh_token = str(tok.get("refresh_token") or "").strip()
    client_id = str(tok.get("client_id") or "").strip()
    client_secret = str(tok.get("client_secret") or "").strip()
    token_uri = str(tok.get("token_uri") or DEFAULT_TOKEN_URI).strip()
    if not refresh_token or not client_id or not client_secret:
        raise RuntimeError(
            "Token OAuth tidak lengkap (butuh refresh_token, client_id, client_secret). "
            "Jalankan ulang 'python rkh_auth.py login'."
        )

    http = session or requests
    try:
        resp = http.post(
            token_uri,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Gagal menghubungi server OAuth Google saat refresh token: {exc.__class__.__name__}"
        ) from exc

    body: dict = {}
    try:
        parsed = resp.json()
        if isinstance(parsed, dict):
            body = parsed
    except ValueError:
        body = {}

    if resp.status_code != 200 or not body.get("access_token"):
        err_code = str(body.get("error") or f"HTTP {resp.status_code}")
        if "invalid_grant" in err_code or resp.status_code in (400, 401):
            raise RuntimeError(
                f"Token OAuth Google kedaluwarsa atau dicabut ({err_code}). "
                "Jalankan ulang 'python rkh_auth.py login' (pastikan Publishing status "
                "OAuth Consent Screen di GCP sudah 'In production')."
            )
        raise RuntimeError(f"Refresh token OAuth Google gagal ({err_code}).")

    tok["access_token"] = str(body["access_token"])
    tok["expires_at"] = now + float(body.get("expires_in") or 3600)
    if body.get("scope"):
        tok["scope"] = str(body["scope"])
    simpan_json_rahasia(token_path, tok)
    return tok["access_token"]


def _request_dengan_retry(
    http,
    url: str,
    headers: dict[str, str],
    params: dict | list[tuple[str, str]] | None = None,
    backoff: tuple[float, ...] = (2.0, 5.0, 10.0),
) -> requests.Response:
    total = len(backoff) + 1
    terakhir: Exception | None = None
    for idx in range(total):
        try:
            resp = http.get(url, headers=headers, params=params, timeout=30)
        except requests.RequestException as exc:
            terakhir = exc
            if idx < len(backoff):
                time.sleep(backoff[idx])
                continue
            raise RuntimeError(
                f"Gagal mengakses Google Sheets API setelah {total} percobaan: {exc.__class__.__name__}"
            ) from exc

        if resp.status_code == 200:
            return resp
        if resp.status_code in (429, 500, 502, 503, 504) and idx < len(backoff):
            time.sleep(backoff[idx])
            continue
        if resp.status_code == 401:
            raise RuntimeError(
                "Akses Google Sheets API ditolak (HTTP 401). Jalankan ulang 'python rkh_auth.py login'."
            )
        if resp.status_code == 403:
            raise RuntimeError(
                "Akun Google tidak memiliki izin baca ke Spreadsheet ini (HTTP 403)."
            )
        if resp.status_code == 404:
            raise RuntimeError("Spreadsheet tidak ditemukan (HTTP 404). Periksa RKH_SHEETS.")
        raise RuntimeError(f"Google Sheets API mengembalikan HTTP {resp.status_code}.")

    raise RuntimeError(f"Gagal mengakses Google Sheets API: {terakhir}")


def ambil_metadata_sheet(
    spreadsheet_id: str,
    access_token: str,
    session: requests.Session | None = None,
    backoff: tuple[float, ...] = (2.0, 5.0, 10.0),
) -> dict:
    """Ambil judul spreadsheet dan daftar nama tab yang ada."""
    http = session or requests
    headers = {"Authorization": f"Bearer {access_token}"}
    url = f"{SHEETS_API_BASE}/{spreadsheet_id}"
    resp = _request_dengan_retry(
        http,
        url,
        headers=headers,
        params={"fields": "properties.title,sheets.properties.title"},
        backoff=backoff,
    )
    data = resp.json()
    title = str((data.get("properties") or {}).get("title") or "")
    tabs = [
        str((s.get("properties") or {}).get("title") or "")
        for s in (data.get("sheets") or [])
        if (s.get("properties") or {}).get("title")
    ]
    return {"title": title, "tabs": tabs}


def ambil_tab_sheet(
    spreadsheet_id: str,
    access_token: str,
    tab_diinginkan: Iterable[str] = TAB_RKH,
    session: requests.Session | None = None,
    backoff: tuple[float, ...] = (2.0, 5.0, 10.0),
) -> dict[str, list[list]]:
    """Baca beberapa tab Google Sheet secara read-only dalam 1 batchGet."""
    http = session or requests
    headers = {"Authorization": f"Bearer {access_token}"}
    meta = ambil_metadata_sheet(
        spreadsheet_id,
        access_token,
        session=http,
        backoff=backoff,
    )
    ada = set(meta["tabs"])
    diminta = list(tab_diinginkan)
    hasil: dict[str, list[list]] = {t: [] for t in diminta}
    target_tabs = [t for t in diminta if t in ada]
    if not target_tabs:
        return hasil

    params: list[tuple[str, str]] = [
        ("valueRenderOption", "UNFORMATTED_VALUE"),
        ("dateTimeRenderOption", "SERIAL_NUMBER"),
    ]
    for tab in target_tabs:
        safe_tab = tab.replace("'", "''")
        params.append(("ranges", f"'{safe_tab}'!A:ZZ"))

    url = f"{SHEETS_API_BASE}/{spreadsheet_id}/values:batchGet"
    resp = _request_dengan_retry(
        http,
        url,
        headers=headers,
        params=params,
        backoff=backoff,
    )
    payload = resp.json()
    value_ranges = payload.get("valueRanges") or []
    for tab, vr in zip(target_tabs, value_ranges):
        vals = vr.get("values") or []
        if isinstance(vals, list):
            hasil[tab] = vals
    return hasil
