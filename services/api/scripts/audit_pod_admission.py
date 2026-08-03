"""Run the LIVE pod roster through the admission gate it is supposedly admitted under.

THE DEFECT. `combined_book.pod_admission_routed` is a well-built, fail-closed gate — `admit = not
failed and not unresolved`, with "absence of evidence does not admit". It is invoked **only from
tests**. Nothing in `app/` or `scripts/` runs it against the live book, and the live spec set
(`deterministic_multistrat_specs`) is a HARDCODED list whose only automated filter is
`drop_de_admitted`.

So the roster was admitted under earlier, looser numbers (pre-`restatement-v2-2026-07-31`), the bar
was subsequently raised, and nothing re-tested the book against it. That is the "pods get admitted
and never fired" blocker made concrete: it is not only that retirement is missing — **the gate is
disconnected from the thing it governs.**

Same failure class as the inert tradability guard and the half-checked admission flag: a guard that
exists, is correct, and does not bind.

Numbers are the restatement's own measured values, kept in one place so this is auditable rather
than asserted. This script REPORTS; it does not retire anything. Retirement is a decision.

    python scripts/audit_pod_admission.py
"""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# From docs/forecasting/restatement-v2-2026-07-31.md — pod table (344-353), tail-rho (396-402),
# stress panel (413-417). LOO corr-to-book is used as `corr_to_book`.
MEASURED = {
    "fx_carry": dict(
        role="alpha", deflated_prob=0.817, corr_to_book=-0.213,
        uncond_corr=-0.213, tail_corr=+0.246,
        stress={"GFC": {"covered": True, "cum_return": -0.171},
                "COVID": {"covered": True, "cum_return": -0.053}}),
    "merger_arb": dict(
        role="alpha", deflated_prob=0.870, corr_to_book=-0.165,
        uncond_corr=-0.165, tail_corr=-0.189,
        stress={"GFC": {"covered": True, "cum_return": -0.432},
                "COVID": {"covered": True, "cum_return": -0.224}}),
    "credit_carry": dict(
        role="alpha", deflated_prob=0.527, corr_to_book=0.061,
        uncond_corr=0.061, tail_corr=+0.191,
        stress={"GFC": {"covered": True, "cum_return": -0.181},
                "COVID": {"covered": True, "cum_return": +0.107}}),
    "futures_trend": dict(
        role="alpha", deflated_prob=0.547, corr_to_book=0.017,
        uncond_corr=0.017, tail_corr=+0.101, stress={}),
    "cot_positioning": dict(
        role="alpha", deflated_prob=0.559, corr_to_book=-0.063,
        uncond_corr=-0.063, tail_corr=None, stress={}),
    "country_rotation": dict(
        role="alpha", deflated_prob=0.622, corr_to_book=-0.079,
        uncond_corr=-0.079, tail_corr=None, stress={}),
    "macro_rotation": dict(
        role="alpha", deflated_prob=0.212, corr_to_book=0.000,
        uncond_corr=0.000, tail_corr=None, stress={}),
    "long_vol_tail_mt": dict(
        role="hedge", uncond_corr=-0.176, tail_corr=-0.271,
        stress={"COVID": {"covered": True, "cum_return": +0.840},
                "EU2011": {"covered": True, "cum_return": +0.242},
                "volmg18": {"covered": True, "cum_return": +0.239},
                "GFC": {"covered": True, "cum_return": -0.050}}),
}


def main() -> int:
    from app.evals import combined_book as cb

    # Is the gate wired to anything outside tests?
    # Count CALL sites, not the definition. A naive `"pod_admission_routed(" in src` matches
    # `def pod_admission_routed(` in combined_book.py and reports the gate as wired when it is not —
    # the same definition-vs-call confusion that has produced three vacuous guards in this codebase.
    import re
    root = pathlib.Path(__file__).resolve().parents[1]
    call = re.compile(r"(?<!def )\bpod_admission_routed\s*\(")
    callers = []
    for p in list((root / "app").rglob("*.py")) + list((root / "scripts").rglob("*.py")):
        if p.resolve() == pathlib.Path(__file__).resolve():
            continue
        try:
            txt = p.read_text()
        except Exception:
            continue
        if call.search(txt):
            callers.append(str(p.relative_to(root)))
    wired = bool(callers)

    out = {
        "gate_bars": {"ALPHA_MIN_DSR": cb.ALPHA_MIN_DSR,
                      "ALPHA_MAX_CRISIS_LOSS": cb.ALPHA_MAX_CRISIS_LOSS,
                      "FAIR_WEATHER_DELTA": cb.FAIR_WEATHER_DELTA,
                      "HEDGE_MIN_WINDOWS": cb.HEDGE_MIN_WINDOWS},
        "gate_invoked_outside_tests": wired,
        "pods": {}, "summary": {},
    }
    out["gate_callers"] = callers
    if not wired:
        out["finding"] = ("pod_admission_routed is NOT called from app/ or scripts/ — the gate is "
                          "disconnected from the roster it governs")

    fails, passes, incomplete = [], [], []
    for name, kw in MEASURED.items():
        r = cb.pod_admission_routed(**kw)
        bad = [c["check"] for c in r["checks"] if c["passed"] is False]
        unk = [c["check"] for c in r["checks"] if c["passed"] is None]
        out["pods"][name] = {"role": kw["role"], "admit": r["admit"],
                             "failed": bad, "unresolved": unk, "reason": r["reason"]}
        (passes if r["admit"] else (incomplete if unk and not bad else fails)).append(name)

    out["summary"] = {"n": len(MEASURED), "admit": passes,
                      "would_FAIL_today": fails, "INCOMPLETE": incomplete}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
