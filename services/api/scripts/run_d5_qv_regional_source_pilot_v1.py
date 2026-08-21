"""Run one bounded public-metadata/source-content QV regional pilot."""

from __future__ import annotations

import json
import pathlib
import sys
from datetime import date

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.d5_qv_regional_source_pilot import (  # noqa: E402
    AUTHORITY, EUROPE_COUNTRIES, canonical_bytes, sha256_bytes,
    summarize_edinet_probe, summarize_filing_index, summarize_xbrl_json,
)


ROOT = pathlib.Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "docs/fund/d5-qv-regional-source-pilot-result-v1-2026-08-18.json"
BASE = "https://filings.xbrl.org"
HEADERS = {"User-Agent": "InvestCopilotResearch/1.0"}


def main() -> int:
    session = requests.Session()
    session.headers.update(HEADERS)
    europe = []
    for country in EUROPE_COUNTRIES:
        response = session.get(
            f"{BASE}/api/filings",
            params={"filter[country]": country, "page[size]": 1, "sort": "-processed"},
            timeout=20,
        )
        response.raise_for_status()
        index = summarize_filing_index(country, response.json())
        item = {"index": index, "sample": None}
        if index["latest"] is not None:
            sample_response = session.get(BASE + index["latest"]["json_url"], timeout=30)
            sample_response.raise_for_status()
            item["sample"] = summarize_xbrl_json(
                country, sample_response.json(), sample_response.content,
            )
        europe.append(item)

    edinet_response = session.get(
        "https://api.edinet-fsa.go.jp/api/v2/documents.json",
        params={"date": date(2026, 8, 17).isoformat(), "type": 2},
        timeout=20,
    )
    edinet = summarize_edinet_probe(edinet_response.status_code, edinet_response.json())
    eodhd_demo = []
    for symbol in ("BMW.XETRA", "7203.TSE"):
        response = session.get(
            f"https://eodhd.com/api/fundamentals/{symbol}",
            params={"api_token": "demo", "fmt": "json"},
            timeout=20,
        )
        eodhd_demo.append({
            "symbol": symbol,
            "http_status": response.status_code,
            "body_sha256": sha256_bytes(response.content),
            "economic_values_retained": False,
        })
    samples = [item["sample"] for item in europe if item["sample"] is not None]
    complete_fields = sorted(set.intersection(*(
        {field for field, present in sample["field_presence"].items() if present}
        for sample in samples
    ))) if samples else []
    payload = {
        "schema_version": "1.0",
        "artifact": "d5_qv_regional_source_pilot_result",
        "as_of": "2026-08-18",
        "europe": {
            "source": "filings.xbrl.org public API",
            "queries": europe,
            "fields_present_in_every_nonempty_sample": complete_fields,
            "disposition": "PARTIAL_FILING_SOURCE_NOT_COMPLETE_QV_PANEL",
        },
        "japan": {
            "source": "Japan FSA EDINET API v2",
            "probe": edinet,
            "disposition": "REGISTER_FREE_API_KEY_BEFORE_FIXED_SAMPLE",
        },
        "price_and_security_bridge": {
            "candidate": "EODHD bounded sample",
            "status": "NON_US_DEMO_FORBIDDEN_OWNER_CREDENTIAL_REQUIRED",
            "demo_probes": eodhd_demo,
            "required": [
                "active_and_delisted_identity", "raw_and_total_return prices",
                "corporate actions", "historical market capitalization", "currency",
            ],
        },
        "decision": {
            "selected_market_backtest_ready": False,
            "europe_filing_normalization_pilot": True,
            "japan_filing_pilot": False,
            "reason": (
                "European samples expose many core IFRS fields but not every frozen QV input; "
                "Germany is absent in the tested index, EDINET needs a key, and no admitted "
                "price/delisting/security bridge exists."
            ),
        },
        "raw_economic_values_retained": False,
        "authority": AUTHORITY,
    }
    payload["content_sha256"] = sha256_bytes(canonical_bytes(payload))
    OUTPUT.write_bytes(canonical_bytes(payload))
    print(json.dumps({
        "output": str(OUTPUT), "content_sha256": payload["content_sha256"],
        "selected_market_backtest_ready": False, "trades": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
