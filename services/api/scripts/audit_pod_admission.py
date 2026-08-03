"""Run the combined paper roster through the role-aware admission gate.

The gate is fail-closed: ``admit = not failed and not unresolved``, with
"absence of evidence does not admit". The production roster now calls the
same filter used by this audit. Candidates that fail or lack role-specific
evidence remain available to their individual forward tracks, but cannot
silently enter a combined-book seal.

Numbers are the restatement's own measured values, kept in one place so this is auditable rather
than asserted. This script REPORTS; it does not retire anything. Retirement is a decision.

    python scripts/audit_pod_admission.py
"""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# The corrected restatement's evidence lives in the same module that governs
# the combined paper roster. This prevents the audit and production from silently
# diverging after a measurement update.
from app.evals.pod_admission_policy import (  # noqa: E402
    POD_ADMISSION_EVIDENCE,
    POD_ADMISSION_EVIDENCE_AS_OF,
    POD_ADMISSION_EVIDENCE_VERSION,
)

MEASURED = POD_ADMISSION_EVIDENCE


def main() -> int:
    from app.evals import combined_book as cb

    # Is the gate wired to anything outside tests?
    # Count CALL sites, not the definition. A naive `"pod_admission_routed(" in src` matches
    # `def pod_admission_routed(` in combined_book.py and reports the gate as wired when it is not.
    import re
    root = pathlib.Path(__file__).resolve().parents[1]
    call = re.compile(r"(?<!def )\b(?:pod_admission_routed|filter_registered_pod_specs)\s*\(")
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
                      "HEDGE_MIN_WINDOWS": cb.HEDGE_MIN_WINDOWS,
                      "DIVERSIFIER_MIN_RISK_REDUCTION": cb.DIVERSIFIER_MIN_RISK_REDUCTION},
        "gate_invoked_outside_tests": wired,
        "pods": {}, "summary": {},
    }
    out["gate_callers"] = callers
    out["evidence_as_of"] = POD_ADMISSION_EVIDENCE_AS_OF
    out["evidence_version"] = POD_ADMISSION_EVIDENCE_VERSION
    if not wired:
        out["finding"] = ("pod_admission_routed is NOT called from app/ or scripts/ — the gate is "
                          "disconnected from the roster it governs")

    fails, passes, incomplete = [], [], []
    for name, kw in MEASURED.items():
        r = cb.pod_admission_routed(**kw)
        bad = [c["check"] for c in r["checks"] if c["passed"] is False]
        unk = [c["check"] for c in r["checks"] if c["passed"] is None]
        out["pods"][name] = {"role": kw["role"], "admit": r["admit"],
                             "evidence_version": kw.get("evidence_version"),
                             "provenance": kw.get("provenance"),
                             "failed": bad, "unresolved": unk, "reason": r["reason"]}
        (passes if r["admit"] else (incomplete if unk and not bad else fails)).append(name)

    out["summary"] = {"n": len(MEASURED), "admit": passes,
                      "would_FAIL_today": fails, "INCOMPLETE": incomplete}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
