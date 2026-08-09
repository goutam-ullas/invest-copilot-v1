# app/research/industry_outlook_ledger.py
"""Write-once forward ledger for industry_outlook's quarterly 3y claims.

Contract frozen by docs/forecasting/prereg-sector-trajectory-v1.md §9 (commit
49b42eb9, before any scoring). `industry_outlook` already emits genuine
forward claims (demand_growth_12m / demand_growth_3y / margin_direction)
quarterly — and nothing resolves them. This module seals each (as_of_date,
industry) claim content-hashed and write-once, then scores it at maturity
against the realized industry-pool outcome from the SAME panel machinery as
the S1 validation (app/evals/sector_trajectory), with the S1-measured nulls
(climatology + persistence) as controls. Per result-sector-trajectory-v1,
climatology is a MEASURED hard null: even shrunk persistence failed to beat
it — an LLM claim that does would be a genuine finding.

Pattern: theme_forward_ledger — self-bootstrapping research table (no
migration), sha256 seal digest, CLI seal / score / status. This phase builds
and tests the machinery only; sealing prod vintages waits for merge.

CLI:
  python -m app.research.industry_outlook_ledger seal   --db URL
  python -m app.research.industry_outlook_ledger score  --db URL --panel P.json.gz
  python -m app.research.industry_outlook_ledger status --db URL
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, timedelta

from sqlalchemy import create_engine, text

from ..evals import sector_trajectory as st

MODEL_VERSION = "industry_outlook_ledger:v1"
# maturity gates: 12m claim needs FY+1 filings (~15mo); 3y needs FY+3 (~39mo)
MATURITY_12M_DAYS = 455
MATURITY_3Y_DAYS = 1185
MARGIN_DIR_MAP = {"expanding": "expand", "stable": "flat",
                  "compressing": "contract"}

# Committed once, 2026-08-09, BEFORE any scoring (prereg §9): claim-industry
# (GICS-group style strings used by industry_outlook) -> Sharadar industries.
# Unmapped claims are sealed but marked unscoreable-with-reason.
INDUSTRY_MAP: dict[str, list[str]] = {
    "Semiconductors & Semiconductor Equipment": [
        "Semiconductors", "Semiconductor Equipment & Materials"],
    "Software & Services": [
        "Software - Application", "Software - Infrastructure",
        "Information Technology Services"],
    "Technology Hardware & Equipment": [
        "Computer Hardware", "Communication Equipment",
        "Electronic Components", "Scientific & Technical Instruments"],
    "Pharmaceuticals, Biotechnology & Life Sciences": [
        "Drug Manufacturers - General",
        "Drug Manufacturers - Specialty & Generic", "Biotechnology",
        "Diagnostics & Research"],
    "Health Care Equipment & Services": [
        "Medical Devices", "Medical Instruments & Supplies",
        "Medical Care Facilities", "Health Information Services"],
    "Energy": ["Oil & Gas E&P", "Oil & Gas Integrated",
               "Oil & Gas Midstream", "Oil & Gas Equipment & Services",
               "Oil & Gas Refining & Marketing"],
    "Materials": ["Specialty Chemicals", "Chemicals", "Steel", "Copper",
                  "Gold", "Building Materials", "Agricultural Inputs"],
    "Capital Goods": ["Specialty Industrial Machinery",
                      "Aerospace & Defense", "Engineering & Construction",
                      "Farm & Heavy Construction Machinery",
                      "Electrical Equipment & Parts"],
    "Transportation": ["Railroads", "Trucking", "Airlines",
                       "Integrated Freight & Logistics", "Marine Shipping"],
    "Automobiles & Components": ["Auto Manufacturers", "Auto Parts"],
    "Consumer Durables & Apparel": ["Apparel Retail",
                                    "Apparel Manufacturing",
                                    "Footwear & Accessories",
                                    "Furnishings, Fixtures & Appliances",
                                    "Residential Construction"],
    "Consumer Services": ["Restaurants", "Lodging", "Resorts & Casinos",
                          "Leisure", "Travel Services"],
    "Retailing": ["Internet Retail", "Specialty Retail",
                  "Department Stores", "Home Improvement Retail"],
    "Food, Beverage & Tobacco": ["Packaged Foods",
                                 "Beverages - Non-Alcoholic",
                                 "Beverages - Brewers",
                                 "Beverages - Wineries & Distilleries",
                                 "Confectioners", "Tobacco", "Farm Products"],
    "Household & Personal Products": ["Household & Personal Products"],
    "Food & Staples Retailing": ["Grocery Stores", "Discount Stores",
                                 "Food Distribution"],
    "Media & Entertainment": ["Entertainment", "Electronic Gaming & Multimedia",
                              "Broadcasting", "Advertising Agencies",
                              "Internet Content & Information"],
    "Telecommunication Services": ["Telecom Services"],
    "Banks": ["Banks - Regional", "Banks - Diversified"],
    "Insurance": ["Insurance - Property & Casualty", "Insurance - Life",
                  "Insurance - Diversified", "Insurance - Specialty",
                  "Insurance Brokers", "Insurance - Reinsurance"],
    "Diversified Financials": ["Asset Management", "Capital Markets",
                               "Credit Services",
                               "Financial Data & Stock Exchanges"],
    "Utilities": ["Utilities - Regulated Electric",
                  "Utilities - Regulated Gas", "Utilities - Diversified",
                  "Utilities - Renewable", "Utilities - Regulated Water"],
    "Real Estate": ["REIT - Diversified", "REIT - Industrial",
                    "REIT - Office", "REIT - Residential", "REIT - Retail",
                    "REIT - Specialty", "Real Estate Services"],
    "Commercial & Professional Services": ["Specialty Business Services",
                                           "Consulting Services",
                                           "Staffing & Employment Services",
                                           "Waste Management",
                                           "Security & Protection Services"],
}

_CLAIM_COLS = ("demand_growth_12m", "demand_growth_3y", "margin_direction",
               "demand_supply_balance", "confidence_score")


def ensure_table(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else \
        "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS industry_outlook_ledger (
          id            {pk},
          model_version TEXT NOT NULL,
          as_of_date    TEXT NOT NULL,
          industry      TEXT NOT NULL,
          claim_json    TEXT NOT NULL,
          content_hash  TEXT NOT NULL UNIQUE,
          mapped_json   TEXT,
          status        TEXT NOT NULL DEFAULT 'open',
          unscoreable_reason TEXT,
          sealed_at     TEXT NOT NULL,
          mature_12m    TEXT,
          mature_3y     TEXT,
          scored_12m_json TEXT,
          scored_3y_json  TEXT
        )"""))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_iol_status "
        "ON industry_outlook_ledger(status, as_of_date)"))


