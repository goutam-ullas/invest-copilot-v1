"""The arm registry and its pre-registration.

The properties worth testing here are not "does the dict have keys" but the ones
that make a later positive result believable: exactly one primary comparison,
multiplicity stated as a number, a kill rule declared in both directions, a
registration hash that moves if the rules are edited, and a sampler that refuses
loudly rather than returning zero rows.
"""
from __future__ import annotations

import pathlib

import pytest

from app.evals import arm_registry as ar
from app.evals import measurement_universe as mu


# ---------------------------------------------------------------------------
# arms
# ---------------------------------------------------------------------------

def test_the_structured_arm_is_not_the_default():
    """The recorded head-to-head favours the holistic arm on the realised metric
    (L/S t 2.24 vs 0.54, skew 3.72 vs 1.52) and the paired bootstrap failed a 95%
    bar. So structure does not get to be primary by assumption."""
    assert ar.PRIMARY_ARM == "holistic:v2"
    assert ar.ARMS["holistic:v2"]["role"] == "primary"
    assert ar.ARMS["structured:v2"]["role"] == "secondary"


def test_both_llm_arms_share_a_pack_tier_so_the_pair_is_comparable():
    a, b = ar.ARMS["holistic:v2"], ar.ARMS["structured:v2"]
    assert a["pack_tier"] == b["pack_tier"], "different evidence would confound the pair"


def test_two_controls_with_different_jobs():
    """A deterministic anchor stops arm-vs-arm becoming a treadmill; a null control
    measures the floor, which is -0.067 rather than zero."""
    assert ar.ARMS[ar.CONTROL_ARM]["role"] == "control"
    assert ar.ARMS[ar.NULL_ARM]["role"] == "null_floor"
    assert ar.ARMS[ar.CONTROL_ARM]["model"] == "deterministic"
    assert ar.ARMS[ar.NULL_ARM]["model"] == "null"


def test_llm_arms_excludes_the_controls():
    assert set(ar.llm_arms()) == {"holistic:v2", "structured:v2", "blind_reconcile:v2"}
    assert ar.CONTROL_ARM not in ar.llm_arms()


def test_holistic_arm_imposes_no_driver_schema():
    """The bet under test is that value survives WITHOUT projection onto drivers."""
    emits = ar.ARMS["holistic:v2"]["emits"]
    assert "ordinal_score" in emits and "ev_asymmetry" in emits
    for driver in ("g_base", "terminal_margin", "p_bull"):
        assert driver not in emits


def test_structured_arm_carries_a_y1_field_for_fast_realisation_scoring():
    """A single 5y CAGR cannot be scored quarterly; y1 exists to make the process
    metric turn faster, and is a process metric only."""
    assert "y1_growth" in ar.ARMS["structured:v2"]["emits"]


# ---------------------------------------------------------------------------
# pre-registration integrity
# ---------------------------------------------------------------------------

def test_exactly_one_primary_comparison():
    """Two primaries is two chances, which is the thing being guarded against."""
    p = ar.PRE_REGISTRATION["primary"]
    assert isinstance(p, dict)
    assert p["comparison"] == f"{ar.PRIMARY_ARM} vs {ar.CONTROL_ARM}"
    assert p["paired"] is True
    assert "frac>0" in p["threshold"] and "0.95" in p["threshold"]


def test_multiplicity_is_a_number_not_a_gesture():
    m = ar.PRE_REGISTRATION["multiplicity"]
    assert m["method"] == "bonferroni"
    assert m["family_size"] == len(ar.PRE_REGISTRATION["secondary"])
    assert m["adjusted_alpha"] == pytest.approx(0.05 / m["family_size"])
    assert "new registration id" in m["note"]


def test_the_blend_is_explicitly_exploratory():
    """Blend weights are a free parameter — exactly the lambda problem. It may be
    reported; it may not be primary."""
    blend = next(s for s in ar.PRE_REGISTRATION["secondary"] if "blend" in s["comparison"])
    assert "EXPLORATORY" in blend["note"]
    assert "blend" not in ar.PRE_REGISTRATION["primary"]["comparison"]


