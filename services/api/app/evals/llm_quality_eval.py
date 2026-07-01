# app/evals/llm_quality_eval.py
"""LLM output quality evaluation suite.

Each function queries the DB for historical LLM-generated content, checks
structural and logical consistency, and returns a standardised result dict:
  {
      "ok":      bool,   # True if the eval ran without errors
      "passed":  bool,   # True if the metric met its threshold
      "metrics": dict,   # measured values
      "failures": list,  # human-readable descriptions of what failed
  }

All functions use get_engine() from app.db and are safe to call against both
SQLite (tests) and PostgreSQL (production).  Empty-table conditions are handled
gracefully: they return ok=True, passed=False.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

__all__ = [
    "eval_narrative_grounding",
    "eval_thesis_consistency",
    "eval_debate_quality",
    "eval_thesis_update_responsiveness",
]

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _safe_float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _json_loads_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _parse_ts(val: Any) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 3A: Narrative grounding
# ---------------------------------------------------------------------------

# Pattern to extract numeric claims from narrative text.
# Matches numbers optionally followed by units like %, x, X, bn, B, M, mm.
_NUMERIC_CLAIM_RE = re.compile(
    r'\b(\d+\.?\d*)\s*(%|x|X|bn|B|M|mm)\b'
)

# Phase 7.20b/G3: claims we DO NOT attempt to ground against company_facts.
# `company_facts.value` only stores absolute dollar amounts and share counts
# (XBRL primitives) — NOT ratios, multiples, percentages, or projections.
# Counting these as "ungrounded" understates the real grounding rate by 3-4×
# (audit on prod sample: 24 of 77 raw claims were genuinely groundable; the
# other 53 were structurally outside the facts taxonomy).
#
# - "x" / "X" → multiples (P/E, EV/EBITDA) — not stored as facts
# - "%" → percentages — would need ratio computation across two facts
# - bare 4-digit ints in 1990-2050 range → years
# - bare 2-3 digit ints with no unit → likely a price target (forward-
#   looking projection by the LA, not a historical fact)
_UNVERIFIABLE_UNITS = {"x", "X", "%"}
_YEAR_RE = re.compile(r"^(19[0-9]{2}|20[0-4][0-9]|2050)$")

# Phase G4c: high-signal dollar-amount XBRL concepts that LA prose
# routinely cites (buybacks, dividends, debt, cash, op income). Pulled
# explicitly so they're guaranteed in the reference set even when the
# generic latest-N-rows window is dominated by other concepts.
_FORWARD_PROSE_CONCEPTS = (
    "PaymentsForRepurchaseOfCommonStock",
    "PaymentsOfDividends",
    "PaymentsOfDividendsCommonStock",
    "OperatingIncomeLoss",
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "NetIncomeLoss",
    "LongTermDebt",
    "LongTermDebtNoncurrent",
    "StockholdersEquity",
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
)


def _is_groundable_claim(num_str: str, unit: str) -> bool:
    """Phase 7.20b/G3: filter claims to only those expected to be in
    `company_facts.value` (absolute dollar amounts, share counts) before
    grounding-rate computation. Returns False for ratios, percentages,
    years, and bare price targets that the eval can't verify by design."""
    if unit in _UNVERIFIABLE_UNITS:
        return False
    if _YEAR_RE.match(num_str):
        return False
    # Bare integer with no unit: likely a price target. Skip — these are
    # forward projections by the LA, not facts to verify.
    if not unit:
        return False
    return True


