from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy.strategic_d3_account_truth import load_d3c_account_truth_context


OWNER = "pilot_project_owner_personal_fund"


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def _config() -> Path:
    return _root() / "services/api/config/fund_transition/pilot_project_owner_personal_fund_d3c_context.json"


def test_owner_rollforward_authenticates_signed_research_basis_without_current_nav_claim():
    context = load_d3c_account_truth_context(
        _config(), repo_root=_root(), owner_profile_id=OWNER,
    )
    assert context.valuation_basis_date == "2026-08-03"
    assert context.signed_mandate_nav_eur == 307_432.30
    assert context.signed_deployable_capital_eur == 304_396.29
    assert context.retained_tax_reserve_eur == 3_036.01
    assert context.research_rollforward_eligible is True
    assert context.current_exact_nav_claimed is False


def test_context_rejects_hash_owner_and_authority_drift(tmp_path):
    original = json.loads(_config().read_text(encoding="utf-8"))
    for mutation, message in (
        (lambda body: body["account_truth_rollforward"].update(sha256="0" * 64), "hash binding"),
        (lambda body: body.update(owner_profile_id="other"), "identity"),
        (lambda body: body["controls"].update(orders_authorized=True), "prohibited authority"),
        (lambda body: body["controls"].update(owner_specific_transition_research_authorized=False), "prohibited authority"),
    ):
        body = deepcopy(original)
        mutation(body)
        path = tmp_path / f"{hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_d3c_account_truth_context(path, repo_root=_root(), owner_profile_id=OWNER)
