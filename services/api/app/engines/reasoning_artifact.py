# app/engines/reasoning_artifact.py
"""S2 — the canonical per-symbol REASONING ARTIFACT contract.

One analysis. Thirteen shapes. Today the same Lead Analyst report is described
by the raw agent verdict, a debate-format mapping, a 58-key checklist, three
different table rows, two route shapers, four tier-stripped payloads, the
copilot tool's result, and three forked TypeScript types — each with its own
field names for the same value (`view` / `analyst_view`, `conviction` /
`conviction_score` / `analyst_score`).

That divergence is not cosmetic; it silently breaks things. Two live examples
found while writing this module: the Starter research payload reads
`analyst_view` from a row whose column is `view` (so Starter users see no
verdict), and the copilot verdict tool reads `upside_pct` from inside
`target_range`, where nothing ever writes it.

So this module defines ONE shape that every product surface — the prosumer
feed, the tools/MCP API, advisor reports — reads. Two rules make it a contract
rather than a fourteenth shape:

  1. **Names are fixed.** A field means the same thing everywhere, and readers
     never reach into `checklist_json` for it.
  2. **Tier changes PRESENCE, never NAMES.** `summarize()` drops deep fields and
     sets `truncated: True`; it does not rename or restructure anything. A
     client written against the full shape still parses the summary.

The shape is versioned (`ARTIFACT_SCHEMA_VERSION`). Additive fields are a minor
bump; renaming or removing one requires a new major version served alongside.

Engine contract: returns dict | None, never raises.
"""
from __future__ import annotations

from .analyst_modules.run_completeness import (
    verified_methodology as _verified_methodology,
)

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine
from .expectations import read_pref

log = logging.getLogger(__name__)

ARTIFACT_SCHEMA_VERSION = "reasoning_artifact:v1"

# F15 — beyond this the artifact is flagged `stale` FOR DISPLAY. This is NOT the
# read gate, and the previous comment here ("the same 7-day window every other LA
# read path enforces") was wrong in a way that mattered: the read paths filter on
# `LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS`, which defaults to **30** days and is a
# real SQL predicate (`opportunities.py:432`, `portfolio_rebalance.py:406`).
#
# The two numbers are deliberately different and both are correct: a 10-day-old row
# is still eligible to serve (inside 30) while being worth flagging to the reader
# (outside 7). What was wrong was claiming they were one window — which invited
# exactly the "make them agree" change that would have silently widened or narrowed
# one of them. This module applies NO SQL filter of its own; it only sets the flag.
FRESHNESS_DAYS = 7

# Fields present only at full depth. `summarize()` removes exactly these.
DEEP_FIELDS = (
    "cases", "scorecard", "citations", "methodology", "methodology_declared",
    "evidence_provenance",
    "variant_perception", "risk_reward", "primary_risk", "falsifier",
)


def _as_dict(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str) and v.strip():
        try:
            out = json.loads(v)
            return out if isinstance(out, dict) else {}
        except Exception:
            return {}
    return {}


def _as_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.strip():
        try:
            out = json.loads(v)
            return out if isinstance(out, list) else []
        except Exception:
            return []
    return []


