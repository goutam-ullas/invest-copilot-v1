from datetime import datetime, timezone

from sqlalchemy import create_engine, text

from app.fund_policy.ecb_history import (
    EcbHistoryClient, EcbVintageObservation, ingest_ecb_histories, parse_ecb_history_rows,
    summarize_ecb_histories,
)
from app.migrations.versions.v20260804_0239_fund_account_independent_foundation import upgrade
from app.migrations.versions.v20260806_0248_macro_vintage_manifests import (
    upgrade as ensure_manifest_schema,
)


def test_parse_ecb_history_requires_valid_from_and_normalizes_month():
    parsed, skipped = parse_ecb_history_rows("HICP.M.NL", [{
        "TIME_PERIOD": "2025-01", "OBS_VALUE": "97.09",
        "VALID_FROM": "2026-02-03T18:49:05.000+01:00", "ACTION": "Replace",
    }, {
        "TIME_PERIOD": "2025-02", "OBS_VALUE": "98", "VALID_FROM": "",
    }])
    assert parsed == [EcbVintageObservation(
        "HICP.M.NL", "2025-01-01", "2026-02-03T18:49:05.000+01:00",
        97.09, "Replace",
    )]
    assert skipped == 1


def test_ecb_client_rejects_zero_attempts():
    try:
        EcbHistoryClient(max_attempts=0)
    except ValueError as exc:
        assert str(exc) == "max_attempts must be at least 1"
    else:
        raise AssertionError("zero request attempts must be rejected")


class _Client:
    def history(self, flow, key):
        return ([EcbVintageObservation(
            f"{flow}.{key}", "2025-01-01", "2025-02-12T10:00:00+01:00",
            3.1, "Replace",
        )], 0)


class _OutOfOrderAvailabilityClient:
    def history(self, flow, key):
        return ([
            EcbVintageObservation(
                f"{flow}.{key}", "2024-01-01", "2026-01-01T00:00:00+00:00",
                3.1, "Replace",
            ),
            EcbVintageObservation(
                f"{flow}.{key}", "2025-01-01", "2025-02-01T00:00:00+00:00",
                3.2, "Replace",
            ),
        ], 0)


def test_ecb_ingestion_is_idempotent_and_summarized():
    engine = create_engine("sqlite:///:memory:")
    kwargs = dict(
        client=_Client(), research_profile_id="research_v1",
        source_registry_hash="registry", series_specs=[{
            "flow": "IRS", "key": "M.NL.L.L40.CI.0000.EUR.N.Z",
            "role": "nl_sovereign_yield",
        }], retrieved_at=datetime(2026, 8, 4, tzinfo=timezone.utc),
    )
    with engine.begin() as conn:
        upgrade(conn)
        ensure_manifest_schema(conn)
        first = ingest_ecb_histories(conn, **kwargs)
        second = ingest_ecb_histories(conn, **kwargs)
        count = conn.execute(text(
            "SELECT COUNT(*) FROM fund_macro_source_vintages"
        )).scalar_one()
        summary = summarize_ecb_histories(conn, research_profile_id="research_v1")
    assert count == 1
    assert first["attempted_rows"] == first["inserted_rows"] == 1
    assert second["attempted_rows"] == 1
    assert second["inserted_rows"] == second["vintage_rows"] == 0
    assert summary["series_count"] == 1
    assert summary["vintage_rows"] == 1
    assert len(summary["content_hash"]) == 64


class _ConflictingClient(_Client):
    def history(self, flow, key):
        observations, skipped = super().history(flow, key)
        item = observations[0]
        return ([item, EcbVintageObservation(
            item.series_id, item.observation_date, item.available_at,
            item.value + 1, item.action,
        )], skipped)


def test_ecb_conflicting_duplicate_is_atomic_under_append_only_schema():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        ensure_manifest_schema(conn)
        try:
            ingest_ecb_histories(
                conn, client=_ConflictingClient(), research_profile_id="research_v1",
                source_registry_hash="registry", series_specs=[{
                    "flow": "IRS", "key": "M.NL", "role": "test",
                }],
            )
        except ValueError as exc:
            assert "conflicting duplicate" in str(exc)
        else:
            raise AssertionError("conflicting duplicate must fail")
        assert conn.execute(text(
            "SELECT COUNT(*) FROM fund_macro_source_vintages"
        )).scalar_one() == 0


def test_ecb_duplicate_series_specs_are_rejected_atomically():
    engine = create_engine("sqlite:///:memory:")
    spec = {"flow": "IRS", "key": "M.NL", "role": "test"}
    with engine.begin() as conn:
        upgrade(conn)
        ensure_manifest_schema(conn)
        try:
            ingest_ecb_histories(
                conn, client=_Client(), research_profile_id="research_v1",
                source_registry_hash="registry", series_specs=[spec, spec],
            )
        except ValueError as exc:
            assert "duplicate ECB series specification" in str(exc)
        else:
            raise AssertionError("duplicate series specifications must fail")
        assert conn.execute(text(
            "SELECT COUNT(*) FROM fund_macro_source_vintages"
        )).scalar_one() == 0


def test_ecb_ingestion_summarizes_true_availability_extrema():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        upgrade(conn)
        result = ingest_ecb_histories(
            conn, client=_OutOfOrderAvailabilityClient(),
            research_profile_id="research_v1", source_registry_hash="registry",
            series_specs=[{"flow": "IRS", "key": "test", "role": "test"}],
        )
    series = result["series"]["IRS.test"]
    assert series["first_available_at"] == "2025-02-01T00:00:00+00:00"
    assert series["last_available_at"] == "2026-01-01T00:00:00+00:00"
