"""theme_engine — PRODUCTIONIZED comprehension-discovery surface (the honest, deployable half).

RESEARCH-not-advice. NEVER trades or sizes a position. This engine maps a durable secular THEME to
its value chain: the exposed pure-plays, the NON-OBVIOUS second-order "picks & shovels", the crowded/
priced-in names to DOWN-rank, the mechanism for each, and the falsifiers — a *list to examine*, not a
recommendation. A human forms the conviction.

WHY THIS IS THE HALF WE CAN SHIP (see docs/forecasting/multibagger-llm-analyst-and-theme-pod.md)
------------------------------------------------------------------------------------------------
The multibagger STOCK-SELECTION problem is contaminated by the LLM knowledge-cutoff trap (measured in
`cutoff_leakage_diagnostic.py`) — any historical LLM pick-backtest is inadmissible. But mapping a theme
to its value chain is a PRESENT-TENSE COMPREHENSION task the model is *supposed* to be good at, and it is
VALIDATABLE TODAY against checkable ground truth. So this engine ships now; the *selection/timing* claim
accrues separately on the forward-only `theme_forward_ledger`.

THE VERIFICATION GATE (mandatory — this is what makes the output trustworthy)
  (a) grounding / symbol-resolution vs `sharadar_tickers` — resolves every named ticker to a REAL,
      currently-listed symbol, incl. the ~18% name<->ticker misses (EATON->ETN, TSMC->TSM). Unresolved
      names are DROPPED (precision over coverage), never surfaced.
  (b) mechanism-error filter — a cheap batched Haiku fact-check of each claimed mechanism against the
      company's REAL sector/industry (catches EME=EMCOR-construction-NOT-optics, ARE=life-sci-REIT-NOT-fab).
      WRONG names are filtered out of the surfaced set; UNSURE names are surfaced but flagged for review.
Never surface an unverified pick. Inspect PICKS, not just aggregates.

Both gate helpers + the curated theme catalog are reused verbatim from `research.theme_forward_ledger`
(the sealed forward track) so the deployed surface and the forward ledger share ONE grounding definition.

CONTRACT
  run_theme_analysis(theme, description=None, *, force=False) -> {"ok": bool, ...}   # never raises
  get_theme_analysis(theme) -> dict | None                                            # cached read, never raises
  list_themes() -> {"ok": bool, "themes": [...]}                                      # catalog + freshness
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger(__name__)

# ---- env gates (safe defaults) -------------------------------------------------------------------
THEME_ENGINE_ENABLED = os.getenv("THEME_ENGINE_ENABLED", "0").lower() in ("1", "true", "yes")
THEME_ENGINE_CACHE_DAYS = int(os.getenv("THEME_ENGINE_CACHE_DAYS", "30"))
THEME_ENGINE_MODEL = os.getenv("THEME_SCORER_MODEL", "claude-haiku-4-5")
# WRONG-mechanism names are hidden from the surfaced set by default (never surface an unverified pick).
THEME_ENGINE_HIDE_WRONG = os.getenv("THEME_ENGINE_HIDE_WRONG", "1").lower() in ("1", "true", "yes")


def _slug(theme: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (theme or "").strip().lower()).strip("-")[:80]


def curated_themes() -> list[tuple[str, str]]:
    """The fixed panel of durable secular themes (reused from the sealed forward ledger)."""
    try:
        from app.research.theme_forward_ledger import THEMES
        return list(THEMES)
    except Exception:  # pragma: no cover - fallback if research module missing
        return [
            ("AI compute infrastructure",
             "Training + inference demand for accelerated computing, from silicon to power."),
            ("GLP-1 / anti-obesity drugs",
             "Metabolic-disease drugs; who beyond the two drug makers benefits."),
        ]


# ==================================================================================================
# core: score one theme, run the verification gate, assemble a surfaceable payload
# ==================================================================================================
def _mktcap_revenue(conn, tickers: list[str]) -> dict:
    """{ticker: {marketcap_m, revenue_m}} from the latest sharadar_sf1 ART row. Never raises."""
    from sqlalchemy import bindparam, text

    tickers = sorted({t for t in tickers if t})
    if not tickers:
        return {}
    try:
        is_sqlite = conn.engine.dialect.name == "sqlite"
        if is_sqlite:
            stmt = text(
                "SELECT s.ticker, s.marketcap, s.revenue FROM sharadar_sf1 s "
                "JOIN (SELECT ticker, MAX(datekey) md FROM sharadar_sf1 "
                "      WHERE ticker IN :t AND dimension='ART' GROUP BY ticker) m "
                "ON s.ticker=m.ticker AND s.datekey=m.md"
            ).bindparams(bindparam("t", expanding=True))
            rows = conn.execute(stmt, {"t": tickers}).fetchall()
        else:
            rows = conn.execute(
                text("SELECT DISTINCT ON (ticker) ticker, marketcap, revenue FROM sharadar_sf1 "
                     "WHERE ticker = ANY(:t) AND dimension='ART' ORDER BY ticker, datekey DESC"),
                {"t": tickers},
            ).fetchall()
        return {
            str(r[0]): {
                "marketcap_m": round(float(r[1]) / 1e6) if r[1] else None,
                "revenue_m": round(float(r[2]) / 1e6) if r[2] else None,
            }
            for r in rows
        }
    except Exception as e:
        log.warning("_mktcap_revenue failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {}


def _assemble(raw: dict, verify_model: str | None) -> dict:
    """Run the verification gate over one raw score_theme() output and return a surfaceable payload.

    Adds, per named company: resolved_ticker, ticker_corrected (name<->ticker fix), sector/industry,
    marketcap_m/revenue_m, mechanism_verdict (OK|WRONG|UNSURE), mechanism_note, and `surfaced` (bool).
    Never raises.
    """
    from app.db import get_engine
    from app.research.theme_forward_ledger import _resolve_symbols, _verify_mechanisms

    pure = list(raw.get("pure_play") or [])
    second = list(raw.get("second_order") or [])
    crowded_in = [str(t).strip().upper() for t in (raw.get("already_crowded") or []) if str(t).strip()]

    # 1) collect every named (ticker, name) for symbol resolution
    named = []
    for item in pure + second:
        named.append({"ticker": (item.get("ticker") or "").strip().upper(),
                      "name": item.get("name") or ""})
    for t in crowded_in:
        named.append({"ticker": t, "name": ""})

    eng = get_engine()
    resolved_map: dict = {}
    meta: dict = {}
    dropped: list = []
    with eng.connect() as conn:
        res = _resolve_symbols(conn, named)
        resolved_map = res.get("resolved") or {}
        meta = res.get("meta") or {}
        dropped = res.get("dropped") or []

        # 2) mechanism fact-check for the resolved pure/second names (batched, one Haiku call)
        verify_items = []
        for item in pure + second:
            orig = (item.get("ticker") or "").strip().upper()
            final = resolved_map.get(orig)
            if not final:
                continue
            m = meta.get(final, {})
            verify_items.append({
                "ticker": final,
                "claimed_name": item.get("name") or m.get("name"),
                "role": item.get("purity_band") or item.get("hop") or "",
                "mechanism": item.get("mechanism") or item.get("causal_chain") or "",
                "sector": m.get("sector"),
                "industry": m.get("industry"),
            })
        checks = _verify_mechanisms(verify_items, raw.get("_theme") or raw.get("theme") or "",
                                    model=verify_model)

        # 3) fundamentals for sizing / human sanity-check
        fin = _mktcap_revenue(conn, list(resolved_map.values()))

    def _decorate(item: dict) -> dict:
        orig = (item.get("ticker") or "").strip().upper()
        final = resolved_map.get(orig)
        out = dict(item)
        out["input_ticker"] = orig
        if not final:
            out["resolved_ticker"] = None
            out["surfaced"] = False
            out["verification"] = {"resolved": False, "reason": "unresolved_symbol"}
            return out
        m = meta.get(final, {})
        chk = checks.get(final, {})
        verdict = (chk.get("verdict") or "UNSURE").upper()
        out["resolved_ticker"] = final
        out["ticker_corrected"] = final != orig
        out["sector"] = m.get("sector")
        out["industry"] = m.get("industry")
        out["marketcap_m"] = fin.get(final, {}).get("marketcap_m")
        out["revenue_m"] = fin.get(final, {}).get("revenue_m")
        out["mechanism_verdict"] = verdict
        out["mechanism_note"] = chk.get("reason") or ""
        surfaced = True
        if verdict == "WRONG" and THEME_ENGINE_HIDE_WRONG:
            surfaced = False
        out["surfaced"] = surfaced
        out["verification"] = {
            "resolved": True,
            "resolution": m.get("resolution"),
            "mechanism_verdict": verdict,
        }
        return out

    pure_out = [_decorate(x) for x in pure]
    second_out = [_decorate(x) for x in second]

    # crowded → resolved tickers only (down-rank list). Keep only those that resolve.
    crowded_out = []
    for t in crowded_in:
        final = resolved_map.get(t)
        if final:
            m = meta.get(final, {})
            crowded_out.append({"ticker": final, "name": m.get("name"),
                                "sector": m.get("sector"), "industry": m.get("industry")})

    n_all = len(pure_out) + len(second_out)
    n_surfaced = sum(1 for x in pure_out + second_out if x.get("surfaced"))
    n_wrong = sum(1 for x in pure_out + second_out if x.get("mechanism_verdict") == "WRONG")
    n_dropped = sum(1 for x in pure_out + second_out if not x.get("resolved_ticker"))

    return {
        "theme": raw.get("_theme") or raw.get("theme"),
        "one_line_thesis": raw.get("one_line_thesis"),
        "pure_play": pure_out,
        "second_order": second_out,
        "already_crowded": crowded_out,
        "falsifiers": list(raw.get("falsifiers") or []),
        "verification": {
            "checked": n_all,
            "surfaced": n_surfaced,
            "dropped_unresolved": n_dropped,
            "mechanism_wrong": n_wrong,
            "hallucination_rate": round(n_dropped / max(1, n_all), 3),
            "mechanism_wrong_rate": round(n_wrong / max(1, n_all), 3),
            "dropped": dropped,
            "gate": "symbol_resolution + mechanism_fact_check",
        },
        "model": raw.get("_model"),
    }


# ==================================================================================================
# persistence (upsert by theme_slug + as_of month)
# ==================================================================================================
def _persist(analysis: dict, description: str | None) -> None:
    from sqlalchemy import text
    from app.db import get_engine

    theme = analysis.get("theme") or ""
    slug = _slug(theme)
    as_of = date.today().replace(day=1).isoformat()  # month bucket
    v = analysis.get("verification") or {}
    payload = json.dumps(analysis, default=str)
    row = {
        "slug": slug, "theme": theme, "description": description, "as_of": as_of,
        "model": analysis.get("model"), "thesis": analysis.get("one_line_thesis"),
        "n_pure": len(analysis.get("pure_play") or []),
        "n_second": len(analysis.get("second_order") or []),
        "n_surfaced": v.get("surfaced") or 0, "n_dropped": v.get("dropped_unresolved") or 0,
        "hrate": v.get("hallucination_rate"), "mrate": v.get("mechanism_wrong_rate"),
        "payload": payload,
    }
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        with eng.connect() as conn:
            # portable upsert: delete-then-insert on the unique (slug, as_of) key
            conn.execute(text("DELETE FROM theme_exposure_analyses WHERE theme_slug=:slug AND as_of=:as_of"),
                         {"slug": slug, "as_of": as_of})
            conn.execute(text(
                "INSERT INTO theme_exposure_analyses "
                "(theme_slug, theme, description, as_of, model, one_line_thesis, n_pure, n_second, "
                " n_surfaced, n_dropped, hallucination_rate, mechanism_wrong_rate, payload_json) "
                "VALUES (:slug,:theme,:description,:as_of,:model,:thesis,:n_pure,:n_second,"
                " :n_surfaced,:n_dropped,:hrate,:mrate,:payload)"
            ), row)
            conn.commit()
    except Exception as e:
        log.warning("theme_engine._persist(%s) failed: %s", slug, e)


def get_theme_analysis(theme: str, *, max_age_days: int | None = None) -> dict | None:
    """Latest persisted analysis for a theme within the cache window. Never raises. Returns None if none."""
    from sqlalchemy import text
    from app.db import get_engine

    slug = _slug(theme)
    max_age = THEME_ENGINE_CACHE_DAYS if max_age_days is None else max_age_days
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT payload_json, created_at, as_of FROM theme_exposure_analyses "
                "WHERE theme_slug=:slug ORDER BY created_at DESC LIMIT 1"
            ), {"slug": slug}).fetchone()
        if not row:
            return None
        payload = row[0]
        data = payload if isinstance(payload, dict) else json.loads(payload or "{}")
        # freshness: prefer created_at, fall back to as_of month
        created = row[1]
        fresh = True
        try:
            if isinstance(created, str):
                created_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
            else:
                created_dt = created
            if created_dt is not None:
                if created_dt.tzinfo is None:
                    created_dt = created_dt.replace(tzinfo=timezone.utc)
                fresh = (datetime.now(timezone.utc) - created_dt) <= timedelta(days=max_age)
        except Exception:
            fresh = True
        data["_cached"] = True
        data["_as_of"] = str(row[2])
        data["_fresh"] = fresh
        return data
    except Exception as e:
        log.warning("get_theme_analysis(%s) failed: %s", slug, e)
        return None


def run_theme_analysis(theme: str, description: str | None = None, *,
                       force: bool = False, model: str | None = None) -> dict:
    """Score + verify + persist one theme. Serves cache unless force. Never raises; returns {"ok": bool,...}."""
    if not THEME_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled", "theme": theme}
    if not theme or not theme.strip():
        return {"ok": False, "error": "empty_theme"}
    try:
        if not force:
            cached = get_theme_analysis(theme)
            if cached and cached.get("_fresh"):
                return {"ok": True, "cached": True, **cached}

        from app.research.theme_exposure_scorer import score_theme
        raw = score_theme(theme, description, model=model or THEME_ENGINE_MODEL)
        if not raw.get("ok"):
            # LLM failed — fall back to any stale cache rather than erroring the surface
            stale = get_theme_analysis(theme, max_age_days=3650)
            if stale:
                return {"ok": True, "cached": True, "stale": True, **stale}
            return {"ok": False, "error": raw.get("error") or "scorer_failed", "theme": theme}

        analysis = _assemble(raw, verify_model=model or THEME_ENGINE_MODEL)
        _persist(analysis, description)
        return {"ok": True, "cached": False, "as_of": date.today().isoformat(), **analysis}
    except Exception as e:  # never raise
        log.exception("run_theme_analysis(%s) failed: %s", theme, e)
        return {"ok": False, "error": str(e), "theme": theme}


def list_themes() -> dict:
    """Curated catalog + per-theme freshness/summary from persisted analyses. Never raises."""
    if not THEME_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled", "themes": []}
    from sqlalchemy import text
    from app.db import get_engine

    catalog = curated_themes()
    summary: dict = {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT theme_slug, MAX(as_of) as_of, MAX(created_at) created_at "
                "FROM theme_exposure_analyses GROUP BY theme_slug"
            )).fetchall()
        for r in rows:
            summary[str(r[0])] = {"as_of": str(r[1]), "last_run": str(r[2])}
    except Exception as e:
        log.warning("list_themes summary failed: %s", e)

    themes = []
    for theme, desc in catalog:
        slug = _slug(theme)
        themes.append({
            "slug": slug,
            "theme": theme,
            "description": desc,
            "cached": slug in summary,
            **(summary.get(slug) or {}),
        })
    return {"ok": True, "themes": themes, "disclaimer": (
        "Research, not advice. These are themes and companies to EXAMINE — not recommendations to buy. "
        "Baskets, not single names. Crowded/priced-in names are down-ranked. A human forms the conviction."
    )}


# ==================================================================================================
# batch runner / CLI
# ==================================================================================================
def refresh_all(*, force: bool = False, model: str | None = None) -> dict:
    """Score every curated theme (scheduler/CLI). Never raises."""
    if not THEME_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    out = []
    for theme, desc in curated_themes():
        r = run_theme_analysis(theme, desc, force=force, model=model)
        out.append({"theme": theme, "ok": r.get("ok"), "cached": r.get("cached"),
                    "surfaced": (r.get("verification") or {}).get("surfaced")})
    return {"ok": True, "count": len(out), "results": out}


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    mode = sys.argv[1] if len(sys.argv) > 1 else "list"
    if mode == "score":
        theme = sys.argv[2] if len(sys.argv) > 2 else "AI compute infrastructure"
        print(json.dumps(run_theme_analysis(theme, force=True), indent=2, default=str))
    elif mode == "refresh":
        print(json.dumps(refresh_all(force=True), indent=2, default=str))
    else:
        print(json.dumps(list_themes(), indent=2, default=str))
