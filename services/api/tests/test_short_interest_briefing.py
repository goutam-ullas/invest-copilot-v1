from __future__ import annotations

from sqlalchemy import create_engine, text

from app.engines import short_interest as si_engine
from app.engines.short_interest import fetch_short_interest_signal
from app.engines.evidence_provenance import build_briefing_ledger
from app.engines.quant_briefing import QuantBriefing
from app.migrations import runner as migration_runner


def _engine(tmp_path):
    eng = create_engine(
        f"sqlite:///{tmp_path / 'si.db'}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    migration_runner.run_migrations(engine=eng)
    return eng


def _insert_row(eng, *, symbol="NVDA", settlement="2026-04-30"):
    with eng.begin() as c:
        c.execute(
            text(
                """
                INSERT INTO finra_short_interest
                  (row_id, region, settlement_date, symbol, current_short_interest,
                   previous_short_interest, average_daily_volume, days_to_cover, source_ref)
                VALUES (:id,'us',:d,:s,:cur,:prev,:adv,:dtc,'finra:test')
                """
            ),
            {
                "id": f"r-{symbol}",
                "d": settlement,
                "s": symbol,
                "cur": 250000000.0,
                "prev": 200000000.0,
                "adv": 50000000.0,
                "dtc": 5.0,
            },
        )


def test_ledger_tags_short_interest_header():
    ledger = build_briefing_ledger(
        "### SHORT INTEREST (FINRA consolidated, as of 2026-04-30)\n  Shares short: 1,000\n"
    )
    blocks = {it["block"]: it for it in ledger}
    assert "Short interest" in blocks
    assert blocks["Short interest"]["provenance"] == "market_derived"


def test_fetch_short_interest_signal(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _insert_row(eng)
    monkeypatch.setattr(si_engine, "get_engine", lambda: eng)
    sig = fetch_short_interest_signal("NVDA")
    assert sig is not None
    assert sig["short_interest_shares"] == 250000000.0
    assert sig["days_to_cover"] == 5.0
    assert sig["change_pct"] == 25.0
    assert sig["settlement_date"] == "2026-04-30"


def test_fetch_returns_none_when_missing(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    monkeypatch.setattr(si_engine, "get_engine", lambda: eng)
    assert fetch_short_interest_signal("ZZZZ") is None


def test_briefing_block_renders_and_is_citable(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _insert_row(eng, symbol="AAPL")
    monkeypatch.setattr(si_engine, "get_engine", lambda: eng)

    qb = QuantBriefing(symbol="AAPL")
    out = qb.to_llm_context()

    assert "### SHORT INTEREST" in out
    assert "Days to cover: 5.00" in out
    assert "Change vs prior settlement: +25.0%" in out

    # The rendered block must be tagged by the evidence ledger so the LA can cite it.
    ledger = build_briefing_ledger(out)
    assert any(it["block"] == "Short interest" and it["provenance"] == "market_derived" for it in ledger)


def test_briefing_block_absent_without_data(tmp_path, monkeypatch):
    eng = _engine(tmp_path)  # no rows inserted
    monkeypatch.setattr(si_engine, "get_engine", lambda: eng)
    qb = QuantBriefing(symbol="AAPL")
    assert "### SHORT INTEREST" not in qb.to_llm_context()
