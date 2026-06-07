"""Composite auth dependency for the programmatic tools API (key OR JWT → Pro)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.security import api_key_auth as aka


def test_key_resolves_pro_user(monkeypatch):
    monkeypatch.setattr("app.engines.api_key_engine.verify_key", lambda k: "user-1")
    monkeypatch.setattr(aka, "is_plan_at_least", lambda uid, tier: True)
    assert aka.require_pro_via_key_or_jwt(x_dawo_key="dwo_abc", authorization=None) == "user-1"


def test_invalid_key_401(monkeypatch):
    monkeypatch.setattr("app.engines.api_key_engine.verify_key", lambda k: None)
    with pytest.raises(HTTPException) as ei:
        aka.require_pro_via_key_or_jwt(x_dawo_key="dwo_bad", authorization=None)
    assert ei.value.status_code == 401


def test_valid_key_but_not_pro_403(monkeypatch):
    monkeypatch.setattr("app.engines.api_key_engine.verify_key", lambda k: "user-2")
    monkeypatch.setattr(aka, "is_plan_at_least", lambda uid, tier: False)
    with pytest.raises(HTTPException) as ei:
        aka.require_pro_via_key_or_jwt(x_dawo_key="dwo_x", authorization=None)
    assert ei.value.status_code == 403


def test_no_credentials_401(monkeypatch):
    with pytest.raises(HTTPException) as ei:
        aka.require_pro_via_key_or_jwt(x_dawo_key=None, authorization=None)
    assert ei.value.status_code == 401


def test_billing_error_fails_closed_on_key_path(monkeypatch):
    monkeypatch.setattr("app.engines.api_key_engine.verify_key", lambda k: "user-3")

    def _boom(uid, tier):
        raise RuntimeError("billing down")

    monkeypatch.setattr(aka, "is_plan_at_least", _boom)
    with pytest.raises(HTTPException) as ei:
        aka.require_pro_via_key_or_jwt(x_dawo_key="dwo_x", authorization=None)
    assert ei.value.status_code == 403  # fail CLOSED, not open
