"""The investment policy statement.

The rebalancing path expires. It is this quarter's execution against
today's lots at today's prices, and next quarter it is wrong. The policy
statement does not expire: what you hold, why, what would take you out of
it, and how you will rebalance when it drifts. It is the document worth
re-reading in two years, or handing to someone who has to make decisions
on your behalf.

It is also the cleanest expression of this product's position. Every line
in it is authored by the user — the mix, the reason, the drift band, the
conditions that would change their mind. What the system contributes is
evidence and arithmetic. A policy statement written *by* an adviser *for*
a client is advice; one a person writes for themselves, with the numbers
checked, is a record.

Versions are kept rather than overwritten. A policy that changed in March
and again in September tells you something about the author that a single
current row cannot, and the whole point of keeping a conviction record is
that it survives the mood that produced it.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from sqlalchemy import text

from ...db import get_engine
from . import plan as plan_engine

log = logging.getLogger(__name__)

ENGINE_VERSION = "transition_ips:v1"

MIN_RATIONALE_CHARS = 12
DEFAULT_DRIFT_BAND_PCT = 5.0
CADENCES = ("quarterly", "semiannual", "annual", "on_drift_only")
DECISION_STATUSES = ("recorded", "quiet", "needs_review", "revisited", "resolved")
RESOLUTION_OUTCOMES = ("reaffirmed", "revised", "retired", "confirmed", "refuted")
DEFAULT_DECISION_KEY = "portfolio"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def _decision_key(evidence: dict | None) -> str:
    """A stable, user-owned decision identity derived from its saved scope."""
    payload = evidence if isinstance(evidence, dict) else {}
    scope = payload.get("decision_scope") if isinstance(payload.get("decision_scope"), dict) else {}
    raw = str(scope.get("candidate_id") or "").strip()
    if not raw:
        impact = payload.get("live_decision_impact") if isinstance(payload.get("live_decision_impact"), dict) else {}
        symbol = str(impact.get("symbol") or "").strip().upper()
        raw = f"single:{symbol}" if symbol else DEFAULT_DECISION_KEY
    cleaned = re.sub(r"[^A-Za-z0-9:._-]+", "-", raw).strip("-")
    return (cleaned or DEFAULT_DECISION_KEY)[:120]


def _record_event(
    conn,
    *,
    decision_id: int,
    user_id: str,
    event_type: str,
    status: str | None = None,
    outcome: str | None = None,
    note: str | None = None,
    metadata: dict | None = None,
) -> None:
    conn.execute(text(
        "INSERT INTO transition_decision_events (decision_id, user_id, event_type, "
        "status, outcome, note, metadata_json, created_at) "
        "VALUES (:decision_id, :user_id, :event_type, :status, :outcome, :note, :metadata, :created_at)"
    ), {
        "decision_id": decision_id,
        "user_id": user_id,
        "event_type": event_type,
        "status": status,
        "outcome": outcome,
        "note": (note or "").strip() or None,
        "metadata": json.dumps(metadata, sort_keys=True) if metadata else None,
        "created_at": _now(),
    })


def draft_ips(user_id: str, plan_id: int) -> dict:
    """What the statement would say, before anything is committed.

    Deliberately a draft rather than a suggestion: it restates what the
    user has already chosen and leaves every field they have not filled in
    empty rather than proposing a value for it.
    """
    loaded = plan_engine.get_plan(user_id, plan_id)
    if not loaded.get("ok"):
        return loaded
    plan = loaded["plan"]
    target = plan.get("target") or {}
    return {
        "ok": True,
        "engine_version": ENGINE_VERSION,
        "plan_id": plan_id,
        "target": target or None,
        "rationale": plan.get("rationale"),
        "drift_band_pct": None,
        "review_cadence": None,
        "sections": [
            {
                "key": "holdings",
                "title": "What I will hold",
                "filled": bool(target.get("weights")),
                "prompt": "The mix, as weights. Chosen in the lab.",
            },
            {
                "key": "why",
                "title": "Why this, and not something else",
                "filled": bool((plan.get("rationale") or "").strip()),
                "prompt": (
                    "The sentence that will still make sense to you in two years, "
                    "when the percentages alone will not."
                ),
            },
            {
                "key": "rebalancing",
                "title": "When I will rebalance",
                "filled": False,
                "prompt": "How far it has to drift, and how often you will look.",
            },
            {
                "key": "revisit",
                "title": "What would change my mind",
                "filled": False,
                "prompt": (
                    "Written now, while none of it is happening — the only time it "
                    "can be written honestly."
                ),
            },
        ],
    }


def commit_ips(
    user_id: str,
    plan_id: int,
    rationale: str,
    drift_band_pct: float | None = None,
    review_cadence: str = "annual",
    revisit: list[str] | None = None,
    evidence: dict | None = None,
    single_name_limit_pct: float | None = None,
) -> dict:
    """Freeze a policy statement. Supersedes the previous version, keeps it.

    `single_name_limit_pct` caps any one company as a share of the portfolio,
    counting grants and fund look-through (register item 34). The target stays
    in asset classes; the limit is a constraint the gap and the path read.
    """
    try:
        loaded = plan_engine.get_plan(user_id, plan_id)
        if not loaded.get("ok"):
            return loaded
        plan = loaded["plan"]
        target = plan.get("target")
        if not target or not target.get("weights"):
            return {
                "ok": False, "error": "target_not_set",
                "detail": "A policy statement needs a mix. Choose one in the lab first.",
            }

        cleaned = (rationale or "").strip()
        if len(cleaned) < MIN_RATIONALE_CHARS:
            return {
                "ok": False, "error": "rationale_required",
                "detail": (
                    "A policy with no reason is a number you will not recognise as "
                    "yours. Say what you are trying to achieve."
                ),
            }
        if review_cadence not in CADENCES:
            return {"ok": False, "error": "unknown_cadence", "supported": list(CADENCES)}

        band = DEFAULT_DRIFT_BAND_PCT if drift_band_pct is None else float(drift_band_pct)
        limit = None if single_name_limit_pct is None else float(single_name_limit_pct)
        if limit is not None and not (1.0 <= limit <= 50.0):
            return {"ok": False, "error": "single_name_limit_out_of_range", "supported": "1 to 50"}
        if not (0.5 <= band <= 25.0):
            return {"ok": False, "error": "drift_band_out_of_range", "supported": "0.5 to 25"}

        decision_key = _decision_key(evidence)
        eng = get_engine()
        with eng.connect() as conn:
            current = conn.execute(
                text(
                    "SELECT COALESCE(MAX(version), 0) FROM transition_ips "
                    "WHERE plan_id = :p AND user_id = :u"
                ),
                {"p": plan_id, "u": user_id},
            ).scalar() or 0
            previous_for_decision = conn.execute(text(
                "SELECT id FROM transition_ips WHERE plan_id = :p AND user_id = :u "
                "AND decision_key = :decision_key ORDER BY version DESC LIMIT 1"
            ), {"p": plan_id, "u": user_id, "decision_key": decision_key}).scalar()
            # Only an earlier version of this same decision is superseded.
            # Other active decisions in the portfolio remain independently
            # reviewable and monitorable.
            conn.execute(
                text(
                    "UPDATE transition_ips SET superseded_at = :ts "
                    "WHERE plan_id = :p AND user_id = :u AND decision_key = :decision_key "
                    "AND superseded_at IS NULL"
                ),
                {"ts": _now(), "p": plan_id, "u": user_id, "decision_key": decision_key},
            )
            conn.execute(
                text(
                    "INSERT INTO transition_ips (plan_id, user_id, version, target_json, "
                    "evidence_json, rationale, drift_band_pct, review_cadence, "
                    "revisit_json, single_name_limit_pct, status, decision_key, created_at) "
                    "VALUES (:p, :u, :v, :t, :e, :r, :b, :c, :rv, :lim, 'recorded', "
                    ":decision_key, :ts)"
                ),
                {
                    "p": plan_id, "u": user_id, "v": int(current) + 1,
                    "t": json.dumps(target, sort_keys=True),
                    "e": json.dumps(evidence, sort_keys=True) if evidence else None,
                    "r": cleaned, "b": band, "c": review_cadence,
                    "rv": json.dumps([s.strip() for s in (revisit or []) if s.strip()]),
                    "lim": limit,
                    "decision_key": decision_key,
                    "ts": _now(),
                },
            )
            saved_id = conn.execute(text(
                "SELECT id FROM transition_ips WHERE plan_id = :p AND user_id = :u "
                "AND version = :v LIMIT 1"
            ), {"p": plan_id, "u": user_id, "v": int(current) + 1}).scalar()
            if saved_id is not None:
                _record_event(
                    conn,
                    decision_id=int(saved_id),
                    user_id=user_id,
                    event_type="revised" if previous_for_decision is not None else "recorded",
                    status="recorded",
                    note="Decision saved.",
                    metadata={"decision_key": decision_key, "version": int(current) + 1},
                )
            conn.commit()
        return get_ips(user_id, plan_id, decision_key=decision_key)
    except Exception as exc:
        log.exception("commit_ips failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def get_ips(
    user_id: str,
    plan_id: int,
    include_history: bool = True,
    decision_key: str | None = None,
    decision_id: int | None = None,
) -> dict:
    """One decision and the versions of that same decision it replaced."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            selected_key = decision_key
            if decision_id is not None:
                selected_key = conn.execute(text(
                    "SELECT decision_key FROM transition_ips WHERE id = :id "
                    "AND plan_id = :p AND user_id = :u"
                ), {"id": decision_id, "p": plan_id, "u": user_id}).scalar()
            if not selected_key:
                selected_key = conn.execute(text(
                    "SELECT decision_key FROM transition_ips WHERE plan_id = :p AND user_id = :u "
                    "AND superseded_at IS NULL ORDER BY version DESC LIMIT 1"
                ), {"p": plan_id, "u": user_id}).scalar()
            if not selected_key:
                selected_key = conn.execute(text(
                    "SELECT decision_key FROM transition_ips WHERE plan_id = :p AND user_id = :u "
                    "ORDER BY version DESC LIMIT 1"
                ), {"p": plan_id, "u": user_id}).scalar()
            if not selected_key:
                return {"ok": False, "error": "no_ips", "plan_id": plan_id}
            rows = conn.execute(
                text(
                    "SELECT id, version, target_json, evidence_json, rationale, "
                    "drift_band_pct, review_cadence, revisit_json, single_name_limit_pct, "
                    "status, revisited_at, resolved_outcome, resolved_at, resolution_note, "
                    "superseded_at, created_at, decision_key "
                    "FROM transition_ips WHERE plan_id = :p AND user_id = :u "
                    "AND decision_key = :decision_key "
                    "ORDER BY version DESC"
                ),
                {"p": plan_id, "u": user_id, "decision_key": selected_key},
            ).fetchall()
        if not rows:
            return {"ok": False, "error": "no_ips", "plan_id": plan_id}

        def _shape(row) -> dict:
            m = row._mapping
            return {
                "id": m["id"],
                "version": m["version"],
                "target": _loads(m["target_json"]),
                "evidence": _loads(m["evidence_json"]),
                "rationale": m["rationale"],
                "drift_band_pct": m["drift_band_pct"],
                "single_name_limit_pct": m.get("single_name_limit_pct"),
                "review_cadence": m["review_cadence"],
                "revisit": _loads(m["revisit_json"]) or [],
                "status": m.get("status") or "recorded",
                "revisited_at": str(m["revisited_at"]) if m.get("revisited_at") else None,
                "resolved_outcome": m.get("resolved_outcome"),
                "resolved_at": str(m["resolved_at"]) if m.get("resolved_at") else None,
                "resolution_note": m.get("resolution_note"),
                "decision_key": m.get("decision_key") or DEFAULT_DECISION_KEY,
                "superseded_at": str(m["superseded_at"]) if m["superseded_at"] else None,
                "created_at": str(m["created_at"]),
            }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "plan_id": plan_id,
            "decision_key": selected_key,
            "current": _shape(rows[0]),
            "history": [_shape(r) for r in rows[1:]] if include_history else [],
            "note": (
                "Written by you. The system supplied the evidence and checked the "
                "arithmetic; the policy is yours."
            ),
        }
    except Exception as exc:
        log.exception("get_ips failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def update_decision_status(
    user_id: str,
    plan_id: int,
    status: str,
    outcome: str | None = None,
    note: str | None = None,
    decision_id: int | None = None,
    decision_key: str | None = None,
) -> dict:
    """Move the current Decision Record through its user-owned lifecycle."""
    if status not in DECISION_STATUSES:
        return {"ok": False, "error": "unknown_status", "supported": list(DECISION_STATUSES)}
    if outcome is not None and outcome not in RESOLUTION_OUTCOMES:
        return {"ok": False, "error": "unknown_outcome", "supported": list(RESOLUTION_OUTCOMES)}
    if status == "resolved" and outcome is None:
        return {"ok": False, "error": "resolution_outcome_required"}
    if status != "resolved" and outcome is not None:
        return {"ok": False, "error": "outcome_only_valid_when_resolved"}

    now = _now()
    # `quiet` is written by a user confirming that the record still holds, so
    # it is a real review too. `recorded` and `needs_review` are state changes,
    # not completed reviews.
    revisited_at = now if status in ("quiet", "revisited", "resolved") else None
    resolved_at = now if status == "resolved" else None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            where = "plan_id = :p AND user_id = :u AND superseded_at IS NULL"
            params: dict = {"p": plan_id, "u": user_id}
            if decision_id is not None:
                where += " AND id = :decision_id"
                params["decision_id"] = decision_id
            elif decision_key:
                where += " AND decision_key = :decision_key"
                params["decision_key"] = decision_key
            current = conn.execute(text(
                f"SELECT id, decision_key FROM transition_ips WHERE {where} "
                "ORDER BY version DESC LIMIT 1"
            ), params).first()
            if not current:
                return {"ok": False, "error": "no_decision_record", "plan_id": plan_id}
            conn.execute(text(
                "UPDATE transition_ips SET status = :status, "
                "revisited_at = COALESCE(:revisited_at, revisited_at), "
                "resolved_outcome = :outcome, resolved_at = :resolved_at, "
                "resolution_note = :note WHERE id = :id AND user_id = :u"
            ), {
                "status": status,
                "revisited_at": revisited_at,
                "outcome": outcome,
                "resolved_at": resolved_at,
                "note": (note or "").strip() or None,
                "id": current._mapping["id"],
                "u": user_id,
            })
            _record_event(
                conn,
                decision_id=int(current._mapping["id"]),
                user_id=user_id,
                event_type="resolved" if status == "resolved" else "reviewed" if status == "quiet" else "reopened" if status == "revisited" else "status_changed",
                status=status,
                outcome=outcome,
                note=note,
            )
            conn.commit()
        return get_ips(user_id, plan_id, decision_id=int(current._mapping["id"]))
    except Exception as exc:
        log.exception("update_decision_status failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# --- The document -------------------------------------------------------------
#
# What an adviser hands over is a plan you can keep, re-read in two years, or
# give to whoever has to make decisions on your behalf. What this product had
# was the same content in a database, rendered as form fields. The difference
# between those two things is most of the reason someone pays for one and not
# the other.
#
# The voice matters and is not decoration. Every line is in the first person,
# because the user wrote it — the mix, the reason, the band, the conditions.
# A statement written *by* an adviser *for* a client is advice; one a person
# writes for themselves, with the arithmetic checked, is a record. Rendering it
# in Dawo's voice would quietly convert the second into the first.

_CADENCE_WORDS = {
    "quarterly": "every quarter",
    "semiannual": "twice a year",
    "annual": "once a year",
    "on_drift_only": "only when it drifts past the band below",
}

ASSET_LABELS = {
    "global_equity": "Global equity",
    "us_equity": "US large cap",
    "us_small_cap": "US small cap",
    "em_equity": "Emerging market equity",
    "exus_equity": "Developed ex-US equity",
    "nominal_bonds": "Government bonds",
    "inflation_linked": "Inflation-linked bonds",
    "inflation_linked_bonds": "Inflation-linked bonds",
    "gold": "Gold",
    "commodities": "Broad commodities",
    "broad_commodities": "Broad commodities",
    "managed_futures": "Managed futures",
    "cash": "Cash",
}


def _label(key: str) -> str:
    return ASSET_LABELS.get(key, key.replace("_", " ").capitalize())


def _date(value: str | None) -> str:
    return (value or "")[:10]


def render_markdown(user_id: str, plan_id: int) -> dict:
    """The policy statement as a document. Returns {"ok", "markdown", ...}."""
    try:
        loaded = get_ips(user_id, plan_id, include_history=True)
        if not loaded.get("ok"):
            return loaded
        current = loaded["current"]
        history = loaded.get("history") or []

        weights = ((current.get("target") or {}).get("weights") or {})
        ordered = sorted(weights.items(), key=lambda kv: -float(kv[1] or 0))

        lines: list[str] = []
        lines.append("# Investment Decision Record")
        lines.append("")
        lines.append(
            f"*Version {current['version']} · written {_date(current['created_at'])}*"
        )
        if history:
            lines.append(
                f"*Supersedes {len(history)} earlier "
                f"{'version' if len(history) == 1 else 'versions'}, kept below.*"
            )
        lines.append("")
        lines.append(
            "This is my decision record. Dawo supplied the evidence and checked the "
            "arithmetic; the decisions here are mine."
        )
        lines.append("")

        evidence = current.get("evidence") or {}
        record = evidence.get("decision_record") if isinstance(evidence, dict) else None
        record = record if isinstance(record, dict) else {}
        statement = str(record.get("statement") or "").strip()
        if statement:
            lines.append("## Decision")
            lines.append("")
            lines.append(f"> **{statement}**")
            lines.append("")
            tax_cost = record.get("estimated_tax_cost")
            if isinstance(tax_cost, (int, float)):
                currency = str((evidence.get("live_decision_impact") or {}).get("currency") or "USD")
                lines.append(f"Estimated tax cost on the accepted route: **{currency} {float(tax_cost):,.0f}**.")
            else:
                lines.append("Estimated tax cost on the accepted route: *not available from complete lots.*")
            lines.append("")

        lines.append("## What I will hold")
        lines.append("")
        if ordered:
            lines.append("| Asset class | Weight |")
            lines.append("|---|---:|")
            for key, value in ordered:
                lines.append(f"| {_label(key)} | {float(value) * 100:.1f}% |")
        else:
            lines.append("*No mix recorded.*")
        limit = current.get("single_name_limit_pct")
        if limit is not None:
            lines.append("")
            lines.append(
                f"No single company above {float(limit):.0f}% of the portfolio, counting "
                "unvested grants and what my funds hold of it."
            )
        lines.append("")

        lines.append("## Why this, and not something else")
        lines.append("")
        lines.append((current.get("rationale") or "").strip() or "*Not recorded.*")
        lines.append("")

        evidence_used = record.get("evidence_used") or []
        if isinstance(evidence_used, list) and evidence_used:
            lines.append("## Evidence used")
            lines.append("")
            for item in evidence_used:
                if not isinstance(item, dict):
                    continue
                label = str(item.get("label") or "Evidence")
                detail = str(item.get("detail") or "").strip()
                source = str(item.get("source") or "").strip()
                lines.append(f"- **{label}**: {detail}" + (f" Source: {source}." if source else ""))
            lines.append("")

        alternatives = record.get("alternatives_considered") or []
        if isinstance(alternatives, list) and alternatives:
            lines.append("## Alternatives considered")
            lines.append("")
            for alternative in alternatives:
                if not isinstance(alternative, dict):
                    continue
                chosen = " — **chosen**" if alternative.get("selected") else ""
                consequence = str(alternative.get("consequence") or "").strip()
                lines.append(f"- **{alternative.get('label') or 'Alternative'}**{chosen}" + (f": {consequence}" if consequence else ""))
            lines.append("")

        lines.append("## When I will rebalance")
        lines.append("")
        cadence = _CADENCE_WORDS.get(current.get("review_cadence") or "", "on no fixed schedule")
        band = current.get("drift_band_pct")
        lines.append(f"I will look at this **{cadence}**.")
        if band is not None:
            lines.append("")
            lines.append(
                f"I will act when any holding drifts more than **{float(band):.0f} "
                "percentage points** from the weight above. Inside that band I will "
                "leave it alone — that is what the band is for."
            )
        lines.append("")

        lines.append("## What would change my mind")
        lines.append("")
        revisit = current.get("revisit") or []
        if revisit:
            lines.append(
                "Written while none of it was happening, which is the only time it "
                "can be written honestly:"
            )
            lines.append("")
            for item in revisit:
                lines.append(f"- {item}")
        else:
            lines.append("*Nothing recorded. This is the section worth going back to fill in.*")
        lines.append("")

        personal_note = str(record.get("personal_note") or "").strip()
        if personal_note:
            lines.append("## Personal note")
            lines.append("")
            lines.append(personal_note)
            lines.append("")

        if history:
            lines.append("## What this replaced")
            lines.append("")
            lines.append(
                "Kept rather than overwritten. A policy that changed twice in a year "
                "says something about the year, and about me, that the current "
                "version alone cannot."
            )
            lines.append("")
            for entry in history:
                lines.append(
                    f"**Version {entry['version']}** — written {_date(entry['created_at'])}, "
                    f"replaced {_date(entry.get('superseded_at'))}"
                )
                lines.append("")
                rationale = (entry.get("rationale") or "").strip()
                if rationale:
                    lines.append(f"> {rationale}")
                    lines.append("")

        lines.append("---")
        lines.append("")
        lines.append(
            "*Not advice, and not a recommendation. Dawo has no discretion over "
            "this portfolio and executes nothing.*"
        )

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "plan_id": plan_id,
            "version": current["version"],
            "markdown": "\n".join(lines),
            "filename": f"investment-decision-v{current['version']}.md",
        }
    except Exception as exc:
        log.exception("render_markdown failed: %s", exc)
        return {"ok": False, "error": str(exc)}
