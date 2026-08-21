#!/usr/bin/env python3
"""Bounded, non-persisting V14 audit of XE + hybrid per-symbol research."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
for key, value in dotenv_values(API_ROOT.parent / ".env").items():
    if value is not None:
        os.environ.setdefault(key, value)
sys.path.insert(0, str(API_ROOT))

from app.engines.analyst import run_analyst_latest  # noqa: E402
from app.engines.expectations.expectations_pipeline import run_symbol  # noqa: E402
from app.engines.hybrid_valuation import engine_anchor_from_row  # noqa: E402
from app.evals.arm_accrual import model_version_for  # noqa: E402
from app.evals.arm_registry import ARMS  # noqa: E402
from app.evals.forward_ledger import public_record  # noqa: E402
from app.integrations.fmp import get_quote  # noqa: E402
from app.integrations.llm_usage import ensure_tracking_for_standalone_run  # noqa: E402
from app.llm.registry import resolve_llm  # noqa: E402

PRIVATE_ROOT = API_ROOT / ".fund-runtime" / "hf-research-v14"
PUBLIC_PATH = ROOT / "docs" / "fund" / "hf-v14-layered-architecture-result-2026-08-18.json"
IDENTITY_FILES = (
    "services/api/app/engines/analyst.py",
    "services/api/app/engines/lead_analyst.py",
    "services/api/app/engines/hybrid_valuation.py",
    "services/api/app/engines/expectations/expectations_pipeline.py",
    "services/api/app/engines/expectations/expectations_inversion.py",
    "services/api/app/engines/expectations/prior_assembler.py",
    "services/api/app/engines/expectations/forecast_seats.py",
    "services/api/app/evals/arm_registry.py",
    "services/api/scripts/run_hf_v14_layered_architecture_audit.py",
)
PROTECTED_TABLES = (
    "analyst_research", "analyst_rankings", "thesis_versions", "thesis_updates",
    "company_knowledge", "catalyst_calendar", "etf_analysis", "etf_reference",
    "data_freshness", "market_prices",
)


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_head() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()


def _row_counts(conn, symbols: list[str]) -> dict[str, int]:
    rows = conn.execute(text(
        "SELECT model_version, COUNT(*) FROM analyst_research "
        "WHERE symbol = ANY(:symbols) AND model_version IN "
        "('lead_analyst:v1','expectations_engine:v1','hybrid:v1') "
        "GROUP BY model_version"
    ), {"symbols": symbols}).fetchall()
    return {str(row[0]): int(row[1]) for row in rows}


def _fresh_quote(symbol: str, max_age_hours: float) -> dict:
    quote = get_quote(symbol) or {}
    price = quote.get("price")
    timestamp = quote.get("timestamp")
    if not price or not timestamp:
        return {"ok": False, "reason": "fmp_quote_unavailable", "symbol": symbol}
    asof = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
    age_hours = (datetime.now(timezone.utc) - asof).total_seconds() / 3600.0
    return {
        "ok": bool(float(price) > 0 and age_hours <= max_age_hours),
        "symbol": symbol,
        "price": float(price),
        "market_cap": float(quote["marketCap"]) if quote.get("marketCap") else None,
        "asof": asof.isoformat(),
        "age_hours": round(age_hours, 3),
        "source": "FMP_STABLE_QUOTE",
        "reason": None if age_hours <= max_age_hours else "quote_stale",
    }


def _anchor_from_xe(xe: dict) -> dict | None:
    compat = dict(xe.get("compat") or {})
    if not compat:
        return None
    compat["price_snapshot"] = {"price": compat.get("spot")}
    return engine_anchor_from_row(compat)


def _ordered_target(target: dict | None) -> bool | None:
    if not isinstance(target, dict):
        return None
    low = target.get("target_low", target.get("low"))
    base = target.get("target_base", target.get("base"))
    high = target.get("target_high", target.get("high"))
    if None in (low, base, high):
        return None
    return float(low) <= float(base) <= float(high)


def _nonempty(value) -> bool:
    return value not in (None, "", [], {})


def _nested_forbidden_keys(value, forbidden: tuple[str, ...], path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            if any(token in str(key).lower() for token in forbidden):
                found.append(child_path)
            found.extend(_nested_forbidden_keys(child, forbidden, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_nested_forbidden_keys(child, forbidden, f"{path}[{index}]"))
    return found


def _audit_xe(symbol: str, quote: dict, xe: dict) -> dict:
    dist = xe.get("distribution") or {}
    compat = xe.get("compat") or {}
    quantiles = (dist.get("fair_value") or {}).get("quantiles") or {}
    seats = xe.get("_seats") or []
    forbidden = ("price", "target", "fair_value", "upside", "valuation", "dollar")
    emitted_price_keys = sorted({
        key for seat in seats for key in _nested_forbidden_keys(seat, forbidden)
    })
    return {
        "symbol": symbol,
        "ok": bool(xe.get("ok")),
        "abstained": bool(xe.get("abstain")),
        "reason": xe.get("reason") or xe.get("error"),
        "model_version": xe.get("model_version"),
        "quote_price": quote.get("price"),
        "engine_spot": dist.get("spot"),
        "spot_matches_bound_quote": (
            dist.get("spot") is not None
            and abs(float(dist["spot"]) - float(quote["price"])) < 1e-9
        ),
        "spot_source": (xe.get("prior_distribution") or {}).get("spot_source"),
        "target_ordered": _ordered_target(compat.get("target_range")),
        "p50": quantiles.get("p50"),
        "p_beat_sector_pct": dist.get("p_beat_sector_pct"),
        "view": compat.get("view"),
        "seat_count": len(seats),
        "seat_abstentions": sum(bool(s.get("abstained")) for s in seats),
        "seat_top_level_price_keys": emitted_price_keys,
        "price_blind_output_contract_pass": not emitted_price_keys,
        "pack_content_hash": (xe.get("seats_summary") or {}).get("pack_content_hash"),
    }


def _audit_hybrid(symbol: str, quote: dict, anchor: dict, hybrid: dict) -> dict:
    rows = hybrid.get("evaluation_rows") or []
    row = rows[0] if rows else {}
    target = row.get("target_range") or {}
    base = target.get("target_base", target.get("base"))
    checklist = row.get("checklist") or {}
    citations = checklist.get("evidence_citations") or checklist.get("citations") or []
    available_sources = checklist.get("available_sources") or []
    bull_cases = checklist.get("bull_cases") or []
    bear_cases = checklist.get("bear_cases") or []
    run_price_context = checklist.get("_run_price_context") or {}
    expected_base = anchor.get("p50") if anchor else None
    return {
        "symbol": symbol,
        "ok": bool(hybrid.get("ok")) and len(rows) == 1,
        "failures": hybrid.get("failures") or [],
        "persistence_mode": hybrid.get("persistence_mode"),
        "evaluation_row_count": len(rows),
        "model_version": row.get("model_version"),
        "view": row.get("view"),
        "anchor_absolute_view": anchor.get("absolute_view") if anchor else None,
        "relative_view": anchor.get("relative_view") if anchor else None,
        "absolute_override_applied": bool(anchor.get("absolute_view") is not None),
        "absolute_return_distribution_valid": bool(
            anchor.get("absolute_return_distribution_valid")
        ),
        "semantic_abstain": bool(
            ((row.get("engine_anchor") or {}).get("absolute_return_distribution_valid") is False)
        ),
        "absolute_semantics_pass": bool(
            anchor.get("absolute_return_distribution_valid")
            and row and row.get("view") == anchor.get("absolute_view")
        ),
        "target_ordered": _ordered_target(target),
        "target_base": base,
        "anchor_p50": expected_base,
        "target_matches_anchor": bool(
            base is not None and expected_base is not None
            and abs(float(base) - float(expected_base)) < 1e-6
        ),
        "price": (row.get("price_snapshot") or {}).get("price"),
        "price_matches_bound_quote": bool(
            row and (row.get("price_snapshot") or {}).get("price") is not None
            and abs(float(row["price_snapshot"]["price"]) - float(quote["price"])) < 1e-9
        ),
        "risk_present": _nonempty(row.get("risks")),
        "catalysts_present": _nonempty(row.get("catalysts")),
        "citation_count": len(citations) if isinstance(citations, list) else 0,
        "available_source_count": (
            len(available_sources) if isinstance(available_sources, list) else 0
        ),
        "bull_case_count": len(bull_cases) if isinstance(bull_cases, list) else 0,
        "bear_case_count": len(bear_cases) if isinstance(bear_cases, list) else 0,
        "run_price_context": run_price_context,
        "narrative_source": checklist.get("_narrative_source"),
        "catalyst_disposition": checklist.get("_catalyst_disposition"),
        "citation_disposition": checklist.get("_citation_disposition"),
        "engine_anchor_stage": checklist.get("_engine_anchor_stage"),
        "why_now_present": _nonempty(row.get("why_now")),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="GOOGL,MSFT")
    parser.add_argument("--max-quote-age-hours", type=float, default=96.0)
    parser.add_argument("--no-llm-xe", action="store_true")
    parser.add_argument("--public-path", default=str(PUBLIC_PATH))
    parser.add_argument("--private-root", default=str(PRIVATE_ROOT))
    args = parser.parse_args()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    if not symbols:
        raise SystemExit("no symbols")

    ensure_tracking_for_standalone_run("hf-v14 layered architecture audit")
    resolved = resolve_llm("lead_analyst")
    database_url = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    engine = create_engine(str(database_url), connect_args={"connect_timeout": 10})
    public_path = Path(args.public_path).expanduser().resolve()
    private_root = Path(args.private_root).expanduser().resolve()
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    public_path.parent.mkdir(parents=True, exist_ok=True)

    protected_write_attempts: list[dict[str, str]] = []

    def _block_user_facing_writes(conn, cursor, statement, parameters, context, executemany):
        normalized = " ".join(str(statement).lower().split())
        is_write = normalized.startswith(("insert ", "update ", "delete ", "create ", "alter ", "drop ", "truncate "))
        matched = [table for table in PROTECTED_TABLES if table in normalized]
        if is_write and matched:
            protected_write_attempts.append({"tables": ",".join(matched), "statement": normalized[:240]})
            raise RuntimeError(f"evaluation attempted protected write: {','.join(matched)}")

    event.listen(Engine, "before_cursor_execute", _block_user_facing_writes)

    identity = {
        "git_head": _git_head(),
        "files": {name: _sha256(ROOT / name) for name in IDENTITY_FILES},
        "lead_analyst_model": resolved.to_dict(),
        "evaluation_flags": {
            key: os.getenv(key) for key in (
                "LEAD_ANALYST_ENABLED", "XE_ENGINE_ENABLED", "XE_ENGINE_WRITE_COMPAT",
                "XE_READ_PREFER_ENGINE", "HYBRID_RESEARCH_ENABLED",
                "XE_READ_PREFER_HYBRID", "XE_SEATS_ENABLED",
            )
        },
    }

    with engine.connect() as conn:
        counts_before = _row_counts(conn, symbols)

    private_runs = []
    public_runs = []
    for symbol in symbols:
        quote = _fresh_quote(symbol, args.max_quote_age_hours)
        if not quote.get("ok"):
            public_runs.append({"symbol": symbol, "quote": quote, "status": "HELD_STALE_OR_MISSING_QUOTE"})
            continue

        t0 = time.monotonic()
        xe = run_symbol(
            symbol, "us", run_llm=not args.no_llm_xe, seed=1414,
            spot_override=float(quote["price"]),
        )
        xe_seconds = time.monotonic() - t0
        xe_audit = _audit_xe(symbol, quote, xe)
        anchor = _anchor_from_xe(xe)

        hybrid = {"ok": False, "error": "xe_anchor_unavailable"}
        hybrid_seconds = 0.0
        if anchor:
            t1 = time.monotonic()
            hybrid = run_analyst_latest(
                symbols_override=[symbol], region="us", user_id=None,
                model_override=resolved.model,
                engine_anchor_by_symbol={symbol: anchor},
                model_version_override="hybrid:v1",
                persist_outputs=False,
                price_override_by_symbol={symbol: {
                    "price": quote["price"], "market_cap": quote.get("market_cap"),
                    "source": quote["source"], "asof_ts": quote["asof"],
                }},
            )
            hybrid_seconds = time.monotonic() - t1
        hybrid_audit = _audit_hybrid(symbol, quote, anchor or {}, hybrid)
        public_runs.append({
            "symbol": symbol, "quote": quote, "xe": xe_audit,
            "hybrid": hybrid_audit,
            "latency_seconds": {"xe": round(xe_seconds, 3), "hybrid": round(hybrid_seconds, 3)},
        })
        private_runs.append({
            "symbol": symbol, "quote": quote, "xe": xe, "anchor": anchor,
            "hybrid": hybrid,
        })

    with engine.connect() as conn:
        counts_after = _row_counts(conn, symbols)
    no_user_facing_writes = counts_before == counts_after and not protected_write_attempts

    blind_mv = model_version_for("blind_reconcile:v2")
    blind = {
        "registration": ARMS.get("blind_reconcile:v2"),
        "model_version": blind_mv,
        "forward_record": public_record(model_version=blind_mv),
    }
    private_payload = {
        "artifact": "hf_v14_layered_architecture_private",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "identity": identity, "runs": private_runs,
        "counts_before": counts_before, "counts_after": counts_after,
        "protected_write_attempts": protected_write_attempts,
        "blind_reconcile": blind,
    }
    private_path = private_root / "hf-v14-layered-architecture-private.json"
    private_path.write_text(json.dumps(private_payload, sort_keys=True, separators=(",", ":"), default=_json_default) + "\n")

    public = {
        "artifact": "hf_v14_layered_architecture_result",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "identity": identity,
        "symbols": symbols,
        "runs": public_runs,
        "no_user_facing_writes": no_user_facing_writes,
        "analyst_research_counts_before": counts_before,
        "analyst_research_counts_after": counts_after,
        "protected_write_attempts": protected_write_attempts,
        "blind_reconcile": blind,
        "private_detail_sha256": _sha256(private_path),
        "interpretation": "OPERATIONAL_LAYER_AUDIT_ONLY_NOT_INVESTMENT_SKILL_EVIDENCE",
        "authority": {
            "research": True, "operational_admission": False, "selection": False,
            "allocation": False, "deployment": False, "orders": False, "trades": False,
        },
    }
    public_path.write_text(json.dumps(public, sort_keys=True, separators=(",", ":"), default=_json_default) + "\n")
    remediation_checks_pass = bool(no_user_facing_writes and len(public_runs) == len(symbols))
    for run in public_runs:
        hybrid_audit = run.get("hybrid") or {}
        remediation_checks_pass = remediation_checks_pass and all((
            hybrid_audit.get("ok"),
            hybrid_audit.get("persistence_mode") == "evaluation_only",
            hybrid_audit.get("price_matches_bound_quote"),
            hybrid_audit.get("bull_case_count", 0) >= 2,
            hybrid_audit.get("bear_case_count", 0) >= 2,
            hybrid_audit.get("risk_present"),
            hybrid_audit.get("catalyst_disposition") is not None,
            (
                hybrid_audit.get("citation_count", 0) > 0
                or hybrid_audit.get("citation_disposition")
                == "canonical_internal_analysis_uncited"
            ),
            hybrid_audit.get("engine_anchor_stage") == "before_narrative",
        ))
    operational_checks_pass = bool(no_user_facing_writes and len(public_runs) == len(symbols))
    for run in public_runs:
        xe_audit = run.get("xe") or {}
        hybrid_audit = run.get("hybrid") or {}
        operational_checks_pass = operational_checks_pass and all((
            xe_audit.get("ok"), not xe_audit.get("abstained"),
            xe_audit.get("spot_matches_bound_quote"), xe_audit.get("target_ordered"),
            xe_audit.get("price_blind_output_contract_pass"), hybrid_audit.get("ok"),
            hybrid_audit.get("persistence_mode") == "evaluation_only",
            hybrid_audit.get("target_matches_anchor"), hybrid_audit.get("target_ordered"),
            hybrid_audit.get("price_matches_bound_quote"),
            hybrid_audit.get("absolute_semantics_pass"), hybrid_audit.get("risk_present"),
            hybrid_audit.get("catalysts_present"), hybrid_audit.get("citation_count", 0) > 0,
        ))
    public["operational_checks_pass"] = operational_checks_pass
    public["hybrid_remediation_checks_pass"] = remediation_checks_pass
    public_path.write_text(json.dumps(public, sort_keys=True, separators=(",", ":"), default=_json_default) + "\n")
    print(json.dumps({
        "public_path": str(public_path), "public_sha256": _sha256(public_path),
        "private_sha256": public["private_detail_sha256"],
        "no_user_facing_writes": no_user_facing_writes,
        "runs": public_runs,
        "operational_checks_pass": operational_checks_pass,
        "hybrid_remediation_checks_pass": remediation_checks_pass,
    }, sort_keys=True, default=_json_default))
    return 0 if operational_checks_pass else 2


if __name__ == "__main__":
    raise SystemExit(main())