def _canonical(as_of: str, industry: str, claim: dict) -> str:
    return json.dumps({"model_version": MODEL_VERSION, "as_of": as_of,
                       "industry": industry, "claim": claim},
                      sort_keys=True, separators=(",", ":"))


def seal(conn, today: str | None = None) -> dict:
    """Seal every (as_of_date, industry) claim not already in the ledger.
    Write-once: content-hash unique, ON CONFLICT do nothing."""
    ensure_table(conn)
    today = today or date.today().isoformat()
    rows = conn.execute(text(
        "SELECT as_of_date, industry, demand_growth_12m, demand_growth_3y, "
        "margin_direction, demand_supply_balance, confidence_score "
        "FROM industry_outlook")).fetchall()
    sealed = skipped = unmapped = 0
    for r in rows:
        as_of = str(r[0])[:10]
        industry = str(r[1])
        claim = {c: (float(v) if isinstance(v, (int, float)) else v)
                 for c, v in zip(_CLAIM_COLS, r[2:])}
        payload = _canonical(as_of, industry, claim)
        h = hashlib.sha256(payload.encode()).hexdigest()
        mapped = INDUSTRY_MAP.get(industry)
        base = date.fromisoformat(as_of)
        params = {
            "mv": MODEL_VERSION, "as_of": as_of, "ind": industry,
            "cj": json.dumps(claim, sort_keys=True), "h": h,
            "mj": json.dumps(mapped) if mapped else None,
            "status": "open" if mapped else "unscoreable",
            "reason": None if mapped else "no committed sharadar mapping",
            "sealed": today,
            "m12": (base + timedelta(days=MATURITY_12M_DAYS)).isoformat(),
            "m3y": (base + timedelta(days=MATURITY_3Y_DAYS)).isoformat(),
        }
        exists = conn.execute(text(
            "SELECT 1 FROM industry_outlook_ledger WHERE content_hash=:h"),
            {"h": h}).fetchone()
        if exists:
            skipped += 1
            continue
        conn.execute(text(
            "INSERT INTO industry_outlook_ledger (model_version, as_of_date, "
            "industry, claim_json, content_hash, mapped_json, status, "
            "unscoreable_reason, sealed_at, mature_12m, mature_3y) VALUES "
            "(:mv, :as_of, :ind, :cj, :h, :mj, :status, :reason, :sealed, "
            ":m12, :m3y)"), params)
        sealed += 1
        unmapped += 0 if mapped else 1
    conn.commit()
    return {"ok": True, "sealed": sealed, "already_sealed": skipped,
            "unmapped": unmapped, "total_claims": len(rows)}