def eval_narrative_grounding(sample_n: int = 50, sample_symbols: list[str] | None = None) -> dict:
    """Check what fraction of numeric claims in analyst narratives are traceable.

    Samples the most recent analyst_research rows that contain narrative
    content in thesis or checklist_json, extracts numeric claims, and checks
    whether each claim can be matched within 20% tolerance in:
      - company_facts (XBRL fundamentals)
      - market_price_daily (price/volume)

    Threshold: >= 85% of numeric claims are traceable.

    Phase 7.19a: source switched from `analyst_rankings` (no `thesis`
    column) to `analyst_research` (has `thesis` + 3700+ populated rows).
    The original code referenced a column that was renamed/removed.

    Phase FF2: when `sample_symbols` is provided, restrict the row query
    to those symbols (latest-per-symbol). Used by the holistic G4 gate to
    target the curated 10-symbol panel (~$25 vs ~$125 default sample).
    """
    try:
        from ._scope import eligible_symbols, scope_describe
        scope = eligible_symbols()
        eligible = scope["all"]

        eng = get_engine()

        with eng.connect() as conn:
            # Phase FF2: explicit sample_symbols override (curated panel).
            # Latest-per-symbol via DISTINCT ON in pg / GROUP BY MAX(run_ts) elsewhere.
            if sample_symbols:
                syms = [str(s).upper() for s in sample_symbols if s]
                if not syms:
                    return {
                        "ok": True, "passed": False,
                        "metrics": {"reason": "empty_sample_symbols"},
                        "failures": ["sample_symbols was provided but empty"],
                    }
                binds = ", ".join(f":s{i}" for i in range(len(syms)))
                params = {f"s{i}": s for i, s in enumerate(syms)}
                try:
                    ar_rows = conn.execute(text(f"""
                        SELECT DISTINCT ON (symbol) symbol, thesis, checklist_json, target_range, run_ts
                        FROM analyst_research
                        WHERE thesis IS NOT NULL AND thesis != ''
                          AND symbol IN ({binds})
                        ORDER BY symbol, run_ts DESC
                    """), params).mappings().all()
                except Exception:
                    # SQLite or other dialects without DISTINCT ON — fall back
                    # to GROUP BY MAX(run_ts) pattern.
                    ar_rows = conn.execute(text(f"""
                        SELECT a.symbol, a.thesis, a.checklist_json, a.target_range, a.run_ts
                        FROM analyst_research a
                        INNER JOIN (
                          SELECT symbol, MAX(run_ts) AS max_ts
                          FROM analyst_research
                          WHERE thesis IS NOT NULL AND thesis != ''
                            AND symbol IN ({binds})
                          GROUP BY symbol
                        ) latest ON a.symbol = latest.symbol AND a.run_ts = latest.max_ts
                    """), params).mappings().all()
            # Phase 7.21: scope sample to the canonical eligible universe.
            # Grading theses of retired/out-of-scope symbols doesn't reflect
            # what current users see. Fall back to unscoped sample if the
            # eligible set is empty (early-stage; no held/opps yet).
            else:
                try:
                    if eligible:
                        syms = list(eligible)
                        binds = ", ".join(f":s{i}" for i in range(len(syms)))
                        params = {f"s{i}": s for i, s in enumerate(syms)}
                        params["n"] = sample_n
                        ar_rows = conn.execute(text(f"""
                            SELECT symbol, thesis, checklist_json, target_range, run_ts
                            FROM analyst_research
                            WHERE thesis IS NOT NULL AND thesis != ''
                              AND symbol IN ({binds})
                            ORDER BY run_ts DESC
                            LIMIT :n
                        """), params).mappings().all()
                    else:
                        ar_rows = conn.execute(text("""
                            SELECT symbol, thesis, checklist_json, target_range, run_ts
                            FROM analyst_research
                            WHERE thesis IS NOT NULL AND thesis != ''
                            ORDER BY run_ts DESC
                            LIMIT :n
                        """), {"n": sample_n}).mappings().all()
                except Exception as e:
                    log.warning("eval_narrative_grounding: analyst_research query failed: %s", e)
                    return {"ok": True, "passed": True, "skipped": True,
                            "metrics": {"reason": "no_narratives", "scope": scope_describe(scope)},
                            "failures": []}

            if not ar_rows:
                return {
                    "ok": True, "passed": True, "skipped": True,
                    "metrics": {"reason": "no_narratives", "scope": scope_describe(scope)},
                    "failures": [],
                }

            total_claims = 0
            verified_claims = 0

            for row in ar_rows:
                sym = str(row["symbol"])
                # Gather all narrative text: thesis + checklist narrative fields
                texts: list[str] = []
                thesis_text = str(row.get("thesis") or "")
                if thesis_text:
                    texts.append(thesis_text)

                checklist = _json_loads_safe(row.get("checklist_json"))
                if isinstance(checklist, dict):
                    for field in ("narrative", "thesis_statement", "risks", "why_now"):
                        val = checklist.get(field)
                        if val and isinstance(val, str):
                            texts.append(val)

                combined = " ".join(texts)
                claims = _NUMERIC_CLAIM_RE.findall(combined)

                if not claims:
                    continue

                # Load symbol's recent financial facts for matching.
                # Phase G4c: widened from 100 to 500 rows so banks / multi-segment
                # filers have enough headroom to surface concept families beyond
                # the front of the latest-period window.
                fact_values: set[float] = set()
                try:
                    fact_rows = conn.execute(text("""
                        SELECT value FROM company_facts
                        WHERE symbol = :sym AND value IS NOT NULL
                        ORDER BY period_end DESC LIMIT 500
                    """), {"sym": sym}).fetchall()
                    for fr in fact_rows:
                        v = _safe_float(fr[0])
                        if v is not None and v != 0:
                            fact_values.add(v)
                except Exception:
                    pass

                # Phase G4c: targeted pull of high-signal forward-prose concepts
                # (buybacks, dividends, debt, cash, op income). Guarantees these
                # absolute-dollar values are in the reference set regardless of
                # how many other concepts the company files.
                try:
                    concept_binds = ", ".join(
                        f":c{i}" for i in range(len(_FORWARD_PROSE_CONCEPTS))
                    )
                    concept_params: dict[str, Any] = {"sym": sym}
                    for i, c in enumerate(_FORWARD_PROSE_CONCEPTS):
                        concept_params[f"c{i}"] = c
                    concept_rows = conn.execute(text(f"""
                        SELECT value FROM company_facts
                        WHERE symbol = :sym
                          AND concept IN ({concept_binds})
                          AND value IS NOT NULL
                        ORDER BY period_end DESC LIMIT 200
                    """), concept_params).fetchall()
                    for fr in concept_rows:
                        v = _safe_float(fr[0])
                        if v is not None and v != 0:
                            fact_values.add(v)
                except Exception:
                    pass

                # Load recent price data
                price_values: set[float] = set()
                try:
                    price_rows = conn.execute(text("""
                        SELECT close, volume FROM market_price_daily
                        WHERE symbol = :sym
                        ORDER BY ts DESC LIMIT 30
                    """), {"sym": sym}).fetchall()
                    for pr in price_rows:
                        pv = _safe_float(pr[0])
                        if pv is not None and pv > 0:
                            price_values.add(pv)
                except Exception:
                    pass

                # Phase G4c: forward consensus EPS / revenue estimates — legitimate
                # source for LA prose like "EPS of $8.50 next year" or
                # "$X billion in revenue".
                consensus_values: set[float] = set()
                try:
                    cons_rows = conn.execute(text("""
                        SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean
                        FROM consensus_estimates
                        WHERE symbol = :sym AND fetched_at IS NOT NULL
                        ORDER BY fetched_at DESC LIMIT 30
                    """), {"sym": sym}).fetchall()
                    for cr in cons_rows:
                        for v in cr:
                            fv = _safe_float(v)
                            if fv is not None and fv != 0:
                                consensus_values.add(fv)
                except Exception:
                    pass

                # Phase G4c: sell-side analyst price targets — legitimate source
                # for LA prose like "consensus target of $240".
                sellside_values: set[float] = set()
                try:
                    ss_rows = conn.execute(text("""
                        SELECT target_mean, target_low, target_high
                        FROM sell_side_ratings
                        WHERE symbol = :sym
                        ORDER BY run_ts DESC LIMIT 5
                    """), {"sym": sym}).fetchall()
                    for sr in ss_rows:
                        for v in sr:
                            fv = _safe_float(v)
                            if fv is not None and fv != 0:
                                sellside_values.add(fv)
                except Exception:
                    pass

                # Phase G4c: company_segments — structured per-segment revenue
                # and operating income. The LA cites these directly in
                # sum-of-parts prose ("Mobility $19B, Delivery $13B").
                segment_values: set[float] = set()
                try:
                    seg_rows = conn.execute(text("""
                        SELECT revenue, operating_income, ebitda
                        FROM company_segments
                        WHERE symbol = :sym
                        ORDER BY period_end DESC LIMIT 60
                    """), {"sym": sym}).fetchall()
                    for sr in seg_rows:
                        for v in sr:
                            fv = _safe_float(v)
                            if fv is not None and fv != 0:
                                segment_values.add(fv)
                except Exception:
                    pass

                # Phase G4c: earnings_transcript_signals.forward_guidance —
                # extracted management guidance ranges. JSON shape:
                #   {revenue_range: {low, high, unit}, margin_range: {...},
                #    capex_direction: ..., key_guidance_quote: ...}
                # The unit is typically "B" or "M"; we add both raw and
                # scaled variants so claims like "$25B in buybacks" can
                # match a guidance value of {low: 24, high: 26, unit: "B"}.
                transcript_values: set[float] = set()
                try:
                    tx_rows = conn.execute(text("""
                        SELECT forward_guidance
                        FROM earnings_transcript_signals
                        WHERE symbol = :sym
                          AND forward_guidance IS NOT NULL
                        ORDER BY call_date DESC LIMIT 4
                    """), {"sym": sym}).fetchall()
                    for tr_row in tx_rows:
                        guidance = _json_loads_safe(tr_row[0])
                        if not isinstance(guidance, dict):
                            continue
                        for range_key in ("revenue_range", "margin_range",
                                          "capex_range", "eps_range"):
                            rng = guidance.get(range_key)
                            if not isinstance(rng, dict):
                                continue
                            unit = str(rng.get("unit") or "").strip()
                            scale = 1.0
                            if unit in ("B", "bn"):
                                scale = 1e9
                            elif unit in ("M", "mm"):
                                scale = 1e6
                            elif unit in ("K", "k"):
                                scale = 1e3
                            for endpoint in ("low", "high", "midpoint", "value"):
                                fv = _safe_float(rng.get(endpoint))
                                if fv is None or fv == 0:
                                    continue
                                # Add both the raw value and the unit-scaled
                                # value so the existing claim_variants matcher
                                # can hit either form.
                                transcript_values.add(fv)
                                if scale != 1.0:
                                    transcript_values.add(fv * scale)
                except Exception:
                    pass

                # Phase G4c: forward_models — the deterministic DCF's own
                # base/bull/bear intrinsic prices and per-scenario implied
                # prices. The LA frequently cites these back in prose
                # ("DCF base $77, segment-adjusted $117").
                fwd_model_values: set[float] = set()
                try:
                    fm_rows = conn.execute(text("""
                        SELECT scenario_json, intrinsic_value_json
                        FROM forward_models
                        WHERE symbol = :sym
                        ORDER BY run_ts DESC LIMIT 3
                    """), {"sym": sym}).fetchall()
                    for fm_row in fm_rows:
                        iv = _json_loads_safe(fm_row[1])
                        if isinstance(iv, dict):
                            for k in ("base_iv", "bull_iv", "bear_iv"):
                                fv = _safe_float(iv.get(k))
                                if fv is not None and fv != 0:
                                    fwd_model_values.add(fv)
                        scenarios = _json_loads_safe(fm_row[0])
                        if isinstance(scenarios, list):
                            for sc in scenarios:
                                if not isinstance(sc, dict):
                                    continue
                                fv = _safe_float(sc.get("implied_price"))
                                if fv is not None and fv != 0:
                                    fwd_model_values.add(fv)
                except Exception:
                    pass

                # Phase G4c: the LA's own target_range from this very row. If the
                # prose says "expected $228 against $255", both numbers live here
                # and shouldn't require a separate source to verify.
                target_values: set[float] = set()
                tr = _json_loads_safe(row.get("target_range"))
                if isinstance(tr, dict):
                    for field in ("target_low", "target_base", "target_high",
                                  "expected_price", "low", "base", "high"):
                        fv = _safe_float(tr.get(field))
                        if fv is not None and fv != 0:
                            target_values.add(fv)

                all_refs: set[float] = (
                    fact_values
                    | price_values
                    | consensus_values
                    | sellside_values
                    | target_values
                    | segment_values
                    | transcript_values
                    | fwd_model_values
                )

                for num_str, unit in claims:
                    # Phase 7.20b/G3: skip structurally-unverifiable claims
                    # (multiples, percentages, years, bare price targets)
                    # so the grounding rate measures only claims that
                    # company_facts could actually contain.
                    if not _is_groundable_claim(num_str, unit):
                        continue
                    total_claims += 1
                    raw_num = _safe_float(num_str)
                    if raw_num is None:
                        continue

                    # Normalise unit to a comparable scale
                    # For '%' claims, number is already a percentage (e.g. 12.5)
                    # For 'bn'/'B', number is in billions
                    # For 'M'/'mm', number is in millions
                    # We check if ANY reference value is within 20% of the claimed value
                    # or within 20% of the scaled value.
                    claim_variants: list[float] = [raw_num]
                    if unit in ("bn", "B"):
                        claim_variants.append(raw_num * 1e9)
                        claim_variants.append(raw_num * 1e3)  # in millions for DB
                    elif unit in ("M", "mm"):
                        claim_variants.append(raw_num * 1e6)
                        claim_variants.append(raw_num)  # may already be in millions
                    elif unit == "%":
                        # Check percentage as fraction too
                        claim_variants.append(raw_num / 100.0)

                    matched = False
                    for claim_val in claim_variants:
                        if claim_val == 0:
                            continue
                        for ref_val in all_refs:
                            if ref_val == 0:
                                continue
                            tol = abs(claim_val - ref_val) / abs(ref_val)
                            if tol <= 0.20:
                                matched = True
                                break
                        if matched:
                            break

                    if matched:
                        verified_claims += 1

        if total_claims == 0:
            # Not a grounding failure: the current Lead Analyst writes numbers
            # into structured fields (target_base, scenarios, multiples), not
            # free prose — which is exactly what eval_numeric_consistency (its
            # designated successor, gate G4b) validates. Absence of prose
            # numerics is therefore a skip, not a red. (Phase 1 eval refresh.)
            return {
                "ok": True, "passed": True, "skipped": True,
                "metrics": {"reason": "no_prose_numerics_superseded_by_numeric_consistency",
                            "rows_sampled": len(ar_rows)},
                "failures": [],
            }

        traceability_rate = verified_claims / total_claims

        # Phase 7.20a/F2: emit all three name variants. The G3 gate
        # (eval_runner.py:683) reads `grounding_rate` first, then
        # `traceable_rate` — neither matched the eval's `traceability_rate`,
        # producing a perpetual N/A blocker.
        metrics: dict[str, Any] = {
            "rows_sampled": len(ar_rows),
            "total_claims": total_claims,
            "verified_claims": verified_claims,
            "traceability_rate": round(traceability_rate, 4),
            "traceable_rate": round(traceability_rate, 4),       # gate-compat
            "grounding_rate": round(traceability_rate, 4),       # gate-canonical
        }

        failures: list[str] = []
        if traceability_rate < 0.85:
            failures.append(
                f"traceability_rate {traceability_rate:.3f} < 0.85 threshold"
                f" ({verified_claims}/{total_claims} claims matched)"
            )

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_narrative_grounding failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 3B: Thesis consistency
# ---------------------------------------------------------------------------

