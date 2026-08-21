#!/usr/bin/env python3
"""Run the V16-B metadata-only census against the owner-controlled database."""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
for path in (API_ROOT.parent / ".env", API_ROOT / ".env"):
    for key, value in dotenv_values(path).items():
        if value is not None:
            os.environ.setdefault(key, value)
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import sha256_bytes  # noqa: E402
from app.fund_policy.hf_v16_absolute_return_census import assess_feasibility  # noqa: E402


def _iso(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def collect(connection) -> dict:
    catalog = dict(connection.execute(text("""
        SELECT relname, reltuples::bigint
        FROM pg_class
        WHERE relname IN (
          'sharadar_sep','sharadar_sf1','sharadar_tickers','forecast_distributions',
          'fx_rates','stock_splits','company_facts_canonical'
        )
    """)).fetchall())
    ticker = connection.execute(text("""
        SELECT count(*) FILTER (WHERE category IN
                 ('Domestic Common Stock','Domestic Common Stock Primary Class')),
               min(firstpricedate), max(lastpricedate),
               count(*) FILTER (WHERE currency IS NOT NULL),
               count(*) FILTER (WHERE sector IS NOT NULL)
        FROM sharadar_tickers
    """)).one()
    fx_cache = connection.execute(text(
        "SELECT count(*), count(DISTINCT pair), min(fetched_at), max(fetched_at) FROM fx_rates"
    )).one()
    fx_pit = connection.execute(text("""
        SELECT count(*), min(observation_date), max(observation_date),
               count(*) FILTER (WHERE available_at IS NOT NULL),
               count(*) FILTER (WHERE source_payload_hash IS NOT NULL)
        FROM fund_macro_source_vintages WHERE series_id='DEXUSEU'
    """)).one()
    rate_pit = connection.execute(text("""
        SELECT count(*), min(observation_date), max(observation_date),
               count(*) FILTER (WHERE available_at IS NOT NULL),
               count(*) FILTER (WHERE source_payload_hash IS NOT NULL)
        FROM fund_macro_source_vintages WHERE series_id='DGS10'
    """)).one()
    forecasts = connection.execute(text("""
        SELECT count(*), count(DISTINCT symbol), min(run_ts), max(run_ts),
               count(*) FILTER (WHERE invertible)
        FROM forecast_distributions
    """)).one()
    actions = connection.execute(text("""
        SELECT count(*), count(DISTINCT symbol), min(ex_date), max(ex_date)
        FROM stock_splits
    """)).one()
    origins = connection.execute(text("""
        WITH origins AS (
          SELECT (date_trunc('month', d) + interval '1 month - 1 day')::date AS origin
          FROM generate_series(date '2019-01-01', date '2025-07-01', interval '1 month') d
        ), eligible AS (
          SELECT o.origin, count(t.ticker) AS n
          FROM origins o LEFT JOIN sharadar_tickers t
            ON t.category IN ('Domestic Common Stock','Domestic Common Stock Primary Class')
           AND t.firstpricedate <= o.origin
           AND t.lastpricedate IS NOT NULL
           AND t.lastpricedate >= o.origin + 365
          GROUP BY o.origin
        )
        SELECT count(*), count(*) FILTER (WHERE n > 0), min(n), max(n), sum(n),
               min(origin) FILTER (WHERE n > 0), max(origin) FILTER (WHERE n > 0),
               array_agg(origin ORDER BY origin) FILTER (WHERE n = 0)
        FROM eligible
    """)).one()

    first_forecast = _iso(forecasts[2])
    if first_forecast:
        first_forecast = first_forecast[:10]
    return {
        "catalog_row_estimates": catalog,
        "domestic_common_stock_reference_count": ticker[0],
        "ticker_first_price_date": _iso(ticker[1]),
        "ticker_last_price_date": _iso(ticker[2]),
        "ticker_currency_non_null_count": ticker[3],
        "ticker_sector_non_null_count": ticker[4],
        "current_fx_cache_rows": fx_cache[0],
        "current_fx_cache_pair_count": fx_cache[1],
        "current_fx_cache_first_timestamp": _iso(fx_cache[2]),
        "current_fx_cache_last_timestamp": _iso(fx_cache[3]),
        "dexuseu_pit_rows": fx_pit[0],
        "dexuseu_first_observation": _iso(fx_pit[1]),
        "dexuseu_last_observation": _iso(fx_pit[2]),
        "dexuseu_available_at_rows": fx_pit[3],
        "dexuseu_payload_hash_rows": fx_pit[4],
        "dgs10_pit_rows": rate_pit[0],
        "dgs10_first_observation": _iso(rate_pit[1]),
        "dgs10_last_observation": _iso(rate_pit[2]),
        "dgs10_available_at_rows": rate_pit[3],
        "dgs10_payload_hash_rows": rate_pit[4],
        "forecast_distribution_rows": forecasts[0],
        "forecast_symbol_count": forecasts[1],
        "forecast_first_origin": first_forecast,
        "forecast_last_origin": _iso(forecasts[3]),
        "forecast_invertible_count": forecasts[4],
        "split_event_rows": actions[0],
        "split_symbol_count": actions[1],
        "split_first_date": _iso(actions[2]),
        "split_last_date": _iso(actions[3]),
        "frozen_origin_count": origins[0],
        "origins_with_eligible_names": origins[1],
        "eligible_names_per_origin_min": origins[2],
        "eligible_names_per_origin_max": origins[3],
        "ticker_origin_pairs_before_field_missingness": int(origins[4]),
        "first_eligible_origin": _iso(origins[5]),
        "latest_eligible_origin": _iso(origins[6]),
        "missing_eligible_origins": [_iso(value) for value in (origins[7] or [])],
        "price_panel_status": "candidate_source_found_not_field_verified",
        "corporate_action_status": "candidate_sources_found_not_reconciled",
        "eur_fx_status": "candidate_source_found_not_origin_verified",
        "forecast_input_status": "candidate_sources_found_not_common_sample_verified",
        "sector_membership_status": "unassessed_historical_membership",
        "source_candidates": {
            "price_dividends": ["sharadar_sep.closeadj", "sharadar_sep.dividends"],
            "corporate_actions": ["sharadar_sep", "stock_splits"],
            "eur_fx": ["fund_macro_source_vintages:DEXUSEU"],
            "rates": ["fund_macro_source_vintages:DGS10"],
            "multiples": ["sharadar_sf1.datekey", "sharadar_sf1.pe", "sharadar_sf1.ev"],
            "sector": ["sharadar_tickers.sector", "company_profiles.sector"],
        },
    }


def main() -> None:
    url = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("owner database connection is unavailable")
    engine = create_engine(url, connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        coverage = collect(connection)
    assessment = assess_feasibility(coverage)
    artifact = {
        "artifact": "hf_v16_absolute_return_value_blind_input_census_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "contract": "hf-v15-absolute-return-contract-design-2026-08-18.md",
        "database_scope": "owner-controlled Neon research database",
        "coverage": coverage,
        "assessment": assessment,
        "power": {
            "status": "not_computable_on_a_valid_common_sample",
            "reason": "required source gates fail before field-level common-sample formation",
            "overlapping_365_day_horizons_acknowledged": True,
        },
        "limitations": [
            "Catalog counts are PostgreSQL estimates; date and availability counts are bounded aggregates.",
            "Ticker lifespan eligibility is an upper bound before field-level missingness.",
            "Candidate-source discovery is not source admission or common-sample verification.",
            "No price, return, forecast, fundamental, rate, multiple, or FX value was selected.",
        ],
        "authority": {
            "metadata_and_availability_read": True,
            "economic_values_opened": False,
            "historical_execution": False,
            "calibration": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    raw = json.dumps(artifact, sort_keys=True, separators=(",", ":"), default=_iso).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-v16-absolute-return-input-census-v1-2026-08-18.json"
    out.write_bytes(raw)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(raw), "verdict": assessment["verdict"], "blockers": assessment["blockers"]}, sort_keys=True))


if __name__ == "__main__":
    main()
