from __future__ import annotations

import json

from sqlalchemy import text


def _patch_registry_db(monkeypatch, db_engine):
    from app.llm import registry

    monkeypatch.setattr(registry, "get_engine", lambda: db_engine)
    return registry


def _clear_llm_env(monkeypatch):
    for key in (
        "LLM_PROVIDER_DEFAULT",
        "LEAD_ANALYST_MODEL",
        "ETF_VERDICT_MODEL",
        "LLM_PROVIDER_ETF_VERDICT",
        "LLM_TIER_ETF_VERDICT",
        "LLM_MODEL_ETF_VERDICT",
        "LLM_FALLBACK_PROVIDER_ETF_VERDICT",
        "LLM_FALLBACK_MODEL_ETF_VERDICT",
    ):
        monkeypatch.delenv(key, raising=False)


def test_registry_default_models(db_engine, monkeypatch):
    registry = _patch_registry_db(monkeypatch, db_engine)
    _clear_llm_env(monkeypatch)

    lead = registry.resolve_llm("lead_analyst")
    assert lead.provider == "anthropic"
    assert lead.tier == "deep"
    # Asserted against the table rather than a literal: this test pins the
    # RESOLUTION PATH (registry default wins when nothing else is set), not which
    # generation the deep tier happens to be on. `test_model_defaults` owns that
    # question, and duplicating the id here would make a model upgrade look like a
    # routing regression.
    assert lead.model == registry.DEFAULT_MODELS["anthropic"]["deep"]
    assert lead.model == "claude-opus-5"

    openai = registry.resolve_llm("lead_analyst", default_provider="openai")
    assert openai.model == "gpt-5.5"


def test_db_config_overrides_legacy_env(db_engine, monkeypatch):
    registry = _patch_registry_db(monkeypatch, db_engine)
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("ETF_VERDICT_MODEL", "claude-legacy-env")

    with db_engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO llm_provider_config
                  (use_case, provider, tier, model_override, fallback_provider,
                   fallback_model_override, options_json, updated_at)
                VALUES
                  ('etf_verdict', 'openai', 'fast', NULL, NULL, NULL, :options, CURRENT_TIMESTAMP)
                """
            ),
            {"options": json.dumps({"temperature": 0})},
        )

    resolved = registry.resolve_llm("etf_verdict")
    assert resolved.source == "ops_db"
    assert resolved.provider == "openai"
    assert resolved.tier == "fast"
    assert resolved.model == "gpt-5.4-mini"
    assert resolved.options == {"temperature": 0}


def test_emergency_env_override_wins_over_db(db_engine, monkeypatch):
    registry = _patch_registry_db(monkeypatch, db_engine)
    _clear_llm_env(monkeypatch)
    with db_engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO llm_provider_config
                  (use_case, provider, tier, model_override, fallback_provider,
                   fallback_model_override, options_json, updated_at)
                VALUES
                  ('etf_verdict', 'openai', 'fast', NULL, NULL, NULL, '{}', CURRENT_TIMESTAMP)
                """
            )
        )
    monkeypatch.setenv("LLM_PROVIDER_ETF_VERDICT", "anthropic")
    monkeypatch.setenv("LLM_TIER_ETF_VERDICT", "balanced")
    monkeypatch.setenv("LLM_MODEL_ETF_VERDICT", "claude-emergency")

    resolved = registry.resolve_llm("etf_verdict")
    assert resolved.source == "env_override"
    assert resolved.provider == "anthropic"
    assert resolved.tier == "balanced"
    assert resolved.model == "claude-emergency"


def test_missing_api_key_reports_unavailable(db_engine, monkeypatch):
    registry = _patch_registry_db(monkeypatch, db_engine)
    _clear_llm_env(monkeypatch)
    monkeypatch.setattr(registry, "_provider_key_available", lambda provider: False)

    resolved = registry.resolve_llm("advisor_chat")
    assert resolved.provider == "anthropic"
    assert resolved.key_available is False
    assert resolved.fallback_provider == "openai"
    assert resolved.fallback_key_available is False


def test_driver_kpi_extraction_fails_fast_without_provider_fallback(db_engine, monkeypatch):
    registry = _patch_registry_db(monkeypatch, db_engine)
    _clear_llm_env(monkeypatch)

    resolved = registry.resolve_llm("driver_kpi_extraction")

    assert resolved.provider == "anthropic"
    assert resolved.model == registry.DEFAULT_MODELS["anthropic"]["fast"]
    assert resolved.fallback_provider is None


def test_emergency_env_can_disable_fallback(db_engine, monkeypatch):
    registry = _patch_registry_db(monkeypatch, db_engine)
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("LLM_FALLBACK_PROVIDER_ETF_VERDICT", "none")

    resolved = registry.resolve_llm("etf_verdict")

    assert resolved.fallback_provider is None
