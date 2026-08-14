from __future__ import annotations

import inspect
import json

from app.fund_policy import lower_data_hybrid_inference_prereg_v2 as policy


def test_v2_is_metadata_only_and_runtime_closed():
    assert policy.load_and_validate() == {
        "valid": True,
        "metadata_only_validation": True,
        "forward_origins": 122,
        "static_optimizer_runtime_scope_only": True,
        "active_admission_authorized": False,
        "Pareto_owner_options_authorized": False,
        "trades_authorized": False,
    }
    source = inspect.getsource(policy)
    assert "canonical_real_evidence" not in source
    assert "reviewed_real_evidence_gate_v1" not in source


def test_v2_resolves_cost_active_and_Pareto_boundaries():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert payload["cost_tax"]["additional_product_fee_deduction"] == 0
    assert payload["active_diagnostic"]["active_admission_owner_option_or_policy_evidence"] is False
    assert payload["inference_and_options"]["Pareto_v3_execution"] is False
    assert payload["metrics"]["real_return_tax_law_stress_hurdle_and_named_scenario_metrics"].endswith("block_Pareto_owner_options")


def test_all_operational_authority_remains_false():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert all(payload["authority"][key] is False for key in policy.FALSE_AUTHORITY)