def test_kill_criteria_are_declared_in_both_directions():
    k = ar.PRE_REGISTRATION["kill_criteria"]
    assert k["at_months"] == 18
    assert k["stop_if"] and k["continue_only_if"]
    # an unstable arm is unmeasurable regardless of its point estimate
    assert "self-consistency" in k["also_stop_if"].lower()


def test_validity_conditions_require_the_process_gates_and_the_null_band():
    conds = " ".join(ar.PRE_REGISTRATION["validity_conditions"])
    assert "P0 and P1" in conds
    assert "self-consistency" in conds
    assert "null" in conds
    assert "pack_sha" in conds, "pack once, judge many — or the pair is confounded"
    assert "FORWARD-sealed" in conds


def test_registration_travels_with_the_universe_and_readout_rule():
    assert ar.PRE_REGISTRATION["universe_id"] == mu.MEASUREMENT_UNIVERSE_ID
    assert ar.PRE_REGISTRATION["readout_rule"] == mu.READOUT_RULE


def test_honest_expectations_state_the_prior_is_a_null():
    """Written before the outcome so a negative result cannot later be spun."""
    txt = ar.PRE_REGISTRATION["honest_expectations"]
    assert "null" in txt and "0.857" in txt


def test_registration_sha_moves_when_the_rules_change(monkeypatch):
    before = ar.registration_sha()
    patched = dict(ar.PRE_REGISTRATION)
    patched["primary"] = {**patched["primary"], "threshold": "anything positive"}
    monkeypatch.setattr(ar, "PRE_REGISTRATION", patched)
    assert ar.registration_sha() != before, "an edited rule must be detectable"


# ---------------------------------------------------------------------------
# costing and the spend gate
# ---------------------------------------------------------------------------

def test_cost_estimate_uses_the_recorded_per_call_figures():
    est = ar.estimate_cost_usd(["holistic:v2"], n_symbols=100)
    assert est["per_arm"]["holistic:v2"]["per_name"] == pytest.approx(0.21)
    assert est["total_usd"] == pytest.approx(21.0)


def test_controls_are_free():
    est = ar.estimate_cost_usd([ar.CONTROL_ARM, ar.NULL_ARM], n_symbols=1000)
    assert est["total_usd"] == 0.0


def test_sampling_llm_arms_raises_without_authorization(monkeypatch):
    """Raises rather than returning a status: a sampler that silently produced zero
    rows would read as 'the arm found nothing' — a false negative dressed as a
    result."""
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    with pytest.raises(ar.SpendNotAuthorized) as exc:
        ar.require_spend_authorization(["holistic:v2"], n_symbols=47)
    # the refusal has to say what it would have cost, or the decision is uninformed
    assert "USD" in str(exc.value) and "ARMS_LLM_SPEND_AUTHORIZED=1" in str(exc.value)


def test_deterministic_arms_run_without_authorization(monkeypatch):
    """The control must be able to accrue immediately — it is the absolute anchor,
    and it costs nothing."""
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    est = ar.require_spend_authorization([ar.CONTROL_ARM, ar.NULL_ARM], n_symbols=47)
    assert est["total_usd"] == 0.0


def test_authorization_permits_llm_sampling(monkeypatch):
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", True)
    est = ar.require_spend_authorization(["holistic:v2", "structured:v2"],
                                        n_symbols=47, calls_per_name=1)
    # 47 * (0.21 + 0.21)
    assert est["total_usd"] == pytest.approx(19.74, abs=0.01)


def test_describe_surfaces_the_gate_state():
    d = ar.describe()
    assert d["registration_sha"] == ar.registration_sha()
    assert d["llm_spend_authorized"] in (True, False)
    assert set(d["arms"]) == set(ar.ARMS)


# ---------------------------------------------------------------------------
# R7 — blind_reconcile:v1, and the two defects registering it exposed
# ---------------------------------------------------------------------------

def test_the_blind_arm_is_visible_to_the_sampler():
    """An arm the sampler cannot see never runs, and silently drops out of cost
    estimates too. Registering blind_reconcile:v1 exposed that llm_arms() filtered
    on a hardcoded pair of families."""
    assert "blind_reconcile:v2" in ar.llm_arms()
    assert ar.arm("blind_reconcile:v2")["family"] == ar.FAMILY_BLIND


