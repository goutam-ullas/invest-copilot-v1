from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine
from ..migrations import has_table

Provider = str
Tier = str

PROVIDERS: set[str] = {"anthropic", "openai"}
TIERS: set[str] = {"deep", "balanced", "fast", "bulk"}

# This table — NOT `settings` — is the effective default for every use case whose
# `legacy_env` is unset in the environment, which on Fly is most of them
# (`resolve_llm` reads os.getenv(legacy_env), not settings.X, so a config.py
# default never reaches these paths). Upgrading the config defaults without
# upgrading this table left advisor_chat, theme_cascade, the LA repair model and
# the LA re-analysis queue on the previous generation while the source read as
# upgraded. Change both together.
#
# Haiku deliberately stays at 4.5: it IS the current Haiku, there is no Haiku 5.
DEFAULT_MODELS: dict[str, dict[str, str]] = {
    "anthropic": {
        "deep": "claude-opus-5",
        "balanced": "claude-sonnet-5",
        "fast": "claude-haiku-4-5",
        "bulk": "claude-haiku-4-5",
    },
    "openai": {
        "deep": "gpt-5.5",
        "balanced": "gpt-5.4",
        "fast": "gpt-5.4-mini",
        "bulk": "gpt-5.4-mini",
    },
}


@dataclass(frozen=True)
class LLMUseCase:
    key: str
    label: str
    tier: Tier
    legacy_env: str | None = None
    default_provider: Provider = "anthropic"
    allow_fallback: bool = False
    notes: str = ""


@dataclass(frozen=True)
class ResolvedLLM:
    use_case: str
    label: str
    provider: Provider
    tier: Tier
    model: str
    source: str
    key_available: bool
    fallback_provider: Provider | None = None
    fallback_model: str | None = None
    fallback_key_available: bool = False
    model_override: str | None = None
    fallback_model_override: str | None = None
    options: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["options"] = dict(self.options or {})
        return out


