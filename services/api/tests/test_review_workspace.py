from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.engines import review_workspace as workspace
from app.migrations.versions.v20261006_0295_advised_review_workspace import upgrade


def _engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE app_users (
              id TEXT PRIMARY KEY,
              is_demo INTEGER NOT NULL DEFAULT 0
            )
        """))
        upgrade(conn)
    return engine


def test_review_workspace_persists_the_full_client_review_loop(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)

    relationship = workspace.save_relationship("alice", {
        "management_style": "hybrid",
        "adviser_name": "Maya Chen",
        "firm_name": "Northstar Wealth",
        "review_cadence": "quarterly",
        "next_review_at": "2026-11-12",
    })
    review = workspace.create_review(
        "alice", title="November portfolio review", scheduled_for="2026-11-12",
    )["review"]
    priority = workspace.add_item("alice", review["id"], {
        "item_type": "priority",
        "title": "High Growth exposure",
        "detail": "Verify whether the holdings behave as one exposure.",
        "source_ref": "cluster:high-growth",
    })["item"]
    question = workspace.add_item("alice", review["id"], {
        "item_type": "question",
        "title": "What changes if expected returns are lower?",
    })["item"]
    proposal = workspace.add_proposal("alice", review["id"], {
        "title": "Manager proposal",
        "source_filename": "proposal.pdf",
        "source_format": "pdf",
        "source_text": "Reduce technology exposure and add global equity.",
    })["proposal"]
    commitment = workspace.add_item("alice", review["id"], {
        "item_type": "commitment",
        "title": "Send the fee schedule",
        "owner_role": "adviser",
    })["item"]

    assert relationship["relationship"]["management_style"] == "hybrid"
    assert priority["source_ref"] == "cluster:high-growth"
    assert proposal["extraction_status"] == "review_required"
    assert commitment["owner_role"] == "adviser"

    workspace.update_item("alice", question["id"], {"status": "discussed"})
    workspace.update_review("alice", review["id"], {
        "status": "complete",
        "outcome_summary": "Keep the current mix and review after earnings.",
    })

    completed = workspace.get_workspace("alice")
    assert completed["active_review"] is None
    assert completed["followup_review"]["id"] == review["id"]
    assert any(item["id"] == commitment["id"] for item in completed["items"])
    assert completed["recent_reviews"][0]["outcome_summary"].startswith("Keep")

    today = workspace.get_today("alice")
    assert today["all_clear"] is False
    assert today["commitments"][0]["title"] == "Send the fee schedule"

    with engine.connect() as conn:
        events = conn.execute(text(
            "SELECT event_type FROM wealth_review_events WHERE user_id='alice'"
        )).scalars().all()
    assert "relationship_saved" in events
    assert "proposal_added" in events
    assert "review_updated" in events


def test_review_workspace_never_crosses_user_scope(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)
    review = workspace.create_review("alice", title="Alice review")["review"]
    workspace.add_item("alice", review["id"], {
        "item_type": "question", "title": "Alice's question",
    })

    assert workspace.get_workspace("bob")["active_review"] is None
    assert workspace.update_review("bob", review["id"], {"status": "ready"}) == {
        "ok": False, "error": "review_not_found",
    }


def test_demo_workspace_opens_as_a_complete_sample_review(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users (id, is_demo) VALUES ('demo-user', 1), ('real-user', 0)"
        ))

    demo = workspace.get_workspace("demo-user")
    assert demo["relationship"]["adviser_name"] == "Maya Chen"
    assert demo["active_review"]["status"] == "preparing"
    assert demo["summary"] == {
        "open_questions": 2,
        "priorities": 1,
        "open_commitments": 0,
        "proposals": 1,
    }
    assert demo["proposals"][0]["unresolved_notes"].startswith("Confirm total fees")

    # Demo seeding is idempotent and never spills into a real account.
    assert workspace.get_workspace("demo-user")["active_review"]["id"] == demo["active_review"]["id"]
    assert workspace.get_workspace("real-user")["relationship"] is None
