from __future__ import annotations

import re
from typing import Iterable


def parse_station_name(
    station_name: str,
    company_code: str = "",
    known_company_codes: Iterable[str] = (),
) -> tuple[str, str, str]:
    """Split a Grafana station name into (PT, Estate, Block)."""
    cleaned = station_name.strip()
    if " - " in cleaned:
        prefix, block = [part.strip() for part in cleaned.split(" - ", 1)]
    else:
        prefix, block = cleaned, "-"

    comp = company_code.strip()

    if " " in prefix:
        parts = prefix.split(None, 1)
        pt = comp or parts[0]
        estate = parts[1].strip()
        return pt, estate, block

    if comp:
        return comp, prefix, block

    sorted_codes = sorted(
        (c.strip() for c in known_company_codes if c.strip()), key=len, reverse=True
    )
    for code in sorted_codes:
        if prefix == code or prefix.startswith(code):
            return code, prefix, block

    stripped_digits = re.sub(r"\d+$", "", prefix)
    if stripped_digits and stripped_digits != prefix:
        return stripped_digits, prefix, block

    return prefix, prefix, block
