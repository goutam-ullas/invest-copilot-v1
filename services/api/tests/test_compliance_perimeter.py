"""Tests for the advice perimeter.

The point of these tests is not that clean payloads pass. It is that dirty
payloads are *refused*. A guard that never rejects anything gives false
assurance and is worse than no guard, because it is believed. Every rule in
`perimeter.py` therefore has at least one payload here that it must catch, and
the false-positive suite pins the legitimate tax language it must not catch.
"""

from __future__ import annotations

import pytest

from app.compliance.perimeter import (
    AUTHORITY,
    PerimeterViolation,
    assert_no_recommendation,
    scan,
    with_authority,
)


# --------------------------------------------------------------------------
# Payloads the guard MUST reject. If any of these starts passing, the
# perimeter has gone inert and the product is shipping investment advice.
# --------------------------------------------------------------------------

MUST_REJECT: list[tuple[str, object]] = [
    (
        "directive_sell",
        {"summary": "Given the PFIC drag, you should sell the HDFC Top 100 fund."},
    ),
    (
        "we_recommend_switch",
        {"note": "We recommend switching into a US-domiciled ETF instead."},
    ),
    (
        "consider_buying",
        {"body": "You may want to consider buying an Irish-domiciled accumulating fund."},
    ),
    (
        "advise_rebalance",
        {"text": "We advise that you rebalance towards global equity this quarter."},
    ),
    (
        "imperative_sell",
        {"text": "Your exposure is concentrated. Sell your employer stock down to 10%."},
    ),
    (
        "imperative_bullet",
        {"actions": "Next steps:\n- Move into a QEF-electing fund\n- File Form 8621"},
    ),
    (
        "best_option_framing",
        {"conclusion": "The best allocation for you is 60% global equity, 40% bonds."},
    ),
    (
        "prohibited_key_recommendation",
        {"recommendation": "anything at all"},
    ),
    (
        "prohibited_key_target_allocation",
        {"result": {"target_allocation": {"equity": 0.6}}},
    ),
    (
        "prohibited_key_nested_in_list",
        {"items": [{"ok": 1}, {"suggested_action": "trim"}]},
    ),
    (
        "buried_deep_in_structure",
        {"a": {"b": [{"c": {"d": "We suggest you divest the Indian funds."}}]}},
    ),
]


@pytest.mark.parametrize("label,payload", MUST_REJECT, ids=[c[0] for c in MUST_REJECT])
def test_perimeter_rejects_recommendations(label: str, payload: object) -> None:
    findings = scan(payload)
    assert findings, f"perimeter went inert on {label!r}: {payload!r}"
    with pytest.raises(PerimeterViolation):
        assert_no_recommendation(payload)


def test_guard_is_not_inert_overall() -> None:
    """A single assertion that the suite as a whole has teeth.

    If a refactor neuters the patterns, the parametrised cases above fail
    individually; this one states the property directly so the reason is
    legible in the failure output.
    """
    rejected = sum(1 for _, payload in MUST_REJECT if scan(payload))
    assert rejected == len(MUST_REJECT), (
        f"perimeter caught only {rejected}/{len(MUST_REJECT)} known-bad payloads"
    )


# --------------------------------------------------------------------------
# Payloads the guard MUST NOT reject. These are the product's actual output:
# tax computation, filing obligations, and measured facts about holdings.
# A guard that blocks these is unusable and will be switched off.
# --------------------------------------------------------------------------

MUST_PASS: list[tuple[str, object]] = [
    (
        "filing_obligation",
        {"note": "You should file Form 8621 for each PFIC you hold this year."},
    ),
    (
        "election_deadline",
        {"note": "You must report these holdings on an FBAR by the deadline."},
    ),
    (
        "computation_result",
        {
            "excess_distribution_tax": 41250.0,
            "interest_charge": 12880.0,
            "share_of_gain_consumed": 0.63,
        },
    ),
    (
        "measured_concentration",
        {"summary": "Employer stock is 47% of your investable assets."},
    ),
    (
        "regime_description",
        {
            "body": "Under the default excess distribution method, gains are "
            "allocated ratably across the holding period and prior-year "
            "amounts carry an interest charge."
        },
    ),
    (
        "impersonal_library_text",
        {
            "body": "Historical evidence shows the benefit curve flattening "
            "between R08 and R12; beyond that, drawdown rose faster than "
            "hurdle clearance."
        },
    ),
    (
        "election_language_is_not_a_transaction",
        {"note": "You should elect mark-to-market treatment before the deadline."},
    ),
    ("empty", {}),
    ("none", None),
]


@pytest.mark.parametrize("label,payload", MUST_PASS, ids=[c[0] for c in MUST_PASS])
def test_perimeter_allows_computation_and_tax_language(label: str, payload: object) -> None:
    findings = scan(payload)
    assert not findings, f"false positive on {label!r}: {[f.as_dict() for f in findings]}"
    assert_no_recommendation(payload)


# --------------------------------------------------------------------------
# The authority block
# --------------------------------------------------------------------------


def test_with_authority_attaches_block() -> None:
    out = with_authority({"excess_distribution_tax": 1.0})
    assert out["authority"] == AUTHORITY
    assert out["authority"]["recommendation"] is False
    assert out["authority"]["computation_only"] is True


def test_with_authority_refuses_a_bad_payload() -> None:
    """The check and the disclosure cannot drift apart.

    Nothing may carry the authority block without having been scanned.
    """
    with pytest.raises(PerimeterViolation):
        with_authority({"summary": "You should sell these units."})


def test_with_authority_does_not_mutate_input() -> None:
    payload = {"value": 1}
    with_authority(payload)
    assert "authority" not in payload


def test_authority_block_is_copied_not_shared() -> None:
    out = with_authority({"value": 1})
    out["authority"]["advice"] = True
    assert AUTHORITY["advice"] is False


# --------------------------------------------------------------------------
# Failure behaviour
# --------------------------------------------------------------------------


def test_scanner_failure_is_a_finding_not_a_pass(monkeypatch) -> None:
    """A broken scanner must never read as a clean payload."""

    def boom(*_args, **_kwargs):
        raise RuntimeError("walk exploded")

    monkeypatch.setattr("app.compliance.perimeter._walk", boom)
    findings = scan({"anything": "at all"})
    assert findings and findings[0].rule == "scanner_error"
    with pytest.raises(PerimeterViolation):
        assert_no_recommendation({"anything": "at all"})


def test_violation_message_names_the_rule_and_path() -> None:
    with pytest.raises(PerimeterViolation) as excinfo:
        assert_no_recommendation({"result": {"target_allocation": {"equity": 0.6}}})
    message = str(excinfo.value)
    assert "prohibited_key" in message
    assert "target_allocation" in message
