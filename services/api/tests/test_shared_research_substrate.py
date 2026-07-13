from sqlalchemy import create_engine, text

from app.engines.expectations import research_artifacts
from app.engines.expectations import shared_research_substrate as srs
from app.engines.expectations import value_chain_taxonomy as tax
from app.migrations.runner import run_migrations


def test_segment_mix_asof_uses_anchor_bounded_period(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO company_segments
              (symbol, period_end, segment_name, revenue, source)
            VALUES
              ('ABC','2021-12-31','Legacy Hardware',70,'fmp'),
              ('ABC','2021-12-31','Cloud Software',30,'fmp'),
              ('ABC','2024-12-31','Cloud Software',90,'fmp'),
              ('ABC','2024-12-31','Legacy Hardware',10,'fmp')
        """))

    with eng.connect() as conn:
        mix = srs.segment_mix_asof(conn, "ABC", as_of="2022-01-03")

    assert mix["ok"] is True
    assert mix["period_end"] == "2021-12-31"
    weights = {x["name"]: x["weight"] for x in mix["segments"]}
    assert weights["Legacy Hardware"] == 0.7
    assert weights["Cloud Software"] == 0.3
    industries = {x["name"]: x["industry"] for x in mix["segments"]}
    assert industries["Cloud Software"] == "Software & Cloud Infrastructure"


def test_segment_mix_uses_segment_industry_map_when_present(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO company_segments
              (symbol, period_end, segment_name, revenue, source)
            VALUES
              ('ABC','2021-12-31','Custom Segment',80,'fmp'),
              ('ABC','2021-12-31','Other Segment',20,'fmp')
        """))
        conn.execute(text("""
            INSERT INTO segment_industry_map
              (symbol, segment_name, industry, value_chain_role, confidence,
               exposure_json, source)
            VALUES
              (:symbol, :segment_name, :industry, :role, :confidence,
               :exposure_json, :source)
        """), {
            "symbol": "ABC",
            "segment_name": "Custom Segment",
            "industry": "Specialized Machinery",
            "role": "supplier",
            "confidence": 0.91,
            "exposure_json": (
                '{"duration":0.2,"inflation_beneficiary":0.1,'
                '"consumer_discretionary":0.2,"capex_cycle":0.9}'
            ),
            "source": "curated",
        })

    with eng.connect() as conn:
        mix = srs.segment_mix_asof(
            conn, "ABC", as_of="2022-01-03", fallback_sector="Industrials")

    custom = next(x for x in mix["segments"] if x["name"] == "Custom Segment")
    assert custom["industry"] == "Specialized Machinery"
    assert custom["value_chain_role"] == "supplier"
    assert custom["mapping_source"] == "curated"
    assert custom["exposure"]["capex_cycle"] == 0.9


def test_apply_substrate_overlay_haircuts_duration_bulls():
    substrate = {
        "combined_gate": 1.0,
        "exposure": {
            "duration": 1.0,
            "inflation_beneficiary": 0.0,
            "consumer_discretionary": 0.5,
            "capex_cycle": 0.2,
        },
    }

    adjusted = srs.apply_substrate_overlay(10.0, substrate)

    assert adjusted < 10.0


def test_substrate_reads_latest_artifacts_asof(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO company_segments
              (symbol, period_end, segment_name, revenue, source)
            VALUES
              ('NVDA','2021-12-31','Compute and Networking',80,'fmp'),
              ('NVDA','2021-12-31','Gaming',20,'fmp')
        """))
        macro = tax.macro_brief_from_gate("2022-01-03", {"gate": 0.8})
        research_artifacts.upsert_research_artifact(
            conn,
            artifact_type="macro_brief",
            scope_key="desk",
            vintage_date="2022-01-03",
            brief=macro,
        )
        research_artifacts.upsert_research_artifact(
            conn,
            artifact_type="industry_brief",
            scope_key="Semiconductors",
            vintage_date="2022-01-03",
            brief=tax.industry_brief("Semiconductors", anchor="2022-01-03"),
        )

    with eng.connect() as conn:
        sub = srs.substrate_for_symbol(
            conn, "NVDA", sector="Information Technology", as_of="2022-02-01")

    assert sub["artifact_inputs"]["macro"]["brief"]["state"] == "stress"
    industries = [x["scope_key"] for x in sub["artifact_inputs"]["industries"]]
    assert "Semiconductors" in industries
    assert sub["artifact_multiplier"] >= 1.0
