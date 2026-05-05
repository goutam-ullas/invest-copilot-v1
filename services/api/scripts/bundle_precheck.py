"""Bundle 2026-05-04 precheck — verify each symbol has the data the LA
pipeline needs before triggering a batch run.

Prints a per-symbol matrix: for each prerequisite, ✓ if present, ✗ if
missing. Read-only — no LLM, no API mutations, no DB writes.

Usage:
  PYTHONPATH=. python -m scripts.bundle_precheck \\
    --symbols=AAPL,NVDA,TSLA[,...] [--region=us]

Or run with no flag to use the cohort defined in the plan file.
"""
from __future__ import annotations

import sys
import argparse
from sqlalchemy import text

from app.db import get_engine

# Plan cohort (11 equities, 3 ETFs)
DEFAULT_EQUITIES = [
    "AAPL", "NVDA", "MSFT", "TSLA", "JPM",
    "JNJ", "XOM", "COST", "KO", "UBER", "AMZN",
]
DEFAULT_ETFS = ["VOO", "AGG", "GLD"]


def _safe_count(conn, sql: str, params: dict, label: str) -> tuple[int, str | None]:
    """Run a count query; return (count, error_msg). Each in fresh txn."""
    try:
        return int(conn.execute(text(sql), params).scalar_one() or 0), None
    except Exception as e:
        # psycopg2 marks the txn aborted; caller should use a fresh conn
        return 0, str(e).split("\n")[0][:80]


def precheck_equity(symbol: str, region: str = "us") -> dict:
    """Return prereq status dict for a single equity symbol."""
    eng = get_engine()
    sym = symbol.upper()
    out: dict = {"symbol": sym}

    # latest_levered_beta (audit fix #3)
    with eng.connect() as conn:
        out["beta_row"], _ = _safe_count(
            conn,
            "SELECT count(*) FROM symbol_beta WHERE symbol=:s AND region=:r",
            {"s": sym, "r": region}, "symbol_beta"
        )

    # screen_results (price/sector/market cap)
    with eng.connect() as conn:
        out["screen_results"], _ = _safe_count(
            conn,
            "SELECT count(*) FROM screen_results WHERE symbol=:s",
            {"s": sym}, "screen_results"
        )

    # filing_risk_factors (Item 1A)
    with eng.connect() as conn:
        out["risk_factors"], err = _safe_count(
            conn,
            "SELECT count(*) FROM filing_risk_factors WHERE symbol=:s",
            {"s": sym}, "filing_risk_factors"
        )
        out["risk_factors_err"] = err

    # filing_opportunities (Item 7)
    with eng.connect() as conn:
        out["opportunities"], err = _safe_count(
            conn,
            "SELECT count(*) FROM filing_opportunities WHERE symbol=:s",
            {"s": sym}, "filing_opportunities"
        )
        out["opportunities_err"] = err

    # earnings_transcript_signals (last 4 quarters). The script previously
    # queried `transcript_signals`, which doesn't exist — the actual table
    # is named `earnings_transcript_signals`. Result: precheck always
    # reported ✗ for transcripts even when fully populated.
    with eng.connect() as conn:
        out["transcripts"], err = _safe_count(
            conn,
            "SELECT count(*) FROM earnings_transcript_signals WHERE symbol=:s",
            {"s": sym}, "earnings_transcript_signals"
        )
        out["transcripts_err"] = err

    # company_segments (FMP)
    with eng.connect() as conn:
        out["segments"], err = _safe_count(
            conn,
            "SELECT count(*) FROM company_segments WHERE symbol=:s",
            {"s": sym}, "company_segments"
        )
        out["segments_err"] = err

    # symbol_assumptions (calibrator)
    with eng.connect() as conn:
        out["assumptions"], err = _safe_count(
            conn,
            "SELECT count(*) FROM symbol_assumptions WHERE symbol=:s",
            {"s": sym}, "symbol_assumptions"
        )
        out["assumptions_err"] = err

    # market_price_daily (need ≥250 rows for clean beta later)
    with eng.connect() as conn:
        out["price_history"], _ = _safe_count(
            conn,
            "SELECT count(*) FROM market_price_daily WHERE symbol=:s AND region=:r",
            {"s": sym, "r": region}, "market_price_daily"
        )

    return out


