from __future__ import annotations

"""Guidance consistency engine (Tier B3.a — SELF_REPORTED track record).

For each symbol, joins past `forward_guidance.revenue_direction` (from
`earnings_transcript_signals`) against the subsequent quarter's actual
EPS surprise (from `earnings_actuals.surprise_pct`) to score whether
management is chronically over-promising, chronically sandbagging, or
directionally credible.

Why this matters: the Lead Analyst reads management's guidance verbatim
from transcripts. Without a credibility prior the LA has no basis to
discount a chronically over-promised "raised" guidance vs an
infrequently raised but reliably hit one. This signal answers "should I
trust management's forward statements" with a structured number rather
than the LA having to vibe-check it from individual transcripts.

Algorithm:
  For each quarter Q in symbol's history that has BOTH:
    - forward_guidance.revenue_direction in {raised, maintained, lowered}
    - a Q+1 actual on earnings_actuals (surprise_pct vs consensus)
  Classify the pair:
    - HIT     : guidance direction matched outturn (|surprise_pct| <= tol),
                OR raised+beat (surprise > +tol), OR lowered+miss (surprise < -tol)
    - MISS    : direction contradicted (raised+miss / lowered+beat)
    - OVER_PROMISE : raised + miss > 5%   (subset of MISS)
    - SANDBAG      : lowered + beat > 5%  (subset of MISS in spirit, but bullish)
  Compute credibility_score = hits / (hits + misses); band by score.

Default OFF (GUIDANCE_CONSISTENCY_ENABLED) until empirically validated
end-to-end. Entry points return {"ok": bool} / dict | None — never raise.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

GUIDANCE_CONSISTENCY_ENABLED = os.getenv(
    "GUIDANCE_CONSISTENCY_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Tolerance for "in-line" outturn — within ±N% of consensus is treated as
# "hit" regardless of guidance direction (matches industry "in-line"
# convention). Raises beyond +tol count as beats; misses beyond -tol count
# as misses.
_INLINE_TOL_PCT = float(os.getenv("GUIDANCE_CONSISTENCY_INLINE_TOL_PCT", "2.0"))

# Threshold above which a (raised → miss) qualifies as OVER_PROMISE — i.e.
# the call wasn't just slightly soft, management materially over-promised.
_OVER_PROMISE_MISS_PCT = float(
    os.getenv("GUIDANCE_CONSISTENCY_OVER_PROMISE_MISS_PCT", "5.0")
)
# Mirror for sandbag classification.
_SANDBAG_BEAT_PCT = float(
    os.getenv("GUIDANCE_CONSISTENCY_SANDBAG_BEAT_PCT", "5.0")
)

# Minimum n_quarters to assign a non-INSUFFICIENT band. Fewer than this
# and the signal is too noisy to act on.
_MIN_QUARTERS_FOR_BAND = int(
    os.getenv("GUIDANCE_CONSISTENCY_MIN_QUARTERS_FOR_BAND", "4")
)

_MODEL_VERSION = "guidance_consistency:v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _quarter_sort_key(qlabel: str) -> tuple[int, int]:
    """Convert '2025Q3' → (2025, 3) for chronological sorting. Safe on
    malformed strings (returns (0, 0)) so the engine doesn't crash on a
    legacy row."""
    try:
        y, q = qlabel.split("Q")
        return (int(y), int(q))
    except (ValueError, AttributeError):
        return (0, 0)


def _next_quarter(qlabel: str) -> str | None:
    """'2025Q3' → '2025Q4', '2025Q4' → '2026Q1'. Returns None on parse
    failure."""
    try:
        y, q = qlabel.split("Q")
        y, q = int(y), int(q)
        if q == 4:
            return f"{y + 1}Q1"
        return f"{y}Q{q + 1}"
    except (ValueError, AttributeError):
        return None


def _classify_pair(
    guidance_direction: str,
    surprise_pct: float,
) -> tuple[str, str]:
    """Return (outcome, classification) where outcome is HIT|MISS|INLINE
    and classification is a finer label (OVER_PROMISE / SANDBAG / etc.)
    surfaced in per_quarter_records."""
    in_line = abs(surprise_pct) <= _INLINE_TOL_PCT
    beat = surprise_pct > _INLINE_TOL_PCT
    miss = surprise_pct < -_INLINE_TOL_PCT

    if guidance_direction == "raised":
        if beat:
            return ("HIT", "raise_then_beat")
        if in_line:
            # Raised but only in-line — directional but soft
            return ("HIT", "raise_then_inline")
        # miss
        if surprise_pct <= -_OVER_PROMISE_MISS_PCT:
            return ("MISS", "OVER_PROMISE")
        return ("MISS", "raise_then_soft_miss")
    if guidance_direction == "lowered":
        if miss:
            return ("HIT", "lower_then_miss")
        if in_line:
            return ("HIT", "lower_then_inline")
        # beat
        if surprise_pct >= _SANDBAG_BEAT_PCT:
            return ("MISS", "SANDBAG")
        return ("MISS", "lower_then_soft_beat")
    # maintained
    if in_line:
        return ("HIT", "maintain_then_inline")
    if beat:
        return ("MISS", "maintain_then_beat")
    return ("MISS", "maintain_then_miss")


def _band_for_score(score: float, n_quarters: int) -> str:
    if n_quarters < _MIN_QUARTERS_FOR_BAND:
        return "INSUFFICIENT"
    if score >= 75.0:
        return "HIGH"
    if score >= 50.0:
        return "MEDIUM"
    return "LOW"


def _build_summary(
    *,
    n_quarters: int,
    hits: int,
    misses: int,
    over_promise: int,
    sandbag: int,
    band: str,
) -> str:
    """One-line LA-prompt summary."""
    if band == "INSUFFICIENT":
        return (
            f"Insufficient guidance history (only {n_quarters} quarter(s) "
            f"with both forward_guidance and a subsequent earnings actual)."
        )
    pct = (100.0 * hits / max(1, hits + misses))
    out = (
        f"Management guided correctly {hits}/{hits + misses} of last "
        f"{n_quarters} quarters ({pct:.0f}% credibility, band {band})."
    )
    if over_promise > 0:
        out += f" {over_promise} systematic over-promise pattern(s)."
    if sandbag > 0:
        out += f" {sandbag} sandbag pattern(s)."
    return out


def _fetch_history(conn, symbol: str, region: str) -> list[dict]:
    """Pull all transcript-derived forward_guidance rows for the symbol +
    the matching Q+1 actual surprise. Returns a list of records sorted
    chronologically (oldest first)."""
    rows = conn.execute(text("""
        SELECT quarter_label, forward_guidance, call_date
        FROM earnings_transcript_signals
        WHERE symbol = :sym
        ORDER BY quarter_label ASC
    """), {"sym": symbol}).fetchall()

    if not rows:
        return []

    # Index actuals by (symbol, period_end-prefix) — period_end is a date
    # string; for Q3 2025 it might be '2025-09-30'. We map quarter labels
    # to period_end by year+quarter→end-of-quarter date heuristic.
    actuals_rows = conn.execute(text("""
        SELECT period_end, surprise_pct, actual_eps, estimated_eps
        FROM earnings_actuals
        WHERE symbol = :sym AND surprise_pct IS NOT NULL
    """), {"sym": symbol}).fetchall()

    actuals_by_quarter: dict[str, dict] = {}
    for ar in actuals_rows:
        pend = ar[0]
        if not pend:
            continue
        qlbl = _quarter_label_from_period_end(pend)
        if not qlbl:
            continue
        actuals_by_quarter[qlbl] = {
            "period_end": pend,
            "surprise_pct": float(ar[1]) if ar[1] is not None else None,
            "actual_eps": float(ar[2]) if ar[2] is not None else None,
            "estimated_eps": float(ar[3]) if ar[3] is not None else None,
        }

    out: list[dict] = []
    for r in rows:
        qlbl = r[0]
        fg = r[1]
        if isinstance(fg, str):
            try:
                fg = json.loads(fg)
            except json.JSONDecodeError:
                continue
        if not isinstance(fg, dict):
            continue
        direction = fg.get("revenue_direction")
        if direction not in ("raised", "maintained", "lowered"):
            continue
        nq = _next_quarter(qlbl)
        if not nq:
            continue
        actual = actuals_by_quarter.get(nq)
        if not actual or actual.get("surprise_pct") is None:
            continue
        out.append({
            "guidance_quarter": qlbl,
            "outturn_quarter": nq,
            "guidance_direction": direction,
            "surprise_pct": actual["surprise_pct"],
            "period_end": actual["period_end"],
        })
    return out


def _quarter_label_from_period_end(period_end: str) -> str | None:
    """Map '2025-09-30' / '2025-09' → '2025Q3'. Returns None on parse fail."""
    if not period_end or not isinstance(period_end, str):
        return None
    raw = period_end.strip()
    # 'YYYY-MM-DD' or 'YYYY-MM'
    parts = raw.split("-")
    if len(parts) < 2:
        return None
    try:
        y = int(parts[0])
        m = int(parts[1])
    except ValueError:
        return None
    if m in (1, 2, 3):
        return f"{y}Q1"
    if m in (4, 5, 6):
        return f"{y}Q2"
    if m in (7, 8, 9):
        return f"{y}Q3"
    if m in (10, 11, 12):
        return f"{y}Q4"
    return None


def compute_guidance_consistency(symbol: str, region: str = "us") -> dict | None:
    """Compute the consistency signal for a single symbol. Returns None when
    the symbol has too few records (no_data). Best-effort — never raises."""
    if not GUIDANCE_CONSISTENCY_ENABLED:
        return None

    try:
        eng = get_engine()
        with eng.connect() as conn:
            records = _fetch_history(conn, symbol.upper(), region)
    except Exception as e:
        log.warning("guidance_consistency fetch_history(%s) failed: %s", symbol, e)
        return None

    if not records:
        return None

    hits = 0
    misses = 0
    over_promise = 0
    sandbag = 0
    per_quarter: list[dict] = []
    for rec in records:
        outcome, classification = _classify_pair(
            rec["guidance_direction"], rec["surprise_pct"],
        )
        per_quarter.append({
            "guidance_quarter": rec["guidance_quarter"],
            "outturn_quarter": rec["outturn_quarter"],
            "guidance_direction": rec["guidance_direction"],
            "surprise_pct": round(rec["surprise_pct"], 2),
            "outcome": outcome,
            "classification": classification,
        })
        if outcome == "HIT":
            hits += 1
        else:
            misses += 1
        if classification == "OVER_PROMISE":
            over_promise += 1
        elif classification == "SANDBAG":
            sandbag += 1

    n = hits + misses
    score = (100.0 * hits / max(1, n)) if n > 0 else 0.0
    band = _band_for_score(score, n)
    summary = _build_summary(
        n_quarters=n, hits=hits, misses=misses,
        over_promise=over_promise, sandbag=sandbag, band=band,
    )

    return {
        "symbol": symbol.upper(),
        "region": region,
        "n_quarters_analyzed": n,
        "hits_count": hits,
        "misses_count": misses,
        "over_promise_count": over_promise,
        "sandbag_count": sandbag,
        "credibility_score": round(score, 1),
        "band": band,
        "per_quarter_records": per_quarter,
        "summary": summary,
        "model_version": _MODEL_VERSION,
    }


def _write_row(conn, sig: dict) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    payload = {
        "symbol": sig["symbol"],
        "region": sig["region"],
        "n_quarters_analyzed": sig["n_quarters_analyzed"],
        "hits_count": sig["hits_count"],
        "misses_count": sig["misses_count"],
        "over_promise_count": sig["over_promise_count"],
        "sandbag_count": sig["sandbag_count"],
        "credibility_score": sig["credibility_score"],
        "band": sig["band"],
        "per_quarter_records": json.dumps(sig.get("per_quarter_records") or []),
        "summary": sig.get("summary"),
        "model_version": sig["model_version"],
        "ts": _now_iso(),
    }
    if is_sqlite:
        conn.execute(text("""
            INSERT OR REPLACE INTO guidance_consistency
              (symbol, region, n_quarters_analyzed,
               hits_count, misses_count, over_promise_count, sandbag_count,
               credibility_score, band, per_quarter_records, summary,
               model_version, run_ts)
            VALUES
              (:symbol, :region, :n_quarters_analyzed,
               :hits_count, :misses_count, :over_promise_count, :sandbag_count,
               :credibility_score, :band, :per_quarter_records, :summary,
               :model_version, :ts)
        """), payload)
    else:
        conn.execute(text("""
            INSERT INTO guidance_consistency
              (symbol, region, n_quarters_analyzed,
               hits_count, misses_count, over_promise_count, sandbag_count,
               credibility_score, band, per_quarter_records, summary,
               model_version, run_ts)
            VALUES
              (:symbol, :region, :n_quarters_analyzed,
               :hits_count, :misses_count, :over_promise_count, :sandbag_count,
               :credibility_score, :band, CAST(:per_quarter_records AS jsonb),
               :summary, :model_version, :ts)
            ON CONFLICT (symbol, region) DO UPDATE SET
               n_quarters_analyzed = EXCLUDED.n_quarters_analyzed,
               hits_count          = EXCLUDED.hits_count,
               misses_count        = EXCLUDED.misses_count,
               over_promise_count  = EXCLUDED.over_promise_count,
               sandbag_count       = EXCLUDED.sandbag_count,
               credibility_score   = EXCLUDED.credibility_score,
               band                = EXCLUDED.band,
               per_quarter_records = EXCLUDED.per_quarter_records,
               summary             = EXCLUDED.summary,
               model_version       = EXCLUDED.model_version,
               run_ts              = EXCLUDED.run_ts
        """), payload)


def run_guidance_consistency_refresh(
    symbols: Iterable[str] | None = None,
    region: str = "us",
) -> dict:
    """Batch entry point — compute the consistency signal for each symbol in
    the iterable and persist. When `symbols` is None, sweeps every symbol
    present in earnings_transcript_signals."""
    if not GUIDANCE_CONSISTENCY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        with eng.connect() as conn:
            if symbols is None:
                rows = conn.execute(text(
                    "SELECT DISTINCT symbol FROM earnings_transcript_signals "
                    "WHERE symbol IS NOT NULL"
                )).fetchall()
                symbols = [str(r[0]).upper() for r in rows if r[0]]
            written = 0
            skipped_no_data = 0
            for sym in symbols:
                sym = (sym or "").strip().upper()
                if not sym:
                    continue
                sig = compute_guidance_consistency(sym, region=region)
                if not sig:
                    skipped_no_data += 1
                    continue
                _write_row(conn, sig)
                written += 1
            conn.commit()
        return {
            "ok": True,
            "written": written,
            "skipped_no_data": skipped_no_data,
        }
    except Exception as e:
        log.exception("run_guidance_consistency_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_guidance_consistency(symbol: str, region: str = "us") -> dict | None:
    """Read the latest cached consistency signal for the briefing. None-safe."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM guidance_consistency "
                "WHERE symbol = :s AND region = :r "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"s": symbol.upper(), "r": region}).fetchone()
        if not row:
            return None
        m = dict(row._mapping)

        def _maybe_parse(v: Any) -> Any:
            if v is None or isinstance(v, (dict, list)):
                return v
            try:
                return json.loads(v)
            except Exception:
                return v

        return {
            "symbol": m.get("symbol"),
            "n_quarters_analyzed": m.get("n_quarters_analyzed"),
            "hits_count": m.get("hits_count"),
            "misses_count": m.get("misses_count"),
            "over_promise_count": m.get("over_promise_count"),
            "sandbag_count": m.get("sandbag_count"),
            "credibility_score": m.get("credibility_score"),
            "band": m.get("band"),
            "per_quarter_records": _maybe_parse(m.get("per_quarter_records")) or [],
            "summary": m.get("summary"),
            "as_of": m.get("run_ts").isoformat()
                if hasattr(m.get("run_ts"), "isoformat") else str(m.get("run_ts")),
        }
    except Exception as e:
        log.warning("fetch_guidance_consistency(%s) failed: %s", symbol, e)
        return None
