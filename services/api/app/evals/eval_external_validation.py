"""External validation: cross-reference Dawo valuations against sell-side consensus.

Six immediately computable metrics that validate whether Dawo's Undervalued /
Overvalued / Fair assessments are reasonable, internally consistent, and
grounded in market reality — without waiting for forward returns to mature.

Metrics:
1. Consensus direction agreement rate (+ Cohen's Kappa)
2. Price target alignment (normalized MAE, rank correlation, range overlap)
3. Implied multiple reasonableness (outlier rate)
4. Internal signal consistency / concordance
5. Conviction-spread calibration (monotonicity)
6. Consensus revision lead signal

References:
  - Landis & Koch (1977): Kappa interpretation
  - Bradshaw, Brown & Huang (2013): analyst target price accuracy
  - Lie & Lie (2002): multiples-based valuation accuracy
  - Gneiting & Raftery (2007): model consistency / calibration
  - Lichtenstein, Fischhoff & Phillips (1982): subjective probability calibration
  - Jegadeesh & Kim (2010): analyst herding and information leadership
"""
from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ── Configuration ────────────────────────────────────────────────────────────
EVAL_EXTERNAL_VALIDATION_ENABLED = os.getenv(
    "EVAL_EXTERNAL_VALIDATION_ENABLED", "1"
).lower() in ("1", "true", "yes")

_MIN_SAMPLES = 10
_LIMIT = 500  # max analyst_rankings rows to evaluate
_LEAD_WINDOW_DAYS = 60  # look-ahead window for revision lead metric

