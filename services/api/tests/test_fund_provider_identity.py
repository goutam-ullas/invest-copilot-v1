from __future__ import annotations

from types import SimpleNamespace
import json

from app.fund_policy.provider_identity import (
    load_snaptrade_identity_evidence,
    verify_snaptrade_ibkr_identity,
)


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class _Connection:
    def execute(self, statement, _parameters):
        sql = str(statement)
        if "FROM app_users" in sql:
            return _Result([{"id": "owner-id"}])
        return _Result([{
            "snaptrade_user_id": "provider-user",
            "user_secret_enc": "encrypted",
        }])

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class _Engine:
    def connect(self):
        return _Connection()


_MISSING = object()


def _client(brokerage_name="Interactive Brokers", *, disabled=False, number="U1234567"):
    authorization = {
        "id": "authorization-1",
        "brokerage": {"id": "ibkr-provider-id", "name": brokerage_name},
    }
    if disabled is not _MISSING:
        authorization["disabled"] = disabled
    authorizations = SimpleNamespace(body=[authorization])
    account = {"id": "provider-account-1"}
    if number is not None:
        account["number"] = number
    accounts = SimpleNamespace(body=[account])
    return SimpleNamespace(connections=SimpleNamespace(
        list_brokerage_authorizations=lambda **_kwargs: authorizations,
        list_brokerage_authorization_accounts=lambda **_kwargs: accounts,
    ))


def test_authenticated_provider_metadata_binds_exact_account_authorization_pair(monkeypatch):
    import app.core.config as config
    import app.integrations.broker_crypto as crypto
    import app.integrations.snaptrade.client as snaptrade

    monkeypatch.setattr(config, "settings", SimpleNamespace(SNAPTRADE_ENABLED=True))
    monkeypatch.setattr(crypto, "decrypt_token", lambda _value: "secret")
    monkeypatch.setattr(snaptrade, "_client", lambda: _client())

    result = verify_snaptrade_ibkr_identity(_Engine(), "contact@example.com")

    assert result.verified is True
    assert result.account_authorization_pairs == frozenset({
        ("provider-account-1", "authorization-1")
    })
    assert result.canonical_brokerage_ids == frozenset({"ibkr-provider-id"})
    assert result.native_account_numbers == frozenset({"U1234567"})


def test_provider_account_without_native_number_fails_closed(monkeypatch):
    import app.core.config as config
    import app.integrations.broker_crypto as crypto
    import app.integrations.snaptrade.client as snaptrade

    monkeypatch.setattr(config, "settings", SimpleNamespace(SNAPTRADE_ENABLED=True))
    monkeypatch.setattr(crypto, "decrypt_token", lambda _value: "secret")
    monkeypatch.setattr(snaptrade, "_client", lambda: _client(number=None))

    result = verify_snaptrade_ibkr_identity(_Engine(), "contact@example.com")

    assert result.verified is False
    assert result.native_account_numbers == frozenset()


def test_non_ibkr_provider_metadata_fails_closed(monkeypatch):
    import app.core.config as config
    import app.integrations.broker_crypto as crypto
    import app.integrations.snaptrade.client as snaptrade

    monkeypatch.setattr(config, "settings", SimpleNamespace(SNAPTRADE_ENABLED=True))
    monkeypatch.setattr(crypto, "decrypt_token", lambda _value: "secret")
    monkeypatch.setattr(snaptrade, "_client", lambda: _client("Another Brokerage"))

    result = verify_snaptrade_ibkr_identity(_Engine(), "contact@example.com")

    assert result.verified is False
    assert result.account_authorization_pairs == frozenset()


def test_disabled_provider_authorization_fails_closed(monkeypatch):
    import app.core.config as config
    import app.integrations.broker_crypto as crypto
    import app.integrations.snaptrade.client as snaptrade

    monkeypatch.setattr(config, "settings", SimpleNamespace(SNAPTRADE_ENABLED=True))
    monkeypatch.setattr(crypto, "decrypt_token", lambda _value: "secret")
    monkeypatch.setattr(snaptrade, "_client", lambda: _client(disabled=True))

    result = verify_snaptrade_ibkr_identity(_Engine(), "contact@example.com")

    assert result.verified is False
    assert result.account_authorization_pairs == frozenset()


def test_provider_authorization_without_disabled_status_fails_closed(monkeypatch):
    import app.core.config as config
    import app.integrations.broker_crypto as crypto
    import app.integrations.snaptrade.client as snaptrade

    monkeypatch.setattr(config, "settings", SimpleNamespace(SNAPTRADE_ENABLED=True))
    monkeypatch.setattr(crypto, "decrypt_token", lambda _value: "secret")
    monkeypatch.setattr(snaptrade, "_client", lambda: _client(disabled=_MISSING))

    result = verify_snaptrade_ibkr_identity(_Engine(), "contact@example.com")

    assert result.verified is False
    assert result.account_authorization_pairs == frozenset()


def test_frozen_provider_scope_evidence_loads_fail_closed(tmp_path):
    path = tmp_path / "scope.json"
    path.write_text(json.dumps({
        "schema_version": "1.0",
        "source_provider": "SnapTrade",
        "retrieved_at": "2026-08-04T12:00:00+00:00",
        "canonical_brokerage_ids": ["ibkr"],
        "account_authorization_pairs": [{
            "provider_account_id": "provider-account",
            "authorization_id": "authorization",
        }],
        "native_account_numbers": ["U1234567"],
    }), encoding="utf-8")

    valid = load_snaptrade_identity_evidence(path)
    assert valid.verified is True
    assert valid.native_account_numbers == frozenset({"U1234567"})

    path.write_text("{}", encoding="utf-8")
    invalid = load_snaptrade_identity_evidence(path)
    assert invalid.verified is False
