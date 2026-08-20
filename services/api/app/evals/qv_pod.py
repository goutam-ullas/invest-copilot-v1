# app/evals/qv_pod.py
"""DETERMINISTIC QUALITY+VALUE factor pod — the zero-LLM equity book, sealed as its OWN forward track.

Why this exists (2026-07-27): the sealed multi-strat's equity leg is the LLM ensemble (`neutral_ls`). The powered
monthly backtest showed a deterministic QUALITY+VALUE factor book is what actually carries the combined Sharpe
(standalone ~1.70 in-sample / ~1.64 WALK-FORWARD OOS). We must forward-ledger the deterministic QV SEPARATELY, in
addition to the LLM book, because it is:
  (a) the natural CONTROL — "is the LLM equity book actually beating a free deterministic factor book, forward?"
  (b) the equity leg that makes a FULLY-DETERMINISTIC multistrat possible, so mean-variance weighting can estimate
      EVERY pod's edge from a real net series (the LLM fund exposes none — it has only the thin fund-backtest grid).

SIGNAL: within-sector z of the QV blend (quality 0.50 + value 0.50) on the SURVIVORSHIP-FREE Sharadar panel (PIT:
SF1 datekey <= anchor; delisted names included for the dates they traded). -> book_construction.book_weights
(dollar-neutral, sector-neutral L/S, gross 1). Monthly rebalance, held ~90d for the forward ledger.

Two surfaces (both FREE, deterministic, NEVER trade or move money):
  * persist_qv_book(anchor)  -> build + persist + SEAL the QV L/S book (book_type='qv_factor', model_version
    'qv_factor:v1'), write-once, settled ~90d. Single-anchor build (fast).
  * net_return_series()      -> cached deep MONTHLY net-return series (table `factor_pod_series`) for the
    mean-variance multistrat weighting + cross-pod correlation/analysis. rebuild_series() populates it (the
    ~11-min chunked Sharadar build — run nightly/manually, NOT inside the per-anchor cadence).

    python -m app.evals.qv_pod rebuild      # (re)build the monthly net series into factor_pod_series
    python -m app.evals.qv_pod snapshot     # seal today's QV book
    python -m app.evals.qv_pod backtest     # Sharpe/corr from the cached series
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

QV_MODEL_VERSION = "qv_factor:v1"
QV_BOOK_TYPE = "qv_factor"
# TIER 0 — the SEALED-TRACK identity and the ANALYSIS series must be separate constants.
#
# They were one, and that was a live error: `net_return_series()` returned the PRE-remediation
# `qv_factor:v1` cache (Sharpe 1.698, annual mean 8.53%) — the figures the restatement says must not
# be quoted again — while the remediated series sat in the same table, unread. `combined_book`'s
# mean-variance allocators weight on each pod's TRAILING MEAN, so they were sizing the equity leg on
# a mean overstated **11.2x** (8.53% vs 0.76%). Risk-parity was ~unaffected (vols are similar), which
# is why this hid: the harm is mean-based, not vol-based.
#
# Repointing QV_MODEL_VERSION itself would have been wrong — it keys the WRITE-ONCE sealed book, and
# changing it silently forks the forward track's identity. So the seal keeps its name and the
# analysis read moves. They are allowed to differ, and the reason they differ is that seals from
# 2026-07-27/28 were built by pre-remediation code; that vintage is history and stays as sealed.
QV_SERIES_VERSION = os.getenv("QV_SERIES_VERSION", "qv_factor:v5_f9f12")
QV_HORIZON_DAYS = 90
QV_SIG = "qv"                 # quality 0.5 + value 0.5 blend (factor_blend.BLENDS['qv'])
# --- v2 (Lever-2): add NET-SHARE-ISSUANCE as a seat. The equity-factor-expansion research (docs/forecasting/
# equity-factor-expansion-v1.md) found NSI (=-YoY sharesbas growth: buyback>0/issuance<0) is the ONE factor that
# clears all three seat gates (real premium + incremental over QV/QVM + LIFTS the leg net Sharpe, both OOS halves
# up). Sealed as a PARALLEL track to v1 (the control) so the forward ledger arbitrates v1 vs v2 before any swap of
# the live multistrat equity leg. Reuses the research module's PIT NSI source (equity_factor_expansion).
QV2_MODEL_VERSION = "qv_factor:v2"
QV2_BOOK_TYPE = "qv_factor_v2"
# TIER 0 (v2) — the same seal-identity / analysis-series split v1 got above, for the same reason.
#
# v1 was repaired; v2 was not, and the asymmetry was itself the bug. `qv_factor:v2` was built
# 2026-07-28, THREE DAYS before the F2/F3/F9/F12 corrections landed, so reading the series under the
# seal's name returned Sharpe 1.731 / annual mean 9.87% against the corrected 0.295 / 1.47%. A
# v1-vs-v2 comparison — the entire reason the parallel track exists — therefore read 0.158 against
# 1.731 and made NSI look ~10x better than it is. The true increment is +0.137 Sharpe.
#
# Same rule as v1: the SEAL keeps its name (write-once; repointing it forks the forward track's
# identity), the ANALYSIS read moves to the remediated series. Corrected build is
# `qv_factor:v2_f9f12` (260 months, 2005-01..2026-08), produced by the current code path, which
# applies the identical F2/F3/F4/F9/F12 treatment as v1's `v5_f9f12` — the symmetry that makes the
# v1-vs-v2 comparison mean anything.
QV2_SERIES_VERSION = os.getenv("QV2_SERIES_VERSION", "qv_factor:v2_f9f12")
QV2_WEIGHTS = (("quality", 0.425), ("value", 0.425), ("nsi", 0.15))
FWD_DAYS = 30                 # ~monthly forward return for the net series
COST_BPS = 10.0
# F4 — short-side borrow. BORROW_MULTIPLIER scales the assumed tiers (0.0 reproduces the pre-F4
# figures; SWEEP in borrow_costs is what any headline must be quoted across). Excluding
# hard-to-borrow names from the short leg is the `ftd_pod` test applied to the equity leg: if the
# edge is concentrated in names you cannot actually short, it is a mirage.
BORROW_MULTIPLIER = float(os.getenv("QV_BORROW_MULTIPLIER", "1.0"))
BORROW_EXCLUDE_HTB = os.getenv("QV_BORROW_EXCLUDE_HTB", "1").lower() in ("1", "true", "yes")
WINSOR = 0.02
TERCILE = 1.0 / 3.0
BENCHMARK = "SPY"

# ---------------------------------------------------------------------------
# SEAL CONSTRUCTION AUDIT — which BUILD produced each sealed forward book.
# ---------------------------------------------------------------------------
# The series/identity split above fixes the ANALYSIS read. It does not fix the forward LEDGER,
# where the same defect appears in a worse place: `qv_factor:v1` has seals at 2026-07-27 and
# 2026-07-28 (pre-remediation) AND at 2026-08-06 (post), under ONE identifier.
#
# This is not a measurement detail. F12 moved the value denominators to the anchor-date market cap,
# which changes the value z-score and therefore WHICH NAMES THE BOOK HOLDS. The 08-06 seal is a
# different construction from the 07-27/07-28 seals. Scored as one track at 365d they pool two
# constructions, and the pooled number describes neither.
#
# Nothing here rewrites a seal. Write-once means the record stands; what it needs is a LABEL so a
# readout can PARTITION instead of pooling. Same shape, and the same reasoning, as
# `combined_book.SEAL_SLEEVE_AUDIT`.
#
# WHY THIS IS HAND-MAINTAINED AND EMPIRICAL. F12 is not env-gated — it applies whenever the anchor
# close is available, with a legacy fallback — so the construction is a CODE VINTAGE, not a flag
# state, and cannot be recovered from the environment after the fact. Commit timestamps do not
# settle it either: code runs from the working tree before it is committed, so a commit time is a
# lower bound on when a build was live and never a bound on when it was in use (the lesson already
# recorded on SEAL_SLEEVE_AUDIT). The classification below is therefore empirical — read off the
# seal dates against the 2026-07-31 remediation — and the mechanism that keeps it honest is
# `audit_seal_constructions`, which flags any seal this dict has not classified.
CONSTRUCTION_PRE_REMEDIATION = "qv_construction:pre_2026_07_31"
CONSTRUCTION_REMEDIATED = "qv_construction:f2_f3_f4_f9_f12"

SEAL_CONSTRUCTION_AUDIT: dict[tuple[str, str], str] = {
    ("qv_factor:v1", "2026-07-27"): CONSTRUCTION_PRE_REMEDIATION,
    ("qv_factor:v1", "2026-07-28"): CONSTRUCTION_PRE_REMEDIATION,
    ("qv_factor:v1", "2026-08-06"): CONSTRUCTION_REMEDIATED,
    ("qv_factor:v2", "2026-07-28"): CONSTRUCTION_PRE_REMEDIATION,
}


def seal_construction(model_version: str, anchor: str) -> str | None:
    """Which build produced this seal. `None` means UNCLASSIFIED — never treat as current."""
    return SEAL_CONSTRUCTION_AUDIT.get((str(model_version), str(anchor)[:10]))


def is_current_construction(model_version: str, anchor: str) -> bool:
    """True only for a seal AUDITED to come from the remediated build.

    FAILS CLOSED. An unclassified seal is not current: a book sealed tomorrow would otherwise
    default to comparable, which is the silent-pooling failure this exists to prevent.
    """
    return seal_construction(model_version, anchor) == CONSTRUCTION_REMEDIATED


def audit_seal_constructions(conn) -> dict:
    """Report every sealed QV anchor and whether it is classified. Never raises.

    The completeness instrument: a NEW seal that nobody classified shows up here as unclassified
    rather than silently joining the pooled forward score.
    """
    try:
        rows = conn.execute(text(
            "SELECT model_version, anchor_date, COUNT(*) AS n FROM paper_book_positions "
            "WHERE model_version LIKE 'qv_factor%' GROUP BY model_version, anchor_date"
        )).fetchall()
        seals, unclassified = [], []
        for r in rows:
            mv, anc = str(r[0]), str(r[1])[:10]
            c = seal_construction(mv, anc)
            rec = {"model_version": mv, "anchor": anc, "n_positions": int(r[2]),
                   "construction": c, "current": c == CONSTRUCTION_REMEDIATED}
            seals.append(rec)
            if c is None:
                unclassified.append(rec)
        by_c: dict[str, int] = {}
        for s in seals:
            by_c[str(s["construction"])] = by_c.get(str(s["construction"]), 0) + 1
        return {"ok": True, "n_seals": len(seals), "seals": sorted(
            seals, key=lambda s: (s["model_version"], s["anchor"])),
            "by_construction": by_c, "unclassified": unclassified,
            "mixed_tracks": sorted({s["model_version"] for s in seals
                                    if len({x["construction"] for x in seals
                                            if x["model_version"] == s["model_version"]}) > 1})}
    except Exception as e:  # noqa: BLE001
        log.warning("audit_seal_constructions failed: %s", e)
        return {"ok": False, "error": str(e)[:200]}


def _ensure_series_table(conn) -> None:
    """CREATE TABLE IF NOT EXISTS for the cached monthly net-return series (self-bootstrapping, like
    forward_ledger._ensure_book_table — no migration-runner dependency). SQLite + Postgres compatible."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS factor_pod_series (
          model_version TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          ym            TEXT NOT NULL,
          net_return    DOUBLE PRECISION,
          created_at    {ts} DEFAULT {now},
          PRIMARY KEY (model_version, region, ym)
        )
    """))
    conn.commit()


# ---- QV scores at a single anchor (for the sealed book) -----------------------------------------

def _qv_scores_at(anchor: str) -> tuple[dict, dict]:
    """({ticker: z_qv}, {ticker: sector}) at `anchor` from the Sharadar factor panel. PIT. Never raises."""
    from . import factor_library as flib
    from .factor_library import build, _score_factors
    from .factor_blend import _add_blends
    try:
        cells = build([anchor], with_vol=False)   # scores are horizon-independent (realized unused here)
        _score_factors(cells)
        _add_blends(cells)
        rows = cells.get(anchor, [])
        scores = {r["ticker"]: r.get(f"_z_{QV_SIG}") for r in rows if r.get(f"_z_{QV_SIG}") is not None}
        sectors = {r["ticker"]: r.get("sector") for r in rows if r.get(f"_z_{QV_SIG}") is not None}
        return scores, sectors
    except Exception as e:
        log.warning("qv_scores_at(%s) failed: %s", anchor, e)
        return {}, {}


def persist_qv_book(anchor: str | None = None, *, model_version: str = QV_MODEL_VERSION,
                    book_type: str = QV_BOOK_TYPE, region: str = "us", **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the deterministic QV L/S book at `anchor`. Write-once sealed, settled ~90d.
    DETERMINISTIC -> own model_version 'qv_factor:v1'. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    anchor = anchor or date.today().isoformat()
    try:
        scores, sectors = _qv_scores_at(anchor)
        if len(scores) < 20:
            return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor}
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, prev=prev,
                                      book_type=book_kwargs.pop("shape", "ls"), **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_qv_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_names": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# ---- the ACTIVE (long-only) book — the form that actually survived remediation ------------------

QV_ACTIVE_MODEL_VERSION = "qv_active:v1"
QV_ACTIVE_BOOK_TYPE = "qv_active_lo"
QV_ACTIVE_BENCHMARK = "sector_matched_universe"


def persist_qv_active_book(anchor: str | None = None, *, model_version: str = QV_ACTIVE_MODEL_VERSION,
                           book_type: str = QV_ACTIVE_BOOK_TYPE, region: str = "us",
                           **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the LONG-ONLY QV book — the one form whose edge survived.

    WHY THIS EXISTS. `persist_qv_book` seals the LONG/SHORT book, and that form is retired: its alpha
    does not survive the cost and availability of borrowing (t 0.62 with observed shortability from
    SEC fails-to-deliver plus assumed borrow; it needs blended borrow under ~46bps to stay
    significant, below even general collateral). Until now the ledger was accruing a year of evidence
    on the book we had already retired, while the form that works accrued nothing.

    WHAT SURVIVED, and how this book must be read: long top-tercile measured against a SECTOR-MATCHED
    UNIVERSE earns FF5+MOM alpha +1.51%/yr at t 2.90, deflated-Sharpe probability 0.9915, and it
    needs no borrowing at all.

    ⚠ THE READOUT IS BENCHMARK-RELATIVE. The ABSOLUTE return of this book is ~pure market beta
    (long-only QV standalone: market beta 1.011, R² 0.835, FF5+MOM alpha -0.02% at t -0.01 — as clean
    a null as this stack has produced). Settling it like the L/S books and reporting `sum(weight *
    realized)` would publish the market's return as though it were the strategy's. The result is
    `book_return - benchmark_return`, benchmark = the sector-matched tradeable universe. Anything
    reading this book_type MUST subtract the benchmark; see QV_ACTIVE_BENCHMARK.

    Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    anchor = anchor or date.today().isoformat()
    try:
        scores, sectors = _qv_scores_at(anchor)
        if len(scores) < 20:
            return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor}
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, prev=prev,
                                      book_type=book_kwargs.pop("shape", "long_only"), **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
            # Seal the BENCHMARK alongside the book. Without it the read path publishes
            # SUM(weight*realized) -- the absolute return of a long-only equity book, i.e. market
            # beta -- as the strategy's performance. See forward_ledger.BENCHMARK_RELATIVE_BOOKS.
            bench = fl.persist_benchmark_book(conn, anchor, model_version, book_type, scores, sectors, region)
    except Exception as e:
        log.warning("persist_qv_active_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_names": len(scores), "n_positions": len(weights),
            "readout": "BENCHMARK-RELATIVE — subtract the sector-matched universe; the absolute "
                       "return of this book is market beta, not the strategy",
            "benchmark": QV_ACTIVE_BENCHMARK,
            "benchmark_seal": bench,
            "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# ---- cached monthly net-return series (for the MV multistrat weighting + analysis) ---------------

def net_return_series(*, model_version: str = QV_SERIES_VERSION, region: str = "us") -> dict:
    """{ym: net monthly return} read from the cached `factor_pod_series` table (populated by rebuild_series).
    Deterministic pods elsewhere recompute from prices each call; the QV series needs the ~11-min Sharadar build,
    so it is CACHED. Returns {} if the table is empty/absent. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    try:
        with get_engine().connect() as conn:
            _ensure_series_table(conn)
            rows = conn.execute(text(
                "SELECT ym, net_return FROM factor_pod_series WHERE model_version=:mv AND region=:r ORDER BY ym"),
                {"mv": model_version, "r": region}).fetchall()
        return {str(r[0]): float(r[1]) for r in rows if r[1] is not None}
    except Exception as e:
        log.warning("qv net_return_series failed: %s", e)
        return {}


