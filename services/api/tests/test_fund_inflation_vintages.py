from sqlalchemy import create_engine, text

from app.fund_policy.inflation_vintages import build_nl_hicp_vintages
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade


def test_hicp_panel_separates_initial_and_revised_and_fails_incomplete_history():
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
            SELECT release_type, value FROM fund_inflation_vintages
            ORDER BY release_type
        """)).all()
    assert panel == [("initial_release", 100.0), ("revised_latest", 101.0)]
    assert result["first_release_history_complete"] is False
    assert result["research_profile_id"] == "r"
    assert result["acceptance_complete"] is False
