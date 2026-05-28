"""B3.a post-backfill smoke: rerun guidance_consistency_engine across
all symbols with transcript history, then report the band distribution
and the top credible / low-credibility names.

Run with:
    PYTHONPATH=. GUIDANCE_CONSISTENCY_ENABLED=1 \\
        .venv/bin/python -m scripts.smoke_guidance_consistency
"""
from __future__ import annotations

import logging
import os

# Load .env BEFORE app imports. Override empty env vars (not just unset
# ones) — see backfill_transcripts.py for the rationale.
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            _key = _k.strip()
            _val = _v.strip().strip("'").strip('"').split(" #")[0].strip()
            if not os.environ.get(_key):
                os.environ[_key] = _val

# Force-enable the flag for this smoke run; doesn't persist
os.environ["GUIDANCE_CONSISTENCY_ENABLED"] = "1"

from sqlalchemy import text  # noqa: E402

log = logging.getLogger("smoke_guidance_consistency")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def main() -> int:
    from app.db import get_engine
    from app.engines.guidance_consistency_engine import (
        run_guidance_consistency_refresh,
    )
    from app.migrations.runner import run_migrations

    # Ensure 0161 has applied on the target DB
    run_migrations()

    log.info("starting guidance_consistency_refresh against full universe")
    result = run_guidance_consistency_refresh(symbols=None, region="us")
    log.info("refresh result: %s", result)

    eng = get_engine()
    with eng.connect() as conn:
        # Band distribution
        rows = conn.execute(text("""
            SELECT band, COUNT(*) AS n,
                   AVG(credibility_score) AS avg_score,
                   AVG(n_quarters_analyzed) AS avg_qtrs
            FROM guidance_consistency
            GROUP BY band
            ORDER BY
              CASE band
                WHEN 'HIGH' THEN 1
                WHEN 'MEDIUM' THEN 2
                WHEN 'LOW' THEN 3
                WHEN 'INSUFFICIENT' THEN 4
                ELSE 5
              END
        """)).fetchall()
        print("\n=== Band distribution ===")
        for b, n, sc, q in rows:
            sc_str = f"{sc:.1f}" if sc is not None else "n/a"
            q_str = f"{q:.1f}" if q is not None else "n/a"
            print(f"  {b or '(null)'}: {n} symbols  avg_score={sc_str}  avg_qtrs={q_str}")

        # Highest-credibility names
        rows = conn.execute(text("""
            SELECT symbol, n_quarters_analyzed,
                   hits_count, misses_count, over_promise_count, sandbag_count,
                   credibility_score, band, summary
            FROM guidance_consistency
            WHERE band IN ('HIGH', 'MEDIUM')
            ORDER BY credibility_score DESC, n_quarters_analyzed DESC
            LIMIT 12
        """)).fetchall()
        print("\n=== Top credible (HIGH / MEDIUM) ===")
        for r in rows:
            print(
                f"  {r[0]:6} {r[1]}q  hits={r[2]} miss={r[3]} OP={r[4]} SB={r[5]} "
                f"score={r[6]} band={r[7]}"
            )

        # Lowest-credibility names
        rows = conn.execute(text("""
            SELECT symbol, n_quarters_analyzed,
                   hits_count, misses_count, over_promise_count, sandbag_count,
                   credibility_score, band, summary
            FROM guidance_consistency
            WHERE band = 'LOW'
            ORDER BY credibility_score ASC, n_quarters_analyzed DESC
            LIMIT 8
        """)).fetchall()
        print("\n=== Low credibility (LOW) ===")
        if rows:
            for r in rows:
                print(
                    f"  {r[0]:6} {r[1]}q  hits={r[2]} miss={r[3]} OP={r[4]} SB={r[5]} "
                    f"score={r[6]} band={r[7]}"
                )
        else:
            print("  none")

        # Systematic over-promise pattern (chronic over-promisers)
        rows = conn.execute(text("""
            SELECT symbol, n_quarters_analyzed,
                   over_promise_count, credibility_score, band
            FROM guidance_consistency
            WHERE over_promise_count >= 2
            ORDER BY over_promise_count DESC, n_quarters_analyzed DESC
            LIMIT 8
        """)).fetchall()
        print("\n=== Chronic over-promisers (OP >= 2 quarters) ===")
        if rows:
            for r in rows:
                print(
                    f"  {r[0]:6} {r[1]}q  OP={r[2]} score={r[3]} band={r[4]}"
                )
        else:
            print("  none")

        # Sandbaggers
        rows = conn.execute(text("""
            SELECT symbol, n_quarters_analyzed,
                   sandbag_count, credibility_score, band
            FROM guidance_consistency
            WHERE sandbag_count >= 2
            ORDER BY sandbag_count DESC, n_quarters_analyzed DESC
            LIMIT 8
        """)).fetchall()
        print("\n=== Sandbaggers (SB >= 2 quarters) ===")
        if rows:
            for r in rows:
                print(
                    f"  {r[0]:6} {r[1]}q  SB={r[2]} score={r[3]} band={r[4]}"
                )
        else:
            print("  none")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