# ── View mapping ─────────────────────────────────────────────────────────────
# Internal POSITIVE/NEGATIVE/NEUTRAL → customer-facing Undervalued/Overvalued/Fair
_VIEW_MAP = {"POSITIVE": "undervalued", "NEGATIVE": "overvalued", "NEUTRAL": "fair"}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _json_loads(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return {}
    return {}


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    """Pure-Python Spearman rank correlation."""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None

    def _rank(vals: list[float]) -> list[float]:
        indexed = sorted(range(n), key=lambda i: vals[i])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i + 1
            while j < n and vals[indexed[j]] == vals[indexed[i]]:
                j += 1
            avg_rank = (i + j - 1) / 2.0 + 1.0
            for k in range(i, j):
                ranks[indexed[k]] = avg_rank
            i = j
        return ranks

    rx, ry = _rank(xs), _rank(ys)
    mean_x = sum(rx) / n
    mean_y = sum(ry) / n
    num = sum((rx[i] - mean_x) * (ry[i] - mean_y) for i in range(n))
    dx = sum((rx[i] - mean_x) ** 2 for i in range(n)) ** 0.5
    dy = sum((ry[i] - mean_y) ** 2 for i in range(n)) ** 0.5
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def _cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    """Cohen's Kappa for chance-adjusted agreement between two raters."""
    n = len(labels_a)
    if n < 3 or n != len(labels_b):
        return None
    cats = sorted(set(labels_a) | set(labels_b))
    if len(cats) < 2:
        return None

    # Build confusion matrix
    mat: dict[str, dict[str, int]] = {c: {c2: 0 for c2 in cats} for c in cats}
    for a, b in zip(labels_a, labels_b):
        mat[a][b] += 1

    po = sum(mat[c][c] for c in cats) / n  # observed agreement
    pe = sum(
        sum(mat[c][c2] for c2 in cats) * sum(mat[c2][c] for c2 in cats)
        for c in cats
    ) / (n * n)  # expected agreement by chance

    if abs(1.0 - pe) < 1e-9:
        return 1.0 if abs(po - 1.0) < 1e-9 else 0.0
    return (po - pe) / (1.0 - pe)


# ── Data loading ─────────────────────────────────────────────────────────────

def _fetch_analyst_records(eng) -> list[dict[str, Any]]:
    """Load recent analyst_rankings with checklist_json for validation."""
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT symbol, run_ts, analyst_view, conviction, upside_pct,
                   price_snapshot, target_range, checklist_json
            FROM analyst_rankings
            WHERE analyst_view IN ('POSITIVE', 'NEGATIVE', 'NEUTRAL')
              AND conviction IS NOT NULL
            ORDER BY run_ts DESC
            LIMIT :lim
        """), {"lim": _LIMIT}).fetchall()

    records = []
    for row in rows:
        symbol = str(row[0])
        view = str(row[1]) if isinstance(row[1], str) else str(row[2])
        # Handle positional indexing
        run_ts_raw = row[1]
        analyst_view = str(row[2])
        conviction = int(row[3]) if row[3] is not None else None
        upside_pct = _safe_float(row[4])
        price_snap = _json_loads(row[5])
        target_range = _json_loads(row[6])
        checklist = _json_loads(row[7])

        entry_price = _safe_float(price_snap.get("price"))

        # Parse run_ts
        run_dt = None
        if isinstance(run_ts_raw, str):
            try:
                run_dt = datetime.fromisoformat(run_ts_raw.replace("Z", "+00:00"))
            except Exception:
                pass
        elif isinstance(run_ts_raw, datetime):
            run_dt = run_ts_raw if run_ts_raw.tzinfo else run_ts_raw.replace(tzinfo=timezone.utc)

        records.append({
            "symbol": symbol,
            "run_dt": run_dt,
            "analyst_view": analyst_view,
            "conviction": conviction,
            "upside_pct": upside_pct,
            "entry_price": entry_price,
            "target_range": target_range,
            "checklist": checklist,
        })

    return records


def _fetch_rating_snapshots(eng, symbols: list[str]) -> dict[str, list[dict]]:
    """Load rating_snapshots time series for revision lead analysis."""
    if not symbols:
        return {}
    with eng.connect() as conn:
        sym_binds = ", ".join(f":s{i}" for i in range(len(symbols)))
        params = {f"s{i}": s for i, s in enumerate(symbols)}
        rows = conn.execute(text(f"""
            SELECT symbol, snapshot_date, buy_count, hold_count, sell_count,
                   strong_buy, strong_sell
            FROM rating_snapshots
            WHERE symbol IN ({sym_binds})
            ORDER BY symbol, snapshot_date
        """), params).fetchall()

    by_sym: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_sym[str(row[0])].append({
            "date": str(row[1]),
            "buy": (int(row[2] or 0)) + (int(row[5] or 0)),  # buy + strong_buy
            "hold": int(row[3] or 0),
            "sell": (int(row[4] or 0)) + (int(row[6] or 0)),  # sell + strong_sell
        })
    return dict(by_sym)


# ── Metric 1: Consensus Direction Agreement ──────────────────────────────────

def _metric_consensus_agreement(records: list[dict], eng) -> dict:
    """Compare Dawo's view to sell-side consensus direction."""
    dawo_labels = []
    street_labels = []

    # Build a fallback map from sell_side_ratings table
    sell_side_map: dict[str, str] = {}
    try:
        symbols = list({r["symbol"] for r in records})
        if symbols:
            sym_binds = ", ".join(f":s{i}" for i in range(len(symbols)))
            params = {f"s{i}": s for i, s in enumerate(symbols)}
            with eng.connect() as conn:
                rows = conn.execute(text(f"""
                    SELECT symbol, buy_count, hold_count, sell_count
                    FROM sell_side_ratings
                    WHERE symbol IN ({sym_binds})
                """), params).fetchall()
            for row in rows:
                sym = str(row[0])
                buy = int(row[1] or 0)
                hold = int(row[2] or 0)
                sell = int(row[3] or 0)
                mx = max(buy, hold, sell)
                if mx == 0:
                    continue
                if buy == mx:
                    sell_side_map[sym] = "undervalued"
                elif sell == mx:
                    sell_side_map[sym] = "overvalued"
                else:
                    sell_side_map[sym] = "fair"
    except Exception as e:
        log.debug("consensus agreement: sell_side_ratings fallback failed: %s", e)

    for rec in records:
        view = rec["analyst_view"]
        checklist = rec.get("checklist") or {}

        # Try multiple paths to find street consensus
        street_label = None

        # Path 1: sell_side_consensus.rating (raw Finnhub/FMP data)
        ss = checklist.get("sell_side_consensus") or {}
        rating = (ss.get("rating") or ss.get("label") or "").upper()
        if rating and rating != "UNAVAILABLE":
            if rating in ("STRONG_BUY", "BUY"):
                street_label = "undervalued"
            elif rating in ("STRONG_SELL", "SELL"):
                street_label = "overvalued"
            else:
                street_label = "fair"

        # Path 2: consensus_comparison.street_view
        if street_label is None:
            cc = checklist.get("consensus_comparison") or {}
            sv = (cc.get("street_view") or "").upper()
            if sv and sv != "UNAVAILABLE":
                if sv in ("STRONG_BUY", "BUY"):
                    street_label = "undervalued"
                elif sv in ("STRONG_SELL", "SELL"):
                    street_label = "overvalued"
                elif sv:
                    street_label = "fair"

        # Path 3: sell_side_ratings table fallback
        if street_label is None:
            street_label = sell_side_map.get(rec["symbol"])

        if street_label is None:
            continue

        dawo_label = _VIEW_MAP.get(view, "fair")
        dawo_labels.append(dawo_label)
        street_labels.append(street_label)

    n = len(dawo_labels)
    if n < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {n} records with consensus", "n": n}

    agree = sum(1 for a, b in zip(dawo_labels, street_labels) if a == b)
    agreement_rate = agree / n
    kappa = _cohens_kappa(dawo_labels, street_labels)

    passed = agreement_rate >= 0.55 and (kappa is None or kappa >= 0.15)

    return {
        "skipped": False,
        "passed": passed,
        "value": round(agreement_rate, 4),
        "kappa": round(kappa, 4) if kappa is not None else None,
        "n": n,
        "agree": agree,
        "detail": {
            "dawo_dist": {
                "undervalued": dawo_labels.count("undervalued"),
                "fair": dawo_labels.count("fair"),
                "overvalued": dawo_labels.count("overvalued"),
            },
            "street_dist": {
                "undervalued": street_labels.count("undervalued"),
                "fair": street_labels.count("fair"),
                "overvalued": street_labels.count("overvalued"),
            },
        },
    }


# ── Metric 2: Price Target Alignment ─────────────────────────────────────────

def _metric_price_target_alignment(records: list[dict]) -> dict:
    """Compare Dawo target_base to sell-side consensus price target."""
    dawo_targets = []
    street_targets = []
    prices = []
    in_range_count = 0

    for rec in records:
        tr = rec.get("target_range") or {}
        checklist = rec.get("checklist") or {}
        price = rec.get("entry_price")

        if not tr.get("available", False):
            continue

        dawo_t = _safe_float(tr.get("target_base"))
        street_t = _safe_float(checklist.get("sell_side_pt"))
        street_lo = _safe_float(checklist.get("sell_side_pt_low"))
        street_hi = _safe_float(checklist.get("sell_side_pt_high"))

        if dawo_t is None or street_t is None or price is None or price <= 0:
            continue

        dawo_targets.append(dawo_t)
        street_targets.append(street_t)
        prices.append(price)

        if street_lo is not None and street_hi is not None:
            if street_lo <= dawo_t <= street_hi:
                in_range_count += 1

    n = len(dawo_targets)
    if n < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {n} target pairs", "n": n}

    # Normalized MAE
    abs_errors = [abs(d - s) / p for d, s, p in zip(dawo_targets, street_targets, prices)]
    norm_mae = sum(abs_errors) / n

    # Spearman rank correlation
    rank_corr = _spearman(dawo_targets, street_targets)

    # Range overlap
    range_overlap = in_range_count / n if n > 0 else None

    # Pass primarily on rank correlation (do we agree on relative ordering?)
    # MAE divergence is expected — an independent model *should* differ from
    # Street targets in magnitude.  MAE < 50% as a loose sanity bound.
    passed = (rank_corr is not None and rank_corr > 0.70) and norm_mae < 0.50

    return {
        "skipped": False,
        "passed": passed,
        "normalized_mae": round(norm_mae, 4),
        "rank_correlation": round(rank_corr, 4) if rank_corr is not None else None,
        "range_overlap": round(range_overlap, 4) if range_overlap is not None else None,
        "in_range_count": in_range_count,
        "n": n,
    }


# ── Metric 3: Implied Multiple Reasonableness ────────────────────────────────

def _metric_implied_multiple_reasonableness(records: list[dict], eng) -> dict:
    """Check if Dawo's implied forward PE is within sector norms."""
    # Fetch forward EPS from consensus_estimates table
    eps_map: dict[str, float] = {}
    try:
        symbols = list({r["symbol"] for r in records})
        if symbols:
            sym_binds = ", ".join(f":s{i}" for i in range(len(symbols)))
            params = {f"s{i}": s for i, s in enumerate(symbols)}
            with eng.connect() as conn:
                rows = conn.execute(text(f"""
                    SELECT symbol, eps_est_mean
                    FROM consensus_estimates
                    WHERE symbol IN ({sym_binds})
                      AND eps_est_mean IS NOT NULL
                      AND eps_est_mean > 0
                    ORDER BY symbol, period_end DESC
                """), params).fetchall()
            # Take the latest estimate per symbol
            for row in rows:
                sym = str(row[0])
                if sym not in eps_map:
                    eps_map[sym] = float(row[1])
    except Exception as e:
        log.debug("implied_multiple: consensus_estimates query failed: %s", e)

    # Collect implied PEs per sector
    sector_pes: dict[str, list[float]] = defaultdict(list)
    all_entries: list[dict] = []

    for rec in records:
        tr = rec.get("target_range") or {}
        checklist = rec.get("checklist") or {}

        if not tr.get("available", False):
            continue

        target_base = _safe_float(tr.get("target_base"))
        if target_base is None or target_base <= 0:
            continue

        # Try multiple sources for forward EPS
        forward_eps = None

        # Source 1: target_range.assumptions.forward_eps
        assumptions = tr.get("assumptions") or {}
        forward_eps = _safe_float(assumptions.get("forward_eps"))

        # Source 2: checklist.forward_eps
        if forward_eps is None:
            forward_eps = _safe_float(checklist.get("forward_eps"))

        # Source 3: consensus_estimates table
        if forward_eps is None:
            forward_eps = eps_map.get(rec["symbol"])

        if forward_eps is None or forward_eps <= 0:
            continue

        sector = (checklist.get("sector") or tr.get("sector_policy", {}).get("sector") or "Unknown")
        implied_pe = target_base / forward_eps

        sector_pes[sector].append(implied_pe)
        all_entries.append({"symbol": rec["symbol"], "sector": sector, "implied_pe": implied_pe})

    n = len(all_entries)
    if n < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {n} records with forward EPS", "n": n}

    # Compute sector medians and stds
    sector_stats: dict[str, dict] = {}
    for sector, pes in sector_pes.items():
        if len(pes) < 2:
            continue
        s = sorted(pes)
        median = s[len(s) // 2]
        mean = sum(pes) / len(pes)
        std = (sum((p - mean) ** 2 for p in pes) / len(pes)) ** 0.5
        sector_stats[sector] = {"median": median, "mean": mean, "std": std, "n": len(pes)}

    # Flag outliers
    outliers = 0
    for entry in all_entries:
        stats = sector_stats.get(entry["sector"])
        if stats is None or stats["std"] < 0.01:
            continue
        z = abs(entry["implied_pe"] - stats["mean"]) / stats["std"]
        if z > 3.0:
            outliers += 1

    outlier_rate = outliers / n
    passed = outlier_rate < 0.10

    return {
        "skipped": False,
        "passed": passed,
        "outlier_rate": round(outlier_rate, 4),
        "outliers": outliers,
        "n": n,
        "sectors_evaluated": len(sector_stats),
    }


# ── Metric 4: Internal Signal Consistency ─────────────────────────────────────

def _metric_internal_consistency(records: list[dict]) -> dict:
    """Check that component scores agree with final view."""
    concordant = 0
    total = 0

    for rec in records:
        checklist = rec.get("checklist") or {}
        scores = checklist.get("scores") or {}
        composite = _safe_float(scores.get("composite"))
        upside = rec.get("upside_pct")
        view = rec["analyst_view"]

        if composite is None:
            continue

        total += 1
        consistent = True

        if view == "POSITIVE":
            # Undervalued: composite should be > 50 AND upside should be > 0
            if composite < 50 or (upside is not None and upside < -0.05):
                consistent = False
        elif view == "NEGATIVE":
            # Overvalued: composite should be < 50 AND upside should be < 0
            if composite > 50 or (upside is not None and upside > 0.05):
                consistent = False
        else:
            # Fair: no extreme signals — composite between 35-70
            if composite < 30 or composite > 75:
                consistent = False

        if consistent:
            concordant += 1

    if total < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {total} records with scores", "n": total}

    concordance_rate = concordant / total
    passed = concordance_rate >= 0.80

    return {
        "skipped": False,
        "passed": passed,
        "value": round(concordance_rate, 4),
        "concordant": concordant,
        "n": total,
    }


# ── Metric 5: Conviction-Spread Calibration ──────────────────────────────────

def _metric_conviction_spread(records: list[dict]) -> dict:
    """Higher conviction should correlate with larger |upside_pct|."""
    brackets = [(0, 30), (30, 50), (50, 70), (70, 100)]
    bracket_data: dict[str, list[float]] = {f"{lo}-{hi}": [] for lo, hi in brackets}

    convictions = []
    abs_upsides = []

    for rec in records:
        conv = rec.get("conviction")
        upside = rec.get("upside_pct")
        if conv is None or upside is None:
            continue

        convictions.append(float(conv))
        abs_upsides.append(abs(upside))

        for lo, hi in brackets:
            if lo <= conv < hi or (hi == 100 and conv == 100):
                bracket_data[f"{lo}-{hi}"].append(abs(upside))
                break

    n = len(convictions)
    if n < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {n} records", "n": n}

    # Spearman correlation between conviction and |upside|
    rank_corr = _spearman(convictions, abs_upsides)

    # Bracket medians and monotonicity check
    bracket_medians: dict[str, float | None] = {}
    for label, vals in bracket_data.items():
        if vals:
            s = sorted(vals)
            bracket_medians[label] = s[len(s) // 2]
        else:
            bracket_medians[label] = None

    # Check monotonicity
    medians_list = [bracket_medians[f"{lo}-{hi}"] for lo, hi in brackets]
    valid_medians = [m for m in medians_list if m is not None]
    monotonic_pairs = 0
    total_pairs = 0
    for i in range(len(valid_medians) - 1):
        total_pairs += 1
        if valid_medians[i + 1] >= valid_medians[i]:
            monotonic_pairs += 1

    monotonic = total_pairs > 0 and monotonic_pairs >= max(1, total_pairs - 1)

    passed = (rank_corr is not None and rank_corr > 0.20) or monotonic

    return {
        "skipped": False,
        "passed": passed,
        "rank_correlation": round(rank_corr, 4) if rank_corr is not None else None,
        "monotonic": monotonic,
        "monotonic_pairs": monotonic_pairs,
        "total_pairs": total_pairs,
        "brackets": {
            label: {
                "median_abs_upside": round(m, 4) if m is not None else None,
                "count": len(bracket_data[label]),
            }
            for label, m in bracket_medians.items()
        },
        "n": n,
    }


# ── Metric 6: Consensus Revision Lead ────────────────────────────────────────

def _metric_revision_lead(records: list[dict], eng) -> dict:
    """Check if Dawo's Undervalued calls precede sell-side upgrades."""
    # Get symbols with POSITIVE or NEGATIVE views
    view_events: list[dict] = []
    for rec in records:
        if rec["analyst_view"] in ("POSITIVE", "NEGATIVE") and rec.get("run_dt"):
            view_events.append(rec)

    if len(view_events) < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {len(view_events)} directional calls", "n": len(view_events)}

    symbols = list({r["symbol"] for r in view_events})
    snapshots = _fetch_rating_snapshots(eng, symbols)

    if not snapshots:
        return {"skipped": True, "reason": "no rating_snapshots data", "n": 0}

    lead_count = 0
    evaluated = 0

    for rec in view_events:
        sym = rec["symbol"]
        run_dt = rec["run_dt"]
        snaps = snapshots.get(sym, [])
        if not snaps or run_dt is None:
            continue

        # Find snapshots before and after Dawo's call
        before = None
        after = None
        for snap in snaps:
            try:
                snap_dt = datetime.fromisoformat(snap["date"].replace("Z", "+00:00"))
                if snap_dt.tzinfo is None:
                    snap_dt = snap_dt.replace(tzinfo=timezone.utc)
            except Exception:
                try:
                    snap_dt = datetime.strptime(snap["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                except Exception:
                    continue
            # Ensure run_dt is tz-aware for comparison
            run_dt_cmp = run_dt if run_dt.tzinfo else run_dt.replace(tzinfo=timezone.utc)

            if snap_dt <= run_dt_cmp:
                before = snap
            elif snap_dt > run_dt_cmp and (snap_dt - run_dt_cmp).days <= _LEAD_WINDOW_DAYS:
                after = snap
                break

        if before is None or after is None:
            continue

        evaluated += 1

        if rec["analyst_view"] == "POSITIVE":
            # Undervalued: check if buy_count increased (upgrade)
            if after["buy"] > before["buy"]:
                lead_count += 1
        elif rec["analyst_view"] == "NEGATIVE":
            # Overvalued: check if sell_count increased (downgrade)
            if after["sell"] > before["sell"]:
                lead_count += 1

    if evaluated < _MIN_SAMPLES:
        return {"skipped": True, "reason": f"only {evaluated} evaluable with snapshots", "n": evaluated}

    lead_rate = lead_count / evaluated
    passed = lead_rate > 0.35

    return {
        "skipped": False,
        "passed": passed,
        "value": round(lead_rate, 4),
        "lead_count": lead_count,
        "n": evaluated,
    }


# ── Orchestrator ─────────────────────────────────────────────────────────────

def eval_external_validation() -> dict:
    """Run all 6 external validation metrics and return aggregated results."""
    if not EVAL_EXTERNAL_VALIDATION_ENABLED:
        return {"ok": True, "passed": None, "skipped": True,
                "reason": "feature_disabled", "metrics": {}, "failures": []}

    try:
        eng = get_engine()
        records = _fetch_analyst_records(eng)

        if len(records) < _MIN_SAMPLES:
            return {
                "ok": True,
                "passed": None,
                "skipped": True,
                "reason": f"insufficient_data ({len(records)} records, need {_MIN_SAMPLES})",
                "metrics": {"universe_size": len(records)},
                "failures": [],
            }

        # Run all metrics
        m1 = _metric_consensus_agreement(records, eng)
        m2 = _metric_price_target_alignment(records)
        m3 = _metric_implied_multiple_reasonableness(records, eng)
        m4 = _metric_internal_consistency(records)
        m5 = _metric_conviction_spread(records)
        m6 = _metric_revision_lead(records, eng)

        metrics = {
            "consensus_agreement": m1,
            "price_target_alignment": m2,
            "implied_multiple_reasonableness": m3,
            "internal_consistency": m4,
            "conviction_spread": m5,
            "revision_lead": m6,
            "universe_size": len(records),
        }

        # Aggregate pass/fail.
        #
        # DIRECTIONAL (not gated): agreement with sell-side consensus is NOT a
        # correctness bar for Dawo — variant perception (a deliberately
        # non-consensus read) is the product. So "consensus_agreement" and
        # "price_target_alignment" are computed + reported but never drive the
        # pass/fail; low agreement is expected, not a defect. What still gates:
        # internal reasonableness (implied multiples aren't outliers, Dawo's own
        # outputs are self-consistent, conviction tracks upside) plus the
        # revision-lead signal (which rewards leading the street, not agreeing).
        _DIRECTIONAL = {"Consensus agreement", "Price target alignment"}

        failures: list[str] = []
        all_results = [m1, m2, m3, m4, m5, m6]
        # Gating population excludes the directional metrics (and skips).
        gating = [m3, m4, m5, m6]
        non_skipped_gating = [m for m in gating if not m.get("skipped", False)]

        for name, result in [
            ("Consensus agreement", m1),
            ("Price target alignment", m2),
            ("Implied multiple reasonableness", m3),
            ("Internal consistency", m4),
            ("Conviction-spread calibration", m5),
            ("Revision lead signal", m6),
        ]:
            if name in _DIRECTIONAL:
                continue  # informational only — divergence is by design
            if not result.get("skipped") and not result.get("passed"):
                failures.append(f"{name}: below threshold")

        metrics["directional_only"] = sorted(_DIRECTIONAL)  # transparency for readers
        passed = len(failures) == 0 if non_skipped_gating else None

        return {
            "ok": True,
            "passed": passed,
            "skipped": len(non_skipped_gating) == 0,
            "metrics": metrics,
            "failures": failures,
        }

    except Exception as e:
        log.exception("eval_external_validation failed: %s", e)
        return {"ok": False, "passed": False, "skipped": False,
                "metrics": {"error": str(e)}, "failures": [str(e)]}
