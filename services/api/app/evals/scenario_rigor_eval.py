# app/evals/scenario_rigor_eval.py
"""Phase 7.12a — Scenario Rigor dimension.

Grades the substance of the Phase 7.5+ Lead Analyst pipeline output:
per-scenario assumption coherence, method disagreement dispersion,
consensus_pt inclusion, EBT-fallback hit rate, and optionality evidence.

Each scorer reads analyst_rankings.checklist_json over a lookback window
and returns the standard eval dict:
    {"ok": bool, "passed": bool, "metrics": dict, "failures": list,
     "skipped"?: bool, "reason"?: str}

Thresholds are set loose on purpose (0.60-0.80 depending on scorer) — the
dimension is informational in its first iteration; a deeper rubric with
LLM-as-judge and per-method directional accuracy lives in Phase 7.12c/d.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

__all__ = [
    "eval_scenario_coherence",
    "eval_method_disagreement",
    "eval_consensus_pt_inclusion",
    "eval_ebt_fallback_hit_rate",
    "eval_optionality_evidence_quality",
]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_LOOKBACK_DAYS = 90
_MIN_ROWS = 10
_LIMIT = 500  # max analyst_rankings rows to scan

# EBT-fallback covers these sectors per Phase 7.9a; match is case-insensitive
# substring.
_EBT_SECTORS = ("health", "pharma", "biotech", "financial", "bank", "energy")

_OPTIONALITY_EVIDENCE_SOURCES = {
    "tam_study", "analog_deal", "option_pricing", "consensus_cite",
}


# ---------------------------------------------------------------------------
# Shared helpers (copy pattern from llm_quality_eval.py — intentional, no
# cross-module coupling so each eval module stays independently testable).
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


def _fetch_la_rows(lookback_days: int = _LOOKBACK_DAYS) -> list[dict]:
    """Fetch analyst_rankings rows within lookback; parse checklist_json.

    Filter: only rows with Phase 7.5+ markers (per_scenario_assumptions OR
    thesis_canonical present). Pre-7.5 rows + ETFs get skipped by caller.
    """
    try:
        eng = get_engine()
    except Exception as e:
        log.warning("scenario_rigor: get_engine failed: %s", e)
        return []

    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    try:
        with eng.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT symbol, region, run_ts, checklist_json
                FROM analyst_rankings
                WHERE checklist_json IS NOT NULL
                  AND run_ts >= :cutoff
                ORDER BY run_ts DESC
                LIMIT {int(_LIMIT)}
            """), {"cutoff": cutoff}).mappings().all()
    except Exception as e:
        log.warning("scenario_rigor: analyst_rankings query failed: %s", e)
        return []

    parsed: list[dict] = []
    for row in rows:
        cj = _json_loads_safe(row.get("checklist_json"))
        if not isinstance(cj, dict):
            continue
        # Phase 7.5+ marker: require either per_scenario_assumptions or
        # thesis_canonical — prevents mixing pre-7.5 rows into the grade.
        if not (cj.get("per_scenario_assumptions") or cj.get("thesis_canonical")):
            continue
        parsed.append({
            "symbol": row["symbol"],
            "region": row.get("region") or "us",
            "checklist": cj,
        })
    return parsed


def _skip_result(reason: str, metrics: dict | None = None) -> dict:
    return {
        "ok": True,
        "passed": None,
        "skipped": True,
        "reason": reason,
        "metrics": metrics or {},
        "failures": [],
    }


def _coeff_of_variation(values: list[float]) -> float | None:
    """Coefficient of variation = stddev / |mean|. None if <2 non-null or mean=0."""
    clean = [v for v in values if v is not None and not math.isnan(v)]
    if len(clean) < 2:
        return None
    mean = sum(clean) / len(clean)
    if mean == 0:
        return None
    var = sum((v - mean) ** 2 for v in clean) / len(clean)
    std = math.sqrt(var)
    return std / abs(mean)


# ---------------------------------------------------------------------------
# Scorer 1: eval_scenario_coherence
# ---------------------------------------------------------------------------