USE_CASES: dict[str, LLMUseCase] = {
    "lead_analyst": LLMUseCase("lead_analyst", "Lead Analyst", "deep", "LEAD_ANALYST_MODEL"),
    "legacy_analyst": LLMUseCase("legacy_analyst", "Legacy Analyst", "deep", "ANALYST_MODEL"),
    "advisor_chat": LLMUseCase("advisor_chat", "Advisor Chat", "balanced", "ADVISOR_MODEL", allow_fallback=True),
    "advisor_agentic": LLMUseCase("advisor_agentic", "Advisor Agentic Chat", "balanced", "ADVISOR_MODEL", allow_fallback=True),
    "portfolio_review": LLMUseCase("portfolio_review", "Portfolio Review Agent", "balanced", "PORTFOLIO_REVIEW_MODEL"),
    "market_read": LLMUseCase("market_read", "Top-Down Market Read", "balanced", "TOP_DOWN_MODEL"),
    "deploy_verification": LLMUseCase("deploy_verification", "Deploy Verification", "balanced", "DEPLOY_VERIFY_MODEL"),
    "ipo_analyst": LLMUseCase("ipo_analyst", "IPO Analyst", "balanced", "IPO_ANALYST_MODEL"),
    "ipo_s1_extraction": LLMUseCase("ipo_s1_extraction", "IPO S-1 Extraction", "balanced", "IPO_S1_EXTRACTION_MODEL"),
    "narrative_composer": LLMUseCase("narrative_composer", "Narrative Composer", "deep", "NARRATIVE_MODEL"),
    "assumptions_researcher": LLMUseCase("assumptions_researcher", "Assumptions Researcher", "balanced", "ASSUMPTIONS_RESEARCHER_MODEL"),
    "llm_judge": LLMUseCase("llm_judge", "LLM Judge", "balanced", "JUDGE_MODEL"),
    "research_planner": LLMUseCase("research_planner", "Research Planner", "fast", "RESEARCH_PLANNER_MODEL"),
    "etf_verdict": LLMUseCase("etf_verdict", "ETF Verdict", "fast", "ETF_VERDICT_MODEL"),
    "screenshot_extract": LLMUseCase("screenshot_extract", "Screenshot Extraction", "fast", "SCREENSHOT_EXTRACT_MODEL"),
    "filing_sentiment": LLMUseCase("filing_sentiment", "Filing Sentiment", "balanced", "FILING_SENTIMENT_MODEL", allow_fallback=True),
    "risk_factors": LLMUseCase("risk_factors", "Risk Factor Extraction", "fast", "RISK_FACTORS_MODEL"),
    "risk_validity": LLMUseCase("risk_validity", "Risk Validity", "fast", "RISK_VALIDITY_MODEL"),
    "transcript_extraction": LLMUseCase("transcript_extraction", "Transcript Extraction", "fast", "TRANSCRIPTS_MODEL"),
    "informational_segments": LLMUseCase("informational_segments", "Informational Segment Extraction", "fast", "INFORMATIONAL_SEGMENTS_MODEL"),
    "segment_earnings": LLMUseCase("segment_earnings", "Segment Earnings Extraction", "fast", "SEGMENT_EARNINGS_MODEL"),
    "opportunities": LLMUseCase("opportunities", "Opportunity Extraction", "fast", "OPPORTUNITIES_MODEL"),
    "news_classifier": LLMUseCase("news_classifier", "News Classifier", "fast", "NEWS_CLASSIFIER_HAIKU_MODEL"),
    "geopolitics": LLMUseCase("geopolitics", "Geopolitics Extraction", "fast", "GEOPOLITICS_MODEL"),
    "policy_extraction": LLMUseCase("policy_extraction", "Policy Extraction", "fast", "POLICY_HAIKU_MODEL"),
    "sector_strategy": LLMUseCase("sector_strategy", "Sector Strategy", "fast", "SECTOR_STRATEGY_HAIKU_MODEL"),
    "industry_outlook": LLMUseCase("industry_outlook", "Industry Outlook", "fast", "INDUSTRY_OUTLOOK_HAIKU_MODEL"),
    "shared_macro_brief": LLMUseCase("shared_macro_brief", "Shared Macro Brief", "balanced", "SHARED_MACRO_BRIEF_MODEL"),
    "shared_industry_brief": LLMUseCase("shared_industry_brief", "Shared Industry Brief", "balanced", "SHARED_INDUSTRY_BRIEF_MODEL"),
    "theme_cascade": LLMUseCase("theme_cascade", "Theme Cascade", "balanced", "THEME_CASCADE_MODEL"),
    "brief_synthesis": LLMUseCase("brief_synthesis", "Brief Synthesis", "balanced", "BRIEF_SYNTHESIS_MODEL"),
    "supply_chain": LLMUseCase("supply_chain", "Supply Chain Extraction", "fast", "SUPPLY_CHAIN_MODEL"),
    "supply_chain_verify": LLMUseCase("supply_chain_verify", "Supply Chain Verification", "balanced", "SUPPLY_CHAIN_VERIFY_MODEL"),
    "macro_view": LLMUseCase("macro_view", "Macro View", "balanced", "MACRO_VIEW_MODEL"),
    "portfolio_strategy": LLMUseCase("portfolio_strategy", "Portfolio Strategy", "balanced", "STRATEGY_SYNTH_MODEL"),
    "goal_alignment": LLMUseCase("goal_alignment", "Goal Alignment", "fast", "GOAL_ALIGNMENT_MODEL", allow_fallback=True),
    "forward_pe_backtest": LLMUseCase("forward_pe_backtest", "Forward PE Backtest", "fast", "FORWARD_PE_BACKTEST_MODEL"),
    "proxy_governance": LLMUseCase("proxy_governance", "Proxy Governance", "fast", "PROXY_GOVERNANCE_MODEL"),
    "pdufa_extract": LLMUseCase("pdufa_extract", "PDUFA Extraction", "fast", "PDUFA_EXTRACT_MODEL"),
    "haiku_triage": LLMUseCase("haiku_triage", "Fast Triage", "fast", "HAIKU_TRIAGE_MODEL"),
    "lead_analyst_repair": LLMUseCase("lead_analyst_repair", "Lead Analyst Repair", "balanced", "LA_FINALIZE_REPAIR_MODEL"),
    "lead_analyst_coherence": LLMUseCase("lead_analyst_coherence", "Lead Analyst Coherence", "fast", "LA_COHERENCE_VERIFIER_MODEL"),
    "driver_kpi_extraction": LLMUseCase(
        "driver_kpi_extraction",
        "Driver KPI Extraction",
        "fast",
        "DRIVER_KPI_EXTRACT_MODEL",
        allow_fallback=False,
        notes="Issuer KPI extraction must fail fast to the operator gate when the selected provider is unfunded; do not churn through another provider during read repair.",
    ),
    "debate_bear": LLMUseCase("debate_bear", "Debate Bear", "fast", "DEBATE_BEAR_MODEL"),
    "debate_bull": LLMUseCase("debate_bull", "Debate Bull", "fast", "DEBATE_BULL_MODEL"),
    "generic_json": LLMUseCase("generic_json", "Generic Structured JSON", "balanced", "ADVISOR_MODEL", allow_fallback=True),
    "embeddings": LLMUseCase("embeddings", "Embeddings", "fast", "EMBED_MODEL", default_provider="openai"),
}


