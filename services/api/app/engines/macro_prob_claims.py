# app/engines/macro_prob_claims.py
"""Dalio-engine Phase 5.3: CRPS-scored monthly probability claims.

Pre-registered: docs/forecasting/prereg-macro-prob-claims-v1.md (declared
before the first seal; ONE claim family, fixed quantile levels, pooled
surprise-offset construction, [70,90]% coverage acceptance at >=40 resolved).

Each month, for each eligible (region, subject): a write-once probabilistic
forecast of NEXT calendar year's outcome — center = the latest WEO vintage's
consensus value (seal-verified), distribution = center + pooled historical
surprise quantiles. Resolution: realized outcome from the spine -> CRPS
(quantile-decomposition approximation), CRPS vs climatology, 80%-band hit.

This is a CALIBRATION monitor — the validation clock that matures yearly
instead of the 150 years cycle-timing would need. It never gates, sizes, or
trades anything.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import date as date_cls
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MACRO_PROB_CLAIMS_ENABLED = os.getenv("MACRO_PROB_CLAIMS_ENABLED", "1").lower() in ("1", "true", "yes")

MODEL_VERSION = "macro_prob_claims:v1"
QUANTILE_LEVELS = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
PANEL_YEAR_LO = 2009
MIN_PANEL_N = 30
# Regions with a computable realized outcome in the spine (prereg-declared).
GDP_REGIONS = ("us", "jp", "gb")
CPI_REGIONS = (
    "us", "jp", "gb", "de", "fr", "it", "es", "ca", "au", "kr", "ch", "se",
    "nl", "be", "mx", "br", "my", "za", "sg", "hk", "cn", "in",
)
SUBJECT_REGIONS = {"gdp_growth": GDP_REGIONS, "cpi_inflation": CPI_REGIONS}


def _pinball(tau: float, u: float) -> float:
    return u * tau if u >= 0 else u * (tau - 1.0)


def crps_from_quantiles(quantiles: dict[float, float], realized: float) -> float:
    """Quantile-decomposition CRPS approximation: mean of 2x pinball loss."""
    losses = [2.0 * _pinball(tau, realized - q) for tau, q in sorted(quantiles.items())]
    return float(np.mean(losses))


def _surprise_offsets(conn, subject: str) -> dict | None:
    """Pooled cross-region surprise quantiles for the subject (prereg pooling)."""
    from .macro_surprises import surprise_panel

    year_hi = datetime.now(timezone.utc).year - 1
    panel = surprise_panel(conn, list(SUBJECT_REGIONS[subject]), subject, PANEL_YEAR_LO, year_hi)
    if len(panel) < MIN_PANEL_N:
        return None
    s = np.asarray([p["surprise_pp"] for p in panel])
    return {
        "n": len(s),
        "offsets": {tau: round(float(np.quantile(s, tau)), 3) for tau in QUANTILE_LEVELS},
    }


def seal_claims(as_of: str | None = None) -> dict:
    """Seal this month's claims (current anchor only). Never raises."""
    if not MACRO_PROB_CLAIMS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    from .macro_cycle_state import _validate_current_anchor, _verify_group_seal
    from .macro_surprises import _path_at_vintage, _vintages

    as_of = as_of or datetime.now(timezone.utc).date().isoformat()
    try:
        _validate_current_anchor(as_of)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    target_year = int(as_of[:4]) + 1
    sealed, skipped = [], []
    try:
        eng = get_engine()
        now_iso = datetime.now(timezone.utc).isoformat()
        with eng.connect() as conn:
            offsets_by_subject = {s: _surprise_offsets(conn, s) for s in SUBJECT_REGIONS}
            for subject, regions in SUBJECT_REGIONS.items():
                off = offsets_by_subject[subject]
                if not off:
                    skipped.append(f"{subject}:panel_below_min_n")
                    continue
                for region in regions:
                    if not _verify_group_seal(conn, "expectations", as_of, region):
                        skipped.append(f"{region}:{subject}:expectations_seal_unverified")
                        continue
                    vs = _vintages(conn, region, subject, as_of)
                    if not vs:
                        skipped.append(f"{region}:{subject}:no_vintage")
                        continue
                    vintage = vs[-1]
                    center = _path_at_vintage(conn, region, subject, vintage).get(target_year)
                    if center is None:
                        skipped.append(f"{region}:{subject}:no_next_year_value")
                        continue
                    quantiles = {tau: round(center + off["offsets"][tau], 3) for tau in QUANTILE_LEVELS}
                    payload = {
                        "region": region, "subject": subject, "target_year": target_year,
                        "claim_month": as_of[:7], "center": center, "quantiles": quantiles,
                        "model_version": MODEL_VERSION,
                    }
                    content_hash = hashlib.sha256(
                        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
                    ).hexdigest()
                    conn.execute(
                        text(
                            """
                            INSERT INTO macro_prob_claims
                              (region, subject, target_period, claim_date, center, quantiles_json,
                               band80_lo, band80_hi, basis_json, model_version, content_hash,
                               status, created_at)
                            VALUES (:region, :subject, :tp, :cd, :center, :q, :lo, :hi, :basis,
                                    :mv, :ch, 'open', :now)
                            ON CONFLICT(content_hash) DO NOTHING
                            """
                        ),
                        {
                            "region": region, "subject": subject,
                            "tp": f"{target_year}-12-31", "cd": as_of, "center": center,
                            "q": json.dumps({str(k): v for k, v in quantiles.items()}),
                            "lo": quantiles[0.10], "hi": quantiles[0.90],
                            "basis": json.dumps({"vintage": vintage, "panel_n": off["n"],
                                                 "offsets": {str(k): v for k, v in off["offsets"].items()}}),
                            "mv": MODEL_VERSION, "ch": content_hash, "now": now_iso,
                        },
                    )
                    sealed.append(f"{region}:{subject}")
            conn.commit()
        return {"ok": True, "as_of": as_of, "target_year": target_year,
                "sealed": len(sealed), "skipped": skipped[:20], "n_skipped": len(skipped)}
    except Exception as e:
        log.exception("macro_prob_claims: seal failed: %s", e)
        return {"ok": False, "error": str(e), "sealed": len(sealed)}


