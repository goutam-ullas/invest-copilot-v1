#!/usr/bin/env python3
"""Acquire bounded dividend-adjusted discovery histories for CNE1."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/china-equity-v1/fmp-adjusted"
SYMBOLS = {
    "VT": "global_equity_discovery_control",
    "VWO": "broad_em_discovery_control",
    "MCHI": "broad_china_discovery_proxy",
    "ASHR": "mainland_a_share_discovery_proxy",
    "FXI": "offshore_large_cap_discovery_proxy",
    "EMXC": "em_ex_china_discovery_proxy",
}
ENDPOINT = "https://financialmodelingprep.com/stable/historical-price-eod/dividend-adjusted"


def _env() -> dict[str, str]:
    values = {}
    for path in (ROOT / "services/.env", ROOT / "services/api/.env"):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("'\"")
    return values


def _write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(raw)
        temporary = Path(handle.name)
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def main() -> int:
    if OUT.exists():
        raise ValueError("China discovery output already exists")
    key = _env().get("FMP_API_KEY", "")
    if not key:
        raise ValueError("FMP_API_KEY is required")
    records = []
    for symbol, role in SYMBOLS.items():
        query = urlencode({"symbol": symbol, "from": "2003-01-01", "to": "2026-08-29", "apikey": key})
        with urlopen(f"{ENDPOINT}?{query}", timeout=30) as response:
            raw = response.read()
        if key.encode() in raw:
            raise ValueError("provider response echoed API key")
        payload = json.loads(raw)
        if not isinstance(payload, list) or len(payload) < 500:
            raise ValueError(f"{symbol} history is absent or too short")
        dates = sorted(str(row["date"]) for row in payload)
        values = [float(row["adjClose"]) for row in payload]
        if min(values) <= 0:
            raise ValueError(f"{symbol} adjusted values are invalid")
        filename = f"{symbol.lower()}-dividend-adjusted.json"
        _write(OUT / filename, raw)
        records.append({
            "symbol": symbol,
            "role": role,
            "file": filename,
            "rows": len(payload),
            "first_date": dates[0],
            "last_date": dates[-1],
            "sha256": hashlib.sha256(raw).hexdigest(),
            "units": "USD dividend-adjusted ETF level",
            "evidence_grade": "DISCOVERY_PROXY_NOT_UCITS_OR_INDEX_HISTORY",
        })
    manifest = {
        "schema_version": "1.0",
        "artifact": "china_equity_discovery_acquisition_v1",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "provider": "Financial Modeling Prep",
        "endpoint_without_key": ENDPOINT,
        "records": records,
        "authority": dict(AUTHORITY),
    }
    _write(OUT / "manifest.json", (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("ascii"))
    return 0


AUTHORITY = {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")}


if __name__ == "__main__":
    raise SystemExit(main())
