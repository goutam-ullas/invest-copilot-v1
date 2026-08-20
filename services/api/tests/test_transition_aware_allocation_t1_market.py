import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from app.fund_policy.transition_aware_allocation_t1_market import (
    build_total_return_levels,
    common_monthly_eur_levels,
    monthly_eur_levels,
    parse_dbc_distributions,
    parse_efa_distributions,
    parse_fmp_prices,
    parse_fmp_splits,
    parse_spy_distributions,
    six_month_returns,
)
from scripts.construct_transition_market_features_v1 import (
    _publish_atomic,
    _raw,
    _validate_output_scope,
    _verified_acquisition_manifest,
)


ROOT = Path(__file__).parents[1]
OFFICIAL = ROOT / ".fund-account-truth/pilot_project_owner_personal_fund/transition-aware-t1/official-issuer-fallback-v1"


def test_raw_close_distribution_and_split_reconstruction():
    prices = {
        date(2020, 1, 1): 100.0,
        date(2020, 1, 2): 49.0,
        date(2020, 1, 3): 50.0,
    }
    levels = build_total_return_levels(
        prices,
        {date(2020, 1, 3): 1.0},
        {date(2020, 1, 2): 2.0},
    )
    assert levels[date(2020, 1, 2)] == pytest.approx(0.98)
    assert levels[date(2020, 1, 3)] == pytest.approx(1.02)


def test_simultaneous_split_and_distribution_treatment():
    levels = build_total_return_levels(
        {date(2020, 1, 1): 100.0, date(2020, 1, 2): 49.0},
        {date(2020, 1, 2): 1.0},
        {date(2020, 1, 2): 2.0},
    )
    assert levels[date(2020, 1, 2)] == pytest.approx(0.99)


def test_monthly_uses_last_exact_shared_date_and_six_calendar_month_lag():
    levels = {}
    fx = {}
    for month in range(1, 8):
        day = date(2020, month, 28)
        levels[day] = float(month)
        fx[day] = 2.0
    monthly = monthly_eur_levels(levels, fx)
    returns = six_month_returns(monthly)
    assert monthly["2020-07"]["source_date"] == "2020-07-28"
    assert returns["2020-07"] == pytest.approx(6.0)


def test_price_and_split_parsers_fail_closed():
    raw = b'[{"symbol":"SPY","date":"2020-01-01","close":100}]'
    assert parse_fmp_prices(raw, "SPY") == {date(2020, 1, 1): 100.0}
    assert parse_fmp_splits(b"[]", "SPY") == {}
    with pytest.raises(ValueError):
        parse_fmp_prices(raw, "GLD")
    with pytest.raises(ValueError):
        parse_fmp_prices(b'[{"symbol":"SPY","date":"bad","close":100}]', "SPY")


def test_in_window_split_requires_exact_close():
    with pytest.raises(ValueError, match="split lacks"):
        build_total_return_levels(
            {date(2020, 1, 1): 100.0, date(2020, 1, 3): 50.0},
            {},
            {date(2020, 1, 2): 2.0},
        )


def test_in_window_distribution_requires_usable_exact_close():
    with pytest.raises(ValueError, match="distribution lacks"):
        build_total_return_levels(
            {date(2020, 1, 1): 100.0, date(2020, 1, 3): 101.0},
            {date(2020, 1, 2): 1.0},
            {},
        )
    with pytest.raises(ValueError, match="distribution lacks"):
        build_total_return_levels(
            {date(2020, 1, 1): 100.0, date(2020, 1, 2): 101.0},
            {date(2020, 1, 1): 1.0},
            {},
        )


def test_common_monthly_endpoint_forces_equal_core_dates():
    levels = {
        "SPY": {date(2020, 1, 30): 1.0, date(2020, 1, 31): 2.0},
        "GLD": {date(2020, 1, 30): 1.0},
        "DBC": {date(2020, 1, 30): 1.0, date(2020, 1, 31): 2.0},
    }
    result = common_monthly_eur_levels(
        levels, {date(2020, 1, 30): 2.0, date(2020, 1, 31): 2.0}
    )
    assert {result[symbol]["2020-01"]["source_date"] for symbol in levels} == {
        "2020-01-30"
    }


