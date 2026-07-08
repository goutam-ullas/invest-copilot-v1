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
  python -m app.evals.kernel_confirm --contract-hash <hash-or-prefix> [--json]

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


# ---------------------------------------------------------------------------
# Per-cell confirm
# ---------------------------------------------------------------------------

def _confirm_cell(conn, sym: str, anchor: str, region: str, full_hash: str,
                  run_engine_pit_fn) -> dict:
    """Returns {"status": "confirmed"|"skipped_no_cache"|"skipped_abstained"
    |"skipped_error", "analyst": {...}|None, "spine": {...}|None, "reason": str|None}."""
    from ..engines.expectations import forecast_seats
    try:
        cached_seat = _cached_seat_output(conn, sym, region, anchor, full_hash)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"cache_read_failed:{e}"}
    if cached_seat is None:
        return {"status": "skipped_no_cache", "reason": "no_cached_seat"}
    if cached_seat.get("abstained"):
        return {"status": "skipped_abstained", "reason": "analyst_seat_abstained"}

    try:
        det_res = forecast_seats.run_seats_for_symbol(
            sym, region, conn=conn, as_of=anchor, run_llm=False)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"det_seats_failed:{e}"}
    if not det_res.get("ok"):
        return {"status": "skipped_error",
                "reason": f"det_seats_not_ok:{det_res.get('reason')}"}

    try:
        seats_override = _compose_seats_override(det_res, cached_seat)
        analyst_res = run_engine_pit_fn(
            sym, anchor, region, conn=conn, run_llm=True, seat_impl="notch",
            seats_override=seats_override, persist=False)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"confirm_run_failed:{e}"}

    try:
        spine_res = run_engine_pit_fn(
            sym, anchor, region, conn=conn, run_llm=False, seat_impl="notch",
            persist=False)
    except Exception as e:
        return {"status": "skipped_error", "reason": f"spine_run_failed:{e}"}

    return {"status": "confirmed", "analyst": analyst_res, "spine": spine_res,
            "reason": None}


# ---------------------------------------------------------------------------
# Rank-IC aggregation — reuse rank_ic_probe's math exactly
# ---------------------------------------------------------------------------

def _extract_row(res: dict) -> dict:
    implied = res.get("upside_pct") if res else None
    realized = res.get(REALIZED_KEY) if res else None
    if res and res.get("abstained"):
        implied = None
    return {"implied": implied, "realized": realized}


def _confirm_anchor_rank_ic(arm_rows: dict[str, dict[str, dict]]) -> dict:
    """Same shape/semantics as rank_ic_probe._anchor_rank_ic, but scoped to
    THIS module's 2-arm universe (spine/analyst) instead of the probe's
    module-global 3-arm ARMS — reusing _spearman for the actual math."""
    from .rank_ic_probe import _spearman

    sets = []
    for arm in ARMS:
        rows = arm_rows.get(arm, {})
        usable = {sym for sym, r in rows.items()
                  if r.get("implied") is not None and r.get("realized") is not None}
        sets.append(usable)
    universe = sorted(set.intersection(*sets)) if sets else []
    out: dict[str, Any] = {"universe": universe, "n": len(universe), "ic": {}}
    if len(universe) < 2:
        out["ic"] = {arm: None for arm in ARMS}
        out["delta"] = {"analyst_minus_spine": None}
        return out
    for arm in ARMS:
        rows = arm_rows.get(arm, {})
        implied = [rows[s]["implied"] for s in universe]
        realized = [rows[s]["realized"] for s in universe]
        out["ic"][arm] = _spearman(implied, realized)
    ic = out["ic"]
    delta = (ic["analyst"] - ic["spine"]
            if ic.get("analyst") is not None and ic.get("spine") is not None
            else None)
    out["delta"] = {"analyst_minus_spine": delta}
    return out


def run_kernel_confirm(contract_hash: str, symbols: list[str] | None = None,
                       anchors: list[str] | None = None, region: str = "us",
                       conn=None) -> dict:
    """Confirm a rank_ic_iterate contract's cached analyst seats through the
    REAL aggregator + calibration + de-bias + kernel, with ZERO new LLM calls.
    Never raises."""
    from . import rank_ic_iterate as iterate
    from .rank_ic_probe import _sign_test
    from .pit_backtest import run_engine_pit

    out: dict[str, Any] = {
        "ok": True, "version": "kernel_confirm:v1", "contract_hash": None,
        "arms": list(ARMS), "n_llm_calls_made": 0,
        "cells_confirmed": 0, "cells_skipped_no_cache": 0,
        "cells_skipped_abstained": 0, "cells_skipped_error": 0,
        "per_anchor": [], "pooled_rank_ic": {}, "pooled_delta_rank_ic": {},
        "sign_test": {}, "skip_details": [],
    }

    own = conn is None
    if own:
        from ..db import get_engine
        conn = get_engine().connect()

    try:
        iterate.ensure_cache_tables(conn)
        full_hash = iterate._resolve_hash(conn, contract_hash, region)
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

        per_anchor: list[dict] = []
        for anchor, syms in cells_by_anchor.items():
            arm_rows: dict[str, dict[str, dict]] = {a: {} for a in ARMS}
            for sym in syms:
                cell = _confirm_cell(conn, sym, anchor, region, full_hash,
                                     run_engine_pit)
                status = cell["status"]
                if status == "confirmed":
                    out["cells_confirmed"] += 1
                    arm_rows["analyst"][sym] = _extract_row(cell["analyst"])
                    arm_rows["spine"][sym] = _extract_row(cell["spine"])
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
            anchor_res = _confirm_anchor_rank_ic(arm_rows)
            anchor_res["anchor"] = anchor
            per_anchor.append(anchor_res)

        out["per_anchor"] = per_anchor

        def _mean(vals: list[float | None]) -> float | None:
            xs = [v for v in vals if v is not None]
            return sum(xs) / len(xs) if xs else None

        out["pooled_rank_ic"] = {
            arm: _mean([a["ic"].get(arm) for a in per_anchor]) for arm in ARMS}
        out["pooled_delta_rank_ic"] = {
            "analyst_minus_spine": _mean(
                [a["delta"].get("analyst_minus_spine") for a in per_anchor]),
        }
        out["sign_test"] = {
            "analyst_minus_spine": _sign_test(
                [a["delta"].get("analyst_minus_spine") for a in per_anchor]),
        }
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
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    symbols = ([s.strip().upper() for s in args.symbols.split(",") if s.strip()]
              if args.symbols else None)
    anchors = ([a.strip() for a in args.anchors.split(",") if a.strip()]
              if args.anchors else None)

    print("[kernel_confirm] reads cached analyst seats from xe_iter_analyst — "
          "0 LLM calls will be made.")
    # --contract-hash accepts a preset NAME (e.g. 'baseline'), a full hash, or
    # a hash prefix — resolve a preset name to its hash the same way
    # rank_ic_iterate's CLI does (run_kernel_confirm/_resolve_hash only handle
    # prefix→full, not name→hash).
    from . import rank_ic_iterate as _ri
    chash = _ri._as_hash(args.contract_hash)
    res = run_kernel_confirm(chash, symbols=symbols,
                             anchors=anchors, region=args.region)
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        _print_table(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
