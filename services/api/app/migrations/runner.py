from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from ..db import get_engine


@dataclass(frozen=True)
class Migration:
    revision: str
    down_revision: str | None
    module: str


# Alembic-style linear history for now.
MIGRATIONS: list[Migration] = [
    Migration(
        revision="20260213_0001",
        down_revision=None,
        module="app.migrations.versions.v20260213_0001_initial_reliability",
    ),
    Migration(
        revision="20260213_0002",
        down_revision="20260213_0001",
        module="app.migrations.versions.v20260213_0002_user_scoping",
    ),
    Migration(
        revision="20260213_0003",
        down_revision="20260213_0002",
        module="app.migrations.versions.v20260213_0003_auth_users",
    ),
    Migration(
        revision="20260214_0004",
        down_revision="20260213_0003",
        module="app.migrations.versions.v20260214_0004_ops_control_config",
    ),
    Migration(
        revision="20260215_0005",
        down_revision="20260214_0004",
        module="app.migrations.versions.v20260215_0005_doc_ingestion_state",
    ),
    Migration(
        revision="20260215_0006",
        down_revision="20260215_0005",
        module="app.migrations.versions.v20260215_0006_analyst_agent",
    ),
    Migration(
        revision="20260216_0007",
        down_revision="20260215_0006",
        module="app.migrations.versions.v20260216_0007_doc_non_filer_state",
    ),
    Migration(
        revision="20260216_0008",
        down_revision="20260216_0007",
        module="app.migrations.versions.v20260216_0008_company_facts_canonical",
    ),
    Migration(
        revision="20260217_0009",
        down_revision="20260216_0008",
        module="app.migrations.versions.v20260217_0009_analyst_deep_insights",
    ),
    Migration(
        revision="20260217_0010",
        down_revision="20260217_0009",
        module="app.migrations.versions.v20260217_0010_durable_queue_v2",
    ),
    Migration(
        revision="20260217_0011",
        down_revision="20260217_0010",
        module="app.migrations.versions.v20260217_0011_analyst_packets_and_profiles",
    ),
    Migration(
        revision="20260217_0012",
        down_revision="20260217_0011",
        module="app.migrations.versions.v20260217_0012_analyst_quality_eval",
    ),
    Migration(
        revision="20260217_0013",
        down_revision="20260217_0012",
        module="app.migrations.versions.v20260217_0013_ops_baseline_and_backfills",
    ),
    Migration(
        revision="20260220_0014",
        down_revision="20260217_0013",
        module="app.migrations.versions.v20260220_0014_research_factory",
    ),
    Migration(
        revision="20260220_0015",
        down_revision="20260220_0014",
        module="app.migrations.versions.v20260220_0015_phase1_sources_and_validation",
    ),
    Migration(
        revision="20260220_0016",
        down_revision="20260220_0015",
        module="app.migrations.versions.v20260220_0016_phase1_ingestion_tables",
    ),
    Migration(
        revision="20260220_0017",
        down_revision="20260220_0016",
        module="app.migrations.versions.v20260220_0017_user_recommendation_feedback",
    ),
    Migration(
        revision="20260222_0018",
        down_revision="20260220_0017",
        module="app.migrations.versions.v20260222_0018_confidence_model_version",
    ),
    Migration(
        revision="20260223_0019",
        down_revision="20260222_0018",
        module="app.migrations.versions.v20260223_0019_eval_outcomes_pit",
    ),
    Migration(
        revision="20260224_0020",
        down_revision="20260223_0019",
        module="app.migrations.versions.v20260224_0020_portfolio_v2",
    ),
    Migration(
        revision="20260225_0021",
        down_revision="20260224_0020",
        module="app.migrations.versions.v20260225_0021_broker_connections",
    ),
    Migration(
        revision="20260225_0022",
        down_revision="20260225_0021",
        module="app.migrations.versions.v20260225_0022_fix_broker_connections_schema",
    ),
    Migration(
        revision="20260225_0023",
        down_revision="20260225_0022",
        module="app.migrations.versions.v20260225_0023_portfolio_positions_source_col",
    ),
    Migration(
        revision="20260227_0024",
        down_revision="20260225_0023",
        module="app.migrations.versions.v20260227_0024_watchlist_items",
    ),
    Migration(
        revision="20260228_0025",
        down_revision="20260227_0024",
        module="app.migrations.versions.v20260228_0025_consensus_estimates",
    ),
    Migration(
        revision="20260228_0026",
        down_revision="20260228_0025",
        module="app.migrations.versions.v20260228_0026_forensic_signals",
    ),
    Migration(
        revision="20260228_0027",
        down_revision="20260228_0026",
        module="app.migrations.versions.v20260228_0027_insider_engine",
    ),
    Migration(
        revision="20260228_0028",
        down_revision="20260228_0027",
        module="app.migrations.versions.v20260228_0028_coverage_universe",
    ),
    Migration(
        revision="20260228_0029",
        down_revision="20260228_0028",
        module="app.migrations.versions.v20260228_0029_comps_analysis",
    ),
    Migration(
        revision="20260228_0030",
        down_revision="20260228_0029",
        module="app.migrations.versions.v20260228_0030_forward_models",
    ),
    Migration(
        revision="20260228_0031",
        down_revision="20260228_0030",
        module="app.migrations.versions.v20260228_0031_thesis_manager",
    ),
    Migration(
        revision="20260228_0032",
        down_revision="20260228_0031",
        module="app.migrations.versions.v20260228_0032_earnings_engine",
    ),
    Migration(
        revision="20260228_0033",
        down_revision="20260228_0032",
        module="app.migrations.versions.v20260228_0033_catalyst_engine",
    ),
    Migration(
        revision="20260228_0034",
        down_revision="20260228_0033",
        module="app.migrations.versions.v20260228_0034_market_events",
    ),
    Migration(
        revision="20260228_0035",
        down_revision="20260228_0034",
        module="app.migrations.versions.v20260228_0035_portfolio_factor_exposure",
    ),
    Migration(
        revision="20260228_0037",
        down_revision="20260228_0035",
        module="app.migrations.versions.v20260228_0037_performance_attribution",
    ),
    Migration(
        revision="20260228_0038",
        down_revision="20260228_0037",
        module="app.migrations.versions.v20260228_0038_company_knowledge",
    ),
    Migration(
        revision="20260301_0039",
        down_revision="20260228_0038",
        module="app.migrations.versions.v20260301_0039_user_screener_rankings",
    ),
    Migration(
        revision="20260315_0040",
        down_revision="20260301_0039",
        module="app.migrations.versions.v20260315_0040_user_subscriptions",
    ),
    Migration(
        revision="20260315_0041",
        down_revision="20260315_0040",
        module="app.migrations.versions.v20260315_0041_signal_weight_overrides",
    ),
    Migration(
        revision="20260315_0042",
        down_revision="20260315_0041",
        module="app.migrations.versions.v20260315_0042_advisor_insights",
    ),
    Migration(
        revision="20260319_0043",
        down_revision="20260315_0042",
        module="app.migrations.versions.v20260319_0043_consolidate_single_account",
    ),
    Migration(
        revision="20260320_0044",
        down_revision="20260319_0043",
        module="app.migrations.versions.v20260320_0044_etf_constituents",
    ),
    Migration(
        revision="20260320_0045",
        down_revision="20260320_0044",
        module="app.migrations.versions.v20260320_0045_screen_results_country_industry",
    ),
    Migration(
        revision="20260321_0046",
        down_revision="20260320_0045",
        module="app.migrations.versions.v20260321_0046_etf_reference",
    ),
    Migration(
        revision="20260321_0047",
        down_revision="20260321_0046",
        module="app.migrations.versions.v20260321_0047_investment_goals",
    ),
    Migration(
        revision="20260321_0048",
        down_revision="20260321_0047",
        module="app.migrations.versions.v20260321_0048_action_items",
    ),
    Migration(
        revision="20260321_0049",
        down_revision="20260321_0048",
        module="app.migrations.versions.v20260321_0049_user_allocation_targets",
    ),
    Migration(
        revision="20260322_0050",
        down_revision="20260321_0049",
        module="app.migrations.versions.v20260322_0050_usage_tracker_and_tier_collapse",
    ),
    Migration(
        revision="20260322_0051",
        down_revision="20260322_0050",
        module="app.migrations.versions.v20260322_0051_forensic_extended_signals",
    ),
    Migration(
        revision="20260322_0052",
        down_revision="20260322_0051",
        module="app.migrations.versions.v20260322_0052_filing_sentiment",
    ),
    Migration(
        revision="20260323_0053",
        down_revision="20260322_0052",
        module="app.migrations.versions.v20260323_0053_data_freshness",
    ),
    Migration(
        revision="20260325_0054",
        down_revision="20260323_0053",
        module="app.migrations.versions.v20260325_0054_universe_scores",
    ),
    Migration(
        revision="20260326_0055",
        down_revision="20260325_0054",
        module="app.migrations.versions.v20260326_0055_debate_columns",
    ),
    Migration(
        revision="20260327_0056",
        down_revision="20260326_0055",
        module="app.migrations.versions.v20260327_0055_strategy_eval_snapshots",
    ),
    Migration(
        revision="20260328_0057",
        down_revision="20260327_0056",
        module="app.migrations.versions.v20260328_0057_workspace_core",
    ),
    Migration(
        revision="20260328_0058",
        down_revision="20260328_0057",
        module="app.migrations.versions.v20260328_0058_market_price_daily",
    ),
    Migration(
        revision="20260328_0059",
        down_revision="20260328_0058",
        module="app.migrations.versions.v20260328_0059_broker_unified_main",
    ),
    Migration(
        revision="20260329_0060",
        down_revision="20260328_0059",
        module="app.migrations.versions.v20260329_0060_capital_allocation_depth",
    ),
    Migration(
        revision="20260329_0061",
        down_revision="20260329_0060",
        module="app.migrations.versions.v20260329_0061_forward_model_depth",
    ),
    Migration(
        revision="20260329_0062",
        down_revision="20260329_0061",
        module="app.migrations.versions.v20260329_0062_consensus_depth",
    ),
    Migration(
        revision="20260329_0063",
        down_revision="20260329_0062",
        module="app.migrations.versions.v20260329_0063_factor_exposure_depth",
    ),
    Migration(
        revision="20260329_0064",
        down_revision="20260329_0063",
        module="app.migrations.versions.v20260329_0064_filing_sentiment_depth",
    ),
    Migration(
        revision="20260329_0065",
        down_revision="20260329_0064",
        module="app.migrations.versions.v20260329_0065_forensic_working_capital_cycle",
    ),
    Migration(
        revision="20260329_0066",
        down_revision="20260329_0065",
        module="app.migrations.versions.v20260329_0066_insider_depth",
    ),
    Migration(
        revision="20260330_0067",
        down_revision="20260329_0066",
        module="app.migrations.versions.v20260330_0067_signal_monitor_baselines",
    ),
    Migration(
        revision="20260401_0068",
        down_revision="20260330_0067",
        module="app.migrations.versions.v20260401_0068_seed_etf_constituents",
    ),
    Migration(
        revision="20260401_0069",
        down_revision="20260401_0068",
        module="app.migrations.versions.v20260401_0069_add_jepi_etf",
    ),
    Migration(
        revision="20260401_0070",
        down_revision="20260401_0069",
        module="app.migrations.versions.v20260401_0070_enrich_goals",
    ),
    Migration(
        revision="20260401_0071",
        down_revision="20260401_0070",
        module="app.migrations.versions.v20260401_0071_etf_constituents_source",
    ),
    Migration(
        revision="20260402_0072",
        down_revision="20260401_0071",
        module="app.migrations.versions.v20260402_0072_etf_analysis",
    ),
    Migration(
        revision="20260402_0073",
        down_revision="20260402_0072",
        module="app.migrations.versions.v20260402_0073_etf_screen_results",
    ),
    Migration(
        revision="20260402_0074",
        down_revision="20260402_0073",
        module="app.migrations.versions.v20260402_0074_etf_reference_enrich",
    ),
    Migration(
        revision="20260402_0075",
        down_revision="20260402_0074",
        module="app.migrations.versions.v20260402_0075_fix_intl_etf_country",
    ),
    Migration(
        revision="20260402_0076",
        down_revision="20260402_0075",
        module="app.migrations.versions.v20260402_0076_intl_holdings",
    ),
    Migration(
        revision="20260403_0077",
        down_revision="20260402_0076",
        module="app.migrations.versions.v20260403_0077_user_locale_prefs",
    ),
    Migration(
        revision="20260403_0078",
        down_revision="20260403_0077",
        module="app.migrations.versions.v20260403_0078_tax_intelligence",
    ),
    Migration(
        revision="20260403_0079",
        down_revision="20260403_0078",
        module="app.migrations.versions.v20260403_0079_bond_etf_analytics",
    ),
    Migration(
        revision="20260404_0080",
        down_revision="20260403_0079",
        module="app.migrations.versions.v20260404_0080_symbol_lifecycle",
    ),
    Migration(
        revision="20260405_0082",
        down_revision="20260404_0080",
        module="app.migrations.versions.v20260405_0082_etf_verdict_columns",
    ),
    Migration(
        revision="20260405_0083",
        down_revision="20260405_0082",
        module="app.migrations.versions.v20260405_0083_trial_email_tracking",
    ),
    Migration(
        revision="20260405_0084",
        down_revision="20260405_0083",
        module="app.migrations.versions.v20260405_0084_sell_side_ratings",
    ),
    Migration(
        revision="20260405_0085",
        down_revision="20260405_0084",
        module="app.migrations.versions.v20260405_0085_demo_user_flag",
    ),
    Migration(
        revision="20260405_0086",
        down_revision="20260405_0085",
        module="app.migrations.versions.v20260405_0086_client_portfolio_metadata",
    ),
    Migration(
        revision="20260405_0087",
        down_revision="20260405_0086",
        module="app.migrations.versions.v20260405_0087_chat_history",
    ),
    Migration(
        revision="20260406_0088",
        down_revision="20260405_0087",
        module="app.migrations.versions.v20260406_0088_snaptrade_support",
    ),
    Migration(
        revision="20260407_0089",
        down_revision="20260406_0088",
        module="app.migrations.versions.v20260407_0089_fix_user_id_uuid_to_text",
    ),
    Migration(
        revision="20260408_0090",
        down_revision="20260407_0089",
        module="app.migrations.versions.v20260408_0090_onboarding_done_flag",
    ),
    Migration(
        revision="20260413_0091",
        down_revision="20260408_0090",
        module="app.migrations.versions.v20260413_0091_account_type",
    ),
    Migration(
        revision="20260413_0092",
        down_revision="20260413_0091",
        module="app.migrations.versions.v20260413_0092_intl_tax_config",
    ),
    Migration(
        revision="20260413_0093",
        down_revision="20260413_0092",
        module="app.migrations.versions.v20260413_0093_rename_main_to_primary",
    ),
    Migration(
        revision="20260413_0094",
        down_revision="20260413_0093",
        module="app.migrations.versions.v20260413_0094_tax_state_income_bracket",
    ),
    Migration(
        revision="20260413_0095",
        down_revision="20260413_0094",
        module="app.migrations.versions.v20260413_0095_tax_aware_toggle",
    ),
    Migration(
        revision="20260414_0096",
        down_revision="20260413_0095",
        module="app.migrations.versions.v20260414_0083_analyst_predictions",
    ),
    Migration(
        revision="20260415_0097",
        down_revision="20260414_0096",
        module="app.migrations.versions.v20260415_0083_valuation_rank",
    ),
    Migration(
        revision="20260416_0098",
        down_revision="20260415_0097",
        module="app.migrations.versions.v20260416_0098_symbol_assumptions",
    ),
    Migration(
        revision="20260416_0099",
        down_revision="20260416_0098",
        module="app.migrations.versions.v20260416_0099_assumption_research_cache",
    ),
    Migration(
        revision="20260416_0100",
        down_revision="20260416_0099",
        module="app.migrations.versions.v20260416_0100_assumption_bias_corrections",
    ),
    Migration(
        revision="20260417_0101",
        down_revision="20260416_0100",
        module="app.migrations.versions.v20260417_0101_market_price_intraday",
    ),
    Migration(
        revision="20260417_0102",
        down_revision="20260417_0101",
        module="app.migrations.versions.v20260417_0102_filing_risk_factors",
    ),
    Migration(
        revision="20260417_0103",
        down_revision="20260417_0102",
        module="app.migrations.versions.v20260417_0103_earnings_transcript_signals",
    ),
    Migration(
        revision="20260418_0104",
        down_revision="20260417_0103",
        module="app.migrations.versions.v20260418_0104_transcript_signals_symmetric",
    ),
    Migration(
        revision="20260418_0105",
        down_revision="20260418_0104",
        module="app.migrations.versions.v20260418_0105_filing_opportunities",
    ),
    Migration(
        revision="20260418_0107",
        down_revision="20260418_0105",
        module="app.migrations.versions.v20260418_0107_company_segments",
    ),
    Migration(
        revision="20260419_0108",
        down_revision="20260418_0107",
        module="app.migrations.versions.v20260419_0108_add_margin_y5_bear",
    ),
    Migration(
        revision="20260420_0109",
        down_revision="20260419_0108",
        module="app.migrations.versions.v20260420_0109_llm_judge_scores",
    ),
    Migration(
        revision="20260420_0110",
        down_revision="20260420_0109",
        module="app.migrations.versions.v20260420_0110_pit_backtest_runs",
    ),
    Migration(
        revision="20260420_0111",
        down_revision="20260420_0110",
        module="app.migrations.versions.v20260420_0111_cron_expected_cadence",
    ),
    Migration(
        revision="20260421_0112",
        down_revision="20260420_0111",
        module="app.migrations.versions.v20260421_0112_coverage_universe_expires_at",
    ),
    Migration(
        revision="20260421_0113",
        down_revision="20260421_0112",
        module="app.migrations.versions.v20260421_0113_data_freshness_failure_tracking",
    ),
    Migration(
        revision="20260421_0114",
        down_revision="20260421_0113",
        module="app.migrations.versions.v20260421_0114_cron_expected_cadence_phase7_17",
    ),
    # Phase 7.33 — stock-split-aware cost basis.
    Migration(
        revision="20260424_0115",
        down_revision="20260421_0114",
        module="app.migrations.versions.v20260424_0115_stock_splits",
    ),
    Migration(
        revision="20260424_0116",
        down_revision="20260424_0115",
        module="app.migrations.versions.v20260424_0116_portfolio_purchase_date",
    ),
    # Phase 7.45 — USD-denominated wallet + ledger for pay-per-use analysis.
    Migration(
        revision="20260425_0117",
        down_revision="20260424_0116",
        module="app.migrations.versions.v20260425_0117_user_wallet",
    ),
    # Phase DD2 Tier 3 — auth_event_log table for eval_auth_session_health (G13).
    Migration(
        revision="20260430_0118",
        down_revision="20260425_0117",
        module="app.migrations.versions.v20260430_0118_auth_event_log",
    ),
    # Top-down Phase 1 — macro_outlook table (FRED + FOMC SEP + GDPNow + SPF + CBO + derived YC).
    Migration(
        revision="20260502_0119",
        down_revision="20260430_0118",
        module="app.migrations.versions.v20260502_0119_macro_outlook",
    ),
    # Top-down Phase 2 — industry_outlook + industry_outlook_run_log tables (Haiku-synthesized GICS industry views).
    Migration(
        revision="20260512_0120",
        down_revision="20260502_0119",
        module="app.migrations.versions.v20260512_0120_industry_outlook",
    ),
    # Top-down Phase 2 — analyst_research.industry column for the active-industries selector.
    Migration(
        revision="20260513_0120a",
        down_revision="20260512_0120",
        module="app.migrations.versions.v20260513_0120a_analyst_research_industry",
    ),
    # Top-down Phase 4 — sector_strategy table (deterministic compositor + Haiku narrative per GICS sector).
    Migration(
        revision="20260601_0121",
        down_revision="20260513_0120a",
        module="app.migrations.versions.v20260601_0121_sector_strategy",
    ),
    # Top-down Phase 5 — theme_cascade + theme_industry_impact tables (Sonnet-derived themes + edges).
    Migration(
        revision="20260615_0122",
        down_revision="20260601_0121",
        module="app.migrations.versions.v20260615_0122_theme_cascade",
    ),
    # News pipeline Phase A — news_articles_raw table (multi-source dedupe-keyed ingestion).
    Migration(
        revision="20260520_0123",
        down_revision="20260615_0122",
        module="app.migrations.versions.v20260520_0123_news_articles_raw",
    ),
    # News pipeline Phase B — news_events table (Haiku classification output).
    Migration(
        revision="20260527_0124",
        down_revision="20260520_0123",
        module="app.migrations.versions.v20260527_0124_news_events",
    ),
    # News pipeline Phase B — news_event_symbol_link table (direct/adjacent/sector_wide fanout).
    Migration(
        revision="20260528_0125",
        down_revision="20260527_0124",
        module="app.migrations.versions.v20260528_0125_news_event_symbol_link",
    ),
    # Beta launch Phase 3 — trial-warning stage tracking + onboarding-reminder timestamp.
    Migration(
        revision="20260504_0126",
        down_revision="20260528_0125",
        module="app.migrations.versions.v20260504_0126_trial_email_stage",
    ),
    # Pre-beta legal review B2 — email_optout flag for CAN-SPAM unsubscribe.
    Migration(
        revision="20260504_0127",
        down_revision="20260504_0126",
        module="app.migrations.versions.v20260504_0127_email_optout",
    ),
    # Damodaran-aligned DCF — daily-computed implied equity risk premium.
    Migration(
        revision="20260504_0128",
        down_revision="20260504_0127",
        module="app.migrations.versions.v20260504_0128_equity_risk_premium",
    ),
    # Damodaran-aligned DCF — per-symbol levered beta from market data.
    Migration(
        revision="20260504_0129",
        down_revision="20260504_0128",
        module="app.migrations.versions.v20260504_0129_symbol_beta",
    ),
    # Phase Q8d (2026-05-13) — forward-PE backtest table. Stores
    # periodic Haiku-judge scores comparing each LA run's chosen
    # forward_pe.multiple against the realized forward PE N days
    # post-run. Surfaces accuracy aggregates + worst offenders on
    # the founder dashboard.
    Migration(
        revision="20260513_0130",
        down_revision="20260504_0129",
        module="app.migrations.versions.v20260513_0130_forward_pe_backtest_runs",
    ),
    # 2026-05-16 — add altman_z column to forensic_signals. Card on
    # the Quality tab had been showing "—" for every symbol because
    # the column didn't exist. Engine populates it via the new
    # compute_altman_z() helper.
    Migration(
        revision="20260516_0131",
        down_revision="20260513_0130",
        module="app.migrations.versions.v20260516_0131_forensic_altman_z",
    ),
    # 2026-05-17: backfill onboarding_done=TRUE so the retired
    # /onboarding wizard doesn't re-fire for users with mid-flight state.
    Migration(
        revision="20260517_0132",
        down_revision="20260516_0131",
        module="app.migrations.versions.v20260517_0132_onboarding_done_backfill",
    ),
    # Macro overlay — macro_panel + macro_regime + geopolitics_state tables.
    Migration(
        revision="20260518_0133",
        down_revision="20260517_0132",
        module="app.migrations.versions.v20260518_0133_macro_panel",
    ),
    # Global macro · PR 3 — add region column to macro_panel.
    Migration(
        revision="20260519_0134",
        down_revision="20260518_0133",
        module="app.migrations.versions.v20260519_0134_macro_panel_region",
    ),
    # News/macro Phase 2 — regional ETF flow proxy.
    Migration(
        revision="20260520_0135",
        down_revision="20260519_0134",
        module="app.migrations.versions.v20260520_0135_regional_flow_proxy",
    ),
    # News/macro Phase 4 — policy statements (central-bank speeches NLP).
    Migration(
        revision="20260521_0136",
        down_revision="20260520_0135",
        module="app.migrations.versions.v20260521_0136_policy_statements",
    ),
    # Symbol resolver — alias cache.
    Migration(
        revision="20260522_0137",
        down_revision="20260521_0136",
        module="app.migrations.versions.v20260522_0137_symbol_alias",
    ),
    # Idempotency-key cache for retriable POSTs.
    Migration(
        revision="20260518_0138",
        down_revision="20260522_0137",
        module="app.migrations.versions.v20260518_0138_idempotency_cache",
    ),
    # Insight tracking columns (viewed_at, acted_on, reaction) for the
    # Updates engagement loop.
    Migration(
        revision="20260518_0139",
        down_revision="20260518_0138",
        module="app.migrations.versions.v20260518_0139_insight_tracking",
    ),
    # Deep-research UX Phase B (2026-05-20) — per-run stage tracker for
    # the Lead Analyst loop. Powers the stage-by-stage checklist in the
    # AnalysisProgressPanel.
    Migration(
        revision="20260520_0140",
        down_revision="20260518_0139",
        module="app.migrations.versions.v20260520_0140_analyst_run_progress",
    ),
    # Deep-research UX Phase C.1 (2026-05-20) — in-app notification
    # stream. Lets the user navigate away during a long LA run and
    # see "Your AAPL analysis is ready" when they come back.
    Migration(
        revision="20260520_0141",
        down_revision="20260520_0140",
        module="app.migrations.versions.v20260520_0141_user_notifications",
    ),
    # D7 (2026-05-20) — capture Polygon's publisher.name, insights[],
    # keywords[] in a new polygon_metadata column. Unblocks publisher-
    # tier scoring + the news_summarizer feeding the LA briefing.
    Migration(
        revision="20260520_0142",
        down_revision="20260520_0141",
        module="app.migrations.versions.v20260520_0142_news_polygon_metadata",
    ),
    # D4 + gate-rollout (2026-05-21) — telemetry table capturing every
    # LA finalize_report consensus-delta gate fire (and future gates).
    # Lets us measure fire rate, recovery rate, and tune thresholds
    # from real LA behavior before flipping the gate universe-wide.
    Migration(
        revision="20260521_0143",
        down_revision="20260520_0142",
        module="app.migrations.versions.v20260521_0143_analyst_gate_telemetry",
    ),
    # D6 V2 (2026-05-21) — overlay table tracking news-confirmed
    # supersession of filing risks. effective_weight in the LA briefing
    # becomes freshness_score (V1, age-based) × overlay_weight (V2,
    # news-based). One row per (symbol, item_kind, category, title,
    # filing_as_of); upserted by risk_validity_engine.refresh_symbol.
    Migration(
        revision="20260521_0144",
        down_revision="20260521_0143",
        module="app.migrations.versions.v20260521_0144_risk_validity_overlay",
    ),
    # T1 news coverage upgrade (2026-05-21) — add publisher_domain so
    # GDELT + Google News article rows can carry their underlying source
    # (reuters.com / bloomberg.com / apnews.com / wsj.com / ft.com) and
    # the credibility classifier can promote them to Tier 1 instead of
    # bucketing them under the aggregator name as Tier 0 unknown.
    Migration(
        revision="20260521_0145",
        down_revision="20260521_0144",
        module="app.migrations.versions.v20260521_0145_news_publisher_domain",
    ),
    # Screener (2026-05-23) — row_kind separates factor rows from
    # _quick_profile_enrich stubs (A2); peg/roic/eps_growth let the NL
    # screener filter literal GARP thresholds instead of factor proxies (B).
    Migration(
        revision="20260523_0146",
        down_revision="20260521_0145",
        module="app.migrations.versions.v20260523_0146_screen_results_garp_cols",
    ),
    # Reanalysis manual-gate queue (2026-05-24) — event-driven + net-new
    # eligible crons enqueue candidates here for human approval instead of
    # auto-running the Lead Analyst (cost control).
    Migration(
        revision="20260524_0147",
        down_revision="20260523_0146",
        module="app.migrations.versions.v20260524_0147_reanalysis_queue",
    ),
    # Phase 3 — external independent-data engines (regulatory + alt-demand)
    # entity map + cached signal tables (2026-05-24).
    Migration(
        revision="20260524_0148",
        down_revision="20260524_0147",
        module="app.migrations.versions.v20260524_0148_symbol_entity_map",
    ),
    Migration(
        revision="20260524_0149",
        down_revision="20260524_0148",
        module="app.migrations.versions.v20260524_0149_regulatory_signals",
    ),
    Migration(
        revision="20260524_0150",
        down_revision="20260524_0149",
        module="app.migrations.versions.v20260524_0150_alt_demand_signals",
    ),
    # Realized forward-return outcomes per verdict (measurement backbone).
    Migration(
        revision="20260525_0151",
        down_revision="20260524_0150",
        module="app.migrations.versions.v20260525_0151_verdict_outcomes",
    ),
    # Funnel channel snapshots — per-channel realized-return attribution.
    Migration(
        revision="20260525_0152",
        down_revision="20260525_0151",
        module="app.migrations.versions.v20260525_0152_candidate_channels",
    ),
    # Per-call LLM usage ledger — single source of truth for Anthropic spend
    # (pipeline jobs, narratives, planner, chat were previously untracked).
    Migration(
        revision="20260526_0153",
        down_revision="20260525_0152",
        module="app.migrations.versions.v20260526_0153_llm_usage",
    ),
    # Cross-process L2 cache for goal_alignment Haiku scores — stops the
    # per-process in-memory cache from re-scoring on every Opportunities load.
    Migration(
        revision="20260526_0154",
        down_revision="20260526_0153",
        module="app.migrations.versions.v20260526_0154_goal_alignment_cache",
    ),
    # B2 — cached clinical-trial pipeline signal (ClinicalTrials.gov v2).
    # For pharma/biotech the clinical pipeline IS the valuation; Phase 3
    # readouts and PDUFA dates are the largest catalysts. Sector-gated upstream.
    Migration(
        revision="20260528_0155",
        down_revision="20260526_0154",
        module="app.migrations.versions.v20260528_0155_clinical_trial_signals",
    ),
    # B1.a — short-seller report tracker. Hindenburg / Muddy Waters /
    # Kerrisdale / Bear Cave / Friendly Bear and similar publish openly.
    # Pre-1.a there was no infrastructure to catch these reports — the
    # highest-variance free signal currently buildable.
    Migration(
        revision="20260528_0156",
        down_revision="20260528_0155",
        module="app.migrations.versions.v20260528_0156_short_seller_reports",
    ),
    # B1.c — PDUFA calendar. Pairs with B2's clinical_trial_signals to
    # complete the pharma catalyst picture: CT.gov = active studies,
    # PDUFA = pending FDA decisions on already-filed NDAs/BLAs.
    Migration(
        revision="20260528_0157",
        down_revision="20260528_0156",
        module="app.migrations.versions.v20260528_0157_pdufa_calendar",
    ),
    # B2.a — Schedule 13D / 13D-A activist filings monitoring. EDGAR daily
    # search → match issuer CIK → ticker. Activist campaigns are catalysts
    # and the hit rate is asymmetric (activists pick targets carefully).
    Migration(
        revision="20260528_0158",
        down_revision="20260528_0157",
        module="app.migrations.versions.v20260528_0158_activist_filings",
    ),
    # B2.b — DEF 14A proxy governance signals (board composition, exec comp,
    # voting record, anti-takeover provisions). Haiku-extracted from the
    # most recent annual proxy statement; pre-fraud red flags hide here.
    Migration(
        revision="20260528_0159",
        down_revision="20260528_0158",
        module="app.migrations.versions.v20260528_0159_proxy_governance",
    ),
    # B3.b — energy macro signals (Baker Hughes North America rig count + EIA
    # weekly petroleum status + OPEC press releases). Single global row per
    # (region, run_ts); sector-gated downstream at the briefing layer so only
    # energy-sector names see the `### ENERGY MARKET CONDITIONS` block.
    Migration(
        revision="20260528_0160",
        down_revision="20260528_0159",
        module="app.migrations.versions.v20260528_0160_energy_macro_signals",
    ),
    # B3.a — guidance consistency / over-promise track record. For each
    # symbol, joins forward_guidance from earnings_transcript_signals to the
    # subsequent quarter's earnings_actuals to detect chronic over-promise
    # vs sandbag patterns.
    Migration(
        revision="20260528_0161",
        down_revision="20260528_0160",
        module="app.migrations.versions.v20260528_0161_guidance_consistency",
    ),
    # B3.c Phase 1 — `full_text` column on news_articles_raw, populated
    # by the trafilatura-backed article_extractor_engine for rows where
    # body_excerpt is too short for the LA briefing block.
    Migration(
        revision="20260528_0162",
        down_revision="20260528_0161",
        module="app.migrations.versions.v20260528_0162_news_articles_full_text",
    ),
    # Phase 1 — per-symbol event-study reaction priors (how the stock has
    # historically reacted, market-adjusted, to each catalyst type). Read by
    # the LA's ## HISTORICAL CATALYST REACTIONS briefing block.
    Migration(
        revision="20260530_0163",
        down_revision="20260528_0162",
        module="app.migrations.versions.v20260530_0163_reaction_priors",
    ),
    # Cached company business descriptions (FMP /stable/profile) — read by
    # company_profile.fetch_company_profile, surfaced in the Opportunity-card
    # "what is this company" hover explainer.
    Migration(
        revision="20260601_0164",
        down_revision="20260530_0163",
        module="app.migrations.versions.v20260601_0164_company_profiles",
    ),
    Migration(
        revision="20260605_0165",
        down_revision="20260601_0164",
        module="app.migrations.versions.v20260605_0165_saved_analyses",
    ),
    Migration(
        revision="20260607_0166",
        down_revision="20260605_0165",
        module="app.migrations.versions.v20260607_0166_research_workspaces",
    ),
    Migration(
        revision="20260607_0167",
        down_revision="20260607_0166",
        module="app.migrations.versions.v20260607_0167_email_log",
    ),
    Migration(
        revision="20260607_0168",
        down_revision="20260607_0167",
        module="app.migrations.versions.v20260607_0168_user_api_keys",
    ),
    Migration(
        revision="20260607_0169",
        down_revision="20260607_0168",
        module="app.migrations.versions.v20260607_0169_options_flow_sentiment",
    ),
    Migration(
        revision="20260608_0170",
        down_revision="20260607_0169",
        module="app.migrations.versions.v20260608_0170_valuation_edits",
    ),
    Migration(
        revision="20260608_0171",
        down_revision="20260608_0170",
        module="app.migrations.versions.v20260608_0171_workspace_research_plan",
    ),
    Migration(
        revision="20260609_0165",
        down_revision="20260608_0171",
        module="app.migrations.versions.v20260609_0165_morning_brief",
    ),
    Migration(
        revision="20260609_0172",
        down_revision="20260609_0165",
        module="app.migrations.versions.v20260609_0172_ipo_calendar",
    ),
    Migration(
        revision="20260609_0173",
        down_revision="20260609_0172",
        module="app.migrations.versions.v20260609_0173_ipo_prospectus",
    ),
    Migration(
        revision="20260609_0174",
        down_revision="20260609_0173",
        module="app.migrations.versions.v20260609_0174_ipo_research",
    ),
    Migration(
        revision="20260609_0175",
        down_revision="20260609_0174",
        module="app.migrations.versions.v20260609_0175_ipo_watchlist",
    ),
    Migration(
        revision="20260610_0176",
        down_revision="20260609_0175",
        module="app.migrations.versions.v20260610_0176_fix_positions_unique_constraint",
    ),
    Migration(
        revision="20260613_0177",
        down_revision="20260610_0176",
        module="app.migrations.versions.v20260613_0177_chat_messages_sources",
    ),
    Migration(
        revision="20260613_0178",
        down_revision="20260613_0177",
        module="app.migrations.versions.v20260613_0178_add_roic_terminal_margin",
    ),
    Migration(
        revision="20260614_0179",
        down_revision="20260613_0178",
        module="app.migrations.versions.v20260614_0179_daily_brief_synthesis",
    ),
    Migration(
        revision="20260616_0180",
        down_revision="20260614_0179",
        module="app.migrations.versions.v20260616_0180_seed_openai_ipo_watchlist",
    ),
    Migration(
        revision="20260616_0181",
        down_revision="20260616_0180",
        module="app.migrations.versions.v20260616_0181_superinvestor",
    ),
    Migration(
        revision="20260616_0182",
        down_revision="20260616_0181",
        module="app.migrations.versions.v20260616_0182_supply_chain_edges",
    ),
    Migration(
        revision="20260616_0183",
        down_revision="20260616_0182",
        module="app.migrations.versions.v20260616_0183_market_price_ohlc",
    ),
    Migration(
        revision="20260616_0184",
        down_revision="20260616_0183",
        module="app.migrations.versions.v20260616_0184_fund_flow_signals",
    ),
    Migration(
        revision="20260617_0185",
        down_revision="20260616_0184",
        module="app.migrations.versions.v20260617_0185_notify_prefs",
    ),
    Migration(
        revision="20260617_0186",
        down_revision="20260617_0185",
        module="app.migrations.versions.v20260617_0186_equity_grants",
    ),
    Migration(
        revision="20260618_0187",
        down_revision="20260617_0186",
        module="app.migrations.versions.v20260618_0187_user_push_tokens",
    ),
    Migration(
        revision="20260625_0188",
        down_revision="20260618_0187",
        module="app.migrations.versions.v20260625_0188_examined_conviction",
    ),
    Migration(
        revision="20260627_0189",
        down_revision="20260625_0188",
        module="app.migrations.versions.v20260627_0189_macro_history",
    ),
    Migration(
        revision="20260627_0190",
        down_revision="20260627_0189",
        module="app.migrations.versions.v20260627_0190_macro_regime_outcomes",
    ),
    Migration(
        revision="20260627_0191",
        down_revision="20260627_0190",
        module="app.migrations.versions.v20260627_0191_macro_valuation_anchors",
    ),
    Migration(
        revision="20260627_0192",
        down_revision="20260627_0191",
        module="app.migrations.versions.v20260627_0192_macro_view",
    ),
    Migration(
        revision="20260627_0193",
        down_revision="20260627_0192",
        module="app.migrations.versions.v20260627_0193_examined_conviction_allocation",
    ),
    Migration(
        revision="20260627_0194",
        down_revision="20260627_0193",
        module="app.migrations.versions.v20260627_0194_macro_sensitivities",
    ),
    Migration(
        revision="20260627_0195",
        down_revision="20260627_0194",
        module="app.migrations.versions.v20260627_0195_macro_froth",
    ),
    Migration(
        revision="20260627_0196",
        down_revision="20260627_0195",
        module="app.migrations.versions.v20260627_0196_macro_tail_risk",
    ),
    Migration(
        revision="20260628_0197",
        down_revision="20260627_0196",
        module="app.migrations.versions.v20260628_0197_industry_outlook_balance",
    ),
    Migration(
        revision="20260628_0198",
        down_revision="20260628_0197",
        module="app.migrations.versions.v20260628_0198_industry_demand_composition",
    ),
    Migration(
        revision="20260628_0199",
        down_revision="20260628_0198",
        module="app.migrations.versions.v20260628_0199_industry_margin_composition",
    ),
    Migration(
        revision="20260629_0200",
        down_revision="20260628_0199",
        module="app.migrations.versions.v20260629_0200_agent_run_progress",
    ),
    Migration(
        revision="20260629_0201",
        down_revision="20260629_0200",
        module="app.migrations.versions.v20260629_0201_portfolio_reviews",
    ),
    Migration(
        revision="20260629_0202",
        down_revision="20260629_0201",
        module="app.migrations.versions.v20260629_0202_chat_steering_signals",
    ),
    Migration(
        revision="20260629_0203",
        down_revision="20260629_0202",
        module="app.migrations.versions.v20260629_0203_market_reads",
    ),
    Migration(
        revision="20260629_0204",
        down_revision="20260629_0203",
        module="app.migrations.versions.v20260629_0204_deploy_reviews",
    ),
    Migration(
        revision="20260629_0205",
        down_revision="20260629_0204",
        module="app.migrations.versions.v20260629_0205_portfolio_analytics_snapshot",
    ),
    Migration(
        revision="20260630_0206",
        down_revision="20260629_0205",
        module="app.migrations.versions.v20260630_0206_llm_provider_config",
    ),
    Migration(
        revision="20260701_0207",
        down_revision="20260630_0206",
        module="app.migrations.versions.v20260701_0207_forensic_v2_metadata",
    ),
    Migration(
        revision="20260702_0208",
        down_revision="20260701_0207",
        module="app.migrations.versions.v20260702_0208_app_user_activity",
    ),
    Migration(
        revision="20260702_0209",
        down_revision="20260702_0208",
        module="app.migrations.versions.v20260702_0209_forecast_ledger",
    ),
    Migration(
        revision="20260703_0210",
        down_revision="20260702_0209",
        module="app.migrations.versions.v20260703_0210_base_rate_cohorts",
    ),
    Migration(
        revision="20260703_0211",
        down_revision="20260703_0210",
        module="app.migrations.versions.v20260703_0211_implied_expectations",
    ),
    Migration(
        revision="20260703_0212",
        down_revision="20260703_0211",
        module="app.migrations.versions.v20260703_0212_forecast_distributions",
    ),
    Migration(
        revision="20260703_0213",
        down_revision="20260703_0212",
        module="app.migrations.versions.v20260703_0213_evidence_packs",
    ),
    Migration(
        revision="20260703_0214",
        down_revision="20260703_0213",
        module="app.migrations.versions.v20260703_0214_evidence_claims",
    ),
    Migration(
        revision="20260703_0215",
        down_revision="20260703_0214",
        module="app.migrations.versions.v20260703_0215_forecast_seat_outputs",
    ),
    Migration(
        revision="20260703_0216",
        down_revision="20260703_0215",
        module="app.migrations.versions.v20260703_0216_expectations_calibration_state",
    ),
    Migration(
        revision="20260704_0217",
        down_revision="20260703_0216",
        module="app.migrations.versions.v20260704_0217_pit_engine_runs",
    ),
    Migration(
        revision="20260704_0218",
        down_revision="20260704_0217",
        module="app.migrations.versions.v20260704_0218_expectations_monitor_runs",
    ),
    Migration(
        revision="20260704_0219",
        down_revision="20260704_0218",
        module="app.migrations.versions.v20260704_0219_scenario_triggers",
    ),
    Migration(
        revision="20260704_0220",
        down_revision="20260704_0219",
        module="app.migrations.versions.v20260704_0220_examined_conviction_revisit_struct",
    ),
    Migration(
        revision="20260704_0221",
        down_revision="20260704_0220",
        module="app.migrations.versions.v20260704_0221_belief_updates",
    ),
    Migration(
        revision="20260705_0222",
        down_revision="20260704_0221",
        module="app.migrations.versions.v20260705_0222_earnings_revenue_vintages",
    ),
    Migration(
        revision="20260710_0223",
        down_revision="20260705_0222",
        module="app.migrations.versions.v20260710_0223_research_artifacts",
    ),
    Migration(
        revision="20260713_0224",
        down_revision="20260710_0223",
        module="app.migrations.versions.v20260713_0224_v4_assumption_packets",
    ),
    Migration(
        revision="20260714_0225",
        down_revision="20260713_0224",
        module="app.migrations.versions.v20260714_0225_company_segment_financials",
    ),
    Migration(
        revision="20260715_0226",
        down_revision="20260714_0225",
        module="app.migrations.versions.v20260715_0226_macro_factor_tilt",
    ),
    Migration(
        revision="20260723_0227",
        down_revision="20260715_0226",
        module="app.migrations.versions.v20260723_0227_tool_api_usage",
    ),
    Migration(
        revision="20260724_0228",
        down_revision="20260723_0227",
        module="app.migrations.versions.v20260724_0228_analyst_tables_ddl",
    ),
    Migration(
        revision="20260729_0229",
        down_revision="20260724_0228",
        module="app.migrations.versions.v20260729_0229_theme_exposure",
    ),
    Migration(
        revision="20260730_0230",
        down_revision="20260729_0229",
        module="app.migrations.versions.v20260730_0230_calibration_benchmark_relative",
    ),
    Migration(
        revision="20260730_0231",
        down_revision="20260730_0230",
        module="app.migrations.versions.v20260730_0231_conviction_calibration_map",
    ),
    Migration(
        revision="20260730_0232",
        down_revision="20260730_0231",
        module="app.migrations.versions.v20260730_0232_consensus_independence",
    ),
    Migration(
        revision="20260730_0233",
        down_revision="20260730_0232",
        module="app.migrations.versions.v20260730_0233_backfill_demo_user_flag",
    ),
    Migration(
        revision="20260731_0234",
        down_revision="20260730_0233",
        module="app.migrations.versions.v20260731_0234_ledger_scope",
    ),
    # MERGE 2026-08-02 — `claude/measurement-remediation` branched at
    # 20260730_0232 and allocated 0233/0234 in parallel with main, so both sides
    # claimed the same sequence numbers off the same parent. The REVISION STRINGS
    # do not collide (20260730_0233 vs 20260801_0233), and `run_migrations` walks
    # this list in order and skips by revision string — `down_revision` is
    # documentation, never consulted. So the fix is to re-parent the first
    # migration below onto main's tail rather than renumber anything: renaming a
    # revision would orphan it in any database that already applied it.
    Migration(
        revision="20260801_0233",
        down_revision="20260731_0234",   # was 20260730_0232 — re-chained at merge
        module="app.migrations.versions.v20260801_0233_market_price_close_tr",
    ),
    Migration(
        revision="20260802_0234",
        down_revision="20260801_0233",
        module="app.migrations.versions.v20260802_0234_score_calibration_history",
    ),
    Migration(
        revision="20260802_0235",
        down_revision="20260802_0234",
        module="app.migrations.versions.v20260802_0235_paper_book_daily_marks",
    ),
    Migration(
        revision="20260802_0236",
        down_revision="20260802_0235",
        module="app.migrations.versions.v20260802_0236_spac_trust_events",
    ),
    Migration(
        revision="20260802_0237",
        down_revision="20260802_0236",
        module="app.migrations.versions.v20260802_0237_job_run_log",
    ),
    Migration(
        revision="20260803_0238",
        down_revision="20260802_0237",
        module="app.migrations.versions.v20260803_0238_regime_dimensions",
    ),
    Migration(
        revision="20260804_0239",
        down_revision="20260803_0238",
        module="app.migrations.versions.v20260804_0239_fund_account_independent_foundation",
    ),
    Migration(
        revision="20260804_0240",
        down_revision="20260804_0239",
        module="app.migrations.versions.v20260804_0240_fund_scenario_results",
    ),
    Migration(
        revision="20260805_0241",
        down_revision="20260804_0240",
        module="app.migrations.versions.v20260805_0241_macro_country_tables",
    ),
    Migration(
        revision="20260805_0242",
        down_revision="20260805_0241",
        module="app.migrations.versions.v20260805_0242_macro_cycle_state",
    ),
    Migration(
        revision="20260805_0243",
        down_revision="20260805_0242",
        module="app.migrations.versions.v20260805_0243_macro_expectations",
    ),
    Migration(
        revision="20260805_0244",
        down_revision="20260805_0243",
        module="app.migrations.versions.v20260805_0244_macro_prob_claims",
    ),
    Migration(
        revision="20260806_0245",
        down_revision="20260805_0244",
        module="app.migrations.versions.v20260806_0245_macro_actors",
    ),
    Migration(
        revision="20260806_0246",
        down_revision="20260806_0245",
        module="app.migrations.versions.v20260806_0246_macro_state_acceptance",
    ),
    Migration(
        revision="20260806_0247",
        down_revision="20260806_0246",
        module="app.migrations.versions.v20260806_0247_macro_allocator_snapshot",
    ),
    Migration(
        revision="20260806_0248",
        down_revision="20260806_0247",
        module="app.migrations.versions.v20260806_0248_macro_vintage_manifests",
    ),
    Migration(
        revision="20260806_0249",
        down_revision="20260806_0248",
        module="app.migrations.versions.v20260806_0249_fund_market_price_manifests",
    ),
    Migration(
        revision="20260806_0250",
        down_revision="20260806_0249",
        module="app.migrations.versions.v20260806_0250_fund_raw_source_archives",
    ),
    Migration(
        revision="20260822_0251",
        down_revision="20260806_0250",
        module="app.migrations.versions.v20260822_0251_prediction_band_provenance",
    ),
    Migration(
        revision="20260823_0252",
        down_revision="20260822_0251",
        module="app.migrations.versions.v20260823_0252_pfic_foundation",
    ),
    Migration(
        revision="20260823_0253",
        down_revision="20260823_0252",
        module="app.migrations.versions.v20260823_0253_pfic_lead",
    ),
    Migration(
        revision="20260823_0254",
        down_revision="20260823_0253",
        module="app.migrations.versions.v20260823_0254_workbench",
    ),
    Migration(
        revision="20260824_0255",
        down_revision="20260823_0254",
        module="app.migrations.versions.v20260824_0255_century_returns",
    ),
    Migration(
        revision="20260824_0256",
        down_revision="20260824_0255",
        module="app.migrations.versions.v20260824_0256_transition_plan",
    ),
    Migration(
        revision="20260824_0257",
        down_revision="20260824_0256",
        module="app.migrations.versions.v20260824_0257_strategy_lab",
    ),
    Migration(
        revision="20260824_0258",
        down_revision="20260824_0257",
        module="app.migrations.versions.v20260824_0258_lab_shelf",
    ),
    Migration(
        revision="20260824_0259",
        down_revision="20260824_0258",
        module="app.migrations.versions.v20260824_0259_fx_rates_daily",
    ),
    Migration(
        revision="20260827_0260",
        down_revision="20260824_0259",
        module="app.migrations.versions.v20260827_0260_methodology_family_and_basis",
    ),
    Migration(
        revision="20260827_0261",
        down_revision="20260827_0260",
        module="app.migrations.versions.v20260827_0261_forecast_assumptions",
    ),
    Migration(
        revision="20260828_0262",
        down_revision="20260827_0261",
        module="app.migrations.versions.v20260828_0262_forecast_assumptions_position",
    ),
    Migration(
        revision="20260829_0263",
        down_revision="20260828_0262",
        module="app.migrations.versions.v20260829_0263_expectations_narration",
    ),
    Migration(
        revision="20260829_0264",
        down_revision="20260829_0263",
        module="app.migrations.versions.v20260829_0264_view_basis",
    ),
    Migration(
        revision="20260829_0265",
        down_revision="20260829_0264",
        module="app.migrations.versions.v20260829_0265_required_growth_pctile",
    ),
    Migration(
        revision="20260830_0266",
        down_revision="20260829_0265",
        module="app.migrations.versions.v20260830_0266_expectations_case_layer",
    ),
    Migration(
        revision="20260831_0267",
        down_revision="20260830_0266",
        module="app.migrations.versions.v20260831_0267_consulted_decisions",
    ),
    Migration(
        revision="20260831_0268",
        down_revision="20260831_0267",
        module="app.migrations.versions.v20260831_0268_conviction_context",
    ),
    Migration(
        revision="20260906_0269",
        down_revision="20260831_0268",
        module="app.migrations.versions.v20260906_0269_driver_models",
    ),
    Migration(
        revision="20260906_0270",
        down_revision="20260906_0269",
        module="app.migrations.versions.v20260906_0270_driver_kpi_cadence",
    ),
    Migration(
        revision="20260906_0271",
        down_revision="20260906_0270",
        module="app.migrations.versions.v20260906_0271_driver_kpi_rekey",
    ),
    Migration(
        revision="20260906_0272",
        down_revision="20260906_0271",
        module="app.migrations.versions.v20260906_0272_driver_source_docs",
    ),
    Migration(
        revision="20260906_0273",
        down_revision="20260906_0272",
        module="app.migrations.versions.v20260906_0273_conviction_drivers",
    ),
    Migration(
        revision="20260906_0274",
        down_revision="20260906_0273",
        module="app.migrations.versions.v20260906_0274_driver_claim_tags",
    ),
    Migration(
        revision="20260906_0275",
        down_revision="20260906_0274",
        module="app.migrations.versions.v20260906_0275_driver_cases",
    ),
    Migration(
        revision="20260906_0276",
        down_revision="20260906_0275",
        module="app.migrations.versions.v20260906_0276_driver_stated_kpis",
    ),
    Migration(
        revision="20260907_0277",
        down_revision="20260906_0276",
        module="app.migrations.versions.v20260907_0277_driver_filing_events",
    ),
    Migration(
        revision="20260908_0278",
        down_revision="20260907_0277",
        module="app.migrations.versions.v20260908_0278_driver_cross_entity_claims",
    ),
    Migration(
        revision="20260908_0279",
        down_revision="20260908_0278",
        module="app.migrations.versions.v20260908_0279_watch_series",
    ),
    Migration(
        revision="20260908_0280",
        down_revision="20260908_0279",
        module="app.migrations.versions.v20260908_0280_driver_vendor_claims",
    ),
    Migration(
        revision="20260910_0281",
        down_revision="20260908_0280",
        module="app.migrations.versions.v20260910_0281_ips_single_name_limit",
    ),
    Migration(
        revision="20260911_0282",
        down_revision="20260910_0281",
        module="app.migrations.versions.v20260911_0282_driver_read_ledger",
    ),
    Migration(
        revision="v20260912_0283",
        down_revision="v20260911_0282",
        module="app.migrations.versions.v20260912_0283_revisit_relative_to_bar",
    ),
    Migration(
        revision="v20260913_0284",
        down_revision="v20260912_0283",
        module="app.migrations.versions.v20260913_0284_driver_read_audits",
    ),
    Migration(
        revision="v20260913_0285",
        down_revision="v20260913_0284",
        module="app.migrations.versions.v20260913_0285_read_audit_critic",
    ),
    Migration(
        revision="v20260913_0286",
        down_revision="v20260913_0285",
        module="app.migrations.versions.v20260913_0286_driver_fade_priors",
    ),
    Migration(
        revision="v20260915_0287",
        down_revision="v20260913_0286",
        module="app.migrations.versions.v20260915_0287_driver_integrity_messages",
    ),
    Migration(
        revision="v20260915_0288",
        down_revision="v20260915_0287",
        module="app.migrations.versions.v20260915_0288_driver_integrity_slack",
    ),
    Migration(
        revision="v20260917_0289",
        down_revision="v20260915_0288",
        module="app.migrations.versions.v20260917_0289_analysis_forecast_ledger",
    ),
    Migration(
        revision="v20260918_0290",
        down_revision="v20260917_0289",
        module="app.migrations.versions.v20260918_0290_driver_operator_actions",
    ),
    Migration(
        revision="v20260921_0291",
        down_revision="v20260918_0290",
        module="app.migrations.versions.v20260921_0291_ideas_engine_v2",
    ),
    Migration(
        revision="v20260926_0292",
        down_revision="v20260921_0291",
        module="app.migrations.versions.v20260926_0292_read_ledger_claim_mode",
    ),
    Migration(
        revision="v20260926_0293",
        down_revision="v20260926_0292",
        module="app.migrations.versions.v20260926_0293_transition_decision_lifecycle",
    ),
    Migration(
        revision="v20261001_0294",
        down_revision="v20260926_0293",
        module="app.migrations.versions.v20261001_0294_concurrent_decisions",
    ),
    Migration(
        revision="v20261006_0295",
        down_revision="v20261001_0294",
        module="app.migrations.versions.v20261006_0295_advised_review_workspace",
    ),
    Migration(
        revision="v20261109_0296",
        down_revision="v20261006_0295",
        module="app.migrations.versions.v20261109_0296_retire_digest_email",
    ),
]


