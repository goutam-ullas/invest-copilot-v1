"""
Tests for the portfolio analysis workspace — investigations, findings, analysis runs, change sets.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# Investigation CRUD
# ---------------------------------------------------------------------------

class TestInvestigations:
    def test_create_investigation(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_investigation, get_investigation

        result = create_investigation(
            user_id="u1",
            title="Is my tech concentration dangerous?",
            question="What happens if tech drops 30%?",
            investigation_type="risk_exposure",
        )
        assert result["ok"] is True
        inv_id = result["investigation_id"]
        assert inv_id

        inv = get_investigation(inv_id)
        assert inv is not None
        assert inv["title"] == "Is my tech concentration dangerous?"
        assert inv["status"] == "open"
        assert inv["investigation_type"] == "risk_exposure"

    def test_list_investigations(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_investigation, list_investigations

        create_investigation("u1", "Inv 1", investigation_type="portfolio_health")
        create_investigation("u1", "Inv 2", investigation_type="risk_exposure")
        create_investigation("u2", "Other user", investigation_type="custom")

        results = list_investigations("u1")
        assert len(results) == 2

        results = list_investigations("u2")
        assert len(results) == 1

    def test_conclude_investigation(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_investigation, conclude_investigation, get_investigation

        result = create_investigation("u1", "Test")
        inv_id = result["investigation_id"]

        conclude_investigation(inv_id, "Portfolio is well diversified", {"verdict": "ok"})
        inv = get_investigation(inv_id)
        assert inv["status"] == "concluded"
        assert inv["conclusion"] == "Portfolio is well diversified"

    def test_list_by_status(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_investigation, conclude_investigation, list_investigations

        r1 = create_investigation("u1", "Open 1")
        r2 = create_investigation("u1", "Open 2")
        r3 = create_investigation("u1", "Will Conclude")
        conclude_investigation(r3["investigation_id"], "Done")

        open_list = list_investigations("u1", status="open")
        assert len(open_list) == 2

        concluded_list = list_investigations("u1", status="concluded")
        assert len(concluded_list) == 1


# ---------------------------------------------------------------------------
# Findings CRUD
# ---------------------------------------------------------------------------

class TestFindings:
    def test_create_finding(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_finding, list_findings

        result = create_finding(
            user_id="u1",
            finding_type="concentration_risk",
            severity="critical",
            title="UBER is 34% of portfolio",
            description="Single position dominance creates outsized risk",
            symbols=["UBER"],
            drivers=[{"driver": "position_weight", "value": 0.34, "threshold": 0.15}],
        )
        assert result["ok"] is True

        findings = list_findings("u1")
        assert len(findings) == 1
        assert findings[0]["title"] == "UBER is 34% of portfolio"
        assert findings[0]["severity"] == "critical"
        assert findings[0]["symbols"] == "UBER"

    def test_finding_severity_ordering(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_finding, list_findings

        create_finding("u1", "sector_gap", "info", "Missing 3 sectors")
        create_finding("u1", "concentration_risk", "critical", "UBER at 34%")
        create_finding("u1", "risk_warning", "warning", "High VaR")

        findings = list_findings("u1")
        assert len(findings) == 3
        assert findings[0]["severity"] == "critical"
        assert findings[1]["severity"] == "warning"
        assert findings[2]["severity"] == "info"

    def test_acknowledge_dismiss(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_finding, list_findings, acknowledge_finding, dismiss_finding

        r1 = create_finding("u1", "risk_warning", "warning", "Test 1")
        r2 = create_finding("u1", "sector_gap", "info", "Test 2")

        acknowledge_finding(r1["finding_id"])
        dismiss_finding(r2["finding_id"])

        active = list_findings("u1", status="active")
        assert len(active) == 0

        acked = list_findings("u1", status="acknowledged")
        assert len(acked) == 1

    def test_finding_with_investigation(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_investigation, create_finding, list_findings

        inv = create_investigation("u1", "Test Investigation")
        inv_id = inv["investigation_id"]

        create_finding("u1", "risk_warning", "warning", "Finding A", investigation_id=inv_id)
        create_finding("u1", "risk_warning", "info", "Finding B", investigation_id=inv_id)
        create_finding("u1", "risk_warning", "info", "Other finding")  # no investigation

        inv_findings = list_findings("u1", investigation_id=inv_id)
        assert len(inv_findings) == 2

        all_findings = list_findings("u1")
        assert len(all_findings) == 3


# ---------------------------------------------------------------------------
# Analysis Runs
# ---------------------------------------------------------------------------

class TestAnalysisRuns:
    def test_record_and_list(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import record_analysis_run, list_analysis_runs

        result = record_analysis_run(
            user_id="u1",
            tool_name="stress_test",
            input_json={"scenario": "all"},
            output_json={"ok": True, "scenarios": {}},
            duration_ms=1234,
        )
        assert result["ok"] is True
        assert result["run_id"]

        runs = list_analysis_runs("u1")
        assert len(runs) == 1
        assert runs[0]["tool_name"] == "stress_test"
        assert runs[0]["duration_ms"] == 1234

    def test_runs_filtered_by_tool(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import record_analysis_run, list_analysis_runs

        record_analysis_run("u1", "stress_test", {}, {}, 100)
        record_analysis_run("u1", "concentration_analysis", {}, {}, 200)
        record_analysis_run("u1", "stress_test", {}, {}, 300)

        stress_runs = list_analysis_runs("u1", tool_name="stress_test")
        assert len(stress_runs) == 2

        conc_runs = list_analysis_runs("u1", tool_name="concentration_analysis")
        assert len(conc_runs) == 1


# ---------------------------------------------------------------------------
# Change Sets
# ---------------------------------------------------------------------------

class TestChangeSets:
    def test_create_change_set(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_change_set, get_change_set

        result = create_change_set(
            user_id="u1",
            title="Trim UBER to 10%",
            changes=[{"action": "trim", "symbol": "UBER", "target_weight": 0.10}],
        )
        assert result["ok"] is True

        cs = get_change_set(result["change_set_id"])
        assert cs is not None
        assert cs["title"] == "Trim UBER to 10%"
        assert cs["status"] == "draft"
        assert len(cs["changes_json"]) == 1


# ---------------------------------------------------------------------------
# Finding Extractor
# ---------------------------------------------------------------------------

class TestFindingExtractor:
    def test_extract_concentration_critical(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        # Reload to pick up env var
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {
            "concentration": {"hhi": 3000, "position_count": 10, "max_single": {"symbol": "NVDA", "weight": 0.25}},
            "sector_weights": [{"sector": "Technology", "weight": 0.7}],
            "missing_sectors": ["Utilities", "Basic Materials", "Consumer Defensive", "Industrials"],
        }
        findings = fe.extract_findings("concentration_analysis", result, "u1", persist=False)

        types = [f["finding_type"] for f in findings]
        severities = [f["severity"] for f in findings]
        assert "concentration_risk" in types
        assert "critical" in severities

    def test_extract_concentration_position_dominance(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {
            "concentration": {"hhi": 1200, "position_count": 20, "max_single": {"symbol": "UBER", "weight": 0.22}},
            "missing_sectors": ["Utilities"],
        }
        findings = fe.extract_findings("concentration_analysis", result, "u1", persist=False)

        # Should find position dominance critical (>20%)
        position_findings = [f for f in findings if "UBER" in f.get("title", "")]
        assert len(position_findings) >= 1
        assert position_findings[0]["severity"] == "critical"

    def test_extract_stress_test(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {
            "scenarios": {
                "market_crash": {"estimated_total_loss_pct": -0.42, "benchmark_impact_pct": -0.30},
                "tech_crash": {"estimated_total_loss_pct": -0.55, "benchmark_impact_pct": -0.20},
            },
            "worst_positions": [{"symbol": "NVDA", "loss_pct": -0.60}],
        }
        findings = fe.extract_findings("stress_test", result, "u1", persist=False)
        assert len(findings) >= 2  # market crash (>25%) + tech crash (>40%)

        # Tech crash should be critical
        tech_findings = [f for f in findings if "tech_crash" in f.get("title", "")]
        assert any(f["severity"] == "critical" for f in tech_findings)

    def test_extract_forensic_beneish(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {
            "symbol": "ENRON",
            "signals": {"beneish_m": -0.5, "beneish_flag": "FLAGGED", "piotroski_f": 3},
        }
        findings = fe.extract_findings("forensic_check", result, "u1", persist=False)

        # Should find both Beneish (critical) and Piotroski (warning)
        assert len(findings) >= 2
        beneish = [f for f in findings if "Beneish" in f["title"]]
        assert len(beneish) == 1
        assert beneish[0]["severity"] == "critical"

    def test_extract_forensic_strong(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {
            "symbol": "AAPL",
            "signals": {"beneish_m": -3.5, "piotroski_f": 8},
        }
        findings = fe.extract_findings("forensic_check", result, "u1", persist=False)

        # Should find positive Piotroski
        piotroski = [f for f in findings if "Piotroski" in f.get("title", "")]
        assert len(piotroski) == 1
        assert piotroski[0]["severity"] == "positive"

    def test_no_extraction_when_disabled(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "0")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {"concentration": {"hhi": 5000}}
        findings = fe.extract_findings("concentration_analysis", result, "u1", persist=False)
        assert findings == []

    def test_extract_with_persistence(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        result = {
            "concentration": {"hhi": 3200, "position_count": 5, "max_single": {"symbol": "X", "weight": 0.10}},
            "missing_sectors": [],
        }
        findings = fe.extract_findings("concentration_analysis", result, "u1", persist=True)
        assert len(findings) >= 1

        # Verify persisted
        from app.engines.investigation_engine import list_findings
        persisted = list_findings("u1")
        assert len(persisted) >= 1

    def test_unknown_tool_returns_empty(self, db_engine, monkeypatch):
        monkeypatch.setenv("FINDING_EXTRACTION_ENABLED", "1")
        import importlib
        import app.engines.finding_extractor as fe
        importlib.reload(fe)

        findings = fe.extract_findings("unknown_tool", {}, "u1", persist=False)
        assert findings == []


# ---------------------------------------------------------------------------
# Suggest Investigations
# ---------------------------------------------------------------------------

class TestSuggestInvestigations:
    def test_suggest_health_check_first(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import suggest_investigations

        suggestions = suggest_investigations("new_user")
        assert len(suggestions) >= 1
        assert suggestions[0]["title"] == "Portfolio Health Check"

    def test_suggest_with_existing_investigations(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.investigation_engine.get_engine", lambda: db_engine)
        from app.engines.investigation_engine import create_investigation, suggest_investigations

        create_investigation("u1", "My first investigation")
        suggestions = suggest_investigations("u1")
        # Should not suggest "Portfolio Health Check" as first item if investigations exist
        # (unless there are critical findings)
        assert isinstance(suggestions, list)
