"""theme_emergence_detector — DETERMINISTIC, CUTOFF-SAFE theme-emergence signal from filing text.

RESEARCH-not-advice. NEVER trades. There is NO LLM in the prediction loop, so this detector is
immune to the knowledge-cutoff lookahead trap that makes any LLM historical pick-backtest inadmissible
(see docs/forecasting/multibagger-llm-analyst-and-theme-pod.md §2 + cutoff_leakage_diagnostic.py). The
detector is a pure text-frequency measurement: the model never sees the future because the model is not
involved at all.

THE LOAD-BEARING FIX — NORMALIZE FOR CORPUS GROWTH
--------------------------------------------------
The naive signal ("AI mentions doubled 2022->2025") is a MIRAGE if the filing corpus itself grew (we
ingested more filers). The honest signal is the MENTION-FRACTION:

    fraction(term, year) = (# distinct filers whose filing text mentions the term that year)
                           / (# distinct filers with ANY filing that year)

A rising fraction is real diffusion (a larger *share* of companies talk about the theme); a rising raw
count under a flat fraction is just corpus growth. This is the same class of bug as the micro-cap-shell
multibagger mirage — always sanity-check the mechanism, never the raw count.

PIT SAFETY: `company_docs.published_at` is the SEC filing date (knowledge date), so restricting to
`published_at <= anchor` yields a strictly point-in-time signal. The backtest
(scripts/backtest_theme_emergence.py) shifts the signal strictly BEFORE the forward return window.

CONTRACT: every entry point returns {"ok": bool, ...} and never raises.
"""
from __future__ import annotations

import logging
import os
from datetime import date

log = logging.getLogger(__name__)

THEME_EMERGENCE_ENABLED = os.getenv("THEME_EMERGENCE_ENABLED", "1").lower() in ("1", "true", "yes")
# sections whose text we scan (Item 1 Business is the most theme-descriptive; 1A/7 add color)
DEFAULT_SECTIONS = ["ITEM_1_BUSINESS"]

# Pre-registered term lists per durable theme. Chosen for PRECISION (avoid generic words that match
# unrelated text) and committed here in code BEFORE looking at any forward return — no outcome selection.
# A filing "mentions the theme" if its text contains ANY of the terms (case-insensitive substring).
THEME_TERMS: dict[str, list[str]] = {
    "AI compute infrastructure": [
        "artificial intelligence", "machine learning", "generative ai", "large language model",
        "neural network", "deep learning",
    ],
    "GLP-1 / anti-obesity drugs": [
        "glp-1", "glp1", "semaglutide", "tirzepatide", "anti-obesity", "incretin",
    ],
    "Electrification of the grid": [
        "grid modernization", "electric grid", "electrification", "transmission and distribution",
        "grid infrastructure",
    ],
    "Reshoring / US industrial buildout": [
        "reshoring", "onshoring", "nearshoring", "domestic manufacturing", "chips act",
    ],
    "Cybersecurity": [
        "cybersecurity", "cyber security", "zero trust", "endpoint security", "ransomware",
        "threat detection",
    ],
    "Nuclear & SMR power for datacenters": [
        "small modular reactor", "nuclear power", "nuclear reactor", "uranium",
    ],
    "Defense & Western rearmament": [
        "defense spending", "defense budget", "munitions", "electronic warfare", "missile",
    ],
    "Commercial space economy": [
        "satellite", "space launch", "low earth orbit", "launch vehicle", "space economy",
    ],
    "Water infrastructure & scarcity": [
        "water treatment", "water infrastructure", "water scarcity", "wastewater", "desalination",
    ],
    "Aging demographics & longevity care": [
        "aging population", "longevity", "elderly care", "age-related",
    ],
}


def _like_clause(terms: list[str], col: str = "content") -> tuple[str, dict]:
    """Build an OR of case-insensitive LIKE predicates (portable: ILIKE on PG, LIKE on SQLite)."""
    parts, params = [], {}
    for i, t in enumerate(terms):
        params[f"t{i}"] = f"%{t.lower()}%"
        parts.append(f"LOWER({col}) LIKE :t{i}")
    return "(" + " OR ".join(parts) + ")", params


