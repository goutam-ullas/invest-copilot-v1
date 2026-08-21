from __future__ import annotations

import importlib.util
import json
import pathlib
from datetime import datetime

import pytest


SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts/collect_d5_factor_satellite_f3_v1.py"


def _module():
    spec = importlib.util.spec_from_file_location("f3_collector_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_no_commitment_exits_before_environment_or_ibkr(tmp_path, monkeypatch, capsys):
    module = _module()
    monkeypatch.setattr(module, "LEDGER_ROOT", tmp_path)
    monkeypatch.setattr(module, "_load_env", lambda: (_ for _ in ()).throw(AssertionError("env accessed")))
    assert module.main() == 0
    assert '"ibkr_invoked": false' in capsys.readouterr().out.lower()


def _commitment(module, tmp_path, when="2026-08-17T13:20:00+02:00"):
    payload = {
        "schema_version": "1.0",
        "artifact": "d5_factor_satellite_f3_session_commitment",
        "session_date": "2026-08-17",
        "session_open": "2026-08-17T09:00:00+02:00",
        "session_close": "2026-08-17T17:45:00+02:00",
        "window_open": "2026-08-17T13:17:30+02:00",
        "window_close": "2026-08-17T13:27:30+02:00",
        "liquid_hours_sha256": {key: "a" * 64 for key in module.INSTRUMENTS},
        "declaration_sha256": module.sha256_bytes(module.canonical_bytes(module.build_declaration(module.REPO_ROOT))),
        "declaration_authority": module.AUTHORITY,
    }
    path = tmp_path / "commitments/2026-08-17.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(module.canonical_bytes(payload))
    return path, datetime.fromisoformat(when)


@pytest.mark.parametrize("when", ["2026-08-17T13:17:29+02:00", "2026-08-17T13:27:31+02:00"])
def test_outside_window_fails_before_environment_or_network(tmp_path, monkeypatch, when):
    module = _module()
    monkeypatch.setattr(module, "LEDGER_ROOT", tmp_path)
    _path, now = _commitment(module, tmp_path, when)
    monkeypatch.setattr(module, "_now", lambda: now)
    monkeypatch.setattr(module, "_load_env", lambda: (_ for _ in ()).throw(AssertionError("env accessed")))
    with pytest.raises(RuntimeError, match="outside"):
        module.main()


def test_malformed_commitment_fails_before_environment(tmp_path, monkeypatch):
    module = _module()
    monkeypatch.setattr(module, "LEDGER_ROOT", tmp_path)
    path, now = _commitment(module, tmp_path)
    path.write_text(json.dumps({"bad": True}))
    monkeypatch.setattr(module, "_now", lambda: now)
    monkeypatch.setattr(module, "_load_env", lambda: (_ for _ in ()).throw(AssertionError("env accessed")))
    with pytest.raises(RuntimeError, match="canonical|schema"):
        module.main()


def test_canonical_but_inconsistent_window_fails_before_environment(tmp_path, monkeypatch):
    module = _module()
    monkeypatch.setattr(module, "LEDGER_ROOT", tmp_path)
    path, now = _commitment(module, tmp_path)
    payload = json.loads(path.read_text())
    payload["window_open"] = "2026-08-17T12:00:00+02:00"
    path.write_bytes(module.canonical_bytes(payload))
    monkeypatch.setattr(module, "_now", lambda: now)
    monkeypatch.setattr(module, "_load_env", lambda: (_ for _ in ()).throw(AssertionError("env accessed")))
    with pytest.raises(RuntimeError, match="midpoint"):
        module.main()


def test_claim_is_private_and_exclusive(tmp_path):
    module = _module()
    path = tmp_path / "attempts/claim.json"
    module._write_private_once(path, {"claim": 1})
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        module._write_private_once(path, {"claim": 2})


def test_visible_claim_prohibits_retry_before_environment(tmp_path, monkeypatch, capsys):
    module = _module()
    monkeypatch.setattr(module, "LEDGER_ROOT", tmp_path)
    _path, now = _commitment(module, tmp_path)
    module._write_private_once(tmp_path / "attempts/2026-08-17.claim.json", {"claim": 1})
    monkeypatch.setattr(module, "_now", lambda: now)
    monkeypatch.setattr(module, "_load_env", lambda: (_ for _ in ()).throw(AssertionError("env accessed")))
    assert module.main() == 0
    assert "ATTEMPT_ALREADY_CONSUMED" in capsys.readouterr().out


def test_runtime_environment_refresh_uses_guarded_d3_path(monkeypatch):
    module = _module()
    captured = {}

    monkeypatch.setattr("dotenv.dotenv_values", lambda _path: {
        "IBKR_ENABLED": "false",
        "IBKR_MARKET_DATA_READ_ONLY_ENABLED": "true",
        "IBKR_MARKET_DATA_READ_ONLY_ATTESTATION": json.dumps({
            "platform": "IB_GATEWAY", "mode": "live", "host": "127.0.0.1",
            "port": 4001, "read_only_enabled": True, "attested_at": "old",
        }),
    })
    monkeypatch.setattr(
        "scripts.run_d3_guarded_scheduler.build_runtime_environment",
        lambda source: (captured.update(source=source), {
            "IBKR_MARKET_DATA_READ_ONLY_ATTESTATION": "fresh",
        })[1],
    )
    monkeypatch.delenv("IBKR_MARKET_DATA_READ_ONLY_ATTESTATION", raising=False)
    module._load_env()
    assert captured["source"]["IBKR_ENABLED"] == "false"
    assert __import__("os").environ["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"] == "fresh"


@pytest.mark.parametrize("field", [
    "conId", "secType", "symbol", "localSymbol", "exchange",
    "primaryExchange", "currency", "verifiedIsin",
])
def test_every_qualified_identity_field_is_enforced(field):
    module = _module()
    expected = next(iter(module.INSTRUMENTS.values()))
    actual = module._contract(expected)
    actual.verifiedIsin = expected["isin"]
    setattr(actual, field, "WRONG" if field != "conId" else -1)
    with pytest.raises(RuntimeError, match="identity"):
        module._verify_contract(actual, expected)