def settle_claims() -> dict:
    """Resolve open claims whose target year completed. Never raises."""
    if not MACRO_PROB_CLAIMS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    from .macro_surprises import realized_annual, surprise_panel

    year_now = datetime.now(timezone.utc).year
    resolved, waiting = 0, 0
    try:
        eng = get_engine()
        now_iso = datetime.now(timezone.utc).isoformat()
        with eng.connect() as conn:
            # climatology per subject: unconditional realized outcomes over the panel
            clim: dict[str, dict[float, float]] = {}
            for subject, regions in SUBJECT_REGIONS.items():
                panel = surprise_panel(conn, list(regions), subject, PANEL_YEAR_LO, year_now - 1)
                vals = [p["realized"] for p in panel]
                if len(vals) >= MIN_PANEL_N:
                    clim[subject] = {tau: float(np.quantile(vals, tau)) for tau in QUANTILE_LEVELS}
            rows = conn.execute(
                text(
                    "SELECT id, region, subject, target_period, quantiles_json, band80_lo, band80_hi "
                    "FROM macro_prob_claims WHERE status='open'"
                )
            ).fetchall()
            for cid, region, subject, tp, qj, lo, hi in rows:
                target_year = int(str(tp)[:4])
                if target_year >= year_now:
                    waiting += 1
                    continue
                realized = realized_annual(conn, region, subject, target_year)
                if realized is None:
                    waiting += 1
                    continue
                quantiles = {float(k): float(v) for k, v in json.loads(qj).items()}
                crps = crps_from_quantiles(quantiles, realized)
                crps_c = crps_from_quantiles(clim[subject], realized) if subject in clim else None
                hit = 1 if (lo is not None and hi is not None and lo <= realized <= hi) else 0
                conn.execute(
                    text(
                        "UPDATE macro_prob_claims SET status='resolved', realized=:r, crps=:c, "
                        "crps_climatology=:cc, coverage_hit_80=:hit, resolved_at=:now WHERE id=:id"
                    ),
                    {"r": realized, "c": round(crps, 4),
                     "cc": round(crps_c, 4) if crps_c is not None else None,
                     "hit": hit, "now": now_iso, "id": cid},
                )
                resolved += 1
            conn.commit()
        return {"ok": True, "resolved": resolved, "waiting": waiting}
    except Exception as e:
        log.exception("macro_prob_claims: settle failed: %s", e)
        return {"ok": False, "error": str(e), "resolved": resolved}


def status() -> dict:
    """Track summary (monitoring only until the 40-resolved readout floor). Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            out: dict = {"model_version": MODEL_VERSION, "readout_floor": 40}
            for subject in SUBJECT_REGIONS:
                row = conn.execute(
                    text(
                        "SELECT count(*), sum(CASE WHEN status='resolved' THEN 1 ELSE 0 END), "
                        "avg(CASE WHEN status='resolved' THEN crps END), "
                        "avg(CASE WHEN status='resolved' THEN crps_climatology END), "
                        "avg(CASE WHEN status='resolved' THEN CAST(coverage_hit_80 AS REAL) END) "
                        "FROM macro_prob_claims WHERE subject=:s"
                    ),
                    {"s": subject},
                ).first()
                n, n_res, crps, crps_c, cov = row
                out[subject] = {
                    "claims": int(n or 0),
                    "resolved": int(n_res or 0),
                    "mean_crps": round(float(crps), 4) if crps is not None else None,
                    "mean_crps_climatology": round(float(crps_c), 4) if crps_c is not None else None,
                    "coverage_80": round(float(cov), 3) if cov is not None else None,
                    "readout_eligible": int(n_res or 0) >= 40,
                }
            return out
    except Exception as e:
        log.warning("macro_prob_claims: status failed: %s", e)
        return {"error": str(e)}