def mention_fraction_series(
    terms: list[str],
    *,
    sections: list[str] | None = None,
    since_year: int = 2015,
    until: str | None = None,
) -> dict:
    """Per-year corpus-NORMALIZED mention fraction for a term set. Never raises.

    Returns {"ok": bool, "series": [{year, filers, mentioning, fraction}], ...}. `until` (ISO date)
    caps published_at for a point-in-time cut.
    """
    from sqlalchemy import text
    from app.db import get_engine

    sections = sections or DEFAULT_SECTIONS
    if not terms:
        return {"ok": False, "error": "no_terms"}
    like_sql, params = _like_clause(terms)
    params["since"] = f"{since_year}-01-01"
    sec_ph = ",".join(f":s{i}" for i in range(len(sections)))
    for i, s in enumerate(sections):
        params[f"s{i}"] = s
    until_sql = ""
    if until:
        until_sql = "AND published_at <= :until"
        params["until"] = until
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        yr_expr = ("CAST(strftime('%Y', published_at) AS INTEGER)" if is_sqlite
                   else "EXTRACT(YEAR FROM published_at)::int")
        sql = f"""
            WITH per AS (
                SELECT symbol, {yr_expr} AS yr,
                       MAX(CASE WHEN {like_sql} THEN 1 ELSE 0 END) AS hit
                FROM company_docs
                WHERE section IN ({sec_ph}) AND content IS NOT NULL
                  AND published_at >= :since {until_sql}
                GROUP BY symbol, {yr_expr}
            )
            SELECT yr, COUNT(*) AS filers, COALESCE(SUM(hit),0) AS mentioning
            FROM per GROUP BY yr ORDER BY yr
        """
        with eng.connect() as conn:
            rows = conn.execute(text(sql), params).fetchall()
        series = []
        for yr, filers, mentioning in rows:
            filers = int(filers or 0)
            mentioning = int(mentioning or 0)
            series.append({
                "year": int(yr), "filers": filers, "mentioning": mentioning,
                "fraction": round(mentioning / filers, 4) if filers else 0.0,
            })
        return {"ok": True, "series": series, "sections": sections}
    except Exception as e:
        log.warning("mention_fraction_series failed: %s", e)
        return {"ok": False, "error": str(e)}


def emergence_score(series: list[dict], *, min_filers: int = 30) -> dict:
    """Summarize a fraction series into an emergence signal. Never raises.

    `slope` = OLS slope of fraction on year over the years meeting `min_filers` (breadth floor, so thin
    early years don't dominate). `ratio_recent_prior` = latest fraction / mean of the prior 2 years.
    `rising` = slope > 0 AND ratio > 1. All deterministic — no LLM, no lookahead.
    """
    pts = [(p["year"], p["fraction"]) for p in series if p.get("filers", 0) >= min_filers]
    out = {"n_years": len(pts), "min_filers": min_filers}
    if len(pts) < 2:
        return {**out, "slope": None, "ratio_recent_prior": None, "rising": False, "latest_fraction": None}
    xs = [x for x, _ in pts]
    ys = [y for _, y in pts]
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    slope = (sum((x - mx) * (y - my) for x, y in pts) / denom) if denom else 0.0
    latest = ys[-1]
    prior = ys[-3:-1] if len(ys) >= 3 else ys[:-1]
    prior_mean = sum(prior) / len(prior) if prior else 0.0
    ratio = (latest / prior_mean) if prior_mean > 0 else None
    return {
        **out,
        "slope": round(slope, 5),
        "latest_fraction": round(latest, 4),
        "ratio_recent_prior": round(ratio, 3) if ratio is not None else None,
        "rising": bool(slope > 0 and (ratio is None or ratio > 1.0)),
    }


def detect(themes: dict[str, list[str]] | None = None, *, sections: list[str] | None = None,
           since_year: int = 2015, until: str | None = None, min_filers: int = 30) -> dict:
    """Compute the emergence signal for each theme's term set. Deterministic + cutoff-safe. Never raises.

    Returns {"ok": bool, "as_of": ..., "themes": [{theme, series, score}]} ranked by emergence slope.
    """
    if not THEME_EMERGENCE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    themes = themes or THEME_TERMS
    out = []
    for theme, terms in themes.items():
        s = mention_fraction_series(terms, sections=sections, since_year=since_year, until=until)
        if not s.get("ok"):
            out.append({"theme": theme, "ok": False, "error": s.get("error")})
            continue
        score = emergence_score(s["series"], min_filers=min_filers)
        out.append({"theme": theme, "ok": True, "terms": terms, "series": s["series"], "score": score})
    out.sort(key=lambda r: (r.get("score", {}) or {}).get("slope") or -9, reverse=True)
    return {
        "ok": True,
        "as_of": until or date.today().isoformat(),
        "method": "corpus-normalized mention-fraction (no LLM; cutoff-safe)",
        "themes": out,
    }


if __name__ == "__main__":
    import json
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    until = sys.argv[1] if len(sys.argv) > 1 else None
    print(json.dumps(detect(until=until), indent=2, default=str))