def _monthly_anchors(lo: str, hi: str) -> list[str]:
    out = []
    y, m = int(lo[:4]), int(lo[5:7])
    while f"{y}-{m:02d}" <= hi:
        out.append(f"{y}-{m:02d}-02")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


def rebuild_series(lo: str = "2005-01", hi: str | None = None, *, region: str = "us",
                   model_version: str = QV_MODEL_VERSION) -> dict:
    """(Re)build the deep MONTHLY net L/S return series and upsert into factor_pod_series. Chunked (12 anchors/
    chunk, discard cells) so it does NOT OOM the worker. ~11 min. FREE. Never raises."""
    from . import factor_library as flib
    from .factor_library import build, _score_factors
    from .factor_blend import _add_blends, _pctl
    from . import borrow_costs as bc
    from . import cost_model as cm
    from .deep_backbone import _finite
    from . import realized as rz
    from ..db import get_engine
    from collections import defaultdict
    hi = hi or date.today().isoformat()[:7]
    flib.HORIZONS = (FWD_DAYS,)      # force ~monthly forward return
    try:
        anchors = _monthly_anchors(lo, hi)
        detail: dict = {}
        _ftd_cache: dict = {}
        CH = 12
        for i in range(0, len(anchors), CH):
            cells = build(anchors[i:i + CH], with_vol=False)
            _score_factors(cells)
            _add_blends(cells)
            for a in anchors[i:i + CH]:
                bysec = defaultdict(list)
                chars = {}
                # F4: OBSERVED shortability where SEC FTD covers the anchor; proxy elsewhere.
                _ftd_ok = bc.has_ftd_coverage(a)
                _ftd = _ftd_cache.get(a)
                if _ftd is None and _ftd_ok:
                    with get_engine().connect() as _c:
                        _ftd = bc.ftd_htb_symbols(_c, a)
                    _ftd_cache[a] = _ftd
                for r in cells.get(a, []):
                    v, rr = r.get(f"_z_{QV_SIG}"), r["realized"].get(FWD_DAYS)
                    if _finite(v) and rr is not None:
                        bysec[r["sector"]].append((v, rr, r["ticker"]))
                        chars[r["ticker"]] = (r.get("_px"), r.get("_mktcap"))
                sec_ls, L, S = [], set(), set()
                wmap: dict = {}
                n_htb = 0
                for _s, arr in bysec.items():
                    if len(arr) < 12:
                        continue
                    # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
                    _b = rz.clip_bounds([x[1] for x in arr], WINSOR)
                    if _b:
                        arr = [(v, rz.clip(rr, _b), sym) for v, rr, sym in arr]
                    arr.sort(key=lambda x: x[0])
                    k = max(1, int(len(arr) * TERCILE))
                    longs, shorts = arr[-k:], arr[:k]
                    # F4: drop short-leg names that could not realistically be borrowed. If the
                    # edge lives in the unborrowable tail, removing them is what exposes it.
                    if BORROW_EXCLUDE_HTB:
                        keep = [x for x in shorts
                                if not bc.hard_to_borrow_at(x[2], *(chars.get(x[2]) or (None, None)),
                                                            _ftd, ftd_available=_ftd_ok)]
                        n_htb += len(shorts) - len(keep)
                        shorts = keep
                    if not shorts:
                        continue
                    sec_ls.append(sum(x[1] for x in longs) / k
                                  - sum(x[1] for x in shorts) / len(shorts))
                    L.update(x[2] for x in longs)
                    S.update(x[2] for x in shorts)
                    # F9: actual per-name weights, so cost is Sigma|dw| rather than a name-set delta.
                    for x in longs:
                        wmap[x[2]] = wmap.get(x[2], 0.0) + 1.0 / k
                    for x in shorts:
                        wmap[x[2]] = wmap.get(x[2], 0.0) - 1.0 / len(shorts)
                if sec_ls:
                    # Equal-weight within the short leg, so borrow drag is the mean assumed fee.
                    sw = {t: 1.0 / len(S) for t in S} if S else {}
                    nsec = len(sec_ls)
                    detail[a] = {"ls": sum(sec_ls) / nsec, "long": L, "short": S,
                                 "w": {t: w / nsec for t, w in wmap.items()},
                                 "borrow": bc.monthly_short_drag(sw, chars,
                                                                 multiplier=BORROW_MULTIPLIER),
                                 "n_htb_dropped": n_htb}
            del cells
        anc = sorted(detail)
        series: dict = {}
        for j, a in enumerate(anc):
            # F9: per-instrument rate on Sigma|dw| (see cost_model). The old measure charged only
            # the ENTRY of new names — never exits, never weight drift, never the short leg.
            c = cm.rebalance_cost(detail[anc[j - 1]].get("w") if j > 0 else None,
                                  detail[a].get("w") or {}, QV_BOOK_TYPE)
            # F4: short-side borrow, an ASSUMED cost (see borrow_costs.provenance()).
            series[a[:7]] = detail[a]["ls"] - c - detail[a].get("borrow", 0.0)
        with get_engine().connect() as conn:
            _ensure_series_table(conn)
            is_sqlite = conn.engine.dialect.name == "sqlite"
            for ym, v in series.items():
                if is_sqlite:
                    conn.execute(text("INSERT OR REPLACE INTO factor_pod_series(model_version,region,ym,net_return) "
                                      "VALUES(:mv,:r,:ym,:v)"), {"mv": model_version, "r": region, "ym": ym, "v": v})
                else:
                    conn.execute(text(
                        "INSERT INTO factor_pod_series(model_version,region,ym,net_return) VALUES(:mv,:r,:ym,:v) "
                        "ON CONFLICT (model_version,region,ym) DO UPDATE SET net_return=EXCLUDED.net_return"),
                        {"mv": model_version, "r": region, "ym": ym, "v": v})
            conn.commit()
        return {"ok": True, "n_months": len(series), "span": f"{anc[0][:7]}..{anc[-1][:7]}" if anc else None}
    except Exception as e:
        log.warning("rebuild_series failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---- v2 signal: QV + net-share-issuance seat (reuses equity_factor_expansion's PIT NSI) -----------

def _blend_z(r: dict, weights) -> float | None:
    """Weighted avg of a row's component z-scores, renormalized over the finite ones (matches the research
    harness's blend). None if no component is finite."""
    num = wsum = 0.0
    for f, w in weights:
        z = r.get(f"_z_{f}")
        if z is not None and z == z and z not in (float("inf"), float("-inf")):
            num += w * z
            wsum += w
    return (num / wsum) if wsum > 0 else None


def _annotate_nsi(cells) -> None:
    """Attach within-(anchor,sector) z of net-share-issuance to every cell row, in place. PIT — reuses
    equity_factor_expansion._sf1_growth_asof (current vs prior-year ART sharesbas, datekey-gated). Never raises."""
    from . import equity_factor_expansion as efe
    from .deep_backbone import _finite, _z
    from ..db import get_engine
    from collections import defaultdict
    try:
        with get_engine().connect() as conn:
            for a, rows in cells.items():
                g = efe._sf1_growth_asof(conn, a)                 # {ticker: {"nsi": -YoY sharesbas growth, ...}}
                for r in rows:
                    r["nsi"] = (g.get(r["ticker"]) or {}).get("nsi")
        for a, rows in cells.items():
            bysec = defaultdict(list)
            for r in rows:
                bysec[r["sector"]].append(r)
            for _s, grp in bysec.items():
                z = _z({r["ticker"]: r["nsi"] for r in grp if _finite(r.get("nsi"))})
                for r in grp:
                    r["_z_nsi"] = z.get(r["ticker"])
    except Exception as e:
        log.warning("_annotate_nsi failed: %s", e)


def _qv2_scores_at(anchor: str) -> tuple[dict, dict]:
    """({ticker: z_qv2}, {ticker: sector}) at `anchor` — QV + NSI seat (0.425/0.425/0.15). PIT. Never raises."""
    from .factor_library import build, _score_factors
    try:
        cells = build([anchor], with_vol=False)
        _score_factors(cells)          # -> _z_quality, _z_value (+ the other library factors)
        _annotate_nsi(cells)           # -> _z_nsi (PIT)
        rows = cells.get(anchor, [])
        scores, sectors = {}, {}
        for r in rows:
            z = _blend_z(r, QV2_WEIGHTS)
            if z is not None:
                scores[r["ticker"]] = z
                sectors[r["ticker"]] = r.get("sector")
        return scores, sectors
    except Exception as e:
        log.warning("qv2_scores_at(%s) failed: %s", anchor, e)
        return {}, {}


def persist_qv2_book(anchor: str | None = None, *, model_version: str = QV2_MODEL_VERSION,
                     book_type: str = QV2_BOOK_TYPE, region: str = "us", **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the QV+NSI (v2) L/S book at `anchor`. Parallel track to v1 (write-once, ~90d).
    Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    anchor = anchor or date.today().isoformat()
    try:
        scores, sectors = _qv2_scores_at(anchor)
        if len(scores) < 20:
            return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor}
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, prev=prev,
                                      book_type=book_kwargs.pop("shape", "ls"), **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_qv2_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_names": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def rebuild_series_v2(lo: str = "2005-01", hi: str | None = None, *, region: str = "us",
                      model_version: str = QV2_SERIES_VERSION) -> dict:
    """(Re)build the deep MONTHLY net L/S series for the v2 (QV+NSI) leg into factor_pod_series. Mirrors
    rebuild_series but blends in the NSI seat. Chunked (12/chunk) so it doesn't OOM. FREE. Never raises."""
    from . import factor_library as flib
    from .factor_library import build, _score_factors
    from .factor_blend import _pctl
    from . import borrow_costs as bc
    from . import cost_model as cm
    from .deep_backbone import _finite
    from . import realized as rz
    from ..db import get_engine
    from collections import defaultdict
    hi = hi or date.today().isoformat()[:7]
    flib.HORIZONS = (FWD_DAYS,)
    try:
        anchors = _monthly_anchors(lo, hi)
        detail: dict = {}
        _ftd_cache: dict = {}
        CH = 12
        for i in range(0, len(anchors), CH):
            cells = build(anchors[i:i + CH], with_vol=False)
            _score_factors(cells)
            _annotate_nsi(cells)
            for a in anchors[i:i + CH]:
                bysec = defaultdict(list)
                chars = {}
                # F4: OBSERVED shortability where SEC FTD covers the anchor; proxy elsewhere.
                _ftd_ok = bc.has_ftd_coverage(a)
                _ftd = _ftd_cache.get(a)
                if _ftd is None and _ftd_ok:
                    with get_engine().connect() as _c:
                        _ftd = bc.ftd_htb_symbols(_c, a)
                    _ftd_cache[a] = _ftd
                for r in cells.get(a, []):
                    v, rr = _blend_z(r, QV2_WEIGHTS), r["realized"].get(FWD_DAYS)
                    if _finite(v) and rr is not None:
                        bysec[r["sector"]].append((v, rr, r["ticker"]))
                        chars[r["ticker"]] = (r.get("_px"), r.get("_mktcap"))
                sec_ls, L, S = [], set(), set()
                wmap: dict = {}
                n_htb = 0
                for _s, arr in bysec.items():
                    if len(arr) < 12:
                        continue
                    # F2: realized returns are NOT clipped by default — see app/evals/realized.py.
                    _b = rz.clip_bounds([x[1] for x in arr], WINSOR)
                    if _b:
                        arr = [(v, rz.clip(rr, _b), sym) for v, rr, sym in arr]
                    arr.sort(key=lambda x: x[0])
                    k = max(1, int(len(arr) * TERCILE))
                    longs, shorts = arr[-k:], arr[:k]
                    # F4: same borrow treatment as v1 — an asymmetry here would invalidate the
                    # v1-vs-v2 comparison the parallel track exists to make.
                    if BORROW_EXCLUDE_HTB:
                        keep = [x for x in shorts
                                if not bc.hard_to_borrow_at(x[2], *(chars.get(x[2]) or (None, None)),
                                                            _ftd, ftd_available=_ftd_ok)]
                        n_htb += len(shorts) - len(keep)
                        shorts = keep
                    if not shorts:
                        continue
                    sec_ls.append(sum(x[1] for x in longs) / k
                                  - sum(x[1] for x in shorts) / len(shorts))
                    L.update(x[2] for x in longs)
                    S.update(x[2] for x in shorts)
                    # F9: actual per-name weights, so cost is Sigma|dw| rather than a name-set delta.
                    for x in longs:
                        wmap[x[2]] = wmap.get(x[2], 0.0) + 1.0 / k
                    for x in shorts:
                        wmap[x[2]] = wmap.get(x[2], 0.0) - 1.0 / len(shorts)
                if sec_ls:
                    sw = {t: 1.0 / len(S) for t in S} if S else {}
                    nsec = len(sec_ls)
                    detail[a] = {"ls": sum(sec_ls) / nsec, "long": L, "short": S,
                                 "w": {t: w / nsec for t, w in wmap.items()},
                                 "borrow": bc.monthly_short_drag(sw, chars,
                                                                 multiplier=BORROW_MULTIPLIER),
                                 "n_htb_dropped": n_htb}
            del cells
        anc = sorted(detail)
        series: dict = {}
        for j, a in enumerate(anc):
            # F9: per-instrument rate on Sigma|dw| (see cost_model). The old measure charged only
            # the ENTRY of new names — never exits, never weight drift, never the short leg.
            c = cm.rebalance_cost(detail[anc[j - 1]].get("w") if j > 0 else None,
                                  detail[a].get("w") or {}, QV_BOOK_TYPE)
            # F4: short-side borrow, an ASSUMED cost (see borrow_costs.provenance()).
            series[a[:7]] = detail[a]["ls"] - c - detail[a].get("borrow", 0.0)
        with get_engine().connect() as conn:
            _ensure_series_table(conn)
            is_sqlite = conn.engine.dialect.name == "sqlite"
            for ym, v in series.items():
                if is_sqlite:
                    conn.execute(text("INSERT OR REPLACE INTO factor_pod_series(model_version,region,ym,net_return) "
                                      "VALUES(:mv,:r,:ym,:v)"), {"mv": model_version, "r": region, "ym": ym, "v": v})
                else:
                    conn.execute(text(
                        "INSERT INTO factor_pod_series(model_version,region,ym,net_return) VALUES(:mv,:r,:ym,:v) "
                        "ON CONFLICT (model_version,region,ym) DO UPDATE SET net_return=EXCLUDED.net_return"),
                        {"mv": model_version, "r": region, "ym": ym, "v": v})
            conn.commit()
        return {"ok": True, "n_months": len(series), "span": f"{anc[0][:7]}..{anc[-1][:7]}" if anc else None}
    except Exception as e:
        log.warning("rebuild_series_v2 failed: %s", e)
        return {"ok": False, "error": str(e)}


