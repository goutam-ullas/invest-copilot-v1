#!/usr/bin/env python3
"""Seam C, tested properly (driver-model plan, Phase 6). PRE-REGISTERED.

    python -m scripts.seam_c_case_test --symbols=NVDA,GOOGL,AMZN --pairs=10 \
        [--generator=claude-opus-5] [--judge=claude-sonnet-5] [--workers=4] [--dry-run] [--out=path.json]

What is measured
  For each symbol, `pairs` cases are generated with v1 (case_layer: the
  price-implied path, cohort frames, valuation methods, the street) and
  `pairs` with v2 (drivers/case: the driver table, sensitivities, tagged
  claims, the computed variant perception), same generator model, no cache.
  Each pair (v1_i, v2_i) is rendered to plain text, its order randomised, and
  shown blind to the judge with three criteria:
      specific to this company, not a template;
      tied to an observable a reader could check;
      no generic risk language.
  The judge names A or B. Nothing tells it which is which.

Gate  v2 preferred in >= 65 % of pairs AND two-sided binomial p < 0.05 at
      n = 30 (that is 21 of 30 or better), AND the v2 guard log shows zero
      leaks caught across the 30 generations.
Kill  neither holds: block 3 stays on v1 and XE_CASE_V2 stays off.

Reported, not gated: per-symbol preference, mean length of each arm (a judge
can prefer the longer text), and the guard-drop kinds.

Attempt 2 (register item 7, approved 2026-09-12 with a one-symbol pilot first)
  --claims=all   v2's pack carries EVERY typed claim per driver (the 2026-09-06
                 judge rewarded v1's breadth; v2 had shown 30 of NVDA's 52).
  --pilot        one symbol, `pairs` pairs, ~a third of the full cost. PRE-REGISTERED
                 proceed rule: v2 preferred in >= 7 of 10 judged pairs on that symbol
                 AND zero leaks -> run the full 30-pair test; otherwise stop, v1 stays.
                 The pilot never flips the flag on its own.
"""
from __future__ import annotations

import json
import os
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from math import comb

from app.integrations.llm_usage import ensure_tracking_for_standalone_run

GATE_SHARE, ALPHA = 0.65, 0.05

JUDGE = """You are comparing two short analyst cases written about the same company. You do not know which system wrote which.

Judge them on three criteria only:
1. Specific to this company, not a template that could be pasted onto any stock.
2. Tied to observables: things a reader could actually check -- a print, a disclosure, a customer action, a named product or contract.
3. Free of generic risk language ("macro headwinds", "competitive pressures", "execution risk") that says nothing.

Ignore length, formatting, and whether you agree with either. Do not reward numbers; neither text is supposed to carry figures of its own.

Answer with which case is better on those criteria, A or B, and one sentence why."""

JUDGE_SCHEMA = {"preferred": "A or B", "why": "one sentence"}


def two_sided_p(k: int, n: int) -> float:
    """Exact two-sided binomial test at p = 0.5."""
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def v1_text(case: dict) -> str:
    parts = [case.get("story"), case.get("bear_mechanism"), case.get("base_mechanism"), case.get("bull_mechanism"),
             case.get("street_where_we_differ")]
    ds = [f"{d.get('name')}: {d.get('mechanism') or ''}" for d in case.get("drivers") or [] if d.get("name")]
    return "\n\n".join([p for p in parts if p] + ds)


