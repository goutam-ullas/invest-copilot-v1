from __future__ import annotations

import json
import pytest


@pytest.fixture
def client(monkeypatch):
    import app.core.user_scope as us
    monkeypatch.setattr(us, "require_plan", lambda tier: (lambda: "user-1"))

    import app.engines.portfolio_review_agent as pra
    monkeypatch.setattr(pra, "PORTFOLIO_REVIEW_AGENT_ENABLED", True)
    monkeypatch.setattr(
        pra, "run_portfolio_review",
        lambda user_id, region="us", run_id=None: {
            "ok": True,
            "verdict": {"verdict": "REBALANCE", "the_one_thing": "Trim AAPL to 25%",
                        "priorities": ["Trim AAPL", "Add a defensive sleeve"],
                        "cross_holding_conflicts": [], "portfolio_bear_case": "Tech drawdown hits 80%.",
                        "confidence": 64, "rationale": None},
        },
    )
    seq = iter([
        {"current_stage_index": 1, "current_stage_name": "portfolio_stress_ranking", "total_stages": 6,
         "stages": [{"index": 1, "label": "Ranking what could hurt most"}]},
    ])
    monkeypatch.setattr("app.engines.agent_progress.get_progress",
                        lambda rid: next(seq, {"current_stage_index": 1, "current_stage_name": "x", "total_stages": 6, "stages": []}))

    import importlib
    import app.routes.portfolio as pf
    importlib.reload(pf)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(pf.router)
    yield TestClient(app)
    importlib.reload(pf)


def _events(text: str) -> list[dict]:
    return [json.loads(l[6:]) for l in text.splitlines() if l.startswith("data: ")]


def test_run_stream_emits_stage_and_verdict(client):
    r = client.post("/portfolio/agent-review/run")
    assert r.status_code == 200
    evs = _events(r.text)
    types = [e["type"] for e in evs]
    assert "run_id" in types and types[-1] == "done"
    verdicts = [e for e in evs if e["type"] == "verdict"]
    assert verdicts and verdicts[0]["verdict"]["verdict"] == "REBALANCE"
    assert verdicts[0]["verdict"]["the_one_thing"].startswith("Trim AAPL")


def test_run_stream_feature_disabled(client, monkeypatch):
    import app.engines.portfolio_review_agent as pra
    monkeypatch.setattr(pra, "PORTFOLIO_REVIEW_AGENT_ENABLED", False)
    r = client.post("/portfolio/agent-review/run")
    assert r.status_code == 200
    assert any(e["type"] == "error" and e.get("reason") == "feature_disabled" for e in _events(r.text))
