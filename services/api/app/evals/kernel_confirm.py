# app/evals/kernel_confirm.py
"""ZERO-NEW-LLM-CALL kernel confirmation bridge (HARNESS-ONLY).

rank_ic_iterate.py's `collect`/`score`/`compare` already spent real LLM $ to run
a cheap KERNEL-FREE PROXY rank-IC sweep (sum of notch deltas vs realized) across
contract variants, caching one analyst-seat output per (symbol, region, anchor,
contract_hash) in `xe_iter_analyst`. Before trusting the proxy result, we want to
confirm it holds through the REAL aggregator + calibration + de-bias stack + MC
kernel (`pit_backtest.run_engine_pit`) — WITHOUT re-paying for LLM calls.

This module does that: for each cached (symbol, anchor) cell under a given
contract_hash, it reads the cached analyst seat, splices it into the FREE
deterministic seat list (`forecast_seats.run_seats_for_symbol(run_llm=False)` —
verified to make ZERO LLM/network calls, see module docstring in
forecast_seats.run_seats_for_symbol: the entire `if run_llm:` block, which is
the ONLY place an LLM or leak-check call is issued, is skipped when
run_llm=False), and feeds the composed seat list into `run_engine_pit` via the
new `seats_override` kwarg. That runs the REAL kernel-priced pipeline with zero
new LLM spend.

It also runs the free deterministic-only "spine" arm for the same cell
(`run_engine_pit(..., run_llm=False)`, no override needed) as the paired
baseline, mirroring rank_ic_probe.py's spine arm, and computes the SAME paired
cross-sectional rank-IC (reusing rank_ic_probe._spearman + its per-anchor/
pooled/sign-test aggregation logic).

CLI:
  python -m app.evals.kernel_confirm --contract-hash <hash-or-prefix> \
      --horizons 180,365 --include-notch [--json]

Never raises; per-cell try/except with skip-and-record. Genuinely free (no LLM
calls at all), so no --yes gate is needed — the CLI just prints a confirmation
note before running.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

REALIZED_KEY = "realized_365d_return"
ARMS = ("spine", "analyst")
# 3-arm universe when a notch-layer row is cached for the requested cell.
ARMS_WITH_NOTCH = ("spine", "notch", "analyst")
# The realized-return field name per horizon, as returned by run_engine_pit.
_REALIZED_KEY_BY_HORIZON = {180: "realized_180d_return", 365: "realized_365d_return"}
HORIZONS = (180, 365)


# ---------------------------------------------------------------------------
# Cell discovery
# ---------------------------------------------------------------------------

def _distinct_cells(conn, full_hash: str, region: str) -> list[tuple[str, str]]:
    """(symbol, anchor) pairs present in xe_iter_analyst for this exact hash."""
    rows = conn.execute(text("""
        SELECT DISTINCT symbol, anchor FROM xe_iter_analyst
         WHERE region = :r AND contract_hash = :h
         ORDER BY symbol, anchor
    """), {"r": region, "h": full_hash}).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def _cached_seat_output(conn, sym: str, region: str, anchor: str,
                        full_hash: str) -> dict | None:
    row = conn.execute(text("""
        SELECT seat_output_json FROM xe_iter_analyst
         WHERE symbol=:s AND region=:r AND anchor=:a AND contract_hash=:h
    """), {"s": sym, "r": region, "a": anchor, "h": full_hash}).fetchone()
    if not row:
        return None
    v = row._mapping["seat_output_json"]
    if v is None:
        return None
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Seat composition — free deterministic list + cached LLM seat spliced in
# ---------------------------------------------------------------------------

def _is_notch_layer_hash(chash: str) -> bool:
    """True only for the fixed production persona-notch layer hash."""
    from . import rank_ic_iterate as iterate
    return (str(chash).startswith("notch_layer_v1_")
            or str(chash) == iterate.NOTCH_LAYER_CONTRACT_HASH)


def _is_multi_seat_row(cached_payload: dict) -> bool:
    """True when a cached row stores a whole seat-result blob, not one seat."""
    return (isinstance(cached_payload, dict)
            and isinstance(cached_payload.get("seats"), list)
            and "seat_id" not in cached_payload)


def _is_notch_layer_row(chash: str, cached_payload: dict) -> bool:
    """Backward-compatible test for the production notch-layer row."""
    return _is_notch_layer_hash(chash) or _is_multi_seat_row(cached_payload)


def _compose_seats_override(det_res: dict, cached_seat: dict) -> dict:
    """Build the seats_override dict run_engine_pit expects: the FREE
    deterministic seats from forecast_seats.run_seats_for_symbol(run_llm=False)
    with the cached analyst seat appended (there is no abstained-LLM
    placeholder to replace — run_llm=False emits none; the LLM layer is simply
    absent from that call), matching run_seats_for_symbol's return shape."""
    det_seats = list(det_res.get("seats") or [])
    seat = copy.deepcopy(cached_seat)
    seats = det_seats + [seat]
    n_abstained = sum(1 for s in seats if s.get("abstained"))
    return {
        "ok": True,
        "symbol": det_res.get("symbol"),
        "region": det_res.get("region"),
        "run_ts": det_res.get("run_ts"),
        "pack_content_hash": det_res.get("pack_content_hash"),
        "leak_check": det_res.get("leak_check"),
        "seats": seats,
        "n_seats": len(seats),
        "n_abstained": n_abstained,
    }


