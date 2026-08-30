"""Adding `cohort` to the card must not move `card_id`.

Every cached narration is keyed by card_id. A field added for a caller's
convenience that changes the digest drops the entire narration cache silently --
measured earlier today when repairing `fetch_claims` took See-it-live from 7/8
serving to 0/8 with a green deploy and no error anywhere.
"""
from __future__ import annotations

from app.engines.expectations import expectations_card as EC


def test_cohort_is_excluded_from_the_digest():
    assert "cohort" in EC._DIGEST_EXCLUDE


def test_digest_ignores_cohort_but_not_cohort_key():
    base = {"symbol": "AVGO", "cohort_key": "Technology|sd9|gq3",
            "prior_point": {"implied_5y_cagr": 0.34}}
    with_cohort = {**base, "cohort": {"sector": "Technology", "size_decile": 9}}
    assert EC._digest(base) == EC._digest(with_cohort), (
        "adding the cohort dict moved card_id — every cached narration dies")

    moved = {**base, "cohort_key": "Technology|sd8|gq3"}
    assert EC._digest(base) != EC._digest(moved), (
        "a real change of reference class must still move card_id")
