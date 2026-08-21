#!/usr/bin/env python3
"""Offline F8.3 PIT core-label reconstruction from retained ALFRED vintages."""

from __future__ import annotations

from collections import Counter
from datetime import date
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
from app.fund_policy.regime_pit_reconstruction_v1 import (  # noqa: E402
    add_months,
    index_vintages,
    inflation_acceleration_as_of,
    latest_growth_as_of,
)
from app.fund_policy.regime_probability_v1 import classify_core_state  # noqa: E402


PRIVATE_ROOT = (
    ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "f8-regime-v1"
)
SOURCE_ROOT = (
    ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "pmo1-alfred-successor-replay-v2"
)
INDPRO = SOURCE_ROOT / "INDPRO.jsonl"
CPI = SOURCE_ROOT / "CPIAUCSL.jsonl"
PREREG = ROOT / "docs/fund/f8-regime-label-and-scoreability-preregistration-v1-2026-08-20.md"
PRIVATE_OUTPUT = PRIVATE_ROOT / "core-feature-label-panel-v1.json"
JSON_OUTPUT = ROOT / "docs/fund/f8-regime-alfred-reconstruction-v1-2026-08-20.json"
MD_OUTPUT = ROOT / "docs/fund/f8-regime-alfred-reconstruction-v1-2026-08-20.md"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_jsonl(path: Path) -> list[dict]:
    with path.open() as handle:
        return [json.loads(line) for line in handle]


