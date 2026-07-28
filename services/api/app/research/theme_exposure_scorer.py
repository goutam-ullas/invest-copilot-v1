"""theme_exposure_scorer — LLM maps a secular THEME to exposed companies + PURITY + second-order beneficiaries.

RESEARCH-not-advice. NEVER trades. Discovery/conviction tooling; a human decides.

WHY THIS IS THE HONEST, DEPLOYABLE HALF OF THE OUTLIER PROBLEM
-------------------------------------------------------------
The multibagger STOCK-SELECTION problem is contaminated by the LLM knowledge-cutoff trap
(the model already "knows" NVDA/AI won, so any historical backtest of its picks is a
lookahead mirage — see the memo). But mapping a theme to its value chain is a PRESENT-TENSE
COMPREHENSION task, not a historical prediction: "who supplies EUV lithography for advanced
AI chips" is legitimate knowledge the model is SUPPOSED to have, and for a product the user
wants TODAY's map, not a 2015 map. So this layer is:
  * deployable now (no forward wait), and
  * VALIDATABLE now — against human-checkable ground truth (does the company actually have
    the claimed exposure? is the second-order chain real, not hallucinated?).
It does NOT, by itself, predict which exposed name outperforms — that is the separate,
forward-only timing/selection layer. Keep the claims separate.

WHAT IT PRODUCES (per theme)
  - pure_play      : companies whose economics are DIRECTLY levered to the theme, with an
                     estimated revenue-exposure % and a purity band + a one-line rationale.
  - second_order   : the "picks & shovels" — suppliers/enablers/landlords one hop up or down
                     the value chain that the obvious trade misses, with the CAUSAL CHAIN
                     spelled out (X needs Y, Y is a near-monopoly => Y wins if theme scales).
  - already_crowded: names the model judges to be the consensus/obvious trade already (so the
                     research surface can DOWN-rank them — the edge is in the non-obvious names).
  - falsifiers     : what would have to be true for the theme thesis to be WRONG (so a human
                     can look for disconfirming evidence, not just confirming).

VALIDATION GATE (run before trusting the output): every named ticker must
  (a) resolve to a real, currently-listed symbol, and
  (b) have a plausible, checkable exposure story.
`grounding_check()` scores (a) against sharadar_sf1 (does the ticker exist / have fundamentals).
Human sanity-check of the PICKS is mandatory — that is what caught the deterministic mirage.

USAGE
  python -m app.research.theme_exposure_scorer score "AI compute infrastructure" > out.json
  python -m app.research.theme_exposure_scorer demo   # runs a small fixed panel of themes
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import date

log = logging.getLogger(__name__)

THEME_SCORER_MODEL = os.getenv("THEME_SCORER_MODEL", "claude-haiku-4-5")

_SYSTEM = """You are a buy-side thematic research analyst. You map a secular investment THEME to the
public companies exposed to it, and — most importantly — to the NON-OBVIOUS second-order beneficiaries
(the "picks and shovels" one hop up or down the value chain that the crowded trade misses).

Rules:
- US-listed equities only. Use the real, current ticker.
- Be specific and FALSIFIABLE. Every exposure claim must cite a concrete mechanism (a product line,
  a customer relationship, a supply position), not vibes.
- Estimate revenue exposure honestly. A company with 8% of revenue from the theme is NOT a pure play;
  say 8%. Do not inflate to make a name look thematic.
- The value of this analysis is in the SECOND-ORDER names and in flagging what is ALREADY CROWDED.
  A list of the obvious mega-cap pure-plays everyone owns is worth little.
