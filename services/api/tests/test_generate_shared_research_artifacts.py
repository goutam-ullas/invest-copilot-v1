from sqlalchemy import create_engine

from app.engines.expectations import research_artifacts
from app.evals import generate_shared_research_artifacts as gen
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


def test_generate_shared_artifacts_dry_run_does_not_write(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    monkeypatch.setattr(gen, "get_engine", lambda: eng)

    res = gen.generate(
        anchors=["2022-01-03"],
        industries=["Semiconductors"],
        run_llm=False,
        dry_run=True,
    )

    assert res["ok"] is True
    assert res["macro_artifacts"] == 1
    assert res["industry_artifacts"] == 1
    with eng.connect() as conn:
        assert research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="macro_brief",
            scope_key="desk",
            as_of="2022-12-31",
        ) is None


def test_generate_shared_artifacts_writes_deterministic_briefs(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    monkeypatch.setattr(gen, "get_engine", lambda: eng)

    res = gen.generate(
        anchors=["2022-01-03"],
        industries=["Semiconductors"],
        run_llm=False,
        dry_run=False,
    )

    assert res["llm_calls"] == 0
    with eng.connect() as conn:
        macro = research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="macro_brief",
            scope_key="desk",
            as_of="2022-12-31",
        )
        industry = research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="industry_brief",
            scope_key="Semiconductors",
            as_of="2022-12-31",
        )
    assert macro["model_version"] == gen.MODEL_VERSION
    assert macro["metadata"]["price_blind"] is True
    assert industry["brief"]["industry"] == "Semiconductors"
    assert "hyperscaler_capex" in industry["brief"]["kpis"]


def test_generate_shared_artifacts_normalizes_llm_output(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    monkeypatch.setattr(gen, "get_engine", lambda: eng)
    calls = []

    def fake_complete(use_case, system, user, schema, model=None):
        calls.append(use_case)
        if use_case == gen.MACRO_USE_CASE:
            return {
                "state": "tightening",
                "summary": "Rates and liquidity pressure long-duration assets.",
                "channel_pressure": {
                    "duration": 0.8,
                    "credit_sensitivity": 0.7,
                    "inflation_beneficiary": -0.4,
                },
                "typed_claims": [{
                    "channel": "duration",
                    "direction": "headwind",
                    "confidence": 0.75,
                    "claim": "Higher discount rates pressure long-duration equities.",
                    "falsifier": "Rates fall materially.",
                }],
            }
        return {
            "summary": "AI capex supports upstream compute suppliers.",
            "demand_cycle": "expanding",
            "supply_cycle": "tight",
            "pricing_power": "strong",
            "margin_direction": "up",
            "regulatory_state": "elevated export controls",
            "macro_exposure": {"duration": 0.9, "capex_cycle": 1.2},
            "typed_claims": [{
                "kind": "kpi",
                "name": "hyperscaler_capex",
                "direction": "positive",
                "confidence": 0.8,
                "claim": "Cloud capex is the demand swing factor.",
                "falsifier": "Capex budgets are cut.",
            }],
        }

    monkeypatch.setattr(gen, "complete_json", fake_complete)

    res = gen.generate(
        anchors=["2022-01-03"],
        industries=["Semiconductors"],
        run_llm=True,
        dry_run=False,
    )

    assert calls == [gen.MACRO_USE_CASE, gen.INDUSTRY_USE_CASE]
    assert res["llm_calls"] == 2
    with eng.connect() as conn:
        macro = research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="macro_brief",
            scope_key="desk",
            as_of="2022-12-31",
        )
        industry = research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="industry_brief",
            scope_key="Semiconductors",
            as_of="2022-12-31",
        )
    assert macro["brief"]["state"] == "tightening"
    assert macro["typed_claims"][0]["channel"] == "duration"
    assert industry["brief"]["macro_exposure"]["capex_cycle"] == 1.0
    assert industry["typed_claims"][0]["name"] == "hyperscaler_capex"
