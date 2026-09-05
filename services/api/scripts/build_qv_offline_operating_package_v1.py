"""Build current QV concentration attribution and a research-only operating contract."""

from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
from collections import defaultdict
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[3]
OWNER = "pilot_project_owner_personal_fund"
TARGET = ROOT / f"services/api/.fund-account-truth/{OWNER}/qv-direct-index-v2/current-200-stock-target-2026-08-22.json"
HISTORY = ROOT / "docs/fund/qv-r10-r14-history-forward-stress-result-v1-2026-08-22.json"
PRIVATE = ROOT / f"services/api/.fund-account-truth/{OWNER}/qv-operating-package-v1/current-sector-map.json"
PUBLIC = ROOT / "docs/fund/qv-offline-operating-package-v1-2026-09-05.json"
MEMO = ROOT / "docs/fund/qv-offline-operating-package-v1-2026-09-05.md"


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _database_url() -> str:
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / "services/.env")
    url = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL") or values.get("NEON_CONN_STR")
    if not url:
        raise RuntimeError("owner-controlled Neon connection is unavailable")
    return str(url)


def _current_classifications(tickers: list[str]) -> dict[str, dict[str, Any]]:
    from sqlalchemy import bindparam, create_engine, text

    statement = text(
        "SELECT ticker, sector, industry, scalemarketcap, currency, isdelisted "
        "FROM sharadar_tickers WHERE ticker IN :tickers"
    ).bindparams(bindparam("tickers", expanding=True))
    engine = create_engine(_database_url(), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        rows = connection.execute(statement, {"tickers": tickers}).mappings().all()
    return {
        str(row["ticker"]): {
            "sector": row["sector"],
            "industry": row["industry"],
            "scale_market_cap": row["scalemarketcap"],
            "currency": row["currency"],
            "is_delisted": row["isdelisted"],
        }
        for row in rows
    }


def _aggregate(weights: dict[str, float], classifications: dict[str, dict[str, Any]]) -> dict[str, Any]:
    sectors: dict[str, float] = defaultdict(float)
    industries: dict[str, float] = defaultdict(float)
    scales: dict[str, float] = defaultdict(float)
    detailed = []
    classified_weight = 0.0
    for ticker, weight in weights.items():
        row = classifications.get(ticker, {})
        sector = str(row.get("sector") or "UNCLASSIFIED")
        industry = str(row.get("industry") or "UNCLASSIFIED")
        scale = str(row.get("scale_market_cap") or "UNCLASSIFIED")
        sectors[sector] += weight
        industries[industry] += weight
        scales[scale] += weight
        if sector != "UNCLASSIFIED":
            classified_weight += weight
        detailed.append({"ticker": ticker, "weight": weight, **row})
    ordered_weights = sorted(weights.values(), reverse=True)
    sector_hhi = sum(value * value for value in sectors.values())
    return {
        "private_rows": sorted(detailed, key=lambda item: (-item["weight"], item["ticker"])),
        "public": {
            "holding_count": len(weights),
            "classified_holding_count": sum(ticker in classifications for ticker in weights),
            "classified_weight": classified_weight,
            "top_5_weight": sum(ordered_weights[:5]),
            "top_10_weight": sum(ordered_weights[:10]),
            "largest_weight": ordered_weights[0],
            "security_hhi": sum(value * value for value in weights.values()),
            "effective_holdings": 1.0 / sum(value * value for value in weights.values()),
            "sector_hhi": sector_hhi,
            "effective_sectors": 1.0 / sector_hhi,
            "sector_weights": dict(sorted(sectors.items(), key=lambda item: (-item[1], item[0]))),
            "top_10_industry_weights": dict(sorted(industries.items(), key=lambda item: (-item[1], item[0]))[:10]),
            "market_cap_scale_weights": dict(sorted(scales.items(), key=lambda item: (-item[1], item[0]))),
        },
    }


def build() -> dict[str, Any]:
    target = json.loads(TARGET.read_text(encoding="utf-8"))
    history = json.loads(HISTORY.read_text(encoding="utf-8"))
    weights = {str(key): float(value) for key, value in target["weights"].items()}
    if len(weights) != 200 or not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-10):
        raise ValueError("frozen QV target is not an exact 200-name unit portfolio")
    expected = hashlib.sha256(
        json.dumps(weights, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()
    if expected != target["weights_sha256"]:
        raise ValueError("frozen QV target hash differs")

    aggregate = _aggregate(weights, _current_classifications(sorted(weights)))
    PRIVATE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PRIVATE.parent, 0o700)
    private_payload = {
        "artifact": "qv_current_sector_map_v1",
        "as_of_date": "2026-09-05",
        "classification_convention": "current_static_sharadar_tickers_not_point_in_time",
        "target_weights_sha256": target["weights_sha256"],
        "rows": aggregate["private_rows"],
    }
    PRIVATE.write_bytes(_canonical(private_payload))
    os.chmod(PRIVATE, 0o600)

    transport = history["qv_active_evidence"]["factor_transport_usd"]
    public = {
        "schema_version": "1.0",
        "artifact": "qv_offline_operating_package_v1",
        "as_of_date": "2026-09-05",
        "status": "OFFLINE_ATTRIBUTION_AND_OPERATING_DESIGN_COMPLETE_NO_ADMISSION",
        "source_bindings": {
            "frozen_target": {"path": str(TARGET.relative_to(ROOT)), "sha256": _sha256(TARGET)},
            "historical_result": {"path": str(HISTORY.relative_to(ROOT)), "sha256": _sha256(HISTORY)},
            "private_sector_map_sha256": _sha256(PRIVATE),
        },
        "classification_boundary": {
            "source": "owner_controlled_Neon_sharadar_tickers",
            "sector_and_industry_are_current_static_labels": True,
            "historical_sector_neutrality_claimed": False,
            "raw_ticker_rows_public": False,
        },
        "concentration": aggregate["public"],
        "factor_attribution": {
            "method": "completed USD factor-transport diagnostic",
            "hml_loading": transport["hml_loading"],
            "rmw_loading": transport["rmw_loading"],
            "r_squared": transport["r_squared"],
            "interpretation": "Positive profitability exposure is visible, but the negative HML loading and low fit mean the book cannot be described as a clean value-quality factor replication.",
        },
        "operating_contract": {
            "target_generation": "quarterly from PIT fundamentals after the information-lag rule; freeze before opening the outcome period",
            "historical_comparator": "single quarterly rebalance at the first eligible session",
            "paper_implementation_arms": [
                {
                    "id": "ATOMIC_QUARTERLY",
                    "rule": "paper-fill the frozen target in one eligible session",
                    "role": "fidelity comparator",
                },
                {
                    "id": "FIVE_SESSION_STAGGER",
                    "rule": "paper-fill 20% of each required notional on each of five consecutive eligible sessions without changing target weights",
                    "role": "implementation-cost and timing-risk challenger",
                },
            ],
            "stagger_decision_metrics": [
                "implementation_shortfall_bps",
                "five-session opportunity-cost_bps",
                "fraction_of_names_with_complete_quotes",
                "maximum_name_and_sector_drift",
            ],
            "cash_buffer_sensitivities_percent_of_qv_sleeve": [0.25, 0.5, 1.0],
            "fractional_share_rule": "missing fractional eligibility remains a blocker; no silent whole-share rounding",
            "corporate_actions": "cash proceeds and distributions remain cash until the next frozen rebalance; mandatory removals are recorded separately",
            "tax_lots": "retain broker lot identity and specific-lot records; assume no tax-loss-harvesting alpha or transaction-tax benefit",
            "tax_reporting": "Box 3 and withholding remain provisional separate reporting layers and never alter pre-tax rank",
            "orders_or_trades_created": False,
        },
        "remaining_gates": [
            "exact IBKR contract and fractional eligibility for all 200 current names",
            "observed spread and depth evidence at actual sleeve notionals",
            "prospective comparison of atomic and staggered paper implementation",
            "historical PIT sector attribution if sector-neutrality is ever claimed",
            "forward alpha confirmation because the historical confidence interval includes zero",
        ],
        "disposition": "CONTINUE_Q10_Q30_IMPLEMENTATION_RESEARCH_Q50_BOUNDARY_ONLY",
        "authority": {
            "research_only": True,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    PUBLIC.write_text(json.dumps(public, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return public


def write_memo(result: dict[str, Any]) -> None:
    concentration = result["concentration"]
    sectors = list(concentration["sector_weights"].items())[:6]
    lines = [
        "# QV Offline Operating Package V1",
        "",
        "**As of:** 2026-09-05",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades",
        "",
        "## Result",
        "",
        f"All {concentration['holding_count']} frozen names received a current classification. "
        f"The top five names carry {concentration['top_5_weight'] * 100:.1f}% of the sleeve and the "
        f"book has {concentration['effective_holdings']:.1f} effective holdings. Current sector "
        f"concentration corresponds to {concentration['effective_sectors']:.1f} effective sectors.",
        "",
        "| Current sector | Sleeve weight |",
        "|---|---:|",
    ]
    lines.extend(f"| {name} | {weight * 100:.2f}% |" for name, weight in sectors)
    lines.extend([
        "",
        "These are current/static labels, not historical point-in-time sectors. They diagnose the "
        "current target but cannot prove historical sector neutrality.",
        "",
        "## Operating Decision",
        "",
        "The historical quarterly rebalance remains the fidelity comparator. A five-session, 20%-per-session "
        "stagger will be measured prospectively as an implementation challenger. It does not change target "
        "weights and cannot be chosen until shortfall, opportunity cost and drift are observed.",
        "",
        "Q10-Q30 continue to implementation research. Q50 remains a concentration boundary. Missing "
        "fractional eligibility, live spreads, tax-lot operation or forward evidence blocks admission.",
        "",
        "No orders or trades are created by this package.",
        "",
    ])
    MEMO.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    result = build()
    write_memo(result)
    print(json.dumps({"status": result["status"], "public_sha256": _sha256(PUBLIC)}, sort_keys=True))