def backtest(*, model_version: str = QV_SERIES_VERSION) -> dict:
    """Sharpe/maxDD/corr_to_SPY from the cached monthly series. Never raises."""
    from .combined_book import _pearson
    from . import tailhedge_pod as th
    from ..db import get_engine
    s = net_return_series(model_version=model_version)
    if len(s) < 24:
        return {"test": "qv_pod", "ok": False, "error": "series_empty_run_rebuild", "n": len(s),
                "model_version": model_version}
    v = [s[k] for k in sorted(s)]
    mu = sum(v) / len(v)
    sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5 or 1e-9
    eq = pk = 1.0
    mdd = 0.0
    for r in v:
        eq *= (1 + r); pk = max(pk, eq); mdd = min(mdd, eq / pk - 1)
    with get_engine().connect() as conn:
        spy = th._sym_monthly_returns(conn, BENCHMARK)
    ms = sorted(set(s) & set(spy))
    corr = round(_pearson([s[m] for m in ms], [float(spy[m]) for m in ms]), 3) if len(ms) >= 12 else None
    dates = sorted(s)
    return {"test": "qv_pod", "ok": True, "n_months": len(v), "span": f"{dates[0]}..{dates[-1]}",
            "sharpe_ann": round(mu / sd * (12 ** 0.5), 3), "vol_ann": round(sd * (12 ** 0.5), 4),
            "max_drawdown": round(mdd, 3), "corr_to_spy": corr}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    from . import book_backtest as bb
    bb._ensure_env()
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "rebuild":
        print(json.dumps(rebuild_series(), indent=2, default=str))
    elif mode == "rebuild_v2":
        print(json.dumps(rebuild_series_v2(), indent=2, default=str))
    elif mode == "snapshot":
        print(json.dumps(persist_qv_book(), indent=2, default=str))
    elif mode == "snapshot_active":
        print(json.dumps(persist_qv_active_book(), indent=2, default=str))
    elif mode == "snapshot_v2":
        print(json.dumps(persist_qv2_book(), indent=2, default=str))
    elif mode == "backtest_v2":
        print(json.dumps(backtest(model_version=QV2_SERIES_VERSION), indent=2, default=str))
    else:
        print(json.dumps(backtest(), indent=2, default=str))