def _env_key(use_case: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", use_case.upper()).strip("_")


def _normalize_provider(v: Any, default: Provider = "anthropic") -> Provider:
    p = str(v or "").strip().lower()
    return p if p in PROVIDERS else default


def _normalize_tier(v: Any, default: Tier = "balanced") -> Tier:
    t = str(v or "").strip().lower()
    return t if t in TIERS else default


def infer_provider_from_model(model: str | None, default: Provider = "anthropic") -> Provider:
    m = str(model or "").strip().lower()
    if m.startswith("claude-"):
        return "anthropic"
    if m.startswith(("gpt-", "o", "text-embedding")):
        return "openai"
    return default


def _provider_key_available(provider: str) -> bool:
    if provider == "anthropic":
        return bool((settings.ANTHROPIC_API_KEY or "").strip())
    if provider == "openai":
        return bool((settings.OPENAI_API_KEY or "").strip())
    return False


def _model_for(provider: Provider, tier: Tier) -> str:
    return DEFAULT_MODELS[_normalize_provider(provider)][_normalize_tier(tier)]


def _parse_options(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _db_row(use_case: str) -> dict[str, Any] | None:
    try:
        if not has_table("llm_provider_config"):
            return None
        with get_engine().connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT use_case, provider, tier, model_override,
                           fallback_provider, fallback_model_override,
                           options_json, updated_at
                    FROM llm_provider_config
                    WHERE use_case = :use_case
                    """
                ),
                {"use_case": use_case},
            ).mappings().first()
        return dict(row) if row else None
    except Exception:
        return None


def get_llm_config(use_case: str) -> dict[str, Any] | None:
    return _db_row(use_case)


def resolve_llm(
    use_case: str,
    *,
    legacy_model: str | None = None,
    default_tier: Tier | None = None,
    default_provider: Provider | None = None,
) -> ResolvedLLM:
    uc = USE_CASES.get(use_case) or LLMUseCase(
        key=use_case,
        label=use_case.replace("_", " ").title(),
        tier=default_tier or "balanced",
        default_provider=default_provider or "anthropic",
    )
    key = _env_key(use_case)
    source = "registry_default"
    tier = _normalize_tier(default_tier or uc.tier)
    provider = _normalize_provider(
        os.getenv("LLM_PROVIDER_DEFAULT") or default_provider or uc.default_provider,
        uc.default_provider,
    )
    model_override: str | None = None
    fallback_provider: str | None = None
    fallback_model_override: str | None = None
    options: dict[str, Any] = {}

    # 4. Registry default.
    model = _model_for(provider, tier)

    # 3. Legacy env/default model.
    legacy = legacy_model
    if legacy is None and uc.legacy_env:
        legacy = os.getenv(uc.legacy_env, "").strip() or None
    if legacy:
        provider = infer_provider_from_model(legacy, provider)
        model = legacy
        model_override = legacy
        source = f"legacy_env:{uc.legacy_env or 'caller'}"

    # 2. Ops DB config.
    row = _db_row(use_case)
    if row:
        provider = _normalize_provider(row.get("provider"), provider)
        tier = _normalize_tier(row.get("tier"), tier)
        model_override = str(row.get("model_override") or "").strip() or None
        fallback_provider = str(row.get("fallback_provider") or "").strip().lower() or None
        if fallback_provider not in PROVIDERS:
            fallback_provider = None
        fallback_model_override = str(row.get("fallback_model_override") or "").strip() or None
        options = _parse_options(row.get("options_json"))
        model = model_override or _model_for(provider, tier)
        source = "ops_db"

    # 1. Emergency per-use-case env override.
    env_provider = os.getenv(f"LLM_PROVIDER_{key}", "").strip().lower()
    env_tier = os.getenv(f"LLM_TIER_{key}", "").strip().lower()
    env_model = os.getenv(f"LLM_MODEL_{key}", "").strip()
    env_fallback_provider_raw = os.getenv(f"LLM_FALLBACK_PROVIDER_{key}", "").strip().lower()
    env_fallback_provider = env_fallback_provider_raw
    env_fallback_model = os.getenv(f"LLM_FALLBACK_MODEL_{key}", "").strip()
    if env_provider or env_tier or env_model or env_fallback_provider or env_fallback_model:
        if env_provider:
            provider = _normalize_provider(env_provider, provider)
        if env_tier:
            tier = _normalize_tier(env_tier, tier)
        if env_model:
            model_override = env_model
            provider = infer_provider_from_model(env_model, provider)
        if env_fallback_provider_raw in {"none", "off", "disabled"}:
            fallback_provider = None
            fallback_model_override = None
        elif env_fallback_provider:
            fallback_provider = _normalize_provider(env_fallback_provider, provider)
        if env_fallback_model:
            fallback_model_override = env_fallback_model
        model = model_override or _model_for(provider, tier)
        source = "env_override"

    if not fallback_provider and uc.allow_fallback:
        fallback_provider = "openai" if provider == "anthropic" else "anthropic"

    fallback_model = None
    if fallback_provider:
        fallback_model = fallback_model_override or _model_for(fallback_provider, tier)

    return ResolvedLLM(
        use_case=use_case,
        label=uc.label,
        provider=provider,
        tier=tier,
        model=model,
        source=source,
        key_available=_provider_key_available(provider),
        fallback_provider=fallback_provider,
        fallback_model=fallback_model,
        fallback_key_available=_provider_key_available(fallback_provider) if fallback_provider else False,
        model_override=model_override if source in {"ops_db", "env_override"} else None,
        fallback_model_override=fallback_model_override,
        options=options,
    )


def list_llm_configs() -> dict[str, Any]:
    items = [resolve_llm(k).to_dict() for k in sorted(USE_CASES)]
    return {
        "ok": True,
        "providers": sorted(PROVIDERS),
        "tiers": sorted(TIERS),
        "default_models": DEFAULT_MODELS,
        "items": items,
    }


def set_llm_config(use_case: str, patch: dict[str, Any]) -> dict[str, Any]:
    if use_case not in USE_CASES:
        raise ValueError(f"Unknown LLM use case: {use_case}")
    provider = patch.get("provider")
    tier = patch.get("tier")
    if provider is not None:
        provider = _normalize_provider(provider, "")
        if provider not in PROVIDERS:
            raise ValueError("provider must be 'anthropic' or 'openai'")
    if tier is not None:
        tier = _normalize_tier(tier, "")
        if tier not in TIERS:
            raise ValueError("tier must be deep, balanced, fast, or bulk")
    fallback_provider = patch.get("fallback_provider")
    if fallback_provider in ("", "none"):
        fallback_provider = None
    if fallback_provider is not None:
        fallback_provider = _normalize_provider(fallback_provider, "")
        if fallback_provider not in PROVIDERS:
            raise ValueError("fallback_provider must be null, 'anthropic', or 'openai'")

    existing = _db_row(use_case) or {}
    uc = USE_CASES[use_case]
    merged = {
        "use_case": use_case,
        "provider": provider or existing.get("provider") or uc.default_provider,
        "tier": tier or existing.get("tier") or uc.tier,
        "model_override": patch.get("model_override", existing.get("model_override")),
        "fallback_provider": fallback_provider if "fallback_provider" in patch else existing.get("fallback_provider"),
        "fallback_model_override": patch.get("fallback_model_override", existing.get("fallback_model_override")),
        "options_json": patch.get("options_json", existing.get("options_json") or {}),
    }
    if merged["model_override"] == "":
        merged["model_override"] = None
    if merged["fallback_model_override"] == "":
        merged["fallback_model_override"] = None
    if not isinstance(merged["options_json"], str):
        merged["options_json"] = json.dumps(merged["options_json"] or {})

    now = datetime.now(timezone.utc)
    eng = get_engine()
    with eng.begin() as conn:
        if eng.dialect.name == "sqlite":
            conn.execute(
                text(
                    """
                    INSERT INTO llm_provider_config (
                      use_case, provider, tier, model_override,
                      fallback_provider, fallback_model_override,
                      options_json, updated_at
                    )
                    VALUES (
                      :use_case, :provider, :tier, :model_override,
                      :fallback_provider, :fallback_model_override,
                      :options_json, :updated_at
                    )
                    ON CONFLICT(use_case) DO UPDATE SET
                      provider = excluded.provider,
                      tier = excluded.tier,
                      model_override = excluded.model_override,
                      fallback_provider = excluded.fallback_provider,
                      fallback_model_override = excluded.fallback_model_override,
                      options_json = excluded.options_json,
                      updated_at = excluded.updated_at
                    """
                ),
                {**merged, "updated_at": now.isoformat()},
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO llm_provider_config (
                      use_case, provider, tier, model_override,
                      fallback_provider, fallback_model_override,
                      options_json, updated_at
                    )
                    VALUES (
                      :use_case, :provider, :tier, :model_override,
                      :fallback_provider, :fallback_model_override,
                      CAST(:options_json AS JSONB), :updated_at
                    )
                    ON CONFLICT(use_case) DO UPDATE SET
                      provider = EXCLUDED.provider,
                      tier = EXCLUDED.tier,
                      model_override = EXCLUDED.model_override,
                      fallback_provider = EXCLUDED.fallback_provider,
                      fallback_model_override = EXCLUDED.fallback_model_override,
                      options_json = EXCLUDED.options_json,
                      updated_at = EXCLUDED.updated_at
                    """
                ),
                {**merged, "updated_at": now},
            )

    return resolve_llm(use_case).to_dict()
