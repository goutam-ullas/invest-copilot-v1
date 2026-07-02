# tests/test_backfill_company_facts_guard.py
"""PR-0.5 — the concept-shadowing guard in the deep companyfacts backfill.

Validates probe/detect against the REAL forward_model._fetch_concept
first-alias-with-rows-wins resolution, reproducing the regression the guard
exists to catch: a deep backfill inserting rows for a deprecated alias that
sits EARLIER in the priority list than the modern tag a filer uses today,
silently truncating the live LA's fundamental history.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib

import pytest
from sqlalchemy import create_engine, text

# The script imports docloader, which builds an OpenAI client at import time
# from the already-frozen Settings — give it a dummy key so the test runs
# without a local .env (worktrees don't carry one).
os.environ.setdefault("OPENAI_API_KEY", "test-dummy-key")
from app.core import config as _config  # noqa: E402

if not getattr(_config.settings, "OPENAI_API_KEY", ""):
    object.__setattr__(_config.settings, "OPENAI_API_KEY", "test-dummy-key")

_SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "backfill_company_facts_universe.py"
_spec = importlib.util.spec_from_file_location("backfill_company_facts_universe", _SCRIPT)
bf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bf)


@pytest.fixture
def eng(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                concept TEXT NOT NULL,
                unit TEXT,
                value REAL,
                period_end TEXT,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed TEXT,
                accn TEXT,
                target_run_ts TEXT
            )
        """))
    return engine


def _seed_fact(conn, symbol: str, concept: str, period_end: str, value: float,
               target_run_ts: str | None = None):
    conn.execute(text(
        "INSERT INTO company_facts (symbol, concept, unit, value, period_end, "
        "fy, fp, form, target_run_ts) "
        "VALUES (:s, :c, 'USD', :v, :pe, :fy, 'FY', '10-K', :trt)"
    ), {"s": symbol, "c": concept, "v": value, "pe": period_end,
        "pe2": period_end, "fy": int(period_end[:4]), "trt": target_run_ts})


class TestDetectRegressions:
    def test_no_change_is_clean(self):
        snap = {"revenue": {"concept": "Revenues", "latest_period_end": "2025-09-30", "n_rows": 6}}
        assert bf.detect_regressions(snap, snap) == []

    def test_deeper_history_same_concept_is_clean(self):
        before = {"revenue": {"concept": "Revenues", "latest_period_end": "2025-09-30", "n_rows": 6}}
        after = {"revenue": {"concept": "Revenues", "latest_period_end": "2025-09-30", "n_rows": 20}}
        assert bf.detect_regressions(before, after) == []

    def test_latest_regression_flagged(self):
        before = {"revenue": {"concept": "RevenueFromContractWithCustomerExcludingAssessedTax",
                              "latest_period_end": "2025-09-30", "n_rows": 6}}
        after = {"revenue": {"concept": "Revenues",
                             "latest_period_end": "2016-09-30", "n_rows": 8}}
        regs = bf.detect_regressions(before, after)
        assert len(regs) == 1
        assert regs[0]["kind"] == "latest_period_regressed"
        assert regs[0]["after_concept"] == "Revenues"

    def test_lost_resolution_flagged(self):
        before = {"cfo": {"concept": "NetCashProvidedByUsedInOperatingActivities",
                          "latest_period_end": "2025-09-30", "n_rows": 6}}
        regs = bf.detect_regressions(before, {})
        assert regs[0]["kind"] == "lost_resolution"

    def test_new_metric_after_ingest_is_clean(self):
        after = {"capex": {"concept": "PaymentsToAcquirePropertyPlantAndEquipment",
                           "latest_period_end": "2025-09-30", "n_rows": 15}}
        assert bf.detect_regressions({}, after) == []


