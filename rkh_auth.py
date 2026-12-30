#!/usr/bin/env python3
"""Setup dan verifikasi OAuth 2.0 read-only Google Sheets untuk RKH WM.

Contoh penggunaan di VPS:
  .venv/bin/python rkh_auth.py login
  .venv/bin/python rkh_auth.py login --listen --port 8765
  .venv/bin/python rkh_auth.py cek
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aturan import muat_env  # noqa: E402
from src.rkh_sheets import (  # noqa: E402
    DEFAULT_TOKEN_URI,
    SCOPE_READONLY,
    TAB_RKH,
    ambil_metadata_sheet,
    parse_rkh_sheets,
    pastikan_access_token,
    simpan_json_rahasia,
)

DEFAULT_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"


def _buat_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _muat_client_config(client_path: Path) -> dict:
    if not client_path.exists():
        raise FileNotFoundError(
            f"File OAuth client JSON belum ditemukan di {client_path}. "
            "Unduh kredensial OAuth Desktop Client dari Google Cloud Console "
            "dan simpan di lokasi tersebut."
        )
    raw = json.loads(client_path.read_text(encoding="utf-8"))
    cfg = raw.get("installed") or raw.get("web") or raw
    client_id = str(cfg.get("client_id") or "").strip()
    client_secret = str(cfg.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise ValueError("File client JSON tidak memiliki client_id/client_secret yang valid.")
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "auth_uri": str(cfg.get("auth_uri") or DEFAULT_AUTH_URI),
        "token_uri": str(cfg.get("token_uri") or DEFAULT_TOKEN_URI),
    }


def _ekstrak_code_dari_input(masukan: str, expected_state: str) -> str:
    teks = masukan.strip()
    if not teks:
        raise ValueError("Input URL/kode kosong.")
    if teks.startswith(("http://", "https://")):
        parsed = urlparse(teks)
        if parsed.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("Host URL redirect tidak valid (harus 127.0.0.1 atau localhost).")
        qs = parse_qs(parsed.query)
        if qs.get("error"):
            raise ValueError(f"Otorisasi ditolak Google: {qs['error'][0]}")
        state = (qs.get("state") or [""])[0]
        if not state or not hmac.compare_digest(state, expected_state):
            raise ValueError("Parameter state tidak cocok. Ulangi proses login.")
        code = (qs.get("code") or [""])[0].strip()
        if not code:
            raise ValueError("Parameter code tidak ditemukan di URL redirect.")
        return code
    return teks


def _tunggu_callback_lokal(port: int, expected_state: str, timeout_sec: int = 300) -> str:
    hasil: dict[str, str] = {}
    selesai = threading.Event()

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if qs.get("error"):
                hasil["error"] = f"Otorisasi ditolak Google: {qs['error'][0]}"
                pesan = "Otorisasi gagal. Anda bisa menutup tab ini."
                status = 400
            else:
                state = (qs.get("state") or [""])[0]
                code = (qs.get("code") or [""])[0].strip()
                if not state or not hmac.compare_digest(state, expected_state) or not code:
                    hasil["error"] = "Callback OAuth tidak valid (state atau code tidak cocok)."
                    pesan = "Callback tidak valid. Ulangi proses login."
                    status = 400
                else:
                    hasil["code"] = code
                    pesan = "Login Google Sheets berhasil. Anda bisa kembali ke terminal VPS dan menutup tab ini."
                    status = 200
            body = f"<html><body style='font-family:sans-serif;padding:24px'>{pesan}</body></html>".encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            selesai.set()

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if not selesai.wait(timeout=timeout_sec):
            raise TimeoutError(f"Tidak ada callback OAuth diterima dalam {timeout_sec} detik.")
    finally:
        server.shutdown()
        server.server_close()
    if "error" in hasil:
        raise ValueError(hasil["error"])
    return hasil["code"]


def cmd_login(args: argparse.Namespace) -> int:
    client_path = Path(args.client or os.getenv("RKH_OAUTH_CLIENT_FILE") or (ROOT / "data" / "google_oauth_client.json"))
    token_path = Path(args.token or os.getenv("RKH_OAUTH_TOKEN_FILE") or (ROOT / "data" / "google_oauth_token.json"))
    client = _muat_client_config(client_path)
    verifier, challenge = _buat_pkce()
    state = secrets.token_urlsafe(24)
    redirect_uri = f"http://127.0.0.1:{args.port}/callback"

    params = {
        "client_id": client["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE_READONLY,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"{client['auth_uri']}?{urlencode(params)}"
    print("1. Buka URL ini di browser HP atau laptop Anda:")
    print()
    print(auth_url)
    print()
    if args.listen:
        print(f"2. Menunggu callback di {redirect_uri} (gunakan SSH port-forward bila perlu)...")
        code = _tunggu_callback_lokal(args.port, state)
    else:
        print("2. Setelah menyetujui akses read-only, browser akan mengarah ke http://127.0.0.1:... (normal jika halaman gagal dibuka).")
        masukan = input("3. Tempel URL redirect lengkap dari address bar browser: ")
        code = _ekstrak_code_dari_input(masukan, state)

    resp = requests.post(
        client["token_uri"],
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
        timeout=20,
    )
    body = resp.json() if resp.content else {}
    if resp.status_code != 200 or not body.get("access_token"):
        err = body.get("error") or f"HTTP {resp.status_code}"
        print(f"Gagal menukar kode OAuth: {err}", file=sys.stderr)
        return 1
    refresh_token = str(body.get("refresh_token") or "").strip()
    if not refresh_token:
        print(
            "Google tidak mengembalikan refresh_token. "
            "Cabut izin aplikasi di https://myaccount.google.com/permissions lalu ulangi login.",
            file=sys.stderr,
        )
        return 1

    token_data = {
        "access_token": str(body["access_token"]),
        "refresh_token": refresh_token,
        "expires_at": time.time() + float(body.get("expires_in") or 3600),
        "scope": str(body.get("scope") or SCOPE_READONLY),
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "token_uri": client["token_uri"],
    }
    simpan_json_rahasia(token_path, token_data)
    print(f"Token OAuth berhasil disimpan ke {token_path} (izin 0600).")
    print("Pengingat: pastikan Publishing status OAuth Consent Screen di GCP sudah 'In production' agar token tidak kedaluwarsa setiap 7 hari.")
    return 0


def cmd_cek(args: argparse.Namespace) -> int:
    token_path = Path(args.token or os.getenv("RKH_OAUTH_TOKEN_FILE") or (ROOT / "data" / "google_oauth_token.json"))
    raw_sheets = os.getenv("RKH_SHEETS", "").strip()
    if not raw_sheets:
        print("RKH_SHEETS belum diisi di .env.", file=sys.stderr)
        return 2
    sheets = parse_rkh_sheets(raw_sheets)
    token = pastikan_access_token(token_path)
    print(f"Token OAuth valid ({token_path}). Memeriksa {len(sheets)} spreadsheet...")
    for idx, (area, sid) in enumerate(sheets, 1):
        meta = ambil_metadata_sheet(sid, token)
        ada = set(meta["tabs"])
        ditemukan = [t for t in TAB_RKH if t in ada]
        hilang = [t for t in TAB_RKH if t not in ada]
        label = area or f"Sheet #{idx}"
        print(f"- {label}: {meta['title']} ({len(ditemukan)}/{len(TAB_RKH)} tab dikenal)")
        if hilang:
            print(f"  Tab tidak ditemukan (opsional/cek): {', '.join(hilang)}")
    return 0


def main() -> int:
    muat_env()
    parser = argparse.ArgumentParser(description="Setup OAuth 2.0 Google Sheets read-only untuk RKH WM.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_login = sub.add_parser("login", help="Otorisasi akun Google (scope spreadsheets.readonly).")
    p_login.add_argument("--client", default="", help="Path file google_oauth_client.json")
    p_login.add_argument("--token", default="", help="Path output google_oauth_token.json")
    p_login.add_argument("--listen", action="store_true", help="Tangkap callback otomatis di localhost (untuk SSH port-forward)")
    p_login.add_argument("--port", type=int, default=8765, help="Port callback lokal (bawaan: 8765)")
    p_login.set_defaults(func=cmd_login)

    p_cek = sub.add_parser("cek", help="Uji refresh token dan akses baca semua RKH_SHEETS.")
    p_cek.add_argument("--token", default="", help="Path file google_oauth_token.json")
    p_cek.set_defaults(func=cmd_cek)

    args = parser.parse_args()
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
