"""Frozen, role-aware pod admission evidence for the combined paper roster.

The multi-strategy program keeps every candidate on a forward track, but only
promotes a candidate into a combined book when the test matches its declared
job. This module is deliberately data-only plus filtering: the measured
evidence is frozen at the review date, while the caller supplies the executable
gate from ``combined_book``.

This prevents the audit script and the paper roster from carrying two silently
different versions of the same admission decision.
"""
from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Callable

from .book_registry import (
    POD_ADMISSION_EVIDENCE_SCHEMA_VERSION,
    POD_ADMISSION_POLICY_VERSION,
)

log = logging.getLogger(__name__)

POD_ADMISSION_EVIDENCE_AS_OF = "2026-08-03"
POD_ADMISSION_EVIDENCE_VERSION = POD_ADMISSION_EVIDENCE_SCHEMA_VERSION

# Core sleeves are structural paper baselines, not real-capital admissions.
# They remain in combined paper comparisons while candidates are tested.
CORE_BOOK_TYPES = frozenset({"neutral_ls", "qv_factor"})


def _record(book_type: str, role: str, **measurements: Any) -> dict[str, Any]:
    """Attach immutable identity and provenance to one frozen evidence record."""
    return {
        "role": role,
        "evidence_version": POD_ADMISSION_EVIDENCE_VERSION,
        "provenance": {
            "source_artifact": "docs/forecasting/result-pod-admission-audit.md",
            "measurement_run_id": f"pod-restatement-2026-08-03:{book_type}",
            "measured_at": POD_ADMISSION_EVIDENCE_AS_OF,
            "methodology_version": POD_ADMISSION_POLICY_VERSION,
        },
        **measurements,
    }

# Evidence reproduced from the corrected restatement and the pod-admission
# audit. Missing values are intentional: the paper gate must fail closed until
# the missing measurement is supplied by a later, frozen research run.
POD_ADMISSION_EVIDENCE: dict[str, dict[str, Any]] = {
    "fx_carry": _record(
        "fx_carry", "alpha", deflated_prob=0.817, corr_to_book=-0.213,
        uncond_corr=-0.213, tail_corr=0.246,
        stress={"GFC": {"covered": True, "cum_return": -0.171},
                "COVID": {"covered": True, "cum_return": -0.053}},
    ),
    "merger_arb": _record(
        "merger_arb", "alpha", deflated_prob=0.870, corr_to_book=-0.165,
        uncond_corr=-0.165, tail_corr=-0.189,
        stress={"GFC": {"covered": True, "cum_return": -0.432},
                "COVID": {"covered": True, "cum_return": -0.224}},
    ),
    "credit_carry": _record(
        "credit_carry", "alpha", deflated_prob=0.527, corr_to_book=0.061,
        uncond_corr=0.061, tail_corr=0.191,
        stress={"GFC": {"covered": True, "cum_return": -0.181},
                "COVID": {"covered": True, "cum_return": 0.107}},
    ),
    # These candidates are intentionally reclassified as diversifiers. Their
    # current records have useful correlation data but lack the complete
    # leave-one-out risk-reduction and stress evidence required for promotion.
    "futures_trend": _record(
        "futures_trend", "diversifier", corr_to_book=0.017,
        uncond_corr=0.017, tail_corr=0.101,
        leave_one_out_risk_reduction=None, stress={},
    ),
    "cot_positioning": _record(
        "cot_positioning", "diversifier", corr_to_book=-0.063,
        uncond_corr=-0.063, tail_corr=None,
        leave_one_out_risk_reduction=None, stress={},
    ),
    "country_rotation": _record(
        "country_rotation", "diversifier", corr_to_book=-0.079,
        uncond_corr=-0.079, tail_corr=None,
        leave_one_out_risk_reduction=None, stress={},
    ),
    "macro_rotation": _record(
        "macro_rotation", "diversifier", corr_to_book=0.000,
        uncond_corr=0.000, tail_corr=None,
        # Measured 2026-08-05 (docs/forecasting/result-macro-rotation-loo-v1.md):
        # LOO vol reduction -0.006 vs the +0.05 bar — the gate now fails on a
        # measured number, not absence of evidence. At production floored-MV
        # weights the pod's trailing edge is ~0 -> near-zero capital -> ~zero
        # book-risk contribution. Window 2013+ (excludes GFC, where its
        # crisis-flat guard is most valuable — recorded caveat).
        leave_one_out_risk_reduction=-0.006,
        risk_reduction_metric="annualized vol of monthly book net returns, meanvar_floored allocator, 2013+ common sample",
        stress={"GFC": {"covered": True, "cum_return": 0.0},
                "COVID": {"covered": True, "cum_return": 0.0438},
                "BEAR22": {"covered": True, "cum_return": 0.1963}},
        provenance={
            "source_artifact": "docs/forecasting/result-macro-rotation-loo-v1.md",
            "measurement_run_id": "macro-rotation-loo-2026-08-05",
            "measured_at": "2026-08-05",
            "methodology_version": POD_ADMISSION_POLICY_VERSION,
        },
    ),
    "carry_curve": _record(
        "carry_curve", "alpha", deflated_prob=0.471, corr_to_book=-0.016,
        uncond_corr=-0.016, tail_corr=None, stress={},
    ),
    "long_vol_tail_mt": _record(
        "long_vol_tail_mt", "hedge", uncond_corr=-0.176, tail_corr=-0.271,
        stress={"COVID": {"covered": True, "cum_return": 0.840},
                "EU2011": {"covered": True, "cum_return": 0.242},
                "volmg18": {"covered": True, "cum_return": 0.239},
                "GFC": {"covered": True, "cum_return": -0.050}},
        # Convexity, executable liquidity, premium/bleed, implementation-cost
        # and forward-monitor evidence have not yet been measured. Their
        # omission deliberately keeps this promising hedge paper-only.
    ),
}


def evidence_for(book_type: str) -> dict[str, Any] | None:
    """Return a defensive copy of the frozen evidence for one candidate."""
    evidence = POD_ADMISSION_EVIDENCE.get(str(book_type))
    return deepcopy(evidence) if evidence is not None else None


def filter_registered_pod_specs(
    specs: list[tuple[str, str]] | tuple[tuple[str, str], ...],
    *,
    gate: Callable[..., dict[str, Any]],
    who: str,
) -> list[tuple[str, str]]:
    """Apply the executable role-routed gate to a roster and fail closed.

    Structural core baselines are kept for paper comparison. Candidate sleeves
    with no frozen evidence, unresolved checks, or failed checks are excluded
    from the combined paper roster but continue on their own forward tracks.
    """
    kept: list[tuple[str, str]] = []
    for model_version, book_type in specs:
        if book_type in CORE_BOOK_TYPES:
            kept.append((model_version, book_type))
            continue

        evidence = evidence_for(book_type)
        if evidence is None:
            log.warning("%s: DROPPED %s — no frozen admission evidence", who, book_type)
            continue

        verdict = gate(**evidence)
        if verdict.get("admit"):
            kept.append((model_version, book_type))
            continue

        log.warning("%s: DROPPED %s — %s", who, book_type, verdict.get("reason"))

    return kept
