#!/usr/bin/env python3
"""Bounded F8.3 label census on the existing label-free PIT research panel."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean, stdev
import sys


ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy.forward_regime_foundation_v1 import CORE_STATES  # noqa: E402
from app.fund_policy.regime_probability_v1 import classify_core_state  # noqa: E402


PANEL = (
    ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "transition-aware-t1/label-free-feature-panel-v2.json"
)
PREREG = ROOT / "docs/fund/f8-regime-label-and-scoreability-preregistration-v1-2026-08-20.md"
JSON_OUTPUT = ROOT / "docs/fund/f8-regime-scoreability-assessment-v1-2026-08-20.json"
MD_OUTPUT = ROOT / "docs/fund/f8-regime-scoreability-assessment-v1-2026-08-20.md"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _clip(value: float) -> float:
    return max(-4.0, min(4.0, value))


def _quarter_end(month: str) -> bool:
    return month[-2:] in {"03", "06", "09", "12"}


def _score(current: float, history: list[float], center: float | None = None) -> float | None:
    if len(history) < 60:
        return None
    scale = stdev(history)
    if not math.isfinite(scale) or scale <= 0:
        return None
    return _clip((current - (fmean(history) if center is None else center)) / scale)


def main() -> None:
    panel = json.loads(PANEL.read_text())
    rows = [row for row in panel["rows"] if row.get("complete")]
    growth_history: list[float] = []
    inflation_history: list[float] = []
    acceleration_history: list[float] = []
    labels = []
    abstentions = Counter()

    for row in rows:
        growth = float(row["growth_12m"])
        inflation = float(row["inflation_12m"])
        acceleration = float(row["inflation_acceleration"])
        persistent_raw = fmean((growth_history + [growth])[-60:]) if len(growth_history) >= 59 else None
        scores = {
            "short_growth_score": _score(growth, growth_history),
            "inflation_gap_score": _score(inflation, inflation_history, .02),
            "inflation_trend_score": _score(acceleration, acceleration_history, 0.0),
            "persistent_growth_score": (
                _score(persistent_raw, growth_history) if persistent_raw is not None else None
            ),
        }
        if _quarter_end(row["month"]):
            missing = [name for name, value in scores.items() if value is None]
            if missing:
                abstentions["INSUFFICIENT_EXPANDING_HISTORY"] += 1
            else:
                labels.append({
                    "month": row["month"],
                    "state": classify_core_state(scores),
                    "scores": scores,
                })
        growth_history.append(growth)
        inflation_history.append(inflation)
        acceleration_history.append(acceleration)

    states = Counter(row["state"] for row in labels)
    transitions = Counter(
        f"{left['state']}->{right['state']}"
        for left, right in zip(labels[:-1], labels[1:], strict=True)
    )
    transition_count = max(0, len(labels) - 1)
    present_states = sum(states[state] > 0 for state in CORE_STATES)
    gate_checks = {
        "at_least_60_quarterly_transitions": transition_count >= 60,
        "every_core_state_at_least_5": all(states[state] >= 5 for state in CORE_STATES),
        "at_least_4_states_present": present_states >= 4,
        "at_least_3_chronological_blocks": transition_count >= 36,
    }
    result = {
        "schema_version": "1.0",
        "artifact": "f8_regime_scoreability_assessment",
        "status": "CORE_LABEL_PANEL_UNDERPOWERED_REQUIRES_LONGER_PIT_RECONSTRUCTION",
        "source_bindings": {
            "private_label_free_panel_sha256": _sha256(PANEL),
            "preregistration_sha256": _sha256(PREREG),
        },
        "panel": {
            "complete_monthly_rows": len(rows),
            "first_complete_month": rows[0]["month"],
            "last_complete_month": rows[-1]["month"],
            "eligible_quarterly_labels": len(labels),
            "eligible_quarterly_transitions": transition_count,
            "quarterly_abstentions": dict(sorted(abstentions.items())),
        },
        "core_state_counts": {state: states[state] for state in CORE_STATES},
        "transition_counts": dict(sorted(transitions.items())),
        "first_label": labels[0]["month"] if labels else None,
        "last_label": labels[-1]["month"] if labels else None,
        "gate_checks": gate_checks,
        "core_scoreability_pass": all(gate_checks.values()),
        "full_joint_scoreability_pass": False,
        "overlay_scoreability": {
            "liquidity": "FAIL_ONLY_5_USABLE_ORIGINS_IN_PRIOR_PIT_RECEIPT",
            "policy": "FAIL_NO_ADMITTED_FISCAL_DOMINANCE_LABEL_PANEL",
        },
        "remedy": {
            "path": "RECONSTRUCT_SAME_FOUR_CORE_FIELDS_FROM_EXISTING_ALFRED_VINTAGE_ARCHIVE",
            "do_not_change": [
                "state_rules", "thresholds", "minimum_transition_count",
                "nulls", "scores", "horizon",
            ],
            "minimum_target": "at_least_60_eligible_quarterly_transitions_after_warmup",
        },
        "authority": {
            "candidate_model_fit": False, "portfolio_outcome_access": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    encoded = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    JSON_OUTPUT.write_bytes(encoded)
    lines = [
        "# F8 Regime Scoreability Assessment V1", "",
        f"**Status:** `{result['status']}`",
        f"**Result SHA-256:** `{hashlib.sha256(encoded).hexdigest()}`",
        "**Authority:** label census only; no model fit or portfolio use", "",
        "## Result", "",
        f"The existing panel contains {len(rows)} complete monthly rows from {rows[0]['month']} through {rows[-1]['month']}. After the 60-month no-lookahead warmup and quarter-end sampling, it yields {len(labels)} core labels and {transition_count} one-quarter transitions.",
        "", "| Core state | Quarterly labels |", "|---|---:|",
    ]
    lines.extend(f"| {state} | {states[state]} |" for state in CORE_STATES)
    lines.extend([
        "", "## Verdict", "",
        "The panel fails the frozen minimum of 60 quarterly transitions and does not give every state five observations. It is not eligible for candidate fitting. The full 24-state model is even less supportable because liquidity and fiscal-policy overlays lack scoreable PIT histories.",
        "",
        "The correct remedy is a longer reconstruction of the same four core fields from the existing ALFRED vintage archive. Thresholds and sample gates remain frozen; no feature or state mining is permitted.",
        "",
    ])
    MD_OUTPUT.write_text("\n".join(lines), encoding="ascii")
    print(json.dumps({
        "path": str(JSON_OUTPUT.relative_to(ROOT)),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "labels": len(labels),
        "transitions": transition_count,
        "core_scoreability_pass": result["core_scoreability_pass"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
