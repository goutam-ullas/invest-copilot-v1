#!/usr/bin/env python3
"""Accrue one anchor of ledger arm cells. GATED LLM SPEND.

The arms have been pre-registered since 2026-07-30 with a primary comparison, a
multiplicity plan and an 18-month kill criterion — and were accruing nothing,
because no writer existed. Every day without cells is a day added to a horizon
that already runs to 2027-07, so the useful thing this script does is start the
clock.

It records what each arm SAID at an anchor and seals the anchor write-once. It
does not score, rank, size, or trade; scoring happens later against realised
returns under a readout rule fixed before any outcome existed.

    python -m scripts.accrue_arm_anchor                    # DRY RUN — prices it
    python -m scripts.accrue_arm_anchor --go               # spend (needs the env gate)
    python -m scripts.accrue_arm_anchor --coverage         # read-only, costs nothing
    python -m scripts.accrue_arm_anchor --go --symbols=A,B # subset (smoke first)
    python -m scripts.accrue_arm_anchor --go --universe=ru # ru:v2 instead of mu:v1
    python -m scripts.accrue_arm_anchor --go --scope=smoke   # a test pass that
                                                             # cannot burn the anchor

Spending also requires ARMS_LLM_SPEND_AUTHORIZED=1; --go alone will not do it.
Two independent gates, because the estimate is the thing worth reading twice.
"""
from __future__ import annotations

import json
import sys


def main() -> int:
    # The usage ledger is a startup monkeypatch applied by main.py, so a
    # `python -m` entry point bypasses it and spends INVISIBLY. That is worse than
    # no meter: llm_usage read $0 through a batch really costing ~$0.10/symbol and
    # the zero was reported as "nothing spent" rather than "meter unplugged".
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run("arm anchor accrual")

    from app.evals import arm_accrual as aa
    from app.evals import arm_registry as ar

    args = sys.argv[1:]
    if "--coverage" in args:
        anchor = next((a.split("=", 1)[1] for a in args if a.startswith("--anchor=")), None)
        print(json.dumps(aa.coverage(anchor), indent=1))
        return 0

    symbols = None
    anchor = None
    scope = ""
    for a in args:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--anchor="):
            anchor = a.split("=", 1)[1]
        elif a.startswith("--scope="):
            scope = a.split("=", 1)[1]
        elif a == "--universe=ru":
            from app.evals import research_universe as ru
            symbols = list(ru.xe_coverable())

    go = "--go" in args
    res = aa.accrue_anchor(anchor=anchor, symbols=symbols, dry_run=not go, scope=scope)
    print(json.dumps(res, indent=1, default=str))

    if not go:
        print("\nDRY RUN. Nothing was sampled and nothing was written.")
        print(f"  arms          : {', '.join(res['arms'])}")
        print(f"  models        : {', '.join(sorted({ar.arm(a)['model'] for a in res['arms']}))}")
        print(f"  registration  : {ar.PRE_REGISTRATION['registration_id']} "
              f"({ar.registration_sha()[:8]})")
        print(f"  ESTIMATE      : ${res['estimate']['total_usd']} "
              f"over {res['n_symbols']} symbols")
        print("\nTo spend:  ARMS_LLM_SPEND_AUTHORIZED=1 "
              "python -m scripts.accrue_arm_anchor --go")
        return 0

    if not res.get("ok"):
        print(f"\nREFUSED: {res.get('error')} — {res.get('detail', '')}")
        return 1

    print(f"\nwritten {res['written']}/{res['attempted']} cells at {res['anchor']}")
    for aid, st in res["per_arm"].items():
        print(f"  {aid:22} written={st['written']:4} "
              f"no_sample={st['no_sample']:4} no_signal={st['no_signal']:4}")
    if res.get("n_skipped"):
        print(f"  {res['n_skipped']} symbol(s) had no PIT kernel — holistic-only there")
    for aid, seal in (res.get("seals") or {}).items():
        print(f"  seal {aid:22} {str(seal.get('digest'))[:12]} "
              f"first={seal.get('first_seal')} verified={seal.get('verified')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
