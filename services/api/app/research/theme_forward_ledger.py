"""theme_forward_ledger — the PRE-REGISTERED, FORWARD-ONLY ledger that is the *only honest way* to ever
validate whether the LLM theme / second-order "picks & shovels" surface has real SELECTION skill.

RESEARCH-not-advice. NEVER trades, sizes, or moves money. This is a paper MEASUREMENT record.

WHY THIS EXISTS (read the memo: docs/forecasting/multibagger-llm-analyst-and-theme-pod.md)
----------------------------------------------------------------------------------------------
1. The deterministic multibagger screen is a documented NULL (clean-hygiene lift collapses).
2. The LLM knowledge-cutoff trap was MEASURED (`cutoff_leakage_diagnostic.py`): PIT prompting is
   COSMETIC on frontier models — the model recites future winners while claiming it stayed
   point-in-time. => ANY historical LLM pick-backtest is INADMISSIBLE. Full stop.
3. The problem CLEAVES:
     * COMPREHENSION (theme -> value-chain -> non-obvious 2nd-order names, sized) is a present-tense
       task, cutoff-safe, validatable TODAY -> `theme_exposure_scorer.py`. It works.
     * SELECTION / TIMING ("which exposed name outperforms") is cutoff-contaminated AND slow
       (multibaggers take 3-7y). The ONLY honest arbiter is a timestamped FORWARD ledger.
   This module starts that forward clock. It is LEAK-PROOF BY CONSTRUCTION: at anchor=today the
   forward return is genuinely unrealized, so no model of any cutoff can leak it.

THE CONTROL THAT ISOLATES SELECTION FROM "THE THEME WENT UP"
-----------------------------------------------------------
For every theme we seal TWO comparable things:
  (A) the LLM-SELECTED basket   — pure_play + second_order, with the already-crowded names DOWN-RANKED
                                  (excluded). Equal-weight. This is the surface's actual pick.
  (B) a WITHIN-THEME RANDOM basket of the SAME SIZE, drawn (fixed seed, recorded) from the theme's
      exposed universe (pure_play ∪ second_order ∪ already_crowded). Averaged over K draws.
If A merely equals B forward, the LLM only COMPREHENDED the theme (it went up) and added NO selection
edge. If A beats B on a survivorship-free, risk-adjusted basis, the second-order-mapping skill is real.
A secondary, sharper contrast is recorded too: second_order basket vs already_crowded basket (the
explicit "the non-obvious toll-booth beats the consensus mega-cap" hypothesis).

THE PRE-REGISTRATION IS THE POINT. The metric, the benchmark, the horizons, and the KILL CRITERION are
committed HERE, in code + the sealed artifact + docs/forecasting/theme-forward-ledger-preregistration.md,
BEFORE any return is observable — so they cannot be moved later to manufacture a result. Comprehension
success (the scorer finding real names) is NEVER to be sold as selection evidence (§8 of the memo).

USAGE
  python -m app.research.theme_forward_ledger snapshot   # GATED LLM spend: build + seal today's ledger
  python -m app.research.theme_forward_ledger score      # FREE: score matured horizons (18mo/3y/5y)
  python -m app.research.theme_forward_ledger status     # FREE: coverage / seal summary
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import sys
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger(__name__)

LEDGER_VERSION = "theme_forward_ledger:v1"

# Deterministic master seed for the within-theme random controls. RECORDED in the seal so every draw is
# reproducible and tamper-evident — you cannot re-roll the control to move the goalposts.
MASTER_SEED = int(os.getenv("THEME_LEDGER_SEED", "20260728"))
# Number of within-theme random baskets drawn per theme (the control return = mean over these draws).
RANDOM_DRAWS = int(os.getenv("THEME_LEDGER_RANDOM_DRAWS", "30"))
# The RELEVANCE/MATERIALITY gate. Default Haiku (the memo's cheap-Haiku cost design; one call/theme, cached).
# Judging MATERIAL present-day exposure is fully PRESENT-TENSE (about today's business) => cutoff-safe, no
# leakage — so a STRONGER model is a safe, strict-precision upgrade when budget allows: set
# THEME_LEDGER_MECH_MODEL=claude-sonnet-4-6 for a premium pass that catches the PVH/NLY/INGR-type thematically-
# irrelevant names Haiku lets through (the memo's documented ~20-30% mechanism-error rate; human-in-loop remains
# mandatory either way).
MECHANISM_CHECK_MODEL = os.getenv("THEME_LEDGER_MECH_MODEL", "claude-haiku-4-5")
PERSIST_DB = os.getenv("THEME_LEDGER_PERSIST_DB", "1").lower() in ("1", "true", "yes")

# --- PRE-REGISTERED evaluation constants (committed here, before any return is observable) ------------
# Horizons in calendar days. 18mo = the first honest leading read; 3y/5y = the verdict window.
HORIZONS_DAYS = {"18mo": 548, "3y": 1096, "5y": 1826}
# Broad-market benchmarks snapshotted alongside every basket so basket returns can be judged vs the market
# (SPY = cap-weight S&P, RSP = equal-weight S&P — the fairer benchmark for equal-weight thematic baskets).
BENCHMARKS = ("SPY", "RSP")

# The fixed panel of durable secular themes. A deliberate MIX of crowded themes (AI, GLP-1) and
# less-covered ones (water, space, nuclear) so the second-order / non-obvious quality is testable and the
# crowded down-rank has something to bite on. Descriptions steer the scorer toward the value chain.
THEMES: list[tuple[str, str]] = [
    ("AI compute infrastructure",
     "Training + inference demand for accelerated computing, from silicon to power, cooling and switching."),
    ("GLP-1 / anti-obesity drugs",
     "Metabolic-disease drugs with large TAM; who beyond the two drug makers benefits (delivery, CDMO, adjacent demand)."),
    ("Electrification of the grid",
     "Rising electricity demand from datacenters + EVs straining transmission, distribution and generation."),
    ("Reshoring / US industrial buildout",
     "Domestic manufacturing capacity; CHIPS/IRA-driven capex, automation, industrial real estate."),
    ("Cybersecurity",
     "Structural rise in attack surface and spend; endpoint, identity, cloud-security and the enablers underneath."),
    ("Nuclear & SMR power for datacenters",
     "Baseload-clean power for AI datacenters; reactors, fuel cycle, uranium, and the utilities/enablers."),
    ("Defense & Western rearmament",
     "Sustained defense-budget expansion; primes, munitions, electronic warfare, and second-order component suppliers."),
    ("Commercial space economy",
     "Launch, satellites, imagery/comms and the ground-segment + component suppliers that enable them."),
    ("Water infrastructure & scarcity",
     "Aging water systems, treatment, reuse and scarcity; utilities, equipment, testing, and pipe/flow enablers."),
    ("Aging demographics & longevity care",
     "Structural demand from an aging population; medical devices, diagnostics, care delivery and enablers."),
]


# ----------------------------------------------------------------------------------------------------
# small utilities
# ----------------------------------------------------------------------------------------------------
def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


_SUFFIX_RE = re.compile(
    r"\b(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|HOLDINGS?|GROUP|"
    r"THE|CLASS\s+[A-C]|COM|COMMON\s+STOCK|N\.?V\.?|S\.?A\.?|AG|LLC|LP|TRUST|REIT)\b",
    re.IGNORECASE,
)


def _norm_name(s: str) -> str:
    """Normalize a company name for fuzzy matching: uppercase, drop legal suffixes + punctuation."""
    s = (s or "").upper()
    s = _SUFFIX_RE.sub(" ", s)
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ----------------------------------------------------------------------------------------------------
# symbol resolution — the memo's ~18% "name<->ticker mismatch" fix (EATON->ETN, TSMC->TSM, WESCO->WCC)
# ----------------------------------------------------------------------------------------------------
def _resolve_symbols(conn, named: list[dict]) -> dict:
    """Resolve each {ticker,name} to a REAL, currently-listed sharadar ticker. Conservative: prefer the
    stated ticker if it exists; else try an exact/startswith name match; else DROP-and-log (precision over
    coverage). Returns {"resolved": {orig_ticker: final_ticker}, "meta": {final_ticker: {...}}, "dropped": [...]}.
    Never raises.
    """
    from sqlalchemy import text

    out = {"resolved": {}, "meta": {}, "dropped": []}
    if not named:
        return out

    from sqlalchemy import bindparam

    want_tickers = sorted({(n.get("ticker") or "").strip().upper() for n in named if (n.get("ticker") or "").strip()})
    # 1) which stated tickers exist? prefer non-delisted / most-recent listing. (Portable: fetch matches, group
    #    in Python — avoids Postgres-only DISTINCT ON / ANY so the same code runs on the SQLite test DB.)
    exist: dict[str, dict] = {}
    try:
        if want_tickers:
            stmt = text("SELECT ticker, name, sector, industry, isdelisted, lastpricedate "
                        "FROM sharadar_tickers WHERE ticker IN :t").bindparams(bindparam("t", expanding=True))
            rows = conn.execute(stmt, {"t": want_tickers}).fetchall()
            for r in rows:
                cur = exist.get(str(r[0]))
                cand = {"name": r[1], "sector": r[2], "industry": r[3],
                        "isdelisted": bool(r[4]), "lastpricedate": str(r[5] or "")}
                # prefer currently-listed; then the most recent listing row.
                if cur is None or (cur["isdelisted"] and not cand["isdelisted"]) or (
                    cur["isdelisted"] == cand["isdelisted"] and cand["lastpricedate"] > cur["lastpricedate"]):
                    exist[str(r[0])] = cand
    except Exception as e:
        log.warning("_resolve_symbols exist-check failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass

    for n in named:
        orig = (n.get("ticker") or "").strip().upper()
        nm = n.get("name") or ""
        if orig and orig in exist:
            out["resolved"][orig] = orig
            out["meta"][orig] = {**exist[orig], "claimed_name": nm, "resolution": "ticker"}
            continue
        # 2) name fallback — normalized exact match, then startswith; prefer currently-listed.
        final = _name_lookup(conn, nm)
        if final and final.get("ticker"):
            ft = final["ticker"]
            out["resolved"][orig or ft] = ft
            out["meta"][ft] = {"name": final.get("name"), "sector": final.get("sector"),
                               "industry": final.get("industry"), "isdelisted": final.get("isdelisted"),
                               "lastpricedate": final.get("lastpricedate"), "claimed_name": nm,
                               "resolution": f"name<-{orig}" if orig else "name"}
        else:
            out["dropped"].append({"ticker": orig, "name": nm, "reason": "unresolved_symbol"})
    return out


def _name_lookup(conn, name: str) -> dict | None:
    from sqlalchemy import text

    norm = _norm_name(name)
    if not norm or len(norm) < 2:
        return None
    is_sqlite = conn.engine.dialect.name == "sqlite"
    like_op = "LIKE" if is_sqlite else "ILIKE"  # SQLite LIKE is case-insensitive for ASCII; PG needs ILIKE
    try:
        rows = conn.execute(
            text(f"SELECT ticker, name, sector, industry, isdelisted, lastpricedate "
                 f"FROM sharadar_tickers WHERE name {like_op} :p"),
            {"p": f"%{name.split(',')[0].strip()}%"},
        ).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    # exact normalized match wins; else a startswith match; require uniqueness at the winning tier to avoid
    # resolving an ambiguous name to the wrong company.
    exact = [r for r in rows if _norm_name(r[1]) == norm]
    starts = [r for r in rows if _norm_name(r[1]).startswith(norm) or norm.startswith(_norm_name(r[1]))]
    pick_pool = exact or starts
    if not pick_pool:
        return None
    live = [r for r in pick_pool if not bool(r[4])]
    pool = live or pick_pool
    # if still ambiguous among distinct tickers, drop (conservative).
    distinct = sorted({str(r[0]) for r in pool})
    if len(distinct) != 1:
        return None
    r = pool[0]
    return {"ticker": str(r[0]), "name": r[1], "sector": r[2], "industry": r[3],
            "isdelisted": bool(r[4]), "lastpricedate": str(r[5])}


# ----------------------------------------------------------------------------------------------------
# mechanism verification — a cheap, PRESENT-TENSE fact-check (cutoff-safe). Catches the mechanism errors
# only picking-inspection catches (EME=EMCOR-construction NOT optics; ARE=Alexandria life-science NOT fab RE).
# ----------------------------------------------------------------------------------------------------
_MECH_SYS = (
    "You are a STRICT relevance + materiality gate for thematic equity research. For each company you are given "
    "its REAL sector and industry (from a reference database) and a CLAIMED thematic mechanism written by another "
    "analyst. This is a PRESENT-TENSE fact-check about the company's real business TODAY — NOT a prediction of "
    "returns. Judge whether the company has a REAL, MATERIAL, present-day business exposure to the stated theme.\n"
    "Flag WRONG when ANY of these hold:\n"
    "  - the mechanism misidentifies the company's business (e.g. a construction firm called an optical-transceiver "
    "supplier; a mortgage REIT called a nuclear play; a food-ingredients or paper company called a reactor supplier);\n"
    "  - the company's exposure to the theme is IMMATERIAL, tangential, or a stretch — i.e. a disciplined thematic "
    "analyst would NOT include this name in a basket for this theme (e.g. an apparel maker or a dental-products "
    "company as a 'defense' name; a mega-cap whose theme exposure is a rounding error).\n"
    "Use OK only when the company has a genuine, material, present-day exposure to the theme. Use UNSURE only when "
    "you truly cannot tell. Bias toward WRONG when the exposure is weak — precision over coverage. Return JSON only."
)

_MECH_SCHEMA = {
    "checks": [
        {"ticker": "string", "verdict": "OK|WRONG|UNSURE", "reason": "string — one line, why"}
    ]
}


def _verify_mechanisms(items: list[dict], theme: str, *, model: str | None = None) -> dict:
    """One Haiku call per theme. `items` = [{ticker, claimed_name, role, mechanism, sector, industry}].
    Returns {ticker: {"verdict","reason"}}. Never raises; on failure returns {} (=> no drops, human reviews)."""
    if not items:
        return {}
    try:
        from app.integrations.openai_llm import complete_json
    except Exception as e:
        log.warning("_verify_mechanisms import failed: %s", e)
        return {}
    lines = []
    for it in items:
        lines.append(
            f"- {it.get('ticker')} ({it.get('claimed_name')}): role={it.get('role')}; "
            f"REAL sector={it.get('sector')}, industry={it.get('industry')}; "
            f"CLAIMED mechanism for theme '{theme}': {it.get('mechanism')}"
        )
    user = (
        f"THEME: {theme}\nFact-check each company's CLAIMED mechanism against its REAL sector/industry.\n"
        + "\n".join(lines)
        + "\nReturn one check per ticker. Return JSON only."
    )
    try:
        out = complete_json("theme_mechanism_check", _MECH_SYS, user, _MECH_SCHEMA,
                            model=model or MECHANISM_CHECK_MODEL)
        res = {}
        for c in out.get("checks", []) or []:
            t = (c.get("ticker") or "").strip().upper()
            if t:
                res[t] = {"verdict": (c.get("verdict") or "UNSURE").strip().upper(),
                          "reason": c.get("reason") or ""}
        return res
    except Exception as e:
        log.warning("_verify_mechanisms(%s) failed: %s", theme, e)
        return {}


# ----------------------------------------------------------------------------------------------------
# price snapshot (survivorship-free closeadj) — inlined so this module has no fragile eval-package deps.
# ----------------------------------------------------------------------------------------------------
def _batch_price_asof(conn, syms: list[str], d: str) -> dict:
    """{ticker: {px, asof}} = latest survivorship-free adj close <= d, in ONE query. Never raises. Dialect-aware
    (Postgres DISTINCT ON; SQLite join-on-max) so the same code runs against the prod DB and the SQLite tests."""
    from sqlalchemy import bindparam, text

    syms = sorted({s for s in syms if s})
    if not syms:
        return {}
    is_sqlite = conn.engine.dialect.name == "sqlite"
    try:
        if is_sqlite:
            stmt = text(
                "SELECT s.ticker, s.closeadj, s.date FROM sharadar_sep s "
                "JOIN (SELECT ticker, MAX(date) md FROM sharadar_sep "
                "      WHERE ticker IN :t AND date <= :d AND closeadj > 0 GROUP BY ticker) m "
                "ON s.ticker = m.ticker AND s.date = m.md").bindparams(bindparam("t", expanding=True))
            rows = conn.execute(stmt, {"t": syms, "d": d}).fetchall()
        else:
            rows = conn.execute(
                text("SELECT DISTINCT ON (ticker) ticker, closeadj, date FROM sharadar_sep "
                     "WHERE ticker = ANY(:t) AND date <= :d AND closeadj > 0 ORDER BY ticker, date DESC"),
                {"t": syms, "d": d},
            ).fetchall()
        return {str(r[0]): {"px": float(r[1]), "asof": str(r[2])} for r in rows if r[1] is not None}
    except Exception as e:
        log.warning("_batch_price_asof failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {}


# ----------------------------------------------------------------------------------------------------
# independent within-theme control universe = sector/industry PEERS of the selected names.
# WHY: the LLM's own named lists ({selected} ∪ {crowded}) are often ~identical (crowded ⊆ selected), which
# collapses the random control. A deterministic pool of currently-listed peers in the SAME industries (with a
# nano/micro hygiene floor — the floor that was load-bearing in the deterministic null) gives an INDEPENDENT
# "random theme-exposed name" control that isolates selection skill from theme/industry beta, and never degenerates.
# ----------------------------------------------------------------------------------------------------
# scalemarketcap bands are text like "1 - Nano" ... "6 - Mega"; the leading digit sorts lexicographically, so a
# string floor of "3" excludes Nano/Micro shells without a fundamentals join.
MKTCAP_SCALE_FLOOR = os.getenv("THEME_LEDGER_SCALE_FLOOR", "3")


def _industry_peer_pool(conn, industries: list[str]) -> dict:
    """Currently-listed US-equity peers in the given industries, above the nano/micro floor. Returns
    {ticker: {industry, scalemarketcap}}. Never raises."""
    from sqlalchemy import bindparam, text

    inds = sorted({i for i in industries if i})
    if not inds:
        return {}
    try:
        stmt = text("SELECT ticker, industry, isdelisted, scalemarketcap, exchange "
                    "FROM sharadar_tickers WHERE industry IN :inds").bindparams(bindparam("inds", expanding=True))
        rows = conn.execute(stmt, {"inds": inds}).fetchall()
    except Exception as e:
        log.warning("_industry_peer_pool failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    out = {}
    for r in rows:
        tk, ind, de, scale, exch = str(r[0]), r[1], bool(r[2]), (r[3] or ""), (r[4] or "")
        if de:  # skip delisted (survivorship-safe: the pool is the *current* peer set at anchor)
            continue
        if scale and scale[0] < MKTCAP_SCALE_FLOOR:  # nano/micro hygiene floor
            continue
        out[tk] = {"industry": ind, "scale": scale, "exchange": exch}
    return out


# ----------------------------------------------------------------------------------------------------
# basket construction for one theme
# ----------------------------------------------------------------------------------------------------
def build_theme_entry(theme: str, description: str, anchor: str, *, model: str | None = None) -> dict:
    """LIVE build: score one theme (LLM), then assemble baskets + controls + prices. Never raises."""
    try:
        from app.research.theme_exposure_scorer import score_theme
    except Exception:  # worker-local /tmp copy fallback
        from theme_exposure_scorer import score_theme  # type: ignore

    scored = score_theme(theme, description, model=model)
    if not scored.get("ok"):
        return {"theme": theme, "ok": False, "error": scored.get("error", "score_failed")}
    return _assemble_from_scored(
        theme, description, anchor, scored,
        mech_fn=lambda items: _verify_mechanisms(items, theme, model=model), model=model)


def _assemble_from_scored(theme: str, description: str, anchor: str, scored: dict,
                          *, mech_fn, model: str | None = None) -> dict:
    """Deterministic (given `scored` + a gate function) assembly: resolve names, run the mechanism gate via
    `mech_fn`, build the LLM-selected/second-order/crowded baskets + the INDEPENDENT industry-peer random control,
    snapshot survivorship-free entry prices, seal. `mech_fn(mech_items) -> {ticker: {verdict,reason}}` is the ONLY
    hook that may touch an LLM — passing a closure over STORED verdicts lets the ledger be re-sealed with zero LLM
    spend (see reseal_from_stored). Never raises."""
    from app.db import get_engine
    try:
        from app.research.theme_exposure_scorer import grounding_check
    except Exception:
        from theme_exposure_scorer import grounding_check  # type: ignore

    pure = [x for x in scored.get("pure_play", []) or [] if x.get("ticker")]
    second = [x for x in scored.get("second_order", []) or [] if x.get("ticker")]
    crowded_raw = [{"ticker": t, "name": ""} for t in (scored.get("already_crowded", []) or []) if t]

    eng = get_engine()
    with eng.connect() as conn:
        # 1) resolve every named ticker (pure + second + crowded) to a real symbol.
        res_pure = _resolve_symbols(conn, pure)
        res_second = _resolve_symbols(conn, second)
        res_crowd = _resolve_symbols(conn, crowded_raw)

        # 2) mechanism-verify the SELECTED names (pure + second) — the crowded names are only a control pool,
        #    so we don't gate them on mechanism correctness.
        mech_items = []
        for x in pure:
            ft = res_pure["resolved"].get((x.get("ticker") or "").strip().upper())
            if ft:
                m = res_pure["meta"].get(ft, {})
                mech_items.append({"ticker": ft, "claimed_name": x.get("name"), "role": "pure_play",
                                   "mechanism": x.get("mechanism"), "sector": m.get("sector"),
                                   "industry": m.get("industry")})
        for x in second:
            ft = res_second["resolved"].get((x.get("ticker") or "").strip().upper())
            if ft:
                m = res_second["meta"].get(ft, {})
                mech_items.append({"ticker": ft, "claimed_name": x.get("name"), "role": "second_order",
                                   "mechanism": x.get("causal_chain"), "sector": m.get("sector"),
                                   "industry": m.get("industry")})
        mech = mech_fn(mech_items) or {}

        wrong = {t for t, v in mech.items() if v.get("verdict") == "WRONG"}
        dropped_mech = [{"ticker": t, "reason": "mechanism_wrong", "detail": mech[t].get("reason")} for t in sorted(wrong)]

        # 3) assemble surviving basket members.
        pure_tk = [res_pure["resolved"][k] for k in res_pure["resolved"] if res_pure["resolved"][k] not in wrong]
        second_tk = [res_second["resolved"][k] for k in res_second["resolved"] if res_second["resolved"][k] not in wrong]
        crowd_tk = sorted(set(res_crowd["resolved"].values()))
        pure_tk = sorted(set(pure_tk))
        second_tk = sorted(set(second_tk))

        # DOWN-RANK = SUBTRACT crowded. A name the LLM flags as already-crowded is excluded from the selection
        # even if it ALSO appears in pure_play/second_order (e.g. LLY/NVO for GLP-1, NEE for grid) — the whole
        # point is to avoid the consensus trade. second_order is likewise made crowded-disjoint so the secondary
        # "second_order vs crowded" contrast has no overlap.
        crowd_set = set(crowd_tk)
        second_tk = [t for t in second_tk if t not in crowd_set]
        # llm_selected = (pure ∪ second) MINUS crowded. This is the surface's actual pick.
        llm_selected = sorted((set(pure_tk) | set(second_tk)) - crowd_set)
        # LLM-named exposed set (for transparency / the secondary crowded contrast).
        exposed_universe = sorted(set(pure_tk) | set(second_tk) | crowd_set)

        # 3b) INDEPENDENT control universe = currently-listed peers in the SELECTED names' industries (nano/micro
        #     floored). This is what the random control draws from — it never degenerates and isolates the LLM's
        #     selection from industry beta. Industries come from the resolution metadata gathered above.
        industries = []
        for ft in set(pure_tk) | set(second_tk):
            m = res_pure["meta"].get(ft) or res_second["meta"].get(ft) or {}
            if m.get("industry"):
                industries.append(m["industry"])
        # LLM-INDEPENDENT: the pool is defined purely by industry membership (deterministic). The selected names
        # still appear here via their industry — not because the LLM named them — which is what keeps the control
        # a clean "random same-industry name" contrast.
        peer_pool = _industry_peer_pool(conn, industries)   # {ticker: {...}}
        control_universe_all = sorted(set(peer_pool.keys()))

        # 4) entry-price snapshot (survivorship-free). Drop any ticker with no price (logged, no silent survivorship).
        all_tk = sorted(set(exposed_universe) | set(control_universe_all) | set(BENCHMARKS))
        prices = _batch_price_asof(conn, all_tk, anchor)
        dropped_noprice = [t for t in exposed_universe if t not in prices]
        priced = {t for t in exposed_universe if t in prices}
        pure_tk = [t for t in pure_tk if t in priced]
        second_tk = [t for t in second_tk if t in priced]
        crowd_tk = [t for t in crowd_tk if t in priced]
        llm_selected = [t for t in llm_selected if t in priced]
        exposed_universe = [t for t in exposed_universe if t in priced]
        control_universe = sorted(t for t in control_universe_all if t in prices)

        # grounding stats (reuse the existing gate for the audit trail).
        grounding = grounding_check(scored)

    # 5) within-theme RANDOM controls — drawn from the INDEPENDENT industry-peer pool; fixed, recorded seed =>
    #    reproducible + tamper-evident. Fall back to the LLM-named exposed set only if the peer pool is too thin.
    n = len(llm_selected)
    seed = MASTER_SEED ^ (int(hashlib.sha256(theme.encode()).hexdigest(), 16) & 0xFFFFFFFF)
    draw_pool = control_universe if len(control_universe) > n else exposed_universe
    draw_pool_kind = "industry_peers" if len(control_universe) > n else "llm_exposed"
    random_baskets = []
    if n >= 2 and len(draw_pool) > n:
        rng = random.Random(seed)
        for _ in range(RANDOM_DRAWS):
            random_baskets.append(sorted(rng.sample(draw_pool, n)))

    # Store entry prices ONLY for names actually used in a basket (selection + secondary contrast + every drawn
    # random-control member + benchmarks) — NOT the entire (up to ~1,400-name) control universe. Forward scoring
    # re-queries live prices anyway, so the full-universe snapshot is dead weight; this keeps the seal + artifact lean.
    used = set(llm_selected) | set(second_tk) | set(pure_tk) | set(crowd_tk) | set(BENCHMARKS)
    for rb in random_baskets:
        used |= set(rb)
    entry_prices = {t: prices[t] for t in sorted(used) if t in prices}

    entry = {
        "theme": theme,
        "description": description,
        "ok": True,
        "one_line_thesis": scored.get("one_line_thesis"),
        "anchor": anchor,
        "baskets": {
            "llm_selected": llm_selected,          # (A) the surface's pick: pure+second, crowded excluded
            "second_order": second_tk,             # distinctive non-obvious names
            "pure_play": pure_tk,
            "crowded": crowd_tk,                   # the down-ranked consensus trade (secondary contrast)
            "exposed_universe": exposed_universe,  # LLM-named exposed set
            "control_universe": control_universe,  # INDEPENDENT industry-peer pool (random-control draw source)
        },
        "random_control": {
            "seed": seed,
            "n_draws": len(random_baskets),
            "basket_size": n,
            "draw_pool_kind": draw_pool_kind,      # industry_peers (preferred) | llm_exposed (fallback)
            "draw_pool": draw_pool,
            "baskets": random_baskets,
        },
        "entry_prices": entry_prices,              # {ticker: {px, asof}} for basket names + benchmarks only
        "benchmarks": {b: prices.get(b) for b in BENCHMARKS},
        "falsifiers": scored.get("falsifiers", []),
        "rationales": {
            "pure_play": {(x.get("ticker") or "").upper(): x.get("mechanism") for x in pure},
            "second_order": {(x.get("ticker") or "").upper(): x.get("causal_chain") for x in second},
        },
        "mechanism_checks": mech,
        "resolution": {"pure": res_pure["resolved"], "second": res_second["resolved"], "crowded": res_crowd["resolved"]},
        "dropped": {
            "unresolved": res_pure["dropped"] + res_second["dropped"] + res_crowd["dropped"],
            "mechanism_wrong": dropped_mech,
            "no_price": dropped_noprice,
        },
        "grounding": grounding,
        "_scored_raw": scored,
    }
    return entry


def _seal_digest(entry: dict) -> str:
    """sha256 over the canonical, order-stable basket + entry-price + seed content. Any faithful re-derivation
    with the same seed reproduces this digest => the seal is tamper-evident."""
    b = entry.get("baskets", {})
    canon = {
        "theme": entry.get("theme"),
        "anchor": entry.get("anchor"),
        "llm_selected": sorted(b.get("llm_selected", [])),
        "crowded": sorted(b.get("crowded", [])),
        "exposed_universe": sorted(b.get("exposed_universe", [])),
        "control_universe": sorted(b.get("control_universe", [])),
        "seed": entry.get("random_control", {}).get("seed"),
        "random_baskets": entry.get("random_control", {}).get("baskets", []),
        "entry_px": {k: round(v["px"], 6) for k, v in sorted((entry.get("entry_prices") or {}).items()) if v},
    }
    return hashlib.sha256(json.dumps(canon, sort_keys=True, default=str).encode()).hexdigest()


# ----------------------------------------------------------------------------------------------------
# persistence — self-bootstrapping research table (matches app/evals/forward_ledger.py discipline: prod
# scheduler is OFF, so this runs manually/worker-side; no formal migration needed).
# ----------------------------------------------------------------------------------------------------
def _ensure_table(conn) -> None:
    from sqlalchemy import text

    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    json_type = "TEXT" if is_sqlite else "JSONB"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS theme_forward_ledger (
          id             {pk},
          theme          TEXT NOT NULL,
          anchor_date    TEXT NOT NULL,
          ledger_version TEXT NOT NULL,
          seal_digest    TEXT,
          n_selected     INTEGER,
          n_universe     INTEGER,
          n_random_draws INTEGER,
          payload_json   {json_type},
          scored_json    {json_type},
          created_at     {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_tfl_key "
        "ON theme_forward_ledger(theme, anchor_date, ledger_version)"))
    conn.commit()


def _persist(entries: list[dict], anchor: str) -> dict:
    from sqlalchemy import text
    from app.db import get_engine

    eng = get_engine()
    written = 0
    with eng.connect() as conn:
        _ensure_table(conn)
        is_sqlite = conn.engine.dialect.name == "sqlite"
        jd = (lambda o: json.dumps(o, default=str)) if is_sqlite else (lambda o: json.dumps(o, default=str))
        for e in entries:
            if not e.get("ok"):
                continue
            digest = _seal_digest(e)
            e["seal_digest"] = digest
            payload = {k: v for k, v in e.items() if k != "_scored_raw"}
            params = {
                "theme": e["theme"], "anchor": anchor, "ver": LEDGER_VERSION, "digest": digest,
                "nsel": len(e["baskets"]["llm_selected"]), "nuni": len(e["baskets"]["exposed_universe"]),
                "ndraw": e["random_control"]["n_draws"],
                "payload": jd(payload), "scored": jd(e.get("_scored_raw", {})),
            }
            # upsert (idempotent re-run of the same anchor). Postgres ON CONFLICT; SQLite INSERT OR REPLACE.
            if is_sqlite:
                conn.execute(text(
                    "INSERT OR REPLACE INTO theme_forward_ledger "
                    "(theme,anchor_date,ledger_version,seal_digest,n_selected,n_universe,n_random_draws,payload_json,scored_json) "
                    "VALUES (:theme,:anchor,:ver,:digest,:nsel,:nuni,:ndraw,:payload,:scored)"), params)
            else:
                conn.execute(text(
                    "INSERT INTO theme_forward_ledger "
                    "(theme,anchor_date,ledger_version,seal_digest,n_selected,n_universe,n_random_draws,payload_json,scored_json) "
                    "VALUES (:theme,:anchor,:ver,:digest,:nsel,:nuni,:ndraw,"
                    "CAST(:payload AS JSONB),CAST(:scored AS JSONB)) "
                    "ON CONFLICT (theme,anchor_date,ledger_version) DO UPDATE SET "
                    "seal_digest=EXCLUDED.seal_digest, n_selected=EXCLUDED.n_selected, "
                    "n_universe=EXCLUDED.n_universe, n_random_draws=EXCLUDED.n_random_draws, "
                    "payload_json=EXCLUDED.payload_json, scored_json=EXCLUDED.scored_json"), params)
            written += 1
        conn.commit()
    return {"ok": True, "written": written}


# ----------------------------------------------------------------------------------------------------
# public entry points
# ----------------------------------------------------------------------------------------------------
def snapshot(anchor: str | None = None, *, model: str | None = None, persist: bool | None = None) -> dict:
    """GATED LLM SPEND. Build + seal today's forward ledger across the fixed theme panel. Returns the full
    sealed ledger (also print it to a persistent artifact file). Never raises."""
    anchor = anchor or _today()
    if persist is None:
        persist = PERSIST_DB
    entries = []
    for theme, desc in THEMES:
        try:
            e = build_theme_entry(theme, desc, anchor, model=model)
        except Exception as ex:  # never let one theme kill the run
            log.exception("build_theme_entry(%s) failed: %s", theme, ex)
            e = {"theme": theme, "ok": False, "error": str(ex)}
        if e.get("ok"):
            e["seal_digest"] = _seal_digest(e)
        entries.append(e)
    ledger = {
        "ok": True,
        "ledger_version": LEDGER_VERSION,
        "sealed_at": datetime.now(timezone.utc).isoformat(),
        "anchor": anchor,
        "master_seed": MASTER_SEED,
        "random_draws_per_theme": RANDOM_DRAWS,
        "pre_registration": PRE_REGISTRATION,
        "themes": entries,
    }
    persist_res = None
    if persist:
        try:
            persist_res = _persist(entries, anchor)
        except Exception as ex:
            log.exception("persist failed: %s", ex)
            persist_res = {"ok": False, "error": str(ex)}
    ledger["persist"] = persist_res
    return ledger


def reseal_from_stored(anchor: str | None = None, *, persist: bool = True) -> dict:
    """ZERO LLM SPEND. Re-derive every sealed entry for `anchor` from the STORED scorer output (`scored_json`) and
    STORED mechanism-gate verdicts (`payload.mechanism_checks`), applying the CURRENT deterministic design
    (industry-peer control, prices, seeded draws, seal). Use this to (a) upgrade an older seal to the current
    control design, or (b) finish/repair a partial snapshot, without paying for the LLM again. Never raises."""
    from sqlalchemy import text
    from app.db import get_engine

    anchor = anchor or _today()
    theme_desc = dict(THEMES)
    eng = get_engine()
    entries = []
    try:
        with eng.connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text(
                "SELECT theme, payload_json, scored_json FROM theme_forward_ledger "
                "WHERE anchor_date=:a AND ledger_version=:v ORDER BY theme"),
                {"a": anchor, "v": LEDGER_VERSION}).fetchall()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    for theme, payload, scored in rows:
        p = payload if isinstance(payload, dict) else json.loads(payload)
        s = scored if isinstance(scored, dict) else json.loads(scored)
        if not s.get("ok"):
            continue
        desc = p.get("description") or theme_desc.get(theme, "")
        stored_mech = p.get("mechanism_checks") or {}
        try:
            e = _assemble_from_scored(theme, desc, anchor, s, mech_fn=lambda items, m=stored_mech: m)
        except Exception as ex:
            log.exception("reseal(%s) failed: %s", theme, ex)
            e = {"theme": theme, "ok": False, "error": str(ex)}
        if e.get("ok"):
            e["seal_digest"] = _seal_digest(e)
        entries.append(e)
    persist_res = _persist(entries, anchor) if persist else None
    return {
        "ok": True, "ledger_version": LEDGER_VERSION, "resealed_at": datetime.now(timezone.utc).isoformat(),
        "anchor": anchor, "master_seed": MASTER_SEED, "pre_registration": PRE_REGISTRATION,
        "persist": persist_res, "themes": entries,
    }


def _basket_return(conn, tickers: list[str], anchor: str, h: int) -> float | None:
    """Survivorship-free equal-weight basket return over h days: mean over names of (p_h/p_0 - 1), where p_h =
    latest adj close <= anchor+h and p_0 = latest adj close <= anchor. A name that delists before the horizon
    keeps its last available adj close as terminal value (=deal/last price) — the honest paper outcome."""
    if not tickers:
        return None
    end = (datetime.strptime(anchor, "%Y-%m-%d").date() + timedelta(days=h)).isoformat()
    p0 = _batch_price_asof(conn, tickers, anchor)
    p1 = _batch_price_asof(conn, tickers, end)
    rets = []
    for t in tickers:
        a, b = p0.get(t), p1.get(t)
        if a and b and a["px"] > 0 and b["asof"] > a["asof"]:  # require a later price than entry (else unmatured)
            rets.append(b["px"] / a["px"] - 1.0)
    return (sum(rets) / len(rets)) if rets else None


def score(anchor: str | None = None) -> dict:
    """FREE (deterministic re-query of sharadar_sep). For every sealed theme, at each PRE-REGISTERED horizon
    that has MATURED, compute the pre-committed metrics. Now (anchor≈today) nothing is matured -> reports
    pending. This IS the honest deliverable: the clock is running, the metric is fixed."""
    from sqlalchemy import text
    from app.db import get_engine

    eng = get_engine()
    out = {"ok": True, "scored_at": _today(), "ledger_version": LEDGER_VERSION,
           "pre_registration": PRE_REGISTRATION, "themes": []}
    try:
        with eng.connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text(
                "SELECT theme, anchor_date, payload_json FROM theme_forward_ledger "
                "WHERE ledger_version=:v ORDER BY anchor_date, theme"), {"v": LEDGER_VERSION}).fetchall()
            today = datetime.now(timezone.utc).date()
            for theme, anchor_date, payload in rows:
                p = payload if isinstance(payload, dict) else json.loads(payload)
                b = p.get("baskets", {})
                rc = p.get("random_control", {})
                theme_out = {"theme": theme, "anchor": anchor_date, "horizons": {}}
                for label, h in HORIZONS_DAYS.items():
                    mat = datetime.strptime(anchor_date, "%Y-%m-%d").date() + timedelta(days=h)
                    if mat > today:
                        theme_out["horizons"][label] = {"status": "pending", "matures": mat.isoformat()}
                        continue
                    sel = _basket_return(conn, b.get("llm_selected", []), anchor_date, h)
                    so = _basket_return(conn, b.get("second_order", []), anchor_date, h)
                    cr = _basket_return(conn, b.get("crowded", []), anchor_date, h)
                    rand = [_basket_return(conn, rb, anchor_date, h) for rb in rc.get("baskets", [])]
                    rand = [x for x in rand if x is not None]
                    rand_mean = (sum(rand) / len(rand)) if rand else None
                    bench = {bm: _basket_return(conn, [bm], anchor_date, h) for bm in BENCHMARKS}
                    theme_out["horizons"][label] = {
                        "status": "matured",
                        "llm_selected_ret": sel,
                        "within_theme_random_ret": rand_mean,       # (B) the control
                        "PRIMARY_selection_edge": (sel - rand_mean) if (sel is not None and rand_mean is not None) else None,
                        "second_order_ret": so,
                        "crowded_ret": cr,
                        "SECONDARY_second_minus_crowded": (so - cr) if (so is not None and cr is not None) else None,
                        "benchmarks": bench,
                    }
                theme_out["_seal_reproduces"] = (_seal_digest(p) == (p.get("seal_digest") or _seal_digest(p)))
                out["themes"].append(theme_out)
    except Exception as e:
        log.exception("score failed: %s", e)
        return {"ok": False, "error": str(e)}
    return out


def status() -> dict:
    """FREE. Coverage / seal summary of the sealed ledger."""
    from sqlalchemy import text
    from app.db import get_engine

    eng = get_engine()
    try:
        with eng.connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text(
                "SELECT theme, anchor_date, seal_digest, n_selected, n_universe, n_random_draws, created_at "
                "FROM theme_forward_ledger WHERE ledger_version=:v ORDER BY anchor_date, theme"),
                {"v": LEDGER_VERSION}).fetchall()
        themes = [{"theme": r[0], "anchor": r[1], "seal_digest": (r[2] or "")[:12],
                   "n_selected": r[3], "n_universe": r[4], "n_random_draws": r[5], "created_at": str(r[6])}
                  for r in rows]
        anchors = sorted({r[1] for r in rows})
        return {"ok": True, "ledger_version": LEDGER_VERSION, "n_rows": len(rows),
                "anchors": anchors, "themes": themes}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# The PRE-REGISTERED evaluation spec, embedded in the sealed artifact so it travels with the data and
# cannot be quietly edited later. The prose companion is docs/forecasting/theme-forward-ledger-preregistration.md.
PRE_REGISTRATION = {
    "committed": "2026-07-28",
    "leak_proof_by_construction": (
        "At anchor=today the forward return is unrealized, so no LLM of any training cutoff can leak it. "
        "This is why FORWARD-ONLY is the only admissible arbiter of SELECTION skill (the cutoff trap was "
        "measured in cutoff_leakage_diagnostic.py; PIT prompting is cosmetic; historical pick-backtests are void)."
    ),
    "primary_metric": (
        "PER THEME, at each matured horizon: (equal-weight LLM-selected basket forward return) MINUS "
        "(mean over the K seeded within-theme RANDOM baskets forward return). The random baskets are drawn from "
        "the INDEPENDENT control universe = currently-listed peers in the SELECTED names' industries (nano/micro "
        "floored) — NOT the LLM's own list — so the control is a genuine 'random theme-exposed name' and cannot "
        "degenerate. Aggregate across themes = the mean of per-theme edges. POSITIVE => the LLM's selection beat "
        "a coin-flip among same-industry peers (real selection skill). ~ZERO => it only comprehended the theme."
    ),
    "secondary_metric": (
        "second_order basket return MINUS already_crowded basket return — the explicit 'non-obvious toll-booth "
        "beats the consensus mega-cap the surface down-ranked' hypothesis (a leading indicator)."
    ),
    "benchmarks": "SPY (cap-weight) and RSP (equal-weight S&P) snapshotted at entry, for market-relative context.",
    "horizons_days": HORIZONS_DAYS,
    "leading_indicators_18mo": [
        "Does the PRIMARY selection edge trend positive (not conclusive at 18mo, but directional)?",
        "Do the second_order names beat the crowded names (SECONDARY metric > 0)?",
        "Is the theme's filing mention-fraction still rising (detector confirms the wave is real)?",
        "Are the pre-registered falsifiers firing or quiet?",
    ],
    "kill_criterion": (
        "If at 18 months the PRIMARY selection edge is NOT positive across themes AND the SECONDARY "
        "(second_order minus crowded) is NOT positive, STOP: the value is purely the comprehension/discovery "
        "surface (a real but modest product win), NOT selection alpha. Do not keep waiting for 5y to rescue it."
    ),
    "verdict_3_5y": (
        "The second-order/LLM-selected basket must beat the within-theme random basket on a survivorship-free, "
        "risk-adjusted basis (net of hygiene) for the selection skill to be REAL. Merely matching 'own the "
        "theme' = no selection edge (still a useful discovery surface, not a picker)."
    ),
    "hard_rules": [
        "NEVER trades or sizes a position — this is a paper measurement record.",
        "Comprehension success (the scorer finding real names) is NEVER sold as selection evidence.",
        "Survivorship-free (sharadar_sep.closeadj); delisted names keep last adj close as terminal value; "
        "every dropped name is logged (no silent survivorship).",
        "Guardrail: before ANY historical LLM eval is proposed, re-run cutoff_leakage_diagnostic.py; "
        "high PIT∩Oracle overlap => the eval leaks => reject it. Only THIS forward ledger counts.",
    ],
}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    if mode == "snapshot":
        print(json.dumps(snapshot(), indent=2, default=str))
    elif mode == "reseal":
        anc = sys.argv[2] if len(sys.argv) > 2 else None
        print(json.dumps(reseal_from_stored(anc), indent=2, default=str))
    elif mode == "score":
        print(json.dumps(score(), indent=2, default=str))
    else:
        print(json.dumps(status(), indent=2, default=str))
