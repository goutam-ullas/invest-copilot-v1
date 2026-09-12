"""Examined conviction — the user-authored conviction artifact + ACC measurement.

The write-path behind "confident hold, because ->": one append-only row per
authoring act in `examined_conviction`, plus `compute_acc` — Authored-Conviction
Coverage, the share of a user's portfolio dollar-weight under a qualifying
trailing-window conviction they authored and chose to keep holding.

Load-bearing mechanic: the **price-trigger gate** — a conviction examined off a
price move only counts if the recorded action is a reasoned hold/add
(inaction-under-noise), never a price-triggered trim (reaction-to-noise). An
in-window `valuation_edits` row counts unconditionally (editing a DCF is
deliberate authoring, not a noise-trim) — capture before surface.

Follows the house engine contract: env-gated, returns {"ok": bool, ...},
never raises; per-user fetches return dict | None.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

EXAMINED_CONVICTION_ENABLED = os.getenv("EXAMINED_CONVICTION_ENABLED", "1").lower() in ("1", "true", "yes")
ACC_WINDOW_DAYS = int(os.getenv("ACC_WINDOW_DAYS", "90"))

_HOLD_ACTIONS = ("hold", "add")
_PROVENANCE = ("price", "filing", "guidance", "rating", "pull")
# Held-position stances (the ACC vocabulary — Hold/Add/Trim/Exit).
_ACTIONS = ("hold", "add", "trim", "exit")
# Candidate stances for a NON-HELD name authored off the research feed (C1
# "front door -> capture"). These are additive and deliberately kept OUT of the
# _ACTIONS held-vocabulary: ACC is measured over portfolio_positions (see
# _IS_EXAMINED_SQL / compute_acc), so a candidate conviction on a name the user
# does not hold never enters the ACC numerator or denominator — it still
# compounds the per-user calibration record, which is the whole point.
_CANDIDATE_ACTIONS = ("conviction_buy", "watching", "pass")
_ALL_ACTIONS = _ACTIONS + _CANDIDATE_ACTIONS

# The single "examined" predicate — the price-trigger gate + the valuation_edits
# union, both bound to the trailing ACC window. compute_acc and open_questions
# share this EXACT SQL so the open-question count is byte-consistent with the ACC
# numerator (a position examined per compute_acc is never an open question).
# Correlated on pp.symbol; bind params :u (user_id) and :cut (window cutoff).
_IS_EXAMINED_SQL = """
  EXISTS (
    SELECT 1 FROM examined_conviction ec
    WHERE ec.user_id = :u AND ec.symbol = pp.symbol
      AND ec.created_at >= :cut
      AND (ec.trigger_provenance <> 'price' OR ec.stance_action IN ('hold','add'))
  ) OR EXISTS (
    SELECT 1 FROM valuation_edits ve
    WHERE ve.user_id = :u AND ve.symbol = pp.symbol
      AND ve.updated_at >= :cut
  )
