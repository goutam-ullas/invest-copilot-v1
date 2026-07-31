"""Model-default hygiene.

Three failures this guards against, all of which actually happened:
  * a retired model id staying wired as a live default — claude-sonnet-4-20250514
    is a hard 404 at the API and past end-of-life, yet it was still documented as
    the production Lead Analyst model;
  * the complex-analysis path silently sitting a generation behind while the
    frontier ids are available. Verified 2026-07-30 against the live API:
    claude-opus-5 and claude-sonnet-5 both resolve;
  * **the config default not being the effective default.** `resolve_llm` reads
    `os.getenv(legacy_env)`, not `settings.X`, and falls through to
    `registry.DEFAULT_MODELS` — so upgrading config.py alone left advisor_chat,
    theme_cascade, lead_analyst_repair and the LA re-analysis queue on the
    previous generation while every source-text assertion below still passed.

Hence two layers of test here, and both are needed:
  * SOURCE assertions (`_model_default`) — env-independent, so they cannot pass or
    fail because of whichever .env happens to be present;
  * RESOLUTION assertions (`_resolved`) — what the process actually gets with the
    env cleared, which is the Fly condition. A source-text lint alone is what let
    the third failure through.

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


# ---------------------------------------------------------------------------
# What the PROCESS actually resolves — the layer the source assertions miss
# ---------------------------------------------------------------------------

# Every env var that could mask a registry default. Cleared before resolving so
# these tests describe the Fly condition (none of them set) rather than whatever
# the developer's .env happens to pin.
_MASKING_ENV = (
    "LLM_PROVIDER_DEFAULT", "ADVISOR_MODEL", "ANALYST_MODEL", "LLM_MODEL",
    "LEAD_ANALYST_MODEL", "LEAD_ANALYST_MODEL_OPUS", "LEAD_ANALYST_MODEL_SONNET",
    "THEME_CASCADE_MODEL", "XE_NARRATOR_MODEL", "IPO_ANALYST_MODEL",
    "LA_FINALIZE_REPAIR_MODEL", "XE_SEAT_SONNET_MODEL",
)

# Use cases that run genuinely complex analysis. `lead_analyst_coherence` and the
# news/screenshot classifiers are deliberately absent — they are `fast`-tier work
# that legitimately runs on Haiku.
COMPLEX_USE_CASES = (
    "advisor_chat", "advisor_agentic", "lead_analyst", "lead_analyst_repair",
    "theme_cascade", "ipo_analyst", "generic_json",
)


@pytest.fixture
def clean_env(monkeypatch):
    for var in _MASKING_ENV:
        monkeypatch.delenv(var, raising=False)
    for var in list(__import__("os").environ):
        if var.startswith(("LLM_MODEL_", "LLM_TIER_", "LLM_PROVIDER_")):
            monkeypatch.delenv(var, raising=False)
    return None


@pytest.mark.parametrize("use_case", COMPLEX_USE_CASES)
def test_the_resolved_model_is_frontier_not_just_the_source_default(use_case, clean_env):
    """The test that would have caught the miss. `resolve_llm` never reads
    `settings` for these — it reads os.getenv(legacy_env) and otherwise falls
    through to DEFAULT_MODELS — so config.py can say claude-sonnet-5 while the
    process hands back claude-sonnet-4-6."""
    from app.llm.registry import resolve_llm
    model = resolve_llm(use_case).model
    assert re.search(r"-(5|5\.\d+)$|-5-", model) or model.startswith("gpt-5"), (
        f"{use_case} resolves to {model!r}; config.py is not the effective "
        f"default for this path — check registry.DEFAULT_MODELS")


def test_the_lead_analyst_resolves_to_opus_through_every_path(clean_env):
    """Three separate entry points run the SAME agentic loop and each resolves its
    model differently. All three must land on the same tier, or an operator-
    approved re-analysis silently runs a generation behind the scheduled one."""
    from app.llm.registry import resolve_llm, DEFAULT_MODELS
    import importlib
    import app.engines.lead_analyst as la
    import app.engines.reanalysis_queue as rq
    importlib.reload(la)
    importlib.reload(rq)

    assert la.LEAD_ANALYST_MODEL == "claude-opus-5", "the agentic loop's own constant"
    assert resolve_llm("lead_analyst").model == "claude-opus-5", "the registry path"
    assert rq._resolve_model("opus")[1] == "claude-opus-5", "the operator-label path"
    assert DEFAULT_MODELS["anthropic"]["deep"] == "claude-opus-5"


def test_no_shadow_default_re_declares_a_model_outside_config(clean_env):
    """These modules used to re-`os.getenv` with their own hardcoded fallback,
    which shadows config.py silently: the config default gets upgraded, the call
    site does not, and nothing reports the divergence."""
    import importlib
    import app.engines.theme_cascade as tc
    import app.engines.expectations.narrator as nar
    importlib.reload(tc)
    importlib.reload(nar)
    assert tc.THEME_CASCADE_MODEL == settings.THEME_CASCADE_MODEL
    assert nar._model() == settings.XE_NARRATOR_MODEL


def test_haiku_tiers_are_not_dragged_along(clean_env):
    """There is no Haiku 5. The fast/bulk tiers must stay put — a blanket
    's/4-5/5/' over this table would break working extraction jobs."""
    from app.llm.registry import DEFAULT_MODELS
    for tier in ("fast", "bulk"):
        assert "haiku-4-5" in DEFAULT_MODELS["anthropic"][tier]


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
    the old id. Upgrading arms means registering NEW arms, never editing existing ones.

    This used to assert every sampled arm was literally claude-opus-4-8, which stated
    the invariant as a constant: it forbade the repoint outright rather than requiring
    it be done correctly, and would have had to be deleted — losing the guard — the
    first time an upgrade was legitimate. The property that actually matters is that
    a model change SHOWS UP as a new id with the lineage recorded at both ends.
    """
    from app.evals import arm_registry as ar

    for aid in ar.llm_arms(include_retired=True):
        a = ar.arm(aid)
        prior = a.get("supersedes")
        if not prior:
            continue
        assert prior in ar.ARMS, f"{aid} supersedes {prior}, which is not registered"
        assert ar.ARMS[prior].get("superseded_by") == aid, "one-way lineage"
        # the superseded arm must be retired, or BOTH would sample and the
        # comparison would silently become a model bake-off nobody registered
        assert ar.ARMS[prior]["role"] == "retired"
        assert prior not in ar.llm_arms()
        # and it must still describe the model its evidence was gathered under
        assert ar.ARMS[prior]["model"] != a["model"]


def test_a_repoint_moves_the_registration_sha_and_the_registration_id():
    """Otherwise a sealed commitment citing one registration could correspond to
    two different model generations, which is the same hole that hashing the prose
    alone left open."""
    from app.evals import arm_registry as ar
    assert ar.PRE_REGISTRATION["registration_id"] != \
        ar.PRE_REGISTRATION.get("supersedes_registration")
    assert ar.PRE_REGISTRATION["supersedes_registration"] == "arms:v1"
    assert len(ar.registration_sha()) == 64


def test_the_sampled_arms_run_the_frontier_model():
    """The point of the repoint. If the arms sat a generation behind the product
    path, the ledger would be arbitrating a model nothing else runs."""
    from app.evals import arm_registry as ar
    for aid in ar.llm_arms():
        model = ar.arm(aid)["model"]
        assert re.search(r"-(5|5\.\d+)$|-5-", model), f"{aid} on {model}"
