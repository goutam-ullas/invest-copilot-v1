"""Generate benchmark eval report by running test_metric_benchmarks programmatically.

Runs each benchmark test class and collects pass/fail results with metadata
about external references, categories, and test descriptions.
"""
from __future__ import annotations

import logging
import time
import traceback
from datetime import datetime, timezone

log = logging.getLogger(__name__)

# ── Benchmark catalog: describes every test category, its external source,
#    and what it validates. This is the single source of truth for the UI.
BENCHMARK_CATALOG = [
    {
        "id": "beneish",
        "category": "Forensic / Fraud Detection",
        "title": "Beneish M-Score",
        "description": "Validates our Beneish M-Score computation against published academic values. The M-Score is a mathematical model that uses 8 financial ratios to identify earnings manipulation.",
        "external_source": "Beneish (1999) 'Detection of Earnings Manipulation', MacCarthy (2017) — Enron FY2000 M-Score ≈ -0.55",
        "what_it_tests": "Enron FY2000 correctly flagged as manipulator (M > -1.78), healthy companies not flagged, coefficients match published paper, TATA weight dominance",
        "test_class": "TestBeneishMScore",
        "metric_count": 8,
        "tests": [
            {"name": "enron_fy2000_flagged_as_manipulator", "description": "Enron FY2000 should be flagged (published M ≈ -0.55, threshold -1.78)"},
            {"name": "healthy_company_not_flagged", "description": "Stable large-cap should NOT trigger manipulation flag"},
            {"name": "beneish_coefficients_match_published", "description": "All 8 coefficients match Beneish (1999) Table 4"},
            {"name": "tata_is_highest_weight_component", "description": "TATA coefficient (+4.679) drives most M-Score variation"},
        ],
    },
    {
        "id": "piotroski",
        "category": "Forensic / Financial Strength",
        "title": "Piotroski F-Score",
        "description": "Validates the 9-criterion F-Score that measures financial strength. Each criterion is a binary signal from balance sheet and income statement data.",
        "external_source": "Piotroski (2000) 'Value Investing: Use of Historical Financial Statement Information', Journal of Accounting Research, 38, pp. 1-41",
        "what_it_tests": "Strong company scores 9/9, weak company scores 0-2, each criterion individually verified against hand-computed values",
        "test_class": "TestPiotroskiFScore",
        "metric_count": 9,
        "tests": [
            {"name": "strong_company_scores_9", "description": "Company meeting all 9 criteria should score 9/9"},
            {"name": "weak_company_scores_low", "description": "Distressed company should score 0-2/9"},
            {"name": "piotroski_criteria_individually", "description": "Each of 9 criteria verified against hand-computed values"},
            {"name": "piotroski_minimum_signals_required", "description": "Score requires at least 6 computable signals"},
        ],
    },
    {
        "id": "accruals",
        "category": "Earnings Quality",
        "title": "Accruals & Sloan Ratio",
        "description": "Validates accruals-based earnings quality metrics. Low accruals (CFO >> NI) indicate high-quality earnings; high accruals are a red flag.",
        "external_source": "Sloan (1996) 'Do Stock Prices Fully Reflect Information in Accruals and Cash Flows?', Accounting Review, 71(3)",
        "what_it_tests": "Negative accruals for high-quality earnings, positive accruals for low-quality, Sloan ratio hand-computed verification",
        "test_class": "TestAccruals",
        "metric_count": 2,
        "tests": [
            {"name": "high_quality_earnings_negative_accruals", "description": "CFO >> NI → negative accruals ratio (hand-computed: -0.041)"},
            {"name": "low_quality_earnings_positive_accruals", "description": "NI >> CFO → positive accruals (hand-computed: +0.103)"},
            {"name": "sloan_ratio_computation", "description": "Operating accruals / avg_assets matches hand-computed value"},
        ],
    },
    {
        "id": "capital_allocation",
        "category": "Capital Allocation",
        "title": "Buyback, Dividends, ROIC",
        "description": "Validates capital allocation quality signals: buyback yield, dividend sustainability, capex intensity, and return on invested capital.",
        "external_source": "SEC EDGAR XBRL (AAPL FY2023 archetype: $77B buybacks, $2.5T market cap), Damodaran sector averages",
        "what_it_tests": "Buyback yield ≈ 3% for Apple-like company, dividend sustainability > 4x, capex intensity 2-4%, ROIC 40-80%",
        "test_class": "TestCapitalAllocation",
        "metric_count": 4,
        "tests": [
            {"name": "buyback_yield_apple_archetype", "description": "$77B buybacks / $2.5T market cap → 3% yield"},
            {"name": "dividend_sustainability", "description": "FCF / dividends > 4x (Apple-like cash generation)"},
            {"name": "capex_intensity", "description": "CapEx / Revenue = 2-4% for asset-light tech"},
            {"name": "roic_high_return_business", "description": "NOPAT / Invested Capital = 40-80%"},
        ],
    },
    {
        "id": "earnings_quality",
        "category": "Earnings Quality",
        "title": "Extended Earnings Quality",
        "description": "Validates cash conversion ratio, receivables-vs-revenue growth divergence, and share dilution tracking.",
        "external_source": "CFA Institute curriculum — financial statement analysis definitions",
        "what_it_tests": "Cash conversion > 1.0 for quality earnings, AR/revenue growth gap detection, dilution tracking",
        "test_class": "TestEarningsQualityExtended",
        "metric_count": 3,
        "tests": [
            {"name": "cash_conversion_ratio", "description": "CFO/NI = 1.5 for high-quality company"},
            {"name": "receivables_vs_revenue_growth", "description": "AR growing slower than revenue → good sign"},
            {"name": "no_dilution_signal", "description": "Stable share count detected correctly"},
        ],
    },
    {
        "id": "beta",
        "category": "Risk Analytics",
        "title": "CAPM Beta",
        "description": "Validates realized beta computation (Cov(Ri,Rm)/Var(Rm)) against textbook CAPM cases with known analytical solutions.",
        "external_source": "Sharpe (1964) CAPM model — β = Cov(Ri,Rm)/Var(Rm). Textbook test vectors.",
        "what_it_tests": "2x leveraged stock → β=2.0, constant returns → β=0, market self-regression → β=1.0, inverse → β=-1.0",
        "test_class": "TestRiskBeta",
        "metric_count": 1,
        "tests": [
            {"name": "beta_2x_leverage", "description": "Stock with 2x market returns → β = 2.0"},
            {"name": "beta_zero_for_constant_returns", "description": "Constant-return asset → β = 0"},
            {"name": "beta_self_regression", "description": "Market vs itself → β = 1.0"},
            {"name": "beta_negative_for_inverse", "description": "Inverse returns → β = -1.0"},
            {"name": "beta_insufficient_data_returns_default", "description": "< 30 observations → default β = 1.0"},
        ],
    },
    {
        "id": "sharpe_sortino",
        "category": "Risk Analytics",
        "title": "Sharpe & Sortino Ratios",
        "description": "Validates risk-adjusted return computations. Sharpe penalizes all volatility; Sortino only penalizes downside.",
        "external_source": "Sharpe (1966), Sortino & van der Meer (1991). Kenneth French Data Library methodology.",
        "what_it_tests": "Positive Sharpe for positive-return strategy, negative for losing, Sortino > Sharpe for positive-skew returns",
        "test_class": "TestRiskSharpe + TestRiskSortino",
        "metric_count": 2,
        "tests": [
            {"name": "sharpe_with_known_returns", "description": "Positive strategy → positive Sharpe ratio"},
            {"name": "sharpe_negative_for_losing_strategy", "description": "Losing strategy → negative Sharpe"},
            {"name": "sharpe_insufficient_data", "description": "< 30 days → None"},
            {"name": "sortino_higher_than_sharpe_for_positive_skew", "description": "Right-skew returns: Sortino should exceed Sharpe"},
            {"name": "sortino_insufficient_data", "description": "< 30 days → None"},
        ],
    },
    {
        "id": "drawdown",
        "category": "Risk Analytics",
        "title": "Maximum Drawdown",
        "description": "Validates peak-to-trough drawdown calculation on cumulative wealth index. Critical for portfolio risk monitoring.",
        "external_source": "Hand-computed wealth path: 1.0 → 1.21 → 0.806. Max DD = (1.21-0.806)/1.21 = 33.4%",
        "what_it_tests": "Known price path produces correct drawdown, monotonic increase → 0% drawdown, duration tracking",
        "test_class": "TestRiskDrawdown",
        "metric_count": 2,
        "tests": [
            {"name": "max_drawdown_known_path", "description": "Peak 1.21 → trough 0.806 → DD = 33.4%"},
            {"name": "max_drawdown_zero_for_monotonic_increase", "description": "Always-rising prices → 0% drawdown"},
            {"name": "max_drawdown_duration", "description": "Duration = trading days from peak to trough"},
        ],
    },
    {
        "id": "correlation",
        "category": "Risk Analytics",
        "title": "Pearson Correlation",
        "description": "Validates pairwise correlation computation for portfolio diversification analysis.",
        "external_source": "Pearson correlation definition: ρ(X,X) = 1, ρ(X,-X) = -1. Mathematical identity.",
        "what_it_tests": "Self-correlation = 1.0, inverse = -1.0, insufficient data handling",
        "test_class": "TestRiskCorrelation",
        "metric_count": 1,
        "tests": [
            {"name": "self_correlation_equals_one", "description": "ρ(X, X) = 1.0"},
            {"name": "negative_correlation", "description": "ρ(X, -X) = -1.0"},
            {"name": "correlation_insufficient_data", "description": "< 20 observations → None"},
        ],
    },
    {
        "id": "var_cvar",
        "category": "Risk Analytics",
        "title": "VaR & CVaR (Expected Shortfall)",
        "description": "Validates Value at Risk and Conditional VaR using historical simulation methodology.",
        "external_source": "Artzner et al. (1999) 'Coherent Measures of Risk'. CVaR is a coherent risk measure, VaR is not.",
        "what_it_tests": "95th percentile VaR computation, CVaR (average of tail) worse than VaR",
        "test_class": "TestRiskVaR",
        "metric_count": 2,
        "tests": [
            {"name": "var_95_percentile", "description": "Historical VaR = 5th percentile of sorted returns"},
            {"name": "cvar_worse_than_var", "description": "CVaR (tail average) ≤ VaR always"},
        ],
    },
    {
        "id": "hhi",
        "category": "Portfolio Analytics",
        "title": "HHI Concentration",
        "description": "Validates Herfindahl-Hirschman Index against DOJ/FTC published thresholds for portfolio concentration.",
        "external_source": "DOJ/FTC Horizontal Merger Guidelines (2010, rev. 2023): <1500 low, 1500-2500 moderate, >2500 high",
        "what_it_tests": "Equal-weight → 1/N, concentrated → 4000, single-stock → 10000, DOJ threshold categories",
        "test_class": "TestHHIConcentration",
        "metric_count": 1,
        "tests": [
            {"name": "hhi_equal_weight_5", "description": "5 × 20% = HHI 2000"},
            {"name": "hhi_concentrated", "description": "60/10/10/10/10 = HHI 4000"},
            {"name": "hhi_single_stock", "description": "100% in one = HHI 10000"},
            {"name": "hhi_well_diversified", "description": "20 × 5% = HHI 500"},
            {"name": "hhi_doj_threshold_categories", "description": "DOJ/FTC unconcentrated/moderate/high"},
            {"name": "hhi_mathematical_bounds", "description": "HHI = 10000/N for N equal positions"},
        ],
    },
    {
        "id": "dcf",
        "category": "Valuation",
        "title": "DCF Two-Stage Model",
        "description": "Validates discounted cash flow computation against textbook references. Tests present value, terminal value, and sensitivity to inputs.",
        "external_source": "Damodaran 'Investment Valuation' Ch 12, Gordon & Shapiro (1956) growth model",
        "what_it_tests": "Basic PV, Gordon terminal value, two-stage with known FCF, discount rate sensitivity, growth sensitivity",
        "test_class": "TestDCFModel",
        "metric_count": 5,
        "tests": [
            {"name": "dcf_basic_present_value", "description": "$1000 at 10% for 1yr = $909.09"},
            {"name": "dcf_gordon_growth_terminal", "description": "TV = FCF×(1+g)/(r-g) = $12,750"},
            {"name": "dcf_two_stage_function", "description": "5-year DCF with 10%→3% growth at 10% WACC"},
            {"name": "dcf_higher_discount_rate_lowers_value", "description": "r↑ → PV↓ (fundamental property)"},
            {"name": "dcf_higher_growth_raises_value", "description": "g↑ → PV↑ (fundamental property)"},
            {"name": "dcf_zero_growth_equals_perpetuity", "description": "Zero growth approaches FCF/r perpetuity"},
        ],
    },
    {
        "id": "valuation_multiples",
        "category": "Valuation",
        "title": "Valuation Multiples",
        "description": "Validates PE, EV/EBITDA, FCF yield, earnings yield, and PEG ratio computations.",
        "external_source": "SEC EDGAR XBRL definitions, Peter Lynch PEG methodology",
        "what_it_tests": "PE = Price/EPS, EV/EBITDA from components, FCF yield, earnings yield = 1/PE, PEG = PE/growth",
        "test_class": "TestValuationMultiples",
        "metric_count": 5,
        "tests": [
            {"name": "pe_ratio_basic", "description": "P/E = 150 / 6 = 25.0"},
            {"name": "ev_ebitda_basic", "description": "(500K+100K-50K)/55K = 10.0"},
            {"name": "fcf_yield_basic", "description": "25K / 500K = 5%"},
            {"name": "earnings_yield_is_inverse_pe", "description": "1/25 = 4%"},
            {"name": "peg_ratio", "description": "25 / 15% growth = 1.67"},
        ],
    },
    {
        "id": "working_capital",
        "category": "Financial Analysis",
        "title": "Working Capital Metrics",
        "description": "Validates Days Sales Outstanding, Days Inventory Outstanding, and interest coverage ratio.",
        "external_source": "CFA Institute Level 1 curriculum — working capital and credit analysis",
        "what_it_tests": "DSO, DIO from known inputs, interest coverage ratio and S&P-style categories",
        "test_class": "TestWorkingCapitalMetrics",
        "metric_count": 3,
        "tests": [
            {"name": "dso_calculation", "description": "AR / (Revenue/90) = 15.35 days"},
            {"name": "dio_calculation", "description": "Inventory / (COGS/90) = 20.57 days"},
            {"name": "interest_coverage", "description": "EBIT / Interest = 6.0"},
            {"name": "interest_coverage_categories", "description": "≥5 safe, ≥2 adequate, <0 negative"},
        ],
    },
    {
        "id": "wacc",
        "category": "Valuation",
        "title": "WACC (Cost of Capital)",
        "description": "Validates WACC = Rf + β×ERP + size premium against CAPM formula.",
        "external_source": "Sharpe (1964) CAPM, Damodaran Rf=4.2% ERP=5.5%, Ibbotson size premium",
        "what_it_tests": "Basic CAPM formula, size premium for small caps, clamping to [7%, 18%]",
        "test_class": "TestWACC",
        "metric_count": 1,
        "tests": [
            {"name": "wacc_capm_formula", "description": "4.2% + 1.0×5.5% + 0% = 9.7%"},
            {"name": "wacc_with_size_premium", "description": "Small-cap +1.5% → 12.3%"},
            {"name": "wacc_bounds", "description": "Extreme cases clamped to 7-18%"},
        ],
    },
    {
        "id": "cross_metric",
        "category": "Cross-Metric Consistency",
        "title": "Inter-Engine Relationships",
        "description": "Validates mathematical identities and relationships across different engine computations.",
        "external_source": "Standard financial identities: FCF=CFO-CapEx, PE×EY=1, EV=MCap+Debt-Cash, etc.",
        "what_it_tests": "FCF identity, ROIC-WACC spread direction, accruals↔cash conversion consistency, PE↔EY inverse",
        "test_class": "TestCrossMetricConsistency",
        "metric_count": 7,
        "tests": [
            {"name": "fcf_equals_cfo_minus_capex", "description": "FCF = CFO - |CapEx|"},
            {"name": "roic_wacc_spread_positive_means_value_creation", "description": "ROIC > WACC → value creation"},
            {"name": "accruals_and_cash_conversion_inverse", "description": "High cash conversion ↔ low accruals"},
            {"name": "dividend_sustainability_and_payout", "description": "FCF/Dividends > 1 and payout < 100%"},
            {"name": "pe_and_earnings_yield_inverse", "description": "PE × EY = 1.0"},
            {"name": "ev_decomposition", "description": "EV = MCap + Debt - Cash"},
            {"name": "sharpe_sortino_relationship", "description": "Sharpe ≈ Sortino for symmetric returns"},
        ],
    },
]


