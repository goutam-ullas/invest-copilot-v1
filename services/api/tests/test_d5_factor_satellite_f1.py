from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy import d5_factor_satellite_f1 as f1


pytestmark = pytest.mark.unit
REPO_ROOT = Path(__file__).resolve().parents[3]


def _config():
    return json.loads((REPO_ROOT / f1.CONFIG_PATH).read_text(encoding="ascii"))


def test_exact_three_selected_one_held_without_outcome_authority():
    receipt = f1.build_f1_receipt(REPO_ROOT)
    assert receipt["selected_for_f2_source_binding_only"] == [
        "qv_long_only", "global_momentum"
    ]
    assert receipt["held_before_outcomes"] == ["global_small_value", "global_multifactor"]
    assert not any(receipt["authority"].values())
    assert len(receipt["content_sha256"]) == 64
    claimed = receipt.pop("content_sha256")
    assert claimed == hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda x: x.__setitem__("extra", False), "root schema"),
        (lambda x: x["candidate_order"].reverse(), "candidate order"),
        (lambda x: x["authority"].__setitem__("allocation", True), "entirely false"),
        (lambda x: x["authority"].pop("trades"), "entirely false"),
        (lambda x: x["authority"].__setitem__("live_trading", False), "entirely false"),
        (lambda x: x["decision_rule"]["forbidden_inputs"].remove("fund_return"), "prohibit outcome"),
        (lambda x: x["decision_rule"]["forbidden_inputs"].remove("realized_sharpe"), "prohibit outcome"),
        (lambda x: x["decision_rule"]["eligible_inputs"].append("one_year_total_return"), "prohibit outcome"),
        (lambda x: x["decision_rule"].__setitem__("rule", "Historical returns may decide selection."), "prohibit outcome"),
        (lambda x: x["records"]["qv_long_only"]["expression"].__setitem__("isin", "SUBSTITUTE"), "identity differs"),
        (lambda x: x["records"]["global_momentum"]["operational_status"].__setitem__("ibkr_contract", "QUALIFIED"), "exact qualified"),
        (lambda x: x["records"]["global_multifactor"].__setitem__("expression", {}), "remain held"),
        (lambda x: x["records"]["global_small_value"].pop("content_sanity"), "content-sanity"),
        (lambda x: x["records"]["qv_long_only"]["content_sanity"]["reviewed_fields"].__setitem__("ocf_bps", 999), "metadata or source"),
        (lambda x: x["records"]["global_momentum"]["content_sanity"]["reviewed_fields"].__setitem__("isin", "SUBSTITUTE"), "metadata or source"),
        (lambda x: x["records"]["qv_long_only"].__setitem__("official_sources", ["https://example.com"]), "metadata or source"),
    ],
)
def test_mutations_fail_closed(mutation, match):
    value = copy.deepcopy(_config())
    mutation(value)
    with pytest.raises(ValueError, match=match):
        f1.validate_f1_config(value)


def test_config_binding_detects_byte_change(tmp_path):
    target = tmp_path / f1.CONFIG_PATH
    target.parent.mkdir(parents=True)
    target.write_bytes((REPO_ROOT / f1.CONFIG_PATH).read_bytes())
    first = f1.build_f1_receipt(tmp_path)
    target.write_bytes(target.read_bytes() + b"\n")
    second = f1.build_f1_receipt(tmp_path)
    assert first["config_binding"]["sha256"] != second["config_binding"]["sha256"]