# ---- ARM C: the calibrated long-only book — FORWARD-REGISTERED, not adopted ---------------------

QV_CALIB_MODEL_VERSION = "qv_calib_active:v1"
QV_CALIB_BOOK_TYPE = "qv_calib_lo"
QV_CALIB_BENCHMARK = QV_ACTIVE_BENCHMARK


def persist_calibrated_active_book(anchor: str | None = None, *,
                                   model_version: str = QV_CALIB_MODEL_VERSION,
                                   book_type: str = QV_CALIB_BOOK_TYPE, region: str = "us") -> dict:
    """FREE. Build + persist + SEAL arm C: calibrated E[r] -> PROPORTIONAL long-only weights.

    WHAT THIS IS AND IS NOT. Arm C posted the best point estimates of the Phase-2 construction work
    (Sharpe 0.723 vs the production book's 0.606, max drawdown -7.4% vs -8.3%, t 3.34, deflated-Sharpe
    0.997) and STILL MISSED its pre-registered bar: paired bootstrap 0.772 against a required 0.90.
    A near-miss is a miss. It is therefore **not adopted** — `qv_active:v1` remains the sealed book —
    and this seals a SEPARATE forward track so the question can be settled by evidence the search
    cannot contaminate. See `docs/forecasting/prereg-forward-arm-c-v1.md`.

    WHY IT CANNOT BE SETTLED ON THE EXISTING PANEL. The decile shape that motivates the calibration
    was found by inspecting the full in-sample profile; every backtest on that panel inherits it.
    Walk-forward fitting reduces the contamination but cannot remove the fact that the *decision to
    build a calibrator* was made after seeing the answer. Only forward data is clean.

    ⚠ BENCHMARK-RELATIVE, exactly like `qv_active:v1`. The absolute return of a long-only equity book
    is market beta; settling it as `sum(weight * realized)` would publish the market's return as the
    strategy's. Readers MUST subtract the sector-matched universe (`QV_CALIB_BENCHMARK`).

    NO OPTIMISER. Weights are proportional to the calibrated expected return, not mean-variance.
    That is the whole point: across 2B and 2E, every MVO arm blew the drawdown gate whatever alpha it
    was fed, while this construction improved on every dimension. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import score_calibration as sc
    anchor = anchor or date.today().isoformat()
    try:
        scores, sectors = _qv_scores_at(anchor)
        if len(scores) < 20:
            return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor}
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            calib = sc.calibrator_from_db(conn, anchor)
            ev_map = calib.fit_walk_forward(anchor)
            if ev_map is None:
                # REFUSE rather than fall back to the raw score. In the backtest a fallback was
                # correct (early anchors had no history); for a sealed forward book it would silently
                # seal arm A's construction under arm C's model_version, and the ledger would carry a
                # year of evidence about the wrong thing.
                return {"ok": False, "error": "calibration_unavailable", "anchor": anchor,
                        "n_prior_anchors": calib.n_prior(anchor),
                        "min_required": calib.min_prior,
                        "hint": "run scripts/backfill_score_calibration.py first"}
            bins = sc.assign_bins(scores, sectors)
            alpha = {s: ev_map[b] for s, b in bins.items() if b in ev_map}
            # long-only: keep the positive-expected-return names, weight proportional to E[r], then
            # project onto the SAME name/sector caps the production book uses so the two are
            # comparable on everything except the alpha and the weighting rule.
            pos = {s: v for s, v in alpha.items() if v is not None and v > 0}
            if len(pos) < 20:
                return {"ok": False, "error": "degenerate_alpha", "anchor": anchor, "n_pos": len(pos)}
            weights = bc._project_lo(pos, sectors, bc.NAME_CAP, bc.SECTOR_CAP)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            # THE CAPS MUST NOT BIND, or this book stops being the thing that was measured. Arm C as
            # backtested was UNCAPPED proportional weighting; the caps are applied here only so the
            # track is comparable to `qv_active:v1` on everything except alpha and weighting rule.
            # Verified identical (L1 = 0) at the registration anchor -- 2,492 positions, max name
            # 0.00068 against a 0.05 cap, max sector 0.180 against 0.25. Because bins are
            # WITHIN-sector, sector weight tracks sector SIZE, so binding would take a large shift in
            # universe composition. If it ever happens the forward track has silently diverged from
            # the measured construction, so it is surfaced rather than left to be discovered later.
            _tot = sum(pos.values()) or 1.0
            _uncapped = {k: v / _tot for k, v in pos.items()}
            _l1 = sum(abs(weights.get(k, 0.0) - _uncapped.get(k, 0.0))
                      for k in set(weights) | set(_uncapped))
            _caps_bind = _l1 > 1e-9
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights,
                                            sectors, region)
            bench = fl.persist_benchmark_book(conn, anchor, model_version, book_type, scores,
                                              sectors, region)
    except Exception as e:
        log.warning("persist_calibrated_active_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_names": len(scores), "n_positions": len(weights),
            "n_prior_anchors": calib.n_prior(anchor),
            "caps_bind": _caps_bind,
            "caps_l1_vs_uncapped": round(_l1, 9),
            "caps_note": ("CAPS BOUND — this book has DIVERGED from the construction that was "
                          "measured (arm C was uncapped); disclose before reading the track"
                          if _caps_bind else "caps non-binding — identical to the measured arm C"),
            "status": "FORWARD-REGISTERED CANDIDATE — not adopted; qv_active:v1 remains the book",
            "readout": "BENCHMARK-RELATIVE — subtract the sector-matched universe",
            "benchmark": QV_CALIB_BENCHMARK,
            "benchmark_seal": bench,
            "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# ---- E1: the long-only EXCLUSION book — FORWARD-REGISTERED, not adopted ------------------------

QV_EXCL_MODEL_VERSION = "qv_excl_active:v1"
QV_EXCL_BOOK_TYPE = "qv_excl_lo"
QV_EXCL_BENCHMARK = QV_ACTIVE_BENCHMARK
QV_EXCL_N_BINS = 10
QV_EXCL_DROP_BELOW = 1          # keep decile >= 1, i.e. exclude D0 only. FROZEN at registration.


def persist_exclusion_active_book(anchor: str | None = None, *,
                                  model_version: str = QV_EXCL_MODEL_VERSION,
                                  book_type: str = QV_EXCL_BOOK_TYPE, region: str = "us") -> dict:
    """FREE. Build + persist + SEAL arm E1: exclude the bottom within-sector decile, equal-weight the
    rest. Long-only, benchmark-relative. Never raises.

    WHAT THIS IS. The QV signal's harvestable content is AVOIDANCE — D0 runs -1.02%/mo (t -4.26) and
    carries 88% of the top-minus-bottom spread — and it sits on the side that cannot be borrowed. E1
    is the long-only expression of that: hold almost the whole universe, minus the worst decile.

    IT EARNS LESS RETURN THAN THE PRODUCTION BOOK, BY DESIGN. Measured over 259 months: +1.15%/yr
    active vs `qv_active:v1`'s +1.78%. The case is IR (0.784 vs 0.620) bought with 51% of the
    tracking error, 48% of the turnover and 2.7x the position count. Anyone reading this track's
    return in isolation and concluding it is worse has measured the wrong thing.

    NOT ADOPTED, AND ITS FORWARD TEST CANNOT PROVE IT. It missed its backtest bar (0.824 vs a
    pre-declared 0.90) and the KILL stands. This track exists on an explicit instruction, under
    `docs/forecasting/prereg-forward-exclusion-v1.md`, which is deliberately ASYMMETRIC: measured
    power says no return-based criterion is decidable on this effect size inside a practical horizon
    (the IR statistic tops out ~0.80 at fifteen years), so the registration verifies the MECHANISM —
    turnover, tracking error, breadth — and carries a KILL but NO adopt gate.

    The construction is FROZEN: 10 within-sector bins, exclude bin 0, equal weight, production caps.
    """
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import score_calibration as sc
    anchor = anchor or date.today().isoformat()
    try:
        scores, sectors = _qv_scores_at(anchor)
        if len(scores) < 20:
            return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor}
        # Decile ranks come from THIS anchor's own cross-section — a rank needs no history, so the
        # construction is PIT without any lookback at all.
        bins = sc.assign_bins(scores, sectors, n_bins=QV_EXCL_N_BINS)
        keep = {s: 1.0 for s, b in bins.items() if b >= QV_EXCL_DROP_BELOW}
        if len(keep) < 20:
            return {"ok": False, "error": "degenerate_universe", "n_keep": len(keep),
                    "anchor": anchor}
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            weights = bc._project_lo(keep, sectors, bc.NAME_CAP, bc.SECTOR_CAP)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights,
                                            sectors, region)
            bench = fl.persist_benchmark_book(conn, anchor, model_version, book_type, scores,
                                              sectors, region)
            if not (bench or {}).get("ok"):
                # A benchmark-relative book without its benchmark publishes MARKET BETA. Surface it
                # rather than leaving the pair half-sealed.
                log.warning("exclusion book %s sealed WITHOUT its benchmark: %s", anchor, bench)
    except Exception as e:
        log.warning("persist_exclusion_active_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_scored": len(scores), "n_kept": len(keep), "n_positions": len(weights),
            "excluded_decile_below": QV_EXCL_DROP_BELOW, "n_bins": QV_EXCL_N_BINS,
            "status": "FORWARD-REGISTERED, mechanism-verified only — NOT adopted; "
                      "qv_active:v1 remains the book",
            "readout": "BENCHMARK-RELATIVE — subtract the sector-matched universe. Expect LOWER "
                       "active return than qv_active:v1 (+1.15% vs +1.78% backtested); the case is "
                       "IR, turnover and capacity",
            "benchmark": QV_EXCL_BENCHMARK, "benchmark_seal": bench,
            "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}