def eval_scenario_coherence(lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Grade bull/base/bear assumption coherence on per_scenario_assumptions.

    Per-row checks:
      (a) growth_cagr ordering: bear <= base <= bull
      (b) wacc_risk_premium_bps ordering: bull <= base <= bear (risk inverse)
      (c) margin_y5 ordering: bear <= base <= bull
      (d) catalyst: non-empty, ≥10 chars per scenario (named, not placeholder)
      (e) evidence_citations: ≥2 per scenario

    Threshold: ≥80% of rows clean.
    """
    rows = _fetch_la_rows(lookback_days)
    if len(rows) < _MIN_ROWS:
        return _skip_result(f"only_{len(rows)}_LA_rows_need_{_MIN_ROWS}",
                            {"rows_scanned": len(rows)})

    total = len(rows)
    passed_clean = 0
    failure_details: list[str] = []

    for item in rows:
        sym = str(item["symbol"])
        cj = item["checklist"]
        psa = cj.get("per_scenario_assumptions") or {}
        if not isinstance(psa, dict):
            continue

        issues: list[str] = []

        def _g(name: str, key: str) -> float | None:
            b = psa.get(name) or {}
            if not isinstance(b, dict):
                return None
            return _safe_float(b.get(key))

        bull_g, base_g, bear_g = _g("bull", "growth_cagr"), _g("base", "growth_cagr"), _g("bear", "growth_cagr")
        if None not in (bull_g, base_g, bear_g):
            if not (bear_g <= base_g <= bull_g):
                issues.append(
                    f"growth_cagr ordering violated: bear={bear_g}, base={base_g}, bull={bull_g}"
                )

        bull_w, base_w, bear_w = _g("bull", "wacc_risk_premium_bps"), _g("base", "wacc_risk_premium_bps"), _g("bear", "wacc_risk_premium_bps")
        if None not in (bull_w, base_w, bear_w):
            if not (bull_w <= base_w <= bear_w):
                issues.append(
                    f"wacc_risk_premium_bps ordering violated: bull={bull_w}, base={base_w}, bear={bear_w}"
                )

        bull_m, base_m, bear_m = _g("bull", "margin_y5"), _g("base", "margin_y5"), _g("bear", "margin_y5")
        if None not in (bull_m, base_m, bear_m):
            if not (bear_m <= base_m <= bull_m):
                issues.append(
                    f"margin_y5 ordering violated: bear={bear_m}, base={base_m}, bull={bull_m}"
                )

        for scenario in ("bull", "base", "bear"):
            b = psa.get(scenario) or {}
            catalyst = b.get("catalyst")
            if not isinstance(catalyst, str) or len(catalyst.strip()) < 10:
                issues.append(f"{scenario}.catalyst missing or <10 chars")
            ec = b.get("evidence_citations") or []
            if not isinstance(ec, list) or len(ec) < 2:
                issues.append(f"{scenario}.evidence_citations has <2 entries")

        if not issues:
            passed_clean += 1
        else:
            for iss in issues:
                failure_details.append(f"{sym}: {iss}")

    pass_rate = passed_clean / total if total else 0.0
    metrics = {
        "rows_scanned": total,
        "passed_all_checks": passed_clean,
        "pass_rate": round(pass_rate, 4),
        "threshold": 0.80,
    }
    failures: list[str] = []
    if pass_rate < 0.80:
        failures.append(
            f"coherence pass_rate {pass_rate:.3f} < 0.80 ({passed_clean}/{total})"
        )
        failures.extend(failure_details[:10])

    return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
            "failures": failures}


# ---------------------------------------------------------------------------
# Scorer 2: eval_method_disagreement
# ---------------------------------------------------------------------------

def eval_method_disagreement(lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Measure dispersion across per_scenario_method_prices.

    For each row + scenario, compute coefficient of variation across non-null
    methods (dcf, forward_pe, peer, consensus, peg).

    Failure modes:
      - Monotone (0 rows with any disagreement >10%) — model collapses to one method.
      - Catastrophic (>30% of rows have disagreement >80% on base scenario) — methods
        wildly incoherent.

    Healthy state: >30% disagreement rate is expected and reported as information.
    """
    rows = _fetch_la_rows(lookback_days)
    if len(rows) < _MIN_ROWS:
        return _skip_result(f"only_{len(rows)}_LA_rows_need_{_MIN_ROWS}",
                            {"rows_scanned": len(rows)})

    total = len(rows)
    base_cvs: list[float] = []
    high_disagreement_count = 0  # cv > 0.30 (informational)
    catastrophic_count = 0       # cv > 0.80 (failure)
    any_disagreement_count = 0   # cv > 0.10 (anti-monotone check)

    for item in rows:
        cj = item["checklist"]
        psm = cj.get("per_scenario_method_prices") or {}
        if not isinstance(psm, dict):
            continue
        base = psm.get("base") or {}
        if not isinstance(base, dict):
            continue
        method_prices = [_safe_float(base.get(k)) for k in ("dcf", "forward_pe", "peer", "consensus", "peg")]
        cv = _coeff_of_variation([p for p in method_prices if p is not None])
        if cv is None:
            continue
        base_cvs.append(cv)
        if cv > 0.10:
            any_disagreement_count += 1
        if cv > 0.30:
            high_disagreement_count += 1
        if cv > 0.80:
            catastrophic_count += 1

    if not base_cvs:
        return _skip_result("no_rows_with_multi_method_prices",
                            {"rows_scanned": total})

    n = len(base_cvs)
    catastrophic_rate = catastrophic_count / n
    any_disagreement_rate = any_disagreement_count / n
    mean_cv = sum(base_cvs) / n

    failures: list[str] = []
    if any_disagreement_rate < 0.05:
        failures.append(
            f"methods too monotone: only {any_disagreement_rate:.1%} of rows disagree >10% "
            f"(model may be collapsing to a single method)"
        )
    if catastrophic_rate > 0.30:
        failures.append(
            f"catastrophic disagreement on {catastrophic_rate:.1%} of rows (>80% CV); "
            f"methods are in different zip codes"
        )

    metrics = {
        "rows_scanned": total,
        "rows_with_multi_method_prices": n,
        "mean_base_cv": round(mean_cv, 4),
        "any_disagreement_rate": round(any_disagreement_rate, 4),
        "high_disagreement_rate": round(high_disagreement_count / n, 4),
        "catastrophic_rate": round(catastrophic_rate, 4),
        "thresholds": {"min_any_disagreement": 0.05, "max_catastrophic": 0.30},
    }
    return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
            "failures": failures}


