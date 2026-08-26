"""The published methodology page must not outlive the engine it describes.

`/methodology` asserts specifics as fact — a seven-stage pipeline, six named
scorecard dimensions — and reads none of them from anywhere. They are true
today because somebody typed them correctly once. The page that just had to be
corrected for claiming "one model (currently Claude Opus)" ran the same risk
and lost.

This is a backend test on purpose. The person who adds a scorecard dimension or
a pipeline stage is editing Python, and this is where they will see that a
public page now says something false.

What it deliberately does NOT pin: the stage NAMES. The engine has a "Stage
3.5" and a stage marked "(inside Stage 3)"; the page renumbers those into a
clean 1-7 for a reader. That paraphrase is legitimate, and a test demanding
literal equality would fail on correct content — which is worse than no test,
because the next person deletes it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parents[3]
PAGE = REPO / "apps/web/src/components/track-record/LeadAnalystProcess.tsx"
TOOLS = REPO / "services/api/app/engines/analyst_tools.py"
AGENT = REPO / "services/api/app/engines/lead_analyst.py"

_WORD_NUMBERS = {
    "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def _strip_comments(src: str) -> str:
    """Only what a reader sees.

    The first version of this scanned the raw file, and the file contains a
    comment explaining that the copy used to name a model — so the test
    flagged its own documentation. A guard that fires on a correct file is
    worse than none, because the next person deletes it.
    """
    src = re.sub(r"\{/\*[\s\S]*?\*/\}", "", src)   # JSX comments
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)         # block comments
    src = re.sub(r"^\s*//.*$", "", src, flags=re.M)   # line comments
    return src


@pytest.fixture(scope="module")
def page() -> str:
    if not PAGE.exists():
        pytest.skip(f"web page not present in this tree: {PAGE}")
    return _strip_comments(PAGE.read_text())


def _engine_dimensions() -> list[str]:
    """The scorecard dimensions the handler actually scores."""
    src = TOOLS.read_text()
    match = re.search(
        r"_handle_submit_valuation_scorecard[\s\S]{0,4000}?"
        r'dimensions\s*=\s*\[([^\]]+)\]',
        src,
    )
    assert match, "scorecard dimensions list not found in analyst_tools.py"
    return re.findall(r'"([a-z_]+)"', match.group(1))


def _engine_stage_count() -> int:
    """How many stages the agent's mandatory sequence claims to have."""
    src = AGENT.read_text()
    match = re.search(r"MANDATORY Tool Sequence — ([A-Za-z]+)-stage pipeline", src)
    assert match, "stage-count phrase not found in lead_analyst.py"
    word = match.group(1).lower()
    assert word in _WORD_NUMBERS, f"unrecognised stage count: {word!r}"
    return _WORD_NUMBERS[word]


# --- The dimensions -----------------------------------------------------------

def test_the_page_names_every_scorecard_dimension(page):
    for dim in _engine_dimensions():
        assert dim in page.lower(), (
            f"the scorecard scores {dim!r} and the methodology page never mentions it — "
            "the published description of the scorecard is now incomplete"
        )


def test_the_page_names_no_dimension_the_engine_dropped(page):
    """The failure that matters more: the page still advertising something the
    engine stopped doing."""
    engine = set(_engine_dimensions())
    retired = {"growth", "sentiment", "technicals", "liquidity", "governance"} - engine
    listed = re.search(r"six-dimension scorecard — ([^\"]+?)—", page)
    if listed:
        named = {w.strip() for w in listed.group(1).replace("and", ",").split(",") if w.strip()}
        assert not (named & retired), f"page lists dimensions the engine no longer scores: {named & retired}"


def test_the_page_states_the_right_number_of_dimensions(page):
    n = len(_engine_dimensions())
    word = {6: "six", 5: "five", 7: "seven"}.get(n, str(n))
    assert f"{word}-dimension" in page.lower(), (
        f"the engine scores {n} dimensions; the page does not say {word!r}"
    )


# --- The pipeline -------------------------------------------------------------

def test_the_page_states_the_right_number_of_stages(page):
    n = _engine_stage_count()
    word = {7: "seven", 6: "six", 8: "eight"}.get(n, str(n))
    assert f"{word}-stage" in page.lower(), (
        f"the agent's mandatory sequence is {word}-stage; the page says otherwise"
    )


def test_the_page_lists_as_many_stages_as_it_claims(page):
    """Internal consistency: prose and table must agree with each other even
    before either is checked against the engine."""
    rows = re.findall(r'\["(\d+)",\s*"', page)
    claimed = _engine_stage_count()
    assert len(rows) == claimed, (
        f"the page describes a {claimed}-stage pipeline and renders {len(rows)} rows"
    )
    assert rows == [str(i) for i in range(1, claimed + 1)], f"stage rows are misnumbered: {rows}"


# --- The claim that already went stale once -----------------------------------

def test_the_page_does_not_name_a_specific_model(page):
    """It said "one model (currently Claude Opus)" until 2026-08-26, by which
    time several models were doing different parts of the job. A page naming
    them is a promise to track a config value it cannot see."""
    for banned in ("claude opus", "claude sonnet", "claude haiku", "opus 5", "gpt-"):
        assert banned not in page.lower(), (
            f"the methodology page names a specific model ({banned!r}) — it will go stale"
        )


def test_the_page_still_says_the_valuation_is_deterministic(page):
    """The correction worth keeping: the DCF, multiples and forensic checks are
    ordinary code, not a language model. It is both true and the stronger
    claim, and it is the sentence most likely to be lost in a rewrite."""
    assert "not a language model" in page.lower()
