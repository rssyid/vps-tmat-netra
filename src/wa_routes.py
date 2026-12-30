"""Pembaca konfigurasi routing WhatsApp bersama (~/.hermes/wa-routes.json).

Dipakai bersama oleh wa_harian.py / kirim_wa.sh (TMAT IoT) dan rkh_wa.py /
kirim_wa_rkh.sh (RKH & Realisasi WM). Jika file belum ada, fungsi muat
mengembalikan None sehingga pemanggil tetap kompatibel mundur ke .env.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

WA_ID_RE = re.compile(r"^628\d{7,12}$")


def normalisasi_no_wa(raw: str | int | float | None) -> str:
    """Ubah nomor WA Indonesia (08..., 8..., +628...) menjadi format 628..."""
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, float) and raw.is_integer():
        teks = str(int(raw))
    else:
        teks = str(raw)
    digit = re.sub(r"\D+", "", teks)
    if not digit:
        return ""
    if digit.startswith("0"):
        digit = "62" + digit[1:]
    elif digit.startswith("8"):
        digit = "62" + digit
    return digit


def valid_no_wa_id(nomor: str | None) -> bool:
    """Validasi nomor HP WhatsApp Indonesia (628 diikuti 7-12 digit)."""
    return bool(nomor and WA_ID_RE.match(nomor))


def jalur_wa_routes() -> Path:
    """Ambil lokasi file wa-routes.json dari env atau HERMES_HOME."""
    override = os.getenv("WA_ROUTES_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    hermes_home = os.getenv("HERMES_HOME", "").strip()
    base = Path(hermes_home).expanduser() if hermes_home else Path.home() / ".hermes"
    return base / "wa-routes.json"


def muat_wa_routes(path: Path | None = None) -> dict | None:
    """Muat wa-routes.json secara aman (tolak symlink). None jika belum ada."""
    target = Path(path) if path is not None else jalur_wa_routes()
    if target.is_symlink():
        raise ValueError(f"File routing WA tidak boleh berupa symlink: {target}")
    if not target.exists():
        return None
    if not target.is_file():
        raise ValueError(f"File routing WA bukan file reguler: {target}")
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Isi wa-routes.json tidak valid: {target}")
    return data


def _filter_cocok(filters: list[str] | None, filter_value: str) -> bool:
    bersih_filters = [
        str(f).strip().lower() for f in (filters or []) if str(f).strip()
    ]
    if not bersih_filters:
        return True
    nilai = str(filter_value or "").strip().lower()
    if not nilai:
        return False
    return nilai in set(bersih_filters)


def penerima_topik(
    routes: dict,
    app_id: str,
    topic_id: str,
    filter_value: str = "",
) -> list[dict]:
    """Kembalikan penerima aktif yang berlangganan (app_id, topic_id)."""
    hasil: list[dict] = []
    sudah: set[str] = set()
    app_key = str(app_id or "").strip().lower()
    topic_key = str(topic_id or "").strip().lower()
    for rcpt in routes.get("recipients") or []:
        if not isinstance(rcpt, dict) or not rcpt.get("enabled", True):
            continue
        phone = normalisasi_no_wa(rcpt.get("phone"))
        if not valid_no_wa_id(phone) or phone in sudah:
            continue
        subs = rcpt.get("subscriptions") or []
        cocok = False
        for sub in subs:
            if not isinstance(sub, dict):
                continue
            if (
                str(sub.get("appId") or "").strip().lower() == app_key
                and str(sub.get("topicId") or "").strip().lower() == topic_key
                and _filter_cocok(sub.get("filters"), filter_value)
            ):
                cocok = True
                break
        if cocok:
            sudah.add(phone)
            hasil.append(
                {
                    "id": str(rcpt.get("id") or ""),
                    "name": str(rcpt.get("name") or phone).strip(),
                    "phone": phone,
                }
            )
    return hasil


def konfigurasi_rkh_personal(routes: dict | None) -> dict:
    """Ambil aturan pengingat personal RKH dari wa-routes.json + pengaman env."""
    env_override = normalisasi_no_wa(os.getenv("RKH_WA_OVERRIDE_NOMOR", ""))
    if routes is None:
        return {
            "mode": "override" if valid_no_wa_id(env_override) else "live",
            "overridePhone": env_override if valid_no_wa_id(env_override) else "",
            "areas": [],
            "exclude": [],
        }

    cfg = routes.get("rkhPersonal")
    if not isinstance(cfg, dict):
        cfg = {}
    mode = str(cfg.get("mode") or "off").strip().lower()
    if mode not in ("off", "override", "live"):
        mode = "off"
    override_phone = normalisasi_no_wa(cfg.get("overridePhone") or "")
    if not valid_no_wa_id(override_phone):
        override_phone = ""
    areas = [
        str(a).strip().upper()
        for a in (cfg.get("areas") or [])
        if str(a).strip()
    ]
    exclude = [
        str(x).strip()
        for x in (cfg.get("exclude") or [])
        if str(x).strip()
    ]

    # Pengaman ekstra: env RKH_WA_OVERRIDE_NOMOR selalu memaksa mode override.
    if valid_no_wa_id(env_override):
        mode = "override"
        override_phone = env_override

    return {
        "mode": mode,
        "overridePhone": override_phone,
        "areas": areas,
        "exclude": exclude,
    }
