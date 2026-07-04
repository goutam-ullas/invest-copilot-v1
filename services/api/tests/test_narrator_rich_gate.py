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
