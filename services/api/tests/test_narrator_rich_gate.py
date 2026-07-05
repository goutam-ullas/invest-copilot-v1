"""XE_NARRATOR_RICH: the rich sections are gated + validator-covered."""
from app.engines.expectations import narrator as N


def test_prose_fields_gated_by_rich(monkeypatch):
    monkeypatch.setenv("XE_NARRATOR_RICH", "0")
    assert N._prose_fields() == ("thesis", "variant_perception", "pre_mortem")
    monkeypatch.setenv("XE_NARRATOR_RICH", "1")
    got = set(N._prose_fields())
    # every rich field must be in the validated set → the number-validator gates them
    for f in ("whats_priced_in", "bull_case", "bear_case", "key_risks"):
        assert f in got, f
    assert got == {"thesis", "variant_perception", "pre_mortem",
                   "whats_priced_in", "bull_case", "bear_case", "key_risks"}


def test_disabled_output_is_legacy_shape(monkeypatch):
    # rich OFF → narrate() carries no rich keys (byte-compatible with legacy)
    monkeypatch.setenv("XE_NARRATOR_RICH", "0")
    out = N.narrate({"symbol": "X"}, run_llm=False)
    for f in ("whats_priced_in", "bull_case", "bear_case", "key_risks"):
        assert f not in out


def test_negative_percent_matches_and_safety_preserved():
    from app.engines.expectations import narrator as N
    allowed = {"dollars": set(), "percents": {-3.6, 11.8, 8.2, 0.0}, "ints": set()}
    # the negative rerating sentence now SURVIVES (was always dropped before)
    kept, dropped = N.validate_prose(
        "The decomposition shows carry 0.0%, fundamental 11.8%, and rerating -3.6% for a total of 8.2%.",
        allowed)
    assert kept and not dropped, (kept, dropped)
    # a FABRICATED negative is STILL dropped — safety unchanged
    kept2, dropped2 = N.validate_prose("Rerating is a -9.9% drag.", allowed)
    assert kept2 is None and dropped2


def test_driver_labels_carry_no_digits():
    from app.engines.expectations import narrator as N
    for code in ("g25", "growth_2_5", "g1", "growth_y1"):
        assert not any(ch.isdigit() for ch in N._driver_label(code)), N._driver_label(code)