def _num(v):
    """Coerce to float, or None. Never raises on the junk that reaches JSON columns."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f  # drop NaN


def _age_days(run_ts) -> int | None:
    if not run_ts:
        return None
    try:
        ts = run_ts if isinstance(run_ts, datetime) else datetime.fromisoformat(str(run_ts))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return max(0, (datetime.now(timezone.utc) - ts).days)
    except Exception:
        return None


def from_row(row: dict) -> dict:
    """Map one `analyst_research` row to the canonical artifact.

    Pure — no DB access — so callers that already hold a row (route shapers,
    batch readers) can normalize without a second query.
    """
    row = row or {}
    checklist = _as_dict(row.get("checklist_json")) or _as_dict(row.get("thesis_json")).get("checklist") or {}
    targets = _as_dict(row.get("target_range"))
    snapshot = _as_dict(row.get("price_snapshot"))

    price = _num(snapshot.get("price"))
    base = _num(targets.get("target_base"))
    # `upside_pct` is a COLUMN (the copilot tool reads it out of target_range,
    # where nothing writes it — hence deriving here). Despite the `_pct` name it
    # is stored as a FRACTION by both writers: verified across all 424 non-null
    # production rows, range [-1.00, 1.38], zero rows above |5|. The contract
    # exposes a PERCENT, so the stored fraction is scaled and the derived
    # fallback uses the same unit.
    stored = _num(row.get("upside_pct"))
    upside = round(stored * 100.0, 2) if stored is not None else None
    if upside is None and base is not None and price:
        upside = round((base - price) / price * 100.0, 2)

    age = _age_days(row.get("run_ts"))

    return {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "symbol": (row.get("symbol") or "").upper() or None,
        "region": row.get("region") or "us",
        "as_of": row.get("run_ts"),
        "age_days": age,
        "stale": (age is not None and age > FRESHNESS_DAYS),
        "model_version": row.get("model_version"),
        "truncated": False,

        # The verdict. ONE name per concept — no analyst_view/conviction_score aliases.
        "verdict": {
            "view": row.get("view") or row.get("analyst_view"),
            "conviction": _num(row.get("conviction")),
            "valuation_rank": _num(row.get("valuation_rank")),
        },
        "thesis": row.get("thesis") or row.get("insight"),
        "why_now": row.get("why_now"),
        "variant_perception": checklist.get("variant_perception"),

        "targets": {
            "base": base,
            "low": _num(targets.get("target_low")),
            "high": _num(targets.get("target_high")),
            "expected": _num(targets.get("expected")) if targets.get("expected") is not None
            else _num(checklist.get("expected_price")),
            "upside_pct": upside,
            "price_at_analysis": price,
            "probabilities": _as_dict(targets.get("probabilities"))
            or _as_dict(checklist.get("scenario_probabilities")),
        },

        "risk_reward": {
            "ratio": _num(checklist.get("risk_reward_ratio")),
            "probability_weighted": _num(checklist.get("risk_reward_prob_weighted")),
            "time_to_catalyst_days": _num(checklist.get("time_to_catalyst_days")),
        },

        "cases": {
            "bull": _as_list(checklist.get("bull_cases")),
            "bear": _as_list(checklist.get("bear_cases")),
            "base": _as_list(checklist.get("base_cases")),
            "catalysts": _as_list(checklist.get("catalysts")),
            "risks": _as_list(row.get("risks")) or ([row["risks"]] if isinstance(row.get("risks"), str) and row["risks"] else []),
        },

        "primary_risk": checklist.get("primary_risk"),
        "falsifier": checklist.get("falsifier"),
        "scorecard": _as_dict(checklist.get("scorecard")),
        # VERIFIED, not declared. `methodology_used` is authored by the model
        # in finalize_report and records nothing: TSM declared five methods
        # while exactly one reached per_scenario_method_prices. This is the
        # artifact the Brief renders from, so the declaration reached the
        # reader as though it were an audit trail.
        "methodology": _verified_methodology(checklist),
        "methodology_declared": _as_list(checklist.get("methodology_used")),
        "citations": _as_list(checklist.get("citations")),
        "evidence_provenance": _as_dict(checklist.get("evidence_provenance")),
    }


def summarize(artifact: dict | None) -> dict | None:
    """Free/Starter depth: the SAME shape with deep fields removed.

    Deliberately not a different payload — a client written against the full
    artifact still parses this one; it just finds fewer keys and `truncated`
    set. That is the property the four hand-rolled tier payloads lack today.
    """
    if not artifact:
        return None
    out = {k: v for k, v in artifact.items() if k not in DEEP_FIELDS}
    out["truncated"] = True
    out["upgrade_feature"] = "research_deep"
    return out


def build(symbol: str, region: str = "us", *, full: bool = True) -> dict | None:
    """Read the latest eligible verdict for `symbol` and return the artifact.

    Applies the same model-version allowlist + preference ordering as every
    other LA read path. Returns None when there is no eligible row.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        with get_engine().connect() as conn:
            row = conn.execute(text(
                # SELECT * on purpose: `analyst_research` has no CREATE TABLE
                # migration, so its columns vary by environment. `from_row`
                # reads by key, so a missing column degrades to None instead of
                # failing the whole read.
                "SELECT * "
                "FROM analyst_research "
                f"WHERE symbol = :s AND region = :r AND {read_pref.mv_filter()} "
                # A DEGRADED row sorts last. `_fallback_verdict_from_tools`
                # manufactures a NEUTRAL/40 verdict when the agentic loop hits
                # its iteration cap; it persists, and because this read took
                # the newest row it SHADOWED the real analysis. Measured on
                # MSFT: a 21,878-byte fallback from 08-28 hid a complete
                # 73,665-byte run from 08-27, and the product served the
                # fallback.
                #
                # Text LIKE rather than a JSON operator so this stays portable
                # — `->>` is Postgres-only and this path runs against SQLite in
                # tests. The tokens are quoted to match the stored array
                # `["timeout_fallback"]`, not prose that happens to say it.
                #
                # Tradeoff, stated: this can serve an older complete run over a
                # newer degraded one. That is the intent — a real analysis from
                # yesterday beats a manufactured verdict from today — but it
                # does mean the displayed run_ts can go backwards after a
                # failed re-run.
                "ORDER BY "
                f"{read_pref.mv_prefer_order()}"
                "(CASE WHEN CAST(checklist_json AS TEXT) LIKE '%\"timeout_fallback\"%' "
                "        OR CAST(checklist_json AS TEXT) LIKE '%\"error_fallback\"%' "
                "      THEN 1 ELSE 0 END) ASC, "
                "run_ts DESC LIMIT 1"
            ), {"s": sym, "r": region}).fetchone()
    except Exception as e:
        log.warning("reasoning_artifact.build(%s) failed: %s", sym, e)
        return None

    if not row:
        return None
    artifact = from_row(dict(row._mapping))
    return artifact if full else summarize(artifact)


def build_many(symbols: list[str], region: str = "us", *, full: bool = True) -> dict:
    """Batch build. Returns {ok, count, artifacts: {SYMBOL: artifact}} — missing
    symbols are simply absent, never a differently-shaped placeholder."""
    out: dict[str, dict] = {}
    for s in symbols or []:
        try:
            a = build(s, region, full=full)
        except Exception:
            a = None
        if a:
            out[a["symbol"]] = a
    return {"ok": True, "count": len(out), "schema_version": ARTIFACT_SCHEMA_VERSION,
            "artifacts": out}