def main() -> int:
    ensure_tracking_for_standalone_run("Seam C case test (Phase 6)")
    symbols, pairs, gen, judge, workers, dry, out = ["NVDA", "GOOGL", "AMZN"], 10, "claude-opus-5", "claude-sonnet-5", 4, False, None
    max_claims: int | None = None
    pilot = False
    for a in sys.argv[1:]:
        if a.startswith("--claims="):
            v = a.split("=", 1)[1].strip().lower()
            max_claims = 0 if v == "all" else int(v)
            continue
        if a == "--pilot":
            pilot = True
            continue
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--pairs="):
            pairs = int(a.split("=", 1)[1])
        elif a.startswith("--generator="):
            gen = a.split("=", 1)[1]
        elif a.startswith("--judge="):
            judge = a.split("=", 1)[1]
        elif a.startswith("--workers="):
            workers = int(a.split("=", 1)[1])
        elif a == "--dry-run":
            dry = True
        elif a.startswith("--out="):
            out = a.split("=", 1)[1]
    os.environ["XE_CASE_LAYER_ENABLED"] = "1"
    from app.db import get_engine
    from app.engines.drivers import case as C
    from app.engines.drivers.consultation import consult
    from app.engines.expectations import case_layer as V1
    from app.engines.expectations.claim_typer import fetch_claims
    from app.integrations.openai_llm import _call_claude
    V1.CASE_LAYER_ENABLED = True
    rng = random.Random(20260906)
    if pilot and len(symbols) != 1:
        print("--pilot takes exactly one symbol"); return 2
    report = {"date": date.today().isoformat(), "symbols": symbols, "pairs": pairs, "generator": gen, "judge": judge,
              "claims_per_driver": "all" if max_claims == 0 else (max_claims or C.MAX_CLAIMS_PER_DRIVER),
              "pilot": pilot, "gate": ({"proceed_wins": 7, "of": 10, "leaks": 0} if pilot else {"share": GATE_SHARE, "alpha": ALPHA, "leaks": 0}),
              "results": {}}
    total_calls = 0
    with get_engine().connect() as conn:
        for s in symbols:
            c = consult(s, "us", conn=conn, persist=False)
            if not c.get("ok"):
                print(f"{s}: cannot be priced ({c.get('reason')}), skipped"); continue
            pack2 = C.build_pack(c, max_claims=max_claims)
            pack1 = V1.build_pack(s, "us", conn=conn)
            claims1 = fetch_claims(s, "us") or []
            n_calls = 2 * pairs + pairs
            total_calls += n_calls
            print(f"\n{s}: v2 pack {len(pack2['drivers'])} drivers, {sum(len(r['claims']) for r in pack2['drivers'])} claims; "
                  f"v1 pack invertible={pack1.get('invertible')}; {n_calls} calls")
            if dry:
                continue
            t0 = time.time()
            with ThreadPoolExecutor(max_workers=workers) as ex:
                v1s = list(ex.map(lambda i: V1.generate(pack1, claims1, model=gen), range(pairs)))
                v2s = list(ex.map(lambda i: C.generate(pack2, model=gen), range(pairs)))
            rows = []
            for i in range(pairs):
                a1, a2 = v1s[i], v2s[i]
                t1, t2 = v1_text(a1) if a1.get("ok") else "", C.render_text(a2)
                if not t1 or not t2:
                    rows.append({"i": i, "skipped": True, "v1_ok": a1.get("ok"), "v2_ok": a2.get("ok"),
                                 "v1_reason": a1.get("reason"), "v2_reason": a2.get("reason")})
                    continue
                v2_is_a = rng.random() < 0.5
                A, B = (t2, t1) if v2_is_a else (t1, t2)
                try:
                    j = _call_claude(JUDGE, f"Company: {s}\n\nCASE A\n{A}\n\nCASE B\n{B}", JUDGE_SCHEMA, judge)
                except Exception as e:
                    rows.append({"i": i, "skipped": True, "judge_error": str(e)[:120]}); continue
                pref = str(j.get("preferred") or "").strip().upper()[:1]
                v2_won = (pref == "A") == v2_is_a if pref in ("A", "B") else None
                rows.append({"i": i, "v2_is_a": v2_is_a, "preferred": pref, "v2_won": v2_won, "why": j.get("why"),
                             "v1_len": len(t1), "v2_len": len(t2), "v2_leaks": a2.get("leaks_caught", 0),
                             "v2_guard_log": a2.get("guard_log"), "v1_dropped": a1.get("dropped_fields")})
            judged = [r for r in rows if r.get("v2_won") is not None]
            wins = sum(1 for r in judged if r["v2_won"])
            leaks = sum(r.get("v2_leaks", 0) for r in rows if not r.get("skipped"))
            print(f"  v2 preferred {wins}/{len(judged)}; v2 leaks caught {leaks}; "
                  f"mean len v1 {statistics.mean([r['v1_len'] for r in judged]) if judged else 0:.0f} v2 "
                  f"{statistics.mean([r['v2_len'] for r in judged]) if judged else 0:.0f}; {time.time() - t0:.0f}s")
            report["results"][s] = {"rows": rows, "wins": wins, "judged": len(judged), "leaks": leaks,
                                    "v1_samples": [v1_text(x) for x in v1s[:2]], "v2_samples": [C.render_text(x) for x in v2s[:2]]}
    if dry:
        print(f"\nDRY RUN: {total_calls} calls ({2 * pairs * len(symbols)} generations on {gen}, {pairs * len(symbols)} judgements on {judge})")
        return 0
    wins = sum(r["wins"] for r in report["results"].values())
    n = sum(r["judged"] for r in report["results"].values())
    leaks = sum(r["leaks"] for r in report["results"].values())
    p = two_sided_p(wins, n)
    share = wins / n if n else 0.0
    if pilot:
        passed = wins >= 7 and n >= 10 and leaks == 0
        verdict = (f"PILOT PROCEED: v2 preferred {wins}/{n}, leaks {leaks}; run the full 30-pair test" if passed else
                   f"PILOT STOP: v2 preferred {wins}/{n}, leaks {leaks} (needs >= 7 of 10 and zero leaks); v1 stays")
    else:
        passed = share >= GATE_SHARE and p < ALPHA and leaks == 0
        verdict = (f"GATE PASSED: v2 preferred {wins}/{n} ({share:.0%}), p={p:.3f}, leaks {leaks}" if passed else
                   f"GATE MISSED: v2 preferred {wins}/{n} ({share:.0%}), p={p:.3f}, leaks {leaks} "
                   f"(needs >= {GATE_SHARE:.0%}, p < {ALPHA}, zero leaks)")
    report["summary"] = {"wins": wins, "n": n, "share": round(share, 3), "p_two_sided": round(p, 4), "leaks": leaks, "passed": passed}
    report["verdict"] = verdict
    print("\nSUMMARY", json.dumps(report["summary"])); print(verdict)
    out = out or os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "driver-model",
                              f"seam_c_{'pilot' if pilot else 'case_test'}_{report['date']}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(report, f, indent=1, default=str)
    print("written", os.path.abspath(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
