from __future__ import annotations

from sqlalchemy import create_engine, text

from app.engines import phase1_sources
from app.engines import research_factory_store
from app.engines import production_validation
from app.migrations import runner as migration_runner


def _sqlite_engine(tmp_path):
    db_file = tmp_path / "phase1_external.db"
    return create_engine(f"sqlite:///{db_file}", future=True, connect_args={"check_same_thread": False})


def _bootstrap_engine(monkeypatch, tmp_path):
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(migration_runner, "get_engine", lambda: eng)
    migration_runner.run_migrations(engine=eng)
    monkeypatch.setattr(phase1_sources, "get_engine", lambda: eng)
    monkeypatch.setattr(production_validation, "get_engine", lambda: eng)
    monkeypatch.setattr(research_factory_store, "get_engine", lambda: eng)
    return eng


class _FakeResp:
    def __init__(self, *, text_payload: str = "", json_payload: dict | list | None = None, status_code: int = 200):
        self.text = text_payload
        self._json_payload = json_payload
        self.status_code = status_code
        self.content = text_payload.encode("utf-8")

    def raise_for_status(self):
        if int(self.status_code) >= 400:
            raise RuntimeError(f"http_{self.status_code}")

    def json(self):
        return self._json_payload or {}


def test_finra_partition_filters_pick_latest_primary_partition(monkeypatch):
    payload = {
        "partitionFields": ["weekStartDate", "tierIdentifier"],
        "availablePartitions": [
            {"partitions": ["2026-01-19", "T1"]},
            {"partitions": ["2026-01-26", "T1"]},
            {"partitions": ["2026-01-26", "T2"]},
            {"partitions": ["2026-01-12", "OTCE"]},
        ],
    }

    def fake_get(url, headers=None, timeout=None):  # noqa: ANN001
        if "partitions/group/otcMarket/name/weeklySummary" in str(url):
            return _FakeResp(json_payload=payload)
        raise AssertionError(f"unexpected GET url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)
    out = phase1_sources._fetch_finra_partition_filters("weeklySummary")
    assert out == [
        {"weekStartDate": "2026-01-26", "tierIdentifier": "T1"},
        {"weekStartDate": "2026-01-26", "tierIdentifier": "T2"},
    ]


def test_fetch_finra_dataset_parses_json_array(monkeypatch):
    payload = [
        {
            "tradeReportDate": "2026-02-19",
            "securitiesInformationProcessorSymbolIdentifier": "AAPL",
            "shortParQuantity": 100,
            "totalParQuantity": 1000,
        }
    ]

    def fake_post(url, headers=None, json=None, timeout=None):  # noqa: ANN001
        return _FakeResp(json_payload=payload)

    monkeypatch.setattr(phase1_sources.requests, "post", fake_post)
    rows = phase1_sources._fetch_finra_dataset("regShoDaily", filters={"tradeReportDate": "2026-02-19"})
    assert len(rows) == 1
    assert str(rows[0].get("tradeReportDate")) == "2026-02-19"
    assert str(rows[0].get("securitiesInformationProcessorSymbolIdentifier")) == "AAPL"


def test_finra_rows_cap_applies_source_specific_limit(monkeypatch):
    rows = [{"i": i} for i in range(10)]
    monkeypatch.setenv("FINRA_MAX_ROWS_DAILY_SHORT_VOLUME", "3")
    capped = phase1_sources._apply_finra_rows_cap(rows, source_id="finra_daily_short_volume")
    assert len(capped) == 3


def test_phase1_refresh_ingests_finra_and_fred(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)

    finra_csv = """tradeReportDate,securitiesInformationProcessorSymbolIdentifier,shortParQuantity,shortExemptParQuantity,totalParQuantity,marketCode,reportingFacilityCode
2026-02-19,AAPL,100,5,1000,Q,NQTRF
2026-02-18,AAPL,80,2,900,Q,NQTRF
"""
    fred_csv = """observation_date,DGS10
2026-02-18,4.52
2026-02-19,4.50
"""

    def fake_post(url, headers=None, json=None, timeout=None):  # noqa: ANN001
        if "regShoDaily" in str(url):
            return _FakeResp(text_payload=finra_csv)
        raise AssertionError(f"unexpected POST url: {url}")

    def fake_get(url, headers=None, timeout=None):  # noqa: ANN001
        if "fredgraph.csv" in str(url):
            return _FakeResp(text_payload=fred_csv)
        raise AssertionError(f"unexpected GET url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "post", fake_post)
    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)

    out = phase1_sources.run_phase1_sources_refresh(
        region="us",
        source_ids=["finra_daily_short_volume", "fred_api"],
        allow_external=True,
        strict=True,
    )
    assert out["ok"] is True
    assert out["sources_processed"] == 2

    latest = phase1_sources.list_latest_phase1_snapshots(region="us")
    by_source = {str(r.get("source_id")): r for r in latest}
    assert by_source["finra_daily_short_volume"]["status"] in {"ok_internal", "ok_external"}
    assert by_source["fred_api"]["status"] in {"ok_internal", "ok_external"}

    with eng.connect() as conn:
        finra_rows = conn.execute(text("SELECT COUNT(*) FROM finra_daily_short_volume")).scalar() or 0
        fred_rows = conn.execute(text("SELECT COUNT(*) FROM macro_fred_series")).scalar() or 0
        finra_latest = conn.execute(text("SELECT MAX(date) FROM finra_daily_short_volume")).scalar()
    # Latest-date filter keeps only the newest trading day for FINRA regShoDaily.
    assert int(finra_rows) == 1
    assert int(fred_rows) == 2
    assert str(finra_latest).startswith("2026-02-19")


def _capture_replace(monkeypatch, target_table):
    captured: dict[str, object] = {}
    real_replace = phase1_sources._replace_rows_for_region

    def capturing_replace(*, table_name, region, rows, insert_sql):  # noqa: ANN001
        if table_name == target_table:
            captured["sql"] = insert_sql
            captured["rows"] = [dict(r) for r in rows]
        return real_replace(table_name=table_name, region=region, rows=rows, insert_sql=insert_sql)

    monkeypatch.setattr(phase1_sources, "_replace_rows_for_region", capturing_replace)
    return captured


def test_finra_daily_short_volume_insert_idempotent_on_conflict(monkeypatch, tmp_path):
    # The Fly app + worker both run job_phase1_sources at the same cron tick. Under
    # READ COMMITTED the second writer's `DELETE WHERE region` can't see the first's
    # freshly-committed rows, so its re-INSERT collides on the unique scope index.
    # ON CONFLICT DO UPDATE must absorb the collision instead of raising.
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    captured = _capture_replace(monkeypatch, "finra_daily_short_volume")

    finra_csv = (
        "tradeReportDate,securitiesInformationProcessorSymbolIdentifier,shortParQuantity,"
        "shortExemptParQuantity,totalParQuantity,marketCode,reportingFacilityCode\n"
        "2026-02-19,AAPL,100,5,1000,Q,NQTRF\n"
    )

    def fake_post(url, headers=None, json=None, timeout=None):  # noqa: ANN001
        if "regShoDaily" in str(url):
            return _FakeResp(text_payload=finra_csv)
        raise AssertionError(f"unexpected POST url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "post", fake_post)

    out = phase1_sources.run_phase1_sources_refresh(
        region="us", source_ids=["finra_daily_short_volume"], allow_external=True, strict=True
    )
    assert out["ok"] is True
    assert captured.get("rows")

    # Second writer: same scope (region/date/symbol/market/reporting_facility), fresh
    # row_id, changed measure. Without ON CONFLICT this raises a unique violation.
    second = {**captured["rows"][0], "row_id": "second_writer", "short_volume": 777.0}
    with eng.begin() as conn:
        conn.execute(text(captured["sql"]), [second])

    with eng.connect() as conn:
        cnt = conn.execute(
            text("SELECT COUNT(*) FROM finra_daily_short_volume WHERE region='us' AND symbol='AAPL'")
        ).scalar() or 0
        vol = conn.execute(
            text("SELECT short_volume FROM finra_daily_short_volume WHERE region='us' AND symbol='AAPL'")
        ).scalar()
    assert int(cnt) == 1
    assert float(vol) == 777.0


def test_finra_ats_transparency_insert_idempotent_on_conflict(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    captured = _capture_replace(monkeypatch, "finra_ats_transparency")

    payload = [
        {
            "weekStartDate": "2026-02-16",
            "issueSymbolIdentifier": "AAPL",
            "totalWeeklyShareQuantity": 5000,
            "MPID": "XSTM",
            "summaryTypeCode": "ATS_W_SMBL_FIRM",
        }
    ]

    def fake_post(url, headers=None, json=None, timeout=None):  # noqa: ANN001
        if "weeklySummary" in str(url):
            return _FakeResp(json_payload=payload)
        raise AssertionError(f"unexpected POST url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "post", fake_post)

    out = phase1_sources.run_phase1_sources_refresh(
        region="us", source_ids=["finra_ats_transparency"], allow_external=True, strict=True
    )
    assert out["ok"] is True
    assert captured.get("rows")

    second = {**captured["rows"][0], "row_id": "second_writer", "ats_volume": 999.0}
    with eng.begin() as conn:
        conn.execute(text(captured["sql"]), [second])

    with eng.connect() as conn:
        cnt = conn.execute(
            text("SELECT COUNT(*) FROM finra_ats_transparency WHERE region='us' AND symbol='AAPL'")
        ).scalar() or 0
        vol = conn.execute(
            text("SELECT ats_volume FROM finra_ats_transparency WHERE region='us' AND symbol='AAPL'")
        ).scalar()
    assert int(cnt) == 1
    assert float(vol) == 999.0


def test_phase1_latest_snapshot_prefers_newer_update_time(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO external_source_snapshots (
                  snapshot_id, source_id, region, asof_ts, status, record_count,
                  payload_json, source_refs_json, freshness_score, error, created_at, updated_at
                ) VALUES (
                  :snapshot_id, :source_id, :region, :asof_ts, :status, :record_count,
                  :payload_json, :source_refs_json, :freshness_score, :error, :created_at, :updated_at
                )
                """
            ),
            {
                "snapshot_id": "old_1",
                "source_id": "bls_api",
                "region": "us",
                "asof_ts": "2026-02-20T12:00:00+00:00",
                "status": "no_internal_data",
                "record_count": 0,
                "payload_json": "{}",
                "source_refs_json": "[]",
                "freshness_score": 0.0,
                "error": None,
                "created_at": "2026-02-20T12:00:00+00:00",
                "updated_at": "2026-02-20T12:00:00+00:00",
            },
        )
        conn.execute(
            text(
                """
                INSERT INTO external_source_snapshots (
                  snapshot_id, source_id, region, asof_ts, status, record_count,
                  payload_json, source_refs_json, freshness_score, error, created_at, updated_at
                ) VALUES (
                  :snapshot_id, :source_id, :region, :asof_ts, :status, :record_count,
                  :payload_json, :source_refs_json, :freshness_score, :error, :created_at, :updated_at
                )
                """
            ),
            {
                "snapshot_id": "new_1",
                "source_id": "bls_api",
                "region": "us",
                "asof_ts": "2026-01-01T00:00:00+00:00",
                "status": "ok_internal",
                "record_count": 144,
                "payload_json": "{}",
                "source_refs_json": "[]",
                "freshness_score": 50.0,
                "error": None,
                "created_at": "2026-02-20T12:05:00+00:00",
                "updated_at": "2026-02-20T12:05:00+00:00",
            },
        )

    latest = phase1_sources.list_latest_phase1_snapshots(region="us")
    by_source = {str(r.get("source_id")): r for r in latest}
    assert by_source["bls_api"]["snapshot_id"] == "new_1"
    assert by_source["bls_api"]["status"] == "ok_internal"


def test_fred_refresh_applies_history_window(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    monkeypatch.setenv("FRED_HISTORY_YEARS", "1")

    fred_csv = """observation_date,DGS10
2010-01-01,3.50
2025-12-31,4.50
"""

    def fake_get(url, headers=None, timeout=None):  # noqa: ANN001
        if "fredgraph.csv" in str(url):
            return _FakeResp(text_payload=fred_csv)
        raise AssertionError(f"unexpected GET url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)

    out = phase1_sources.run_phase1_sources_refresh(
        region="us",
        source_ids=["fred_api"],
        allow_external=True,
        strict=False,
    )
    assert out["ok"] is True

    with eng.connect() as conn:
        rows = conn.execute(text("SELECT COUNT(*) FROM macro_fred_series")).scalar() or 0
        min_date = conn.execute(text("SELECT MIN(date) FROM macro_fred_series")).scalar()
    assert int(rows) == 1
    assert str(min_date).startswith("2025-12-31")


def test_treasury_refresh_dedupes_unique_keys(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    payload = {
        "data": [
            {
                "record_date": "2025-12-31",
                "country_currency_desc": "Bulgaria-Lev New",
                "exchange_rate": "1.8020",
            },
            {
                "record_date": "2025-12-31",
                "country_currency_desc": "Bulgaria-Lev New",
                "exchange_rate": "1.8020",
            },
        ]
    }

    def fake_get(url, headers=None, timeout=None):  # noqa: ANN001
        if "fiscal_service" in str(url):
            return _FakeResp(json_payload=payload)
        raise AssertionError(f"unexpected GET url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)
    out = phase1_sources.run_phase1_sources_refresh(
        region="us",
        source_ids=["treasury_fiscaldata_api"],
        allow_external=True,
        strict=False,
    )
    assert out["ok"] is True
    with eng.connect() as conn:
        rows = conn.execute(text("SELECT COUNT(*) FROM macro_treasury_series")).scalar() or 0
    assert int(rows) == 1


def test_cftc_refresh_dedupes_unique_keys(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    # [market_name, unused, report_date, market_code, ... open_interest cols]
    cftc_csv = (
        "CANADIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE,,2026-02-10,090741,,,,100,100\n"
        "CANADIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE,,2026-02-10,090741,,,,100,100\n"
    )

    def fake_get(url, headers=None, timeout=None):  # noqa: ANN001
        if "FinFutWk.txt" in str(url):
            return _FakeResp(text_payload=cftc_csv)
        raise AssertionError(f"unexpected GET url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)
    out = phase1_sources.run_phase1_sources_refresh(
        region="us",
        source_ids=["cftc_cot"],
        allow_external=True,
        strict=False,
    )
    assert out["ok"] is True
    with eng.connect() as conn:
        rows = conn.execute(text("SELECT COUNT(*) FROM macro_cftc_cot")).scalar() or 0
    assert int(rows) == 1


def test_bea_refresh_parses_quarter_timeperiod(monkeypatch, tmp_path):
    eng = _bootstrap_engine(monkeypatch, tmp_path)
    monkeypatch.setenv("BEA_API_KEY", "dummy-user-id")

    payload = {
        "BEAAPI": {
            "Results": {
                "Data": [
                    {"TimePeriod": "2025Q4", "DataValue": "12,345.6"},
                    {"TimePeriod": "2025Q4", "DataValue": "12,345.6"},
                ]
            }
        }
    }

    def fake_get(url, headers=None, timeout=None):  # noqa: ANN001
        if "apps.bea.gov/api/data" in str(url):
            return _FakeResp(json_payload=payload)
        raise AssertionError(f"unexpected GET url: {url}")

    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)

    out = phase1_sources.run_phase1_sources_refresh(
        region="us",
        source_ids=["bea_api"],
        allow_external=True,
        strict=False,
    )
    assert out["ok"] is True
    latest = phase1_sources.list_latest_phase1_snapshots(region="us")
    by_source = {str(r.get("source_id")): r for r in latest}
    assert by_source["bea_api"]["status"] in {"ok_internal", "ok_external"}
    with eng.connect() as conn:
        rows = conn.execute(text("SELECT COUNT(*) FROM macro_bea_series")).scalar() or 0
        max_date = conn.execute(text("SELECT MAX(date) FROM macro_bea_series")).scalar()
    assert int(rows) == 1
    assert str(max_date).startswith("2025-12-31")