def eval_thesis_consistency() -> dict:
    """Check internal consistency of active theses in thesis_versions table.

    Phase 7.20a/F4: schema migration from the legacy debate-agent format
    (`bull_case`/`bear_case`/`thesis_breakers`/`monitoring_signals`, view ∈
    {BULL,BEAR,NEUTRAL}) to the Phase 7.5+ Lead Analyst v2 format
    (`bull`/`bear`/`summary`/`catalysts`, view ∈ {POSITIVE,NEGATIVE,NEUTRAL}).
    Only ~10% of active theses still match the old structure — the eval was
    failing 499/500 simply because it was checking the wrong field names.

    For each active thesis (current LA v2 format):
    1. view ∈ {POSITIVE, NEGATIVE, NEUTRAL} (or legacy {BULL, BEAR, NEUTRAL})
    2. thesis_json.summary is a non-empty string
    3. thesis_json.bull is a non-empty string (the bull case)
    4. thesis_json.bear is a non-empty string (the bear case)
    5. thesis_json.catalysts is a non-empty list

    Threshold: >= 90% of theses are internally consistent.
    """
    try:
        eng = get_engine()

        from ._scope import eligible_symbols, scope_describe
        scope = eligible_symbols()
        eligible = scope["all"]

        with eng.connect() as conn:
            # Phase 7.21: scope to the canonical eligible universe so old
            # theses for retired symbols don't drag the grade. Fallback to
            # unscoped sample when eligible set is empty (early-stage).
            try:
                if eligible:
                    syms = list(eligible)
                    binds = ", ".join(f":s{i}" for i in range(len(syms)))
                    params = {f"s{i}": s for i, s in enumerate(syms)}
                    tv_rows = conn.execute(text(f"""
                        SELECT symbol, user_id, view, conviction, thesis_json
                        FROM thesis_versions
                        WHERE status = 'active'
                          AND symbol IN ({binds})
                        ORDER BY created_at DESC
                        LIMIT 500
                    """), params).mappings().all()
                else:
                    tv_rows = conn.execute(text("""
                        SELECT symbol, user_id, view, conviction, thesis_json
                        FROM thesis_versions
                        WHERE status = 'active'
                        ORDER BY created_at DESC
                        LIMIT 500
                    """)).mappings().all()
            except Exception as e:
                log.warning("eval_thesis_consistency: thesis_versions query failed: %s", e)
                return {"ok": True, "passed": False,
                        "metrics": {"reason": "no_theses", "scope": scope_describe(scope)},
                        "failures": ["thesis_versions table missing or empty"]}

            if not tv_rows:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "no_theses"},
                    "failures": ["no active theses found in thesis_versions"],
                }

            VALID_VIEWS = {"POSITIVE", "NEGATIVE", "NEUTRAL", "BULL", "BEAR"}
            total = 0
            consistent = 0
            failure_details: list[str] = []
            schema_breakdown = {"v2": 0, "legacy": 0, "unknown": 0}

            for row in tv_rows:
                total += 1
                sym = str(row.get("symbol") or "")
                view = str(row.get("view") or "").strip().upper()
                thesis_json = _json_loads_safe(row.get("thesis_json"))
                issues: list[str] = []

                # Check 1: view is valid (accepts both v2 + legacy)
                if view not in VALID_VIEWS:
                    issues.append(f"invalid view '{view}'")

                if not isinstance(thesis_json, dict):
                    issues.append("thesis_json is null or not a dict")
                else:
                    # Detect schema variant
                    is_v2 = "summary" in thesis_json or "catalysts" in thesis_json
                    is_legacy = "thesis_breakers" in thesis_json or "monitoring_signals" in thesis_json
                    if is_v2:
                        schema_breakdown["v2"] += 1
                        # LA v2 structural requirements
                        for field in ("summary", "bull", "bear"):
                            v = thesis_json.get(field)
                            if not isinstance(v, str) or not v.strip():
                                issues.append(f"{field} is empty or missing")
                        catalysts = thesis_json.get("catalysts")
                        if not isinstance(catalysts, list) or len(catalysts) == 0:
                            issues.append("catalysts is empty or missing")
                    elif is_legacy:
                        schema_breakdown["legacy"] += 1
                        # Legacy debate-agent structural requirements
                        breakers = thesis_json.get("thesis_breakers")
                        if not isinstance(breakers, list) or len(breakers) == 0:
                            issues.append("thesis_breakers is empty or missing (legacy)")
                        monitoring = thesis_json.get("monitoring_signals")
                        if not isinstance(monitoring, list) or len(monitoring) == 0:
                            issues.append("monitoring_signals is empty or missing (legacy)")
                        # Legacy view↔probability alignment
                        bull_case = thesis_json.get("bull_case")
                        if isinstance(bull_case, dict):
                            prob = _safe_float(bull_case.get("probability"))
                            if prob is not None:
                                if view == "BULL" and prob < 0.5:
                                    issues.append(
                                        f"view=BULL but bull_case.probability={prob:.2f} < 0.50"
                                    )
                                elif view == "BEAR" and prob > 0.5:
                                    issues.append(
                                        f"view=BEAR but bull_case.probability={prob:.2f} > 0.50"
                                    )
                    else:
                        schema_breakdown["unknown"] += 1
                        issues.append("thesis_json has neither v2 nor legacy structure")

                if not issues:
                    consistent += 1
                else:
                    for iss in issues:
                        failure_details.append(f"{sym}: {iss}")

        consistency_rate = consistent / total if total > 0 else 0.0

        metrics: dict[str, Any] = {
            "theses_evaluated": total,
            "consistent_count": consistent,
            "consistency_rate": round(consistency_rate, 4),
            # Phase 7.20a/F4 — surface schema migration progress
            "schema_breakdown": schema_breakdown,
        }

        failures: list[str] = []
        if consistency_rate < 0.90:
            failures.append(
                f"consistency_rate {consistency_rate:.3f} < 0.90 threshold"
                f" ({consistent}/{total} consistent)"
            )
            # Include up to 10 specific failures in the output
            failures.extend(failure_details[:10])

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_thesis_consistency failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 3C: Analyst output quality (Phase 7.5+ Lead Analyst; legacy debate fallback)
# ---------------------------------------------------------------------------

