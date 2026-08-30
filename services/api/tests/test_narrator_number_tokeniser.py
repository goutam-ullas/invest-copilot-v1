"""The digit guard must tokenise prose and the allowed set the SAME way.

`_NUM` was `\\d[\\d,.]*`, which is greedy over trailing punctuation: "revenue of
221, margin 45.2," yields ["221,", "45.2,"]. A token carrying a comma can never
match a clean one, so a figure that IS cited gets rejected for the crime of
standing before a comma. It half-worked only because the allowed set is built
with the same regex over JSON -- which also has trailing commas -- so the two
sides coincided by luck.
"""
from __future__ import annotations

from app.engines.expectations.expectations_narrator import _NUM


def test_tokens_never_carry_trailing_punctuation():
    got = _NUM.findall("revenue of 221, margin 45.2, and 3 things.")
    assert got == ["221", "45.2", "3"], got


def test_thousands_separators_and_decimals_survive():
    assert _NUM.findall("$1,234.56bn") == ["1,234.56"]
    assert _NUM.findall("p95") == ["95"]


def test_prose_and_allowed_set_agree_on_the_same_number():
    """The property that actually matters: a figure written before a comma in
    prose must produce the same token as the same figure inside pack JSON."""
    from_prose = _NUM.findall("compounding at 34.7, which is high")
    from_json = _NUM.findall('{"implied_5y_cagr": 34.7, "n": 52}')
    assert "34.7" in from_prose
    assert "34.7" in from_json, from_json
    assert set(from_prose) & set(from_json) == {"34.7"}
