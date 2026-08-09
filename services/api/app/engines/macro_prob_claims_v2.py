# app/engines/macro_prob_claims_v2.py
"""M1 v2 forward claims: P(real-GDP contraction within 1/2/3 years).

NEW claim family under prereg-macro-prob-claims-v2.md (v1 is frozen and
untouched; both accrue in the same table under distinct model_versions).

Per the one-shot calibration verdict (result-macro-prob-claims-v2.md): the
credit-gauge blend PASSED held-out time on all horizons but FAILED held-out
countries, so the declared consequence applies — **claims ship
climatology-only (lambda = 0, frozen here)**. Center = pooled expanding
frequency of >=1 contraction year within the window, computed from the WEO
realized panel (as-then-known actuals) strictly before the anchor year;
per-region history is used only at >=20 observations (never yet, in the
modern panel). Clipped to [0.02, 0.98]. Write-once content-hashed rows.

Additive; env-gated OFF; no scheduler wiring (prereg §5). Readout floor:
>=40 resolved claims per horizon before verdict language (~2029 for h=1).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from collections import defaultdict
from datetime import date

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MODEL_VERSION = "macro_prob_claims:v2-contraction"
SUBJECT = "gdp_contraction_within_h"
HORIZONS = (1, 2, 3)
LAMBDA_FROZEN = {1: 0.0, 2: 0.0, 3: 0.0}   # FAIL consequence: climatology only
CLIP = (0.02, 0.98)
MIN_REGION_OBS = 20
V2_ENABLED = os.getenv("MACRO_PROB_CLAIMS_V2_ENABLED", "0").lower() in (
    "1", "true", "yes")


def _realized_growth(conn) -> dict[str, dict[int, float]]:
    """Target-year realized growth: earliest vintage >= T+1-03-01 (the
    established as-then-known convention)."""
    rows = conn.execute(text(
        "SELECT region, target_period, vintage_date, value "
        "FROM macro_expectations WHERE subject='gdp_growth' "
        "AND value IS NOT NULL")).fetchall()
    per: dict[tuple[str, int], list[tuple[str, float]]] = defaultdict(list)
    for region, tp, vd, v in rows:
        per[(str(region), int(str(tp)[:4]))].append((str(vd)[:10], float(v)))
    out: dict[str, dict[int, float]] = defaultdict(dict)
    for (region, ty), vs in per.items():
        after = sorted(v for v in vs if v[0] >= f"{ty + 1}-03-01")
        if after:
            out[region][ty] = after[0][1]
    return dict(out)


def _climatology(realized: dict[str, dict[int, float]], region: str,
                 anchor_year: int, h: int) -> float | None:
    """P(>=1 contraction in a length-h window), expanding, years < anchor."""
    def freq(regions: list[str]) -> tuple[int, int]:
        hits = n = 0
        for r in regions:
            g = realized.get(r, {})
            for y0 in sorted(g):
                window = list(range(y0, y0 + h))
                if window[-1] >= anchor_year or not all(w in g for w in window):
                    continue
                n += 1
                hits += int(any(g[w] < 0 for w in window))
        return hits, n
    hits, n = freq([region])
    if n < MIN_REGION_OBS:
        hits, n = freq(sorted(realized))
    if n == 0:
        return None
    return float(min(max(hits / n, CLIP[0]), CLIP[1]))


def seal_contraction_claims(engine=None, today: str | None = None) -> dict:
    """Emit the three write-once claims per region at the current anchor.
    Engine pattern: returns {"ok": bool, ...}; never raises."""
    if not V2_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = engine or get_engine()
        today = today or date.today().isoformat()
        anchor_year = int(today[:4])
        sealed = skipped = 0
        with eng.connect() as conn:
            realized = _realized_growth(conn)
            for region in sorted(realized):
                for h in HORIZONS:
                    p = _climatology(realized, region, anchor_year, h)
                    if p is None:
                        continue
                    windows = list(range(anchor_year + 1, anchor_year + h + 1))
                    basis = {
                        "prereg": "prereg-macro-prob-claims-v2.md",
                        "rule": "climatology_only(lambda=0)",
                        "lambda": LAMBDA_FROZEN[h], "horizon_years": h,
                        "window_years": windows,
                        "outcome": "any calendar year with realized real GDP "
                                   "growth < 0 (as-then-known WEO actual)",
                    }
                    payload = json.dumps(
                        {"mv": MODEL_VERSION, "region": region, "h": h,
                         "anchor_year": anchor_year, "prob": round(p, 6)},
                        sort_keys=True, separators=(",", ":"))
                    chash = hashlib.sha256(payload.encode()).hexdigest()
                    exists = conn.execute(text(
                        "SELECT 1 FROM macro_prob_claims WHERE content_hash=:h"),
                        {"h": chash}).fetchone()
                    if exists:
                        skipped += 1
                        continue
                    conn.execute(text(
                        "INSERT INTO macro_prob_claims (region, subject, "
                        "target_period, claim_date, center, quantiles_json, "
                        "basis_json, model_version, content_hash, status) "
                        "VALUES (:r, :s, :tp, :cd, :c, :qj, :bj, :mv, :ch, "
                        "'open')"),
                        {"r": region, "s": SUBJECT,
                         "tp": f"{windows[-1]}-12-31", "cd": today,
                         "c": p, "qj": json.dumps({"prob": p}),
                         "bj": json.dumps(basis), "mv": MODEL_VERSION,
                         "ch": chash})
                    sealed += 1
            conn.commit()
        return {"ok": True, "sealed": sealed, "already_sealed": skipped}
    except Exception as e:
        log.exception("seal_contraction_claims failed: %s", e)
        return {"ok": False, "error": str(e)}


def resolve_contraction_claims(engine=None, today: str | None = None) -> dict:
    """Resolve matured claims: window fully elapsed AND all realized values
    available. Stores the Brier score in the crps column (binary claim;
    documented reuse) and the climatology-at-claim Brier alongside."""
    if not V2_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = engine or get_engine()
        today = today or date.today().isoformat()
        resolved = 0
        with eng.connect() as conn:
            realized = _realized_growth(conn)
            rows = conn.execute(text(
                "SELECT id, region, center, basis_json FROM macro_prob_claims "
                "WHERE model_version=:mv AND status='open'"),
                {"mv": MODEL_VERSION}).fetchall()
            for rid, region, center, bj in rows:
                basis = json.loads(bj)
                windows = basis["window_years"]
                g = realized.get(str(region), {})
                if windows[-1] >= int(today[:4]) or \
                        not all(w in g for w in windows):
                    continue
                outcome = int(any(g[w] < 0 for w in windows))
                b = (float(center) - outcome) ** 2
                conn.execute(text(
                    "UPDATE macro_prob_claims SET status='resolved', "
                    "realized=:o, crps=:b, crps_climatology=:b2, "
                    "resolved_at=:t WHERE id=:id"),
                    {"o": float(outcome), "b": b, "b2": b, "t": today,
                     "id": rid})
                resolved += 1
            conn.commit()
        return {"ok": True, "resolved": resolved}
    except Exception as e:
        log.exception("resolve_contraction_claims failed: %s", e)
        return {"ok": False, "error": str(e)}