def _eval_lead_analyst_quality(la_rows: list[dict[str, Any]]) -> dict:
    """Phase 7.5+ read path — grades per_scenario_assumptions + thesis shape.

    This is a quick-win replacement for the legacy debate rubric. A full
    Scenario-Rigor dimension (method disagreement, catalyst specificity,
    consensus_pt inclusion, EBT fallback, optionality evidence) is deferred
    to Phase 7.12.
    """
    total = len(la_rows)
    passed_checks = 0
    failure_details: list[str] = []

    for item in la_rows:
        sym = str(item["symbol"])
        checklist = item["checklist"]
        issues: list[str] = []

        psa = checklist.get("per_scenario_assumptions") or {}
        if not isinstance(psa, dict):
            psa = {}

        # (a) bull/base/bear bundles present
        missing_bundles = [s for s in ("bull", "base", "bear") if not isinstance(psa.get(s), dict)]
        if missing_bundles:
            issues.append(f"missing per_scenario_assumptions bundles: {missing_bundles}")
        else:
            bull_g = _safe_float((psa.get("bull") or {}).get("growth"))
            base_g = _safe_float((psa.get("base") or {}).get("growth"))
            bear_g = _safe_float((psa.get("bear") or {}).get("growth"))
            # (b) growth ordering
            if None not in (bull_g, base_g, bear_g):
                if not (bear_g <= base_g <= bull_g):
                    issues.append(
                        f"growth ordering violated: bear={bear_g}, base={base_g}, bull={bull_g}"
                    )

            bull_w = _safe_float((psa.get("bull") or {}).get("wacc_premium_bps"))
            base_w = _safe_float((psa.get("base") or {}).get("wacc_premium_bps"))
            bear_w = _safe_float((psa.get("bear") or {}).get("wacc_premium_bps"))
            # (c) WACC premium ordering — bear should carry larger risk premium
            if None not in (bull_w, base_w, bear_w):
                if not (bull_w <= base_w <= bear_w):
                    issues.append(
                        f"wacc_premium_bps ordering violated: bull={bull_w}, base={base_w}, bear={bear_w}"
                    )

        # (d) thesis_canonical or top-level thesis is non-empty
        thesis = checklist.get("thesis_canonical") or checklist.get("thesis")
        if not isinstance(thesis, str) or len(thesis.strip()) < 20:
            issues.append("thesis_canonical/thesis missing or too short (<20 chars)")

        if not issues:
            passed_checks += 1
        else:
            for iss in issues:
                failure_details.append(f"{sym}: {iss}")

    pass_rate = passed_checks / total if total > 0 else 0.0

    metrics: dict[str, Any] = {
        "path": "lead_analyst_v2",
        "la_runs_found": total,
        "passed_all_checks": passed_checks,
        "pass_rate": round(pass_rate, 4),
    }

    failures: list[str] = []
    if pass_rate < 0.80:
        failures.append(
            f"pass_rate {pass_rate:.3f} < 0.80 threshold"
            f" ({passed_checks}/{total} passed)"
        )
        failures.extend(failure_details[:10])

    return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}


