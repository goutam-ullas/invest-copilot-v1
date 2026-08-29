"""A declared position, and the burden that comes with declaring it.

`on_frontier` says the trajectory the price implies is reachable; it needs
nothing beyond the notches that place the point. `off_frontier` says it is NOT
-- the more consequential claim, and the one published as a headline -- so it
carries the burden: a driver the inversion solves for, a value in the right
units, a reason that survives sanitisation, and a licensed claim behind it.

The invariant these tests exist to protect: a FAILED off_frontier declaration
drops to None, never to on_frontier. A claim that could not justify itself is
not evidence the seat agreed with the price.
"""
from __future__ import annotations

from app.engines.expectations import forecast_seats as fs


CLAIMS = {"c1": {"tier": "A", "notch_cap": 4}, "c2": {"tier": "B", "notch_cap": 2}}


def _off(**over):
    d = {"driver": "g0", "our_value": 0.20,
         "why_unreachable": "cohort p95 forward growth is 34.2%; this needs 45.7%",
         "cited_claim_ids": ["c1"]}
    d.update(over)
    return {"position": "off_frontier", "disagreement": d}


def test_on_frontier_needs_no_disagreement():
    pos, dis = fs.normalize_position({"position": "on_frontier"}, CLAIMS)
    assert pos == "on_frontier"
    assert dis is None


def test_off_frontier_with_a_complete_block_survives():
    pos, dis = fs.normalize_position(_off(), CLAIMS)
    assert pos == "off_frontier"
    assert dis["driver"] == "g0"
    assert dis["our_value"] == 0.20
    assert dis["cited_claim_ids"] == ["c1"]


# --- the asymmetry: a failed declaration is NOT agreement ------------------

def test_off_frontier_without_a_block_drops_to_none_not_on_frontier():
    pos, dis = fs.normalize_position({"position": "off_frontier"}, CLAIMS)
    assert pos is None and dis is None


def test_off_frontier_with_an_unsolvable_driver_drops_to_none():
    pos, _ = fs.normalize_position(_off(driver="wacc"), CLAIMS)
    assert pos is None


def test_off_frontier_citing_no_licensed_claim_drops_to_none():
    pos, _ = fs.normalize_position(_off(cited_claim_ids=["nope"]), CLAIMS)
    assert pos is None
    pos, _ = fs.normalize_position(_off(cited_claim_ids=[]), CLAIMS)
    assert pos is None


def test_off_frontier_with_no_reason_drops_to_none():
    pos, _ = fs.normalize_position(_off(why_unreachable="   "), CLAIMS)
    assert pos is None


def test_a_redacted_reason_drops_the_position():
    """`_sanitize_free_text` substitutes a placeholder rather than dropping,
    which is right for an audit column and wrong here — this text IS the
    justification. An off-frontier headline backed by '[reason redacted]' is
    worse than no headline. It also means the seat was reasoning about a price
    the price-blind pack never handed it."""
    pos, _ = fs.normalize_position(
        _off(why_unreachable="the shares are worth $180, not $505"), CLAIMS)
    assert pos is None


# --- units ----------------------------------------------------------------

def test_a_per_share_number_in_a_rate_field_is_rejected():
    """The band is a backstop, not the protection — it catches a category error
    (505.43 where a growth rate belongs), not a plausible-looking wrong rate.
    The real protection is that the pack carries no price to echo."""
    pos, _ = fs.normalize_position(_off(our_value=505.43), CLAIMS)
    assert pos is None


def test_margin_and_growth_have_different_bands():
    # -30% revenue growth is legal; a -30% terminal margin is not.
    assert fs.normalize_position(_off(driver="g0", our_value=-0.30), CLAIMS)[0] == "off_frontier"
    assert fs.normalize_position(_off(driver="mstar", our_value=-0.30), CLAIMS)[0] is None
    assert fs.normalize_position(_off(driver="mstar", our_value=0.42), CLAIMS)[0] == "off_frontier"


def test_a_non_numeric_value_is_rejected():
    assert fs.normalize_position(_off(our_value="lots"), CLAIMS)[0] is None
    assert fs.normalize_position(_off(our_value=None), CLAIMS)[0] is None


# --- shape ----------------------------------------------------------------

def test_unknown_or_missing_position_is_none():
    for raw in ({"position": "maybe"}, {"position": None}, {}, None, "nope"):
        assert fs.normalize_position(raw, CLAIMS) == (None, None)


def test_position_is_case_and_whitespace_tolerant():
    assert fs.normalize_position({"position": " On_Frontier "}, CLAIMS)[0] == "on_frontier"


def test_citations_are_filtered_and_capped():
    pos, dis = fs.normalize_position(
        _off(cited_claim_ids=["c1", "ghost", "c2"] + [f"x{i}" for i in range(20)]),
        CLAIMS)
    assert dis["cited_claim_ids"] == ["c1", "c2"]
    assert len(dis["cited_claim_ids"]) <= 8


# --- the allowlist is load-bearing ----------------------------------------

def test_position_survives_the_price_firewall_at_top_level():
    """Without the _ALLOWED_TOP_KEYS entry these do not get stripped — they get
    swept into `_extra`, where nothing reads them. The field would be silently
    inert rather than obviously missing."""
    clean, stripped = fs._reject_price_fields(
        {"position": "off_frontier", "disagreement": {"driver": "g0"}})
    assert clean["position"] == "off_frontier"
    assert clean["disagreement"] == {"driver": "g0"}
    assert "_extra" not in clean
    assert stripped == []


def test_the_canonical_seat_shape_carries_both_fields():
    out = fs._empty_seat_output("s1", "llm")
    assert out["position"] is None
    assert out["disagreement"] is None
    # and the shape still forbids a valuation number
    assert not fs._has_price_field(out)


def test_every_schema_field_the_seat_asks_for_can_reach_it():
    """A generic guard, because the specific one was written and then not
    applied to the next field added.

    `_reject_price_fields` does not reject an unknown key — it sweeps it into
    `_extra`, where nothing reads it. So a field the seat's schema asks for but
    the allowlist does not admit arrives as silence: the model answers, the seat
    reports nothing, and it is indistinguishable from a model with no view. That
    happened to `assertions` on the first real call after it shipped.
    """
    from app.engines.expectations import inversion_seat as iseat

    asked = set(iseat._SCHEMA.keys())
    admitted = fs._ALLOWED_TOP_KEYS
    missing = sorted(asked - admitted)
    assert not missing, (
        f"the seat asks for {missing} but _ALLOWED_TOP_KEYS does not admit "
        f"them — they will be swept into _extra and silently ignored")
