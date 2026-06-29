from __future__ import annotations

import json
import pytest


@pytest.fixture
def client(monkeypatch):
    # Bypass the Pro gate → return a fixed user_id.
    import app.core.user_scope as us
    monkeypatch.setattr(us, "require_plan", lambda tier: (lambda: "user-1"))

    # Stub the agent run (fast) + the progress reads so the SSE generator has
    # stages to stream without a real LLM.
    import app.engines.deploy_verification as dv
    monkeypatch.setattr(dv, "DEPLOY_VERIFY_AGENT_ENABLED", True)
    monkeypatch.setattr(
        dv, "run_deploy_verification",
        lambda user_id, plan, allocation_batch_id=None, run_id=None: {
            "ok": True,
            "verdict": {"verdict": "ADJUST", "plan_risks": ["80% tech"], "sizing_critique": "Trim NVDA",
                        "worst_case_drawdown": "-35%", "regime_fit": "late cycle", "rationale": None},
        },
    )
    # get_progress returns one advancing stage then the run finishes.
    seq = iter([
        {"current_stage_index": 0, "current_stage_name": "portfolio_what_if", "total_stages": 4,
         "stages": [{"index": 0, "label": "Applying the plan to your portfolio"}]},
    ])
    monkeypatch.setattr("app.engines.agent_progress.get_progress",
                        lambda rid: next(seq, {"current_stage_index": 0, "current_stage_name": "x", "total_stages": 4, "stages": []}))

    # Import the app AFTER patching require_plan so the dependency resolves to the stub.
    import importlib
    import app.routes.engines as eng
    importlib.reload(eng)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(eng.router)
    c = TestClient(app)
    yield c
    importlib.reload(eng)  # restore


def _events(resp_text: str) -> list[dict]:
    out = []
    for line in resp_text.splitlines():
        if line.startswith("data: "):
            try:
                out.append(json.loads(line[6:]))
            except Exception:
                pass
    return out


def test_verify_stream_emits_run_id_stage_and_verdict(client):
    r = client.post("/engines/deploy/verify-stream",
                    json={"plan": {"allocation": [{"symbol": "NVDA", "pct_of_plan": 80}]}})
    assert r.status_code == 200
    evs = _events(r.text)
    types = [e["type"] for e in evs]
    assert "run_id" in types
    assert types[-1] == "done"
    verdicts = [e for e in evs if e["type"] == "verdict"]
    assert verdicts and verdicts[0]["verdict"]["verdict"] == "ADJUST"


def test_verify_stream_feature_disabled(client, monkeypatch):
    import app.engines.deploy_verification as dv
    monkeypatch.setattr(dv, "DEPLOY_VERIFY_AGENT_ENABLED", False)
    r = client.post("/engines/deploy/verify-stream", json={"plan": {"allocation": [{"symbol": "X", "pct_of_plan": 100}]}})
    assert r.status_code == 200
    evs = _events(r.text)
    assert any(e["type"] == "error" and e.get("reason") == "feature_disabled" for e in evs)