class TestShadowingEndToEnd:
    """Reproduce the real failure mode through the real _fetch_concept."""

    def test_deprecated_alias_shadows_modern_concept(self, eng):
        with eng.begin() as conn:
            # Modern filer: only the post-2018 revenue tag, recent years
            for year in (2023, 2024, 2025):
                _seed_fact(conn, "AAPL",
                           "RevenueFromContractWithCustomerExcludingAssessedTax",
                           f"{year}-09-30", 4e11)
        with eng.connect() as conn:
            before = bf.probe_symbol(conn, "AAPL")
        assert before["revenue"]["latest_period_end"] == "2025-09-30"

        # Deep backfill inserts old rows for "Revenues" — which sits FIRST in
        # the priority list → first-match now resolves to the stale alias.
        with eng.begin() as conn:
            for year in (2010, 2011, 2012):
                _seed_fact(conn, "AAPL", "Revenues", f"{year}-09-30", 1e11,
                           target_run_ts="2026-07-02T00:00:00+00:00")
        with eng.connect() as conn:
            after = bf.probe_symbol(conn, "AAPL")
        assert after["revenue"]["concept"] == "Revenues"          # the shadowing
        assert after["revenue"]["latest_period_end"] == "2012-09-30"

        regs = bf.detect_regressions(before, after)
        assert any(r["kind"] == "latest_period_regressed" and
                   r["after_concept"] == "Revenues" for r in regs)

    def test_repair_deletes_only_campaign_rows_and_restores(self, eng):
        campaign = "2026-07-02T00:00:00+00:00"
        with eng.begin() as conn:
            for year in (2023, 2024, 2025):
                _seed_fact(conn, "AAPL",
                           "RevenueFromContractWithCustomerExcludingAssessedTax",
                           f"{year}-09-30", 4e11)
        with eng.connect() as conn:
            before = bf.probe_symbol(conn, "AAPL")
        with eng.begin() as conn:
            for year in (2010, 2011):
                _seed_fact(conn, "AAPL", "Revenues", f"{year}-09-30", 1e11,
                           target_run_ts=campaign)
            # a pre-existing (non-campaign) row for another concept must survive
            _seed_fact(conn, "AAPL", "NetIncomeLoss", "2025-09-30", 9e10)

        with eng.connect() as conn:
            from datetime import datetime
            deleted = bf.repair_shadowing(
                conn, "AAPL", "Revenues",
                datetime.fromisoformat(campaign))
        assert deleted == 2
        with eng.connect() as conn:
            after = bf.probe_symbol(conn, "AAPL")
            n_other = conn.execute(text(
                "SELECT COUNT(*) FROM company_facts WHERE concept = 'NetIncomeLoss'"
            )).scalar()
        assert bf.detect_regressions(before, after) == []
        assert after["revenue"]["latest_period_end"] == "2025-09-30"
        assert n_other == 1

    def test_cascading_shadowing_repaired_iteratively(self, eng):
        """The AMD failure mode: after deleting the first offending alias,
        the NEXT deprecated alias (also backfilled) takes over. Repair must
        loop until the before-state is restored."""
        from datetime import datetime
        campaign_iso = "2026-07-02T00:00:00+00:00"
        campaign = datetime.fromisoformat(campaign_iso)
        with eng.begin() as conn:
            # Modern filer tags only "Depreciation" (LAST in the d_and_a list)
            for year in (2023, 2024, 2025):
                _seed_fact(conn, "AMD", "Depreciation", f"{year}-12-31", 1e9)
        with eng.connect() as conn:
            before = bf.probe_symbol(conn, "AMD")
        assert before["d_and_a"]["concept"] == "Depreciation"

        # Backfill adds old rows for TWO earlier aliases in the priority list
        with eng.begin() as conn:
            for year in (2010, 2011):
                _seed_fact(conn, "AMD", "DepreciationDepletionAndAmortization",
                           f"{year}-12-31", 8e8, target_run_ts=campaign_iso)
                _seed_fact(conn, "AMD", "DepreciationAndAmortization",
                           f"{year}-12-31", 8e8, target_run_ts=campaign_iso)

        repairs, residual = bf.repair_cascading(eng, "AMD", before, campaign)
        assert residual == []
        assert {r["concept"] for r in repairs} == {
            "DepreciationDepletionAndAmortization", "DepreciationAndAmortization"}
        with eng.connect() as conn:
            after = bf.probe_symbol(conn, "AMD")
        assert after["d_and_a"]["concept"] == "Depreciation"
        assert after["d_and_a"]["latest_period_end"] == "2025-12-31"

    def test_repair_pass_without_snapshot(self, eng):
        """Snapshot-free repair-pass: detects the shadowing signature
        (first-match alias staler than a later alias + has campaign rows)."""
        from datetime import datetime
        campaign_iso = "2026-07-02T00:00:00+00:00"
        campaign = datetime.fromisoformat(campaign_iso)
        with eng.begin() as conn:
            for year in (2023, 2024, 2025):
                _seed_fact(conn, "NVDA",
                           "RevenueFromContractWithCustomerExcludingAssessedTax",
                           f"{year}-01-28", 5e10)
            for year in (2010, 2011):
                _seed_fact(conn, "NVDA", "Revenues", f"{year}-01-28", 3e9,
                           target_run_ts=campaign_iso)
        repairs = bf.repair_pass_symbol(eng, "NVDA", campaign)
        assert any(r["concept"] == "Revenues" for r in repairs)
        with eng.connect() as conn:
            after = bf.probe_symbol(conn, "NVDA")
        assert after["revenue"]["concept"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
        # legitimate pre-campaign states are untouched: re-run is a no-op
        assert bf.repair_pass_symbol(eng, "NVDA", campaign) == []

    def test_deepening_same_concept_never_flags(self, eng):
        """The intended effect — old rows for the SAME resolved concept —
        must pass the guard untouched."""
        with eng.begin() as conn:
            for year in (2023, 2024, 2025):
                _seed_fact(conn, "KO", "Revenues", f"{year}-12-31", 4.5e10)
        with eng.connect() as conn:
            before = bf.probe_symbol(conn, "KO")
        with eng.begin() as conn:
            for year in range(2008, 2023):
                _seed_fact(conn, "KO", "Revenues", f"{year}-12-31", 3e10,
                           target_run_ts="2026-07-02T00:00:00+00:00")
        with eng.connect() as conn:
            after = bf.probe_symbol(conn, "KO")
        assert bf.detect_regressions(before, after) == []
        assert after["revenue"]["n_rows"] > before["revenue"]["n_rows"]