# ---------------------------------------------------------------------------
# Scorer 3: eval_consensus_pt_inclusion
# ---------------------------------------------------------------------------

def eval_consensus_pt_inclusion(lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Phase 7.6 shipped consensus_pt as the 4th blended method. Measure coverage.

    Pass: ≥70% of rows with sell_side_pt present ALSO have
    per_scenario_method_prices.base.consensus populated.
    """
    rows = _fetch_la_rows(lookback_days)
    if len(rows) < _MIN_ROWS:
        return _skip_result(f"only_{len(rows)}_LA_rows_need_{_MIN_ROWS}",
                            {"rows_scanned": len(rows)})

    total = len(rows)
    eligible = 0  # rows with sell_side_pt available
    with_consensus = 0  # rows that actually used it in blending

    for item in rows:
        cj = item["checklist"]
        sell_side_pt = _safe_float(cj.get("sell_side_pt"))
        if sell_side_pt is None:
            continue
        eligible += 1
        psm = cj.get("per_scenario_method_prices") or {}
        base = (psm or {}).get("base") or {}
        if isinstance(base, dict) and _safe_float(base.get("consensus")) is not None:
            with_consensus += 1

    if eligible < _MIN_ROWS:
        return _skip_result(f"only_{eligible}_rows_have_sell_side_pt",
                            {"rows_scanned": total, "eligible": eligible})

    rate = with_consensus / eligible
    metrics = {
        "rows_scanned": total,
        "eligible_with_sell_side_pt": eligible,
        "using_consensus_in_base": with_consensus,
        "inclusion_rate": round(rate, 4),
        "threshold": 0.70,
    }
    failures: list[str] = []
    if rate < 0.70:
        failures.append(
            f"consensus_pt inclusion rate {rate:.3f} < 0.70 "
            f"({with_consensus}/{eligible} eligible rows); the 4th method is "
            f"underused — check _DEFAULT_METHOD_WEIGHTS + method_limits logic"
        )
    return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
            "failures": failures}


# ---------------------------------------------------------------------------
# Scorer 4: eval_ebt_fallback_hit_rate — STUBBED until _margin_source is
# persisted into checklist_json (tracked for Phase 7.13 prereq).
# ---------------------------------------------------------------------------

def eval_ebt_fallback_hit_rate(lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Phase 7.9a shipped EBT fallback for pharma/banks/energy. Measure hit rate.

    STUBBED: requires `_margin_source` from forward_model.assumption_calibrator
    to be surfaced into checklist_json. Currently the field lives only in the
    in-memory calibrator output (see assumption_calibrator.py:424). Blocking
    dependency: persist_verdict / _tool_derived flow needs to capture and
    forward the `_margin_source` key.

    When unblocked, this will check:
      - For sector ∈ {Healthcare/Pharma, Financials, Energy}
      - ≥60% use `xbrl_historical` or `xbrl_historical_ebt_fallback`
        (not `enrichment_stale` or `finnhub_fallback`)
    """
    return _skip_result(
        "needs_margin_source_persisted_in_checklist_json",
        {"blocked_by": "Phase 7.13 prereq: surface assumption_calibrator._margin_source "
                       "into analyst_rankings.checklist_json"},
    )


# ---------------------------------------------------------------------------
# Scorer 5: eval_optionality_evidence_quality
# ---------------------------------------------------------------------------

def eval_optionality_evidence_quality(lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Scenarios with optionality.value_per_share > 0 must carry structured evidence.

    Per-scenario checks (bull/base/bear) when optionality.value_per_share > 0:
      (a) each evidence[] item has non-empty mechanism (≥20 chars)
      (b) each evidence[] item has magnitude_source ∈ enum
      (c) sum of evidence[].value_per_share matches declared ±5%
      (d) variant_perception mentions at least one mechanism substring (case-insensitive,
          ≥1 token overlap of 3+ chars)

    Threshold: ≥80% of optionality-using rows clean. Rows without optionality: skipped.
    """
    rows = _fetch_la_rows(lookback_days)
    if len(rows) < _MIN_ROWS:
        return _skip_result(f"only_{len(rows)}_LA_rows_need_{_MIN_ROWS}",
                            {"rows_scanned": len(rows)})

    total = len(rows)
    optionality_rows = 0
    clean_rows = 0
    failure_details: list[str] = []

    for item in rows:
        sym = str(item["symbol"])
        cj = item["checklist"]
        psa = cj.get("per_scenario_assumptions") or {}
        if not isinstance(psa, dict):
            continue

        vp = cj.get("variant_perception") or ""
        if not isinstance(vp, str):
            vp = ""
        vp_lower = vp.lower()

        row_uses_optionality = False
        row_issues: list[str] = []

        for scenario in ("bull", "base", "bear"):
            b = psa.get(scenario) or {}
            opt = b.get("optionality") if isinstance(b, dict) else None
            if not isinstance(opt, dict):
                continue
            declared = _safe_float(opt.get("value_per_share"))
            if declared is None or declared <= 0:
                continue
            row_uses_optionality = True

            evidence = opt.get("evidence") or []
            if not isinstance(evidence, list) or not evidence:
                row_issues.append(f"{scenario}.optionality declared but evidence[] empty")
                continue

            evidence_sum = 0.0
            mechanisms_any: list[str] = []
            for i, ev in enumerate(evidence):
                if not isinstance(ev, dict):
                    row_issues.append(f"{scenario}.evidence[{i}] not a dict")
                    continue
                mech = ev.get("mechanism")
                if not isinstance(mech, str) or len(mech.strip()) < 20:
                    row_issues.append(f"{scenario}.evidence[{i}].mechanism missing or <20 chars")
                else:
                    mechanisms_any.append(mech)
                src = ev.get("magnitude_source")
                if src not in _OPTIONALITY_EVIDENCE_SOURCES:
                    row_issues.append(f"{scenario}.evidence[{i}].magnitude_source={src!r} not in enum")
                vps = _safe_float(ev.get("value_per_share"))
                if vps is not None:
                    evidence_sum += vps

            if evidence_sum > 0 and abs(evidence_sum - declared) / max(abs(declared), 1e-6) > 0.05:
                row_issues.append(
                    f"{scenario}.optionality sum {evidence_sum:.2f} diverges from "
                    f"declared {declared:.2f} by >5%"
                )

            # variant_perception mention check — look for any 3+ char token from mechanisms
            if mechanisms_any and vp_lower:
                hit = False
                for mech in mechanisms_any:
                    for tok in mech.lower().split():
                        tok = tok.strip(" .,;:()[]\"'")
                        if len(tok) >= 4 and tok in vp_lower:
                            hit = True
                            break
                    if hit:
                        break
                if not hit:
                    row_issues.append(
                        f"{scenario}.optionality evidence mechanism absent from variant_perception"
                    )
            elif mechanisms_any and not vp_lower:
                row_issues.append(f"variant_perception missing despite optionality evidence")

        if not row_uses_optionality:
            continue
        optionality_rows += 1
        if not row_issues:
            clean_rows += 1
        else:
            for iss in row_issues:
                failure_details.append(f"{sym}: {iss}")

    if optionality_rows < _MIN_ROWS:
        return _skip_result(
            f"only_{optionality_rows}_rows_use_optionality_need_{_MIN_ROWS}",
            {"rows_scanned": total, "optionality_rows": optionality_rows},
        )

    rate = clean_rows / optionality_rows
    metrics = {
        "rows_scanned": total,
        "optionality_rows": optionality_rows,
        "clean_rows": clean_rows,
        "pass_rate": round(rate, 4),
        "threshold": 0.80,
    }
    failures: list[str] = []
    if rate < 0.80:
        failures.append(
            f"optionality evidence quality pass_rate {rate:.3f} < 0.80 "
            f"({clean_rows}/{optionality_rows})"
        )
        failures.extend(failure_details[:10])
    return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
            "failures": failures}
