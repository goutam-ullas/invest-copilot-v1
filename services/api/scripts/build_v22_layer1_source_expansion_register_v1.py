"""Build the V22 L1D7 source-expansion register."""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_source_expansion as policy  # noqa: E402


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
ATLAS_ROOT = DOCS_ROOT / "mechanism-atlas"

DATA_BED_MANIFEST_PATH = (
    ATLAS_ROOT / "v22-layer1-global-data-bed-manifest-2026-08-19.json"
)
QUALITY_REGIME_MAP_PATH = (
    ATLAS_ROOT / "v22-layer1-integrated-quality-regime-map-v1-2026-08-19.json"
)
CANDIDATE_SLATE_PATH = DOCS_ROOT / "v22-candidate-origination-slate-v1-2026-08-19.json"
UCITS_CENSUS_PATH = DOCS_ROOT / "v22-equity-architecture-ucits-census-result-v1-2026-08-19.json"
AVWC_SPYI_REFRESH_PATH = DOCS_ROOT / "v22-avwc-spyi-fidelity-refresh-result-v1-2026-08-19.json"
BNP_NEXT_GATE_PATH = DOCS_ROOT / "v22-bnp-managed-futures-next-gate-status-v1-2026-08-19.json"

OUTPUT_JSON = policy.DEFAULT_REGISTER_PATH
OUTPUT_MD = (
    ATLAS_ROOT / "v22-layer1-l1d7-source-expansion-register-v1-2026-08-19.md"
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {"path": str(path.relative_to(REPO_ROOT)), "sha256": _sha256(path), "role": role}


def _source(
    *,
    source_id: str,
    provider: str,
    source_url: str,
    access_class: str,
    expected_grain: str,
    role: str,
    current_handling: str,
) -> dict[str, str]:
    return {
        "source_id": source_id,
        "provider": provider,
        "source_url": source_url,
        "access_class": access_class,
        "expected_grain": expected_grain,
        "role": role,
        "current_handling": current_handling,
    }


def _gap(
    *,
    gap_id: str,
    priority_rank: int,
    gap_type: str,
    status: str,
    blocked_mechanisms: list[str],
    blocked_regime_labels: list[str],
    blocked_candidate_ids: list[str],
    data_families: list[str],
    source_candidates: list[dict[str, str]],
    minimum_next_artifact: str,
    admitted_role_if_completed: str,
    owner_decision_required: bool,
    blocker_summary: str,
) -> dict[str, Any]:
    return {
        "gap_id": gap_id,
        "priority_rank": priority_rank,
        "gap_type": gap_type,
        "status": status,
        "blocked_mechanisms": blocked_mechanisms,
        "blocked_regime_labels": blocked_regime_labels,
        "blocked_candidate_ids": blocked_candidate_ids,
        "data_families": data_families,
        "source_candidates": source_candidates,
        "minimum_next_artifact": minimum_next_artifact,
        "admitted_role_if_completed": admitted_role_if_completed,
        "prohibited_use": [
            "forecast skill claim without point-in-time evidence",
            "candidate admission",
            "learning-pilot authorization",
            "risk-point selection",
            "allocation",
            "deployment",
            "orders",
            "trades",
        ],
        "owner_decision_required": owner_decision_required,
        "blocker_summary": blocker_summary,
    }


def _build_gaps() -> list[dict[str, Any]]:
    return [
        _gap(
            gap_id="l1d7_ucits_contract_nav_liquidity_binding",
            priority_rank=1,
            gap_type="broker_account_and_issuer_binding",
            status="BROKER_READ_ONLY_AND_RETURN_SOURCE_BINDING_REQUIRED",
            blocked_mechanisms=[
                "mech-global-equity-risk-premium",
                "mech-liquidity-forced-selling-crowding",
            ],
            blocked_regime_labels=[],
            blocked_candidate_ids=["slate-v1-equity-architecture-exact-ucits"],
            data_families=["asset_returns", "liquidity_and_structure"],
            source_candidates=[
                _source(
                    source_id="ibkr_tws_or_gateway_contract_details",
                    provider="Interactive Brokers",
                    source_url="https://www.interactivebrokers.com/docs/tws-api/doc/introduction",
                    access_class="broker_read_only_account",
                    expected_grain="contract_detail",
                    role="read-only conId, exchange, currency and trading-class resolution for SXR8, EXUS, IS3N and ZPRR",
                    current_handling="requires read-only owner account route; no order or account mutation authority",
                ),
                _source(
                    source_id="ibkr_contract_details_reference",
                    provider="Interactive Brokers",
                    source_url="https://interactivebrokers.github.io/tws-api/contract_details.html",
                    access_class="broker_read_only_account",
                    expected_grain="contract_detail_reference",
                    role="contract-detail field semantics for conId, symbol, local symbol, exchange, primary exchange and currency",
                    current_handling="documentation only until account-bound read-only result is produced",
                ),
            ],
            minimum_next_artifact="v22 equity-architecture read-only contract-response and hash-bound return-history receipt",
            admitted_role_if_completed="exact-product data-fitness input for portfolio-utility review after liquidity and return-source checks pass",
            owner_decision_required=False,
            blocker_summary="Rank 2 has a binding-preparation receipt, but cannot move to return testing until broker contract details, hash-bound NAV/total-return histories, liquidity observations and EXUS short-history route are resolved.",
        ),
        _gap(
            gap_id="l1d7_avwc_direct_factor_fidelity",
            priority_rank=2,
            gap_type="issuer_or_vendor_security_fields",
            status="ISSUER_OR_VENDOR_FIELD_ACCESS_REQUIRED",
            blocked_mechanisms=["mech-quality-value-profitability"],
            blocked_regime_labels=[],
            blocked_candidate_ids=["slate-v1-avwc-spyi-qv-fidelity"],
            data_families=["asset_returns", "valuation", "liquidity_and_structure"],
            source_candidates=[
                _source(
                    source_id="avantis_avwc_issuer_page_and_holdings",
                    provider="Avantis Investors",
                    source_url="https://www.avantisinvestors.com/ucitsetf/avantis-global-equity-ucits-etf/",
                    access_class="issuer_public_or_issuer_request",
                    expected_grain="security_holding",
                    role="issuer-level AVWC holdings and any available security country, sector, valuation and profitability fields",
                    current_handling="installed direct field source census confirms public holdings provide identity/weight, carry explicit null country/sector fields and lack security-level valuation/profitability/company-size fields",
                ),
                _source(
                    source_id="avantis_avwc_fact_sheet_characteristics",
                    provider="Avantis Investors",
                    source_url="https://res.avantisinvestors.com/docs/avantis-global-equity-ucits-etf-fact-sheet.pdf",
                    access_class="issuer_public_or_issuer_request",
                    expected_grain="portfolio_level_characteristic",
                    role="portfolio-level market-cap, book/market and profits/book corroboration for AVWC versus benchmark",
                    current_handling="admitted only as portfolio-level corroboration; not a substitute for security-level factor attribution",
                ),
                _source(
                    source_id="msci_factor_index_methodology",
                    provider="MSCI",
                    source_url="https://www.msci.com/indexes/factor-indexes/msci-factor-indexes",
                    access_class="paid_or_specialist_vendor",
                    expected_grain="index_or_security_factor",
                    role="rules and possible factor/valuation reference for quality, value, size and profitability expression checks",
                    current_handling="methodology/source review only unless owner approves paid or licensed data access",
                ),
            ],
            minimum_next_artifact="v22 AVWC issuer/vendor direct factor-field owner data-decision packet or enriched direct-field receipt",
            admitted_role_if_completed="direct holdings-fidelity evidence for portfolio-utility review against SPYI",
            owner_decision_required=True,
            blocker_summary="Candidate-slate rank 3 has a direct field source census installed, but cannot become pilot-ready while AVWC country, sector, valuation, profitability and company-size fidelity are absent or only portfolio-level/overlap-inferred.",
        ),
        _gap(
            gap_id="l1d7_managed_futures_direct_trend_panel",
            priority_rank=3,
            gap_type="specialist_index_or_research_dataset",
            status="SOURCE_REVIEW_REQUIRED_BEFORE_ACQUISITION",
            blocked_mechanisms=["mech-trend-following-managed-futures"],
            blocked_regime_labels=[
                "inflation_shock",
                "recession_or_growth_shock",
                "liquidity_crisis",
            ],
            blocked_candidate_ids=["slate-v1-bnp-managed-futures-direct-evidence"],
            data_families=[
                "asset_returns",
                "inflation",
                "rates",
                "liquidity_and_structure",
            ],
            source_candidates=[
                _source(
                    source_id="aqr_time_series_momentum_factors_monthly",
                    provider="AQR",
                    source_url="https://www.aqr.com/Insights/Datasets/Time-Series-Momentum-Factors-Monthly",
                    access_class="open_public",
                    expected_grain="monthly_cross_asset_factor_return",
                    role="direct research proxy for time-series momentum across equity index, bond, currency and commodity futures",
                    current_handling="source-role review and acquisition receipt required before mechanism upgrade",
                ),
                _source(
                    source_id="socgen_prime_services_indices",
                    provider="Societe Generale Prime Services",
                    source_url="https://wholesale.banking.societegenerale.com/en/prime-services-indices/",
                    access_class="free_registration_or_terms_review",
                    expected_grain="daily_or_monthly_cta_index",
                    role="industry CTA and trend-following index context for manager/index behavior",
                    current_handling="terms and availability review required; do not inherit strategy edge into BNP product",
                ),
                _source(
                    source_id="barclay_cta_indices",
                    provider="BarclayHedge",
                    source_url="https://portal.barclayhedge.com/cgi-bin/indices/displayIndices.cgi?indexID=cta",
                    access_class="paid_or_specialist_vendor",
                    expected_grain="monthly_cta_index",
                    role="CTA benchmark context and possible UCITS CTA comparator",
                    current_handling="owner data decision required if historical data access is not open and reproducible",
                ),
            ],
            minimum_next_artifact="v22 managed-futures direct-trend source-role review and acquisition receipt",
            admitted_role_if_completed="mechanism-prior upgrade evidence and BNP role-fit input, not BNP product alpha proof",
            owner_decision_required=True,
            blocker_summary="Rank 4 still needs direct trend-following evidence; proxy or index data cannot substitute for BNP product diligence.",
        ),
        _gap(
            gap_id="l1d7_imf_ifs_rates_fx_financial",
            priority_rank=4,
            gap_type="open_public_macro_financial",
            status="PUBLIC_ACQUISITION_NEXT_REQUIRES_SEPARATE_RECEIPT",
            blocked_mechanisms=[
                "mech-duration-real-rate",
                "mech-inflation-real-assets",
                "mech-liquidity-forced-selling-crowding",
            ],
            blocked_regime_labels=["rate_shock", "currency_stress"],
            blocked_candidate_ids=["slate-v1-d6-scenario-guardrail-research"],
            data_families=["inflation", "rates", "external_balance", "liquidity_and_structure"],
            source_candidates=[
                _source(
                    source_id="imf_data_api",
                    provider="International Monetary Fund",
                    source_url="https://data.imf.org/en/Resource-Pages/IMF-API",
                    access_class="open_public",
                    expected_grain="country_month_or_year",
                    role="SDMX access to IMF datasets for rate, FX, external and financial variables",
                    current_handling="prepare indicator/dataset census before value acquisition",
                ),
                _source(
                    source_id="imf_ifs_reorganized_indicator_census",
                    provider="International Monetary Fund",
                    source_url="https://data.imf.org/en/news/accessing%20international%20financial%20statistics",
                    access_class="open_public",
                    expected_grain="indicator_dataset_mapping",
                    role="identify where IFS rate, FX and financial indicators now live after IMF Data Portal reorganization",
                    current_handling="source census can start without owner purchase but needs a separate acquisition receipt",
                ),
            ],
            minimum_next_artifact="v22 IMF IFS/rates source census and selected-indicator spec",
            admitted_role_if_completed="macro-financial covariate expansion for mechanism tests and descriptive guardrails",
            owner_decision_required=False,
            blocker_summary="Rate, FX and financial variables remain thinner than growth/inflation/fiscal data in the installed panel.",
        ),
        _gap(
            gap_id="l1d7_commodity_scarcity_panel",
            priority_rank=5,
            gap_type="open_public_commodity_data",
            status="PUBLIC_ACQUISITION_NEXT_REQUIRES_SEPARATE_RECEIPT",
            blocked_mechanisms=[
                "mech-inflation-real-assets",
                "mech-trend-following-managed-futures",
            ],
            blocked_regime_labels=["commodity_scarcity_shock", "inflation_shock"],
            blocked_candidate_ids=["slate-v1-bnp-managed-futures-direct-evidence"],
            data_families=["asset_returns", "inflation", "real_assets"],
            source_candidates=[
                _source(
                    source_id="world_bank_commodity_markets",
                    provider="World Bank",
                    source_url="https://www.worldbank.org/en/research/commodity-markets",
                    access_class="open_public",
                    expected_grain="monthly_commodity_price",
                    role="energy, agriculture, fertilizer, metals and precious-metals price shock identification",
                    current_handling="source-role review can start without owner purchase",
                ),
                _source(
                    source_id="world_bank_pink_sheet_historical_monthly",
                    provider="World Bank",
                    source_url="https://thedocs.worldbank.org/en/doc/5d903e848db1d1b83e0ec8f744e55570-0350012021/related/CMO-Historical-Data-Monthly.xlsx",
                    access_class="open_public",
                    expected_grain="monthly_commodity_price_workbook",
                    role="bulk historical monthly Pink Sheet commodity prices for scarcity-shock labels",
                    current_handling="requires separate acquisition receipt and unit/series validation",
                ),
            ],
            minimum_next_artifact="v22 commodity-scarcity source census and monthly price-panel receipt",
            admitted_role_if_completed="descriptive commodity-scarcity regime labeling and real-asset mechanism tests",
            owner_decision_required=False,
            blocker_summary="Commodity-scarcity is currently unresolved because the installed panel lacks a broad commodity-price shock dataset.",
        ),
        _gap(
            gap_id="l1d7_war_disaster_event_panel",
            priority_rank=6,
            gap_type="open_or_registration_event_data",
            status="SOURCE_REVIEW_REQUIRED_BEFORE_ACQUISITION",
            blocked_mechanisms=[
                "mech-global-equity-risk-premium",
                "mech-inflation-real-assets",
                "mech-liquidity-forced-selling-crowding",
            ],
            blocked_regime_labels=["war_or_disaster"],
            blocked_candidate_ids=["slate-v1-d6-scenario-guardrail-research"],
            data_families=["macro_growth", "real_assets", "liquidity_and_structure"],
            source_candidates=[
                _source(
                    source_id="ucdp_download_center",
                    provider="Uppsala Conflict Data Program",
                    source_url="https://ucdp.uu.se/downloads/",
                    access_class="open_public",
                    expected_grain="conflict_event_or_country_year",
                    role="organized violence and conflict event/country-year labels",
                    current_handling="requires source-role review, citation rule capture and country-year transformation spec",
                ),
                _source(
                    source_id="emdat_public_data",
                    provider="EM-DAT",
                    source_url="https://doc.emdat.be/docs/data-accessibility/",
                    access_class="free_registration_or_terms_review",
                    expected_grain="disaster_event_country",
                    role="natural-disaster event and impact labels for country-year stress tests",
                    current_handling="requires registration/terms review; no acquisition until role and access are cleared",
                ),
            ],
            minimum_next_artifact="v22 war/disaster event-source role review and country-year label spec",
            admitted_role_if_completed="descriptive event labels for stress/mechanism tests, not tactical crisis prediction",
            owner_decision_required=True,
            blocker_summary="War/disaster remains unresolved in the regime map until direct event datasets are admitted.",
        ),
        _gap(
            gap_id="l1d7_country_market_returns_valuation",
            priority_rank=7,
            gap_type="paid_specialist_market_data",
            status="OWNER_DATA_BUDGET_DECISION_REQUIRED",
            blocked_mechanisms=[
                "mech-global-equity-risk-premium",
                "mech-quality-value-profitability",
                "mech-duration-real-rate",
            ],
            blocked_regime_labels=["valuation_bubble"],
            blocked_candidate_ids=[
                "slate-v1-equity-architecture-exact-ucits",
                "slate-v1-avwc-spyi-qv-fidelity",
            ],
            data_families=["asset_returns", "valuation", "rates"],
            source_candidates=[
                _source(
                    source_id="kenneth_french_data_library",
                    provider="Kenneth R. French Data Library",
                    source_url="https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html",
                    access_class="open_public",
                    expected_grain="monthly_factor_return",
                    role="regional factor-return cross-checks for value, size, profitability and investment",
                    current_handling="open data can inform mechanism priors but does not replace exact country index or security-level data",
                ),
                _source(
                    source_id="aqr_value_and_momentum_everywhere_factors",
                    provider="AQR",
                    source_url="https://www.aqr.com/Insights/Datasets/Value-and-Momentum-Everywhere-Factors-Monthly",
                    access_class="open_public",
                    expected_grain="monthly_cross_asset_factor_return",
                    role="cross-asset value and momentum factor research context",
                    current_handling="source-role review required; not a direct AVWC factor-fidelity measure",
                ),
                _source(
                    source_id="msci_country_factor_and_index_data",
                    provider="MSCI",
                    source_url="https://www.msci.com/index/methodology/latest/Quality",
                    access_class="paid_or_specialist_vendor",
                    expected_grain="country_month_or_security_factor",
                    role="country index, factor index, valuation and security-level field candidate source",
                    current_handling="owner data-budget decision required before purchase or licensed use",
                ),
            ],
            minimum_next_artifact="v22 country-market and valuation data-budget decision packet",
            admitted_role_if_completed="country-level return/valuation panel for mechanism tests and exact expression review",
            owner_decision_required=True,
            blocker_summary="The open public macro panel does not include complete country equity/bond total returns, FX-hedged returns, or valuation histories.",
        ),
    ]


def _work_queue() -> list[dict[str, Any]]:
    return [
        {
            "queue_id": "l1d7-q1-ucits-read-only-contracts",
            "priority_rank": 1,
            "gap_id": "l1d7_ucits_contract_nav_liquidity_binding",
            "next_action": "collect read-only contract-detail responses for SXR8, EXUS, IS3N and ZPRR, then install hash-bound issuer or exchange return histories",
            "can_start_without_owner_purchase": True,
            "requires_account_access": True,
            "expected_output_artifact": "docs/fund/v22-equity-architecture-ibkr-contract-response-and-history-binding-v1-2026-08-19.json",
        },
        {
            "queue_id": "l1d7-q2-avwc-direct-fields",
            "priority_rank": 2,
            "gap_id": "l1d7_avwc_direct_factor_fidelity",
            "next_action": "use the installed AVWC direct field source census to prepare an owner decision on Avantis enriched-field request versus licensed security-factor data",
            "can_start_without_owner_purchase": True,
            "requires_account_access": False,
            "expected_output_artifact": "docs/fund/v22-avwc-direct-factor-field-owner-decision-v1-2026-08-20.md",
        },
        {
            "queue_id": "l1d7-q3-managed-futures-direct-trend",
            "priority_rank": 3,
            "gap_id": "l1d7_managed_futures_direct_trend_panel",
            "next_action": "perform source-role review for AQR TSMOM, Societe Generale CTA/trend indices and Barclay CTA data before any mechanism upgrade",
            "can_start_without_owner_purchase": True,
            "requires_account_access": False,
            "expected_output_artifact": "docs/fund/v22-managed-futures-direct-trend-source-review-v1-2026-08-19.json",
        },
        {
            "queue_id": "l1d7-q4-imf-ifs-census",
            "priority_rank": 4,
            "gap_id": "l1d7_imf_ifs_rates_fx_financial",
            "next_action": "build IMF IFS/rates/FX/financial indicator census and selected-indicator acquisition spec",
            "can_start_without_owner_purchase": True,
            "requires_account_access": False,
            "expected_output_artifact": "services/api/config/fund_research/v22_layer1_imf_ifs_rates_fx_spec_v1.json",
        },
        {
            "queue_id": "l1d7-q5-commodity-scarcity",
            "priority_rank": 5,
            "gap_id": "l1d7_commodity_scarcity_panel",
            "next_action": "prepare World Bank Pink Sheet source-role review and monthly commodity-scarcity label spec",
            "can_start_without_owner_purchase": True,
            "requires_account_access": False,
            "expected_output_artifact": "docs/fund/v22-commodity-scarcity-source-census-v1-2026-08-19.json",
        },
        {
            "queue_id": "l1d7-q6-war-disaster-events",
            "priority_rank": 6,
            "gap_id": "l1d7_war_disaster_event_panel",
            "next_action": "review UCDP and EM-DAT access, license and country-year transformation fit",
            "can_start_without_owner_purchase": True,
            "requires_account_access": False,
            "expected_output_artifact": "docs/fund/v22-war-disaster-event-source-review-v1-2026-08-19.json",
        },
        {
            "queue_id": "l1d7-q7-country-market-valuation-budget",
            "priority_rank": 7,
            "gap_id": "l1d7_country_market_returns_valuation",
            "next_action": "prepare owner data-budget decision packet for paid country market, valuation and security-level factor data if open sources remain insufficient",
            "can_start_without_owner_purchase": True,
            "requires_account_access": False,
            "expected_output_artifact": "docs/fund/v22-country-market-valuation-data-budget-decision-packet-v1-2026-08-19.md",
        },
    ]


def _owner_decision_queue() -> list[dict[str, str]]:
    return [
        {
            "decision_id": "owner-decision-avwc-direct-factor-data",
            "gap_id": "l1d7_avwc_direct_factor_fidelity",
            "decision_needed": "whether to contact Avantis for enriched holdings/attribution or approve paid/security-level factor data after the source census confirmed public-field limits",
            "why_owner_needed": "licensed fields may cost money or require account/vendor terms",
            "default_without_approval": "keep AVWC at fidelity-research only and do not prepare a pilot package",
        },
        {
            "decision_id": "owner-decision-managed-futures-index-history",
            "gap_id": "l1d7_managed_futures_direct_trend_panel",
            "decision_needed": "whether to use free/registerable or paid CTA/index history if open AQR research data is insufficient",
            "why_owner_needed": "specialist index histories can carry license restrictions or fees",
            "default_without_approval": "keep managed futures at mechanism-candidate status and continue BNP liquidity/document gates only",
        },
        {
            "decision_id": "owner-decision-war-disaster-access-terms",
            "gap_id": "l1d7_war_disaster_event_panel",
            "decision_needed": "whether EM-DAT registration/terms are acceptable after source-role review",
            "why_owner_needed": "registration and terms acceptance should be owner-controlled",
            "default_without_approval": "use only reviewed open conflict data and keep natural-disaster labels unresolved",
        },
        {
            "decision_id": "owner-decision-country-market-valuation-data",
            "gap_id": "l1d7_country_market_returns_valuation",
            "decision_needed": "whether to buy or license country index, valuation, FX-hedged and security-level factor data",
            "why_owner_needed": "this is a potentially material data-budget and license decision",
            "default_without_approval": "use open factor data for priors only and keep exact country-market tests blocked",
        },
    ]


def _candidate_blocker_map() -> list[dict[str, Any]]:
    return [
        {
            "id": "slate-v1-equity-architecture-exact-ucits",
            "open_gap_ids": [
                "l1d7_ucits_contract_nav_liquidity_binding",
                "l1d7_country_market_returns_valuation",
            ],
            "effect": "blocks return testing, portfolio utility and any pilot consideration for the 60/25/10/5 challenger",
        },
        {
            "id": "slate-v1-avwc-spyi-qv-fidelity",
            "open_gap_ids": [
                "l1d7_avwc_direct_factor_fidelity",
                "l1d7_country_market_returns_valuation",
            ],
            "effect": "blocks direct mechanism-fidelity proof, portfolio utility and pilot readiness for AVWC versus SPYI",
        },
        {
            "id": "slate-v1-bnp-managed-futures-direct-evidence",
            "open_gap_ids": [
                "l1d7_managed_futures_direct_trend_panel",
                "l1d7_commodity_scarcity_panel",
            ],
            "effect": "blocks mechanism-prior upgrade and direct BNP role-fit review before after-cost tests",
        },
        {
            "id": "slate-v1-d6-scenario-guardrail-research",
            "open_gap_ids": [
                "l1d7_imf_ifs_rates_fx_financial",
                "l1d7_war_disaster_event_panel",
            ],
            "effect": "blocks stronger descriptive guardrail design across rate, currency, conflict and disaster regimes",
        },
    ]


def _regime_blocker_map() -> list[dict[str, Any]]:
    return [
        {
            "id": "war_or_disaster",
            "open_gap_ids": ["l1d7_war_disaster_event_panel"],
            "effect": "regime label remains unresolved in the integrated quality/regime map",
        },
        {
            "id": "commodity_scarcity_shock",
            "open_gap_ids": ["l1d7_commodity_scarcity_panel"],
            "effect": "regime label remains unresolved until a broad commodity price-shock source is admitted",
        },
        {
            "id": "rate_shock",
            "open_gap_ids": ["l1d7_imf_ifs_rates_fx_financial"],
            "effect": "label is measured from WDI but needs higher-frequency and broader IMF financial confirmation",
        },
        {
            "id": "currency_stress",
            "open_gap_ids": ["l1d7_imf_ifs_rates_fx_financial"],
            "effect": "label is measured from WDI/BIS but needs broader FX and balance-of-payments confirmation",
        },
        {
            "id": "valuation_bubble",
            "open_gap_ids": ["l1d7_country_market_returns_valuation"],
            "effect": "label remains thin-proxy measured until direct country and security valuation data are admitted",
        },
        {
            "id": "liquidity_crisis",
            "open_gap_ids": ["l1d7_managed_futures_direct_trend_panel"],
            "effect": "label is macro-market proxy only and needs market/index stress behavior for diversifier review",
        },
    ]


def _aggregate(gaps: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = Counter(gap["status"] for gap in gaps)
    owner_required = {gap["gap_id"] for gap in gaps if gap["owner_decision_required"]}
    broker_required = {
        gap["gap_id"]
        for gap in gaps
        for source in gap["source_candidates"]
        if source["access_class"] == "broker_read_only_account"
    }
    paid_or_vendor = {
        gap["gap_id"]
        for gap in gaps
        for source in gap["source_candidates"]
        if source["access_class"] in {
            "paid_or_specialist_vendor",
            "issuer_public_or_issuer_request",
        }
    }
    return {
        "gap_count": len(gaps),
        "open_public_next_count": statuses[
            "PUBLIC_ACQUISITION_NEXT_REQUIRES_SEPARATE_RECEIPT"
        ],
        "owner_decision_required_count": len(owner_required),
        "broker_or_account_required_count": len(broker_required),
        "paid_or_vendor_required_count": len(paid_or_vendor),
        "network_acquisition_authorized": False,
        "capital_authority_present": False,
    }


def build_artifact() -> dict[str, Any]:
    gaps = _build_gaps()
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "data_bed_manifest": _file_reference(
                DATA_BED_MANIFEST_PATH,
                "Layer 1 source-role and acquisition phase control",
            ),
            "integrated_quality_regime_map_v1": _file_reference(
                QUALITY_REGIME_MAP_PATH,
                "current-vintage data-quality and descriptive regime gap source",
            ),
            "candidate_slate_v1": _file_reference(
                CANDIDATE_SLATE_PATH,
                "current candidate-origination research queue",
            ),
            "ucits_census_result_v1": _file_reference(
                UCITS_CENSUS_PATH,
                "rank 2 exact-product blocker source",
            ),
            "avwc_spyi_fidelity_refresh_v1": _file_reference(
                AVWC_SPYI_REFRESH_PATH,
                "rank 3 holdings-fidelity blocker source",
            ),
            "bnp_next_gate_status_v1": _file_reference(
                BNP_NEXT_GATE_PATH,
                "rank 4 managed-futures blocker source",
            ),
        },
        "source_gap_register": gaps,
        "acquisition_work_queue": _work_queue(),
        "owner_decision_queue": _owner_decision_queue(),
        "candidate_blocker_map": _candidate_blocker_map(),
        "regime_blocker_map": _regime_blocker_map(),
        "aggregate_results": _aggregate(gaps),
        "quality_controls": {
            "input_hashes_recorded": True,
            "all_gaps_have_candidate_sources": True,
            "all_gaps_have_minimum_next_artifact": True,
            "owner_purchase_authority_absent": True,
            "account_mutation_authority_absent": True,
            "no_network_acquisition_performed": True,
            "no_candidate_backtest_or_allocation_computed": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "collect rank 2 UCITS read-only contract responses and hash-bound return histories",
            "prepare the candidate-slate rank 3 AVWC issuer/vendor direct field owner decision from the installed source census",
            "review open AQR TSMOM before deciding whether paid CTA history is needed",
            "build IMF IFS/rates selected-indicator spec as the first open-public macro expansion",
            "prepare World Bank commodity-price source census for commodity-scarcity labels",
            "review UCDP and EM-DAT before any war/disaster event acquisition",
            "defer paid country-market and valuation data until open-source routes are exhausted or owner approves a data budget",
        ],
    }
    issues = policy.validate_source_expansion_register(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_markdown(path: Path, payload: dict[str, Any]) -> None:
    aggregate = payload["aggregate_results"]
    lines = [
        "# V22 Layer 1 L1D7 Source-Expansion Register V1",
        "",
        f"**As of:** {payload['as_of_date']}",
        "",
        "**Status:** Source-expansion register installed. No data acquisition, candidate admission, pilot authority, allocation or trading authority.",
        "",
        "## Aggregate",
        "",
        f"- Source gaps: {aggregate['gap_count']}",
        f"- Open-public acquisition candidates: {aggregate['open_public_next_count']}",
        f"- Owner decisions required: {aggregate['owner_decision_required_count']}",
        f"- Broker/account routes required: {aggregate['broker_or_account_required_count']}",
        f"- Paid, vendor or issuer-field routes: {aggregate['paid_or_vendor_required_count']}",
        "",
        "## Work Queue",
        "",
        "| Rank | Gap | Next action | Account? | Owner purchase? |",
        "|---:|---|---|---|---|",
    ]
    for item in payload["acquisition_work_queue"]:
        gap = next(
            gap for gap in payload["source_gap_register"] if gap["gap_id"] == item["gap_id"]
        )
        lines.append(
            "| {rank} | `{gap_id}` | {action} | {account} | {owner} |".format(
                rank=item["priority_rank"],
                gap_id=item["gap_id"],
                action=item["next_action"],
                account="yes" if item["requires_account_access"] else "no",
                owner="yes" if gap["owner_decision_required"] else "no",
            )
        )

    lines.extend(["", "## Gap Register", ""])
    for gap in payload["source_gap_register"]:
        lines.extend(
            [
                f"### {gap['priority_rank']}. `{gap['gap_id']}`",
                "",
                f"**Status:** `{gap['status']}`",
                "",
                gap["blocker_summary"],
                "",
                f"**Minimum next artifact:** {gap['minimum_next_artifact']}",
                "",
                "**Candidate sources:**",
                "",
            ]
        )
        for source in gap["source_candidates"]:
            lines.append(
                "- `{source_id}` ({provider}, {access}): {role}".format(
                    source_id=source["source_id"],
                    provider=source["provider"],
                    access=source["access_class"],
                    role=source["role"],
                )
            )
        lines.append("")

    lines.extend(["## Owner Decision Queue", ""])
    for item in payload["owner_decision_queue"]:
        lines.append(
            f"- `{item['decision_id']}`: {item['decision_needed']} Default: {item['default_without_approval']}."
        )

    lines.extend(["", "## Next Actions", ""])
    lines.extend(f"- {action}" for action in payload["next_actions"])
    lines.extend(
        [
            "",
            "This register can prioritize source work. It cannot admit a candidate, authorize a pilot, allocate, place orders or trade.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_source_expansion_register(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
