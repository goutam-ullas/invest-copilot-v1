"""Acquire official ETF metadata/holdings and measure current US QV fidelity."""

from __future__ import annotations

import json
import os
import pathlib
import sys
from datetime import date

import requests
from dotenv import dotenv_values
from sqlalchemy import create_engine

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.d5_factor_satellite_f1_holdings import parse_spyi_xlsx  # noqa: E402
from app.fund_policy.d5_factor_satellite_f2a_us_pit_data import (  # noqa: E402
    MIN_ADV_USD, MIN_PRICE_USD, _adv_asof, _fundamentals_before, _prices_asof,
    quality_components, value_components,
)
from app.fund_policy.d5_qv_equity_etf_fidelity import (  # noqa: E402
    PRODUCTS, build_result, canonical_bytes, parse_holdings, parse_product,
    score_qv_universe, sha256_bytes,
)

PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d5-qv-equity-etf-fidelity-v1"
OUTPUT = ROOT / "docs/fund/d5-qv-equity-etf-fidelity-result-v1-2026-08-18.json"
AS_OF = date(2026, 8, 17)
SCREENER = "https://www.ishares.com/varnish-api/blk-product-screener-server/api/v1/product-screener/product-data"
HOLDINGS = "https://www.blackrock.com/varnish-api/uk-retail01-product-data/product-data/api/v2/get-product-data"
SPYI = "https://www.ssga.com/library-content/products/fund-data/etfs/emea/holdings-daily-emea-en-spyi-gy.xlsx"


def _write_private(path: pathlib.Path, body: bytes) -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PRIVATE, 0o700)
    path.write_bytes(body)
    os.chmod(path, 0o600)


def _current_scores(database_url: str) -> dict:
    engine = create_engine(database_url, connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            prices = _prices_asof(connection, AS_OF, window=5)
            adv = _adv_asof(connection, AS_OF)
            filings = _fundamentals_before(connection, AS_OF)
            rows = []
            for ticker, current in prices.items():
                if current["close"] < MIN_PRICE_USD or adv.get(ticker, 0) < MIN_ADV_USD:
                    continue
                filing = filings.get(ticker) or {}
                rows.append({
                    "ticker": ticker,
                    "value_components": value_components(filing, current["close"]),
                    "quality_components": quality_components(filing),
                })
            return score_qv_universe(rows)
        finally:
            transaction.rollback()


def main() -> int:
    env = dotenv_values(ROOT / "services/.env")
    database_url = env.get("NEON_CONN_STR")
    if not database_url:
        raise RuntimeError("NEON_CONN_STR is required")
    session = requests.Session()
    session.headers.update({"User-Agent": "InvestCopilotResearch/1.0"})
    screener_response = session.get(SCREENER, params={
        "country": "nl", "language": "nl", "siteName": "ishares-nl", "userType": "individual",
    }, timeout=30)
    screener_response.raise_for_status()
    _write_private(PRIVATE / "ishares-nl-product-screener.json", screener_response.content)
    screener_payload = screener_response.json()
    products = {role: parse_product(screener_payload, expected) for role, expected in PRODUCTS.items()}
    snapshots, bindings = {}, {
        "dutch_product_screener": {"sha256": sha256_bytes(screener_response.content), "economic_outcomes": False}
    }
    for role, expected in PRODUCTS.items():
        response = session.get(HOLDINGS, params={
            "appType": "PRODUCT_PAGE", "appSubType": "ISHARES", "targetSite": "ishares-uk",
            "locale": "en_GB", "portfolioId": expected["product_id"], "component": "holdings",
            "userType": "individual", "asOfDate": AS_OF.strftime("%Y%m%d"),
        }, timeout=30)
        response.raise_for_status()
        _write_private(PRIVATE / f"{role.lower()}-holdings.json", response.content)
        snapshots[role] = parse_holdings(response.content, role, expected)
        bindings[role] = {"sha256": sha256_bytes(response.content), "as_of": snapshots[role]["as_of"]}
    spyi_response = session.get(SPYI, timeout=30)
    spyi_response.raise_for_status()
    _write_private(PRIVATE / "spyi-holdings.xlsx", spyi_response.content)
    spyi = parse_spyi_xlsx(spyi_response.content)
    bindings["SPYI"] = {"sha256": sha256_bytes(spyi_response.content), "as_of": spyi["as_of"]}
    result = build_result(products, snapshots, spyi, _current_scores(str(database_url)), bindings)
    OUTPUT.write_bytes(canonical_bytes(result))
    print(json.dumps({
        "output": str(OUTPUT), "content_sha256": result["content_sha256"],
        "historical_outcomes_accessed": False, "trades": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
