# tests/test_macro_country_ingest.py
"""Dalio-engine Phase 0: multi-country data spine.

Covers: migration tables, BIS period parsing, scoped persistence + published_at
PIT discipline, fiscal aggregation helpers, COFER parsing, and the phase1
deep-history wipe guard (scoped deletes).
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


def test_migration_creates_tables(db_engine):
    with db_engine.connect() as conn:
        for table in ("macro_country_series", "macro_reference_series"):
            row = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
                {"t": table},
            ).first()
            assert row is not None, f"missing table {table}"


def test_obs_date_parsing():
    from app.engines.macro_sources.bis_client import _obs_date

    assert _obs_date("2025-Q4") == "2025-12-31"
    assert _obs_date("2025-Q1") == "2025-03-31"
    assert _obs_date("2026-04") == "2026-04-30"
    assert _obs_date("2026-12") == "2026-12-31"
    assert _obs_date("2026-02-15") == "2026-02-15"
    assert _obs_date("1999") == "1999-12-31"
    assert _obs_date("junk") is None


def test_persist_series_scoped_and_pit(db_engine, monkeypatch):
    from app.engines.macro_sources import bis_client

    monkeypatch.setattr(bis_client, "get_engine", lambda: db_engine)

    obs_a = [
        {"ref_area": "US", "period": "2024-Q4", "value": 140.0},
        {"ref_area": "XM", "period": "2024-Q4", "value": 150.0},
    ]
    obs_b = [{"ref_area": "US", "period": "2024-Q4", "value": 7.9}]

    with db_engine.connect() as conn:
        n_a = bis_client._persist_series(
            conn, source="bis", series_id="tc_private_pgdp", lag_days=150, obs=obs_a, source_ref="t"
        )
        n_b = bis_client._persist_series(
            conn, source="bis", series_id="dsr_households", lag_days=150, obs=obs_b, source_ref="t"
        )
        conn.commit()
    assert n_a == 2 and n_b == 1

    # XM maps to region 'ea'
    rows = bis_client.fetch_country_series("ea", "tc_private_pgdp")
    assert rows == [("2024-12-31", 150.0)]

    # published_at = obs date + lag: 2024-12-31 + 150d = 2025-05-30
    with db_engine.connect() as conn:
        pub = conn.execute(
            text(
                "SELECT published_at FROM macro_country_series "
                "WHERE region='us' AND series_id='tc_private_pgdp'"
            )
        ).scalar()
    assert str(pub)[:10] == (date(2024, 12, 31) + timedelta(days=150)).isoformat()

    # PIT filter: before publication the row is invisible
    assert bis_client.fetch_country_series("us", "tc_private_pgdp", as_of="2025-03-01") == []
    assert len(bis_client.fetch_country_series("us", "tc_private_pgdp", as_of="2025-06-30")) == 1

    # Re-persisting series A must not touch series B (scoped delete)
    with db_engine.connect() as conn:
        bis_client._persist_series(
            conn,
            source="bis",
            series_id="tc_private_pgdp",
            lag_days=150,
            obs=[{"ref_area": "US", "period": "2025-Q1", "value": 141.0}],
            source_ref="t",
        )
        conn.commit()
    assert bis_client.fetch_country_series("us", "dsr_households") == [("2024-12-31", 7.9)]
    # and series A for 'us' now only carries the new observation
    assert bis_client.fetch_country_series("us", "tc_private_pgdp") == [("2025-03-31", 141.0)]


def test_fiscal_month_series():
    from app.engines.macro_sources.fiscal_client import _to_month_series

    dated = {"2026-01-05": 1.0, "2026-01-30": 2.0, "2026-02-11": 3.0}
    assert _to_month_series(dated) == {"2026-01-30": 2.0, "2026-02-11": 3.0}


def test_country_indicator_periods_are_normalized_to_period_end():
    from app.engines.macro_sources.country_indicators import _period_end

    assert _period_end("2026-04-01", "quarterly") == "2026-06-30"
    assert _period_end("2026-02-01", "monthly") == "2026-02-28"
    assert _period_end("2025-01-01", "annual") == "2025-12-31"
    assert _period_end("2026-08-04", "daily") == "2026-08-04"


class _FakeResp:
    def __init__(self, payload=None, text_body: str = ""):
        self._payload = payload
        self.text = text_body
        self.status_code = 200
        self.content = text_body.encode()

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


_JULY_AUCTIONS = [
    {
        "auctionDate": "2026-07-28T00:00:00",
        "bidToCoverRatio": "2.5",
        "indirectBidderAccepted": "60",
        "directBidderAccepted": "20",
        "primaryDealerAccepted": "20",
    },
    {
        "auctionDate": "2026-07-14T00:00:00",
        "bidToCoverRatio": "2.1",
        "indirectBidderAccepted": "30",
        "directBidderAccepted": "30",
        "primaryDealerAccepted": "40",
    },
]


def _patch_treasurydirect(monkeypatch, fiscal_client, auctions=None):
    payload = _JULY_AUCTIONS if auctions is None else auctions

    def fake_get(url, params=None, timeout=None, **kw):
        if "treasurydirect" in url and (params or {}).get("type") == "Note":
            return _FakeResp(payload=payload)
        return _FakeResp(payload=[])

    monkeypatch.setattr(fiscal_client.requests, "get", fake_get)


def _freeze_clock(monkeypatch, fiscal_client, today: str):
    """collect_auction_aggregates trims against WALL-CLOCK now. Any test that
    leaves the clock free and uses fixed fixture dates is a time bomb."""
    from datetime import datetime as _dt

    frozen = _dt.fromisoformat(f"{today}T12:00:00")

    class _FrozenDatetime(_dt):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(fiscal_client, "datetime", _FrozenDatetime)


def test_auction_aggregates_parsing(monkeypatch):
    """Aggregation only: lookback_days=0 disables the trim entirely.

    This used to pass lookback_days=30 against hardcoded July-2026 fixture
    dates, so it silently depended on the calendar and went red for good on
    2026-08-14 when the 07-14 auction aged out of a 30-day window, leaving a
    one-element mean of 2.5. It read like a parsing regression and was not one.
    NB: only 0 disables the trim -- None falls back to AUCTION_LOOKBACK_DAYS
    (~25y), which is still clock-relative, just a slower bomb.
    """
    from app.engines.macro_sources import fiscal_client

    _patch_treasurydirect(monkeypatch, fiscal_client)
    out = fiscal_client.collect_auction_aggregates(lookback_days=0)

    assert out["auction_btc_notes"] == {"2026-07-31": pytest.approx(2.3)}
    assert out["auction_indirect_share_notes"]["2026-07-31"] == pytest.approx((0.6 + 0.3) / 2)
    assert out["auction_dealer_share_notes"]["2026-07-31"] == pytest.approx((0.2 + 0.4) / 2)


def test_auction_lookback_trims_against_the_clock(monkeypatch):
    """The trim itself, with the clock frozen so the calendar cannot decide.

    Worth covering explicitly: these are the T3 auction series the Layer-1
    reader consumes, and "the collector silently drops rows older than
    lookback_days" is easy to mis-assume as server-side filtering.
    """
    from app.engines.macro_sources import fiscal_client

    _patch_treasurydirect(monkeypatch, fiscal_client)

    # 2026-08-13: window opens 07-14, both auctions in -> mean of 2.5 and 2.1.
    _freeze_clock(monkeypatch, fiscal_client, "2026-08-13")
    both = fiscal_client.collect_auction_aggregates(lookback_days=30)
    assert both["auction_btc_notes"]["2026-07-31"] == pytest.approx(2.3)

    # 2026-08-14: window opens 07-15, the 07-14 auction is trimmed -> only 2.5.
    _freeze_clock(monkeypatch, fiscal_client, "2026-08-14")
    one = fiscal_client.collect_auction_aggregates(lookback_days=30)
    assert one["auction_btc_notes"]["2026-07-31"] == pytest.approx(2.5)

    # And 0 is the only value that ignores the clock outright.
    _freeze_clock(monkeypatch, fiscal_client, "2099-01-01")
    assert fiscal_client.collect_auction_aggregates(
        lookback_days=0)["auction_btc_notes"]["2026-07-31"] == pytest.approx(2.3)


def test_cofer_parse(monkeypatch):
    from app.engines.macro_sources import imf_client

    csv_body = (
        "COUNTRY,INDICATOR,FXR_CURRENCY,TYPE_OF_TRANSFORMATION,FREQUENCY,TIME_PERIOD,OBS_VALUE\n"
        "G001,AFXRA,CI_USD,SHRO_PT,Q,2025-Q4,57.8\n"
        "G001,AFXRA,CI_EUR,SHRO_PT,Q,2025-Q4,20.1\n"
        "G001,AFXRA,CI_USD,SHRO_PT,Q,,\n"
    )
    monkeypatch.setattr(
        imf_client.requests, "get", lambda url, headers=None, timeout=None, **kw: _FakeResp(text_body=csv_body)
    )
    obs = imf_client.fetch_cofer_shares(("USD", "EUR"))
    assert {(o["ref_area"], o["period"], o["value"]) for o in obs} == {
        ("CI_USD", "2025-Q4", 57.8),
        ("CI_EUR", "2025-Q4", 20.1),
    }


def test_phase1_fred_refresh_preserves_deep_history(db_engine, monkeypatch):
    """The wipe guard: a phase1 FRED refresh must not destroy deep backfills."""
    from app.engines import phase1_sources, research_factory_store
    import app.migrations.runner as runner_mod

    monkeypatch.setattr(phase1_sources, "get_engine", lambda: db_engine)
    monkeypatch.setattr(runner_mod, "get_engine", lambda: db_engine)
    # ts_bind/json_bind pick their dialect off the global engine
    monkeypatch.setattr(research_factory_store, "get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO macro_fred_series (row_id, region, series_id, date, value) "
                "VALUES ('deep1','us','DGS10','1962-01-02',4.06), "
                "       ('eval1','us','T10Y2Y','2020-01-02',0.25), "
                "       ('old1','us','DGS10','2025-01-02',4.5)"
            )
        )
        conn.commit()

    this_year = date.today().year
    csv_body = "observation_date,DGS10\n" + f"{this_year}-01-02,4.60\n{this_year}-01-03,4.61\n"

    def fake_get(url, timeout=None, **kw):
        series = url.split("id=")[-1]
        if series == "DGS10":
            return _FakeResp(text_body=csv_body)
        return _FakeResp(text_body=f"observation_date,{series}\n")

    monkeypatch.setattr(phase1_sources.requests, "get", fake_get)
    result = phase1_sources._collect_fred_external(region="us")
    assert result["record_count"] == 2

    with db_engine.connect() as conn:
        remaining = {
            (r[0], str(r[1])[:10])
            for r in conn.execute(
                text("SELECT series_id, date FROM macro_fred_series WHERE region='us'")
            )
        }
    # Deep 1962 row (outside the reload window) and the eval series survive;
    # the recent DGS10 row inside the window was replaced by the fresh pull.
    assert ("DGS10", "1962-01-02") in remaining
    assert ("T10Y2Y", "2020-01-02") in remaining
    assert ("DGS10", "2025-01-02") not in remaining
    assert ("DGS10", f"{this_year}-01-02") in remaining


def test_country_indicator_partial_refresh_writes_nothing(db_engine, monkeypatch):
    from app.engines.macro_sources import country_indicators

    monkeypatch.setattr(country_indicators, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        country_indicators,
        "COUNTRY_MIRRORS",
        (
            ("GOOD", "us", "unemployment", 7, "monthly"),
            ("MISSING", "us", "gdp_real", 30, "quarterly"),
        ),
    )
    monkeypatch.setattr(
        country_indicators,
        "_fetch_fredgraph",
        lambda series_id: [("2026-07-01", 4.0)] if series_id == "GOOD" else [],
    )
    result = country_indicators.run_country_indicator_ingest()
    assert result["ok"] is False
    assert result["committed"] is False
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM macro_country_series")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM macro_ingest_seal")).scalar() == 0


def test_bis_missing_required_region_writes_nothing(db_engine, monkeypatch):
    from app.engines.macro_sources import bis_client

    monkeypatch.setattr(bis_client, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        bis_client,
        "_BIS_SPECS",
        (("FLOW", "1.0", "M.{CTYS}", "policy_rate", 7),),
    )
    monkeypatch.setattr(
        bis_client,
        "fetch_bis_flow",
        lambda *_args: [{"ref_area": "US", "period": "2026-07", "value": 4.0}],
    )
    result = bis_client.run_bis_ingest(countries=("US", "XM"))
    assert result["ok"] is False
    assert result["committed"] is False
    assert result["missing_required_coverage"] == ["policy_rate:ea"]
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM macro_country_series")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM macro_ingest_seal")).scalar() == 0


def test_bis_refresh_clears_omitted_optional_regional_rows(db_engine, monkeypatch):
    from app.engines.macro_sources import bis_client

    monkeypatch.setattr(bis_client, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        bis_client,
        "_BIS_SPECS",
        (
            ("POLICY", "1.0", "M.{CTYS}", "policy_rate", 7),
            ("DSR", "1.0", "Q.{CTYS}.P", "dsr_private", 150),
        ),
    )

    def fake_fetch(flow, *_args):
        if flow == "POLICY":
            return [
                {"ref_area": "US", "period": "2026-07", "value": 4.0},
                {"ref_area": "XM", "period": "2026-07", "value": 2.0},
            ]
        return [{"ref_area": "US", "period": "2026-Q2", "value": 8.0}]

    monkeypatch.setattr(bis_client, "fetch_bis_flow", fake_fetch)
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO macro_country_series "
                "(region, source, series_id, date, value, published_at) "
                "VALUES ('ea','bis','dsr_private','2025-12-31',9.9,'2026-05-01')"
            )
        )
        conn.commit()

    result = bis_client.run_bis_ingest(countries=("US", "XM"))
    assert result["ok"] is True
    with db_engine.connect() as conn:
        assert conn.execute(
            text(
                "SELECT count(*) FROM macro_country_series "
                "WHERE region='ea' AND source='bis' AND series_id='dsr_private'"
            )
        ).scalar() == 0


# --- projection series: real release dates, never a lag -------------------
# The prod defect (audited 2026-08-20): all 352 gdp_potential rows were stamped
# published_at == date, because the ingest applied a zero publication lag to a
# CBO PROJECTION as though it were a measurement.

def test_release_dated_series_uses_vintage_dates_not_the_lag(db_engine, monkeypatch):
    from app.engines.macro_sources import country_indicators

    monkeypatch.setattr(country_indicators, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        country_indicators, "COUNTRY_MIRRORS",
        (("GDPPOT", "us", "gdp_potential", 0, "quarterly"),),
    )
    monkeypatch.setattr(
        country_indicators, "_fetch_fredgraph",
        lambda sid: [("2020-01-01", 100.0), ("2030-01-01", 200.0)],
    )
    monkeypatch.setattr(
        "app.engines.macro_sources.fred_release_dates.first_release_dates",
        lambda fid: {
            "fred_id": fid,
            # CBO projected 2020Q1 in its 2010 release and 2030Q1 in its 2019 one.
            "released": {"2020-01-01": "2010-01-26", "2030-01-01": "2019-08-21"},
            "archive_floor": "1991-01-30", "floor_count": 0, "vintage_count": 60,
        },
    )
    result = country_indicators.run_country_indicator_ingest()
    assert result["ok"] is True, result

    with db_engine.connect() as conn:
        rows = dict(conn.execute(text(
            "SELECT date, published_at FROM macro_country_series "
            "WHERE series_id='gdp_potential' ORDER BY date"
        )).fetchall())
    # Period-end keyed, stamped with the release date — NOT date + 0.
    assert rows == {"2020-03-31": "2010-01-26", "2030-03-31": "2019-08-21"}
    for d, pub in rows.items():
        assert pub != d, "published_at == date is the exact prod defect"


def test_release_dates_unavailable_writes_nothing(db_engine, monkeypatch):
    """SABOTAGE: with no FRED_API_KEY the resolver returns None. The ingest must
    fail the whole batch rather than silently fall back to the zero lag."""
    from app.engines.macro_sources import country_indicators

    monkeypatch.setattr(country_indicators, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        country_indicators, "COUNTRY_MIRRORS",
        (
            ("GDPPOT", "us", "gdp_potential", 0, "quarterly"),
            ("UNRATE", "us", "unemployment", 7, "monthly"),
        ),
    )
    monkeypatch.setattr(
        country_indicators, "_fetch_fredgraph", lambda sid: [("2026-07-01", 4.0)]
    )
    monkeypatch.setattr(
        "app.engines.macro_sources.fred_release_dates.first_release_dates",
        lambda fid: None,
    )
    result = country_indicators.run_country_indicator_ingest()
    assert result["ok"] is False
    assert result["reason"] == "release_dates_unavailable"
    assert result["undatable_series"] == ["us:gdp_potential"]
    with db_engine.connect() as conn:
        # The healthy sibling series is not written either — no partial state.
        assert conn.execute(text("SELECT count(*) FROM macro_country_series")).scalar() == 0


def test_persist_series_skips_dates_absent_from_the_release_map(db_engine):
    """An undatable observation must be dropped, not lag-stamped."""
    from app.engines.macro_sources import bis_client

    with db_engine.connect() as conn:
        n = bis_client._persist_series(
            conn, source="fred", series_id="gdp_potential", lag_days=0,
            obs=[
                {"ref_area": "US", "period": "2020-03-31", "value": 1.0},
                {"ref_area": "US", "period": "2021-03-31", "value": 2.0},
            ],
            source_ref="test",
            published_at_by_date={"2020-03-31": "2010-01-26"},
        )
        conn.commit()
        rows = conn.execute(text(
            "SELECT date, published_at FROM macro_country_series ORDER BY date"
        )).fetchall()
    assert n == 1
    assert rows == [("2020-03-31", "2010-01-26")]


def test_persist_series_without_release_map_still_uses_the_lag(db_engine):
    """The release-date path is additive: every other series is unchanged."""
    from app.engines.macro_sources import bis_client

    with db_engine.connect() as conn:
        bis_client._persist_series(
            conn, source="fred", series_id="unemployment", lag_days=7,
            obs=[{"ref_area": "US", "period": "2020-03-31", "value": 1.0}],
            source_ref="test",
        )
        conn.commit()
        row = conn.execute(text(
            "SELECT date, published_at FROM macro_country_series"
        )).first()
    assert row == ("2020-03-31", "2020-04-07")
