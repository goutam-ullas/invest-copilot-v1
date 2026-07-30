"""Model-default hygiene.

Two failures this guards against, both of which actually happened:
  * a retired model id staying wired as a live default — claude-sonnet-4-20250514
    is a hard 404 at the API and past end-of-life, yet it was still documented as
    the production Lead Analyst model;
  * the complex-analysis path silently sitting a generation behind while the
    frontier ids are available. Verified 2026-07-30 against the live API:
    claude-opus-5 and claude-sonnet-5 both resolve.

Haiku is deliberately NOT required to be 5-series: claude-haiku-4-5 IS the current
Haiku, there is no Haiku 5, so demanding one would be wrong.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core.config import settings
from app.integrations.llm_usage import RETIRED_MODEL_IDS

API = Path(__file__).resolve().parents[1]

# The settings that drive genuinely complex analysis. Cheap classification and
# extraction jobs legitimately run on Haiku and are not listed here.
COMPLEX_ANALYSIS_SETTINGS = (
    "LLM_MODEL", "ANALYST_MODEL", "ADVISOR_MODEL",
    "XE_SEAT_SONNET_MODEL", "XE_NARRATOR_MODEL",
    "THEME_CASCADE_MODEL", "IPO_ANALYST_MODEL", "LA_FINALIZE_REPAIR_MODEL",
)


def _model_default(name: str) -> str:
    """The default baked into the SOURCE, not the env-resolved value.

    Deliberately parsed from config.py rather than read off `settings`: the
    resolved value depends on whichever .env or Fly secret happens to be present,
    so asserting on it would make this suite pass or fail for reasons that have
    nothing to do with the code. (It also surfaced the reverse problem — the dev
    .env pins the retired claude-sonnet-4-20250514, which would 404 every local
    Claude call while prod is fine.)
    """
    src = (API / "app/core/config.py").read_text()
    m = re.search(rf'{name}:\s*str\s*=\s*os\.getenv\(\s*"{name}",\s*"([^"]+)"', src)
    if not m:  # multi-line form
        m = re.search(rf'"{name}",\s*"([^"]+)"', src)
    return m.group(1) if m else ""


@pytest.mark.parametrize("name", COMPLEX_ANALYSIS_SETTINGS)
def test_complex_analysis_runs_on_a_frontier_model(name):
    val = _model_default(name)
    assert val, f"{name} has no default"
    assert re.search(r"-(5|5\.\d+)$|-5-", val) or val.startswith("gpt-5"), (
        f"{name}={val!r} is not a frontier model; claude-opus-5 and "
        f"claude-sonnet-5 are available and were verified against the live API")


def test_lead_analyst_the_deepest_task_runs_on_opus():
    """The Lead Analyst is a 25-tool agentic loop — the most complex call in the
    stack. It should not be running a cheaper or older tier than the arms it is
    compared against. Source default, for the reason given in `_model_default`."""
    src = (API / "app/engines/lead_analyst.py").read_text()
    m = re.search(r'"LEAD_ANALYST_MODEL",\s*"([^"]+)"', src)
    assert m and m.group(1) == "claude-opus-5", m.group(1) if m else "not found"


@pytest.mark.parametrize("name", COMPLEX_ANALYSIS_SETTINGS)
def test_no_retired_model_is_a_live_default(name):
    assert _model_default(name) not in RETIRED_MODEL_IDS


def test_retired_ids_survive_only_in_pricing_tables():
    """A retired id must still PRICE correctly — historical usage rows reference it
    — but must not appear as a default anywhere in config or the analyst engines."""
    from app.integrations.llm_usage import _PRICE_PER_MTOK, _prices_for
    for dead in RETIRED_MODEL_IDS:
        assert dead in _PRICE_PER_MTOK, "historical rows must stay priceable"
        assert _prices_for(dead)["input"] > 0

    for rel in ("app/core/config.py", "app/engines/lead_analyst.py"):
        text = (API / rel).read_text()
        for dead in RETIRED_MODEL_IDS:
            assert dead not in text, f"{dead} is wired into {rel}"


def test_five_series_prices_through_the_family_fallback():
    """No exact price row is claimed for the 5-series because the real numbers are
    not confirmed. The family fallback must still return a positive price so cost
    reporting degrades to 'approximate' rather than to zero."""
    from app.integrations.llm_usage import _prices_for
    for m in ("claude-opus-5", "claude-sonnet-5"):
        px = _prices_for(m)
        assert px["input"] > 0 and px["output"] > 0, f"{m} priced at zero"


def test_haiku_stays_on_its_current_version():
    """There is no Haiku 5. Requiring one would break working extraction jobs."""
    assert "haiku-4-5" in settings.XE_SEAT_HAIKU_MODEL


def test_the_accruing_arms_are_not_silently_repointed():
    """Arms are keyed by (family, model, prompt_ver, pack_tier, elicitation_ver), so
    changing an arm's model FORKS it and orphans the evidence already gathered under
    the old id. Upgrading arms means registering NEW arms, never editing these."""
    from app.evals import arm_registry as ar
    for aid in ar.llm_arms():
        assert ar.arm(aid)["model"] == "claude-opus-4-8", (
            f"{aid} was repointed in place; register a new arm id instead so the "
            f"P2/P3 evidence gathered under claude-opus-4-8 stays interpretable")
