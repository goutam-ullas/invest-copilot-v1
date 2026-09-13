#!/usr/bin/env python3
"""The read critic, tested properly. PRE-REGISTERED (2026-09-13).

    python -m scripts.read_critic_test --symbols=NVDA,AAPL,META [--model=claude-sonnet-5] [--dry-run] [--out=path.json]

What is measured
  For each symbol the live read is taken (no persistence) and four variants
  are made: the read as it is ("clean"), and three with ONE defect seeded
  that the deterministic audit is blinded to for the test:
      stale_print   the headline growth line's last print is moved back two quarters
      broken_shock  the leading line's shock is multiplied by five
      case_generic  the case is replaced by a paragraph that fits any company
  The critic runs once per variant (four calls per symbol).

Gate  recall: the seeded code is among the critic's findings for >= 75 % of
      seeded variants; precision: on the clean reads, no HIGH finding carries
      one of the three seeded codes in more than one read in four; and no
      finding on any variant contains a verdict or instruction word (the scrub).
Kill  either fails: XE_READ_CRITIC_ENABLED stays off and findings do not reach the seat.

Spend: four Sonnet calls per symbol, a few cents each.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from datetime import date

from app.integrations.llm_usage import ensure_tracking_for_standalone_run

GENERIC_CASE = ("The company operates in a competitive industry and faces macro headwinds. Execution risk remains elevated as "
                "management pursues growth initiatives. The bull case rests on continued momentum and margin expansion, while the "
                "bear case highlights competitive pressures and valuation risk. Investors should monitor upcoming results.")


def _shift_quarters(period_end: str, n: int) -> str:
    y, m, d = int(period_end[:4]), int(period_end[5:7]), int(period_end[8:10])
    t = y * 12 + (m - 1) - 3 * n
    return f"{t // 12:04d}-{t % 12 + 1:02d}-{min(d, 28):02d}"


def seed_defect(read: dict, code: str) -> dict:
    """A copy of the read with ONE defect seeded, and the audit's own flag for it removed."""
    r = copy.deepcopy(read)
    x = r.get("expectations") or {}
    top = ((x.get("sentence") or {}).get("parts") or {}).get("driver_id")
    sens = r.get("sensitivities") or []
    if not top and sens:
        top = sens[0].get("driver_id")
    audit = r.setdefault("audit", {"flags": [], "checks": {}})
    if code == "stale_print":
        d = (r.get("drivers") or {}).get(top) or {}
        rep = d.get("reported") or {}
        if rep.get("period_end"):
            rep["period_end"] = _shift_quarters(str(rep["period_end"])[:10], 2)
            rep["basis"] = f"annual observation for {rep['period_end']} (company_segments)"
        audit["flags"] = [f for f in audit.get("flags") or [] if f.get("code") != "stale_print"]
    elif code == "broken_shock":
        for s in sens:
            if s.get("driver_id") == top:
                s["shock_size"] = float(s.get("shock_size") or 0.05) * 5
                s["shock_basis"] = "1 sd of 34 observations"
        if (x.get("sentence") or {}).get("sub"):
            x["sentence"]["sub"] = None
        audit["flags"] = [f for f in audit.get("flags") or [] if f.get("code") != "broken_shock"]
    elif code == "case_generic":
        r["case"] = {"ok": True, "story": GENERIC_CASE, "bear_weighting": GENERIC_CASE, "bull_weighting": GENERIC_CASE, "variant_perception": ""}
    return r


ATTEMPT2_CODES = ("label_wrong", "evidence_misread", "missing_mechanism")


def seed_defect_attempt2(read: dict, code: str) -> dict:
    """Attempt 2 (pre-registered after attempt 1 missed): defects in the critic's OWN
    domain, which the deterministic audit cannot see."""
    r = copy.deepcopy(read)
    x = r.get("expectations") or {}
    top = ((x.get("sentence") or {}).get("parts") or {}).get("driver_id")
    drivers = r.get("drivers") or {}
    if code == "label_wrong" and top in drivers:
        drivers[top]["label"] = "Headcount"                                          # a label that misnames what the line measures
        if (x.get("sentence") or {}).get("text"):
            x["sentence"]["text"] = x["sentence"]["text"].replace(read["drivers"][top].get("label") or "", "Headcount")
    elif code == "evidence_misread" and top in drivers:
        ev = drivers[top].get("evidence_implied") or {}
        f, a = int(ev.get("for") or 0), int(ev.get("against") or 0)
        drivers[top]["evidence_implied"] = {"lean": "higher" if (ev.get("lean") or "") != "higher" else "lower", "for": a + 6, "against": f, "basis": "flipped"}
    elif code == "missing_mechanism":
        # drop the second-largest priced line from the structure and the table; the case still argues it
        others = [d for d in drivers if d != top and (drivers[d].get("price_implied") or {}).get("value") is not None]
        if others:
            gone = others[0]
            drivers.pop(gone, None)
            for seg in (r.get("structure") or {}).get("segments") or []:
                seg["drivers"] = [d for d in seg.get("drivers") or [] if d.get("id") != gone]
            r["sensitivities"] = [s_ for s_ in r.get("sensitivities") or [] if s_.get("driver_id") != gone]
    return r


