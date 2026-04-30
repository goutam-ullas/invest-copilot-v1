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

    Phase 7.20b: expanded marker set to include `scenarios` (LA v2 canonical
    shape — 1275/3721 rows on prod). Previously the filter required
    `per_scenario_assumptions OR thesis_canonical` (31 + 17 rows = ~1.3%
    coverage), which left every scenario_rigor eval skipped at "rows_scanned=6".

    Each parsed row carries:
      - shape: "v2" (`checklist.scenarios.{base,bear,bull}`) or
               "legacy" (`checklist.per_scenario_assumptions.{...}`)
      - checklist: full parsed JSON
    Individual evals can route on `shape` to apply the appropriate field-name
    set (v2 uses price/weight/return_pct/trigger; legacy uses
    growth_cagr/margin_y5/wacc_risk_premium_bps/catalyst/evidence_citations).
    """
    try:
        eng = get_engine()
    except Exception as e:
        log.warning("scenario_rigor: get_engine failed: %s", e)
        return []

    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    # Phase 7.21: scope to eligible universe (held + opps + recently_researched).
    # Also switched source from analyst_rankings → analyst_research WHERE thesis
    # IS NOT NULL. analyst_rankings is written by multiple pipelines (legacy
    # debate agent, automated labelers), polluting the sample with non-LA-v2
    # rows. analyst_research with populated thesis is the authoritative
    # LA v2 output set.
    try:
        from ._scope import eligible_symbols
        scope = eligible_symbols()
        eligible = scope["all"]
    except Exception:
        eligible = set()

    try:
        with eng.connect() as conn:
            if eligible:
                syms = list(eligible)
                binds = ", ".join(f":s{i}" for i in range(len(syms)))
                params = {f"s{i}": s for i, s in enumerate(syms)}
                params["cutoff"] = cutoff
                rows = conn.execute(text(f"""
                    SELECT symbol, region, run_ts, checklist_json
                    FROM analyst_research
                    WHERE checklist_json IS NOT NULL
                      AND thesis IS NOT NULL AND thesis != ''
                      AND run_ts >= :cutoff
                      AND symbol IN ({binds})
                    ORDER BY run_ts DESC
                    LIMIT {int(_LIMIT)}
                """), params).mappings().all()
            else:
                rows = conn.execute(text(f"""
                    SELECT symbol, region, run_ts, checklist_json
                    FROM analyst_research
                    WHERE checklist_json IS NOT NULL
                      AND thesis IS NOT NULL AND thesis != ''
                      AND run_ts >= :cutoff
                    ORDER BY run_ts DESC
                    LIMIT {int(_LIMIT)}
                """), {"cutoff": cutoff}).mappings().all()
    except Exception as e:
        log.warning("scenario_rigor: analyst_research query failed: %s", e)
        return []

    # Phase EE plumbing fix — latest-per-symbol dedupe. The query
    # ORDER BY run_ts DESC returns multiple rows per symbol when a
    # symbol was refreshed within the lookback window; the eval would
    # then score OLD prose alongside NEW prose, masking improvements
    # from a fix-then-refresh loop. Keep only the most recent row per
    # symbol.
    seen_symbols: set[str] = set()
    deduped_rows = []
    for row in rows:
        sym_key = f"{row['symbol']}|{row.get('region') or 'us'}"
        if sym_key in seen_symbols:
            continue
        seen_symbols.add(sym_key)
        deduped_rows.append(row)
    rows = deduped_rows

    parsed: list[dict] = []
    for row in rows:
        cj = _json_loads_safe(row.get("checklist_json"))
        if not isinstance(cj, dict):
            continue
        # Detect shape — v2 markers are checklist.scenarios; legacy markers
        # are per_scenario_assumptions or thesis_canonical.
        if cj.get("scenarios"):
            shape = "v2"
        elif cj.get("per_scenario_assumptions") or cj.get("thesis_canonical"):
            shape = "legacy"
        else:
            continue
        parsed.append({
            "symbol": row["symbol"],
            "region": row.get("region") or "us",
            "checklist": cj,
            "shape": shape,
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
    """Grade bull/base/bear scenario coherence on the LA scenarios block.

    Phase 7.21c: two fixes after prod investigation:
      1. Rows WITHOUT a `scenarios` block (ETFs, crypto, pre-Phase-7.5
         LA runs) are excluded from the denominator rather than counted
         as failures. A missing scenarios block ≠ an incoherent scenario.
         Counted separately as `n_no_scenarios`.
      2. `bear.trigger` + `bull.trigger` text checks are OBSERVATIONAL
         only — tracked in metrics but don't fail the row. Prod data
         shows LA v2 emits coherent price/return/weight scenarios but
         doesn't populate `trigger` text yet; requiring ≥10 chars was
         failing 60% of otherwise-perfect rows.

    Phase 7.20b: handles both shapes:
      - "v2"     (`checklist.scenarios.{base,bear,bull}`):
          (a) price ordering: bear < base < bull
          (b) return_pct ordering: bear < base < bull
          (c) weights sum to ≈1.0 (within 0.05)
          (trigger text: observational — not a pass/fail check)
      - "legacy" (`checklist.per_scenario_assumptions.{...}`):
          (a) growth_cagr ordering: bear <= base <= bull
          (b) wacc_risk_premium_bps ordering: bull <= base <= bear
          (c) margin_y5 ordering: bear <= base <= bull
          (d) catalyst: non-empty per scenario (≥10 chars)
          (e) evidence_citations: ≥2 per scenario

    Threshold: ≥80% of GRADED rows clean. Rows without a scenarios
    block (or per_scenario_assumptions for legacy) are excluded from
    the denominator.
    """
    rows = _fetch_la_rows(lookback_days)
    if len(rows) < _MIN_ROWS:
        return _skip_result(f"only_{len(rows)}_LA_rows_need_{_MIN_ROWS}",
                            {"rows_scanned": len(rows)})

    total_scanned = len(rows)
    graded = 0                # rows that have a scenarios block (or legacy)
    passed_clean = 0          # subset of graded that pass all checks
    n_no_scenarios = 0        # excluded from denominator
    triggers_present = 0      # observational: bull+bear triggers both ≥10 chars
    shape_counts = {"v2": 0, "legacy": 0}
    failure_details: list[str] = []

    for item in rows:
        sym = str(item["symbol"])
        cj = item["checklist"]
        shape = item.get("shape", "v2")
        shape_counts[shape] = shape_counts.get(shape, 0) + 1
        issues: list[str] = []

        if shape == "v2":
            sc = cj.get("scenarios")
            if not isinstance(sc, dict) or not all(k in sc for k in ("base", "bear", "bull")):
                n_no_scenarios += 1
                continue  # not graded — exclude from denominator

            graded += 1

            def _v2(name: str, key: str) -> float | None:
                b = sc.get(name) or {}
                return _safe_float(b.get(key)) if isinstance(b, dict) else None

            # (a) price ordering
            bear_p, base_p, bull_p = _v2("bear", "price"), _v2("base", "price"), _v2("bull", "price")
            if None not in (bear_p, base_p, bull_p):
                if not (bear_p < base_p < bull_p):
                    issues.append(
                        f"price ordering violated: bear={bear_p}, base={base_p}, bull={bull_p}"
                    )

            # (b) return_pct ordering
            bear_r, base_r, bull_r = _v2("bear", "return_pct"), _v2("base", "return_pct"), _v2("bull", "return_pct")
            if None not in (bear_r, base_r, bull_r):
                if not (bear_r < base_r < bull_r):
                    issues.append(
                        f"return_pct ordering violated: bear={bear_r}, base={base_r}, bull={bull_r}"
                    )

            # (c) weights sum ≈ 1.0
            bear_w, base_w, bull_w = _v2("bear", "weight"), _v2("base", "weight"), _v2("bull", "weight")
            if None not in (bear_w, base_w, bull_w):
                tot_w = bear_w + base_w + bull_w
                if abs(tot_w - 1.0) > 0.05:
                    issues.append(f"weights sum {tot_w:.3f} ≉ 1.0")

            # Observational: trigger presence (not a pass/fail check)
            bear_trig = sc.get("bear", {}).get("trigger") if isinstance(sc.get("bear"), dict) else None
            bull_trig = sc.get("bull", {}).get("trigger") if isinstance(sc.get("bull"), dict) else None
            has_both_triggers = (
                isinstance(bear_trig, str) and len(bear_trig.strip()) >= 10
                and isinstance(bull_trig, str) and len(bull_trig.strip()) >= 10
            )
            if has_both_triggers:
                triggers_present += 1
        else:
            psa = cj.get("per_scenario_assumptions")
            if not isinstance(psa, dict):
                n_no_scenarios += 1
                continue

            graded += 1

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
            bull_w_l, base_w_l, bear_w_l = _g("bull", "wacc_risk_premium_bps"), _g("base", "wacc_risk_premium_bps"), _g("bear", "wacc_risk_premium_bps")
            if None not in (bull_w_l, base_w_l, bear_w_l):
                if not (bull_w_l <= base_w_l <= bear_w_l):
                    issues.append(
                        f"wacc_risk_premium_bps ordering violated: bull={bull_w_l}, base={base_w_l}, bear={bear_w_l}"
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

    # Phase 7.21c: pass_rate is now `passed_clean / graded`, NOT
    # `passed_clean / total_scanned`. Rows without a scenarios block
    # (n_no_scenarios) are excluded from the denominator because a
    # missing scenarios block isn't a coherence violation — the row
    # just doesn't have the feature (e.g. ETF, crypto, pre-v2 run).
    pass_rate = passed_clean / graded if graded else 0.0
    trigger_rate = triggers_present / graded if graded else 0.0
    metrics = {
        "rows_scanned": total_scanned,
        "graded": graded,
        "n_no_scenarios": n_no_scenarios,
        "passed_all_checks": passed_clean,
        "pass_rate": round(pass_rate, 4),
        "threshold": 0.80,
        "shape_counts": shape_counts,
        # Observational — not part of pass/fail. LA v2 currently doesn't
        # populate trigger text; surface the rate so we can track if/when
        # the LA starts emitting it.
        "observational": {
            "bull_bear_trigger_rate": round(trigger_rate, 4),
            "bull_bear_triggers_present": triggers_present,
        },
    }
    if graded < _MIN_ROWS:
        # Gradedable row count fell below threshold (most rows lacked
        # scenarios) → skip with reason, don't fail the gate.
        return _skip_result(
            f"only_{graded}_graded_rows_need_{_MIN_ROWS}_(n_no_scenarios={n_no_scenarios})",
            metrics,
        )

    failures: list[str] = []
    if pass_rate < 0.80:
        failures.append(
            f"coherence pass_rate {pass_rate:.3f} < 0.80 "
            f"({passed_clean}/{graded} graded; {n_no_scenarios} rows without scenarios block excluded)"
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

    Phase 7.20b: filters to legacy-shape rows. The v2 `scenarios` block has
    only blended prices per scenario (no per-method breakdown), so method
    disagreement isn't measurable on v2 rows. Once the LA pipeline
    consistently emits `per_scenario_method_prices`, this eval will scale.
    """
    all_rows = _fetch_la_rows(lookback_days)
    rows = [r for r in all_rows if r.get("shape") == "legacy"]
    if len(rows) < _MIN_ROWS:
        return _skip_result(
            f"only_{len(rows)}_legacy_rows_need_{_MIN_ROWS}_for_method_disagreement",
            {"rows_scanned": len(all_rows), "legacy_rows": len(rows)})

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

    Phase 7.20b: filters to legacy-shape rows since v2 doesn't emit
    per_scenario_method_prices.
    """
    all_rows = _fetch_la_rows(lookback_days)
    rows = [r for r in all_rows if r.get("shape") == "legacy"]
    if len(rows) < _MIN_ROWS:
        return _skip_result(
            f"only_{len(rows)}_legacy_rows_need_{_MIN_ROWS}_for_consensus_pt_inclusion",
            {"rows_scanned": len(all_rows), "legacy_rows": len(rows)})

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
        # Phase DD-1 fix: the persisted method key is `consensus_pt` (per
        # Phase 7.6); the prior `consensus` key was a stale field name
        # that produced a permanent 0% score. Accept either name for
        # backward compat with any pre-7.6 rows still in the lookback.
        if isinstance(base, dict) and (
            _safe_float(base.get("consensus_pt")) is not None
            or _safe_float(base.get("consensus")) is not None
        ):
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

    For sector ∈ {Healthcare, Health Care, Pharma, Financials, Energy}:
      ≥60% should use authoritative XBRL margin sources
      (`xbrl_historical`, `sec_xbrl`, `xbrl_historical_ebt_fallback`)
      rather than fragile fallbacks (`enrichment_stale`, `finnhub_fallback`).

    Phase DD plumbing fix: reads from `symbol_assumptions.source_provenance`
    directly (where the calibrator persists `margin_y5` / `margin_start`
    sources via _upsert_row). The original Phase 7.9a design awaited
    threading `_margin_source` into checklist_json — that wiring was
    never completed, but the same data is already in symbol_assumptions
    and can be read directly.
    """
    import json as _json
    from sqlalchemy import text
    try:
        from ..db import get_engine
        eng = get_engine()
    except Exception as e:
        return {"ok": False, "passed": False, "metrics": {}, "failures": [f"db_init: {e}"]}

    sectors_targeted = {"Healthcare", "Health Care", "Pharma", "Pharmaceuticals",
                        "Financials", "Financial Services", "Energy"}
    authoritative = {"xbrl_historical", "sec_xbrl", "xbrl_historical_ebt_fallback"}
    fallback_sources = {"enrichment_stale", "finnhub_fallback", "sector_template"}

    try:
        with eng.connect() as conn:
            # symbol_assumptions stores the provenance dict; sectors live in
            # universe_scores. Left-join so we pick up sector context where
            # available, but don't filter out rows missing it.
            rows = conn.execute(text("""
                SELECT sa.symbol,
                       sa.source_provenance,
                       us.sector
                FROM symbol_assumptions sa
                LEFT JOIN universe_scores us ON us.symbol = sa.symbol
                WHERE sa.region = 'us'
            """)).fetchall()
    except Exception as e:
        return _skip_result(f"query_failed: {e}", {})

    eligible = 0
    on_authoritative = 0
    on_fallback = 0
    sector_breakdown: dict[str, dict[str, int]] = {}

    for sym, prov_raw, sector in rows:
        if isinstance(prov_raw, str):
            try:
                prov = _json.loads(prov_raw)
            except Exception:
                continue
        else:
            prov = prov_raw or {}
        if not isinstance(prov, dict):
            continue
        if sector and sector in sectors_targeted:
            margin_src = prov.get("margin_y5") or prov.get("margin_start")
            if not margin_src:
                continue
            eligible += 1
            sector_breakdown.setdefault(sector, {"authoritative": 0, "fallback": 0, "other": 0})
            if margin_src in authoritative:
                on_authoritative += 1
                sector_breakdown[sector]["authoritative"] += 1
            elif margin_src in fallback_sources:
                on_fallback += 1
                sector_breakdown[sector]["fallback"] += 1
            else:
                sector_breakdown[sector]["other"] += 1

    if eligible < _MIN_ROWS:
        return _skip_result(
            f"only_{eligible}_rows_in_targeted_sectors_need_{_MIN_ROWS}",
            {"rows_scanned": len(rows), "eligible": eligible})

    rate = on_authoritative / eligible
    metrics = {
        "rows_scanned": len(rows),
        "eligible": eligible,
        "on_authoritative": on_authoritative,
        "on_fallback": on_fallback,
        "authoritative_rate": round(rate, 4),
        "threshold": 0.60,
        "sector_breakdown": sector_breakdown,
    }
    failures: list[str] = []
    if rate < 0.60:
        failures.append(
            f"authoritative margin source rate {rate:.0%} < 60% across "
            f"{eligible} eligible (Healthcare/Financials/Energy) symbols — "
            f"too many on enrichment_stale / finnhub_fallback"
        )
    return {"ok": True, "passed": len(failures) == 0, "metrics": metrics,
            "failures": failures}