def _compose_seats_override_multi_seat(det_res: dict,
                                       cached_seats_result: dict) -> dict:
    """Multi-seat variant: splice cached LLM seats onto free deterministic seats.

    collect_notch_layer and collect_analyst_pod store whole seat-result payloads,
    which may already include deterministic seats. kernel_confirm always prepends
    a fresh PIT-clean deterministic list, so filter cached payloads to LLM seats
    only; otherwise the arm double-counts the deterministic spine.
    """
    det_seats = list(det_res.get("seats") or [])
    cached_seats = [copy.deepcopy(s) for s in
                    (cached_seats_result.get("seats") or [])
                    if isinstance(s, dict) and s.get("seat_kind") == "llm"]
    seats = det_seats + cached_seats
    n_abstained = sum(1 for s in seats if s.get("abstained"))
    return {
        "ok": True,
        "symbol": det_res.get("symbol"),
        "region": det_res.get("region"),
        "run_ts": det_res.get("run_ts"),
        "pack_content_hash": det_res.get("pack_content_hash"),
        "leak_check": det_res.get("leak_check"),
        "seats": seats,
        "n_seats": len(seats),
        "n_abstained": n_abstained,
    }


def _compose_seats_override_notch_layer(det_res: dict,
                                        cached_seats_result: dict) -> dict:
    """Backward-compatible alias for the production notch-layer composer."""
    return _compose_seats_override_multi_seat(det_res, cached_seats_result)


# ---------------------------------------------------------------------------
# Per-cell confirm
# ---------------------------------------------------------------------------

