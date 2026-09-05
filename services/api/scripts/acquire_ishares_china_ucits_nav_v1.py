#!/usr/bin/env python3
"""Acquire official iShares hypothetical-growth NAV series for CNE1 research."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/china-equity-v1/ishares-official-nav"
PRODUCTS = {
    "ICHN": "https://www.ishares.com/ch/individual/en/products/308751/ishares-msci-china-ucits-etf",
    "CNYA": "https://www.ishares.com/ch/individual/en/products/273192/ishares-msci-china-a-ucits-etf",
    "EMIM": "https://www.ishares.com/ch/individual/en/products/264659/ishares-msci-emerging-markets-imi-ucits-etf",
    "EXCH": "https://www.ishares.com/ch/individual/en/products/315592/ishares-msci-em-ex-china-ucits-etf",
}
PATTERN = re.compile(
    r"Date\.UTC\((\d{4}),(\d{1,2}),(\d{1,2})\),y:Number\(\(([-+0-9.eE]+)\)\.toFixed\(2\)\)"
)


def parse_performance_data(html: str) -> list[dict]:
    marker = "var performanceData = ["
    start = html.find(marker)
    if start < 0:
        raise ValueError("performanceData marker missing")
    end = html.find("];", start)
    if end < 0:
        raise ValueError("performanceData terminator missing")
    rows = []
    for year, month0, day, value in PATTERN.findall(html[start:end]):
        rows.append({
            "date": f"{int(year):04d}-{int(month0) + 1:02d}-{int(day):02d}",
            "growth_of_10000_usd": float(value),
        })
    if len(rows) < 250 or rows[0]["growth_of_10000_usd"] != 10000.0:
        raise ValueError("performanceData failed count or starting-value contract")
    if len({row["date"] for row in rows}) != len(rows):
        raise ValueError("performanceData contains duplicate dates")
    return rows


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest = {
        "artifact": "ishares_china_ucits_official_nav_manifest_v1",
        "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
        "authority": {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")},
        "series": {},
    }
    for symbol, url in PRODUCTS.items():
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 CNE1 research"})
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
        rows = parse_performance_data(body.decode("utf-8"))
        target = OUT / f"{symbol.lower()}-official-growth.json"
        target.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n", encoding="ascii")
        manifest["series"][symbol] = {
            "source_url": url,
            "source_html_sha256": hashlib.sha256(body).hexdigest(),
            "output_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "observations": len(rows),
            "first": rows[0],
            "last": rows[-1],
            "units": "official share-class USD NAV total-return growth of hypothetical 10000, gross income reinvested where applicable",
        }
    target = OUT / "manifest.json"
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
