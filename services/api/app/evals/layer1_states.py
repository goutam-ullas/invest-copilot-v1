# app/evals/layer1_states.py
"""Layer-1 state variables from the macro country spine — the T3 liquidity reader.

WHY THIS EXISTS
    The driver-coverage map (`driver_map`) reports Tier 3 — liquidity and flows —
    as the only completely empty column in the book. The inputs for it were
    ingested by the Dalio Phase-0 work and verified present in prod (99,389 rows
    in `macro_country_series`), but nothing consumes them. This is the consumer.

WHAT A LAYER-1 STATE IS, AND IS NOT
    A state scales EXPOSURE. It is not a cross-sectional signal and is never
    ranked against names. That distinction is the point of the layer split: the
    same driver measured as a cross-sectional tilt is dead (`layer_a` raw IC
    -0.031; credit-level equity ICs measured dead post-2013), while measured as
    an exposure state it works (`mvf_mo`: ann vol -23%, maxDD -23.0% -> -17.6%).
    A state feeding sizing carries NO `corr_book` bar, which is what makes T1/T3
    testable here and untestable as pods.

PIT DISCIPLINE IS THE WHOLE VALUE
    Multi-country vintage archives do not exist, so every row carries
    `published_at` = observation date + a documented publication lag, and every
    consumer MUST filter `published_at <= anchor`. `load_series` does that and
    offers no way to switch it off.

    COVERAGE LIMIT — READ BEFORE USING THESE IN A CRISIS TEST
    Auction bidder-share series begin 2008-04, so at a 2008-10 anchor only 3 of 10
    states are computable and the GFC is effectively UNCOVERED for T3. Scoring a
    T3 state on full-sample drawdown would repeat exactly the error that refuted
    the risk-core plan's Part A: VIXM's series begins 2011, it could not attend the
    crisis that sets the number, and stacking it anyway produced a claim that
    failed its own first test. Score T3 states on COVERED windows only.

    Audited against prod 2026-08-20: bis / nyfed / treasurydirect / imf_cofer /
    fiscaldata have ZERO rows with non-positive lag. `fred` had 352, and all 352
    were `gdp_potential` — a revised CBO projection whose entire history was
    stamped `published_at = date`, so a PIT read picked up today's revised
    estimate as if it had been available in real time.

    FIXED 2026-08-21. That series is a PROJECTION, and the ingest was applying a
    (zero) publication lag to it as though it were a measurement. It is now
    stamped from real ALFRED vintage dates — see
    `macro_sources.fred_release_dates` for the retrieval and
    `PROJECTION_SERIES` below for what is and is not fixed. The quarantine is
    empty; the audit now applies the projection rule to that series rather than
    excusing it.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

LAYER1_STATES_VERSION = "layer1-states:v1"

# --------------------------------------------------------------------------
# Quarantine. A series lands here when its published_at cannot be trusted.
# Quarantine is enforced in load_series, not left to callers to remember.
# --------------------------------------------------------------------------
PIT_QUARANTINE: dict[str, str] = {}

# --------------------------------------------------------------------------
# Projection series. These describe periods that HAVE NOT HAPPENED YET, so
# published_at < date is correct and expected, not a missing lag.
# --------------------------------------------------------------------------
# The default audit rule — "published_at <= date is a violation" — is a proxy for
# "did someone forget the publication lag". It is only valid for a BACKWARD-LOOKING
# measurement. CBO publishes a ten-year forward path of potential GDP in every
# release, so most of its rows are legitimately stamped years before the period
# they describe. Applying the default rule to a projection would flag correct data
# forever, which is how a guard gets disabled and stops catching anything.
#
# For a projection the defect signature is exact: published_at == date means the
# stamp is the observation date, i.e. the lag was applied (as zero) instead of a
# real release date. That is the rule enforced below, and the sabotage test in
# tests/test_layer1_states.py proves it still fires.
PROJECTION_SERIES: dict[str, str] = {
    "gdp_potential": (
        "CBO potential GDP (FRED GDPPOT). Stamped from real ALFRED vintage dates as of "
        "2026-08-21 — 60 vintages, archive floor 1991-01-30, 172 of 352 observations sit "
        "on that floor because they already existed in the first archived vintage. "
        "183 rows are legitimately published BEFORE the period they describe. "
        "RESIDUAL APPROXIMATION: only the DATE is point-in-time; the VALUE is the current "
        "vintage, so a historical read gets today's estimate of a past quarter's potential. "
        "Measured against the full ALFRED matrix, that residual is median 0.2-0.5% and p90 "
        "1-2% once base-year rebasing is removed (max 12.6% at the 1999 vintage). "
        "Storing true vintage VALUES for this series alone would be WORSE, not better: "
        "GDPPOT is rebased (1990Q1 potential reads 4,146.6 in the 1991 vintage and 9,885.5 "
        "in the 2026 one, a 2.4x level shift), and its only consumer divides it into a "
        "current-vintage gdp_real to get an output gap. Mixing vintages across the "
        "numerator and denominator would corrupt the gap by ~40%, versus ~0.3% from the "
        "revision alone. Fixing the value properly means giving the whole FRED spine a "
        "vintage dimension, which is a schema change and a separate piece of work."
    ),
}

# --------------------------------------------------------------------------
# The T3 series. Each is a flow/liquidity quantity, not a price.
# --------------------------------------------------------------------------
T3_SERIES: dict[str, dict[str, Any]] = {
    "auction_indirect_share_notes": {
        "source": "treasurydirect", "role": "foreign_demand",
        "note": "indirect bidders are largely foreign official + fund demand; the "
                "cleanest free read on who is absorbing US duration"},
    "auction_indirect_share_bonds": {
        "source": "treasurydirect", "role": "foreign_demand",
        "note": "long-end variant — the maturity where term premium actually moves"},
    "auction_dealer_share_notes": {
        "source": "treasurydirect", "role": "dealer_absorption",
        "note": "dealers are the residual buyer; a rising share means weak end demand"},
    "auction_dealer_share_bonds": {
        "source": "treasurydirect", "role": "dealer_absorption", "note": "long-end variant"},
    "auction_btc_notes": {
        "source": "treasurydirect", "role": "auction_cover",
        "note": "bid-to-cover — total demand per unit issued"},
    "auction_btc_bonds": {
        "source": "treasurydirect", "role": "auction_cover", "note": "long-end variant"},
    "soma_total_usd": {
        "source": "nyfed", "role": "cb_balance_sheet",
        "note": "System Open Market Account total — the Fed's own holdings, daily 2003+"},
    "soma_notesbonds_usd": {
        "source": "nyfed", "role": "cb_balance_sheet",
        "note": "SOMA notes+bonds — the DURATION leg specifically, which is the part "
                "that bears on term premium; bills are not duration"},
    "cb_balance_sheet_usd_mn": {
        "source": "fred", "role": "cb_balance_sheet",
        "note": "central-bank balance sheet in USD. NOTE: the review called this "
                "'WALCL'; that is the FRED ticker, the spine stores it under this "
                "semantic name"},
    "mts_deficit_usd_mn": {
        "source": "fred", "role": "fiscal_impulse",
        "note": "Monthly Treasury Statement deficit — direct private-sector income"},
}

ROLES = sorted({s["role"] for s in T3_SERIES.values()})


def load_series(conn, series_id: str, anchor: str, *, region: str = "us",
                min_lag_days: float = 0.0) -> dict[str, float]:
    """PIT-filtered observations for one series as of `anchor`.

    Returns {iso_date: value}, empty on anything unexpected. Never raises.

    `published_at <= anchor` is not optional and there is no flag to disable it.
    Quarantined series always return empty — enforced here so a caller cannot
    forget. `min_lag_days` additionally drops rows whose stamped lag is shorter
    than the caller is willing to trust.
    """
    if series_id in PIT_QUARANTINE:
        log.warning("layer1_states: %s is PIT-quarantined: %s",
                    series_id, PIT_QUARANTINE[series_id])
        return {}
    try:
        rows = conn.execute(text("""
            SELECT date, value, published_at
            FROM macro_country_series
            WHERE series_id = :sid AND region = :rg
              AND published_at IS NOT NULL
              AND published_at <= :anchor
              AND value IS NOT NULL
            ORDER BY date
        """), {"sid": series_id, "rg": region, "anchor": anchor}).fetchall()
    except Exception as e:
        log.warning("layer1_states.load_series(%s) failed: %s", series_id, e)
        return {}

    out: dict[str, float] = {}
    for d, v, pub in rows:
        ds, ps = str(d)[:10], str(pub)[:10]
        if min_lag_days > 0:
            try:
                from datetime import date as _d
                dd = _d.fromisoformat(ds); pp = _d.fromisoformat(ps)
                if (pp - dd).days < min_lag_days:
                    continue
            except Exception:
                continue
        out[ds] = float(v)
    return out


def audit_pit(conn, *, region: str = "us") -> dict[str, Any]:
    """Per-series publication-lag audit. The guard that must be able to FAIL.

    Two rules, because two kinds of series:
      - a MEASUREMENT is published after the period it describes, so any row with
        published_at <= date is missing its lag;
      - a PROJECTION is published before it, so only published_at == date — the
        stamp being the observation date itself — is a defect.

    A series with violations that is neither in PROJECTION_SERIES nor in
    PIT_QUARANTINE is an unguarded PIT leak, and `ok` goes False.
    """
    try:
        rows = conn.execute(text("""
            SELECT source, series_id, COUNT(*) AS n,
                   SUM(CASE WHEN published_at <= date THEN 1 ELSE 0 END) AS bad_le,
                   SUM(CASE WHEN published_at = date THEN 1 ELSE 0 END) AS bad_eq
            FROM macro_country_series
            WHERE region = :rg AND published_at IS NOT NULL
            GROUP BY source, series_id
        """), {"rg": region}).fetchall()
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}

    viol: dict[str, dict[str, Any]] = {}
    for source, series_id, n, bad_le, bad_eq in rows:
        projection = series_id in PROJECTION_SERIES
        bad = int(bad_eq) if projection else int(bad_le)
        if bad > 0:
            viol[series_id] = {
                "source": source, "n": int(n), "violations": bad,
                "rule": "published_at == date" if projection else "published_at <= date",
            }
    unguarded = sorted(set(viol) - set(PIT_QUARANTINE))
    return {
        "ok": not unguarded,
        "version": LAYER1_STATES_VERSION,
        "series_checked": len(rows),
        "series_with_violations": viol,
        "quarantined": sorted(PIT_QUARANTINE),
        "projection_series": sorted(PROJECTION_SERIES),
        "unguarded_violations": unguarded,
    }


def state_z(series: dict[str, float], anchor: str, *, window: int = 60,
            min_obs: int = 24) -> float | None:
    """Trailing z-score of the latest observation at or before `anchor`.

    The standard way to turn a level into a state. Returns None rather than a
    number when there is not enough history — a state that cannot be computed
    must be absent, not zero, or 'no data' silently reads as 'neutral'.
    """
    obs = sorted((d, v) for d, v in series.items() if d <= anchor[:10])
    if len(obs) < min_obs:
        return None
    vals = [v for _, v in obs[-window:]]
    if len(vals) < min_obs:
        return None
    n = len(vals)
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / (n - 1) if n > 1 else 0.0
    sd = var ** 0.5
    if sd <= 0:
        return None
    return (vals[-1] - mean) / sd


def build_states(conn, anchor: str, *, region: str = "us") -> dict[str, Any]:
    """All available T3 states at `anchor`. Absent series are reported, not zero-filled."""
    states: dict[str, float] = {}
    missing: list[str] = []
    for sid in T3_SERIES:
        z = state_z(load_series(conn, sid, anchor, region=region), anchor)
        if z is None:
            missing.append(sid)
        else:
            states[sid] = round(z, 4)
    by_role: dict[str, list[float]] = {}
    for sid, z in states.items():
        by_role.setdefault(T3_SERIES[sid]["role"], []).append(z)
    return {
        "version": LAYER1_STATES_VERSION,
        "anchor": anchor[:10],
        "states": states,
        "role_means": {r: round(sum(v) / len(v), 4) for r, v in by_role.items()},
        "missing": missing,
        "coverage": f"{len(states)}/{len(T3_SERIES)}",
    }