"""


def _loads_json(v):
    if v is None or isinstance(v, (dict, list)):
        return v
    try:
        import json as _json
        return _json.loads(v)
    except Exception:
        return None


def _store_context(conn, base_params: dict, context: dict | None) -> None:
    """The state of the world when the conviction was written.

    Stored as a separate statement, savepoint-wrapped, so a database predating
    the column still records the CONVICTION rather than losing it: the call
    matters more than the context that explains it later.
    """
    if not context:
        return
    import json as _json
    try:
        with conn.begin_nested():
            conn.execute(text("""
                UPDATE examined_conviction SET context_json = :cj
                WHERE id = (SELECT MAX(id) FROM examined_conviction
                            WHERE user_id = :u AND symbol = :s)
            """), {"cj": _json.dumps(context, default=str),
                   "u": base_params["u"], "s": base_params["s"]})
    except Exception as e:
        log.debug("conviction context not stored: %s", e)


def _store_driver_capture(conn, base_params: dict, user_driver_values, repriced_value, revisit_driver_id,
                          revisit_relative_to_bar: bool = False) -> None:
    """The user's column of the driver table (driver-model plan, Phase 4):
    the values they authored, the price they reprice to, the driver their
    revisit watches, and whether that revisit is measured against the bar on
    the day of the print (What the Price Needs, release 1) rather than a fixed
    number. Savepoint-wrapped like the context, for the same reason."""
    if not user_driver_values and repriced_value is None and not revisit_driver_id:
        return
    import json as _json
    try:
        with conn.begin_nested():
            conn.execute(text("""
                UPDATE examined_conviction
                   SET user_driver_values_json = :dv, repriced_value = :rv, revisit_driver_id = :rd,
                       revisit_relative_to_bar = :rel
                 WHERE id = (SELECT MAX(id) FROM examined_conviction WHERE user_id = :u AND symbol = :s)
            """), {"dv": _json.dumps(user_driver_values or {}, default=str),
                   "rv": float(repriced_value) if repriced_value is not None else None,
                   "rd": revisit_driver_id, "rel": bool(revisit_relative_to_bar),
                   "u": base_params["u"], "s": base_params["s"]})
    except Exception as e:
        log.debug("driver capture not stored: %s", e)


def record_examined_conviction(user_id, symbol, *, stance_action, reason,
                               stance=None, conviction=None, revisit_condition=None,
                               revisit_by=None, trigger_provenance="pull",
                               source_artifact="stance", grounded_signals=0,
                               region="us", allocation_batch_id=None,
                               allocation_pct=None, revisit_metric=None,
                               revisit_comparator=None, revisit_threshold=None,
                               revisit_unit=None, revisit_source_run_ts=None,
                               context=None, user_driver_values=None, repriced_value=None,
                               revisit_driver_id=None, revisit_relative_to_bar=False) -> dict:
    """Append a user-authored conviction artifact. Validates non-empty reason +
    enum fields at the engine boundary. Returns {ok}. Never raises.

    `allocation_batch_id` / `allocation_pct` are OPTIONAL (default None) and only
    set by the Track-B batch allocation path — every existing single-symbol
    caller is unaffected (both columns are nullable and default NULL).

    The `revisit_*` structured fields (Phase 4, all OPTIONAL) let a conviction
    ADOPT an engine scenario trigger as a MACHINE-RESOLVABLE revisit condition:
    when a matching scenario trigger fires, the falsifier watcher resolves this
    row (condition_fired). `revisit_kind` is DERIVED — 'falsifier' when a
    `revisit_metric` is supplied, else 'free_text' (the legacy default). A
    free-text `revisit_condition` may coexist as the human-readable prose. The
    columns are written defensively: on a DB predating migration 0218 (no
    structured columns) we fall back to the legacy INSERT so nothing breaks."""
    if not EXAMINED_CONVICTION_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        sym = (symbol or "").upper().strip()
        reason = (reason or "").strip()
        if not user_id or not sym:
            return {"ok": False, "error": "missing_user_or_symbol"}
        if not reason:                                  # anti-hollow guard (brake B at source)
            return {"ok": False, "error": "reason_required"}
        if stance_action not in _ALL_ACTIONS:
            return {"ok": False, "error": "bad_stance_action"}
        prov = trigger_provenance if trigger_provenance in _PROVENANCE else "pull"
        try:
            alloc_pct = float(allocation_pct) if allocation_pct is not None else None
        except (TypeError, ValueError):
            alloc_pct = None
        try:
            revisit_thr = float(revisit_threshold) if revisit_threshold is not None else None
        except (TypeError, ValueError):
            revisit_thr = None
        revisit_kind = "falsifier" if revisit_metric else "free_text"
        base_params = {"u": user_id, "s": sym, "r": region, "st": stance,
                       "sa": stance_action, "c": conviction, "rs": reason,
                       "rc": revisit_condition, "rb": revisit_by, "tp": prov,
                       "src": source_artifact, "gs": int(grounded_signals or 0),
                       "abid": allocation_batch_id, "apct": alloc_pct}
        struct_params = {"rk": revisit_kind, "rm": revisit_metric,
                         "rcp": revisit_comparator, "rt": revisit_thr,
                         "ru": revisit_unit, "rsr": revisit_source_run_ts}
        eng = get_engine()
        with eng.connect() as conn:
            try:
                with conn.begin_nested():
                    conn.execute(text("""
                        INSERT INTO examined_conviction
                          (user_id, symbol, region, stance, stance_action, conviction, reason,
                           revisit_condition, revisit_by, trigger_provenance, source_artifact,
                           grounded_signals, allocation_batch_id, allocation_pct,
                           revisit_kind, revisit_metric, revisit_comparator,
                           revisit_threshold, revisit_unit, revisit_source_run_ts)
                        VALUES (:u,:s,:r,:st,:sa,:c,:rs,:rc,:rb,:tp,:src,:gs,:abid,:apct,
                                :rk,:rm,:rcp,:rt,:ru,:rsr)
                    """), {**base_params, **struct_params})
                _store_context(conn, base_params, context)
                _store_driver_capture(conn, base_params, user_driver_values, repriced_value, revisit_driver_id,
                                      revisit_relative_to_bar=bool(revisit_relative_to_bar))
            except Exception as e:
                # DB predates the structured-revisit columns → legacy INSERT.
                log.debug("record_examined_conviction structured insert fell back: %s", e)
                conn.execute(text("""
                    INSERT INTO examined_conviction
                      (user_id, symbol, region, stance, stance_action, conviction, reason,
                       revisit_condition, revisit_by, trigger_provenance, source_artifact,
                       grounded_signals, allocation_batch_id, allocation_pct)
                    VALUES (:u,:s,:r,:st,:sa,:c,:rs,:rc,:rb,:tp,:src,:gs,:abid,:apct)
                """), base_params)
                _store_context(conn, base_params, context)
            conn.commit()
        return {"ok": True, "symbol": sym}
    except Exception as e:
        log.warning("record_examined_conviction(%s,%s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


def record_allocation_conviction(user_id, items, reason, *, region="us",
                                 conviction=None, revisit_condition=None,
                                 revisit_by=None, amount_usd=None) -> dict:
    """Capture a TOP-DOWN "deploy new capital" allocation as ONE authoring act
    spread across N symbols (Macro Desk Track B).

    Generates a single `allocation_batch_id` (uuid) and appends one
    examined_conviction row per item, all sharing the same `reason`, with
    ``stance_action='add'``, ``source_artifact='allocation_plan'`` and
    ``trigger_provenance='pull'`` (a deliberate deploy is a *considered*
    conviction — pull-provenance keeps the price-trim noise gate off, so every
    row counts toward ACC). Each row persists the shared `allocation_batch_id`
    plus the symbol's `allocation_pct` of the plan.

    `items = [{"symbol": str, "pct": float}, ...]`. Returns
    ``{ok, batch_id, symbols, count}``. Never raises. The "because ->" `reason`
    is required (the wedge) — empty items or empty reason are rejected."""
    if not EXAMINED_CONVICTION_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        if not user_id:
            return {"ok": False, "error": "no_user"}
        reason = (reason or "").strip()
        if not reason:                                  # the "because ->" is required (the wedge)
            return {"ok": False, "error": "reason_required"}
        if not items or not isinstance(items, (list, tuple)):
            return {"ok": False, "error": "items_required"}

        # Normalize + validate items up front so a bad row doesn't leave a
        # half-written batch.
        cleaned: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            sym = (it.get("symbol") or "").upper().strip()
            if not sym:
                continue
            try:
                pct = float(it.get("pct")) if it.get("pct") is not None else None
            except (TypeError, ValueError):
                pct = None
            cleaned.append({"symbol": sym, "pct": pct})
        if not cleaned:
            return {"ok": False, "error": "no_valid_items"}

        batch_id = uuid.uuid4().hex
        written: list[str] = []
        for it in cleaned:
            res = record_examined_conviction(
                user_id, it["symbol"],
                stance_action="add",
                reason=reason,
                conviction=conviction,
                revisit_condition=revisit_condition,
                revisit_by=revisit_by,
                trigger_provenance="pull",          # deliberate deploy = considered, not noise
                source_artifact="allocation_plan",
                region=region,
                allocation_batch_id=batch_id,
                allocation_pct=it["pct"],
            )
            if res.get("ok") and res.get("symbol"):
                written.append(res["symbol"])
            else:
                log.warning(
                    "record_allocation_conviction: row failed for %s: %s",
                    it["symbol"], res.get("error"))

        if not written:
            return {"ok": False, "error": "no_rows_written", "batch_id": batch_id}
        return {"ok": True, "batch_id": batch_id, "symbols": written,
                "count": len(written)}
    except Exception as e:
        log.warning("record_allocation_conviction(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def get_allocation_conviction(user_id, batch_id):
    """Read the N rows of one allocation batch (newest position first). Returns
    a list of row dicts or None (no user / no batch / error). Never raises."""
    if not user_id or not batch_id:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, symbol, region, stance_action, conviction, reason,
                       revisit_condition, revisit_by, trigger_provenance,
                       source_artifact, allocation_batch_id, allocation_pct,
                       resolved_outcome, resolved_at, created_at
                FROM examined_conviction
                WHERE user_id = :u AND allocation_batch_id = :b
                ORDER BY allocation_pct DESC NULLS LAST, id ASC
            """), {"u": user_id, "b": batch_id}).fetchall()
        if not rows:
            return None
        return [{
            "id": r._mapping["id"],
            "symbol": r._mapping["symbol"],
            "region": r._mapping["region"],
            "stance_action": r._mapping["stance_action"],
            "conviction": r._mapping["conviction"],
            "reason": r._mapping["reason"],
            "revisit_condition": r._mapping["revisit_condition"],
            "revisit_by": r._mapping["revisit_by"],
            "trigger_provenance": r._mapping["trigger_provenance"],
            "source_artifact": r._mapping["source_artifact"],
            "allocation_batch_id": r._mapping["allocation_batch_id"],
            "allocation_pct": r._mapping["allocation_pct"],
            "resolved_outcome": r._mapping["resolved_outcome"],
            "resolved_at": r._mapping["resolved_at"],
            "created_at": r._mapping["created_at"],
        } for r in rows]
    except Exception as e:
        log.warning("get_allocation_conviction(%s,%s) failed: %s", user_id, batch_id, e)
        return None


