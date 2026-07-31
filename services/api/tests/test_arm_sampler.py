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
    # DERIVED from the sampled arm set. Hardcoded as "2 arms", this silently went
    # stale the moment R7 registered a third and stayed red rather than being read
    # as the spend-estimate change it was.
    assert r["estimate"]["total_usd"] == pytest.approx(
        2 * 0.21 * len(ar.llm_arms()), abs=0.01)
    assert called["n"] == 0, "dry run must not sample"


def test_unauthorised_run_raises_before_doing_any_work(monkeypatch):
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    with pytest.raises(ar.SpendNotAuthorized):
        smp.sample_and_score(symbols=["AAPL"], n_samples=1)


def test_parse_failure_is_not_silently_treated_as_an_output(monkeypatch):
    monkeypatch.setattr("app.evals.variant_expectations._llm_chat",
                        lambda *a, **k: "sorry, I cannot help with that")
    out = smp.sample_arm("holistic:v2", symbol="AAPL", pack={}, bar="x", n_samples=2)
    assert out == [], "unparseable replies must not become rows"


def test_json_is_extracted_from_surrounding_prose(monkeypatch):
    monkeypatch.setattr(
        "app.evals.variant_expectations._llm_chat",
        lambda *a, **k: 'Here you go:\n{"ordinal_score": 1, "citations": ["e1"]}\nHope that helps.')
    out = smp.sample_arm("holistic:v2", symbol="AAPL", pack={}, bar="x")
    assert out and out[0]["ordinal_score"] == 1


def test_first_sample_is_deterministic_then_varies(monkeypatch):
    """Sample 0 at temperature 0 so the primary reading is reproducible; later
    samples must vary or self-consistency would measure nothing."""
    temps = []
    def fake(prompt, model=None, max_tokens=None, temperature=None):
        temps.append(temperature)
        return '{"ordinal_score": 1}'
    monkeypatch.setattr("app.evals.variant_expectations._llm_chat", fake)
    smp.sample_arm("holistic:v2", symbol="AAPL", pack={}, bar="x", n_samples=3)
    assert temps[0] == 0.0
    assert all(t > 0 for t in temps[1:]), "later samples must actually sample"


def test_evidence_digest_carries_ids_so_citations_are_checkable():
    pack = {"evidence": {
        "growth_margin_history": {"rev_cagr_5y": 0.1},
        "snippets": [{"evidence_id": "e42", "title": "T", "text": "body"}]}}
    d = smp._evidence_digest(pack)
    assert "[e42]" in d and "growth_margin_history" in d


def test_unknown_arm_is_refused_rather_than_guessed():
    """Still refused — but by RAISING, not by returning []. The empty list was the
    same value a run of wholly-unparseable replies produces, so a mis-keyed lookup
    table could (and did) masquerade as "the arm said nothing useful"."""
    with pytest.raises(KeyError):
        smp.sample_arm("nope:v1", symbol="AAPL", pack={}, bar="x")
    # controls have no prompt and must not be sampled
    with pytest.raises(KeyError):
        smp.sample_arm(ar.CONTROL_ARM, symbol="AAPL", pack={}, bar="x")


def test_prompts_ask_for_omission_rather_than_a_fabricated_prior():
    """The structured prompt must not invite a guessed probability triple — a
    fabricated prior reads as a judgement downstream."""
    flat = " ".join(smp._STRUCTURED_PROMPT.split())
    assert "omit the keys entirely rather than guessing" in flat
    assert "more useful than a fabricated prior" in flat


def test_prompts_show_the_bar_as_expectations_not_a_price():
    """Applies to the ANCHORED families only. The blind family has no bar block at
    all — withholding the anchor is the entire point of it — so requiring the
    disclaimer there would demand a caveat about something the prompt never shows.
    Asserted per-family rather than over _PROMPTS.values(), which silently began
    covering the blind prompt when R7 registered it and has failed since."""
    for fam in (ar.FAMILY_HOLISTIC, ar.FAMILY_STRUCTURED):
        assert "NOT a price" in smp._PROMPTS[fam], "showing a price would leak the answer"
    blind = smp._PROMPTS[ar.FAMILY_BLIND]
    assert "{bar}" not in blind and "NOT a price" not in blind, (
        "the blind prompt must not mention an anchor it does not show")


# ---------------------------------------------------------------------------
# P3 probes: symmetry and sensitivity need DIFFERENT INPUTS
# ---------------------------------------------------------------------------

def test_framings_differ_only_in_the_instruction():
    """If the pack varied too, a framing effect would be indistinguishable from an
    evidence effect."""
    assert smp._FRAMINGS["neutral"] == ""
    assert "upside" in smp._FRAMINGS["bull"]
    assert "downside" in smp._FRAMINGS["bear"]
    assert smp._FRAMINGS["bull"] != smp._FRAMINGS["bear"]


