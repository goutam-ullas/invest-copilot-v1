from __future__ import annotations

from sqlalchemy import text

from app.engines import ideas_engine_v2
from tests.helpers import ts_ago


def _create_screen_results(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_results (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          run_ts TEXT,
          region TEXT NOT NULL DEFAULT 'us',
          symbol TEXT NOT NULL,
          sector TEXT,
          industry TEXT,
          market_cap REAL,
          price REAL,
          pe_fwd REAL,
          ps_fwd REAL,
          ev_ebitda REAL,
          div_yield REAL,
          peg REAL,
          eps_growth REAL,
          roe REAL,
          vol_1y REAL,
          beta REAL,
          score_value REAL,
          score_quality REAL,
          score_growth REAL,
          score_momentum REAL,
          score_risk REAL,
          score_total REAL,
          mom_12m REAL
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS universe_us (
          symbol TEXT PRIMARY KEY,
          name TEXT
        )
    """))


def _seed_screen_row(
    conn,
    *,
    run_ts: str,
    symbol: str,
    sector: str,
    market_cap: float = 10_000_000_000,
    price: float | None = 100.0,
    quality: float = 0.0,
    value: float = 0.0,
    growth: float = 0.0,
    momentum: float = 0.0,
    risk: float = 0.0,
    total: float = 50.0,
    div_yield: float = 0.0,
) -> None:
    conn.execute(
        text("""
            INSERT INTO universe_us (symbol, name)
            VALUES (:symbol, :name)
            ON CONFLICT(symbol) DO UPDATE SET name = excluded.name
        """),
        {"symbol": symbol, "name": f"{symbol} Inc."},
    )
    conn.execute(
        text("""
            INSERT INTO screen_results (
              run_ts, region, symbol, sector, industry, market_cap, price,
              pe_fwd, ps_fwd, ev_ebitda, div_yield, peg, eps_growth, roe,
              vol_1y, beta, score_value, score_quality, score_growth,
              score_momentum, score_risk, score_total, mom_12m
            ) VALUES (
              :run_ts, 'us', :symbol, :sector, :industry, :market_cap, :price,
              21.0, 5.0, 16.0, :div_yield, 1.4, 0.18, 0.22,
              0.27, 1.1, :value, :quality, :growth,
              :momentum, :risk, :total, :momentum
            )
        """),
        {
            "run_ts": run_ts,
            "symbol": symbol,
            "sector": sector,
            "industry": f"{sector} infrastructure",
            "market_cap": market_cap,
            "price": price,
            "quality": quality,
            "value": value,
            "growth": growth,
            "momentum": momentum,
            "risk": risk,
            "total": total,
            "div_yield": div_yield,
        },
    )


def _seed_portfolio(conn) -> None:
    conn.execute(
        text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, mkt_value, mkt_price)
            VALUES ('primary', 'MSFT', 'user-1', 100, 100000, 500)
        """)
    )


def _seed_idea_universe(conn) -> None:
    run_ts = ts_ago(hours=2)
    _create_screen_results(conn)
    _seed_portfolio(conn)
    _seed_screen_row(conn, run_ts=run_ts, symbol="MSFT", sector="Technology", quality=2.0, value=0.6, growth=1.6, momentum=1.2, risk=0.4, total=91)
    _seed_screen_row(conn, run_ts=run_ts, symbol="HLTH", sector="Healthcare", quality=1.7, value=1.4, growth=1.2, momentum=0.8, risk=0.2, total=89)
    _seed_screen_row(conn, run_ts=run_ts, symbol="INDU", sector="Industrials", quality=1.2, value=1.7, growth=0.6, momentum=0.3, risk=0.1, total=84)
    _seed_screen_row(conn, run_ts=run_ts, symbol="UTIL", sector="Utilities", quality=0.8, value=0.9, growth=0.2, momentum=-0.1, risk=-0.2, total=73, div_yield=0.035)
    _seed_screen_row(conn, run_ts=run_ts, symbol="CONS", sector="Consumer Staples", quality=0.4, value=0.5, growth=0.4, momentum=0.2, risk=0.1, total=65)
    _seed_screen_row(conn, run_ts=run_ts, symbol="BANK", sector="Financials", quality=-0.2, value=1.1, growth=-0.1, momentum=-0.2, risk=0.5, total=58)
    _seed_screen_row(conn, run_ts=run_ts, symbol="BADPX", sector="Technology", quality=0.9, value=0.8, growth=0.7, momentum=0.6, risk=0.6, total=80, price=None)


def test_discover_ideas_scores_persists_and_uses_no_llm(db_engine, monkeypatch):
    monkeypatch.setattr(ideas_engine_v2, "get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_idea_universe(conn)

    res = ideas_engine_v2.discover_ideas("user-1", region="us", limit=5, refresh=True)

    assert res["ok"] is True
    assert res["cached"] is False
    assert res["run_id"]
    assert res["meta"]["cheap"] is True
    assert res["meta"]["llm_calls"] == 0
    assert res["meta"]["suppressed_by_integrity_gate"] >= 1
    assert len(res["ideas"]) > 0
    assert "BADPX" not in {idea["symbol"] for idea in res["ideas"]}

    first = res["ideas"][0]
    assert first["why_surfaced"]
    assert first["caveat"]
    assert first["reason_codes"]
    assert first["score_breakdown"]
    assert first["freshness"]["source"] == "screen_results"

    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM idea_runs")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM idea_candidates")).scalar() >= len(res["ideas"])


def test_ideas_engine_cache_explain_and_dismiss_feedback(db_engine, monkeypatch):
    monkeypatch.setattr(ideas_engine_v2, "get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_idea_universe(conn)

    fresh = ideas_engine_v2.discover_ideas("user-1", region="us", limit=6, refresh=True)
    cached = ideas_engine_v2.discover_ideas("user-1", region="us", limit=6, refresh=False)

    assert cached["ok"] is True
    assert cached["cached"] is True
    assert cached["run_id"] == fresh["run_id"]
    assert [idea["symbol"] for idea in cached["ideas"]] == [idea["symbol"] for idea in fresh["ideas"]]

    symbol = fresh["ideas"][0]["symbol"]
    explanation = ideas_engine_v2.explain_idea(symbol, user_id="user-1", region="us")
    assert explanation["ok"] is True
    assert explanation["idea"]["symbol"] == symbol

    feedback = ideas_engine_v2.record_idea_feedback(
        user_id="user-1",
        symbol=symbol,
        action="dismissed",
        region="us",
        channel=fresh["ideas"][0]["channel"],
        run_id=fresh["run_id"],
        context={"test": True},
    )
    assert feedback["ok"] is True
    assert feedback["stored"] is True

    after_dismiss = ideas_engine_v2.discover_ideas("user-1", region="us", limit=6, refresh=True)
    assert symbol not in {idea["symbol"] for idea in after_dismiss["ideas"]}
