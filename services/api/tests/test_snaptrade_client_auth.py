from types import SimpleNamespace

from app.integrations.snaptrade import client as snaptrade_client


class _SnapTrade:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class _SnapTradeAuth:
    @staticmethod
    def commercial_api_key(**kwargs):
        return {"mode": "commercial", **kwargs}


def test_v12_client_uses_explicit_commercial_auth(monkeypatch):
    monkeypatch.setattr(snaptrade_client, "SnapTrade", _SnapTrade)
    monkeypatch.setattr(snaptrade_client, "SnapTradeAuth", _SnapTradeAuth)
    monkeypatch.setattr(snaptrade_client, "settings", SimpleNamespace(
        SNAPTRADE_CLIENT_ID="client-id",
        SNAPTRADE_CONSUMER_KEY="consumer-key",
    ))

    client = snaptrade_client._client()

    assert client.kwargs == {"auth": {
        "mode": "commercial",
        "client_id": "client-id",
        "consumer_key": "consumer-key",
    }}


def test_v11_client_uses_legacy_constructor(monkeypatch):
    monkeypatch.setattr(snaptrade_client, "SnapTrade", _SnapTrade)
    monkeypatch.setattr(snaptrade_client, "SnapTradeAuth", None)
    monkeypatch.setattr(snaptrade_client, "settings", SimpleNamespace(
        SNAPTRADE_CLIENT_ID="client-id",
        SNAPTRADE_CONSUMER_KEY="consumer-key",
    ))

    client = snaptrade_client._client()

    assert client.kwargs == {
        "client_id": "client-id",
        "consumer_key": "consumer-key",
    }
