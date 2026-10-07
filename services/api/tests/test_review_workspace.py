from __future__ import annotations

from datetime import datetime, timedelta, timezone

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
        "due_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
    })["item"]

    assert relationship["relationship"]["management_style"] == "hybrid"
    assert priority["source_ref"] == "cluster:high-growth"
    assert proposal["extraction_status"] == "review_required"
    assert commitment["owner_role"] == "adviser"

    workspace.update_item("alice", question["id"], {"status": "discussed"})
    workspace.update_item("alice", priority["id"], {"status": "discussed"})
    workspace.update_proposal("alice", proposal["id"], {
        "extraction_status": "verified",
        "unresolved_notes": "",
        "status": "ready",
    })
    workspace.update_review("alice", review["id"], {
        "status": "complete",
        "outcome_summary": "Keep the current mix and review after earnings.",
    })

    completed = workspace.get_workspace("alice")
    assert completed["active_review"] is None
    assert completed["followup_review"]["id"] == review["id"]
    assert completed["relationship"]["next_review_at"] == "2027-02-12"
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


def test_review_cannot_complete_with_unresolved_work(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)
    review = workspace.create_review("alice", title="Alice review")["review"]
    priority = workspace.add_item("alice", review["id"], {
        "item_type": "priority", "title": "Verify concentration",
    })["item"]

    assert workspace.update_review("alice", review["id"], {
        "status": "complete", "outcome_summary": "No change.",
    }) == {"ok": False, "error": "review_has_open_agenda"}

    workspace.update_item("alice", priority["id"], {"status": "discussed"})
    workspace.add_proposal("alice", review["id"], {"title": "Manager proposal"})
    assert workspace.update_review("alice", review["id"], {
        "status": "complete", "outcome_summary": "No change.",
    }) == {"ok": False, "error": "review_has_unresolved_proposals"}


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
    assert demo["items"][0]["title"] == "Growth style is 44% of the portfolio"
    assert demo["items"][0]["source_ref"] == "cluster:growth-style"

    # Demo seeding is idempotent and never spills into a real account.
    assert workspace.get_workspace("demo-user")["active_review"]["id"] == demo["active_review"]["id"]
    assert workspace.get_workspace("real-user")["relationship"] is None


def test_demo_workspace_repairs_only_the_stale_seeded_priority(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('demo-user', 1)"))

    seeded = workspace.get_workspace("demo-user")
    priority = seeded["items"][0]
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE wealth_review_items SET
              title = 'High Growth exposure is 42% of the portfolio',
              source_ref = 'cluster:high-growth'
            WHERE id = :id
        """), {"id": priority["id"]})

    repaired = workspace.get_workspace("demo-user")
    assert repaired["items"][0]["title"] == "Growth style is 44% of the portfolio"
    assert repaired["items"][0]["source_ref"] == "cluster:growth-style"


def test_undated_commitments_are_followups_but_not_due_today(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)
    review = workspace.create_review("alice", title="Alice review")["review"]
    workspace.add_item("alice", review["id"], {
        "item_type": "commitment",
        "title": "Agree a date later",
    })

    assert workspace.get_workspace("alice")["summary"]["open_commitments"] == 1
    assert workspace.get_today("alice")["commitments"] == []


def test_verified_proposal_with_open_inputs_still_needs_attention(monkeypatch):
    engine = _engine()
    monkeypatch.setattr(workspace, "get_engine", lambda: engine)
    review = workspace.create_review("alice", title="Alice review")["review"]
    proposal = workspace.add_proposal("alice", review["id"], {
        "title": "Manager proposal",
        "unresolved_notes": "Confirm fees.",
    })["proposal"]
    workspace.update_proposal("alice", proposal["id"], {"extraction_status": "verified"})

    today = workspace.get_today("alice")
    assert [item["id"] for item in today["unresolved_proposals"]] == [proposal["id"]]
