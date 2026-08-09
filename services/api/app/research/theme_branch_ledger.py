# app/research/theme_branch_ledger.py
"""T1 — branch-structured themes: milestone ledger, fundamental claims,
deterministic hype states.

Contract frozen by docs/forecasting/prereg-theme-branches-v1.md (commit
074cdc47). Themes are represented as COMPETING branch theses with dated
falsifiable milestones; authored content (theses, milestones, p_true, LRs)
is frozen at commit time and is NEVER evaluated against history (the
cutoff rule). Fundamental claims and state variables are deterministic
over the Sharadar panels. The sealed selection ledger
(theme_forward_ledger) is neither read for scoring nor amended — only its
committed basket artifact is consumed.

Prod sealing waits for merge; everything here is testable against local
panels and synthetic DBs.

CLI:
  python -m app.research.theme_branch_ledger seal-milestones --db URL
  python -m app.research.theme_branch_ledger resolve --db URL \
      --panel s1.json.gz --ext t1.json.gz [--today YYYY-MM-DD]
  python -m app.research.theme_branch_ledger seal-claims --db URL \
      --artifact A.json --panel s1.json.gz
  python -m app.research.theme_branch_ledger score-claims --db URL \
      --panel s1.json.gz
  python -m app.research.theme_branch_ledger states --panel s1.json.gz \
      --ext t1.json.gz --artifact A.json --fy 2025
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
from collections import defaultdict
from datetime import date

from sqlalchemy import create_engine, text

from ..evals import sector_trajectory as st

MODEL_VERSION = "theme_branch_ledger:v1"
BASE_FY = 2025                      # sealed-basket base fiscal year
HORIZONS = (1, 2, 3)
MIN_BASKET_MATCHED = 5
HYPERSCALERS = ("MSFT", "GOOGL", "AMZN", "META", "ORCL")

# ---------------------------------------------------------------- authored
# Frozen at commit (2026-08-09). Append-only: future themes/branches are new
# dated entries; existing entries are never edited (prereg §1).
BRANCH_SETS: dict[str, dict] = {
    "ai-compute-infrastructure": {
        "artifact_theme": "AI compute infrastructure",
        "declared": "2026-08-09",
        "prior_odds_h1_over_h2": 1.0,
        "branches": {
            "H1_inference_supercycle": {
                "thesis": "Inference demand, sovereign AI programs and "
                          "broadening enterprise adoption sustain the capex "
                          "cycle; supplier revenue keeps converting.",
                "cascade_deltas": [
                    {"industry": "Semiconductors", "dir": +1, "mag": 3, "hop": 1},
                    {"industry": "Software - Infrastructure", "dir": +1, "mag": 2, "hop": 1},
                    {"industry": "Utilities - Regulated Electric", "dir": +1, "mag": 2, "hop": 2},
                    {"industry": "REIT - Specialty", "dir": +1, "mag": 2, "hop": 2},
                    {"industry": "Communication Equipment", "dir": +1, "mag": 1, "hop": 2},
                ],
            },
            "H2_capex_bubble": {
                "thesis": "End-use monetization stalls (the Damodaran view): "
                          "capex-to-revenue conversion deteriorates, "
                          "depreciation stretches, orders roll over.",
                "cascade_deltas": [
                    {"industry": "Semiconductors", "dir": -1, "mag": 3, "hop": 1},
                    {"industry": "Software - Infrastructure", "dir": -1, "mag": 1, "hop": 1},
                    {"industry": "Utilities - Regulated Electric", "dir": -1, "mag": 1, "hop": 3},
                    {"industry": "REIT - Specialty", "dir": -1, "mag": 2, "hop": 2},
                    {"industry": "Internet Content & Information", "dir": +1, "mag": 1, "hop": 2},
                ],
            },
        },
        # Milestones: TRUE favors H1 by lr; FALSE applies 1/lr. p_true is the
        # authored probability, Brier-scored at resolution (prereg §2).
        "milestones": [
            {"id": "ai_m1_capex_fy26",
             "statement": "FY2026 aggregate capex of MSFT/GOOGL/AMZN/META/"
                          "ORCL grows >= +15% YoY",
             "due": "2027-03-31", "p_true": 0.80, "lr_h1": 2.0,
             "resolver": {"kind": "agg_growth", "field": "capex",
                          "tickers": list(HYPERSCALERS), "fy": 2026,
                          "op": ">=", "value": 0.15}},
            {"id": "ai_m2_capex_fy27_nocut",
             "statement": "FY2027 aggregate hyperscaler capex does not "
                          "shrink YoY (growth >= 0%)",
             "due": "2028-03-31", "p_true": 0.60, "lr_h1": 2.5,
             "resolver": {"kind": "agg_growth", "field": "capex",
                          "tickers": list(HYPERSCALERS), "fy": 2027,
                          "op": ">=", "value": 0.0}},
            {"id": "ai_m3_nvda_fy27",
             "statement": "NVDA FY2027 revenue grows >= +20% YoY",
             "due": "2028-04-30", "p_true": 0.55, "lr_h1": 2.0,
             "resolver": {"kind": "agg_growth", "field": "revenue",
                          "tickers": ["NVDA"], "fy": 2027,
                          "op": ">=", "value": 0.20}},
            {"id": "ai_m4_conversion_fy27",
             "statement": "AI basket FY2027 revenue growth >= hyperscaler "
                          "FY2027 capex growth (conversion holds)",
             "due": "2028-06-30", "p_true": 0.45, "lr_h1": 1.5,
             "resolver": {"kind": "basket_conversion", "fy": 2027,
                          "op": ">=", "value": 0.0}},
            {"id": "ai_m5_capex_ocf_fy27",
             "statement": "FY2027 hyperscaler aggregate capex / operating "
                          "cash flow stays <= 0.55 (funding sustainable)",
             "due": "2028-03-31", "p_true": 0.50, "lr_h1": 1.5,
             "resolver": {"kind": "agg_ratio", "num": "capex", "den": "ncfo",
                          "tickers": list(HYPERSCALERS), "fy": 2027,
                          "op": "<=", "value": 0.55}},
            {"id": "ai_m6_ai_revenue_disclosure",
             "statement": ">= 2 of the 5 hyperscalers disclose an "
                          "AI-attributed revenue run-rate above $25B by "
                          "end-2027",
             "due": "2027-12-31", "p_true": 0.50, "lr_h1": 1.8,
             "resolver": {"kind": "manual"}},
            {"id": "ai_m7_no_capex_cut_announce",
             "statement": "No top-5 hyperscaler announces a >20% cut to "
                          "planned datacenter capex before 2027-06-30",
             "due": "2027-06-30", "p_true": 0.70, "lr_h1": 1.6,
             "resolver": {"kind": "manual"}},
        ],
    },
}


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# ------------------------------------------------------------------ tables
def ensure_tables(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else \
        "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS theme_branch_milestones (
          id {pk}, model_version TEXT NOT NULL, theme_slug TEXT NOT NULL,
          milestone_id TEXT NOT NULL, payload_json TEXT NOT NULL,
          content_hash TEXT NOT NULL UNIQUE, status TEXT NOT NULL
          DEFAULT 'open', outcome INTEGER, evidence TEXT, brier REAL,
          sealed_at TEXT NOT NULL, resolved_at TEXT)"""))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS theme_fundamental_claims (
          id {pk}, model_version TEXT NOT NULL, theme_slug TEXT NOT NULL,
          horizon_years INTEGER NOT NULL, base_fy INTEGER NOT NULL,
          payload_json TEXT NOT NULL, content_hash TEXT NOT NULL UNIQUE,
          status TEXT NOT NULL DEFAULT 'open', basket_growth REAL,
          control_growth REAL, hit INTEGER, unscoreable_reason TEXT,
          sealed_at TEXT NOT NULL, resolved_at TEXT)"""))


def _hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# --------------------------------------------------------------- milestones
def seal_milestones(conn, today: str | None = None) -> dict:
    ensure_tables(conn)
    today = today or date.today().isoformat()
    sealed = skipped = 0
    for slug, spec in sorted(BRANCH_SETS.items()):
        for m in spec["milestones"]:
            payload = {"mv": MODEL_VERSION, "theme": slug, **m}
            h = _hash(payload)
            if conn.execute(text(
                    "SELECT 1 FROM theme_branch_milestones "
                    "WHERE content_hash=:h"), {"h": h}).fetchone():
                skipped += 1
                continue
            conn.execute(text(
                "INSERT INTO theme_branch_milestones (model_version, "
                "theme_slug, milestone_id, payload_json, content_hash, "
                "sealed_at) VALUES (:mv, :s, :mid, :pj, :h, :t)"),
                {"mv": MODEL_VERSION, "s": slug, "mid": m["id"],
                 "pj": json.dumps(payload, sort_keys=True), "h": h,
                 "t": today})
            sealed += 1
    conn.commit()
    return {"ok": True, "sealed": sealed, "already_sealed": skipped}


def load_ext_panel(ext_path: str) -> dict[tuple[str, int], dict]:
    """(ticker, FY) -> extended fields (capex, ncfo, fcf, marketcap, ev, ps);
    earliest-filing dedup as in the S1 panel."""
    with gzip.open(ext_path, "rt") as f:
        raw = json.load(f)["sf1_ary_ext"]
    ci = {c: i for i, c in enumerate(raw["cols"])}
    out: dict[tuple[str, int], dict] = {}
    for r in raw["rows"]:
        fy = int(r[ci["reportperiod"]][:4])
        key = (r[ci["ticker"]], fy)
        rec = {k: r[ci[k]] for k in ("datekey", "reportperiod", "capex",
                                     "ncfo", "fcf", "marketcap", "ev", "ps")}
        cur = out.get(key)
        if cur is None or rec["reportperiod"] > cur["reportperiod"] or (
                rec["reportperiod"] == cur["reportperiod"]
                and rec["datekey"] < cur["datekey"]):
            out[key] = rec
    return out


def _agg(ext: dict, fy_map: dict, tickers: list[str], field: str,
         fy: int) -> float | None:
    src = fy_map if field in ("revenue", "opinc") else ext
    vals = [src.get((t, fy), {}).get(field) for t in tickers]
    if any(v is None for v in vals) or not vals:
        return None
    return float(sum(vals))


def _resolve_deterministic(resolver: dict, fy_map: dict, ext: dict,
                           basket: list[str] | None) -> bool | None:
    kind = resolver["kind"]
    ops = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
    if kind == "agg_growth":
        cur = _agg(ext, fy_map, resolver["tickers"], resolver["field"],
                   resolver["fy"])
        prev = _agg(ext, fy_map, resolver["tickers"], resolver["field"],
                    resolver["fy"] - 1)
        if cur is None or prev in (None, 0):
            return None
        # capex is negative in cash-flow convention for some vendors; use abs
        cur, prev = abs(cur), abs(prev)
        if prev == 0:
            return None
        return ops[resolver["op"]](cur / prev - 1.0, resolver["value"])
    if kind == "agg_ratio":
        num = _agg(ext, fy_map, resolver["tickers"], resolver["num"],
                   resolver["fy"])
        den = _agg(ext, fy_map, resolver["tickers"], resolver["den"],
                   resolver["fy"])
        if num is None or den in (None, 0):
            return None
        return ops[resolver["op"]](abs(num) / abs(den), resolver["value"])
    if kind == "basket_conversion":
        if not basket:
            return None
        fy = resolver["fy"]
        br0 = _agg(ext, fy_map, basket, "revenue", fy - 1)
        br1 = _agg(ext, fy_map, basket, "revenue", fy)
        hc0 = _agg(ext, fy_map, list(HYPERSCALERS), "capex", fy - 1)
        hc1 = _agg(ext, fy_map, list(HYPERSCALERS), "capex", fy)
        if None in (br0, br1, hc0, hc1) or 0 in (br0, hc0):
            return None
        return ops[resolver["op"]](
            (br1 / br0 - 1.0) - (abs(hc1) / abs(hc0) - 1.0),
            resolver["value"])
    return None                                     # manual


def resolve_milestones(conn, panel_path: str, ext_path: str,
                       today: str | None = None,
                       manual: dict[str, tuple[bool, str]] | None = None,
                       baskets: dict[str, list[str]] | None = None) -> dict:
    """Resolve due milestones: deterministic via the panels; manual via the
    provided {milestone_id: (outcome, evidence)} dict."""
    ensure_tables(conn)
    today = today or date.today().isoformat()
    manual = manual or {}
    raw = st.load_panel(panel_path)
    fy_all = st.firm_years(raw)   # revenue/opinc per (ticker, FY)
    ext = load_ext_panel(ext_path)
    resolved = 0
    rows = conn.execute(text(
        "SELECT id, theme_slug, milestone_id, payload_json "
        "FROM theme_branch_milestones WHERE status='open'")).fetchall()
    for rid, slug, mid, pj in rows:
        m = json.loads(pj)
        if m["due"] > today:
            continue
        outcome = evidence = None
        if m["resolver"]["kind"] == "manual":
            if mid in manual:
                outcome, evidence = manual[mid]
                evidence = f"manual: {evidence}"
        else:
            basket = (baskets or {}).get(slug)
            det = _resolve_deterministic(m["resolver"], fy_all, ext, basket)
            if det is not None:
                outcome, evidence = det, f"deterministic: {json.dumps(m['resolver'])}"
        if outcome is None:
            continue
        brier = (m["p_true"] - (1.0 if outcome else 0.0)) ** 2
        conn.execute(text(
            "UPDATE theme_branch_milestones SET status='resolved', "
            "outcome=:o, evidence=:e, brier=:b, resolved_at=:t WHERE id=:id"),
            {"o": int(outcome), "e": evidence, "b": brier, "t": today,
             "id": rid})
        resolved += 1
    conn.commit()
    return {"ok": True, "resolved": resolved}


def branch_probs(conn, theme_slug: str) -> dict:
    """Derived, monitor-grade (prereg §2): odds updated by LRs of resolved
    milestones; never consumed by any gate."""
    spec = BRANCH_SETS[theme_slug]
    lr_by_id = {m["id"]: m["lr_h1"] for m in spec["milestones"]}
    odds = float(spec["prior_odds_h1_over_h2"])
    rows = conn.execute(text(
        "SELECT milestone_id, outcome FROM theme_branch_milestones "
        "WHERE theme_slug=:s AND status='resolved'"),
        {"s": theme_slug}).fetchall()
    for mid, outcome in rows:
        lr = lr_by_id.get(str(mid))
        if lr:
            odds *= lr if outcome else 1.0 / lr
    names = list(spec["branches"])
    return {"odds_h1_over_h2": odds, "p_h1": odds / (1 + odds),
            "branches": names, "n_resolved": len(rows),
            "grade": "monitor_only_never_gates"}


# -------------------------------------------------------- fundamental claims
def load_baskets(artifact_path: str) -> dict[str, list[str]]:
    with open(artifact_path) as f:
        a = json.load(f)
    return {slugify(t["theme"]): sorted(t["baskets"]["llm_selected"])
            for t in a["themes"]}


def seal_fund_claims(conn, artifact_path: str, panel_path: str,
                     today: str | None = None) -> dict:
    ensure_tables(conn)
    today = today or date.today().isoformat()
    baskets = load_baskets(artifact_path)
    panel = st.Panel(st.load_panel(panel_path))
    sealed = skipped = 0
    for slug, tickers in sorted(baskets.items()):
        inds = sorted({panel.ind_of[t] for t in tickers if t in panel.ind_of})
        for h in HORIZONS:
            payload = {"mv": MODEL_VERSION, "theme": slug, "h": h,
                       "base_fy": BASE_FY, "basket": tickers,
                       "control": {"rule": "industry_peers_usd_50m_ex_basket",
                                   "industries": inds},
                       "claim": "basket matched-set revenue growth exceeds "
                                "control-pool matched-set growth"}
            hsh = _hash(payload)
            if conn.execute(text(
                    "SELECT 1 FROM theme_fundamental_claims "
                    "WHERE content_hash=:h"), {"h": hsh}).fetchone():
                skipped += 1
                continue
            conn.execute(text(
                "INSERT INTO theme_fundamental_claims (model_version, "
                "theme_slug, horizon_years, base_fy, payload_json, "
                "content_hash, sealed_at) VALUES (:mv, :s, :h, :b, :pj, "
                ":ch, :t)"),
                {"mv": MODEL_VERSION, "s": slug, "h": h, "b": BASE_FY,
                 "pj": json.dumps(payload, sort_keys=True), "ch": hsh,
                 "t": today})
            sealed += 1
    conn.commit()
    return {"ok": True, "sealed": sealed, "already_sealed": skipped}


def _pool_growth(panel: st.Panel, tickers: set[str], y0: int, h: int) -> tuple | None:
    a = {t: panel.fy[(t, y0)] for t in tickers if (t, y0) in panel.fy
         and panel.fy[(t, y0)]["revenue"] >= st.REV_FLOOR}
    b = {t: panel.fy[(t, y0 + h)] for t in tickers if (t, y0 + h) in panel.fy}
    common = sorted(set(a) & set(b))
    if len(common) < MIN_BASKET_MATCHED:
        return None
    stx = st.matched_stats([a[t] for t in common], [b[t] for t in common], h)
    return (stx["G"], len(common)) if stx else None


def score_fund_claims(conn, panel_path: str, today: str | None = None) -> dict:
    ensure_tables(conn)
    today = today or date.today().isoformat()
    panel = st.Panel(st.load_panel(panel_path))
    by_ind: dict[str, set[str]] = defaultdict(set)
    for (t, _y) in panel.fy:
        ind = panel.ind_of.get(t)
        if ind:
            by_ind[ind].add(t)
    rows = conn.execute(text(
        "SELECT id, payload_json FROM theme_fundamental_claims "
        "WHERE status='open'")).fetchall()
    scored = 0
    for rid, pj in rows:
        p = json.loads(pj)
        h, base = p["h"], p["base_fy"]
        if base + h > int(today[:4]):            # outcome FY not yet elapsed
            continue
        basket = set(p["basket"])
        control = set().union(*[by_ind.get(i, set())
                                for i in p["control"]["industries"]]) - basket
        bg = _pool_growth(panel, basket, base, h)
        cg = _pool_growth(panel, control, base, h)
        if bg is None or cg is None:
            conn.execute(text(
                "UPDATE theme_fundamental_claims SET status='unscoreable', "
                "unscoreable_reason=:r, resolved_at=:t WHERE id=:id"),
                {"r": "matched set below floor or outcome FY missing",
                 "t": today, "id": rid})
        else:
            conn.execute(text(
                "UPDATE theme_fundamental_claims SET status='resolved', "
                "basket_growth=:bg, control_growth=:cg, hit=:hit, "
                "resolved_at=:t WHERE id=:id"),
                {"bg": bg[0], "cg": cg[0], "hit": int(bg[0] > cg[0]),
                 "t": today, "id": rid})
        scored += 1
    conn.commit()
    return {"ok": True, "claims_scored": scored}


# ------------------------------------------------------------------- states
def compute_states(panel_path: str, ext_path: str, artifact_path: str,
                   fy: int) -> dict:
    """Deterministic monitor-grade hype states per theme at fiscal year fy
    (prereg §4 definitions)."""
    raw = st.load_panel(panel_path)
    panel = st.Panel(raw)
    ext = load_ext_panel(ext_path)
    baskets = load_baskets(artifact_path)

    def med_ps(tickers: set[str]) -> float | None:
        vals = [ext[(t, fy)]["ps"] for t in tickers if (t, fy) in ext
                and ext[(t, fy)].get("ps") is not None
                and 0 < ext[(t, fy)]["ps"] < 200]
        if len(vals) < 5:
            return None
        vals.sort()
        return float(vals[len(vals) // 2])

    by_ind: dict[str, set[str]] = defaultdict(set)
    for (t, _y) in panel.fy:
        ind = panel.ind_of.get(t)
        if ind:
            by_ind[ind].add(t)
    out = {}
    for slug, tickers in sorted(baskets.items()):
        bset = set(tickers)
        inds = {panel.ind_of[t] for t in tickers if t in panel.ind_of}
        control = set().union(*[by_ind.get(i, set()) for i in inds]) - bset

        def agg(field: str, year: int, tk=bset) -> float | None:
            src = panel.fy if field in ("revenue", "opinc") else ext
            vals = [src.get((t, year), {}).get(field) for t in tk]
            vals = [v for v in vals if v is not None]
            return float(sum(abs(v) for v in vals)) if len(vals) >= 5 else None

        cx1, cx0 = agg("capex", fy), agg("capex", fy - 1)
        cx_m1 = agg("capex", fy - 2)
        rv1, rv0 = agg("revenue", fy), agg("revenue", fy - 1)
        ocf = agg("ncfo", fy)
        bps, cps = med_ps(bset), med_ps(control)
        entry = {
            "capex_growth": (cx1 / cx0 - 1) if cx1 and cx0 else None,
            "capex_to_ocf": (cx1 / ocf) if cx1 and ocf else None,
            "rev_growth": (rv1 / rv0 - 1) if rv1 and rv0 else None,
            "valuation_spread_ps": (bps - cps) if bps is not None
            and cps is not None else None,
        }
        prior_capex_g = (cx0 / cx_m1 - 1) if cx0 and cx_m1 else None
        entry["capex_conversion"] = (
            entry["rev_growth"] - prior_capex_g
            if entry["rev_growth"] is not None and prior_capex_g is not None
            else None)
        out[slug] = entry
    return {"fy": fy, "grade": "monitor_only_never_gates", "themes": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["seal-milestones", "resolve",
                                       "seal-claims", "score-claims",
                                       "states", "status"])
    ap.add_argument("--db")
    ap.add_argument("--panel")
    ap.add_argument("--ext")
    ap.add_argument("--artifact")
    ap.add_argument("--fy", type=int, default=BASE_FY)
    ap.add_argument("--today")
    a = ap.parse_args()
    if a.action == "states":
        print(json.dumps(compute_states(a.panel, a.ext, a.artifact, a.fy),
                         indent=1, default=float))
        return
    eng = create_engine(a.db if "://" in a.db else f"sqlite:///{a.db}")
    with eng.connect() as conn:
        if a.action == "seal-milestones":
            print(json.dumps(seal_milestones(conn, today=a.today)))
        elif a.action == "resolve":
            baskets = load_baskets(a.artifact) if a.artifact else None
            print(json.dumps(resolve_milestones(
                conn, a.panel, a.ext, today=a.today, baskets=baskets)))
        elif a.action == "seal-claims":
            print(json.dumps(seal_fund_claims(conn, a.artifact, a.panel,
                                              today=a.today)))
        elif a.action == "score-claims":
            print(json.dumps(score_fund_claims(conn, a.panel, today=a.today)))
        else:
            rows = conn.execute(text(
                "SELECT 'milestones' AS k, status, COUNT(*) FROM "
                "theme_branch_milestones GROUP BY status UNION ALL "
                "SELECT 'claims', status, COUNT(*) FROM "
                "theme_fundamental_claims GROUP BY status")).fetchall()
            print(json.dumps([[str(x) for x in r] for r in rows]))


if __name__ == "__main__":
    main()
