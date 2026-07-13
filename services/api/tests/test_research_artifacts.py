from sqlalchemy import create_engine

from app.engines.expectations import research_artifacts
from app.migrations.runner import run_migrations


def test_research_artifact_latest_asof_and_upsert(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)

    with eng.begin() as conn:
        first = research_artifacts.upsert_research_artifact(
            conn,
            artifact_type="macro_brief",
            region="us",
            scope_key="desk",
            vintage_date="2022-01-01",
            brief={"regime": "easy"},
            typed_claims=[{"claim": "liquidity supportive"}],
        )
        research_artifacts.upsert_research_artifact(
            conn,
            artifact_type="macro_brief",
            region="us",
            scope_key="desk",
            vintage_date="2022-06-01",
            brief={"regime": "tightening"},
        )

    with eng.connect() as conn:
        asof = research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="macro_brief",
            region="us",
            scope_key="desk",
            as_of="2022-03-01",
        )
        later = research_artifacts.latest_artifact_asof(
            conn,
            artifact_type="macro_brief",
            region="us",
            scope_key="desk",
            as_of="2022-12-31",
        )

    assert first["brief"]["regime"] == "easy"
    assert asof["vintage_date"] == "2022-01-01"
    assert asof["typed_claims"][0]["claim"] == "liquidity supportive"
    assert later["brief"]["regime"] == "tightening"
