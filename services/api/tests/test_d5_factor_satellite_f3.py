from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.fund_policy import d5_factor_satellite_f3 as f3


REPO_ROOT = Path(__file__).resolve().parents[3]
DECLARATION = REPO_ROOT / "docs/fund" / f3.DECLARATION_NAME
LIQUID_HOURS = {
    symbol: "20260816:CLOSED;20260817:0900-20260817:1730;20260818:0900-20260818:1730"
    for symbol in f3.INSTRUMENTS
}


def _freeze(monkeypatch, value: str):
    monkeypatch.setattr(f3, "_utc_now", lambda: datetime.fromisoformat(value))


def _marks(day="2026-08-17", received="13:15:00+02:00"):
    return {
        label: {
            **identity,
            "currency": "EUR",
            "source": f3.SOURCE,
            "exchange_at": f"{day}T{received}",
            "received_at": f"{day}T{received}",
            "bid": 100.0,
            "ask": 100.1,
        }
        for label, identity in f3.INSTRUMENTS.items()
    }


def _commit(tmp_path, monkeypatch, day="2026-08-17"):
    _freeze(monkeypatch, "2026-08-16T12:00:00+02:00")
    return f3.write_session_commitment(
        tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION,
        session_date=day, liquid_hours_by_symbol=LIQUID_HOURS,
    )


def test_declaration_binds_complete_contract_identity_and_quote_policy():
    result = f3.build_declaration(REPO_ROOT)
    assert result["schema_version"] == "3.0"
    assert result["instruments"]["IS3R"] == {
        "isin": "IE00BP3QZ825", "con_id": 183908189, "exchange": "IBIS2",
        "symbol": "IWMO", "local_symbol": "IS3R", "primary_exchange": "BVME.ETF",
    }
    assert result["sampling"]["maximum_cross_instrument_receipt_skew_seconds"] == 2
    assert result["sampling"]["exchange_timestamp_semantics"] == "last_bid_ask_state_change"
    assert len(result["evidence"]) == 3
    assert not any(value for key, value in result["authority"].items() if key != "research_only")


def test_commitment_must_precede_window_and_use_exact_common_session(tmp_path, monkeypatch):
    path, _ = _commit(tmp_path, monkeypatch)
    payload = json.loads(path.read_text())
    assert payload["window_open"] == "2026-08-17T13:10:00+02:00"
    assert path.stat().st_mode & 0o777 == 0o600
    _freeze(monkeypatch, "2026-08-17T13:10:00+02:00")
    with pytest.raises(ValueError, match="precede"):
        f3.write_session_commitment(
            tmp_path / "late", repo_root=REPO_ROOT, declaration_path=DECLARATION,
            session_date="2026-08-17", liquid_hours_by_symbol=LIQUID_HOURS,
        )
    bad = dict(LIQUID_HOURS)
    bad["IS3R"] = "20260817:1000-20260817:1730"
    _freeze(monkeypatch, "2026-08-16T12:00:00+02:00")
    with pytest.raises(ValueError, match="sessions differ"):
        f3.write_session_commitment(
            tmp_path / "different", repo_root=REPO_ROOT, declaration_path=DECLARATION,
            session_date="2026-08-17", liquid_hours_by_symbol=bad,
        )


def test_outcome_requires_commitment_current_window_and_exact_declaration(tmp_path, monkeypatch):
    _freeze(monkeypatch, "2026-08-17T13:15:01+02:00")
    with pytest.raises(ValueError, match="commitment"):
        f3.write_session_record(
            tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION,
            session_date="2026-08-17", marks=_marks(),
        )
    _commit(tmp_path, monkeypatch)
    _freeze(monkeypatch, "2026-08-17T13:15:01+02:00")
    path, _ = f3.write_session_record(
        tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION,
        session_date="2026-08-17", marks=_marks(),
    )
    assert json.loads(path.read_text())["commitment_sha256"]
    with pytest.raises(ValueError, match="canonical"):
        f3.write_session_record(
            tmp_path, repo_root=REPO_ROOT, declaration_path=tmp_path / "fake.json",
            session_date="2026-08-18", marks=_marks("2026-08-18"),
        )


def test_stale_skewed_and_incomplete_identity_marks_fail(tmp_path, monkeypatch):
    _commit(tmp_path, monkeypatch)
    _freeze(monkeypatch, "2026-08-17T13:15:01+02:00")
    stale = _marks()
    stale["SPYI"]["exchange_at"] = "2026-08-17T13:15:03+02:00"
    with pytest.raises(ValueError, match="stale"):
        f3.write_session_record(tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION, session_date="2026-08-17", marks=stale)
    bad = _marks()
    bad["IS3R"]["symbol"] = "IS3R"
    _freeze(monkeypatch, "2026-08-17T13:15:01+02:00")
    with pytest.raises(ValueError, match="identity"):
        f3.write_session_record(tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION, session_date="2026-08-17", marks=bad)


def test_normal_record_write_delay_does_not_make_fresh_quote_stale(tmp_path, monkeypatch):
    _commit(tmp_path, monkeypatch)
    marks = _marks()
    latest_receipt = max(
        datetime.fromisoformat(item["received_at"]) for item in marks.values()
    )
    monkeypatch.setattr(
        f3, "_utc_now", lambda: latest_receipt + timedelta(seconds=10),
    )
    path, _ = f3.write_session_record(
        tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION,
        session_date="2026-08-17", marks=marks,
    )
    assert path.is_file()


def test_chain_tampering_and_backfill_fail_closed(tmp_path, monkeypatch):
    _commit(tmp_path, monkeypatch)
    _freeze(monkeypatch, "2026-08-17T13:15:01+02:00")
    first, _ = f3.write_session_record(tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION, session_date="2026-08-17", marks=_marks())
    first.write_bytes(first.read_bytes().replace(b'"bid":100.0', b'"bid":101.0'))
    hours_18 = {symbol: value for symbol, value in LIQUID_HOURS.items()}
    _freeze(monkeypatch, "2026-08-17T18:00:00+02:00")
    f3.write_session_commitment(tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION, session_date="2026-08-18", liquid_hours_by_symbol=hours_18)
    _freeze(monkeypatch, "2026-08-18T13:15:01+02:00")
    with pytest.raises(ValueError, match="chain"):
        f3.write_session_record(tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION, session_date="2026-08-18", marks=_marks("2026-08-18"))


@pytest.mark.parametrize("field", ["account_id", "quantity", "order_id", "target_shares"])
def test_mark_schema_has_no_account_or_order_surface(tmp_path, monkeypatch, field):
    _commit(tmp_path, monkeypatch)
    marks = _marks()
    marks["SPYI"][field] = "forbidden"
    _freeze(monkeypatch, "2026-08-17T13:15:01+02:00")
    with pytest.raises(ValueError, match="schema"):
        f3.write_session_record(tmp_path, repo_root=REPO_ROOT, declaration_path=DECLARATION, session_date="2026-08-17", marks=marks)
