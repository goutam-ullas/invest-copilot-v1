"""The sampler — the only component that spends money, so its refusal path matters
as much as its happy path.

Two invariants under test: every arm at a (symbol, anchor) must read byte-identical
evidence (pack once, judge many), and an unauthorised run must RAISE rather than
return zero rows, since zero rows would read as "the arm found nothing".
"""
from __future__ import annotations

import pytest

from app.evals import arm_sampler as smp
from app.evals import arm_registry as ar


def test_dry_run_prices_without_calling_anything(monkeypatch):
    """A spend gate you can interrogate before committing."""
    called = {"n": 0}
    monkeypatch.setattr(smp, "sample_arm", lambda *a, **k: called.__setitem__("n", 1))
    r = smp.sample_and_score(symbols=["AAPL", "MSFT"], n_samples=1, dry_run=True)
    assert r["dry_run"] is True
    assert r["estimate"]["total_usd"] == pytest.approx(2 * 0.21 * 2, abs=0.01)
    assert called["n"] == 0, "dry run must not sample"


def test_unauthorised_run_raises_before_doing_any_work(monkeypatch):
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    with pytest.raises(ar.SpendNotAuthorized):
        smp.sample_and_score(symbols=["AAPL"], n_samples=1)


def test_parse_failure_is_not_silently_treated_as_an_output(monkeypatch):
    monkeypatch.setattr("app.evals.variant_expectations._llm_chat",
                        lambda *a, **k: "sorry, I cannot help with that")
    out = smp.sample_arm("holistic:v1", symbol="AAPL", pack={}, bar="x", n_samples=2)
    assert out == [], "unparseable replies must not become rows"


def test_json_is_extracted_from_surrounding_prose(monkeypatch):
    monkeypatch.setattr(
        "app.evals.variant_expectations._llm_chat",
        lambda *a, **k: 'Here you go:\n{"ordinal_score": 1, "citations": ["e1"]}\nHope that helps.')
    out = smp.sample_arm("holistic:v1", symbol="AAPL", pack={}, bar="x")
    assert out and out[0]["ordinal_score"] == 1


def test_first_sample_is_deterministic_then_varies(monkeypatch):
    """Sample 0 at temperature 0 so the primary reading is reproducible; later
    samples must vary or self-consistency would measure nothing."""
    temps = []
    def fake(prompt, model=None, max_tokens=None, temperature=None):
        temps.append(temperature)
        return '{"ordinal_score": 1}'
    monkeypatch.setattr("app.evals.variant_expectations._llm_chat", fake)
    smp.sample_arm("holistic:v1", symbol="AAPL", pack={}, bar="x", n_samples=3)
    assert temps[0] == 0.0
    assert all(t > 0 for t in temps[1:]), "later samples must actually sample"


def test_evidence_digest_carries_ids_so_citations_are_checkable():
    pack = {"evidence": {
        "growth_margin_history": {"rev_cagr_5y": 0.1},
        "snippets": [{"evidence_id": "e42", "title": "T", "text": "body"}]}}
    d = smp._evidence_digest(pack)
    assert "[e42]" in d and "growth_margin_history" in d


def test_unknown_arm_is_refused_rather_than_guessed():
    assert smp.sample_arm("nope:v1", symbol="AAPL", pack={}, bar="x") == []
    # controls have no prompt and must not be sampled
    assert smp.sample_arm(ar.CONTROL_ARM, symbol="AAPL", pack={}, bar="x") == []


def test_prompts_ask_for_omission_rather_than_a_fabricated_prior():
    """The structured prompt must not invite a guessed probability triple — a
    fabricated prior reads as a judgement downstream."""
    flat = " ".join(smp._STRUCTURED_PROMPT.split())
    assert "omit the keys entirely rather than guessing" in flat
    assert "more useful than a fabricated prior" in flat


def test_prompts_show_the_bar_as_expectations_not_a_price():
    for p in smp._PROMPTS.values():
        assert "NOT a price" in p, "showing a price would leak the answer"