def _confirm_cell(conn, sym: str, anchor: str, region: str, full_hash: str,
                  run_engine_pit_fn, *, horizons: tuple = (365,),
                  include_notch: bool = False) -> dict:
    """Returns {"status": "confirmed"|"skipped_no_cache"|"skipped_abstained"
    |"skipped_error", "by_horizon": {h: {"analyst":..,"spine":..,"notch":..}},
    "reason": str|None}.

    `include_notch=True` additionally reads the notch-layer cache
    (NOTCH_LAYER_CONTRACT_HASH) for this SAME (sym, anchor, region) — a free
    replay reusing whatever the caller already collected via
    collect_notch_layer — and prices a THIRD arm from it. Missing/abstained
    notch-layer rows degrade gracefully (that arm's result is None for this
    cell; spine/analyst still confirm normally).

    Each horizon reprices the SAME cached seats via run_engine_pit's
    `horizon_days_override` — zero new LLM calls, only the deterministic
    kernel re-runs per horizon."""
    from ..engines.expectations import forecast_seats
    from . import rank_ic_iterate as iterate

    try:
        cached_seat = _cached_seat_output(conn, sym, region, anchor, full_hash)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"cache_read_failed:{e}"}
    if cached_seat is None:
        return {"status": "skipped_no_cache", "reason": "no_cached_seat"}

    is_notch_hash = _is_notch_layer_hash(full_hash)
    is_multi_seat = _is_multi_seat_row(cached_seat)
    if not is_multi_seat and cached_seat.get("abstained"):
        return {"status": "skipped_abstained", "reason": "analyst_seat_abstained"}

    try:
        det_res = forecast_seats.run_seats_for_symbol(
            sym, region, conn=conn, as_of=anchor, run_llm=False)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"det_seats_failed:{e}"}
    if not det_res.get("ok"):
        return {"status": "skipped_error",
                "reason": f"det_seats_not_ok:{det_res.get('reason')}"}

    # Build the analyst-arm seats_override once (horizon-independent — the
    # composed seat list doesn't change across horizons, only the kernel's
    # pricing does).
    try:
        if is_multi_seat:
            analyst_override = _compose_seats_override_multi_seat(
                det_res, cached_seat)
        else:
            analyst_override = _compose_seats_override(det_res, cached_seat)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"compose_failed:{e}"}

    # Optional separate notch-layer arm (only meaningful when this cell's
    # OWN contract_hash is the analyst contract, not the notch layer itself —
    # avoids double-counting when confirming the notch-layer hash directly).
    notch_override = None
    if include_notch and not is_notch_hash:
        try:
            notch_payload = _cached_seat_output(
                conn, sym, region, anchor, iterate.NOTCH_LAYER_CONTRACT_HASH)
        except Exception:
            notch_payload = None
        if notch_payload is not None:
            try:
                notch_override = _compose_seats_override_notch_layer(
                    det_res, notch_payload)
            except Exception:
                notch_override = None

    by_horizon: dict[int, dict] = {}
    for h in horizons:
        try:
            analyst_res = run_engine_pit_fn(
                sym, anchor, region, conn=conn, run_llm=True,
                seat_impl="notch", seats_override=analyst_override,
                persist=False, horizon_days_override=h)
        except Exception as e:
            return {"status": "skipped_error",
                    "reason": f"confirm_run_failed@{h}:{e}"}
        try:
            spine_res = run_engine_pit_fn(
                sym, anchor, region, conn=conn, run_llm=False,
                seat_impl="notch", persist=False, horizon_days_override=h)
        except Exception as e:
            return {"status": "skipped_error",
                    "reason": f"spine_run_failed@{h}:{e}"}
        notch_res = None
        if notch_override is not None:
            try:
                notch_res = run_engine_pit_fn(
                    sym, anchor, region, conn=conn, run_llm=True,
                    seat_impl="notch", seats_override=notch_override,
                    persist=False, horizon_days_override=h)
            except Exception as e:
                log.debug("notch arm confirm failed for %s@%s h=%s: %s",
                         sym, anchor, h, e)
                notch_res = None
        by_horizon[h] = {"analyst": analyst_res, "spine": spine_res,
                         "notch": notch_res}

    return {"status": "confirmed", "by_horizon": by_horizon, "reason": None}


# ---------------------------------------------------------------------------
# Rank-IC aggregation — reuse rank_ic_probe's math exactly
# ---------------------------------------------------------------------------

def _extract_row(res: dict, horizon: int = 365) -> dict:
    key = _REALIZED_KEY_BY_HORIZON.get(horizon, REALIZED_KEY)
    implied = res.get("upside_pct") if res else None
    realized = res.get(key) if res else None
    if res and res.get("abstained"):
        implied = None
    return {"implied": implied, "realized": realized}


def _extract_score_row(res: dict, horizon: int = 365) -> dict:
    """Proper-scoring inputs/metrics for one arm result.

    `run_engine_pit` emits absolute price quantiles and realized returns. The
    scoring helpers expect absolute realized price, so convert via
    spot_at_anchor * (1 + realized_return). None-safe: missing/abstained rows
    simply do not contribute to metric means.
    """
    from .backtest_scoring import (
        avg_pinball, coverage_hit, crps_numeric, interval_score,
        signed_error_pct,
    )

    key = _REALIZED_KEY_BY_HORIZON.get(horizon, REALIZED_KEY)
    if not res or res.get("abstained"):
        return {
            "crps": None, "pinball": None, "coverage": None,
            "interval_score": None, "bias_pp": None,
        }
    q = res.get("fair_value") or {}
    spot = res.get("spot_at_anchor")
    realized_ret = res.get(key)
    realized_price = None
    try:
        if spot is not None and realized_ret is not None:
            realized_price = float(spot) * (1.0 + float(realized_ret))
    except (TypeError, ValueError):
        realized_price = None
    bias = signed_error_pct(q.get("p50"), spot, realized_ret)
    return {
        "crps": crps_numeric(q, realized_price),
        "pinball": avg_pinball(q, realized_price),
        "coverage": coverage_hit(q.get("p10"), q.get("p90"), realized_price),
        "interval_score": interval_score(q.get("p10"), q.get("p90"),
                                         realized_price),
        "bias_pp": (bias * 100.0 if bias is not None else None),
    }