# ------------------------------------------------------------------ scoring
def _union_outcome(panel: st.Panel, inds: list[str], y: int, h: int) -> dict | None:
    a: dict[str, dict] = {}
    b: dict[str, dict] = {}
    for ind in inds:
        for t, r in panel.by_ind_fy.get((ind, y), []):
            if r["revenue"] >= st.REV_FLOOR:
                a[t] = r
        for t, r in panel.by_ind_fy.get((ind, y + h), []):
            b[t] = r
    common = sorted(set(a) & set(b))
    if len(common) < st.MIN_MATCHED:
        return None
    return st.matched_stats([a[t] for t in common], [b[t] for t in common], h)


def _union_pit_growth(panel: st.Panel, inds: list[str], cutoff: str) -> list[float]:
    """Adjacent-FY matched pool growth over the UNION of mapped industries,
    using only rows with datekey <= cutoff (the claim's as_of date)."""
    anchor_year = int(cutoff[:4])
    known: dict[int, dict[str, dict]] = {}
    for ind in inds:
        for y0 in range(anchor_year - 30, anchor_year + 1):
            for t, r in panel.by_ind_fy.get((ind, y0), []):
                if r["datekey"] <= cutoff:
                    known.setdefault(int(r["reportperiod"][:4]), {})[t] = r
    out = []
    for y in sorted(known):
        if (y - 1) not in known:
            continue
        a = {t: r for t, r in known[y - 1].items()
             if r["revenue"] >= st.REV_FLOOR}
        common = sorted(set(a) & set(known[y]))
        if len(common) < st.MIN_MATCHED:
            continue
        s = st.matched_stats([a[t] for t in common],
                             [known[y][t] for t in common], 1)
        if s:
            out.append(s["G"])
    return out


