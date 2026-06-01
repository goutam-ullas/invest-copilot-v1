import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import company_profile
from app.engines.company_profile import fetch_company_profile


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


_SAMPLE = {
    "companyName": "Apple Inc.",
    "description": "Apple Inc. designs, manufactures and markets smartphones, "
                   "personal computers, tablets, wearables and accessories.",
    "sector": "Technology",
    "industry": "Consumer Electronics",
    "ceo": "Mr. Timothy D. Cook",
    "website": "https://www.apple.com",
    "country": "US",
    "fullTimeEmployees": "164000",
    "marketCap": 3_000_000_000_000,
    "image": "https://images.financialmodelingprep.com/symbol/AAPL.png",
}


def test_fetch_missing_no_fmp(db_engine, monkeypatch):
    monkeypatch.setattr(company_profile, "get_engine", lambda: db_engine)
    monkeypatch.setattr("app.integrations.fmp.get_company_profile", lambda s: None)
    assert fetch_company_profile("AAPL") is None


def test_fetch_caches_from_fmp(db_engine, monkeypatch):
    monkeypatch.setattr(company_profile, "get_engine", lambda: db_engine)

    calls = {"n": 0}

    def _fake(symbol):
        calls["n"] += 1
        return dict(_SAMPLE)

    monkeypatch.setattr("app.integrations.fmp.get_company_profile", _fake)

    first = fetch_company_profile("AAPL")
    assert first is not None
    assert first["name"] == "Apple Inc."
    assert "smartphones" in (first["description"] or "")
    assert first["sector"] == "Technology"
    assert first["employees"] == 164000
    assert first["market_cap"] == 3_000_000_000_000
    assert calls["n"] == 1

    # Second call should hit the cache, not FMP again.
    second = fetch_company_profile("AAPL")
    assert second is not None
    assert second["name"] == "Apple Inc."
    assert calls["n"] == 1

    # Persisted exactly one row.
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM company_profiles")).scalar()
    assert n == 1


def test_fetch_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(company_profile, "COMPANY_PROFILE_ENABLED", False)
    monkeypatch.setattr(company_profile, "get_engine", lambda: db_engine)
    assert fetch_company_profile("AAPL") is None


def test_fetch_empty_symbol(db_engine, monkeypatch):
    monkeypatch.setattr(company_profile, "get_engine", lambda: db_engine)
    assert fetch_company_profile("") is None