def test_the_blind_arm_withholds_the_anchor_rather_than_asking_it_be_ignored():
    """Prompt-level 'ignore the anchor' is PROVEN cosmetic (PIT-vs-Oracle Jaccard
    0.43-0.54: the model self-reports compliance while reciting what it knows). The
    fix is structural, so the pack tier must differ from the anchored arms'."""
    blind = ar.arm("blind_reconcile:v2")
    assert blind["pack_tier"] == "standard_blind"
    assert blind["pack_tier"] != ar.arm("structured:v2")["pack_tier"]
    assert "reconciliation" in blind["elicitation_ver"]


def test_the_blind_arm_is_paired_on_model_with_the_accruing_arms():
    """A different model would confound the architecture comparison with a model
    comparison."""
    assert ar.arm("blind_reconcile:v2")["model"] == ar.arm("structured:v2")["model"]


def test_adding_an_arm_CHANGES_the_registration_hash():
    """The defect this caught. registration_sha hashed only the prose block, so
    adding an arm left it UNCHANGED — a sealed commitment claiming one id could
    correspond to a 4-arm or a 5-arm registry, and the block's own note ('adding an
    arm ... requires a new registration id') was enforced by nothing."""
    import json as _json
    sha = ar.registration_sha()
    assert len(sha) == 64
    # the hash input must actually contain the arm set
    payload = _json.dumps(
        {"pre_registration": ar.PRE_REGISTRATION,
         "arms": {k: dict(v) for k, v in sorted(ar.ARMS.items())}},
        sort_keys=True, default=str)
    import hashlib
    assert hashlib.sha256(payload.encode()).hexdigest() == sha


def test_multiplicity_widened_with_the_new_arm():
    """Adding an arm adds a secondary comparison. Not widening the correction is
    p-hacking by accretion — each new arm quietly buys another chance to find
    something."""
    m = ar.PRE_REGISTRATION["multiplicity"]
    assert m["family_size"] >= 4
    assert abs(m["adjusted_alpha"] - m["nominal_alpha"] / m["family_size"]) < 1e-12


# ---------------------------------------------------------------------------
# v2 — the opus-5 repoint, and what a repoint must NOT do
# ---------------------------------------------------------------------------

def test_the_repoint_registered_NEW_ids_instead_of_editing_the_old_ones():
    """Arms are keyed by (family, model, prompt_ver, pack_tier, elicitation_ver),
    so changing the model IS a new arm whether or not the id changes. Editing the
    v1 entries in place would have re-labelled opus-4-8 process evidence as
    opus-5 — silently, and with nothing in the digest to show it."""
    for old, new in (("holistic:v1", "holistic:v2"),
                     ("structured:v1", "structured:v2"),
                     ("blind_reconcile:v1", "blind_reconcile:v2")):
        assert ar.ARMS[old]["model"] == "claude-opus-4-8", "v1 evidence re-labelled"
        assert ar.ARMS[new]["model"] == "claude-opus-5"
        assert ar.ARMS[old]["superseded_by"] == new
        assert ar.ARMS[new]["supersedes"] == old


def test_the_repoint_changed_ONLY_the_model():
    """A repoint that also moved the prompt or the pack would confound a model
    comparison with an elicitation comparison, and there would be no way to tell
    afterwards which one moved the result."""
    for old, new in (("holistic:v1", "holistic:v2"),
                     ("structured:v1", "structured:v2")):
        a, b = ar.ARMS[old], ar.ARMS[new]
        for field in ("family", "prompt_ver", "pack_tier", "elicitation_ver", "emits"):
            assert a[field] == b[field], f"{field} moved alongside the model"


