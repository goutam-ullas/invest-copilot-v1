"""Value-blind source manifest for F8 current starting conditions."""

from __future__ import annotations

from typing import Any


SOURCE_ORDER = (
    "global_equity_holdings",
    "global_equity_fundamentals",
    "nominal_bond_fund_metrics",
    "inflation_linked_bond_fund_metrics",
)


def build_source_manifest() -> dict[str, Any]:
    """Freeze source identities and gates without reading economic values."""
    return {
        "schema_version": "1.0",
        "artifact": "f8_current_starting_conditions_source_manifest",
        "as_of_date": "2026-08-20",
        "status": "VALUE_BLIND_MANIFEST_NO_NUMERIC_SOURCE_READ",
        "source_order": list(SOURCE_ORDER),
        "sources": {
            "global_equity_holdings": {
                "subject": "SPYI_IE00B3YLTY66",
                "priority": [
                    "state_street_official_full_holdings_snapshot",
                    "owner_controlled_neon_etf_constituents_snapshot",
                ],
                "required_fields": [
                    "security_identifier", "portfolio_weight", "country",
                    "currency", "snapshot_date",
                ],
                "coverage_gate": {
                    "minimum_weight_coverage": 0.95,
                    "maximum_unidentified_weight": 0.01,
                    "regional_coverage_must_be_reported": True,
                },
                "prohibited": [
                    "top_holdings_only", "ticker_only_join", "renormalize_missing_holdings",
                ],
            },
            "global_equity_fundamentals": {
                "subject": "SPYI_constituent_weighted_aggregate",
                "priority": [
                    "state_street_official_index_aggregate_metrics",
                    "owner_controlled_neon_point_in_time_fundamentals",
                    "FMP_starter_US_records_supporting_only",
                    "official_regional_index_factsheets_if_exactly_date_matched",
                ],
                "required_fields": [
                    "market_cap", "dividends_paid", "net_share_repurchases",
                    "earnings", "book_value", "shares_outstanding", "observation_date",
                    "publication_date", "currency",
                ],
                "coverage_gate": {
                    "minimum_portfolio_weight_with_core_fields": 0.85,
                    "minimum_each_region_weight_coverage": 0.65,
                    "regions": ["US", "DEVELOPED_EX_US", "EMERGING"],
                    "missing_records_remain_missing": True,
                },
                "aggregation": {
                    "method": "portfolio_weighted_then_region_reconciled",
                    "winsorization": "none_until_distribution_is_published_and_reviewed",
                    "currency_rule": "ratio_fields_local_currency_consistent_no_fx_needed",
                },
                "aggregate_metric_path": {
                    "required_observed_fields": [
                        "index_dividend_yield", "current_year_price_to_earnings",
                        "price_to_book", "metric_as_of_date",
                    ],
                    "prior_based_fields": [
                        "net_buyback_yield", "sustainable_real_earnings_growth",
                    ],
                    "rule": (
                        "observed_issuer_index_metrics_anchor_current_income_and_valuation_"
                        "while_prior_based_fields_publish_ranges_and_never_pose_as_observations"
                    ),
                },
                "prohibited": [
                    "represent_US_only_as_global", "use_mutable_current_values_as_historical_PIT",
                    "impute_uncovered_weight_with_covered_mean_without_sensitivity",
                ],
            },
            "nominal_bond_fund_metrics": {
                "subject": "EUNH_IE00B4WXJJ64",
                "priority": [
                    "ishares_official_product_page_or_factsheet",
                    "holdings_reconstruction_only_if_issuer_metrics_absent",
                ],
                "official_url": (
                    "https://www.ishares.com/uk/individual/en/products/251740/"
                    "ishares-euro-government-bond-ucits-etf"
                ),
                "required_fields": [
                    "weighted_average_yield_to_maturity", "effective_duration",
                    "weighted_average_maturity", "expense_ratio", "metric_as_of_date",
                ],
                "unit_expectations": {
                    "yield": "annual_decimal_after_percent_conversion",
                    "duration": "years",
                    "maturity": "years",
                    "expense_ratio": "annual_decimal_after_percent_conversion",
                },
                "maximum_metric_age_days": 45,
                "prohibited": ["distribution_yield_as_YTM", "approximate_duration_as_exact"],
            },
            "inflation_linked_bond_fund_metrics": {
                "subject": "IBCI_IE00B0M62X26",
                "priority": [
                    "ishares_official_product_page_or_factsheet",
                    "holdings_reconstruction_only_if_issuer_metrics_absent",
                ],
                "official_url": (
                    "https://www.ishares.com/uk/individual/en/products/251739/"
                    "ishares-euro-inflation-linked-government-bond-ucits-etf"
                ),
                "required_fields": [
                    "published_weighted_average_ytm", "real_yield",
                    "real_yield_definition", "effective_duration", "weighted_average_maturity",
                    "expense_ratio", "metric_as_of_date",
                ],
                "unit_expectations": {
                    "yield": "annual_decimal_after_percent_conversion",
                    "duration": "years",
                    "maturity": "years",
                    "expense_ratio": "annual_decimal_after_percent_conversion",
                },
                "maximum_metric_age_days": 45,
                "prohibited": [
                    "assume_published_YTM_is_real_without_definition",
                    "subtract_breakeven_twice", "approximate_duration_as_exact",
                ],
            },
        },
        "content_sanity": {
            "required_for_every_numeric_source": True,
            "fields": [
                "first_observations", "last_observations", "minimum", "maximum",
                "negative_zero_positive_counts", "missing_count", "units_interpretation",
                "as_of_date", "reviewer_countersignature",
            ],
        },
        "authority": {
            "source_identity_assessment": True,
            "numeric_source_read": False,
            "network_acquisition": False,
            "database_query": False,
            "model_fitting": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }


def validate_source_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("source_order") != list(SOURCE_ORDER):
        raise ValueError("source order differs")
    if list((manifest.get("sources") or {}).keys()) != list(SOURCE_ORDER):
        raise ValueError("source set differs")
    equity = manifest["sources"]["global_equity_fundamentals"]
    gate = equity.get("coverage_gate") or {}
    if gate.get("minimum_portfolio_weight_with_core_fields", 0) < 0.85:
        raise ValueError("global equity coverage gate is too weak")
    if gate.get("minimum_each_region_weight_coverage", 0) < 0.65:
        raise ValueError("regional equity coverage gate is too weak")
    if "represent_US_only_as_global" not in equity.get("prohibited", []):
        raise ValueError("US-only masquerade is not prohibited")
    aggregate_path = equity.get("aggregate_metric_path") or {}
    if aggregate_path.get("prior_based_fields") != [
        "net_buyback_yield", "sustainable_real_earnings_growth",
    ]:
        raise ValueError("equity prior-based fields differ")
    linker = manifest["sources"]["inflation_linked_bond_fund_metrics"]
    if not {"real_yield", "real_yield_definition"}.issubset(linker.get("required_fields", [])):
        raise ValueError("linker real-yield definition is not required")
    if "assume_published_YTM_is_real_without_definition" not in linker.get("prohibited", []):
        raise ValueError("linker real-yield ambiguity is not prohibited")
    if not (manifest.get("content_sanity") or {}).get("required_for_every_numeric_source"):
        raise ValueError("content sanity is not mandatory")
    authority = manifest.get("authority") or {}
    forbidden = (
        "numeric_source_read", "network_acquisition", "database_query", "model_fitting",
        "selection", "allocation", "deployment", "orders", "trades",
    )
    if any(authority.get(key) is not False for key in forbidden):
        raise ValueError("manifest authority expanded")


__all__ = ("SOURCE_ORDER", "build_source_manifest", "validate_source_manifest")