def _confirm_anchor_rank_ic(arm_rows: dict[str, dict[str, dict]],
                            arms: tuple = ARMS) -> dict:
    """Same shape/semantics as rank_ic_probe._anchor_rank_ic, but scoped to
    THIS module's arm universe (2-arm spine/analyst, or 3-arm with notch)
    instead of the probe's module-global 3-arm ARMS — reusing _spearman for
    the actual math. delta keys are always relative to spine (and, when notch
    is present, analyst_minus_notch too)."""
    from .rank_ic_probe import _spearman

    sets = []
    for arm in arms:
        rows = arm_rows.get(arm, {})
        usable = {sym for sym, r in rows.items()
                  if r.get("implied") is not None and r.get("realized") is not None}
        sets.append(usable)
    universe = sorted(set.intersection(*sets)) if sets else []
    out: dict[str, Any] = {
        "universe": universe, "n": len(universe), "ic": {},
        "incremental_ic": {},
    }
    if len(universe) < 2:
        out["ic"] = {arm: None for arm in arms}
        out["incremental_ic"] = {"analyst_minus_spine": None}
        out["delta"] = {"analyst_minus_spine": None}
        if "notch" in arms:
            out["incremental_ic"]["notch_minus_spine"] = None
            out["incremental_ic"]["analyst_minus_notch"] = None
            out["delta"]["notch_minus_spine"] = None
            out["delta"]["analyst_minus_notch"] = None
        return out
    for arm in arms:
        rows = arm_rows.get(arm, {})
        implied = [rows[s]["implied"] for s in universe]
        realized = [rows[s]["realized"] for s in universe]
        out["ic"][arm] = _spearman(implied, realized)
    ic = out["ic"]

    def _incremental_ic(a: str, b: str) -> float | None:
        rows_a = arm_rows.get(a, {})
        rows_b = arm_rows.get(b, {})
        usable = sorted({
            s for s in universe
            if rows_a.get(s, {}).get("implied") is not None
            and rows_b.get(s, {}).get("implied") is not None
            and rows_a.get(s, {}).get("realized") is not None
        })
        if len(usable) < 2:
            return None
        implied_delta = [
            rows_a[s]["implied"] - rows_b[s]["implied"] for s in usable]
        realized = [rows_a[s]["realized"] for s in usable]
        return _spearman(implied_delta, realized)

    out["incremental_ic"] = {
        "analyst_minus_spine": _incremental_ic("analyst", "spine"),
    }
    if "notch" in arms:
        out["incremental_ic"]["notch_minus_spine"] = _incremental_ic(
            "notch", "spine")
        out["incremental_ic"]["analyst_minus_notch"] = _incremental_ic(
            "analyst", "notch")

    def _d(a, b):
        va, vb = ic.get(a), ic.get(b)
        return (va - vb) if (va is not None and vb is not None) else None

    out["delta"] = {"analyst_minus_spine": _d("analyst", "spine")}
    if "notch" in arms:
        out["delta"]["notch_minus_spine"] = _d("notch", "spine")
        out["delta"]["analyst_minus_notch"] = _d("analyst", "notch")
    return out


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float, bool))]
    return sum(xs) / len(xs) if xs else None


def _ratio_delta(a: float | None, b: float | None) -> float | None:
    """Relative delta (a-b)/b for lower-is-better metrics like CRPS."""
    if a is None or b is None:
        return None
    try:
        den = float(b)
        if den == 0:
            return None
        return (float(a) - den) / den
    except (TypeError, ValueError):
        return None


