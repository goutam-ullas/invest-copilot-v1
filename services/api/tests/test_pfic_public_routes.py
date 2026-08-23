"""Tests for the public PFIC calculator routes.

The computation is tested elsewhere. What matters here is everything standing
between the computation and a person: that results are refused by default, that
"awaiting tax review" is said out loud rather than hidden behind a 404, that
every payload carries the authority block, and that the funnel row keeps
nothing identifying.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.routes import pfic_public


VALID_BODY = {
    "lots": [{"acquired": "2020-01-01", "units": 1000, "cost": 12000}],
    "units_sold": 1000,
    "price_per_unit": 24.0,
    "disposition_date": "2023-06-30",
    "scheme_code": "118989",
}


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(pfic_public, "get_engine", lambda: eng)
    return eng


@pytest.fixture(autouse=True)
def _reset_limiters():
    """The limiters are module-level singletons; clear them between tests."""
    pfic_public._calculate_limit.hits.clear()
    pfic_public._search_limit.hits.clear()
    yield
    pfic_public._calculate_limit.hits.clear()
    pfic_public._search_limit.hits.clear()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(pfic_public.router)
    return TestClient(app)


@pytest.fixture
def serving(monkeypatch):
    """Enable the calculator in its pre-review state, as a dev environment would."""
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    monkeypatch.setattr(pfic_public, "PFIC_ALLOW_UNREVIEWED", True)


# ----------------------------------------------------------- serving gates


def test_disabled_by_default(client, monkeypatch) -> None:
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", False)
    assert client.post("/public/pfic/calculate", json=VALID_BODY).status_code == 404


def test_enabled_but_unreviewed_refuses_and_says_why(client, monkeypatch) -> None:
    """The default posture: switched on, but not yet signed off."""
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    monkeypatch.setattr(pfic_public, "PFIC_ALLOW_UNREVIEWED", False)
    response = client.post("/public/pfic/calculate", json=VALID_BODY)
    assert response.status_code == 503
    assert "tax professional" in response.json()["detail"]


def test_status_is_honest_about_why_it_is_not_serving(client, monkeypatch) -> None:
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    monkeypatch.setattr(pfic_public, "PFIC_ALLOW_UNREVIEWED", False)
    body = client.get("/public/pfic/status").json()
    assert body["serving"] is False
    assert body["reason"] == "awaiting_tax_review"
    assert body["review_status"] == "unreviewed"


# ----------------------------------------------------------- happy path


def test_calculate_returns_the_derivation(client, serving, db_engine) -> None:
    body = client.post("/public/pfic/calculate", json=VALID_BODY).json()
    assert body["ok"] is True
    assert [row["year"] for row in body["years"]] == [2020, 2021, 2022, 2023]
    assert body["total_charge"] > 0
    assert 0 < body["share_of_gain_consumed"] < 1


def test_every_response_carries_the_authority_block(client, serving, db_engine) -> None:
    for response in (
        client.get("/public/pfic/status"),
        client.post("/public/pfic/calculate", json=VALID_BODY),
    ):
        authority = response.json()["authority"]
        assert authority["recommendation"] is False
        assert authority["advice"] is False
        assert authority["computation_only"] is True


def test_result_states_its_review_status_and_omissions(client, serving, db_engine) -> None:
    body = client.post("/public/pfic/calculate", json=VALID_BODY).json()
    assert body["review_status"] == "unreviewed"
    assert "foreign_tax_credit_for_indian_tax" in body["not_modelled"]


# ----------------------------------------------------------- refusals


def test_uncovered_rates_are_422_not_500(client, serving, db_engine) -> None:
    """A coverage gap is an honest answer about the engine, not a server fault."""
    body = dict(VALID_BODY)
    body["lots"] = [{"acquired": "2008-01-01", "units": 1000, "cost": 12000}]
    response = client.post("/public/pfic/calculate", json=body)
    assert response.status_code == 422
    assert response.json()["error"] == "rate_coverage_gap"
    assert response.json()["missing_count"] > 0
    assert response.json()["authority"]["recommendation"] is False


def test_invalid_input_is_rejected_by_schema(client, serving, db_engine) -> None:
    body = dict(VALID_BODY)
    body["units_sold"] = -1
    assert client.post("/public/pfic/calculate", json=body).status_code == 422


def test_lot_count_is_bounded(client, serving, db_engine) -> None:
    body = dict(VALID_BODY)
    body["lots"] = [{"acquired": "2020-01-01", "units": 1, "cost": 1}] * 500
    assert client.post("/public/pfic/calculate", json=body).status_code == 422


# ----------------------------------------------------------- privacy


def test_funnel_row_is_written_without_identifying_data(client, serving, db_engine) -> None:
    client.post("/public/pfic/calculate", json=VALID_BODY)
    with db_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT inputs_hash, scheme_code, holding_years, "
                "gain_magnitude_band, share_of_gain_consumed FROM pfic_calculation"
            )
        ).fetchone()
    assert row is not None
    assert len(row[0]) == 64  # sha256, not the inputs themselves
    assert row[3] == "10k-50k"  # a band, never the $12,000 gain itself
    assert 3.0 < row[2] < 4.0


def test_same_inputs_hash_identically(client, serving, db_engine) -> None:
    client.post("/public/pfic/calculate", json=VALID_BODY)
    client.post("/public/pfic/calculate", json=VALID_BODY)
    with db_engine.connect() as conn:
        hashes = [r[0] for r in conn.execute(text("SELECT inputs_hash FROM pfic_calculation"))]
    assert len(hashes) == 2 and hashes[0] == hashes[1]


def test_a_funnel_write_failure_never_breaks_the_response(client, serving, monkeypatch) -> None:
    def boom():
        raise RuntimeError("db gone")

    monkeypatch.setattr(pfic_public, "get_engine", boom)
    response = client.post("/public/pfic/calculate", json=VALID_BODY)
    assert response.status_code == 200 and response.json()["ok"] is True


# ----------------------------------------------------------- search


def test_scheme_search_requires_the_calculator_to_be_enabled(client, monkeypatch) -> None:
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", False)
    assert client.get("/public/pfic/schemes", params={"q": "hdfc"}).status_code == 404


def test_scheme_search_works_before_review(client, monkeypatch, db_engine) -> None:
    """Search is not a computation, so it is not gated on the tax review."""
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    monkeypatch.setattr(pfic_public, "PFIC_ALLOW_UNREVIEWED", False)
    monkeypatch.setattr(pfic_public, "search_schemes", lambda q, limit=20: [{"scheme_code": "1"}])
    body = client.get("/public/pfic/schemes", params={"q": "hdfc"}).json()
    assert body["results"] == [{"scheme_code": "1"}]
    assert body["authority"]["recommendation"] is False


def test_short_query_is_rejected(client, monkeypatch) -> None:
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    assert client.get("/public/pfic/schemes", params={"q": "h"}).status_code == 422


# ----------------------------------------------------------- rate limiting


def test_calculate_is_rate_limited(client, serving, db_engine) -> None:
    """The real registered limiter must actually refuse, not just exist.

    Depends(_calculate_limit) binds the instance at import time, so this
    exercises the limiter the app really uses rather than a substitute.
    """
    limit = pfic_public._calculate_limit.limit
    codes = [
        client.post("/public/pfic/calculate", json=VALID_BODY).status_code
        for _ in range(limit + 2)
    ]
    assert codes[0] == 200
    assert codes[-1] == 429, f"limiter never refused across {len(codes)} calls: {codes}"


def test_limiter_window_rolls_over() -> None:
    limiter = pfic_public._ip_rate_limit(limit=1, window_seconds=0)

    class _Req:
        client = type("C", (), {"host": "1.2.3.4"})()

    limiter(_Req())
    limiter(_Req())  # the window has already elapsed, so this must not raise


def test_limiter_is_per_ip() -> None:
    limiter = pfic_public._ip_rate_limit(limit=1)

    def req(host):
        return type("R", (), {"client": type("C", (), {"host": host})()})()

    limiter(req("1.1.1.1"))
    limiter(req("2.2.2.2"))  # a different caller has its own window


def test_scheme_lookup_404s_rather_than_guessing(client, monkeypatch, db_engine) -> None:
    """A wrong fund name on an SEO page is worse than a generic one."""
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    monkeypatch.setattr(pfic_public, "fetch_scheme_by_slug", lambda slug: None)
    assert client.get("/public/pfic/scheme/unknown-fund-1").status_code == 404


def test_scheme_lookup_returns_the_scheme(client, monkeypatch, db_engine) -> None:
    monkeypatch.setattr(pfic_public, "PFIC_CALCULATOR_ENABLED", True)
    monkeypatch.setattr(
        pfic_public, "fetch_scheme_by_slug",
        lambda slug: {"scheme_code": "118989", "scheme_name": "HDFC Top 100 Fund - Growth"},
    )
    body = client.get("/public/pfic/scheme/hdfc-top-100-fund-growth-118989").json()
    assert body["scheme"]["scheme_name"] == "HDFC Top 100 Fund - Growth"
    assert body["authority"]["recommendation"] is False