def test_fx_direction_malformed_fx_and_empty_common_panel():
    result = monthly_eur_levels(
        {date(2020, 1, 1): 2.0}, {date(2020, 1, 1): 4.0}
    )
    assert result["2020-01"]["eur_total_return_level"] == pytest.approx(0.5)
    with pytest.raises(ValueError):
        monthly_eur_levels({date(2020, 1, 1): 2.0}, {date(2020, 1, 1): float("nan")})
    with pytest.raises(ValueError, match="no shared"):
        common_monthly_eur_levels(
            {"SPY": {date(2020, 1, 1): 1.0}, "GLD": {date(2020, 1, 2): 1.0}},
            {date(2020, 1, 1): 1.0, date(2020, 1, 2): 1.0},
        )


def test_actual_official_parsers_and_gld_semantic_manifest():
    spy = parse_spy_distributions((OFFICIAL / "spy-historical-distributions.xlsx").read_bytes())
    efa = parse_efa_distributions((OFFICIAL / "efa-official-product-page.html").read_bytes())
    dbc = parse_dbc_distributions((OFFICIAL / "dbc-official-distributions.json").read_bytes())
    assert (len(spy), min(spy), max(spy)) == (135, date(1993, 3, 19), date(2026, 6, 18))
    assert (len(efa), min(efa), max(efa)) == (46, date(2001, 10, 2), date(2026, 6, 15))
    assert (len(dbc), min(dbc), max(dbc)) == (8, date(2007, 12, 17), date(2025, 12, 22))
    manifest_path = ROOT.parents[1] / "docs/fund/transition-aware-allocation-t1-official-source-manifest-v1-2026-08-16.json"
    manifest = json.loads(manifest_path.read_text())
    gld = next(row for row in manifest["sources"] if row["symbol"] == "GLD")
    assert gld["content_sanity"]["ordinary_shareholder_distribution_count"] == 0
    assert "raw share prices" in gld["known_by_conclusion"]


def test_hash_manifest_scope_and_atomic_publication_fail_closed(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.write_bytes(b"abc")
    assert _raw(source, hashlib.sha256(b"abc").hexdigest()) == b"abc"
    with pytest.raises(ValueError, match="hash mismatch"):
        _raw(source, "0" * 64)

    payload = {"records": [], "authority": {}}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    raw = json.dumps({**payload, "manifest_sha256": hashlib.sha256(canonical).hexdigest()}).encode()
    assert _verified_acquisition_manifest(raw)["records"] == []
    with pytest.raises(ValueError, match="self-hash"):
        _verified_acquisition_manifest(raw.replace(b'"records": []', b'"records": [1]'))

    clean = {"authority": {key: False for key in (
        "labels", "outcomes", "model_fit", "selection", "allocation",
        "deployment", "orders", "trades",
    )}, "rows": [{"month": "2020-01"}]}
    _validate_output_scope(clean)
    with pytest.raises(ValueError, match="prohibited"):
        _validate_output_scope({**clean, "label": "x"})

    output = tmp_path / "panel.json"
    _publish_atomic(output, b"ok")
    assert output.read_bytes() == b"ok"
    with pytest.raises(ValueError, match="appeared"):
        _publish_atomic(output, b"new")
    assert output.read_bytes() == b"ok"
    assert not list(tmp_path.glob("tmp*"))

    broken = tmp_path / "broken.json"
    monkeypatch.setattr("scripts.construct_transition_market_features_v1.os.fsync", lambda _fd: (_ for _ in ()).throw(OSError("fail")))
    with pytest.raises(OSError):
        _publish_atomic(broken, b"no")
    assert not broken.exists()
