"""Tests for the workbench routes.

The property under defence is the ordering: there must be no path that computes
a result for a hypothesis nobody registered. Everything else — rate limits,
authority blocks, refusals — is ordinary hygiene by comparison.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.compliance import reviews
from app.engines.workbench import backtest, preregistration
from app.migrations.runner import run_migrations
from app.routes import workbench_public


SESSION = "session-abcdef123456"


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    for module in (backtest, preregistration, workbench_public):
        monkeypatch.setattr(module, "get_engine", lambda: eng)
    monkeypatch.setattr(workbench_public, "WORKBENCH_ENABLED", True)

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO workbench_instrument "
                "(symbol, region, display_name, distribution_policy, admitted) "
                "VALUES ('ACC','us','Accumulating Fund','accumulating',1)"
            )
        )
        price, start, state = 100.0, date(2020, 1, 1), 1
        for i in range(800):
            state = (1103515245 * state + 12345) % (2**31)
            price *= 1.0 + 0.0004 + ((state / (2**31)) - 0.5) * 0.02
            conn.execute(
                text(
                    "INSERT INTO market_price_daily (symbol, region, ts, close) "
                    "VALUES ('ACC','us',:t,:c)"
                ),
                {"t": (start + timedelta(days=i)).isoformat(), "c": round(price, 4)},
            )
        conn.commit()
    return eng


@pytest.fixture(autouse=True)
def _reset_limits():
    workbench_public._run_limit.hits.clear()
    workbench_public._read_limit.hits.clear()
    yield
    workbench_public._run_limit.hits.clear()
    workbench_public._read_limit.hits.clear()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(workbench_public.router)
    return TestClient(app)


def _register(client, criterion="beats holding cash", weights=None):
    return client.post(
        "/public/workbench/preregister",
        json={
            "session_key": SESSION,
            "weights": weights or {"ACC": 1.0},
            "rebalance_every_days": 252,
            "success_criterion": criterion,
        },
    )


# ------------------------------------------------- the ordering property


def test_you_cannot_run_an_unregistered_study(client, db_engine) -> None:
    """The whole tool depends on this: no result without a prior commitment."""
    response = client.post(
        "/public/workbench/run",
        json={"session_key": SESSION, "study_hash": "0" * 64},
    )
    assert response.status_code == 404
    assert "before running" in response.json()["detail"]


def test_run_takes_a_hash_not_an_allocation(client, db_engine) -> None:
    """There must be no field on /run that could smuggle in a fresh hypothesis."""
    fields = set(workbench_public.RunIn.model_fields)
    assert fields == {"session_key", "study_hash"}


def test_a_study_cannot_be_run_by_another_session(client, db_engine) -> None:
    """Otherwise a fresh session could inherit someone else's variant count."""
    digest = _register(client).json()["study_hash"]
    response = client.post(
        "/public/workbench/run",
        json={"session_key": "someone-else-9999", "study_hash": digest},
    )
    assert response.status_code == 403


# ------------------------------------------------- registration


def test_registration_returns_the_bar_before_any_result(client, db_engine) -> None:
    body = _register(client).json()
    assert body["variant_index"] == 1
    assert body["adjusted_threshold"] == pytest.approx(0.05)
    assert "explanation" in body
    # No result fields: registering computes nothing.
    assert "out_of_sample" not in body


def test_registration_requires_a_success_criterion(client, db_engine) -> None:
    response = client.post(
        "/public/workbench/preregister",
        json={"session_key": SESSION, "weights": {"ACC": 1.0}, "success_criterion": "  "},
    )
    assert response.status_code == 422


def test_the_bar_tightens_across_registrations(client, db_engine) -> None:
    first = _register(client, weights={"ACC": 1.0}).json()
    second = _register(client, weights={"ACC": 0.9, "ACD": 0.1}).json()
    # Different instrument set is a different family, so still variant 1...
    assert second["variant_index"] == 1
    third = _register(client, weights={"ACC": 0.8, "ACD": 0.2}).json()
    assert third["variant_index"] == 2
    assert third["adjusted_threshold"] < first["adjusted_threshold"]


