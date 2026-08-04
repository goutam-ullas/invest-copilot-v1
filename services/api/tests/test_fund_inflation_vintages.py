import pytest
from sqlalchemy import create_engine, text

from app.fund_policy.inflation_vintages import build_nl_hicp_vintages
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade


def test_hicp_panel_separates_first_release_and_revised_and_fails_incomplete_history():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        conn.execute(text("""
            INSERT INTO fund_macro_source_vintages (
              research_profile_id, source_registry_hash, source_id, series_id,
              observation_date, available_at, retrieved_at, release_id,
              revision_id, value, source_payload_hash
            ) VALUES
              ('r','h','ecb_data_portal','ICP.M.NL.N.000000.4.INX',
               '2025-01-01','2025-02-01','2026-08-04','ecb_dataflow:ICP','i',100,'a'),
              ('r','h','ecb_data_portal','ICP.M.NL.N.000000.4.INX',
               '2025-01-01','2025-06-01','2026-08-04','ecb_dataflow:ICP','r',101,'b')
              ,('other','h','ecb_data_portal','ICP.M.NL.N.000000.4.INX',
               '2025-01-01','2025-03-01','2026-08-04','ecb_dataflow:ICP','other',999,'c')
        """))
        result = build_nl_hicp_vintages(
            conn, measurement_profile_id="m", research_profile_id="r"
        )
        panel = conn.execute(text("""
            SELECT series_id, release_type, value FROM fund_inflation_vintages
            ORDER BY release_type
        """)).all()
    assert panel == [
        ("prc_hicp_midx:NL:CP00", "first_release", 100.0),
        ("prc_hicp_midx:NL:CP00", "revised", 101.0),
    ]
    assert result["first_release_history_complete"] is False
    assert result["research_profile_id"] == "r"
    assert result["acceptance_complete"] is False


def test_hicp_preview_does_not_persist():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        conn.execute(text("""
            INSERT INTO fund_macro_source_vintages VALUES
              ('r','h','ecb_data_portal','ICP.M.NL.N.000000.4.INX',
               '2025-12-01','2026-01-19','2026-08-04','r','i',100,'a'),
              ('r','h','ecb_data_portal','HICP.M.NL.N.000000.4D0.INX',
               '2025-12-01','2026-02-03','2026-08-04','r','i',50,'b'),
              ('r','h','ecb_data_portal','HICP.M.NL.N.000000.4D0.INX',
               '2026-01-01','2026-02-19','2026-08-04','r','i',51,'c')
        """))
        result = build_nl_hicp_vintages(
            conn, measurement_profile_id="m", research_profile_id="r", persist=False
        )
        count = conn.execute(text("SELECT COUNT(*) FROM fund_inflation_vintages")).scalar_one()
    assert result["persistence_performed"] is False
    assert count == 0


def test_hicp_transition_is_chain_linked_to_legacy_december_level():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        conn.execute(text("""
            INSERT INTO fund_macro_source_vintages VALUES
              ('r','h','ecb_data_portal','ICP.M.NL.N.000000.4.INX',
               '2025-12-01','2026-01-19','2026-08-04','r','i',136.23,'a'),
              ('r','h','ecb_data_portal','ICP.M.NL.N.000000.4.INX',
               '2025-12-01','2026-02-10','2026-08-04','r','r',137.00,'d'),
              ('r','h','ecb_data_portal','HICP.M.NL.N.000000.4D0.INX',
               '2025-12-01','2026-02-03','2026-08-04','r','i',100.53,'b'),
              ('r','h','ecb_data_portal','HICP.M.NL.N.000000.4D0.INX',
               '2025-12-01','2026-02-11','2026-08-04','r','r',100.00,'e'),
              ('r','h','ecb_data_portal','HICP.M.NL.N.000000.4D0.INX',
               '2026-01-01','2026-02-05','2026-08-04','r','i',99.21,'c')
        """))
        result = build_nl_hicp_vintages(
            conn, measurement_profile_id="m", research_profile_id="r",
            required_start_month="2025-12",
        )
        january = conn.execute(text("""
            SELECT release_type, value, published_at, source_vintage
            FROM fund_inflation_vintages WHERE observation_month='2026-01'
            ORDER BY release_type
        """)).mappings().all()
    assert result["governed_transition"]["first_release_chain_link_factor"] == 136.23 / 100.53
    assert result["governed_transition"]["revised_chain_link_factor"] == 137.0 / 100.0
    assert january[0]["value"] == pytest.approx(136.23 * 99.21 / 100.53)
    assert january[1]["value"] == pytest.approx(137.0 * 99.21 / 100.0)
    assert "link_hashes:" in january[0]["source_vintage"]
    assert str(january[1]["published_at"]) >= "2026-02-11"
