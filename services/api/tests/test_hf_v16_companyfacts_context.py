from datetime import datetime, timezone
import hashlib

from app.engines import docloader


def _payload():
    return {
        "facts": {
            "us-gaap": {
                "EarningsPerShareDiluted": {
                    "label": "Diluted EPS",
                    "units": {
                        "USD/shares": [{
                            "start": "2018-01-01",
                            "end": "2018-12-31",
                            "val": 2.5,
                            "fy": 2018,
                            "fp": "FY",
                            "form": "10-K/A",
                            "filed": "2019-03-01",
                            "accn": "0000000000-19-000001",
                            "frame": "CY2018",
                            "dimensions": {"StatementScenarioAxis": "ActualMember"},
                        }],
                    },
                },
                "EarningsPerShareBasic": {
                    "label": "Basic EPS",
                    "units": {"USD/shares": [{
                        "start": "2018-01-01", "end": "2018-12-31", "val": 2.7,
                        "form": "10-K", "filed": "2019-02-01", "accn": "basic",
                    }]},
                },
            },
        },
    }


def test_research_override_preserves_duration_dimensions_and_amendment_identity(monkeypatch):
    monkeypatch.setattr(docloader, "_now_utc", lambda: datetime(2026, 8, 18, tzinfo=timezone.utc))
    rows = docloader._extract_fact_rows_from_companyfacts_payload(
        symbol="TEST",
        cik10="1",
        cf=_payload(),
        target_run_ts=datetime(2026, 8, 18, tzinfo=timezone.utc),
        source="SEC_RESEARCH",
        source_url="https://example.invalid/companyfacts.json",
        years_back=30,
        max_rows_per_symbol=100,
        concepts_allow={"EarningsPerShareDiluted"},
        forms_allow={"10-K", "10-K/A"},
        require_accession=True,
        as_of=datetime(2026, 8, 18, tzinfo=timezone.utc),
        preserve_context_identity=True,
    )
    assert len(rows) == 1
    raw = rows[0].metadata_json["raw"]
    assert raw["start"] == "2018-01-01"
    assert raw["end"] == "2018-12-31"
    assert raw["dimensions"] == {"StatementScenarioAxis": "ActualMember"}
    assert raw["accession"] == "0000000000-19-000001"
    assert rows[0].metadata_json["context_identity_sha256"]
    assert rows[0].metadata_json["context_completeness"] == {
        "duration_start_preserved": True,
        "duration_end_preserved": True,
        "dimensions_preserved": True,
        "amendment_identity_preserved": True,
    }


def test_default_window_remains_production_configured(monkeypatch):
    monkeypatch.setattr(docloader, "_now_utc", lambda: datetime(2026, 8, 18, tzinfo=timezone.utc))
    monkeypatch.setattr(docloader, "FACTS_YEARS_BACK", 6)
    rows = docloader._extract_fact_rows_from_companyfacts_payload(
        symbol="TEST",
        cik10="1",
        cf=_payload(),
        target_run_ts=datetime(2026, 8, 18, tzinfo=timezone.utc),
        source="SEC",
        source_url="https://example.invalid/companyfacts.json",
    )
    assert rows == []


def test_default_hashes_remain_byte_compatible_with_legacy_identity():
    run_ts = datetime(2026, 8, 18, tzinfo=timezone.utc)
    raw_base = "TEST|EarningsPerShareDiluted|USD/shares|2018-12-31|accn|2.5"
    assert docloader._hash_fact(
        "TEST", "EarningsPerShareDiluted", "USD/shares", "2018-12-31",
        "accn", 2.5, run_ts, "v1",
    ) == hashlib.sha256(raw_base.encode()).hexdigest()
    canonical_base = f"TEST|EarningsPerShareDiluted|USD/shares|2018-12-31|2018|FY|10-K|{run_ts.isoformat()}"
    assert docloader._hash_fact_canonical(
        "TEST", "EarningsPerShareDiluted", "USD/shares", "2018-12-31",
        2018, "FY", "10-K", run_ts,
    ) == hashlib.sha256(canonical_base.encode()).hexdigest()


def test_context_identity_propagates_to_raw_and_canonical_hashes():
    run_ts = datetime(2026, 8, 18, tzinfo=timezone.utc)
    a = docloader._hash_fact("TEST", "EPS", "USD/shares", "2018-12-31", "a", 1.0, run_ts, "v1", "ctx-a")
    b = docloader._hash_fact("TEST", "EPS", "USD/shares", "2018-12-31", "a", 1.0, run_ts, "v1", "ctx-b")
    ca = docloader._hash_fact_canonical("TEST", "EPS", "USD/shares", "2018-12-31", 2018, "FY", "10-K", run_ts, "ctx-a")
    cb = docloader._hash_fact_canonical("TEST", "EPS", "USD/shares", "2018-12-31", 2018, "FY", "10-K", run_ts, "ctx-b")
    assert a != b
    assert ca != cb


def test_research_context_identity_distinguishes_same_value_contexts(monkeypatch):
    monkeypatch.setattr(docloader, "_now_utc", lambda: datetime(2026, 8, 18, tzinfo=timezone.utc))
    payload = _payload()
    units = payload["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"]["USD/shares"]
    second = dict(units[0])
    second["start"] = "2018-04-01"
    second["dimensions"] = {"StatementScenarioAxis": "RestatedMember"}
    units.append(second)
    rows = docloader._extract_fact_rows_from_companyfacts_payload(
        symbol="TEST", cik10="1", cf=payload,
        target_run_ts=datetime(2026, 8, 18, tzinfo=timezone.utc),
        source="SEC_RESEARCH", source_url="https://example.invalid/companyfacts.json",
        years_back=30, concepts_allow={"EarningsPerShareDiluted"},
        forms_allow={"10-K/A"}, require_accession=True,
        as_of=datetime(2026, 8, 18, tzinfo=timezone.utc), preserve_context_identity=True,
    )
    assert len(rows) == 2
    assert len({row.fact_hash for row in rows}) == 2
    assert len({row.metadata_json["context_identity_sha256"] for row in rows}) == 2


def test_research_as_of_excludes_future_filing(monkeypatch):
    monkeypatch.setattr(docloader, "_now_utc", lambda: datetime(2030, 1, 1, tzinfo=timezone.utc))
    rows = docloader._extract_fact_rows_from_companyfacts_payload(
        symbol="TEST", cik10="1", cf=_payload(),
        target_run_ts=datetime(2019, 2, 15, tzinfo=timezone.utc),
        source="SEC_RESEARCH", source_url="https://example.invalid/companyfacts.json",
        years_back=30, concepts_allow={"EarningsPerShareDiluted"},
        forms_allow={"10-K/A"}, require_accession=True,
        as_of=datetime(2019, 2, 15, tzinfo=timezone.utc), preserve_context_identity=True,
    )
    assert rows == []