def _month_origins(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current = add_months(current, 1)


def _cutoff(origin: date) -> date:
    following = add_months(origin, 1)
    return date(following.year, following.month, 6)


def _clip(value: float) -> float:
    return max(-4.0, min(4.0, value))


def _score(value: float, history: list[float], center: float | None = None) -> float | None:
    if len(history) < 60:
        return None
    scale = stdev(history)
    if not math.isfinite(scale) or scale <= 0:
        return None
    return _clip((value - (fmean(history) if center is None else center)) / scale)


def main() -> None:
    growth_index = index_vintages(_load_jsonl(INDPRO))
    inflation_index = index_vintages(_load_jsonl(CPI))
    feature_rows = []
    for origin in _month_origins(date(1994, 3, 1), date(2026, 6, 1)):
        cutoff = _cutoff(origin)
        growth = latest_growth_as_of(growth_index, cutoff)
        inflation = inflation_acceleration_as_of(inflation_index, cutoff)
        if growth is None or inflation is None:
            continue
        feature_rows.append({
            "month": origin.strftime("%Y-%m"),
            "information_cutoff": cutoff.isoformat(),
            "growth_reference_period": growth[0].isoformat(),
            "inflation_reference_period": inflation[0].isoformat(),
            "growth_12m": growth[1],
            "inflation_12m": inflation[1],
            "inflation_acceleration": inflation[2],
        })

    growth_history: list[float] = []
    inflation_history: list[float] = []
    acceleration_history: list[float] = []
    labels = []
    for row in feature_rows:
        growth = row["growth_12m"]
        inflation = row["inflation_12m"]
        acceleration = row["inflation_acceleration"]
        persistent_raw = fmean((growth_history + [growth])[-60:]) if len(growth_history) >= 59 else None
        scores = {
            "short_growth_score": _score(growth, growth_history),
            "inflation_gap_score": _score(inflation, inflation_history, .02),
            "inflation_trend_score": _score(acceleration, acceleration_history, 0.0),
            "persistent_growth_score": (
                _score(persistent_raw, growth_history) if persistent_raw is not None else None
            ),
        }
        if row["month"][-2:] in {"03", "06", "09", "12"} and all(
            value is not None for value in scores.values()
        ):
            labels.append({
                "month": row["month"],
                "information_cutoff": row["information_cutoff"],
                "state": classify_core_state(scores),
                "scores": scores,
                "source_periods": {
                    "growth": row["growth_reference_period"],
                    "inflation": row["inflation_reference_period"],
                },
            })
        growth_history.append(growth)
        inflation_history.append(inflation)
        acceleration_history.append(acceleration)

    PRIVATE_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    private = {
        "schema_version": "1.0",
        "artifact": "f8_regime_core_feature_label_panel",
        "source_hashes": {"INDPRO": _sha256(INDPRO), "CPIAUCSL": _sha256(CPI)},
        "feature_rows": feature_rows,
        "quarterly_labels": labels,
        "authority": {"portfolio_outcomes": False, "allocation": False, "trades": False},
    }
    private_bytes = (json.dumps(private, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    PRIVATE_OUTPUT.write_bytes(private_bytes)
    PRIVATE_OUTPUT.chmod(0o600)

    states = Counter(row["state"] for row in labels)
    transitions = Counter(
        f"{left['state']}->{right['state']}"
        for left, right in zip(labels[:-1], labels[1:], strict=True)
    )
    transition_count = max(0, len(labels) - 1)
    checks = {
        "at_least_60_quarterly_transitions": transition_count >= 60,
        "every_core_state_at_least_5": all(states[state] >= 5 for state in CORE_STATES),
        "at_least_4_states_present": sum(states[state] > 0 for state in CORE_STATES) >= 4,
        "at_least_3_chronological_blocks": transition_count >= 36,
    }
    result = {
        "schema_version": "1.0",
        "artifact": "f8_regime_alfred_reconstruction",
        "status": "CORE_SCOREABLE" if all(checks.values()) else "CORE_STILL_UNDERPOWERED",
        "source_bindings": {
            "INDPRO_sha256": _sha256(INDPRO),
            "CPIAUCSL_sha256": _sha256(CPI),
            "preregistration_sha256": _sha256(PREREG),
            "private_panel_sha256": hashlib.sha256(private_bytes).hexdigest(),
        },
        "panel": {
            "monthly_feature_rows": len(feature_rows),
            "first_feature_month": feature_rows[0]["month"],
            "last_feature_month": feature_rows[-1]["month"],
            "quarterly_labels": len(labels),
            "quarterly_transitions": transition_count,
            "first_label": labels[0]["month"] if labels else None,
            "last_label": labels[-1]["month"] if labels else None,
        },
        "core_state_counts": {state: states[state] for state in CORE_STATES},
        "transition_counts": dict(sorted(transitions.items())),
        "gate_checks": checks,
        "core_scoreability_pass": all(checks.values()),
        "full_joint_scoreability_pass": False,
        "overlay_blockers": [
            "liquidity_PIT_history_insufficient", "fiscal_dominance_label_panel_absent",
        ],
        "authority": {
            "candidate_model_fit": False, "portfolio_outcome_access": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    encoded = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    JSON_OUTPUT.write_bytes(encoded)
    lines = [
        "# F8 ALFRED Regime Reconstruction V1", "",
        f"**Status:** `{result['status']}`",
        f"**Result SHA-256:** `{hashlib.sha256(encoded).hexdigest()}`",
        "**Authority:** offline core-label reconstruction only; no model fit or portfolio use", "",
        "## Coverage", "",
        f"The retained ALFRED vintages produce {len(feature_rows)} monthly feature origins from {feature_rows[0]['month']} through {feature_rows[-1]['month']}. After the frozen warmup, there are {len(labels)} quarterly labels and {transition_count} transitions.",
        "", "| Core state | Quarterly labels |", "|---|---:|",
    ]
    lines.extend(f"| {state} | {states[state]} |" for state in CORE_STATES)
    lines.extend([
        "", "## Verdict", "",
        (
            "The six-state core clears the frozen scoreability gates. This permits baseline construction and a separately frozen candidate test; it does not show predictive skill."
            if all(checks.values()) else
            "The longer reconstruction still fails at least one frozen scoreability gate. No candidate model may be fitted."
        ),
        "",
        "Liquidity and fiscal-policy overlays remain unscoreable, so a 24-state joint probability remains prohibited.",
        "",
    ])
    MD_OUTPUT.write_text("\n".join(lines), encoding="ascii")
    print(json.dumps({
        "path": str(JSON_OUTPUT.relative_to(ROOT)),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "labels": len(labels), "transitions": transition_count,
        "core_scoreability_pass": result["core_scoreability_pass"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