def run_benchmark_report() -> dict:
    """Run all benchmark tests and return structured results for the UI."""
    import importlib
    import sys

    start = time.time()
    results = []
    total_passed = 0
    total_failed = 0
    total_tests = 0

    # Import the test module
    tests_dir = str(
        __import__("pathlib").Path(__file__).resolve().parent.parent.parent / "tests"
    )
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)

    try:
        mod = importlib.import_module("test_metric_benchmarks")
    except Exception as e:
        log.error("Failed to import test_metric_benchmarks: %s", e)
        return {
            "ok": False,
            "error": f"Failed to import test module: {e}",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    for cat in BENCHMARK_CATALOG:
        cat_result = {
            "id": cat["id"],
            "category": cat["category"],
            "title": cat["title"],
            "description": cat["description"],
            "external_source": cat["external_source"],
            "what_it_tests": cat["what_it_tests"],
            "metric_count": cat["metric_count"],
            "tests": [],
            "passed": 0,
            "failed": 0,
            "total": len(cat["tests"]),
        }

        # Find the test class(es)
        class_names = [c.strip() for c in cat["test_class"].split("+")]
        for test_info in cat["tests"]:
            test_name = f"test_{test_info['name']}"
            test_result = {
                "name": test_info["name"],
                "description": test_info["description"],
                "status": "error",
                "error": None,
                "duration_ms": 0,
            }

            found = False
            for class_name in class_names:
                cls = getattr(mod, class_name.strip(), None)
                if cls is None:
                    continue
                method = getattr(cls, test_name, None)
                if method is None:
                    continue

                found = True
                t0 = time.time()
                try:
                    instance = cls()
                    method(instance)
                    test_result["status"] = "passed"
                    cat_result["passed"] += 1
                    total_passed += 1
                except AssertionError as e:
                    test_result["status"] = "failed"
                    test_result["error"] = str(e)[:200]
                    cat_result["failed"] += 1
                    total_failed += 1
                except Exception as e:
                    test_result["status"] = "error"
                    test_result["error"] = f"{type(e).__name__}: {str(e)[:150]}"
                    cat_result["failed"] += 1
                    total_failed += 1
                test_result["duration_ms"] = round((time.time() - t0) * 1000, 1)
                break

            if not found:
                test_result["status"] = "error"
                test_result["error"] = f"Test method {test_name} not found"
                cat_result["failed"] += 1
                total_failed += 1

            total_tests += 1
            cat_result["tests"].append(test_result)

        results.append(cat_result)

    duration_s = round(time.time() - start, 2)

    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "duration_s": duration_s,
        "summary": {
            "total_tests": total_tests,
            "passed": total_passed,
            "failed": total_failed,
            "pass_rate": round(total_passed / max(total_tests, 1) * 100, 1),
            "categories": len(results),
            "total_metrics_covered": sum(c["metric_count"] for c in BENCHMARK_CATALOG),
        },
        "categories": results,
    }
