#!/usr/bin/env python3
"""Seam B, tested properly (driver-model plan, Phase 5). PRE-REGISTERED.

    python -m scripts.seam_b_tagging_test --symbols=NVDA,GOOGL,AMZN --replicates=10 \
        --arms=claude-haiku-4-5,claude-sonnet-5 [--workers=8] [--dry-run] [--out=path.json]

What is measured
  For each symbol and arm, every MODEL-ELIGIBLE claim (rules keep precedence
  for segment and guidance claims, so those are excluded: they are
  deterministic) is tagged `replicates` times, one claim per call, against
  the vocabulary of the structure that serves for the name.
  A replicate's answer set is
      S_r = { (claim_id, driver_id, polarity) : driver_id is not none
                                               and confidence >= 0.5 }
  and the measure is the mean pairwise Jaccard |S_a ∩ S_b| / |S_a ∪ S_b| over
  all replicate pairs, per symbol per arm, then the unweighted mean across
  symbols per arm.
  Also reported, not gated: per-claim modal agreement (share of replicates
  matching the claim's most common (driver_id, polarity)), the none rate,
  and the cost from the usage ledger.

Gate    mean Jaccard >= 0.85 for the chosen arm.
Kill    best arm below 0.75: the model does not tag; Seam B is rules plus a
        human queue for held names.
Choice  the cheaper arm that passes the gate; if both pass, Haiku.

The arms never see each other's answers; there is no judge.
"""
from __future__ import annotations

import itertools
import json
import os
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from app.integrations.llm_usage import ensure_tracking_for_standalone_run

GATE, KILL, MIN_CONF = 0.85, 0.75, 0.5


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def run_arm(symbol: str, arm: str, claims: list[dict], vocab: list[dict], company: str,
            replicates: int, workers: int, dry: bool) -> dict:
    from app.engines.drivers.tagging import model_tag
    jobs = [(c, r) for r in range(replicates) for c in claims]
    if dry:
        return {"calls": len(jobs)}
    t0 = time.time()

    def one(job):
        c, r = job
        t = model_tag(c, vocab, company, arm)
        return r, c["claim_id"], t
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(one, jobs))
    sets: dict[int, set] = {r: set() for r in range(replicates)}
    per_claim: dict[str, list] = {c["claim_id"]: [] for c in claims}
    unavailable = 0
    for r, cid, t in results:
        if t.get("source") != "model":
            unavailable += 1
            continue
        key = (t["driver_id"], t["polarity"]) if t["driver_id"] and (t.get("confidence") or 0) >= MIN_CONF else None
        per_claim[cid].append(key)
        if key:
            sets[r].add((cid,) + key)
    pairs = [jaccard(sets[a], sets[b]) for a, b in itertools.combinations(range(replicates), 2)]
    modal = []
    none_rate = []
    for cid, keys in per_claim.items():
        if not keys:
            continue
        cnt = Counter(keys)
        modal.append(cnt.most_common(1)[0][1] / len(keys))
        none_rate.append(sum(1 for k in keys if k is None) / len(keys))
    return {"calls": len(jobs), "unavailable": unavailable, "seconds": round(time.time() - t0, 1),
            "jaccard_mean": round(statistics.mean(pairs), 4) if pairs else None,
            "jaccard_min": round(min(pairs), 4) if pairs else None,
            "modal_agreement": round(statistics.mean(modal), 4) if modal else None,
            "none_rate": round(statistics.mean(none_rate), 4) if none_rate else None,
            "set_sizes": [len(sets[r]) for r in range(replicates)],
            "per_claim": {cid: dict(Counter(k if k is None else f"{k[0]}|{k[1]}" for k in keys).most_common())
                          for cid, keys in per_claim.items()}}


