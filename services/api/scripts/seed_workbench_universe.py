#!/usr/bin/env python3
"""
seed_workbench_universe.py — stage and admit workbench instruments.

The workbench can only price *accumulating* share classes, because our price
history is close-only and a distributing fund's income would be silently
dropped. Whether a given listing accumulates or distributes is a fact about the
fund, and it is not recorded anywhere in this repository.

So this script does not guess. It stages candidates as **unverified and not
admitted**, and admission is a separate, explicit act that requires a cited
source. The result is that verification shows up as visible work rather than
disappearing into a default, and an un-admitted instrument produces a refusal
rather than a wrong number.

Stage the candidate list (safe, idempotent, admits nothing):
    PYTHONPATH=. python scripts/seed_workbench_universe.py --stage

Admit one instrument after checking its factsheet or KID:
    PYTHONPATH=. python scripts/seed_workbench_universe.py \
        --admit SXR8 --policy accumulating \
        --source "iShares Core S&P 500 UCITS ETF KID, retrieved 2026-08-23"

Show current state:
    PYTHONPATH=. python scripts/seed_workbench_universe.py --list
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

from app.db import get_engine

# Candidates only. Every entry is staged unverified; none is admitted here.
# Asset classes are descriptive labels, not claims about share class.
CANDIDATES: list[tuple[str, str, str, str]] = [
    ("SPYI", "SPDR MSCI ACWI IMI UCITS ETF", "global_equity", "USD"),
    ("SXR8", "iShares Core S&P 500 UCITS ETF", "us_equity", "USD"),
    ("EXUS", "Xtrackers MSCI World ex USA UCITS ETF", "developed_ex_us_equity", "USD"),
    ("IS3N", "iShares Core MSCI EM IMI UCITS ETF", "emerging_equity", "USD"),
    ("ZPRR", "SPDR MSCI USA Small Cap Value Weighted UCITS ETF", "us_small_value", "USD"),
    ("EUNH", "iShares Core Euro Government Bond UCITS ETF", "eur_government_bond", "EUR"),
    ("IBCI", "iShares Euro Inflation Linked Govt Bond UCITS ETF", "eur_inflation_linked", "EUR"),
    ("XEON", "Xtrackers EUR Overnight Rate Swap UCITS ETF", "eur_cash", "EUR"),
    ("EGLN", "iShares Physical Gold ETC", "gold", "USD"),
]

VALID_POLICIES = {"accumulating", "distributing", "unverified"}


def stage(region: str) -> int:
    eng = get_engine()
    with eng.connect() as conn:
        for symbol, name, asset_class, currency in CANDIDATES:
            conn.execute(
                text(
                    """
                    INSERT INTO workbench_instrument
                        (symbol, region, display_name, currency, asset_class,
                         distribution_policy, admitted, refusal_reason)
                    VALUES (:s, :r, :n, :c, :a, 'unverified', :false_val,
                            'distribution_policy_unverified')
                    ON CONFLICT (symbol, region) DO UPDATE SET
                        display_name = excluded.display_name,
                        currency     = excluded.currency,
                        asset_class  = excluded.asset_class
                    """
                ),
                {
                    "s": symbol, "r": region, "n": name,
                    "c": currency, "a": asset_class, "false_val": False,
                },
            )
        conn.commit()
    print(f"staged {len(CANDIDATES)} candidates (none admitted)")
    print("Admit each only after checking its factsheet or KID:")
    print('  --admit SXR8 --policy accumulating --source "…KID, retrieved …"')
    return 0


def admit(symbol: str, region: str, policy: str, source: str) -> int:
    if policy not in VALID_POLICIES:
        print(f"policy must be one of {sorted(VALID_POLICIES)}", file=sys.stderr)
        return 2
    if policy == "accumulating" and not source.strip():
        print("a source is required to admit an instrument", file=sys.stderr)
        return 2

    admitted = policy == "accumulating"
    reason = (
        None
        if admitted
        else f"{policy}_share_class_income_not_in_close_only_price_history"
    )

    eng = get_engine()
    with eng.connect() as conn:
        result = conn.execute(
            text(
                """
                UPDATE workbench_instrument
                SET distribution_policy = :p,
                    admitted = :adm,
                    refusal_reason = :reason,
                    display_name = COALESCE(display_name, :sym)
                WHERE symbol = :sym AND region = :region
                """
            ),
            {"p": policy, "adm": admitted, "reason": reason, "sym": symbol.upper(), "region": region},
        )
        conn.commit()
    if result.rowcount == 0:
        print(f"{symbol} is not staged; run --stage first", file=sys.stderr)
        return 1

    verb = "ADMITTED" if admitted else "recorded, not admitted"
    print(f"{symbol}: {policy} — {verb}")
    print(f"  source: {source.strip() or '(none)'}")
    return 0


def show(region: str) -> int:
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT symbol, display_name, distribution_policy, admitted, refusal_reason "
                "FROM workbench_instrument WHERE region = :r ORDER BY symbol"
            ),
            {"r": region},
        ).fetchall()
    if not rows:
        print("nothing staged")
        return 0
    admitted = sum(1 for r in rows if r[3])
    print(f"{len(rows)} staged, {admitted} admitted\n")
    for symbol, name, policy, is_admitted, reason in rows:
        mark = "OK " if is_admitted else "   "
        print(f"{mark}{symbol:6} {policy:14} {name or ''}")
        if not is_admitted and reason:
            print(f"       └─ {reason}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default="us")
    parser.add_argument("--stage", action="store_true", help="stage candidates, admitting none")
    parser.add_argument("--list", action="store_true", help="show current state")
    parser.add_argument("--admit", metavar="SYMBOL")
    parser.add_argument("--policy", choices=sorted(VALID_POLICIES))
    parser.add_argument("--source", default="", help="where the policy was verified")
    args = parser.parse_args()

    if args.stage:
        return stage(args.region)
    if args.admit:
        if not args.policy:
            parser.error("--admit requires --policy")
        return admit(args.admit, args.region, args.policy, args.source)
    if args.list:
        return show(args.region)
    parser.error("one of --stage, --admit or --list is required")


if __name__ == "__main__":
    raise SystemExit(main())