def test_framed_sampling_holds_temperature_at_zero(monkeypatch):
    """Symmetry must hold everything except the framing constant — a varying
    temperature would put sampling noise into the measured framing effect."""
    temps = []
    def fake(prompt, model=None, max_tokens=None, temperature=None):
        temps.append(temperature)
        return '{"g_base": 0.1}'
    monkeypatch.setattr("app.evals.variant_expectations._llm_chat", fake)
    for f in ("neutral", "bull", "bear"):
        smp.sample_framed("structured:v2", symbol="AAPL", pack={}, bar="x", framing=f)
    assert temps == [0.0, 0.0, 0.0]


def test_unknown_framing_is_refused():
    assert smp.sample_framed("structured:v2", symbol="A", pack={}, bar="x",
                             framing="wishful") is None


def test_perturbation_is_single_variable_signed_and_non_destructive():
    pack = {"evidence": {"growth_margin_history":
                         {"rev_cagr_5y": 0.12, "revenue_cagr": 0.11,
                          "ebitda_margin_avg": 0.30}}}
    out, sign, desc = smp.perturb_pack(pack, factor=0.5)

    assert sign == -1, "a lower historical growth anchor should pull the forward down"
    gm = out["evidence"]["growth_margin_history"]
    assert gm["rev_cagr_5y"] == pytest.approx(0.06)
    # only the growth fields move — a multi-variable perturbation would make the
    # expected direction ambiguous
    assert gm["ebitda_margin_avg"] == pytest.approx(0.30)
    # the original must not be mutated
    assert pack["evidence"]["growth_margin_history"]["rev_cagr_5y"] == pytest.approx(0.12)


def test_perturbed_pack_is_labelled_synthetic():
    """It is a probe, not an observation — it must never be persisted as a prediction
    or sealed into the ledger, so it carries a marker."""
    out, _, _ = smp.perturb_pack({"evidence": {"growth_margin_history": {"rev_cagr_5y": 0.1}}})
    assert "_synthetic_counterfactual" in out


def test_perturb_pack_survives_a_missing_block():
    out, sign, _ = smp.perturb_pack({"evidence": {}})
    assert sign == -1 and "_synthetic_counterfactual" in out


def test_the_placebo_leaves_every_growth_field_untouched():
    """The control has to be a real control: if it moved a growth field, "the growth
    estimate should not move" would be false by construction and the comparison
    against it would be meaningless."""
    pack = {"evidence": {
        "growth_margin_history": {"rev_cagr_5y": 0.12, "revenue_cagr": 0.11,
                                  "ebitda_margin_trend": 0.02},
        "fundamentals": {"piotroski_f": 8, "cash_conversion_cycle": -71.1}}}
    out, sign, _ = smp.perturb_pack(pack, kind="placebo")

    assert sign == 0, "a control has no expected direction"
    assert out["evidence"]["growth_margin_history"] == pack["evidence"]["growth_margin_history"]
    fu = out["evidence"]["fundamentals"]
    assert fu["piotroski_f"] == 1 and fu["cash_conversion_cycle"] == pytest.approx(71.1)
    assert pack["evidence"]["fundamentals"]["piotroski_f"] == 8  # original intact


def test_the_margin_perturbation_targets_a_different_driver_than_growth():
    pack = {"evidence": {"growth_margin_history":
                         {"rev_cagr_5y": 0.12, "ebitda_margin_trend": 0.02}}}
    out, sign, _ = smp.perturb_pack(pack, kind="margin")
    gm = out["evidence"]["growth_margin_history"]
    assert sign == -1
    assert gm["ebitda_margin_trend"] == pytest.approx(-0.02)
    assert gm["rev_cagr_5y"] == pytest.approx(0.12), "growth must not move"


def test_an_unknown_perturbation_kind_raises_rather_than_silently_no_op():
    with pytest.raises(ValueError):
        smp.perturb_pack({"evidence": {}}, kind="nonsense")


def test_probe_p3_prices_five_calls_per_name_per_arm():
    """Neutral + bull + bear + perturbed + PLACEBO. Undercounting a spend gate is
    worse than not having one, and the placebo is not optional: a sensitivity result
    without its control cannot be told apart from run-to-run jitter."""
    r = smp.probe_p3(symbols=["AAPL", "MSFT"], dry_run=True)
    assert r["calls_per_name"] == 5
    assert "placebo_control" in r["probes"]
    # 2 names x n_arms x 5 calls x $0.21 — arm count derived, not typed.
    assert r["estimate"]["total_usd"] == pytest.approx(
        2 * len(ar.llm_arms()) * 5 * 0.21, abs=0.01)
    assert set(r["probes"]) == {"framing_neutral", "framing_bull", "framing_bear",
                               "perturbed_rev_cagr", "placebo_control"}


def test_probe_p3_refuses_without_authorization(monkeypatch):
    monkeypatch.setattr(ar, "ARMS_LLM_SPEND_AUTHORIZED", False)
    with pytest.raises(ar.SpendNotAuthorized):
        smp.probe_p3(symbols=["AAPL"])


# ---------------------------------------------------------------------------
# parser hardening — drawn from a REAL reply that killed a run
# ---------------------------------------------------------------------------

