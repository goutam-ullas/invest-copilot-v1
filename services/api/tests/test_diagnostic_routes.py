"""Tests for the diagnostic routes.

The diagnostic is the only personalised surface in the product, so the tests
here concentrate on the two ways it could go wrong in production: serving a
report that legal clearance does not cover, and serving one whose basis the
reader cannot see.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.compliance import reviews
from app.routes import diagnostic_public


BODY = {
    "holdings": [
        {"label": "HDFC Top 100", "value": 60000, "currency": "INR", "country": "IN",
         "asset_class": "equity_fund"},
        {"label": "Employer RSUs", "value": 180000, "currency": "USD", "country": "US",
         "asset_class": "equity", "issuer": "MegaCorp", "is_employer_stock": True},
        {"label": "US ETF", "value": 160000, "currency": "USD", "country": "US",
         "asset_class": "equity_fund", "expense_ratio": 0.0003},
    ],
    "residence_country": "US",
    "spending_currency": "USD",
    "tax_year": 2026,
    "holds_pfic": True,
}


def _clear(monkeypatch, key, state):
    original = reviews.REGISTER[key]
    monkeypatch.setitem(reviews.REGISTER, key, reviews.Review(**{**original.__dict__, "state": state}))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(diagnostic_public, "DIAGNOSTIC_ENABLED", True)
    diagnostic_public._limit.hits.clear()
    app = FastAPI()
    app.include_router(diagnostic_public.router)
    return TestClient(app)


@pytest.fixture
def cleared(monkeypatch):
    _clear(monkeypatch, "us_securities", reviews.ASSUMED)
    _clear(monkeypatch, "india_securities", reviews.ASSUMED)


# ------------------------------------------------------- gating


def test_disabled_by_default(monkeypatch) -> None:
    monkeypatch.setattr(diagnostic_public, "DIAGNOSTIC_ENABLED", False)
    app = FastAPI()
    app.include_router(diagnostic_public.router)
    assert TestClient(app).get("/diagnostic/status").status_code == 404


def test_report_is_503_while_counsel_is_outstanding(client) -> None:
    response = client.post("/diagnostic/report", json=BODY)
    assert response.status_code == 503
    assert response.json()["error"] == "awaiting_legal_review"
    assert response.json()["review"] == "us_securities"


def test_status_is_candid_about_the_register(client) -> None:
    body = client.get("/diagnostic/status").json()
    assert body["corridors"] == {"us": False, "uk": False, "nl": False}
    assert "us_securities" in body["register"]["pending"]


def test_status_reports_each_corridor_independently(client, monkeypatch) -> None:
    _clear(monkeypatch, "uk_counsel", reviews.ASSUMED)
    body = client.get("/diagnostic/status").json()
    assert body["corridors"] == {"us": False, "uk": True, "nl": False}


# ------------------------------------------------------- serving


def test_report_serves_once_cleared(client, cleared) -> None:
    body = client.post("/diagnostic/report", json=BODY).json()
    assert body["ok"] is True
    assert body["total_value"] == 400_000
    assert body["concentration"]["largest_issuer"] == "MegaCorp"
    assert body["obligations"]["triggered_count"] > 0


def test_the_basis_travels_with_the_report(client, cleared) -> None:
    """A reader must never have to wonder whether this was reviewed."""
    body = client.post("/diagnostic/report", json=BODY).json()
    assert body["basis"]["fully_signed"] is False
    assert any("has not been completed" in d for d in body["basis"]["disclosures"])


def test_a_signed_review_carries_no_disclosure(client, monkeypatch) -> None:
    _clear(monkeypatch, "us_securities", reviews.SIGNED)
    _clear(monkeypatch, "india_securities", reviews.SIGNED)
    body = client.post("/diagnostic/report", json=BODY).json()
    assert body["basis"]["fully_signed"] is True
    assert body["basis"]["disclosures"] == []


def test_indian_section_withheld_without_indian_counsel(client, monkeypatch) -> None:
    _clear(monkeypatch, "us_securities", reviews.ASSUMED)
    body = client.post("/diagnostic/report", json=BODY).json()
    assert body["ok"] is True
    assert "indian_assets" not in body
    assert body["withheld_sections"][0]["review"] == "india_securities"


def test_every_response_carries_the_authority_block(client, cleared) -> None:
    for response in (
        client.get("/diagnostic/status"),
        client.post("/diagnostic/report", json=BODY),
    ):
        assert response.json()["authority"]["recommendation"] is False


def test_scope_is_returned_with_the_report(client, cleared) -> None:
    body = client.post("/diagnostic/report", json=BODY).json()
    assert "what_this_is_not" in body["scope"]
    assert "real_property" in body["scope"]["not_modelled"]


# ------------------------------------------------------- validation


def test_holdings_are_bounded(client, cleared) -> None:
    payload = dict(BODY)
    payload["holdings"] = BODY["holdings"] * 100
    assert client.post("/diagnostic/report", json=payload).status_code == 422


def test_a_bad_currency_is_rejected(client, cleared) -> None:
    payload = {**BODY, "spending_currency": "DOLLARS"}
    assert client.post("/diagnostic/report", json=payload).status_code == 422


def test_an_unsupported_residence_is_refused(client, cleared) -> None:
    """Regression: a residence with no counsel review must be refused, not served.

    This previously returned a full personalised report, because the gate looked
    up the US review only and treated a missing one as no gate at all.
    """
    payload = {**BODY, "residence_country": "SG"}
    response = client.post("/diagnostic/report", json=payload)
    assert response.status_code == 422
    assert response.json()["error"] == "residence_country_not_supported"


def test_holdings_are_not_persisted(client, cleared) -> None:
    """The route computes and forgets; persistence is a separate decision."""
    import inspect

    source = inspect.getsource(diagnostic_public)
    assert "INSERT" not in source.upper()
