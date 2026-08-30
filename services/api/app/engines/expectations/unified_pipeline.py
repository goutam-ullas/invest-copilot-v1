"""The one pipeline: inversion -> claims -> narration -> falsifiers.

Before this existed the work was split across two callers that never met.
`run_lead_analyst` generated a narration; `expectations_pipeline`'s persist path
wrote the falsifier triggers. So a user-triggered analysis produced prose and
ZERO triggers, and the R1 forward claim could not start accruing no matter what
`XE_SCENARIO_TRIGGERS_ENABLED` was set to -- measured on AVGO 2026-08-29, flag
on, zero rows written.

It also deliberately does NOT run the Lead Analyst. Architecture v1.3: the LA
authors a growth rate free of the price, which by §1 has no guaranteed
relationship to the price being valued -- on AVGO it authored 17% for a DCF the
same run then discarded as unreliable. Everything published here is either a
function of the price (deterministic) or a mechanism claim licensed by a filing
(the LLM's only job). Neither needs a verdict.

Two levels, because they have very different costs:

  with_llm=False  inversion + frontier scenarios + falsifier triggers.
                  Deterministic, byte-reproducible, free. Safe to run over any
                  universe at any time.
  with_llm=True   adds claim typing and the narration, both cached by card_id so
                  a re-run whose price, kernel and cohort are unchanged costs
                  nothing.

Engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from ...db import get_engine

log = logging.getLogger(__name__)

MODEL_VERSION = "expectations_unified:v1"


def _triggers_enabled() -> bool:
    return os.getenv("XE_SCENARIO_TRIGGERS_ENABLED", "0").lower() in ("1", "true", "yes")


def frontier_scenarios(card: dict) -> list[dict]:
    """Bear / base / bull as three positions on ONE frontier at ONE price (§2.4).

    Not three prices. Each is an answer to "which way could this price be right":

      bear  the low-margin, high-growth end  -- "without margin expansion,
            revenue has to do X"
      base  the prior-only point             -- the least unusual against base
            rates; the one the price does NOT identify
      bull  the high-margin, low-growth end  -- "with +Npp of margin, Y clears it"

    Carries no `fair_value` by construction. The only object in this design that
    carries a different price is the falsified case, and a position on the
    frontier is by definition consistent with the price already.
    """
    fr = (card or {}).get("frontier") or {}
    pts = [p for p in (fr.get("points") or [])
           if p.get("implied_5y_cagr") is not None
           and p.get("margin_delta_pp") is not None]
    if len(pts) < 2:
        return []

    lo_margin = min(pts, key=lambda p: p["margin_delta_pp"])
    hi_margin = max(pts, key=lambda p: p["margin_delta_pp"])

    pp = card.get("prior_point") or {}
    prior_cagr = pp.get("implied_5y_cagr")
    if prior_cagr is not None:
        base_pt = min(pts, key=lambda p: abs(p["implied_5y_cagr"] - prior_cagr))
    else:
        base_pt = pts[len(pts) // 2]

    def _mk(kind: str, p: dict) -> dict:
        return {
            "kind": kind,
            "required_5y_cagr": p["implied_5y_cagr"],
            "terminal_margin": p.get("terminal_margin"),
            "margin_delta_pp": p["margin_delta_pp"],
            # The frontier axis is margin; growth is what it buys or costs.
            "dominant_driver": "mstar",
            "fair_value": None,
        }

    return [_mk("bear", lo_margin), _mk("base", base_pt), _mk("bull", hi_margin)]



def _position_falsifier(conn, symbol: str, region: str, inv: dict,
                        required_5y_cagr: float) -> dict | None:
    """The falsifier for ONE position on the frontier.

    `_path_falsifier` takes a `kind` argument and never reads it, so calling it
    per scenario returns the same row three times -- three falsifiers by
    appearance, one number in fact. Each position implies a DIFFERENT five-year
    revenue target, so each has its own year-one growth below which the
    remaining four years need more than the reference class has produced:

        rev5_k    = rev0 * (1 + cagr_k) ** 5
        rev1_crit = rev5_k / (1 + g_cap) ** 4
        threshold = rev1_crit / rev0 - 1

    Deliberately reports NO headroom. Headroom is measured against the year-one
    growth a path assumes, and the frontier point carries only a five-year CAGR
    -- deriving a year-one figure for it would be inventing the number the
    reader would then read as measured. `_path_falsifier`'s headroom stays as the
    card-level fragility read, where it IS measured against a real path.

    Never raises.
    """
    try:
        from . import base_rate_engine as bre
        from .scenario_cluster import _PATH_FALSIFIER_PCTILE, _pct, _usd_scale

        path = inv.get("required_path") or []
        if len(path) < 5 or required_5y_cagr is None:
            return None
        g1 = path[0].get("revenue_growth")
        rev1 = path[0].get("revenue")
        if not g1 or not rev1 or g1 <= -1.0:
            return None
        rev0 = rev1 / (1.0 + g1)
        if rev0 <= 0:
            return None

        # The SAME cohort the published percentiles were scored against.
        g_cap = bre.driver_at_percentile(inv.get("cohort"), "rev_cagr", 5,
                                         _PATH_FALSIFIER_PCTILE, conn=conn)
        if g_cap is None or g_cap <= -1.0:
            return None

        rev5_k = rev0 * ((1.0 + required_5y_cagr) ** 5)
        rev1_crit = rev5_k / ((1.0 + g_cap) ** 4)
        thr = round((rev1_crit / rev0 - 1.0) * 100.0, 1)
        pct = int(round(_PATH_FALSIFIER_PCTILE * 100))

        return {
            "metric": "revenue_growth_yoy",
            "comparator": "below",
            "threshold": thr,
            "unit": "pct",
            "dominant_driver": "g0",
            "cohort_growth_cap": round(g_cap * 100.0, 1),
            "basis": "position-specific five-year revenue target vs cohort cap",
            "rationale": (
                f"This position needs revenue at {_usd_scale(rev5_k)} by year 5. "
                f"Year-one growth below {_pct(thr)} puts the remaining four years "
                f"above the cohort's p{pct} of {_pct(round(g_cap * 100, 1))} -- "
                f"more than the reference class has produced. One quarter does "
                f"not refute it; a sustained shortfall does."),
        }
    except Exception as e:
        log.debug("_position_falsifier(%s) skipped: %s", symbol, e)
        return None


def run_symbol_expectations(symbol: str, region: str = "us", *,
                            with_llm: bool = True,
                            conn: Any = None) -> dict:
    """Everything the product says about one symbol, in one call."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "reason": "no_symbol"}

    out: dict[str, Any] = {"ok": True, "symbol": sym, "region": region,
                           "with_llm": with_llm}
    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True

        # 1. Inversion. Everything downstream hangs off this card, and its
        #    card_id is what makes the LLM steps cacheable.
        from .expectations_card import build_card, judgment_pack
        card = build_card(sym, region=region, conn=conn)
        if not card.get("ok"):
            return {"ok": False, "symbol": sym, "reason": "no_card"}
        if not card.get("invertible"):
            # An honest absence is a complete result, not a failure. Banks,
            # REITs and insurers route out here by design.
            out.update({"invertible": False,
                        "reason": card.get("not_invertible_reason"),
                        "use_instead": card.get("sector_methods")})
            return out
        out["invertible"] = True
        out["card_id"] = card.get("card_id")
        out["kernel_id"] = card.get("kernel_id")
        out["required_growth_pctile"] = (card.get("prior_point") or {}).get(
            "growth_durability_pct")

        # 2. The three frontier positions.
        scenarios = frontier_scenarios(card)
        out["scenarios"] = scenarios

        # 3. Falsifiers. `_path_falsifier` publishes the year-one growth below
        #    which the REMAINING path needs more than the cohort has produced --
        #    proportionate to a five-year claim in a way a level trigger is not.
        run_ts = datetime.now(timezone.utc)
        from .expectations_inversion import invert_expectations
        inv = invert_expectations(sym, region=region, conn=conn, apply_fix=True)
        enriched = []
        for sc in scenarios:
            trig = _position_falsifier(conn, sym, region, inv,
                                       sc.get("required_5y_cagr"))
            enriched.append({**sc, "trigger": trig or {}})
        out["scenarios"] = enriched
        out["distinct_thresholds"] = len(
            {(e.get("trigger") or {}).get("threshold") for e in enriched
             if (e.get("trigger") or {}).get("threshold") is not None})

        if _triggers_enabled():
            from .expectations_pipeline import _persist_scenario_triggers
            written = _persist_scenario_triggers(conn, {
                "symbol": sym, "region": region, "run_ts": run_ts,
                "scenarios": enriched,
            }, model_version=MODEL_VERSION)
            try:
                conn.commit()
            except Exception:
                pass
            out["triggers_written"] = written
        else:
            out["triggers_written"] = 0
            out["triggers_skipped"] = "flag_off"

        if not with_llm:
            return out

        # 4. Typed claims. Persisted (gated), so the provenance behind the
        #    narration survives the run that paid for it.
        claims: list[dict] = []
        try:
            from .claim_typer import type_claims
            claims = (type_claims(sym, region, conn=conn) or {}).get("claims") or []
        except Exception as e:
            log.warning("claim typing(%s) failed: %s", sym, e)
        out["claims"] = len(claims)

        # 5. Narration. Cached by card_id -- a re-run at an unchanged price,
        #    kernel and cohort is free.
        try:
            from .expectations_narrator import (NARRATOR_ENABLED, fetch_cached,
                                                narrate, store)
            cid = card.get("card_id") or ""
            if not NARRATOR_ENABLED:
                out["narration"] = "flag_off"
            elif fetch_cached(sym, cid, region, conn=conn):
                out["narration"] = "cached"
            else:
                nr = narrate(judgment_pack(card), claims)
                if nr.get("ok"):
                    store(sym, cid, card.get("kernel_id"), nr, conn=conn)
                    out["narration"] = "generated"
                    out["narration_citations"] = len(nr.get("cited_claim_ids") or [])
                else:
                    out["narration"] = f"rejected:{nr.get('reason')}"
        except Exception as e:
            log.warning("narration(%s) failed: %s", sym, e)
            out["narration"] = "error"

        return out
    except Exception as e:
        log.exception("run_symbol_expectations(%s) failed: %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
