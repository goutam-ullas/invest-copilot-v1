from __future__ import annotations

import pytest

from app.fund_policy import pmo1_phase_b_runtime_v1 as runtime
from app.fund_policy.pmo1_phase_b_kernel_v1 import PMO1PhaseBError


def test_runtime_identity_matches_exact_bound_runtime():
    identity = runtime.authenticate_runtime()
    assert identity["numpy_tree_entries"] > 0


def test_runtime_authentication_fails_closed(monkeypatch):
    monkeypatch.setattr(runtime, "EXPECTED_NUMPY_TREE_SHA256", "0" * 64)
    with pytest.raises(PMO1PhaseBError):
        runtime.authenticate_runtime()
