"""Client-owned review workspace for advised and hybrid investors."""
from __future__ import annotations

import json
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import text

from ..db import get_engine


ACTIVE_REVIEW_STATES = ("preparing", "ready", "held")


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _row(value: Any) -> dict[str, Any] | None:
    return dict(value._mapping) if value is not None else None


def _rows(values: Any) -> list[dict[str, Any]]:
    return [dict(value._mapping) for value in values]


def _next_review_date(value: Any, cadence: str) -> str | None:
    if cadence == "as_needed":
        return None
    try:
        current = datetime.fromisoformat(str(value or "")[:10]).date()
    except (TypeError, ValueError):
        current = datetime.now(timezone.utc).date()
    months = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}.get(cadence, 3)
    today = datetime.now(timezone.utc).date()
    while True:
        month_index = current.month - 1 + months
        year = current.year + month_index // 12
        month = month_index % 12 + 1
        current = current.replace(year=year, month=month, day=min(current.day, monthrange(year, month)[1]))
        if current > today:
            return current.isoformat()


def _event(
    conn,
    user_id: str,
    event_type: str,
    *,
    review_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    conn.execute(text("""
        INSERT INTO wealth_review_events (
          id, user_id, review_id, event_type, actor_role,
          entity_type, entity_id, metadata_json
        ) VALUES (
          :id, :user_id, :review_id, :event_type, 'client',
          :entity_type, :entity_id, :metadata_json
        )
    """), {
        "id": _id("evt"),
        "user_id": user_id,
        "review_id": review_id,
        "event_type": event_type,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "metadata_json": json.dumps(metadata or {}, separators=(",", ":")),
    })


def _relationship(conn, user_id: str) -> dict[str, Any] | None:
    return _row(conn.execute(text("""
        SELECT * FROM wealth_relationships
        WHERE user_id = :user_id AND status != 'removed'
        LIMIT 1
    """), {"user_id": user_id}).first())


def _review(conn, user_id: str, review_id: str) -> dict[str, Any] | None:
    return _row(conn.execute(text("""
        SELECT * FROM wealth_reviews
        WHERE id = :review_id AND user_id = :user_id
        LIMIT 1
    """), {"review_id": review_id, "user_id": user_id}).first())


def _ensure_demo_workspace(user_id: str) -> None:
    """Give each ephemeral demo user a complete, editable review to explore."""
    with get_engine().begin() as conn:
        try:
            is_demo = bool(conn.execute(text("""
                SELECT COALESCE(is_demo, FALSE) FROM app_users
                WHERE CAST(id AS TEXT) = CAST(:user_id AS TEXT)
            """), {"user_id": user_id}).scalar())
        except Exception:
            is_demo = False
        if not is_demo:
            return

        if _relationship(conn, user_id):
            # Existing demo sessions survive deploys. Repair only the exact stale
            # sample priority so client-authored agenda items are never rewritten.
            conn.execute(text("""
                UPDATE wealth_review_items SET
                  title = 'Growth style is 44% of the portfolio',
                  detail = 'TSM, MSFT, and NVDA share the Growth style classification. Average measured correlation is 0.01, so verify the classification without treating the names as one trade.',
                  source_ref = 'cluster:growth-style',
                  updated_at = CURRENT_TIMESTAMP
                WHERE user_id = :user_id
                  AND item_type = 'priority'
                  AND title = 'High Growth exposure is 42% of the portfolio'
                  AND source_ref = 'cluster:high-growth'
            """), {"user_id": user_id})
            return

        scheduled = (datetime.now(timezone.utc) + timedelta(days=18)).date().isoformat()
        relationship_id = _id("rel")
        review_id = _id("review")
        relationship_insert = conn.execute(text("""
            INSERT INTO wealth_relationships (
              id, user_id, management_style, adviser_name, firm_name,
              base_currency, review_cadence, next_review_at
            ) VALUES (
              :id, :user_id, 'advised', 'Maya Chen', 'Northstar Wealth',
              'USD', 'quarterly', :next_review_at
            )
            ON CONFLICT(user_id) DO NOTHING
        """), {
            "id": relationship_id,
            "user_id": user_id,
            "next_review_at": scheduled,
        })
        if relationship_insert.rowcount == 0:
            return
        conn.execute(text("""
            INSERT INTO wealth_reviews (
              id, user_id, relationship_id, title, scheduled_for, status
            ) VALUES (
              :id, :user_id, :relationship_id, :title, :scheduled_for, 'preparing'
            )
        """), {
            "id": review_id,
            "user_id": user_id,
            "relationship_id": relationship_id,
            "title": f"{datetime.fromisoformat(scheduled).strftime('%B')} portfolio review",
            "scheduled_for": scheduled,
        })

        seeded_items = [
            (
                "priority",
                "Growth style is 44% of the portfolio",
                "TSM, MSFT, and NVDA share the Growth style classification. Average measured correlation is 0.01, so verify the classification without treating the names as one trade.",
                "cluster:growth-style",
                0,
            ),
            (
                "question",
                "What evidence shows this is the highest-priority portfolio issue?",
                "Compare capital affected, downside overlap, and the change in whole-portfolio risk.",
                None,
                1,
            ),
            (
                "question",
                "What will the proposed change cost after tax and fees?",
                "Ask for the all-in implementation cost and which lots would be used.",
                None,
                2,
            ),
        ]
        for item_type, title, detail, source_ref, sort_order in seeded_items:
            conn.execute(text("""
                INSERT INTO wealth_review_items (
                  id, review_id, user_id, item_type, title, detail,
                  source_ref, owner_role, status, sort_order
                ) VALUES (
                  :id, :review_id, :user_id, :item_type, :title, :detail,
                  :source_ref, 'client', 'open', :sort_order
                )
            """), {
                "id": _id("item"),
                "review_id": review_id,
                "user_id": user_id,
                "item_type": item_type,
                "title": title,
                "detail": detail,
                "source_ref": source_ref,
                "sort_order": sort_order,
            })

        proposal_id = _id("proposal")
        conn.execute(text("""
            INSERT INTO wealth_proposals (
              id, review_id, user_id, title, source_filename, source_format,
              source_text, extraction_status, unresolved_notes, status
            ) VALUES (
              :id, :review_id, :user_id, :title, 'sample-adviser-proposal.pdf',
              'pdf', :source_text, 'review_required', :unresolved_notes, 'draft'
            )
        """), {
            "id": proposal_id,
            "review_id": review_id,
            "user_id": user_id,
            "title": "Northstar proposed allocation",
            "source_text": (
                "Reduce concentrated US growth exposure by 12 percentage points. "
                "Move 8 points to global developed equity and 4 points to short-duration bonds. "
                "Implementation is proposed in one transaction window."
            ),
            "unresolved_notes": "Confirm total fees, tax impact by lot, and implementation timing.",
        })
        _event(
            conn, user_id, "demo_review_seeded", review_id=review_id,
            entity_type="review", entity_id=review_id,
            metadata={"proposal_id": proposal_id},
        )


def get_workspace(user_id: str) -> dict[str, Any]:
    """Return the active review and all of the client-owned context around it."""
    _ensure_demo_workspace(user_id)
    with get_engine().connect() as conn:
        relationship = _relationship(conn, user_id)
        active = _row(conn.execute(text("""
            SELECT * FROM wealth_reviews
            WHERE user_id = :user_id
              AND status IN ('preparing', 'ready', 'held')
            ORDER BY CASE WHEN scheduled_for IS NULL THEN 1 ELSE 0 END,
                     scheduled_for ASC, updated_at DESC
            LIMIT 1
        """), {"user_id": user_id}).first())

        recent = _rows(conn.execute(text("""
            SELECT id, title, scheduled_for, status, meeting_notes,
                   outcome_summary, completed_at, updated_at
            FROM wealth_reviews
            WHERE user_id = :user_id AND status = 'complete'
            ORDER BY completed_at DESC, updated_at DESC
            LIMIT 6
        """), {"user_id": user_id}).all())
        followup = active or (recent[0] if recent else None)

        items: list[dict[str, Any]] = []
        proposals: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []
        if followup:
            items = _rows(conn.execute(text("""
                SELECT * FROM wealth_review_items
                WHERE user_id = :user_id AND review_id = :review_id
                ORDER BY CASE item_type
                    WHEN 'priority' THEN 0
                    WHEN 'question' THEN 1
                    WHEN 'commitment' THEN 2
                    ELSE 3 END,
                    sort_order ASC, created_at ASC
            """), {"user_id": user_id, "review_id": followup["id"]}).all())
            proposals = _rows(conn.execute(text("""
                SELECT * FROM wealth_proposals
                WHERE user_id = :user_id AND review_id = :review_id
                ORDER BY updated_at DESC
            """), {"user_id": user_id, "review_id": followup["id"]}).all())
            events = _rows(conn.execute(text("""
                SELECT event_type, actor_role, entity_type, entity_id,
                       metadata_json, created_at
                FROM wealth_review_events
                WHERE user_id = :user_id AND review_id = :review_id
                ORDER BY created_at DESC
                LIMIT 30
            """), {"user_id": user_id, "review_id": followup["id"]}).all())

    open_items = [item for item in items if item.get("status") not in ("done", "deferred")]
    return {
        "ok": True,
        "relationship": relationship,
        "active_review": active,
        "followup_review": followup,
        "items": items,
        "proposals": proposals,
        "events": events,
        "recent_reviews": recent,
        "summary": {
            "open_questions": sum(1 for item in open_items if item.get("item_type") == "question"),
            "priorities": sum(1 for item in items if item.get("item_type") == "priority"),
            "open_commitments": sum(1 for item in open_items if item.get("item_type") == "commitment"),
            "proposals": len(proposals),
        },
    }


def get_today(user_id: str) -> dict[str, Any]:
    """Review obligations worth surfacing today, without manufacturing noise."""
    workspace = get_workspace(user_id)
    relationship = workspace.get("relationship") or {}
    review = workspace.get("followup_review") or {}
    items = workspace.get("items") or []
    proposals = workspace.get("proposals") or []
    now = datetime.now(timezone.utc)

    def _days_until(value: Any) -> int | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return (parsed.date() - now.date()).days
        except (TypeError, ValueError):
            return None

    scheduled = review.get("scheduled_for") or relationship.get("next_review_at")
    review_days = _days_until(scheduled)
    commitments = [
        item for item in items
        if item.get("item_type") == "commitment" and item.get("status") not in ("done", "deferred")
    ]
    due_commitments = []
    for item in commitments:
        due_days = _days_until(item.get("due_at"))
        if due_days is not None and due_days <= 7:
            due_commitments.append({**item, "days_until_due": due_days})
    unresolved = [
        proposal for proposal in proposals
        if (
            proposal.get("extraction_status") != "verified"
            or bool(str(proposal.get("unresolved_notes") or "").strip())
        ) and proposal.get("status") not in ("accepted", "declined")
    ]
    review_soon = review_days is not None and -1 <= review_days <= 30 and review.get("status") != "complete"
    all_clear = not review_soon and not due_commitments and not unresolved
    if due_commitments:
        headline = f"{len(due_commitments)} review follow-up{'s' if len(due_commitments) != 1 else ''} need attention."
    elif unresolved:
        headline = f"{len(unresolved)} adviser proposal{'s' if len(unresolved) != 1 else ''} still need verification."
    elif review_soon:
        headline = "Your next portfolio review is approaching."
    else:
        headline = "Nothing from your review record needs attention today."
    return {
        "ok": True,
        "all_clear": all_clear,
        "headline": headline,
        "review": review or None,
        "days_until_review": review_days,
        "commitments": due_commitments,
        "unresolved_proposals": unresolved,
    }


def save_relationship(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    with get_engine().begin() as conn:
        current = _relationship(conn, user_id)
        relationship_id = current["id"] if current else _id("rel")
        params = {
            "id": relationship_id,
            "user_id": user_id,
            "management_style": payload.get("management_style") or "advised",
            "adviser_name": payload.get("adviser_name"),
            "firm_name": payload.get("firm_name"),
            "adviser_email": payload.get("adviser_email"),
            "base_currency": (payload.get("base_currency") or "USD").upper(),
            "review_cadence": payload.get("review_cadence") or "quarterly",
            "next_review_at": payload.get("next_review_at"),
        }
        if current:
            conn.execute(text("""
                UPDATE wealth_relationships SET
                  management_style = :management_style,
                  adviser_name = :adviser_name,
                  firm_name = :firm_name,
                  adviser_email = :adviser_email,
                  base_currency = :base_currency,
                  review_cadence = :review_cadence,
                  next_review_at = :next_review_at,
                  status = 'active', updated_at = CURRENT_TIMESTAMP
                WHERE id = :id AND user_id = :user_id
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO wealth_relationships (
                  id, user_id, management_style, adviser_name, firm_name,
                  adviser_email, base_currency, review_cadence, next_review_at
                ) VALUES (
                  :id, :user_id, :management_style, :adviser_name, :firm_name,
                  :adviser_email, :base_currency, :review_cadence, :next_review_at
                )
            """), params)
        _event(
            conn, user_id, "relationship_saved",
            entity_type="relationship", entity_id=relationship_id,
            metadata={"management_style": params["management_style"]},
        )
        relationship = _relationship(conn, user_id)
    return {"ok": True, "relationship": relationship}


def create_review(
    user_id: str,
    *,
    title: str,
    scheduled_for: str | None = None,
) -> dict[str, Any]:
    with get_engine().begin() as conn:
        relationship = _relationship(conn, user_id)
        existing = _row(conn.execute(text("""
            SELECT * FROM wealth_reviews
            WHERE user_id = :user_id AND status IN ('preparing', 'ready', 'held')
            ORDER BY updated_at DESC LIMIT 1
        """), {"user_id": user_id}).first())
        if existing:
            return {"ok": True, "review": existing, "existing": True}
        review_id = _id("review")
        conn.execute(text("""
            INSERT INTO wealth_reviews (
              id, user_id, relationship_id, title, scheduled_for, status
            ) VALUES (
              :id, :user_id, :relationship_id, :title, :scheduled_for, 'preparing'
            )
        """), {
            "id": review_id,
            "user_id": user_id,
            "relationship_id": relationship.get("id") if relationship else None,
            "title": title,
            "scheduled_for": scheduled_for,
        })
        _event(conn, user_id, "review_created", review_id=review_id,
               entity_type="review", entity_id=review_id)
        review = _review(conn, user_id, review_id)
    return {"ok": True, "review": review}


def update_review(user_id: str, review_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"title", "scheduled_for", "status", "meeting_notes", "outcome_summary"}
    clean = {key: value for key, value in updates.items() if key in allowed}
    if not clean:
        return {"ok": False, "error": "no_updates"}
    with get_engine().begin() as conn:
        current = _review(conn, user_id, review_id)
        if not current:
            return {"ok": False, "error": "review_not_found"}
        if clean.get("status") == "ready":
            agenda_count = int(conn.execute(text("""
                SELECT COUNT(*) FROM wealth_review_items
                WHERE review_id = :review_id AND user_id = :user_id
                  AND item_type IN ('priority', 'question')
            """), {"review_id": review_id, "user_id": user_id}).scalar() or 0)
            if agenda_count == 0:
                return {"ok": False, "error": "review_has_no_agenda"}
        if clean.get("status") == "complete":
            outcome = clean.get("outcome_summary", current.get("outcome_summary"))
            if not str(outcome or "").strip():
                return {"ok": False, "error": "review_outcome_required"}
            open_agenda = int(conn.execute(text("""
                SELECT COUNT(*) FROM wealth_review_items
                WHERE review_id = :review_id AND user_id = :user_id
                  AND item_type IN ('priority', 'question')
                  AND status NOT IN ('discussed', 'done', 'deferred')
            """), {"review_id": review_id, "user_id": user_id}).scalar() or 0)
            if open_agenda:
                return {"ok": False, "error": "review_has_open_agenda"}
            unresolved_proposals = int(conn.execute(text("""
                SELECT COUNT(*) FROM wealth_proposals
                WHERE review_id = :review_id AND user_id = :user_id
                  AND (
                    extraction_status != 'verified'
                    OR COALESCE(TRIM(unresolved_notes), '') != ''
                  )
            """), {"review_id": review_id, "user_id": user_id}).scalar() or 0)
            if unresolved_proposals:
                return {"ok": False, "error": "review_has_unresolved_proposals"}
            clean["completed_at"] = datetime.now(timezone.utc).isoformat()
        assignments = [f"{key} = :{key}" for key in clean]
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        params = {**clean, "user_id": user_id, "review_id": review_id}
        conn.execute(text(f"""
            UPDATE wealth_reviews SET {', '.join(assignments)}
            WHERE id = :review_id AND user_id = :user_id
        """), params)
        if clean.get("status") == "complete":
            relationship = _relationship(conn, user_id)
            if relationship:
                next_review_at = _next_review_date(
                    current.get("scheduled_for") or relationship.get("next_review_at"),
                    str(relationship.get("review_cadence") or "quarterly"),
                )
                conn.execute(text("""
                    UPDATE wealth_relationships SET
                      next_review_at = :next_review_at,
                      updated_at = CURRENT_TIMESTAMP
                    WHERE id = :relationship_id AND user_id = :user_id
                """), {
                    "next_review_at": next_review_at,
                    "relationship_id": relationship["id"],
                    "user_id": user_id,
                })
        _event(
            conn, user_id, "review_updated", review_id=review_id,
            entity_type="review", entity_id=review_id,
            metadata={"fields": sorted(clean.keys()), "status": clean.get("status")},
        )
        review = _review(conn, user_id, review_id)
    return {"ok": True, "review": review}


def add_item(user_id: str, review_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    item_id = _id("item")
    with get_engine().begin() as conn:
        if not _review(conn, user_id, review_id):
            return {"ok": False, "error": "review_not_found"}
        conn.execute(text("""
            INSERT INTO wealth_review_items (
              id, review_id, user_id, item_type, title, detail, source_ref,
              owner_role, status, sort_order, due_at
            ) VALUES (
              :id, :review_id, :user_id, :item_type, :title, :detail, :source_ref,
              :owner_role, 'open', :sort_order, :due_at
            )
        """), {
            "id": item_id,
            "review_id": review_id,
            "user_id": user_id,
            "item_type": payload.get("item_type") or "question",
            "title": payload.get("title") or "Untitled item",
            "detail": payload.get("detail"),
            "source_ref": payload.get("source_ref"),
            "owner_role": payload.get("owner_role") or "client",
            "sort_order": int(payload.get("sort_order") or 0),
            "due_at": payload.get("due_at"),
        })
        _event(
            conn, user_id, "review_item_added", review_id=review_id,
            entity_type=payload.get("item_type") or "question", entity_id=item_id,
            metadata={"source_ref": payload.get("source_ref")},
        )
        item = _row(conn.execute(text("""
            SELECT * FROM wealth_review_items
            WHERE id = :id AND user_id = :user_id
        """), {"id": item_id, "user_id": user_id}).first())
    return {"ok": True, "item": item}


def update_item(user_id: str, item_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"title", "detail", "owner_role", "status", "sort_order", "due_at"}
    clean = {key: value for key, value in updates.items() if key in allowed}
    if not clean:
        return {"ok": False, "error": "no_updates"}
    assignments = [f"{key} = :{key}" for key in clean]
    assignments.append("updated_at = CURRENT_TIMESTAMP")
    params = {**clean, "item_id": item_id, "user_id": user_id}
    with get_engine().begin() as conn:
        current = _row(conn.execute(text("""
            SELECT * FROM wealth_review_items
            WHERE id = :item_id AND user_id = :user_id
        """), params).first())
        if not current:
            return {"ok": False, "error": "item_not_found"}
        conn.execute(text(f"""
            UPDATE wealth_review_items SET {', '.join(assignments)}
            WHERE id = :item_id AND user_id = :user_id
        """), params)
        _event(
            conn, user_id, "review_item_updated", review_id=current["review_id"],
            entity_type=current["item_type"], entity_id=item_id,
            metadata={"fields": sorted(clean.keys()), "status": clean.get("status")},
        )
        item = _row(conn.execute(text("""
            SELECT * FROM wealth_review_items
            WHERE id = :item_id AND user_id = :user_id
        """), params).first())
    return {"ok": True, "item": item}


def delete_item(user_id: str, item_id: str) -> dict[str, Any]:
    with get_engine().begin() as conn:
        current = _row(conn.execute(text("""
            SELECT * FROM wealth_review_items
            WHERE id = :item_id AND user_id = :user_id
        """), {"item_id": item_id, "user_id": user_id}).first())
        if not current:
            return {"ok": False, "error": "item_not_found"}
        conn.execute(text("""
            DELETE FROM wealth_review_items
            WHERE id = :item_id AND user_id = :user_id
        """), {"item_id": item_id, "user_id": user_id})
        _event(
            conn, user_id, "review_item_removed", review_id=current["review_id"],
            entity_type=current["item_type"], entity_id=item_id,
        )
    return {"ok": True}


def add_proposal(user_id: str, review_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    proposal_id = _id("proposal")
    with get_engine().begin() as conn:
        if not _review(conn, user_id, review_id):
            return {"ok": False, "error": "review_not_found"}
        conn.execute(text("""
            INSERT INTO wealth_proposals (
              id, review_id, user_id, title, source_filename, source_format,
              source_text, extraction_status, unresolved_notes, status
            ) VALUES (
              :id, :review_id, :user_id, :title, :source_filename, :source_format,
              :source_text, 'review_required', :unresolved_notes, 'draft'
            )
        """), {
            "id": proposal_id,
            "review_id": review_id,
            "user_id": user_id,
            "title": payload.get("title") or "Adviser proposal",
            "source_filename": payload.get("source_filename"),
            "source_format": payload.get("source_format"),
            "source_text": payload.get("source_text"),
            "unresolved_notes": payload.get("unresolved_notes") or (
                "Confirm the extracted holdings, fees, tax assumptions, and implementation timing."
            ),
        })
        _event(
            conn, user_id, "proposal_added", review_id=review_id,
            entity_type="proposal", entity_id=proposal_id,
            metadata={"filename": payload.get("source_filename")},
        )
        proposal = _row(conn.execute(text("""
            SELECT * FROM wealth_proposals
            WHERE id = :id AND user_id = :user_id
        """), {"id": proposal_id, "user_id": user_id}).first())
    return {"ok": True, "proposal": proposal}


def update_proposal(user_id: str, proposal_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"title", "extraction_status", "unresolved_notes", "status"}
    clean = {key: value for key, value in updates.items() if key in allowed}
    if not clean:
        return {"ok": False, "error": "no_updates"}
    assignments = [f"{key} = :{key}" for key in clean]
    assignments.append("updated_at = CURRENT_TIMESTAMP")
    params = {**clean, "proposal_id": proposal_id, "user_id": user_id}
    with get_engine().begin() as conn:
        current = _row(conn.execute(text("""
            SELECT * FROM wealth_proposals
            WHERE id = :proposal_id AND user_id = :user_id
        """), params).first())
        if not current:
            return {"ok": False, "error": "proposal_not_found"}
        conn.execute(text(f"""
            UPDATE wealth_proposals SET {', '.join(assignments)}
            WHERE id = :proposal_id AND user_id = :user_id
        """), params)
        _event(
            conn, user_id, "proposal_updated", review_id=current["review_id"],
            entity_type="proposal", entity_id=proposal_id,
            metadata={"fields": sorted(clean.keys()), "status": clean.get("status")},
        )
        proposal = _row(conn.execute(text("""
            SELECT * FROM wealth_proposals
            WHERE id = :proposal_id AND user_id = :user_id
        """), params).first())
    return {"ok": True, "proposal": proposal}
