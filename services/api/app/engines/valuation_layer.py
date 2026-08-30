"""L2 — every price on the page, behind one entry point.

Prices reach the symbol page today from three producers through a preference
ladder: the Lead Analyst's per-scenario method prices, the expectations engine's
inversion, and a hybrid row written once to reconcile them. This module is the
single entry point that replaces that ladder. Step 4 of the build order
repoints the readers at it; step 5 deletes the producers behind it.

The layer contract is the rule the whole pipeline turns on:

    the model supplies mechanism, direction and prose;
    the engine supplies every number.

Two consequences, both load-bearing here.

THE ANCHOR. The three cases are composed from named drivers whose magnitudes
come from the tornado — a measured percentage change in a DCF value. Which DCF
value decides whether those percentages mean anything, and the candidates
disagree by up to 1.8x on live rows:

    sym     spot    tornado baseline   published DCF base
    NVDA  217.55         338.87              188.04
    AAPL  320.61         141.00              187.62
    GOOGL 347.86         526.29              218.58

They differ because they are different DCFs. `per_scenario_method_prices.dcf`
is `run_custom_dcf` under the agent's AUTHORED assumptions — the numbers gate
2.9 found unstable across replicates of identical evidence. The tornado's
baseline is `_project_scenario(historical, "base", None, wacc=computed)`:
history from the database, WACC computed, no authored input anywhere.

So the anchor is the deterministic one — and this module RE-MEASURES both the
baseline and the spans in a single call rather than reading either off a stored
row. Reading the stored spans and recomputing only the baseline was the first
build and it was wrong: the runs are weeks old, and a baseline recomputed today
disagrees with the one those spans were measured against on four of eight demo
names (GOOGL 526 -> 309, AMZN 251 -> 159). Percentages measured at one
operating point, applied at another, on a model that is convex in growth.
One call, both numbers, consistent by construction.

Anchoring on spot was rejected for a different reason: it would turn "what the
business is worth if these drivers land" into "where the price goes", which is
not a claim we make.

The tornado's own suppression rule is honoured, not bypassed. When the run
zeroed the DCF's weight or flagged it in `method_limits`, sensitivity through
that model is not publishable, so the cases refuse with that reason.

WHAT REFUSES. A case without a measured driver span is not a case. MSFT's
latest run carries zero drivers and TSM's carries eight with no tornado behind
them (its DCF is suppressed); both get `cases: null` and a stated reason rather
than three copies of one number. Six of the eight demo symbols price.

Engine pattern: returns a dict, never raises.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def deterministic_sensitivity(symbol: str, conn: Any, *,
                              method_weights: dict | None = None,
                              method_limits: list | None = None) -> dict | None:
    """The baseline DCF and its per-input spans, measured together, now.

    Delegates to the tornado handler, which is a deterministic engine
    computation despite living among the agent's tools: history, computed WACC,
    no authored assumptions, ten shocked projections. Taking both numbers from
    one call is the whole point — it is what makes the driver percentages
    applicable to the price they are applied to.

    Returns None (never a guess) when the DCF will not support it, including
    when the run itself flagged the DCF as unreliable.
    """
    try:
        from .analyst_tools import _handle_run_tornado_analysis

        res = _handle_run_tornado_analysis(
            {}, symbol=symbol.strip().upper(), conn=conn,
            method_weights=method_weights or {}, method_limits=method_limits or [])
        if not isinstance(res, dict) or res.get("error"):
            # WHY it refused is product information, not a log line. "This
            # company's run zeroed the DCF" and "we have no history for this
            # ADR" are different facts and a reader deserves to be told which.
            return {"unavailable": True,
                    "reason": ("dcf_not_trusted_for_this_symbol"
                               if (res or {}).get("tornado_suppressed")
                               else "no_dcf_inputs"),
                    "detail": (res or {}).get("error")}
        base = res.get("baseline_price")
        # The handler's key is `sensitivities_ranked`. Guessing at plausible
        # alternatives instead of checking cost a full production run: every
        # symbol returned `no_deterministic_baseline`, which reads exactly like
        # the module's honest refusal and is in fact a missed key.
        rows = res.get("sensitivities_ranked")
        if not base or float(base) <= 0 or not rows:
            return {"unavailable": True, "reason": "no_dcf_inputs",
                    "detail": "baseline DCF unusable"}
        return {
            "price": round(float(base), 2),
            "rows": rows,
            "shock_pct": res.get("shock_pct"),
            "clamped": res.get("clamped") or res.get("clamped_any"),
            "basis": ("history + computed WACC, no authored assumptions; the "
                      "spans below are shocks to that same projection"),
        }
    except Exception as e:
        log.warning("deterministic_sensitivity(%s) failed: %s", symbol, e)
        return {"unavailable": True, "reason": "sensitivity_failed",
                "detail": str(e)}


def _latest_row(conn, symbol: str, region: str) -> tuple[dict, dict, Any, str] | None:
    try:
        row = conn.execute(text("""
            SELECT checklist_json, price_snapshot, run_ts, model_version
            FROM analyst_research
            WHERE symbol = :s AND region = :r
            ORDER BY run_ts DESC
            LIMIT 1
        """), {"s": symbol, "r": region}).fetchone()
    except Exception as e:
        log.warning("valuation_layer._latest_row(%s) failed: %s", symbol, e)
        return None
    if row is None:
        return None
    ck = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
    snap = row[1] if isinstance(row[1], dict) else json.loads(row[1] or "{}")
    return ck, snap, row[2], row[3]


def price_symbol(symbol: str, region: str = "us", *, conn: Any = None,
                 drivers: list | None = None,
                 use_case_layer: bool = True) -> dict:
    """Every price on the page, from one call.

    `drivers` is the L4 hand-off: the engine prices whatever driver vector it
    is handed. Left None it reads L4's cached drivers for the current card, and
    failing that the ones on the latest row, so the layer is usable before L4
    exists.

    `use_case_layer=False` breaks a cycle rather than an abstraction. L4's pack
    contains this valuation, and this valuation reads L4's drivers, so the two
    call each other. L4's pack builder passes False: the prices are an INPUT to
    the case, and the case cannot be an input to its own input.
    """
    sym = symbol.strip().upper()
    out: dict[str, Any] = {"ok": False, "symbol": sym, "region": region}
    try:
        from ..db import get_engine
        own_conn = conn is None
        eng = get_engine() if own_conn else None
        ctx = eng.connect() if own_conn else _NullCtx(conn)
        with ctx as c:
            got = _latest_row(c, sym, region)
            if got is None:
                out["reason"] = "no_research_row"
                return out
            checklist, snap, run_ts, model_version = got
            spot = snap.get("price")
            try:
                spot = float(spot) if spot is not None else None
            except (TypeError, ValueError):
                spot = None

            baseline = deterministic_sensitivity(
                sym, c,
                method_weights=(checklist.get("modeling_frame") or {}).get(
                    "valuation_method_weights") or checklist.get("valuation_method_weights"),
                method_limits=(checklist.get("modeling_frame") or {}).get("method_limits"))

            from .valuation_matrix import build_valuation_matrix
            matrix = checklist.get("valuation_by_method") \
                or build_valuation_matrix(checklist, spot, conn=c) or {}

            # NAMES and directions from the model; MAGNITUDES re-measured
            # here. Passing the stored `narrative_sensitivity_priced` straight
            # through would carry spans from a run whose baseline no longer
            # exists.
            #
            # L4 first when it has spoken for THIS card, the stored Lead
            # Analyst row otherwise. Preferring L4 is the point of step 3: its
            # drivers are the ones that arrived under the digit guard, with any
            # authored magnitude already stripped. `drivers_source` says which
            # was used, so a surface never has to guess.
            drivers_source = "handed" if drivers is not None else None
            if drivers is None and use_case_layer:
                l4 = _case_drivers(sym, region, c)
                if l4:
                    drivers, drivers_source = l4, "case_layer"
            if drivers is None:
                drivers = checklist.get("narrative_sensitivity") or \
                    checklist.get("narrative_sensitivity_priced")
                if isinstance(drivers, dict):
                    drivers = drivers.get("drivers")
                drivers_source = "lead_analyst_row"

            cases, cases_reason, cases_detail = None, None, None
            if not baseline or baseline.get("unavailable"):
                cases_reason = (baseline or {}).get("reason") or "no_dcf_inputs"
                cases_detail = (baseline or {}).get("detail")
                baseline = None
            else:
                from .narrative_sensitivity import attach_measured_impact
                repriced = attach_measured_impact(
                    {"sensitivity_analysis": {"rows": baseline["rows"]}},
                    drivers, spot=spot) or []
                from .expectations.scenario_composer import compose
                composed = compose({"narrative_sensitivity_priced": repriced},
                                   baseline["price"])
                if composed.get("ok"):
                    cases = composed
                    # The reader compares cases to the PRICE, so carry that
                    # arithmetic here rather than leaving each surface to redo
                    # it — and differently.
                    if spot:
                        for s in cases.get("scenarios") or []:
                            s["vs_spot_pct"] = round((s["price"] / spot - 1.0) * 100.0, 1)
                else:
                    cases_reason = composed.get("reason")

            out.update({
                "ok": True,
                "spot": round(spot, 2) if spot else None,
                "as_of": str(run_ts) if run_ts else None,
                "source_model_version": model_version,
                "baseline": {k: v for k, v in baseline.items() if k != "rows"}
                             if baseline else None,
                "sensitivity_rows": baseline.get("rows") if baseline else None,
                "methods": matrix.get("methods"),
                "comparison": matrix.get("comparison"),
                "disagreement": matrix.get("disagreement"),
                "methods_vs_price": matrix.get("methods_vs_price"),
                "cases": cases,
                "drivers_source": drivers_source,
                "cases_unavailable_reason": cases_reason,
                "cases_unavailable_detail": cases_detail,
                "anchor": _anchor_note(baseline, matrix, spot),
            })
            return out
    except Exception as e:
        log.warning("valuation_layer.price_symbol(%s) failed: %s", sym, e)
        out["reason"] = str(e)
        return out


def _case_drivers(symbol: str, region: str, conn: Any) -> list | None:
    """L4's drivers for the current card, or None.

    Read-only and cache-only: `case_for_symbol` defaults `allow_generate`
    False, so pricing a symbol can never trigger an LLM call. A card with no
    case yet simply falls through to the stored row.
    """
    try:
        from .expectations.case_layer import case_for_symbol
        res = case_for_symbol(symbol, region=region, conn=conn)
        if res.get("ok") and res.get("drivers"):
            return res["drivers"]
    except Exception as e:
        log.debug("_case_drivers(%s) skipped: %s", symbol, e)
    return None


def _anchor_note(baseline: dict | None, matrix: dict, spot: float | None) -> dict | None:
    """Say which DCF the cases are built on, and how far it sits from the one
    the methods table publishes.

    Publishing both numbers without reconciling them is how a reader ends up
    comparing a $338 bull case against a $188 DCF and concluding one of them is
    a typo. The gap is stated, not hidden and not averaged away.
    """
    if baseline is None:
        return None
    published = None
    for m in (matrix.get("methods") or []):
        if isinstance(m, dict) and m.get("family") == "dcf":
            published = (m.get("by_scenario") or {}).get("base")
            break
    note = {
        "cases_anchored_on": baseline["price"],
        "anchor_basis": baseline["basis"],
        "published_dcf_base": published,
        "vs_spot_pct": (round((baseline["price"] / spot - 1.0) * 100.0, 1)
                        if spot else None),
    }
    if published:
        note["anchor_vs_published_dcf_pct"] = round(
            (baseline["price"] / float(published) - 1.0) * 100.0, 1)
        note["why_they_differ"] = (
            "the published DCF runs the agent's authored assumptions; the "
            "anchor runs history and a computed WACC, which is what the "
            "driver spans were measured against"
        )
    return note


class _NullCtx:
    """Use a caller's connection without closing it."""

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *a):
        return False