def _score_horizon(panel: st.Panel, inds: list[str], as_of: str,
                   claim: dict, h: int) -> dict | None:
    y = int(as_of[:4])
    oc = _union_outcome(panel, inds, y, h)
    if oc is None:
        return {"unresolvable": "outcome not computable (matched set below "
                                "floor or outcome FY missing)"}
    series = _union_pit_growth(panel, inds, as_of)
    clim = float(sum(series) / len(series)) if len(series) >= st.MIN_CLIM_OBS \
        else None
    g3 = None
    if len(series) >= 3:
        p = 1.0
        for g in series[-3:]:
            p *= (1 + g)
        g3 = float(p ** (1 / 3) - 1)
    claimed = claim.get("demand_growth_12m" if h == 1 else "demand_growth_3y")
    out: dict = {"realized_G": oc["G"], "realized_DM_pp": oc["DM"],
                 "n_matched": oc["n"], "climatology": clim,
                 "persistence_g3": g3, "claimed": claimed}
    if claimed is not None:
        out["abs_err"] = abs(float(claimed) - oc["G"])
        if clim is not None:
            out["beats_flag_vs_climatology"] = (
                (float(claimed) - clim) * (oc["G"] - clim) > 0)
            out["abs_err_climatology"] = abs(clim - oc["G"])
        if g3 is not None:
            out["beats_flag_vs_persistence"] = (
                (float(claimed) - g3) * (oc["G"] - g3) > 0)
            out["abs_err_persistence"] = abs(g3 - oc["G"])
    md = claim.get("margin_direction")
    if md in MARGIN_DIR_MAP and oc["DM"] is not None:
        out["margin_dir_hit"] = (MARGIN_DIR_MAP[md] == st.direction(oc["DM"]))
    return out


def score(conn, panel_path: str, today: str | None = None) -> dict:
    """Score every open, mapped, matured claim horizon. Idempotent."""
    ensure_table(conn)
    today = today or date.today().isoformat()
    panel = st.Panel(st.load_panel(panel_path))
    rows = conn.execute(text(
        "SELECT id, as_of_date, claim_json, mapped_json, mature_12m, "
        "mature_3y, scored_12m_json, scored_3y_json "
        "FROM industry_outlook_ledger WHERE status='open'")).fetchall()
    scored = 0
    for rid, as_of, cj, mj, m12, m3y, s12, s3y in rows:
        claim = json.loads(cj)
        inds = json.loads(mj)
        updates = {}
        if s12 is None and str(m12) <= today:
            res = _score_horizon(panel, inds, str(as_of), claim, 1)
            if res is not None:
                updates["scored_12m_json"] = json.dumps(res)
        if s3y is None and str(m3y) <= today:
            res = _score_horizon(panel, inds, str(as_of), claim, 3)
            if res is not None:
                updates["scored_3y_json"] = json.dumps(res)
        if updates:
            sets = ", ".join(f"{k}=:{k}" for k in updates)
            done_12 = "scored_12m_json" in updates or s12 is not None
            done_3y = "scored_3y_json" in updates or s3y is not None
            if done_12 and done_3y:
                sets += ", status='resolved'"
            conn.execute(text(
                f"UPDATE industry_outlook_ledger SET {sets} WHERE id=:id"),
                {**updates, "id": rid})
            scored += 1
    conn.commit()
    return {"ok": True, "claims_scored": scored, "today": today}


def status(conn) -> dict:
    ensure_table(conn)
    rows = conn.execute(text(
        "SELECT status, COUNT(*) FROM industry_outlook_ledger "
        "GROUP BY status")).fetchall()
    nxt = conn.execute(text(
        "SELECT MIN(mature_12m), MIN(mature_3y) FROM industry_outlook_ledger "
        "WHERE status='open'")).fetchone()
    return {"by_status": {str(a): int(b) for a, b in rows},
            "next_12m_maturity": nxt[0] if nxt else None,
            "next_3y_maturity": nxt[1] if nxt else None,
            "note": ("readout floors per prereg: >=30 resolved claims per "
                     "horizon before any verdict language")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["seal", "score", "status"])
    ap.add_argument("--db", required=True)
    ap.add_argument("--panel")
    ap.add_argument("--today")
    a = ap.parse_args()
    eng = create_engine(a.db if "://" in a.db else f"sqlite:///{a.db}")
    with eng.connect() as conn:
        if a.action == "seal":
            print(json.dumps(seal(conn, today=a.today)))
        elif a.action == "score":
            if not a.panel:
                raise SystemExit("--panel required for score")
            print(json.dumps(score(conn, a.panel, today=a.today)))
        else:
            print(json.dumps(status(conn), indent=1))


if __name__ == "__main__":
    main()
