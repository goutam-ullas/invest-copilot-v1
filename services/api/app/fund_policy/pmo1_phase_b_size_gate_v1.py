"""Deterministic synthetic size validation for PMO1 Phase B.

This module generates only preregistered AR(1) null panels. It has no private,
filesystem, environment, database, network, portfolio, or broker access.
"""

from __future__ import annotations

import hashlib
import math
from typing import Mapping

import numpy as np

from app.fund_policy import pmo1_phase_b_kernel_v1 as kernel


RHOS = ("0.0", "0.3", "0.6")
STREAMS = tuple((candidate, comparator) for candidate in kernel.CANDIDATES for comparator in kernel.COMPARATORS)


def _uniform(rho: str, panel: int, stream: int, time_index: int, uniform_index: int) -> float:
    preimage = f"PMO1B3SIZE|{rho}|{panel}|{stream}|{time_index}|{uniform_index}".encode("ascii")
    integer = int.from_bytes(hashlib.sha256(preimage).digest()[:8], "big", signed=False)
    return (integer + 0.5) / 18446744073709551616.0


def _normal(rho: str, panel: int, stream: int, time_index: int) -> float:
    first = _uniform(rho, panel, stream, time_index, 1)
    second = _uniform(rho, panel, stream, time_index, 2)
    return math.sqrt(-2.0 * math.log(first)) * math.cos(2.0 * math.pi * second)


def generate_null_panels(rho_text: str, panels: int) -> np.ndarray:
    if rho_text not in RHOS or panels <= 0:
        raise kernel.PMO1PhaseBError("size DGP identity differs")
    rho = float(rho_text)
    innovation_scale = math.sqrt(1.0 - rho * rho)
    values = np.empty((panels, len(STREAMS), 24), dtype=np.float64)
    for panel_zero in range(panels):
        panel = panel_zero + 1
        for stream, (_, comparator) in enumerate(STREAMS):
            state = 0.0
            for time_index in range(-240, 24):
                state = rho * state + innovation_scale * _normal(rho_text, panel, stream, time_index)
                if time_index >= 0:
                    values[panel_zero, stream, time_index] = state + kernel.BOUNDARIES[comparator] / 12.0
    return values


def bootstrap_count_matrix(candidate: str, comparator: str, resamples: int) -> np.ndarray:
    if resamples <= 0:
        raise kernel.PMO1PhaseBError("size bootstrap count differs")
    counts = np.zeros((resamples, 24), dtype=np.float64)
    for replication in range(1, resamples + 1):
        positions = []
        for block in range(4):
            start = kernel._bootstrap_start(candidate, comparator, replication, block, 6)
            positions.extend((start + offset) % 24 for offset in range(6))
        for position in positions:
            counts[replication - 1, position] += 1.0
    return counts


def evaluate_rho(rho_text: str, *, panels: int = 2000, resamples: int = 9999) -> Mapping[str, float | int | bool]:
    values = generate_null_panels(rho_text, panels)
    raw = np.empty((panels, len(kernel.CANDIDATES)), dtype=np.float64)
    for candidate_index, candidate in enumerate(kernel.CANDIDATES):
        component = []
        for comparator_index, comparator in enumerate(kernel.COMPARATORS):
            stream = candidate_index * len(kernel.COMPARATORS) + comparator_index
            component.append(kernel.bootstrap_p_values_matrix(
                values[:, stream, :], candidate, comparator, resamples=resamples,
            ))
        raw[:, candidate_index] = np.maximum.reduce(component)
    any_rejection = 0
    for panel in range(panels):
        rejected = kernel.holm({candidate: float(raw[panel, index]) for index, candidate in enumerate(kernel.CANDIDATES)})
        any_rejection += int(any(rejected.values()))
    fwer = any_rejection / panels
    return {
        "any_rejection_panels": any_rejection,
        "empirical_fwer": fwer,
        "panels": panels,
        "passed": fwer <= 0.06,
        "resamples": resamples,
        "rho": rho_text,
    }


def evaluate_size_gate(*, panels: int = 2000, resamples: int = 9999) -> Mapping[str, object]:
    results = {rho: evaluate_rho(rho, panels=panels, resamples=resamples) for rho in RHOS}
    return {
        "all_passed": all(bool(result["passed"]) for result in results.values()),
        "results": results,
    }
