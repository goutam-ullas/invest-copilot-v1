import json
from scripts import export_snaptrade_scope


def test_export_writes_private_redacted_provider_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(
        export_snaptrade_scope,
        "_provider_scope",
        lambda _engine, _email: {
            "schema_version": "1.0",
            "source_provider": "SnapTrade",
            "retrieved_at": "2026-08-04T00:00:00+00:00",
            "account_authorization_pairs": [{
                "provider_account_id": "provider-account",
                "authorization_id": "authorization",
            }],
            "canonical_brokerage_ids": ["ibkr"],
            "native_account_numbers": ["U1234567"],
        },
    )
    import app.db
    monkeypatch.setattr(app.db, "get_engine", lambda: object())
    target = tmp_path / "scope.json"
    monkeypatch.setattr(
        "sys.argv",
        ["export", "--email", "contact@example.com", "--json-out", str(target)],
    )

    assert export_snaptrade_scope.main() == 0
    payload = json.loads(target.read_text())
    assert payload["native_account_numbers"] == ["U1234567"]
    assert target.stat().st_mode & 0o777 == 0o600
