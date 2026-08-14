from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import pytest

from app.fund_policy.exact_outcome_panel import (
    build_common_monthly_returns,
    monthly_last,
    policy_currency_rows,
    verify_file,
    write_private_panel,
)


def test_monthly_last_selects_latest_observation() -> None:
    result = monthly_last([
        {"date": "2026-01-02", "value": "100"},
        {"date": "2026-01-30", "value": "110"},
        {"date": "2026-02-27", "value": "121"},
    ])
    assert result["2026-01"][0].isoformat() == "2026-01-30"
    assert result["2026-01"][1] == 110.0


def test_common_panel_uses_only_intersection_and_computes_returns() -> None:
    result = build_common_monthly_returns({
        "equity": [
            {"date": "2026-01-30", "value": "100"},
            {"date": "2026-02-27", "value": "110"},
            {"date": "2026-03-31", "value": "121"},
        ],
        "bonds": [
            {"date": "2025-12-31", "value": "50"},
            {"date": "2026-01-30", "value": "100"},
            {"date": "2026-02-26", "value": "101"},
            {"date": "2026-02-27", "value": "102"},
            {"date": "2026-03-31", "value": "101"},
        ],
    })
    assert [row["month"] for row in result] == ["2026-02", "2026-03"]
    assert float(result[0]["return_equity"]) == pytest.approx(0.10)
    assert float(result[0]["return_bonds"]) == pytest.approx(0.02)
    assert result[0]["source_date_bonds"] == "2026-02-27"
    assert result[0]["source_date_equity"] == "2026-02-27"


def test_duplicate_date_and_bad_hash_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unique"):
        monthly_last([
            {"date": "2026-01-02", "value": "100"},
            {"date": "2026-01-02", "value": "101"},
        ])
    path = tmp_path / "source.csv"
    path.write_text("date,value\n2026-01-02,100\n")
    with pytest.raises(ValueError, match="hash"):
        verify_file(path, "0" * 64)


def test_usd_policy_series_stops_at_sealed_fx_cutoff() -> None:
    result = policy_currency_rows(
        [
            {"date": "2026-07-24", "value": "100"},
            {"date": "2026-08-03", "value": "110"},
        ],
        source_currency="USD",
        fx_rows=[{"date": "2026-07-24", "value": "1.25"}],
    )
    assert result == [{"date": "2026-07-24", "value": "100"}]


def test_usd_per_eur_formula_divides_usd_level_by_fx() -> None:
    result = policy_currency_rows(
        [
            {"date": "2026-01-02", "value": "100"},
            {"date": "2026-01-05", "value": "110"},
        ],
        source_currency="USD",
        fx_rows=[
            {"date": "2026-01-02", "value": "1.0"},
            {"date": "2026-01-05", "value": "1.1"},
        ],
    )
    assert result[-1]["value"] == "100"


def test_private_writer_hashes_output_and_keeps_authority_closed(tmp_path: Path) -> None:
    rows = [{
        "month": "2026-02",
        "return_bonds": "0.01",
        "source_date_bonds": "2026-02-27",
        "return_equity": "0.02",
        "source_date_equity": "2026-02-27",
    }]
    target = tmp_path / "private" / "panel.csv"
    manifest = write_private_panel(
        target,
        rows,
        owner_profile_id="owner",
        source_bindings={"bonds": {"sha256": "a" * 64}, "equity": {"sha256": "b" * 64}},
        fx_binding={"sha256": "c" * 64},
    )
    assert manifest["output_sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert manifest["controls"]["allocation_authorized"] is False
    assert manifest["controls"]["trades_authorized"] is False
    with target.open(newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 1
    with pytest.raises(FileExistsError, match="one-shot"):
        write_private_panel(
            target,
            rows,
            owner_profile_id="owner",
            source_bindings={"bonds": {"sha256": "a" * 64}, "equity": {"sha256": "b" * 64}},
            fx_binding={"sha256": "c" * 64},
        )