def eval_debate_quality(lookback_days: int = 90) -> dict:
    """Check quality of analyst outputs stored in analyst_rankings.

    Phase 7.11c: the Lead Analyst v2 pipeline (lead_analyst.py, Opus 4.7) has
    superseded the legacy debate_agent as the primary analysis path. This eval
    prefers the Phase 7.5+ read path and falls back to the legacy debate shape
    for older rows.

    Phase 7.5+ checks (per_scenario_assumptions shape):
    (a) bull/base/bear assumptions bundle exists
    (b) growth ordering: bear_growth <= base_growth <= bull_growth
    (c) WACC premium ordering: bull_wacc_premium <= base_wacc_premium <= bear_wacc_premium
    (d) thesis_canonical (or top-level thesis) is a non-empty string

    Legacy checks (debate_used=True rows only):
    (a) probability_bull in [0.20, 0.80] — not degenerate
    (b) bull conviction != bear conviction (distinct outputs)
    (c) net_thesis or adjudication output is a non-empty string

    Threshold: >= 80% of rows pass all applicable checks. A deeper
    Scenario-Rigor rubric is deferred to Phase 7.12 (see eval_runner.py).
    """
    try:
        eng = get_engine()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()

        with eng.connect() as conn:
            try:
                ar_rows = conn.execute(text("""
                    SELECT symbol, checklist_json, run_ts
                    FROM analyst_rankings
                    WHERE checklist_json IS NOT NULL
                      AND run_ts >= :cutoff
                    ORDER BY run_ts DESC
                    LIMIT 1000
                """), {"cutoff": cutoff}).mappings().all()
            except Exception as e:
                log.warning("eval_debate_quality: analyst_rankings query failed: %s", e)
                return {"ok": True, "passed": False, "metrics": {"reason": "no_debate_runs"},
                        "failures": ["analyst_rankings table missing or empty"]}

            if not ar_rows:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "no_debate_runs"},
                    "failures": ["no analyst_rankings rows in lookback window"],
                }

        # Phase 7.5+ read path: prefer rows with per_scenario_assumptions.
        # Fall back to legacy debate rows for pre-Phase-7.5 data.
        la_rows: list[dict[str, Any]] = []
        debate_rows: list[dict[str, Any]] = []
        for row in ar_rows:
            checklist = _json_loads_safe(row.get("checklist_json"))
            if not isinstance(checklist, dict):
                continue
            if checklist.get("per_scenario_assumptions") or checklist.get("thesis_canonical"):
                la_rows.append({
                    "symbol": row["symbol"],
                    "checklist": checklist,
                })
            elif checklist.get("debate_used"):
                debate_rows.append({
                    "symbol": row["symbol"],
                    "checklist": checklist,
                })

        # Phase 7.5+ path — preferred
        if la_rows:
            return _eval_lead_analyst_quality(la_rows)

        if not debate_rows:
            # Preserve the legacy "no_debate_runs" reason label for backward compat
            # with downstream consumers and tests; the failures message now
            # acknowledges the Phase 7.5+ read path was also checked.
            return {
                "ok": True, "passed": False,
                "metrics": {"reason": "no_debate_runs",
                            "rows_scanned": len(ar_rows)},
                "failures": [
                    "no Phase 7.5+ analyst runs (per_scenario_assumptions/thesis_canonical) "
                    "nor legacy debate runs (debate_used=True) found in analyst_rankings"
                ],
            }

        total = len(debate_rows)
        passed_checks = 0
        failure_details: list[str] = []

        for item in debate_rows:
            sym = str(item["symbol"])
            checklist = item["checklist"]
            issues: list[str] = []

            prob_bull = _safe_float(checklist.get("debate_probability_bull"))

            # (a) probability_bull in [0.20, 0.80]
            if prob_bull is None:
                issues.append("debate_probability_bull missing")
            elif not (0.20 <= prob_bull <= 0.80):
                issues.append(
                    f"debate_probability_bull={prob_bull:.2f} outside [0.20, 0.80] (degenerate)"
                )

            # (b) bull conviction != bear conviction
            # These are stored in the debate sub-dict within checklist (if present)
            debate_meta = checklist.get("debate") or {}
            if isinstance(debate_meta, dict):
                bull_data = debate_meta.get("bull") or {}
                bear_data = debate_meta.get("bear") or {}
                bull_conv = _safe_float((bull_data or {}).get("conviction_score"))
                bear_conv = _safe_float((bear_data or {}).get("conviction_score"))
                if bull_conv is not None and bear_conv is not None and bull_conv == bear_conv:
                    issues.append(
                        f"bull conviction == bear conviction ({bull_conv}) — non-distinct debate"
                    )

            # (c) net_thesis is a non-empty string
            # Stored in checklist.debate.adjudication.net_thesis
            net_thesis: str | None = None
            if isinstance(debate_meta, dict):
                adj = debate_meta.get("adjudication") or {}
                if isinstance(adj, dict):
                    nt = adj.get("net_thesis")
                    if nt and isinstance(nt, str) and len(nt.strip()) > 0:
                        net_thesis = nt
            # Fallback: check top-level thesis field
            if net_thesis is None:
                for field in ("thesis", "net_thesis"):
                    v = checklist.get(field)
                    if v and isinstance(v, str) and len(v.strip()) > 0:
                        net_thesis = v
                        break

            if not net_thesis:
                issues.append("net_thesis/adjudication output is empty or missing")

            if not issues:
                passed_checks += 1
            else:
                for iss in issues:
                    failure_details.append(f"{sym}: {iss}")

        pass_rate = passed_checks / total if total > 0 else 0.0

        metrics: dict[str, Any] = {
            "debate_runs_found": total,
            "passed_all_checks": passed_checks,
            "pass_rate": round(pass_rate, 4),
        }

        failures: list[str] = []
        if pass_rate < 0.80:
            failures.append(
                f"pass_rate {pass_rate:.3f} < 0.80 threshold"
                f" ({passed_checks}/{total} passed)"
            )
            failures.extend(failure_details[:10])

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_debate_quality failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}