def _confirm_anchor_scores(score_rows: dict[str, dict[str, dict]],
                           arms: tuple = ARMS) -> dict:
    """Paired proper-scoring metrics on the common usable universe.

    The CRPS co-gate is paired: only symbols with non-null CRPS for every arm
    in `arms` contribute, matching rank-IC's common-universe discipline.
    """
    sets = []
    for arm in arms:
        rows = score_rows.get(arm, {})
        usable = {sym for sym, r in rows.items() if r.get("crps") is not None}
        sets.append(usable)
    universe = sorted(set.intersection(*sets)) if sets else []
    out: dict[str, Any] = {"universe": universe, "n": len(universe),
                           "metrics": {}, "delta": {}}
    if not universe:
        out["metrics"] = {arm: {
            "crps_mean": None, "pinball_mean": None, "coverage": None,
            "interval_score_mean": None, "bias_pp_mean": None,
        } for arm in arms}
        out["delta"] = {
            "analyst_minus_spine_crps_pct": None,
            "analyst_minus_spine_crps": None,
        }
        if "notch" in arms:
            out["delta"]["notch_minus_spine_crps_pct"] = None
            out["delta"]["analyst_minus_notch_crps_pct"] = None
            out["delta"]["notch_minus_spine_crps"] = None
            out["delta"]["analyst_minus_notch_crps"] = None
        return out

    for arm in arms:
        rows = score_rows.get(arm, {})
        out["metrics"][arm] = {
            "crps_mean": _mean([rows[s].get("crps") for s in universe]),
            "pinball_mean": _mean([rows[s].get("pinball") for s in universe]),
            "coverage": _mean([rows[s].get("coverage") for s in universe]),
            "interval_score_mean": _mean(
                [rows[s].get("interval_score") for s in universe]),
            "bias_pp_mean": _mean([rows[s].get("bias_pp") for s in universe]),
        }
    m = out["metrics"]

    def _abs(a: str, b: str) -> float | None:
        va = m.get(a, {}).get("crps_mean")
        vb = m.get(b, {}).get("crps_mean")
        if va is None or vb is None:
            return None
        return va - vb

    out["delta"] = {
        "analyst_minus_spine_crps": _abs("analyst", "spine"),
        "analyst_minus_spine_crps_pct": _ratio_delta(
            m.get("analyst", {}).get("crps_mean"),
            m.get("spine", {}).get("crps_mean")),
    }
    if "notch" in arms:
        out["delta"]["notch_minus_spine_crps"] = _abs("notch", "spine")
        out["delta"]["analyst_minus_notch_crps"] = _abs("analyst", "notch")
        out["delta"]["notch_minus_spine_crps_pct"] = _ratio_delta(
            m.get("notch", {}).get("crps_mean"),
            m.get("spine", {}).get("crps_mean"))
        out["delta"]["analyst_minus_notch_crps_pct"] = _ratio_delta(
            m.get("analyst", {}).get("crps_mean"),
            m.get("notch", {}).get("crps_mean"))
    return out