# ------------------------------------------------- running


def test_a_registered_study_runs_and_reports_both_halves(client, db_engine) -> None:
    digest = _register(client).json()["study_hash"]
    body = client.post(
        "/public/workbench/run", json={"session_key": SESSION, "study_hash": digest}
    ).json()
    assert body["ok"] is True
    assert body["in_sample"]["observations"] > 0
    assert body["out_of_sample"]["observations"] > 0
    assert body["gate"]["variant_index"] == 1
    assert "no_tax" in body["caveats"]


def test_the_run_carries_its_family_history(client, db_engine) -> None:
    digest = _register(client).json()["study_hash"]
    body = client.post(
        "/public/workbench/run", json={"session_key": SESSION, "study_hash": digest}
    ).json()
    assert isinstance(body["family_history"], list) and body["family_history"]


def test_an_unadmitted_instrument_is_refused_with_its_reason(client, db_engine) -> None:
    digest = _register(client, weights={"NOPE": 1.0}).json()["study_hash"]
    response = client.post(
        "/public/workbench/run", json={"session_key": SESSION, "study_hash": digest}
    )
    assert response.status_code == 422
    assert response.json()["error"] == "instrument_not_admitted"


# ------------------------------------------------- universe and gating


def test_universe_reports_emptiness_honestly(client, tmp_path, monkeypatch) -> None:
    """Nothing admitted is a real answer, not a failure."""
    eng = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(backtest, "get_engine", lambda: eng)
    monkeypatch.setattr(workbench_public, "WORKBENCH_ENABLED", True)
    body = client.get("/public/workbench/universe").json()
    assert body["count"] == 0 and body["instruments"] == []
    assert "close-only" in body["note"]


def test_disabled_by_default(client, monkeypatch) -> None:
    monkeypatch.setattr(workbench_public, "WORKBENCH_ENABLED", False)
    assert client.get("/public/workbench/universe").status_code == 404


def test_every_response_carries_the_authority_block(client, db_engine) -> None:
    for response in (
        client.get("/public/workbench/universe"),
        _register(client),
    ):
        authority = response.json()["authority"]
        assert authority["recommendation"] is False
        assert authority["computation_only"] is True


def test_family_endpoint_shows_the_search_before_committing(client, db_engine) -> None:
    _register(client, weights={"ACC": 1.0})
    body = client.get(
        "/public/workbench/family",
        params={"session_key": SESSION, "symbols": "ACC"},
    ).json()
    assert body["variants_tried"] == 1


def test_runs_are_rate_limited(client, db_engine) -> None:
    digest = _register(client).json()["study_hash"]
    limit = workbench_public._run_limit.limit
    codes = [
        client.post(
            "/public/workbench/run", json={"session_key": SESSION, "study_hash": digest}
        ).status_code
        for _ in range(limit + 2)
    ]
    assert 429 in codes


def _clear_review(monkeypatch, key, state):
    original = reviews.REGISTER[key]
    monkeypatch.setitem(reviews.REGISTER, key, reviews.Review(**{**original.__dict__, "state": state}))


def test_universe_is_empty_until_share_class_review_clears(client, db_engine) -> None:
    """An admitted instrument is still withheld while the review is pending."""
    body = client.get("/public/workbench/universe").json()
    assert body["count"] == 0
    assert body["basis"]["reviews"]["share_class"]["state"] == reviews.PENDING


def test_universe_appears_once_the_review_clears(client, db_engine, monkeypatch) -> None:
    _clear_review(monkeypatch, "share_class", reviews.ASSUMED)
    body = client.get("/public/workbench/universe").json()
    assert [i["symbol"] for i in body["instruments"]] == ["ACC"]
    # Cleared by assumption, so the response still says so.
    assert body["basis"]["fully_signed"] is False
    assert body["basis"]["disclosures"]