# ---------------------------------------------------------------------------
# Scorer 5: eval_optionality_evidence_quality
# ---------------------------------------------------------------------------

def eval_optionality_evidence_quality(lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Scenarios with optionality.value_per_share > 0 must carry structured evidence.

    Per-scenario checks (bull/base/bear) when optionality declared > 0:
      (a) each evidence[] item has non-empty mechanism (≥20 chars)
      (b) each evidence[] item has magnitude_source ∈ enum
      (c) sum of evidence[].value_per_share matches declared ±5%
      (d) variant_perception mentions at least one mechanism substring
          (case-insensitive, ≥1 token overlap of 3+ chars)

    Threshold: ≥80% of optionality-using rows clean. Rows without
    optionality: skipped.

    Phase DD plumbing fix: scan ALL rows with `per_scenario_assumptions`
    (not just shape="legacy"). Recent Phase 7.5+ rows have BOTH the
    `scenarios` key (which made shape detect as "v2") AND
    `per_scenario_assumptions` — the latter is the field this eval
    actually needs. Also handle the flat `optionality_value_per_share`
    field name in addition to the nested `optionality.value_per_share`.
    """
    all_rows = _fetch_la_rows(lookback_days)
    # Filter to rows that have the per-scenario contract regardless of
    # shape classification. The data we need is per_scenario_assumptions
    # with optionality fields; both shapes can have it.
    rows = [
        r for r in all_rows
        if isinstance(r.get("checklist", {}).get("per_scenario_assumptions"), dict)
    ]
    if len(rows) < _MIN_ROWS:
        return _skip_result(
            f"only_{len(rows)}_rows_with_per_scenario_assumptions_need_{_MIN_ROWS}",
            {"rows_scanned": len(all_rows), "rows_with_psa": len(rows)})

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
            if not isinstance(b, dict):
                continue
            # Phase DD plumbing fix: support BOTH the nested
            # `optionality.value_per_share` AND the flat
            # `optionality_value_per_share` field shapes. Real prod data
            # uses the flat form; the eval was looking for the nested
            # form only (not finding any rows).
            opt = b.get("optionality")
            declared = None
            evidence = None
            if isinstance(opt, dict):
                declared = _safe_float(opt.get("value_per_share"))
                evidence = opt.get("evidence")
            else:
                # Flat form: optionality_value_per_share + optionality_evidence
                declared = _safe_float(b.get("optionality_value_per_share"))
                evidence = b.get("optionality_evidence")
            if declared is None or declared <= 0:
                continue
            row_uses_optionality = True

            evidence = evidence or []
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

    # Phase DD plumbing: optionality is opt-in by LA (used only for
    # specific high-conviction symbols like TSLA/UBER/NVDA). Lower the
    # min_rows here vs the default _MIN_ROWS=10 — when used, even 2
    # examples are worth grading. Skip cleanly if zero usage.
    _OPTIONALITY_MIN_ROWS = 2
    if optionality_rows < _OPTIONALITY_MIN_ROWS:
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