def main() -> int:
    ensure_tracking_for_standalone_run("Seam B tagging test (Phase 5)")
    symbols, reps, arms, workers, dry, out = ["NVDA", "GOOGL", "AMZN"], 10, ["claude-haiku-4-5", "claude-sonnet-5"], 8, False, None
    for a in sys.argv[1:]:
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--replicates="):
            reps = int(a.split("=", 1)[1])
        elif a.startswith("--arms="):
            arms = [x.strip() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--workers="):
            workers = int(a.split("=", 1)[1])
        elif a == "--dry-run":
            dry = True
        elif a.startswith("--out="):
            out = a.split("=", 1)[1]
    from sqlalchemy import text
    from app.db import get_engine
    from app.engines.drivers.store import latest_structure
    from app.engines.drivers.tagging import model_eligible, vocabulary, _company_name
    from app.engines.expectations.claim_typer import type_claims
    eng = get_engine()
    report = {"date": date.today().isoformat(), "symbols": symbols, "replicates": reps, "arms": arms,
              "gate": GATE, "kill": KILL, "min_confidence": MIN_CONF, "results": {}}
    with eng.connect() as conn:
        cost0 = {}
        try:
            for a in arms:
                cost0[a] = float(conn.execute(text("SELECT COALESCE(sum(estimated_cost_usd),0) FROM llm_usage WHERE model=:m"), {"m": a}).scalar() or 0)
        except Exception:
            conn.rollback()
        for s in symbols:
            row = latest_structure(conn, s, "us")
            if not row:
                print(f"{s}: no structure, skipped"); continue
            claims = [c for c in (type_claims(s, "us", conn=conn) or {}).get("claims") or [] if model_eligible(c, row["structure"])]
            vocab = vocabulary(row["structure"])
            company = _company_name(s, conn)
            print(f"\n{s}: structure v{row['version']} {row['archetype']} ({row['status']}), {len(vocab)} drivers, "
                  f"{len(claims)} model-eligible claims")
            report["results"][s] = {"version": row["version"], "archetype": row["archetype"], "n_claims": len(claims),
                                    "n_drivers": len(vocab), "arms": {}}
            for arm in arms:
                r = run_arm(s, arm, claims, vocab, company, reps, workers, dry)
                report["results"][s]["arms"][arm] = r
                if dry:
                    print(f"  {arm}: {r['calls']} calls")
                else:
                    print(f"  {arm}: jaccard {r['jaccard_mean']} (min {r['jaccard_min']}), modal {r['modal_agreement']}, "
                          f"none {r['none_rate']}, sets {r['set_sizes']}, unavailable {r['unavailable']}, {r['seconds']}s")
        if not dry:
            try:
                for a in arms:
                    c1 = float(conn.execute(text("SELECT COALESCE(sum(estimated_cost_usd),0) FROM llm_usage WHERE model=:m"), {"m": a}).scalar() or 0)
                    report.setdefault("cost_usd", {})[a] = round(c1 - cost0.get(a, 0.0), 3)
            except Exception:
                conn.rollback()
    if dry:
        total = sum(r["calls"] for s in report["results"].values() for r in s["arms"].values())
        print(f"\nDRY RUN: {total} calls"); return 0
    summary = {}
    for arm in arms:
        js = [s["arms"][arm]["jaccard_mean"] for s in report["results"].values() if s["arms"].get(arm, {}).get("jaccard_mean") is not None]
        summary[arm] = {"jaccard_mean": round(statistics.mean(js), 4) if js else None, "per_symbol": js,
                        "cost_usd": (report.get("cost_usd") or {}).get(arm)}
    passing = [a for a in arms if (summary[a]["jaccard_mean"] or 0) >= GATE]
    best = max(arms, key=lambda a: summary[a]["jaccard_mean"] or 0)
    if passing:
        chosen = "claude-haiku-4-5" if "claude-haiku-4-5" in passing else passing[0]
        verdict = f"GATE PASSED by {passing}; chosen {chosen}"
    elif (summary[best]["jaccard_mean"] or 0) >= KILL:
        chosen = None
        verdict = f"GATE MISSED: best arm {best} at {summary[best]['jaccard_mean']} (gate {GATE}, kill {KILL}); no arm ships"
    else:
        chosen = None
        verdict = f"KILLED: best arm {best} at {summary[best]['jaccard_mean']} < {KILL}; Seam B is rules plus a human queue"
    report["summary"] = summary; report["verdict"] = verdict; report["chosen"] = chosen
    print("\nSUMMARY", json.dumps(summary)); print(verdict)
    out = out or os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "driver-model",
                              f"seam_b_tagging_test_{report['date']}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(report, f, indent=1, default=str)
    print("written", os.path.abspath(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