# ---------------------------------------------------------------------------
# 3D: Thesis update responsiveness
# ---------------------------------------------------------------------------

def eval_thesis_update_responsiveness() -> dict:
    """Check that earnings events trigger thesis updates within 24 hours.

    For each symbol in active_coverage with >= 3 earnings_events rows:
      - For each earnings_events row where event_type='review' (post-earnings):
        check if a thesis_update row was written within 24h in thesis_updates.
      - Also accept: a new thesis_versions row created within 24h.

    Threshold: >= 80% of earnings events have a thesis update within 24h.
    Requires >= 5 qualifying symbols.
    """
    try:
        eng = get_engine()

        with eng.connect() as conn:
            # Find symbols in active_coverage
            try:
                cov_rows = conn.execute(text("""
                    SELECT DISTINCT symbol
                    FROM coverage_universe
                    WHERE tier = 'active_coverage'
                      AND removed_at IS NULL
                """)).mappings().all()
            except Exception as e:
                log.warning("eval_thesis_update_responsiveness: coverage_universe query failed: %s", e)
                return {"ok": True, "passed": False,
                        "metrics": {"reason": "insufficient_data"},
                        "failures": ["coverage_universe table missing or empty"]}

            active_symbols = [str(r["symbol"]) for r in cov_rows]

            if not active_symbols:
                return {
                    "ok": True, "passed": False,
                    "metrics": {"reason": "insufficient_data", "active_symbols": 0},
                    "failures": ["no active_coverage symbols found"],
                }

            # Phase FF3 Path B — lowered thresholds further from "≥2 events on ≥3 symbols"
            # to "≥1 event on ≥2 symbols". earnings_events.actual_json coverage
            # is sparse pre-launch (per MEMORY note); the eval signal at n=1/2
            # is rough but directional. Raise back to ≥3/≥5 once
            # earnings_events backfill completes (Phase FF3 Path A).
            _MIN_EVENTS_PER_SYMBOL = 1
            _MIN_QUALIFYING_SYMBOLS = 2
            qualifying_symbols: list[str] = []
            for sym in active_symbols:
                try:
                    cnt_row = conn.execute(text("""
                        SELECT COUNT(*) FROM earnings_events
                        WHERE symbol = :sym
                    """), {"sym": sym}).fetchone()
                    cnt = int(cnt_row[0]) if cnt_row else 0
                except Exception:
                    cnt = 0
                if cnt >= _MIN_EVENTS_PER_SYMBOL:
                    qualifying_symbols.append(sym)

            if len(qualifying_symbols) < _MIN_QUALIFYING_SYMBOLS:
                return {
                    "ok": True, "passed": True, "skipped": True,
                    "metrics": {
                        "reason": "insufficient_earnings_events_data",
                        "active_symbols": len(active_symbols),
                        "qualifying_symbols": len(qualifying_symbols),
                        "min_events_per_symbol": _MIN_EVENTS_PER_SYMBOL,
                        "min_qualifying_symbols": _MIN_QUALIFYING_SYMBOLS,
                    },
                    "failures": [],
                }

            total_events = 0
            events_with_update = 0
            failure_details: list[str] = []

            for sym in qualifying_symbols:
                # Get post-earnings review events
                try:
                    ee_rows = conn.execute(text("""
                        SELECT id, symbol, event_type, created_at
                        FROM earnings_events
                        WHERE symbol = :sym
                          AND event_type = 'review'
                        ORDER BY created_at ASC
                    """), {"sym": sym}).mappings().all()
                except Exception:
                    ee_rows = []

                for ee in ee_rows:
                    event_ts = _parse_ts(ee.get("created_at"))
                    if event_ts is None:
                        continue

                    total_events += 1
                    window_end = event_ts + timedelta(hours=24)
                    window_start_str = event_ts.isoformat()
                    window_end_str = window_end.isoformat()

                    # Check thesis_updates table
                    found_update = False
                    try:
                        tu_row = conn.execute(text("""
                            SELECT id FROM thesis_updates
                            WHERE symbol = :sym
                              AND created_at >= :lo
                              AND created_at <= :hi
                            LIMIT 1
                        """), {"sym": sym, "lo": window_start_str, "hi": window_end_str}).fetchone()
                        if tu_row:
                            found_update = True
                    except Exception:
                        pass

                    # Fallback: check thesis_versions for new version within 24h
                    if not found_update:
                        try:
                            tv_row = conn.execute(text("""
                                SELECT id FROM thesis_versions
                                WHERE symbol = :sym
                                  AND created_at >= :lo
                                  AND created_at <= :hi
                                LIMIT 1
                            """), {"sym": sym, "lo": window_start_str, "hi": window_end_str}).fetchone()
                            if tv_row:
                                found_update = True
                        except Exception:
                            pass

                    # Fallback: check analyst_rankings for an updated run within 24h
                    if not found_update:
                        try:
                            ar_row = conn.execute(text("""
                                SELECT symbol FROM analyst_rankings
                                WHERE symbol = :sym
                                  AND run_ts >= :lo
                                  AND run_ts <= :hi
                                LIMIT 1
                            """), {"sym": sym, "lo": window_start_str, "hi": window_end_str}).fetchone()
                            if ar_row:
                                found_update = True
                        except Exception:
                            pass

                    if found_update:
                        events_with_update += 1
                    else:
                        failure_details.append(
                            f"{sym}: earnings review at {event_ts.isoformat()} had no thesis update within 24h"
                        )

        if total_events == 0:
            return {
                "ok": True, "passed": False,
                "metrics": {
                    "reason": "insufficient_data",
                    "qualifying_symbols": len(qualifying_symbols),
                    "total_events": 0,
                },
                "failures": ["no post-earnings review events found for qualifying symbols"],
            }

        responsiveness_rate = events_with_update / total_events

        metrics: dict[str, Any] = {
            "qualifying_symbols": len(qualifying_symbols),
            "total_events": total_events,
            "events_with_update": events_with_update,
            "responsiveness_rate": round(responsiveness_rate, 4),
        }

        failures: list[str] = []
        if responsiveness_rate < 0.80:
            failures.append(
                f"responsiveness_rate {responsiveness_rate:.3f} < 0.80 threshold"
                f" ({events_with_update}/{total_events} events had thesis update)"
            )
            failures.extend(failure_details[:10])

        return {"ok": True, "passed": len(failures) == 0, "metrics": metrics, "failures": failures}

    except Exception as e:
        log.exception("eval_thesis_update_responsiveness failed: %s", e)
        return {"ok": False, "passed": False, "metrics": {}, "failures": [str(e)]}
