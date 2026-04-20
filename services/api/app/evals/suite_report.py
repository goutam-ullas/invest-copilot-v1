"""Run the full test suite by category using pytest + JUnit XML.

Each category maps to a set of test files. Results are parsed from JUnit XML
for structured display in the evals dashboard.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

API_DIR = Path(__file__).resolve().parent.parent.parent  # services/api/

# ── Category definitions ─────────────────────────────────────────────────
# Each category groups related test files for the dashboard tabs.

CATEGORIES = [
    {
        "id": "benchmarks",
        "title": "External Benchmarks",
        "icon": "\u2295",
        "kind": "eval",
        "description": "Financial metrics validated against published academic references (Beneish, Piotroski, Sloan, CAPM, Gordon Growth, DOJ/FTC)",
        "files": ["tests/test_metric_benchmarks.py"],
    },
    {
        "id": "llm",
        "title": "LLM Evals",
        "icon": "\u2604",
        "kind": "eval",
        "description": "LLM output quality — sentiment accuracy, narrative grounding, advisor guardrails, red-team safety",
        "files": [
            "tests/llm/test_advisor_responses.py",
            "tests/llm/test_analyst_narrative.py",
            "tests/llm/test_filing_sentiment.py",
            "tests/llm/test_forensic_golden.py",
            "tests/llm/test_lead_analyst_e2e.py",
            "tests/llm/test_adversarial_impact.py",
            "tests/llm/test_calibration_context.py",
        ],
        "requires_api_key": True,
        "extra_args": ["--run-llm"],
    },
    {
        "id": "engines",
        "title": "Analytical Engines",
        "icon": "\u2699",
        "kind": "test",
        "description": "Core signal computation \u2014 consensus, catalyst, earnings, insider, technical, forensic, options, conviction, ETFs, bonds",
        "files": [
            "tests/test_consensus_engine.py",
            "tests/test_catalyst_engine.py",
            "tests/test_earnings_engine.py",
            "tests/test_earnings_quality.py",
            "tests/test_earnings_calendar_fmp.py",
            "tests/test_comps_engine.py",
            "tests/test_insider_engine.py",
            "tests/test_forensic_signals.py",
            "tests/test_technical_signals.py",
            "tests/test_options_flow.py",
            "tests/test_conviction_accuracy.py",
            "tests/test_conviction_improvements.py",
            "tests/test_news_sentiment.py",
            "tests/test_filing_sentiment.py",
            "tests/test_sell_side_ratings_fmp.py",
            "tests/test_short_book.py",
            "tests/test_etf_analysis_engine.py",
            "tests/test_etf_constituents_engine.py",
            "tests/test_etf_screener.py",
            "tests/test_etf_verdict_engine.py",
            "tests/test_bond_analysis.py",
        ],
    },
    {
        "id": "analyst",
        "title": "Analyst Pipeline",
        "icon": "\u2316",
        "kind": "test",
        "description": "Analyst workflow, coverage management, calibration, eligibility, and regression tests",
        "files": [
            "tests/test_phase9_analyst.py",
            "tests/test_analyst_agent.py",
            "tests/test_analyst_batch.py",
            "tests/test_analyst_calibration.py",
            "tests/test_analyst_eligibility.py",
            "tests/test_analyst_pipeline_refs.py",
            "tests/test_analyst_tools.py",
            "tests/test_analyst_utils.py",
            "tests/test_analysis_eligibility.py",
            "tests/test_quant_briefing.py",
            "tests/test_coverage_manager.py",
            "tests/test_coverage_slots.py",
            "tests/test_coverage_universe.py",
            "tests/test_universe_scorer.py",
        ],
    },
    {
        "id": "portfolio",
        "title": "Portfolio & Risk",
        "icon": "\u25ce",
        "kind": "test",
        "description": "Portfolio analysis, allocation, risk analytics, attribution, factor exposure, tax, and multi-account",
        "files": [
            "tests/test_portfolio_strategy.py",
            "tests/test_portfolio_rebalance.py",
            "tests/test_portfolio_performance.py",
            "tests/test_portfolio_review.py",
            "tests/test_portfolio_xray.py",
            "tests/test_portfolio_overlap.py",
            "tests/test_portfolio_new_money.py",
            "tests/test_allocation_targets.py",
            "tests/test_attribution.py",
            "tests/test_shared_risk.py",
            "tests/test_risk_analytics.py",
            "tests/test_risk_budget.py",
            "tests/test_factor_exposure.py",
            "tests/test_multi_account.py",
            "tests/test_intl_holdings.py",
            "tests/test_tax_engine.py",
            "tests/test_tax_awareness.py",
            "tests/test_xray_geography_lookthrough.py",
        ],
    },
    {
        "id": "advisor",
        "title": "Advisor & Research",
        "icon": "\u2637",
        "kind": "test",
        "description": "AI advisor, intent detection, research planning, legacy debate fallback (Lead Analyst v2 is primary), opportunities, and investment goals",
        "files": [
            "tests/test_advisor_core.py",
            "tests/test_advisor_intent.py",
            "tests/test_advisor_insights.py",
            "tests/test_advisor_region_filter.py",
            "tests/test_advisor_rules.py",
            "tests/test_action_plan_engine.py",
            "tests/test_action_loop.py",
            "tests/test_investment_goals.py",
            "tests/test_research_planner.py",
            "tests/test_shared_research_orchestrator.py",
            "tests/test_thesis_manager.py",
            "tests/test_debate_agent.py",
            "tests/test_debate_wiring.py",
            "tests/test_opportunities.py",
            "tests/test_copilot_tools_opportunities.py",
        ],
    },
    {
        "id": "valuation",
        "title": "Valuation & Signals",
        "icon": "\u2261",
        "kind": "test",
        "description": "Valuation models, signal monitoring, event detection, and market context",
        "files": [
            "tests/test_valuation_eval.py",
            "tests/test_reverse_dcf.py",
            "tests/test_forward_model.py",
            "tests/test_basic_financials.py",
            "tests/test_shared_fundamentals.py",
            "tests/test_shared_valuation.py",
            "tests/test_strategy_eval.py",
            "tests/test_signal_monitor.py",
            "tests/test_signal_quality_eval.py",
            "tests/test_event_monitor.py",
            "tests/test_market_context.py",
            "tests/test_valuation_backtest.py",
        ],
    },
    {
        "id": "output_sanity",
        "title": "Output Quality",
        "icon": "\u26a0",
        "kind": "eval",
        "description": "Financial reasonableness, distribution health, consistency, and bias monitoring \u2014 statistical checks on analyst outputs",
        "files": [
            "tests/test_output_sanity.py",
            "tests/test_cross_engine_consistency.py",
            "tests/test_distribution_health.py",
            "tests/test_consistency_eval.py",
            "tests/test_bias_monitoring.py",
            "tests/test_scorecard_antibias.py",
        ],
    },
    {
        "id": "infra",
        "title": "Infrastructure",
        "icon": "\u2692",
        "kind": "test",
        "description": "API routes, contracts, migrations, billing, workspace, usage tracking, scheduling, lifecycle, and data import",
        "files": [
            "tests/test_routes_advisor.py",
            "tests/test_routes_portfolio.py",
            "tests/test_routes_engines.py",
            "tests/test_api_contract.py",
            "tests/test_import_csv.py",
            "tests/test_migrations_and_run_state.py",
            "tests/test_migrations_runner.py",
            "tests/test_workers_queue.py",
            "tests/test_workers_scheduler.py",
            "tests/test_workspace.py",
            "tests/test_billing.py",
            "tests/test_usage_tracker.py",
            "tests/test_user_rankings.py",
            "tests/test_stock_demo.py",
            "tests/test_demo_seeder.py",
            "tests/test_fmp_integration.py",
            "tests/test_finnhub_rate_limit.py",
            "tests/test_market_data_policy.py",
            "tests/test_knowledge_base.py",
            "tests/test_source_registry.py",
            "tests/test_screener_region_filter.py",
            "tests/test_snaptrade.py",
            "tests/test_screenshot_extract.py",
            "tests/test_account_type.py",
            "tests/test_symbol_lifecycle.py",
            "tests/test_symbol_priority.py",
            "tests/test_symbol_enrichment.py",
            "tests/test_reanalysis_triggers.py",
            "tests/test_pipeline_orchestrator.py",
        ],
    },
    {
        "id": "evals",
        "title": "Eval Framework",
        "icon": "\u2713",
        "kind": "test",
        "description": "Eval calibration, recommendation logic, product evals, predictive accuracy, and shared modules",
        "files": [
            "tests/test_eval_calibration_unit.py",
            "tests/test_eval_recommendation_unit.py",
            "tests/test_eval_metrics.py",
            "tests/test_eval_priority2.py",
            "tests/test_eval_runner.py",
            "tests/test_eval_cohort_portfolios.py",
            "tests/test_product_eval.py",
            "tests/test_predictive_accuracy.py",
            "tests/test_external_validation.py",
            "tests/test_shared_agents.py",
            "tests/test_shared_symbol_packet.py",
            "tests/test_shared_management.py",
            "tests/test_shared_industry.py",
            "tests/test_shared_news_event.py",
            "tests/test_phase1_and_validation.py",
            "tests/test_phase1_external_ingestion.py",
            "tests/test_refactor_parity.py",
            "tests/test_sprint2_automation.py",
            "tests/test_forensic_golden.py",
        ],
    },
]


def _parse_junit_xml(xml_path: str) -> list[dict]:
    """Parse JUnit XML into a list of test result dicts."""
    tests = []
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except Exception:
        return tests

    # Handle both <testsuites><testsuite>... and <testsuite>... formats
    suites = root.findall(".//testsuite") if root.tag == "testsuites" else [root]
    if root.tag == "testsuite":
        suites = [root]

    for suite in suites:
        for tc in suite.findall("testcase"):
            classname = tc.get("classname", "")
            name = tc.get("name", "")
            duration = float(tc.get("time", "0"))

            status = "passed"
            error = None

            failure = tc.find("failure")
            if failure is not None:
                status = "failed"
                error = (failure.get("message") or failure.text or "")[:300]

            err_el = tc.find("error")
            if err_el is not None:
                status = "error"
                error = (err_el.get("message") or err_el.text or "")[:300]

            skipped = tc.find("skipped")
            if skipped is not None:
                status = "skipped"
                error = skipped.get("message")

            # Derive file and clean test name
            # pytest JUnit XML classname formats:
            #   "tests.test_file" (function-level test)
            #   "tests.test_file.TestClass" (class-level test)
            parts = classname.rsplit(".", 1)
            if len(parts) == 2 and parts[1][:1].isupper():
                # Last segment is a class name (starts with uppercase)
                file_name = parts[0].replace(".", "/") + ".py"
                class_name = parts[1]
            else:
                # No class — whole classname is the module path
                file_name = classname.replace(".", "/") + ".py"
                class_name = ""

            tests.append({
                "name": name,
                "class": class_name,
                "file": file_name,
                "status": status,
                "error": error,
                "duration_ms": round(duration * 1000, 1),
            })

    return tests


def _is_fly() -> bool:
    """Detect if running on Fly.io (pytest subprocess too slow on shared VMs)."""
    return bool(os.environ.get("FLY_APP_NAME"))


def run_category(category_id: str, timeout: int = 180) -> dict:
    """Run all tests in a category and return structured results."""
    cat = next((c for c in CATEGORIES if c["id"] == category_id), None)
    if not cat:
        return {"ok": False, "error": f"Unknown category: {category_id}"}

    if _is_fly():
        cached = get_cached_category(category_id)
        if cached:
            return cached
        return {
            "ok": True,
            "category": _cat_meta(cat),
            "tests": [],
            "files": [{"name": f, "tests": []} for f in cat["files"]],
            "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0, "pass_rate": 0},
            "duration_s": 0,
            "skipped_reason": "No cached results yet. Push to main to trigger CI, or run locally with: python scripts/push_test_results.py",
        }

    # Check which files actually exist
    existing_files = []
    for f in cat["files"]:
        full = API_DIR / f
        if full.exists():
            existing_files.append(str(full))

    if not existing_files:
        return {
            "ok": True,
            "category": _cat_meta(cat),
            "tests": [],
            "files": [],
            "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0, "pass_rate": 100},
            "duration_s": 0,
        }

    # For LLM tests, check if API key is available
    if cat.get("requires_api_key"):
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY"))
        if not has_key:
            return {
                "ok": True,
                "category": _cat_meta(cat),
                "tests": [],
                "files": [{"name": f, "tests": []} for f in cat["files"]],
                "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0, "pass_rate": 0},
                "duration_s": 0,
                "skipped_reason": "No LLM API key set (ANTHROPIC_API_KEY or OPENAI_API_KEY)",
            }

    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as f:
        xml_path = f.name

    cmd = [
        sys.executable, "-m", "pytest",
        *existing_files,
        f"--junit-xml={xml_path}",
        "-v", "--tb=short", "-q",
        "--no-header",
    ]
    if cat.get("extra_args"):
        cmd.extend(cat["extra_args"])

    env = {**os.environ, "PYTHONPATH": str(API_DIR)}

    start = time.time()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(API_DIR),
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Timed out after {timeout}s", "category": _cat_meta(cat)}
    except FileNotFoundError:
        return {"ok": False, "error": "pytest not available", "category": _cat_meta(cat)}
    finally:
        duration_s = round(time.time() - start, 2)

    # Parse results
    tests = _parse_junit_xml(xml_path)

    # Clean up
    try:
        os.unlink(xml_path)
    except OSError:
        pass

    # Group tests by file
    file_groups: dict[str, list[dict]] = {}
    for t in tests:
        fn = t["file"] or "unknown"
        # Normalize: strip leading tests/ prefix for display
        display = fn.replace("tests/", "").replace(".py", "")
        file_groups.setdefault(display, []).append(t)

    files = [
        {"name": fn, "tests": tl, "passed": sum(1 for t in tl if t["status"] == "passed"), "failed": sum(1 for t in tl if t["status"] in ("failed", "error"))}
        for fn, tl in sorted(file_groups.items())
    ]

    passed = sum(1 for t in tests if t["status"] == "passed")
    failed = sum(1 for t in tests if t["status"] == "failed")
    errors = sum(1 for t in tests if t["status"] == "error")
    skipped = sum(1 for t in tests if t["status"] == "skipped")
    total = len(tests)

    return {
        "ok": True,
        "category": _cat_meta(cat),
        "tests": tests,
        "files": files,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "skipped": skipped,
            "pass_rate": round(passed / max(total - skipped, 1) * 100, 1),
        },
        "duration_s": duration_s,
        "stdout_tail": (result.stdout or "")[-500:] if result else "",
    }


def list_categories() -> dict:
    """Return metadata for all categories without running tests."""
    return {
        "ok": True,
        "categories": [_cat_meta(c) for c in CATEGORIES],
        "total_categories": len(CATEGORIES),
        "total_files": sum(len(c["files"]) for c in CATEGORIES),
    }


def run_all_categories(timeout_per: int = 180) -> dict:
    """Run every category and return a full suite report."""
    if _is_fly():
        cached = get_cached_suite_results()
        if cached:
            return cached
        return {
            "ok": True,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "duration_s": 0,
            "summary": {
                "total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                "pass_rate": 0, "categories": len(CATEGORIES),
            },
            "categories": [
                {
                    "ok": True, "category": _cat_meta(c), "tests": [], "files": [],
                    "summary": {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "pass_rate": 0},
                    "duration_s": 0,
                    "skipped_reason": "No cached results yet. Push to main to trigger CI, or run locally with: python scripts/push_test_results.py",
                }
                for c in CATEGORIES
            ],
        }

    start = time.time()
    results = []

    for cat in CATEGORIES:
        if cat.get("requires_api_key"):
            # Skip LLM by default in full run
            results.append({
                "ok": True,
                "category": _cat_meta(cat),
                "tests": [],
                "files": [],
                "summary": {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "pass_rate": 0},
                "duration_s": 0,
                "skipped_reason": "LLM tests excluded from full suite run (use individual tab)",
            })
            continue
        r = run_category(cat["id"], timeout=timeout_per)
        results.append(r)

    duration_s = round(time.time() - start, 2)
    total = sum(r.get("summary", {}).get("total", 0) for r in results)
    passed = sum(r.get("summary", {}).get("passed", 0) for r in results)
    failed = sum(r.get("summary", {}).get("failed", 0) for r in results)
    errors = sum(r.get("summary", {}).get("errors", 0) for r in results)
    skipped = sum(r.get("summary", {}).get("skipped", 0) for r in results)

    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "duration_s": duration_s,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "skipped": skipped,
            "pass_rate": round(passed / max(total - skipped, 1) * 100, 1),
            "categories": len(CATEGORIES),
        },
        "categories": results,
    }


def _cat_meta(cat: dict) -> dict:
    """Return category metadata (without file list)."""
    return {
        "id": cat["id"],
        "title": cat["title"],
        "icon": cat["icon"],
        "kind": cat.get("kind", "test"),
        "description": cat["description"],
        "file_count": len(cat["files"]),
        "requires_api_key": cat.get("requires_api_key", False),
    }


# ---------------------------------------------------------------------------
# Cache layer: store/retrieve test results from evaluation_runs table
# ---------------------------------------------------------------------------

def cache_suite_results(results: dict) -> None:
    """Store full suite run results in evaluation_runs for later retrieval."""
    try:
        from ..db import get_engine
        from sqlalchemy import text

        eng = get_engine()
        eval_id = f"suite_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        summary_str = json.dumps(results, default=str, ensure_ascii=False)

        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                conn.execute(text("""
                    INSERT INTO evaluation_runs
                      (eval_id, eval_type, region, status, summary_json, created_at, updated_at)
                    VALUES (:eid, 'test_suite', 'us', 'complete', :summary, :now, :now)
                """), {"eid": eval_id, "summary": summary_str, "now": now})
            else:
                conn.execute(text("""
                    INSERT INTO evaluation_runs
                      (eval_id, eval_type, region, status, summary_json, created_at, updated_at)
                    VALUES (:eid, 'test_suite', 'us', 'complete', CAST(:summary AS jsonb), now(), now())
                """), {"eid": eval_id, "summary": summary_str})
            conn.commit()
        log.info("cache_suite_results: stored eval_id=%s (%d categories)",
                 eval_id, len(results.get("categories", [])))
    except Exception as e:
        log.warning("cache_suite_results failed: %s", e)


def get_cached_suite_results() -> dict | None:
    """Retrieve the most recent cached full suite run."""
    try:
        from ..db import get_engine
        from sqlalchemy import text

        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT summary_json, created_at FROM evaluation_runs
                WHERE eval_type = 'test_suite' AND status = 'complete'
                ORDER BY created_at DESC LIMIT 1
            """)).fetchone()
        if not row or not row[0]:
            return None
        data = row[0]
        if isinstance(data, str):
            data = json.loads(data)
        # Add cache metadata
        data["cached"] = True
        data["cached_at"] = str(row[1]) if row[1] else None
        return data
    except Exception as e:
        log.warning("get_cached_suite_results failed: %s", e)
        return None


def get_cached_category(category_id: str) -> dict | None:
    """Extract a single category's results from the cached full suite run."""
    cached = get_cached_suite_results()
    if not cached or not cached.get("categories"):
        return None
    for cat_result in cached["categories"]:
        cat_meta = cat_result.get("category") or {}
        if cat_meta.get("id") == category_id:
            cat_result["cached"] = True
            cat_result["cached_at"] = cached.get("cached_at")
            return cat_result
    return None