def precheck_etf(symbol: str, region: str = "us") -> dict:
    """ETFs only need screen_results + price_history."""
    eng = get_engine()
    sym = symbol.upper()
    out: dict = {"symbol": sym, "is_etf": True}
    with eng.connect() as conn:
        out["screen_results"], _ = _safe_count(
            conn,
            "SELECT count(*) FROM screen_results WHERE symbol=:s",
            {"s": sym}, "screen_results"
        )
    with eng.connect() as conn:
        out["price_history"], _ = _safe_count(
            conn,
            "SELECT count(*) FROM market_price_daily WHERE symbol=:s AND region=:r",
            {"s": sym, "r": region}, "market_price_daily"
        )
    return out


def _fmt_check(n: int, threshold: int = 1) -> str:
    return "✓" if n >= threshold else "✗"


def render_equity_matrix(rows: list[dict]) -> None:
    cols = [
        ("symbol", 7, lambda r: r["symbol"]),
        ("beta", 5, lambda r: _fmt_check(r["beta_row"])),
        ("screen", 7, lambda r: _fmt_check(r["screen_results"])),
        ("risks", 6, lambda r: _fmt_check(r["risk_factors"])),
        ("opps", 5, lambda r: _fmt_check(r["opportunities"])),
        ("transc", 7, lambda r: _fmt_check(r["transcripts"])),
        ("segm", 5, lambda r: _fmt_check(r["segments"])),
        ("assump", 7, lambda r: _fmt_check(r["assumptions"])),
        ("prices", 7, lambda r: f"{r['price_history']}d"),
    ]
    header = "  ".join(name.ljust(width) for name, width, _ in cols)
    print(header)
    print("  ".join("-" * w for _, w, _ in cols))
    for r in rows:
        line = "  ".join(getter(r).ljust(width) for _, width, getter in cols)
        print(line)


def render_etf_matrix(rows: list[dict]) -> None:
    print(f"\n{'symbol':<7}  {'screen':<7}  {'prices':<8}")
    print("-" * 26)
    for r in rows:
        print(f"{r['symbol']:<7}  {_fmt_check(r['screen_results']):<7}  {r['price_history']}d")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default=None, help="Comma-separated symbols (overrides default cohort)")
    parser.add_argument("--region", default="us")
    parser.add_argument("--equity-only", action="store_true")
    parser.add_argument("--etf-only", action="store_true")
    args = parser.parse_args()

    if args.symbols:
        # Single list applies to whichever path matches the names
        custom = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        # Heuristic: assume custom is equity unless --etf-only
        equities = [] if args.etf_only else custom
        etfs = custom if args.etf_only else []
    else:
        equities = [] if args.etf_only else DEFAULT_EQUITIES
        etfs = [] if args.equity_only else DEFAULT_ETFS

    if equities:
        print(f"\n=== Equities ({len(equities)}) — prerequisite matrix ===\n")
        rows = [precheck_equity(s, args.region) for s in equities]
        render_equity_matrix(rows)
        # Suggest fixes
        print("\n=== Per-symbol followups (if any) ===")
        for r in rows:
            misses = []
            if r["risk_factors"] == 0:
                misses.append("risk_factors_engine.extract_risks")
            if r["opportunities"] == 0:
                misses.append("opportunities_engine.extract_opportunities")
            if r["transcripts"] == 0:
                misses.append("transcript_extraction.extract_transcript_signals")
            if r["segments"] == 0:
                misses.append("segment_engine.refresh_segments([sym])")
            if r["assumptions"] == 0:
                misses.append("assumption_calibrator.calibrate_symbol")
            if r["screen_results"] == 0:
                misses.append("[BLOCKING] screen_results — need screener run")
            if misses:
                print(f"  {r['symbol']}: {', '.join(misses)}")

    if etfs:
        print(f"\n=== ETFs ({len(etfs)}) — minimal prereqs ===")
        etf_rows = [precheck_etf(s, args.region) for s in etfs]
        render_etf_matrix(etf_rows)


if __name__ == "__main__":
    main()