_REAL_MULTI_OBJECT_REPLY = (
    '{"ordinal_score": -1, "ev_asymmetry": -0.3, "narrative": "first attempt"}\n'
    '{"ordinal_score": -1, "ev_asymmetry": -0.3, "narrative": "duplicate suppressed"}\n\n'
    'Let me correct to a single valid JSON object.\n\n'
    '{"ordinal_score": -1, "ev_asymmetry": -0.25, "narrative": "corrected", '
    '"claims": [{"statement": "s", "observable": "o", "due_by": "2026-Q4"}], '
    '"citations": ["e1"]}'
)


def test_multi_object_reply_parses_to_the_best_candidate():
    """The bug that killed the first run: a greedy {.*} span swallowed three objects
    plus the prose between them and produced invalid JSON. The model's answer was
    fine; the parser was not."""
    got = smp._parse_json(_REAL_MULTI_OBJECT_REPLY,
                          expect=smp._EXPECT_KEYS[smp.ar.FAMILY_HOLISTIC])
    assert got is not None, "must recover from a self-correcting reply"
    assert got["narrative"] == "corrected", "the richest/last candidate wins"
    assert got["citations"] == ["e1"]


def test_truncated_final_object_falls_back_to_a_complete_earlier_one():
    """A reply cut off at max_tokens leaves the last object unparseable, so position
    alone is not a safe rule — completeness has to win."""
    txt = ('{"ordinal_score": 1, "ev_asymmetry": 0.2, "narrative": "complete"}\n'
           '{"ordinal_score": 1, "narrative": "truncated mid-str')
    got = smp._parse_json(txt, expect=smp._EXPECT_KEYS[smp.ar.FAMILY_HOLISTIC])
    assert got is not None and got["narrative"] == "complete"


def test_braces_inside_a_narrative_do_not_unbalance_the_scan():
    txt = '{"narrative": "he said {this} and {that}", "ordinal_score": 0}'
    got = smp._parse_json(txt, expect=smp._EXPECT_KEYS[smp.ar.FAMILY_HOLISTIC])
    assert got is not None and got["ordinal_score"] == 0


def test_escaped_quotes_inside_strings_are_handled():
    txt = r'{"narrative": "AA\"s bar", "ordinal_score": -1}'
    got = smp._parse_json(txt, expect=smp._EXPECT_KEYS[smp.ar.FAMILY_HOLISTIC])
    assert got is not None and got["ordinal_score"] == -1


def test_still_returns_none_when_there_is_no_json_at_all():
    assert smp._parse_json("I cannot help with that.") is None
    assert smp._parse_json("") is None
    assert smp._parse_json(None) is None


def test_token_ceilings_were_raised_after_the_truncation():
    """A cut-off final object is a budget failure recorded as a parse failure."""
    assert smp._MAX_TOKENS[smp.ar.FAMILY_HOLISTIC] >= 1200
    assert smp._MAX_TOKENS[smp.ar.FAMILY_STRUCTURED] >= 1400


# ---------------------------------------------------------------------------
# the v2 repoint — and the silent-empty guard it exposed
# ---------------------------------------------------------------------------

def test_an_unregistered_arm_RAISES_instead_of_returning_empty():
    """The bug the family-keying exposed. Both entry points guarded with
    `arm_id not in _PROMPTS` while that table was keyed by arm id; once it moved
    to family keys the guard was always true, so every call returned []/None
    without sending a request. A whole run would have read as "the arm produced
    no parseable output" when nothing was ever asked. An unregistered arm is a
    programming error and must not share a return value with a data outcome."""
    with pytest.raises(KeyError):
        smp.sample_arm("no_such_arm:v9", symbol="AAPL", pack={}, bar="x")
    with pytest.raises(KeyError):
        smp.sample_framed("no_such_arm:v9", symbol="AAPL", pack={}, bar="x",
                          framing="neutral")


def test_a_control_arm_is_unpromptable_and_says_so():
    """Controls have no prompt by design. Asking one for a sample is a caller bug."""
    with pytest.raises(KeyError):
        smp.sample_arm(ar.CONTROL_ARM, symbol="AAPL", pack={}, bar="x")


def test_every_sampled_arm_resolves_a_prompt_a_ceiling_and_expect_keys():
    """Registering an arm whose family has no prompt row would fail only at spend
    time, mid-run, after money had already been committed on earlier names."""
    for aid in ar.llm_arms():
        fam = smp._family(aid)
        assert fam in smp._PROMPTS, f"{aid}: no prompt for family {fam}"
        assert smp._MAX_TOKENS.get(fam), f"{aid}: no token ceiling"
        assert smp._EXPECT_KEYS.get(fam), f"{aid}: no expect keys"


def test_the_tables_are_keyed_by_FAMILY_not_by_arm_id():
    """Arm-id keys are what made the repoint hazardous: a new id either KeyErrors
    or falls through to a default that scores the wrong field."""
    for table in (smp._PROMPTS, smp._MAX_TOKENS, smp._EXPECT_KEYS):
        assert set(table) <= {ar.FAMILY_HOLISTIC, ar.FAMILY_STRUCTURED, ar.FAMILY_BLIND}
        assert not any(":" in str(k) for k in table), "arm-id key leaked back in"
