from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.fund_policy.issuer_measurement import (
    build_policy_currency_series,
    validate_issuer_history_lineage,
    write_private_policy_series,
)


def test_history_must_match_verified_lineage(tmp_path):
    history = tmp_path / "history.csv"
    history.write_text("date,value\n2026-01-01,100\n")
    lineage = {
        "instrument": {
            "instrument_id": "test",
            "isin": "IE0000000001",
            "currency": "EUR",
            "series_semantics": "official_nav",
        },
        "normalized_sha256": __import__("hashlib").sha256(history.read_bytes()).hexdigest(),
        "controls": {"official_source_identity_verified": True},
    }
    validate_issuer_history_lineage(
        history, lineage, instrument_id="test", isin="IE0000000001",
        currency="EUR", series_semantics="official_nav",
    )
    history.write_text("date,value\n2026-01-01,101\n")
    with pytest.raises(ValueError, match="hash"):
        validate_issuer_history_lineage(
            history, lineage, instrument_id="test", isin="IE0000000001",
            currency="EUR", series_semantics="official_nav",
        )


def test_history_rejects_cross_instrument_lineage(tmp_path):
    history = tmp_path / "history.csv"
    history.write_text("date,value\n2026-01-01,100\n")
    lineage = {
        "instrument": {"instrument_id": "other", "isin": "IE0000000002", "currency": "EUR", "series_semantics": "official_nav"},
        "normalized_sha256": __import__("hashlib").sha256(history.read_bytes()).hexdigest(),
        "controls": {"official_source_identity_verified": True},
    }
    with pytest.raises(ValueError, match="identity"):
        validate_issuer_history_lineage(
            history, lineage, instrument_id="test", isin="IE0000000001",
            currency="EUR", series_semantics="official_nav",
        )


def test_eur_series_is_rebased_without_fx():
    rows = [{"date": "2026-01-01", "value": "200"}, {"date": "2026-01-02", "value": "210"}]

    result = build_policy_currency_series(rows, source_currency="EUR", policy_currency="EUR")

    assert result == [{"date": "2026-01-01", "value": "100"}, {"date": "2026-01-02", "value": "105"}]


def test_usd_series_uses_exact_date_usd_per_eur_translation():
    issuer = [{"date": "2026-01-01", "value": "100"}, {"date": "2026-01-02", "value": "110"}]
    fx = [{"date": "2026-01-01", "value": "1.0"}, {"date": "2026-01-02", "value": "1.1"}]

    result = build_policy_currency_series(
        issuer, source_currency="USD", policy_currency="EUR", fx_rows=fx
    )

    assert result[-1]["value"] == "100"


def test_sparse_fx_fails_closed():
    start = date(2016, 1, 1)
    issuer = [
        {"date": (start + timedelta(days=offset)).isoformat(), "value": str(100 + offset)}
        for offset in range(3650)
        if (start + timedelta(days=offset)).weekday() < 5
    ]
    fx = issuer[::2]

    with pytest.raises(ValueError, match="insufficient exact-date FX coverage"):
        build_policy_currency_series(
            issuer, source_currency="USD", policy_currency="EUR", fx_rows=fx
        )


def test_private_writer_keeps_observations_out_of_manifest(tmp_path):
    rows = [{"date": "2026-01-01", "value": "100"}, {"date": "2026-01-02", "value": "101"}]

    manifest = write_private_policy_series(
        tmp_path / "private",
        instrument_id="test-instrument",
        sleeve="test_sleeve",
        source_currency="EUR",
        policy_currency="EUR",
        issuer_lineage_sha256="a" * 64,
        rows=rows,
        fx_lineage_sha256=None,
    )

    assert "observations" not in manifest
    assert manifest["controls"]["canonical_database_mutation_performed"] is False
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in (tmp_path / "private").iterdir())
