"""The published reasoning-model label must come from the ARM, not a constant.

`CURRENT_LLM_MODEL` is a single global standing in for a per-row fact. While
exactly one frontier arm existed it was harmless. It stops being harmless the
moment arms are repointed or two model generations accrue side by side — and it
fails on the Track-Along surface, whose whole claim is that the record is
checkable. A wrong model label there is not a cosmetic defect.
"""
from __future__ import annotations

from app.evals import forward_ledger as fl
from app.evals import arm_registry as ar


def test_a_repointed_arm_is_labelled_with_the_model_it_ACTUALLY_ran():
    """The defect. Both generations classify as llm_current, so the constant would
    publish opus-4-8 cells and opus-5 cells under the same model name."""
    assert fl.reasoning_model_for("arm:holistic:v2") == "claude-opus-5"
    assert fl.reasoning_model_for("arm:holistic:v1") == "claude-opus-4-8"
    assert fl.reasoning_model_for("arm:holistic:v2") != fl.reasoning_model_for("arm:holistic:v1")


def test_every_sampled_arm_resolves_its_own_model():
    for aid in ar.llm_arms():
        assert fl.reasoning_model_for(f"arm:{aid}") == ar.arm(aid)["model"]


def test_a_retired_arm_still_reports_the_model_its_cells_were_gathered_under():
    """Retired arms hold evidence. Re-labelling their cells with the successor's
    model would silently backdate opus-5 onto opus-4-8 work."""
    for aid in ar.retired_arms():
        assert fl.reasoning_model_for(f"arm:{aid}") == ar.arm(aid)["model"]


def test_registered_arms_classify_as_current_and_are_publishable():
    for aid in ar.llm_arms():
        assert fl.llm_provenance(f"arm:{aid}") == "llm_current"
        assert fl.is_publishable_llm_arm(f"arm:{aid}")


def test_control_arms_are_not_given_an_llm_label():
    """A deterministic control carries no model. Labelling it with one would put a
    reasoning model on a row that never called anything."""
    assert fl.registered_arm_model(f"arm:{ar.CONTROL_ARM}") is None
    assert fl.registered_arm_model(f"arm:{ar.NULL_ARM}") is None
    assert fl.reasoning_model_for(f"arm:{ar.CONTROL_ARM}") == "deterministic (no LLM)"


def test_unknown_and_non_arm_model_versions_fall_through_unchanged():
    """The existing pods must be untouched — this adds a resolution step, it does
    not reclassify anything that was already working."""
    assert fl.registered_arm_model("arm:no_such:v9") is None
    assert fl.registered_arm_model("assumption_value_gap:v1") is None
    assert fl.llm_provenance("assumption_value_gap:v1") == "llm_dated"
    assert not fl.is_publishable_llm_arm("assumption_value_gap:v1")
    assert fl.reasoning_model_for(fl.FRONTIER_LEDGER_MODEL_VERSION) == fl.CURRENT_LLM_MODEL
    assert fl.llm_provenance("qv_factor:v2") == "deterministic"