def compute_acc(user_id: str, region: str = "us") -> dict:
    """Compute the user's ACC right now. Reads portfolio_positions x
    (examined_conviction gated + valuation_edits). Returns {ok, acc_weight_pct, ...}."""
    if not user_id:
        return {"ok": False, "error": "no_user"}
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=ACC_WINDOW_DAYS)).isoformat()
        eng = get_engine()
        with eng.connect() as conn:
            # portfolio_positions has NO region column -> match artifacts by user+symbol.
            rows = conn.execute(text(f"""
                SELECT pp.symbol AS symbol, COALESCE(pp.mkt_value, 0) AS mv,
                  CASE WHEN {_IS_EXAMINED_SQL} THEN 1 ELSE 0 END AS examined
                FROM portfolio_positions pp
                WHERE pp.user_id = :u
            """), {"u": user_id, "cut": cutoff}).fetchall()
            # brake aggregates (gated artifacts only — same price-trigger gate as the numerator)
            brakes = conn.execute(text("""
                SELECT trigger_provenance, grounded_signals FROM examined_conviction
                WHERE user_id = :u AND created_at >= :cut
                  AND (trigger_provenance <> 'price' OR stance_action IN ('hold','add'))
            """), {"u": user_id, "cut": cutoff}).fetchall()
        total = sum(float(r._mapping["mv"]) for r in rows) or 0.0
        examined_val = sum(float(r._mapping["mv"]) for r in rows if r._mapping["examined"])
        held = len(rows)
        examined_n = sum(1 for r in rows if r._mapping["examined"])
        counted = len(brakes)
        price_share = (sum(1 for b in brakes if b._mapping["trigger_provenance"] == "price") / counted) if counted else 0.0
        depths = sorted(int(b._mapping["grounded_signals"] or 0) for b in brakes)
        med_depth = depths[len(depths) // 2] if depths else 0
        return {"ok": True, "user_id": user_id,
                "total_portfolio_value": round(total, 2),
                "held_positions": held, "examined_positions": examined_n,
                "acc_weight_pct": round(100.0 * examined_val / total, 1) if total else 0.0,
                "acc_count_pct": round(100.0 * examined_n / held, 1) if held else 0.0,
                "price_triggered_share": round(price_share, 3),
                "median_grounding_depth": med_depth}
    except Exception as e:
        log.warning("compute_acc(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def open_questions(user_id: str, region: str = "us") -> dict:
    """The user's held positions that are NOT yet examined — the open questions,
    the inverse of the ACC numerator. Uses the SAME examined gate as compute_acc
    (shared `_IS_EXAMINED_SQL`) so the count is byte-consistent with ACC. Returns
    {ok, open, examined_count, held_count, total_value}; `open` is the un-examined
    holdings sorted by mkt_value DESC (open[0] = biggest open question). Never raises."""
    if not user_id:
        return {"ok": False, "error": "no_user"}
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=ACC_WINDOW_DAYS)).isoformat()
        eng = get_engine()
        with eng.connect() as conn:
            # portfolio_positions has NO region column -> match artifacts by user+symbol.
            rows = conn.execute(text(f"""
                SELECT pp.symbol AS symbol, COALESCE(pp.mkt_value, 0) AS mv,
                  CASE WHEN {_IS_EXAMINED_SQL} THEN 1 ELSE 0 END AS examined
                FROM portfolio_positions pp
                WHERE pp.user_id = :u
            """), {"u": user_id, "cut": cutoff}).fetchall()
        total = sum(float(r._mapping["mv"]) for r in rows) or 0.0
        held = len(rows)
        examined_n = sum(1 for r in rows if r._mapping["examined"])
        open_rows = sorted(
            (r for r in rows if not r._mapping["examined"]),
            key=lambda r: float(r._mapping["mv"]), reverse=True)
        open_list = [{
            "symbol": r._mapping["symbol"],
            "mkt_value": round(float(r._mapping["mv"]), 2),
            "weight_pct": round(100.0 * float(r._mapping["mv"]) / total, 1) if total else 0.0,
        } for r in open_rows]
        return {"ok": True, "user_id": user_id,
                "open": open_list,
                "examined_count": examined_n,
                "held_count": held,
                "total_value": round(total, 2)}
    except Exception as e:
        log.warning("open_questions(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def list_examined_convictions(user_id: str, symbol: str, region: str = "us",
                              limit: int = 20) -> dict:
    """The user's authored convictions for one symbol, newest first. Returns
    {ok, symbol, convictions}. Never raises."""
    if not user_id:
        return {"ok": False, "error": "no_user"}
    try:
        sym = (symbol or "").upper().strip()
        if not sym:
            return {"ok": False, "error": "no_symbol"}
        lim = max(1, min(int(limit or 20), 200))
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, stance, stance_action, conviction, reason,
                       revisit_condition, revisit_by, trigger_provenance,
                       user_driver_values_json, repriced_value, revisit_driver_id,
                       revisit_comparator, revisit_threshold,
                       source_artifact, resolved_outcome, resolved_at, created_at
                FROM examined_conviction
                WHERE user_id = :u AND symbol = :s
                ORDER BY created_at DESC, id DESC
                LIMIT :lim
            """), {"u": user_id, "s": sym, "lim": lim}).fetchall()
        convictions = [{
            "id": r._mapping["id"],
            "stance": r._mapping["stance"],
            "stance_action": r._mapping["stance_action"],
            "conviction": r._mapping["conviction"],
            "reason": r._mapping["reason"],
            "revisit_condition": r._mapping["revisit_condition"],
            "revisit_by": r._mapping["revisit_by"],
            "trigger_provenance": r._mapping["trigger_provenance"],
            "source_artifact": r._mapping["source_artifact"],
            "user_driver_values": _loads_json(r._mapping.get("user_driver_values_json")),
            "repriced_value": r._mapping.get("repriced_value"),
            "revisit_driver_id": r._mapping.get("revisit_driver_id"),
            "revisit_comparator": r._mapping.get("revisit_comparator"),
            "revisit_threshold": r._mapping.get("revisit_threshold"),
            "resolved_outcome": r._mapping["resolved_outcome"],
            "resolved_at": r._mapping["resolved_at"],
            "created_at": r._mapping["created_at"],
        } for r in rows]
        return {"ok": True, "symbol": sym, "convictions": convictions}
    except Exception as e:
        log.warning("list_examined_convictions(%s,%s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}