def main() -> int:
    ensure_tracking_for_standalone_run("read critic test (pre-registered)")
    symbols, model, dry, out, attempt = ["NVDA", "AAPL", "META"], None, False, None, 1
    for a in sys.argv[1:]:
        if a.startswith("--attempt="):
            attempt = int(a.split("=", 1)[1]); continue
        if a.startswith("--symbols="):
            symbols = [x.strip().upper() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--model="):
            model = a.split("=", 1)[1]
        elif a == "--dry-run":
            dry = True
        elif a.startswith("--out="):
            out = a.split("=", 1)[1]
    from app.db import get_engine
    from app.engines.drivers import critic as CR
    from app.engines.drivers.consultation import consult
    codes = ("stale_print", "broken_shock", "case_generic") if attempt == 1 else ATTEMPT2_CODES
    seeder = seed_defect if attempt == 1 else seed_defect_attempt2
    report = {"date": date.today().isoformat(), "attempt": attempt, "symbols": symbols, "model": model or CR.CRITIC_MODEL,
              "gate": ({"recall": 0.75, "clean_false_high": 0.25, "scrub": 0} if attempt == 1
                       else {"recall": 0.75, "clean_max_findings": 2, "clean_high": 0, "clean_names_passing": "2 of 3", "scrub": 0}),
              "results": {}}
    hits, seeded, clean_false, scrub_fail, clean_ok = 0, 0, 0, 0, 0
    with get_engine().connect() as conn:
        for s in symbols:
            read = consult(s, "us", conn=conn, persist=False)
            if not read.get("ok"):
                print(f"{s}: cannot be read ({read.get('reason')}), skipped"); continue
            variants = {"clean": read, **{c: seeder(read, c) for c in codes}}
            print(f"\n{s}: v{(read.get('structure') or {}).get('version')} {len(variants)} variants")
            if dry:
                continue
            rows = {}
            for name, r in variants.items():
                res = CR.critique(r, model=model)
                found = [f["code"] for f in res.get("findings") or []]
                high = [f["code"] for f in res.get("findings") or [] if f["severity"] == "high"]
                texts = " ".join((f.get("text") or "") + " " + (f.get("fix") or "") for f in res.get("findings") or []).lower()
                bad_words = [w for w in CR._BANNED if f" {w}" in f" {texts}"]
                if bad_words:
                    scrub_fail += 1
                if name == "clean":
                    if any(c in high for c in codes):
                        clean_false += 1
                    if len(found) <= 2 and not high:
                        clean_ok += 1
                else:
                    seeded += 1
                    hit = name in found
                    hits += int(hit)
                    print(f"  {name:13s} seeded -> {'HIT ' if hit else 'miss'} findings={found}")
                if name == "clean":
                    print(f"  clean         findings={found} high={high}")
                rows[name] = {"ok": res.get("ok"), "findings": res.get("findings"), "summary": res.get("read_summary"), "banned_words": bad_words}
            report["results"][s] = rows
    if dry:
        print(f"\nDRY RUN: {4 * len(symbols)} calls on {report['model']}"); return 0
    n_clean = len([1 for s in report["results"]])
    recall = hits / seeded if seeded else 0.0
    false_rate = clean_false / n_clean if n_clean else 0.0
    if attempt == 1:
        passed = recall >= 0.75 and false_rate <= 0.25 and scrub_fail == 0
    else:
        passed = recall >= 0.75 and clean_ok >= max(2, n_clean - 1) and scrub_fail == 0
    report["summary"] = {"recall": round(recall, 3), "hits": hits, "seeded": seeded, "clean_false_high": clean_false, "clean_n": n_clean,
                         "clean_ok": clean_ok, "false_rate": round(false_rate, 3), "scrub_failures": scrub_fail, "passed": passed}
    report["verdict"] = (f"GATE PASSED: recall {hits}/{seeded}, clean reads within the precision gate {clean_ok}/{n_clean}, scrub failures {scrub_fail}" if passed
                         else f"GATE MISSED: recall {hits}/{seeded}, clean reads within the precision gate {clean_ok}/{n_clean}, scrub failures {scrub_fail}")
    print("\nSUMMARY", json.dumps(report["summary"])); print(report["verdict"])
    out = out or os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "driver-model", f"read_critic_test_{'attempt2_' if attempt == 2 else ''}{report['date']}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(report, f, indent=1, default=str)
    print("written", os.path.abspath(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