def run_kernel_confirm(contract_hash: str, symbols: list[str] | None = None,
                       anchors: list[str] | None = None, region: str = "us",
                       conn=None, *, horizons: tuple = (365,),
                       include_notch: bool = False) -> dict:
    """Confirm a rank_ic_iterate contract's cached analyst seats through the
    REAL aggregator + calibration + de-bias + kernel, with ZERO new LLM calls.
    Never raises.

    horizons: which horizons to price (each an independent, free deterministic
    kernel re-run of the SAME cached seats via horizon_days_override — no new
    LLM calls per horizon). Default (365,) is backward compatible with every
    existing caller/test — the top-level per_anchor/pooled_rank_ic/
    pooled_delta_rank_ic/sign_test keys always mirror horizon 365 (or the sole
    horizon requested) exactly as before. `by_horizon` additionally reports
    EVERY requested horizon's full per-anchor/pooled/sign-test breakdown.

    include_notch: also confirm a THIRD "notch" arm from whatever
    NOTCH_LAYER_CONTRACT_HASH cells are cached for the same (symbol, anchor,
    region) — a free replay reusing an earlier collect_notch_layer() run. Cells
    with no cached notch-layer row simply have notch=None (that arm's IC still
    computes over whatever universe HAS all 3 arms usable)."""
    from . import rank_ic_iterate as iterate
    from .rank_ic_probe import _sign_test
    from .pit_backtest import run_engine_pit

    horizons = tuple(int(h) for h in (horizons or (365,)))
    arms = ARMS_WITH_NOTCH if include_notch else ARMS

    out: dict[str, Any] = {
        "ok": True, "version": "kernel_confirm:v1", "contract_hash": None,
        "arms": list(arms), "horizons": list(horizons), "n_llm_calls_made": 0,
        "cells_confirmed": 0, "cells_skipped_no_cache": 0,
        "cells_skipped_abstained": 0, "cells_skipped_error": 0,
        "per_anchor": [], "pooled_rank_ic": {}, "pooled_delta_rank_ic": {},
        "pooled_incremental_rank_ic": {}, "sign_test": {},
        "skip_details": [], "by_horizon": {},
    }

    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()

    try:
        iterate.ensure_cache_tables(conn)
        hash_token = iterate._as_hash(contract_hash)
        full_hash = iterate._resolve_hash(conn, hash_token, region)
        if full_hash is None:
            return {**out, "ok": False,
                    "reason": f"no_or_ambiguous_hash:{contract_hash}"}
        out["contract_hash"] = full_hash

        if symbols is not None and anchors is not None:
            # explicit cross product — includes cells that may be missing from
            # the cache entirely (so they are counted as skipped_no_cache
            # rather than silently absent).
            syms = [s.strip().upper() for s in symbols if s and s.strip()]
            ancs = [a.strip() for a in anchors if a and a.strip()]
            cells = [(s, a) for a in ancs for s in syms]
        elif symbols is not None or anchors is not None:
            all_cells = _distinct_cells(conn, full_hash, region)
            sym_set = ({s.strip().upper() for s in symbols}
                       if symbols is not None else None)
            anc_set = ({a.strip() for a in anchors}
                      if anchors is not None else None)
            cells = [(s, a) for (s, a) in all_cells
                    if (sym_set is None or s in sym_set)
                    and (anc_set is None or a in anc_set)]
        else:
            cells = _distinct_cells(conn, full_hash, region)

        # group by anchor for per-anchor rank-IC
        cells_by_anchor: dict[str, list[str]] = {}
        for sym, anchor in cells:
            cells_by_anchor.setdefault(anchor, []).append(sym)

        # per_horizon_anchor[h] -> list of per-anchor rank-IC dicts
        per_horizon_anchor: dict[int, list[dict]] = {h: [] for h in horizons}
        per_horizon_score_anchor: dict[int, list[dict]] = {
            h: [] for h in horizons}

        for anchor, syms in cells_by_anchor.items():
            arm_rows_by_h: dict[int, dict[str, dict[str, dict]]] = {
                h: {a: {} for a in arms} for h in horizons}
            score_rows_by_h: dict[int, dict[str, dict[str, dict]]] = {
                h: {a: {} for a in arms} for h in horizons}
            for sym in syms:
                cell = _confirm_cell(conn, sym, anchor, region, full_hash,
                                     run_engine_pit, horizons=horizons,
                                     include_notch=include_notch)
                status = cell["status"]
                if status == "confirmed":
                    out["cells_confirmed"] += 1
                    for h in horizons:
                        hres = cell["by_horizon"][h]
                        arm_rows_by_h[h]["analyst"][sym] = _extract_row(
                            hres["analyst"], horizon=h)
                        arm_rows_by_h[h]["spine"][sym] = _extract_row(
                            hres["spine"], horizon=h)
                        score_rows_by_h[h]["analyst"][sym] = _extract_score_row(
                            hres["analyst"], horizon=h)
                        score_rows_by_h[h]["spine"][sym] = _extract_score_row(
                            hres["spine"], horizon=h)
                        if include_notch and hres.get("notch") is not None:
                            arm_rows_by_h[h]["notch"][sym] = _extract_row(
                                hres["notch"], horizon=h)
                            score_rows_by_h[h]["notch"][sym] = \
                                _extract_score_row(hres["notch"], horizon=h)
                elif status == "skipped_no_cache":
                    out["cells_skipped_no_cache"] += 1
                    out["skip_details"].append(
                        {"symbol": sym, "anchor": anchor, "status": status,
                         "reason": cell.get("reason")})
                elif status == "skipped_abstained":
                    out["cells_skipped_abstained"] += 1
                    out["skip_details"].append(
                        {"symbol": sym, "anchor": anchor, "status": status,
                         "reason": cell.get("reason")})
                else:
                    out["cells_skipped_error"] += 1
                    out["skip_details"].append(
                        {"symbol": sym, "anchor": anchor, "status": status,
                         "reason": cell.get("reason")})
            for h in horizons:
                anchor_res = _confirm_anchor_rank_ic(arm_rows_by_h[h], arms=arms)
                anchor_res["anchor"] = anchor
                per_horizon_anchor[h].append(anchor_res)
                score_res = _confirm_anchor_scores(score_rows_by_h[h], arms=arms)
                score_res["anchor"] = anchor
                per_horizon_score_anchor[h].append(score_res)

        by_horizon_out: dict[str, dict] = {}
        for h in horizons:
            per_anchor = per_horizon_anchor[h]
            pooled_rank_ic = {arm: _mean([a["ic"].get(arm) for a in per_anchor])
                              for arm in arms}
            pooled_incremental_rank_ic = {
                "analyst_minus_spine": _mean([
                    a.get("incremental_ic", {}).get("analyst_minus_spine")
                    for a in per_anchor
                ]),
            }
            pooled_delta = {
                "analyst_minus_spine": _mean(
                    [a["delta"].get("analyst_minus_spine") for a in per_anchor]),
            }
            sign_test = {
                "analyst_minus_spine": _sign_test(
                    [a["delta"].get("analyst_minus_spine") for a in per_anchor]),
            }
            if include_notch:
                pooled_incremental_rank_ic["notch_minus_spine"] = _mean([
                    a.get("incremental_ic", {}).get("notch_minus_spine")
                    for a in per_anchor
                ])
                pooled_incremental_rank_ic["analyst_minus_notch"] = _mean([
                    a.get("incremental_ic", {}).get("analyst_minus_notch")
                    for a in per_anchor
                ])
                pooled_delta["notch_minus_spine"] = _mean(
                    [a["delta"].get("notch_minus_spine") for a in per_anchor])
                pooled_delta["analyst_minus_notch"] = _mean(
                    [a["delta"].get("analyst_minus_notch") for a in per_anchor])
                sign_test["notch_minus_spine"] = _sign_test(
                    [a["delta"].get("notch_minus_spine") for a in per_anchor])
                sign_test["analyst_minus_notch"] = _sign_test(
                    [a["delta"].get("analyst_minus_notch") for a in per_anchor])
            per_anchor_scores = per_horizon_score_anchor[h]

            def _score_mean(arm: str, key: str) -> float | None:
                return _mean([
                    a.get("metrics", {}).get(arm, {}).get(key)
                    for a in per_anchor_scores
                ])

            pooled_scores = {
                arm: {
                    "crps_mean": _score_mean(arm, "crps_mean"),
                    "pinball_mean": _score_mean(arm, "pinball_mean"),
                    "coverage": _score_mean(arm, "coverage"),
                    "interval_score_mean": _score_mean(
                        arm, "interval_score_mean"),
                    "bias_pp_mean": _score_mean(arm, "bias_pp_mean"),
                } for arm in arms
            }
            pooled_score_delta = {
                "analyst_minus_spine_crps":
                    (pooled_scores["analyst"]["crps_mean"]
                     - pooled_scores["spine"]["crps_mean"])
                    if (pooled_scores["analyst"]["crps_mean"] is not None
                        and pooled_scores["spine"]["crps_mean"] is not None)
                    else None,
                "analyst_minus_spine_crps_pct": _ratio_delta(
                    pooled_scores["analyst"]["crps_mean"],
                    pooled_scores["spine"]["crps_mean"]),
            }
            if include_notch:
                pooled_score_delta["notch_minus_spine_crps"] = ((
                    pooled_scores["notch"]["crps_mean"]
                    - pooled_scores["spine"]["crps_mean"])
                    if (pooled_scores["notch"]["crps_mean"] is not None
                        and pooled_scores["spine"]["crps_mean"] is not None)
                    else None)
                pooled_score_delta["analyst_minus_notch_crps"] = ((
                    pooled_scores["analyst"]["crps_mean"]
                    - pooled_scores["notch"]["crps_mean"])
                    if (pooled_scores["analyst"]["crps_mean"] is not None
                        and pooled_scores["notch"]["crps_mean"] is not None)
                    else None)
                pooled_score_delta["notch_minus_spine_crps_pct"] = _ratio_delta(
                    pooled_scores["notch"]["crps_mean"],
                    pooled_scores["spine"]["crps_mean"])
                pooled_score_delta["analyst_minus_notch_crps_pct"] = _ratio_delta(
                    pooled_scores["analyst"]["crps_mean"],
                    pooled_scores["notch"]["crps_mean"])
            by_horizon_out[str(h)] = {
                "per_anchor": per_anchor, "pooled_rank_ic": pooled_rank_ic,
                "pooled_incremental_rank_ic": pooled_incremental_rank_ic,
                "pooled_delta_rank_ic": pooled_delta, "sign_test": sign_test,
                "per_anchor_scores": per_anchor_scores,
                "pooled_scores": pooled_scores,
                "pooled_score_delta": pooled_score_delta,
            }

        out["by_horizon"] = by_horizon_out

        # Legacy/top-level keys mirror the FIRST requested horizon (365 by
        # default) exactly as before this change — every existing caller reads
        # these unchanged.
        primary_h = horizons[0]
        primary = by_horizon_out[str(primary_h)]
        out["per_anchor"] = primary["per_anchor"]
        out["pooled_rank_ic"] = primary["pooled_rank_ic"]
        out["pooled_incremental_rank_ic"] = primary["pooled_incremental_rank_ic"]
        out["pooled_delta_rank_ic"] = primary["pooled_delta_rank_ic"]
        out["sign_test"] = primary["sign_test"]
        return out
    except Exception as e:
        log.warning("run_kernel_confirm failed: %s", e)
        return {**out, "ok": False, "error": str(e)}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_table(res: dict) -> None:
    print(f"\nkernel confirm — contract_hash={res.get('contract_hash')}")
    print(f"n_llm_calls_made={res.get('n_llm_calls_made')}  "
          f"confirmed={res.get('cells_confirmed')}  "
          f"skipped_no_cache={res.get('cells_skipped_no_cache')}  "
          f"skipped_abstained={res.get('cells_skipped_abstained')}  "
          f"skipped_error={res.get('cells_skipped_error')}")
    print("-" * 72)
    hdr = f"{'anchor':<12} {'n':>3}  {'spine':>8}  {'analyst':>8}  {'delta':>8}"
    print(hdr)
    for a in res.get("per_anchor", []):
        ic = a.get("ic", {})
        delta = a.get("delta", {}).get("analyst_minus_spine")

        def _f(v):
            return f"{v:+.3f}" if isinstance(v, (int, float)) else "  n/a "
        print(f"{a['anchor']:<12} {a['n']:>3}  {_f(ic.get('spine')):>8}  "
              f"{_f(ic.get('analyst')):>8}  {_f(delta):>8}")
    print("-" * 72)
    pic = res.get("pooled_rank_ic", {})
    print(f"pooled rank-IC: spine={pic.get('spine')}  analyst={pic.get('analyst')}")
    print(f"pooled Δrank-IC(analyst-spine)="
          f"{res.get('pooled_delta_rank_ic', {}).get('analyst_minus_spine')}")
    st = res.get("sign_test", {}).get("analyst_minus_spine", {})
    print(f"sign test analyst-spine: +{st.get('positive')}/-{st.get('negative')} "
          f"(n={st.get('n')}, p={st.get('p_value')})")
    print()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="ZERO-NEW-LLM-CALL kernel confirmation of a cached "
                    "rank_ic_iterate analyst seat contract through the real "
                    "aggregator + calibration + kernel.")
    ap.add_argument("--contract-hash", required=True,
                    help="full or prefix contract_hash (or a preset name "
                         "already collected under it)")
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--anchors", default=None)
    ap.add_argument("--region", default="us")
    ap.add_argument("--horizons", default="365",
                    help="comma-separated horizons to replay through the real "
                         "kernel (default: 365; E1.1 uses 180,365)")
    ap.add_argument("--include-notch", action="store_true",
                    help="also price the cached production persona-notch layer "
                         "as a third comparator arm")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    symbols = ([s.strip().upper() for s in args.symbols.split(",") if s.strip()]
              if args.symbols else None)
    anchors = ([a.strip() for a in args.anchors.split(",") if a.strip()]
              if args.anchors else None)
    horizons = tuple(int(h.strip()) for h in args.horizons.split(",")
                     if h.strip())

    print("[kernel_confirm] reads cached analyst seats from xe_iter_analyst — "
          "0 LLM calls will be made.")
    # --contract-hash accepts a preset NAME (e.g. 'baseline'), a full hash, or
    # a hash prefix — resolve a preset name to its hash the same way
    # rank_ic_iterate's CLI does (run_kernel_confirm/_resolve_hash only handle
    # prefix→full, not name→hash).
    from . import rank_ic_iterate as _ri
    chash = _ri._as_hash(args.contract_hash)
    res = run_kernel_confirm(chash, symbols=symbols,
                             anchors=anchors, region=args.region,
                             horizons=horizons,
                             include_notch=args.include_notch)
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        _print_table(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