def _ensure_migration_table(engine: Engine) -> None:
    ts_type = "TEXT" if engine.dialect.name == "sqlite" else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if engine.dialect.name == "sqlite" else "now()"
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    revision TEXT PRIMARY KEY,
                    applied_at {ts_type} NOT NULL DEFAULT {now_expr}
                )
                """
            )
        )


def _applied_revisions(engine: Engine) -> set[str]:
    _ensure_migration_table(engine)
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            col_rows = conn.execute(text("PRAGMA table_info(schema_migrations)")).all()
            cols = {str(r[1]) for r in col_rows}
        else:
            col_rows = conn.execute(
                text(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema='public' AND table_name='schema_migrations'
                    """
                )
            ).all()
            cols = {str(r[0]) for r in col_rows}
        col = "revision" if "revision" in cols else ("version" if "version" in cols else "revision")
        rows = conn.execute(text(f"SELECT {col} FROM schema_migrations")).all()
    return {str(r[0]) for r in rows}


def _migration_revision_col(engine: Engine) -> str:
    _ensure_migration_table(engine)
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            col_rows = conn.execute(text("PRAGMA table_info(schema_migrations)")).all()
            cols = {str(r[1]) for r in col_rows}
        else:
            col_rows = conn.execute(
                text(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema='public' AND table_name='schema_migrations'
                    """
                )
            ).all()
            cols = {str(r[0]) for r in col_rows}
    return "revision" if "revision" in cols else "version"


def run_migrations(engine: Engine | None = None) -> list[str]:
    eng = engine or get_engine()
    applied = _applied_revisions(eng)
    revision_col = _migration_revision_col(eng)
    ran: list[str] = []

    for migration in MIGRATIONS:
        if migration.revision in applied:
            continue

        mod = import_module(migration.module)
        upgrade = getattr(mod, "upgrade", None)
        if not callable(upgrade):
            raise RuntimeError(f"Migration {migration.revision} has no callable upgrade()")

        with eng.begin() as conn:
            try:
                upgrade(conn)
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"Migration {migration.revision} upgrade() failed") from exc
            conn.execute(
                text(f"INSERT INTO schema_migrations ({revision_col}) VALUES (:revision)"),
                {"revision": migration.revision},
            )
        ran.append(migration.revision)

    return ran


def has_table(table_name: str, engine: Engine | None = None) -> bool:
    eng = engine or get_engine()
    if eng.dialect.name == "sqlite":
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:table_name"),
                {"table_name": table_name},
            ).first()
        return bool(row)

    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema='public' AND table_name=:table_name
                LIMIT 1
                """
            ),
            {"table_name": table_name},
        ).first()
    return bool(row)


def require_table(table_name: str, engine: Engine | None = None) -> None:
    if has_table(table_name, engine=engine):
        return
    raise RuntimeError(
        f"Required table '{table_name}' not found. Run migrations before using this feature."
    )