def test_retired_arms_are_kept_but_NOT_sampled():
    """Two separate requirements. Kept: the P2/P3 evidence gathered under opus-4-8
    is only interpretable if the arm is still describable. Not sampled: every
    entry point defaults arm_ids to llm_arms(), so a registry holding both
    generations would sample six arms and double the spend — inside the very gate
    that exists to price a run before authorising it."""
    assert set(ar.retired_arms()) == {"holistic:v1", "structured:v1", "blind_reconcile:v1"}
    for aid in ar.retired_arms():
        assert aid in ar.ARMS, "retired must mean retired, not deleted"
        assert aid not in ar.llm_arms(), "a retired arm would be re-sampled"
    assert set(ar.llm_arms(include_retired=True)) == set(ar.llm_arms()) | set(ar.retired_arms())


def test_the_new_model_is_PRICED_so_the_spend_gate_can_still_quote_a_number():
    """An unpriced model estimates a real run at $0.00. The gate would still raise
    — the model is not deterministic/null — but the figure in the refusal, which
    is the whole point of quoting an estimate, would be a lie."""
    est = ar.estimate_cost_usd(ar.llm_arms(), n_symbols=100)
    assert est["total_usd"] > 0
    for aid in ar.llm_arms():
        assert est["per_arm"][aid]["per_name"] > 0, f"{aid} priced at zero"


def test_retiring_an_arm_MOVES_the_registration_hash():
    """`role` used to be stripped from the digest as a mere label. It now carries
    'retired' — i.e. which arms accrue — so a digest blind to it has exactly the
    hole that stripping ARMS entirely had: one sealed id, two different experiments."""
    import copy
    before = ar.registration_sha()
    saved = copy.deepcopy(ar.ARMS["structured:v1"])
    try:
        ar.ARMS["structured:v1"]["role"] = "secondary"   # un-retire it
        assert ar.registration_sha() != before, "retirement is invisible to the seal"
    finally:
        ar.ARMS["structured:v1"] = saved
    assert ar.registration_sha() == before


def test_family_size_is_DERIVED_not_typed():
    """The comment claimed 'DERIVED ... never hand-typed' while the value was the
    literal 4. It matched by luck and would have drifted the moment a secondary
    was added. A multiplicity correction that understates the family makes every
    other guard in this module cosmetic."""
    m = ar.PRE_REGISTRATION["multiplicity"]
    assert m["family_size"] == len(ar.PRE_REGISTRATION["secondary"])
    assert m["adjusted_alpha"] == m["nominal_alpha"] / m["family_size"]
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "app/evals/arm_registry.py").read_text()
    assert '"family_size": None' in src, "value re-typed as a literal"


def test_the_secondary_comparisons_name_the_ARMS_THAT_ACCRUE():
    """A pre-registration naming retired arms would declare an experiment nobody
    is running, and the multiplicity count would price comparisons that never
    happen while the real ones go uncorrected."""
    declared = " ".join(c["comparison"] for c in ar.PRE_REGISTRATION["secondary"])
    for dead in ar.retired_arms():
        assert dead not in declared, f"{dead} is retired but still pre-registered"
    assert ar.PRIMARY_ARM not in ar.retired_arms()


def test_the_blind_arm_declares_the_probability_triple_it_actually_emits():
    """v1 declared five fields, but the blind prompt IS the structured prompt with
    {bar} deleted, so it elicits the full driver set. The stale list made
    emits_probability_triple() report False for an arm that emits one — P3 skipped
    as 'unmeasurable' where it is perfectly measurable."""
    assert ar.emits_probability_triple("structured:v2")
    assert ar.emits_probability_triple("blind_reconcile:v2")
    assert not ar.emits_probability_triple("holistic:v2"), "holistic emits no triple"


def test_consistency_key_returns_None_rather_than_a_wrong_default():
    """The sampler used `"g_base" if aid == "structured:v1" else "ordinal_score"`,
    which hands every other arm a key it may not emit. A probe scoring zero
    comparisons reports no failures, and that is indistinguishable from a pass."""
    assert ar.consistency_key_for("structured:v2") == ("g_base", "ratio")
    assert ar.consistency_key_for("holistic:v2") == ("ordinal_score", "ordinal")
    assert ar.consistency_key_for(ar.CONTROL_ARM) is None
    assert ar.consistency_key_for("no_such_arm") is None
