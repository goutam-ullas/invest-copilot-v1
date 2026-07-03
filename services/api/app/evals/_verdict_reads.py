# app/evals/_verdict_reads.py
"""Shared thin-read layer over verdict_outcomes (PR-0.4 consolidation).

verdict_outcomes is the single realized-return backbone (one row per LA
verdict × horizon, weekly-backfilled, benchmark-adjusted, maturity-gated).
NOTE: the writer keeps BOTH 'lead_analyst:v1' and 'lead_analyst:sonnet:v1'
rows (the sonnet-prescreen bake-off comparator groups by model_version), so
model_version filtering happens HERE at read time — the default
model_versions=('lead_analyst:v1',) keeps prescreen verdicts out of the
launch-gate evals. Before this module, five eval scorers each re-derived
forward returns from analyst_rankings + market_price_daily with mutually
inconsistent filters and hit definitions — the same fix (e.g. the missing
model_version filter) had to be applied five times. All accuracy evals now
read here.

Ports pit_harvest's hygiene rules:
  - day-dedup: keep only the latest verdict per (symbol, calendar day)
  - liveness: implicit — a verdict_outcomes row only matures when an exit
    price existed at the horizon, so frozen/delisted series never score.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine  # noqa: F401 — kept for parity/monkeypatching

log = logging.getLogger(__name__)

# Production model version — the serving LA. Prescreen/bake-off rows
# ('lead_analyst:sonnet:v1') must never pool into the launch-gate evals.
PROD_MODEL_VERSIONS: tuple[str, ...] = ("lead_analyst:v1",)

# The ledger's horizons — same env var + parsing as the writer
# (verdict_outcomes.py) so reads never snap to a horizon with zero rows.
LEDGER_HORIZONS = [int(x) for x in
                   os.getenv("VERDICT_OUTCOMES_HORIZONS", "21,63,126,252").split(",")
                   if x.strip()] or [21, 63, 126, 252]


def nearest_horizon(days: int) -> int:
    """Snap a requested evaluation window to the nearest ledger horizon."""
    d = max(1, int(days or 90))
    return min(LEDGER_HORIZONS, key=lambda h: abs(h - d))


def _json_safe(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            out = json.loads(raw)
            return out if isinstance(out, dict) else {}
        except Exception:
            return {}
    return {}


def _has_analyst_research(conn) -> bool:
    try:
        if conn.engine.dialect.name == "sqlite":
            row = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='analyst_research'"
            )).fetchone()
        else:
            row = conn.execute(text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema='public' AND table_name='analyst_research' LIMIT 1"
            )).fetchone()
        return bool(row)
    except Exception:
        return False


def fetch_matured_outcomes(
    eng,
    *,
    horizon_days: int,
    region: str | None = "us",
    views: tuple[str, ...] | None = None,
    join_research: bool = False,
    limit: int = 2000,
    model_versions: tuple[str, ...] = PROD_MODEL_VERSIONS,
) -> list[dict[str, Any]]:
    """Matured verdict_outcomes rows at one ledger horizon, day-deduped.

    `model_versions` filters at read time (the writer keeps prescreen
    'lead_analyst:sonnet:v1' rows alongside prod rows); the default keeps
    only production LA verdicts. With join_research=True, enriches each row
    with upside_pct / target_range / checklist_json from analyst_research
    (matched on symbol + verdict_run_ts) when that table exists. Returns []
    on any failure — callers surface their own skip reasons.
    """
    rows: list[dict[str, Any]] = []
    try:
        with eng.connect() as conn:
            do_join = join_research and _has_analyst_research(conn)
            join_cols = (", ar.upside_pct AS upside_pct, ar.target_range AS target_range, "
                         "ar.checklist_json AS checklist_json") if do_join else ""
            join_sql = ("LEFT JOIN analyst_research ar "
                        "ON ar.symbol = vo.symbol AND ar.run_ts = vo.verdict_run_ts ") if do_join else ""
            reg_clause = "AND vo.region = :region " if region else ""
            view_clause = ""
            mv_clause = ""
            params: dict[str, Any] = {"hz": int(horizon_days), "lim": int(limit)}
            if region:
                params["region"] = region
            if views:
                binds = ", ".join(f":v{i}" for i in range(len(views)))
                view_clause = f"AND vo.view IN ({binds}) "
                params.update({f"v{i}": v for i, v in enumerate(views)})
            if model_versions:
                mv_binds = ", ".join(f":mv{i}" for i in range(len(model_versions)))
                mv_clause = f"AND vo.model_version IN ({mv_binds}) "
                params.update({f"mv{i}": mv for i, mv in enumerate(model_versions)})

            raw = conn.execute(text(f"""
                SELECT vo.symbol, vo.region, vo.verdict_run_ts, vo.model_version,
                       vo.view, vo.conviction, vo.valuation_rank, vo.entry_px,
                       vo.exit_px, vo.realized_return, vo.benchmark_return,
                       vo.alpha, vo.directional_correct{join_cols}
                FROM verdict_outcomes vo
                {join_sql}
                WHERE vo.horizon_days = :hz
                  AND vo.matured = TRUE
                  AND vo.realized_return IS NOT NULL
                  {reg_clause}{view_clause}{mv_clause}
                ORDER BY vo.verdict_run_ts DESC
                LIMIT :lim
            """), params).mappings().all()
            rows = [dict(r) for r in raw]
    except Exception as e:
        log.warning("fetch_matured_outcomes(hz=%s) failed: %s", horizon_days, e)
        return []

    # Day-dedup: latest verdict per (symbol, calendar day) — rows arrive
    # newest-first so first-seen wins.
    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for r in rows:
        key = (str(r["symbol"]), str(r["verdict_run_ts"])[:10])
        if key in seen:
            continue
        seen.add(key)
        if "target_range" in r:
            r["target_range"] = _json_safe(r["target_range"])
        if "checklist_json" in r:
            r["checklist_json"] = _json_safe(r["checklist_json"])
        try:
            r["realized_return"] = float(r["realized_return"])
        except (TypeError, ValueError):
            continue
        for k in ("alpha", "benchmark_return", "upside_pct", "entry_px", "exit_px"):
            if k in r and r[k] is not None:
                try:
                    r[k] = float(r[k])
                except (TypeError, ValueError):
                    r[k] = None
        deduped.append(r)
    return deduped