- You are producing RESEARCH for a human to examine, NOT a recommendation to buy. Never say "buy".
- If you are not confident a ticker is real or exposed, leave it out. Precision over coverage."""

_SCHEMA = {
    "theme": "string — echo the theme",
    "one_line_thesis": "string — the secular driver in one sentence",
    "pure_play": [
        {
            "ticker": "string",
            "name": "string",
            "revenue_exposure_pct": "int 0-100 — your honest estimate of % of revenue levered to the theme",
            "purity_band": "PURE|HIGH|MODERATE|TANGENTIAL",
            "mechanism": "string — the specific product/customer/supply mechanism",
        }
    ],
    "second_order": [
        {
            "ticker": "string",
            "name": "string",
            "hop": "supplier|enabler|infrastructure|landlord|adjacent_demand",
            "causal_chain": "string — X needs Y; Y holds a strong position; so Y benefits if the theme scales",
            "why_non_obvious": "string — why the crowd overlooks this name",
        }
    ],
    "already_crowded": ["string ticker — the consensus/obvious trades to DOWN-rank"],
    "falsifiers": ["string — what would have to be true for this theme thesis to be WRONG"],
}


def score_theme(theme: str, description: str | None = None, *, model: str | None = None) -> dict:
    """Map one theme to exposed names + second-order beneficiaries. Never raises."""
    from app.integrations.openai_llm import complete_json

    user = f"THEME: {theme}\n"
    if description:
        user += f"CONTEXT: {description}\n"
    user += (
        "\nProduce the mapping. Emphasise the second-order beneficiaries and be honest about revenue "
        "exposure %. Flag the already-crowded names so they can be down-ranked. Return JSON only."
    )
    try:
        out = complete_json(
            "theme_exposure",
            _SYSTEM,
            user,
            _SCHEMA,
            model=model or THEME_SCORER_MODEL,
        )
        out["_theme"] = theme
        out["_model"] = model or THEME_SCORER_MODEL
        out["_as_of"] = date.today().isoformat()
        return {"ok": True, **out}
    except Exception as e:  # never raise
        log.warning("score_theme(%s) failed: %s", theme, e)
        return {"ok": False, "error": str(e), "_theme": theme}


def grounding_check(result: dict) -> dict:
    """VALIDATION: verify every named ticker actually exists in sharadar_sf1 (real, listed, has
    fundamentals) and attach mkt-cap / revenue so a human can sanity-check exposure. Never raises.

    This catches the cheapest failure mode — hallucinated or delisted tickers. It does NOT verify the
    exposure % is correct (that needs human/segment review); it verifies the name is REAL."""
    from sqlalchemy import text
    from app.db import get_engine

    tickers = []
    for k in ("pure_play", "second_order"):
        for item in result.get(k, []) or []:
            t = (item.get("ticker") or "").strip().upper()
            if t:
                tickers.append(t)
    for t in result.get("already_crowded", []) or []:
        t = (t or "").strip().upper()
        if t:
            tickers.append(t)
    tickers = sorted(set(tickers))
    if not tickers:
        return {"ok": True, "checked": 0, "resolved": {}, "hallucinated": []}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT DISTINCT ON (ticker) ticker, marketcap, revenue, datekey "
                    "FROM sharadar_sf1 WHERE ticker = ANY(:t) AND dimension='ART' "
                    "ORDER BY ticker, datekey DESC"
                ),
                {"t": tickers},
            ).fetchall()
        resolved = {
            str(r[0]): {
                "marketcap_m": round(float(r[1]) / 1e6) if r[1] else None,
                "revenue_m": round(float(r[2]) / 1e6) if r[2] else None,
                "last_filing": str(r[3]),
            }
            for r in rows
        }
        hallucinated = [t for t in tickers if t not in resolved]
        return {
            "ok": True,
            "checked": len(tickers),
            "resolved_count": len(resolved),
            "hallucinated": hallucinated,
            "hallucination_rate": round(len(hallucinated) / max(1, len(tickers)), 3),
            "resolved": resolved,
        }
    except Exception as e:
        log.warning("grounding_check failed: %s", e)
        return {"ok": False, "error": str(e)}


# A small fixed panel — mixes a crowded theme (AI compute) with less-covered ones so the
# second-order / non-obvious quality is testable by a human.
DEMO_THEMES = [
    ("AI compute infrastructure", "Training + inference demand for accelerated computing, from silicon to power."),
    ("GLP-1 / anti-obesity drugs", "Metabolic-disease drugs with large TAM; who beyond the two drug makers benefits."),
    ("Electrification of the grid", "Rising electricity demand from datacenters + EVs straining transmission."),
    ("Reshoring / US industrial buildout", "Domestic manufacturing capacity, CHIPS/IRA-driven capex."),
]


def demo(model: str | None = None) -> dict:
    out = []
    for theme, desc in DEMO_THEMES:
        r = score_theme(theme, desc, model=model)
        r["_grounding"] = grounding_check(r) if r.get("ok") else None
        out.append(r)
    return {"ok": True, "as_of": date.today().isoformat(), "model": model or THEME_SCORER_MODEL, "themes": out}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    mode = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if mode == "score":
        theme = sys.argv[2] if len(sys.argv) > 2 else "AI compute infrastructure"
        res = score_theme(theme)
        res["_grounding"] = grounding_check(res) if res.get("ok") else None
        print(json.dumps(res, indent=2, default=str))
    else:
        print(json.dumps(demo(), indent=2, default=str))
