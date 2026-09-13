"""The read critic: a model reads one consultation read, its deterministic
audit, the street check, the bridge and the case, and argues only about what
the audit's checks cannot see (2026-09-13, after the UBER assessment).

Runs sparingly: once per structure version, again after thirty days, under a
daily cap, and only when XE_READ_CRITIC_ENABLED is set. Findings use a closed
vocabulary so patterns across names can be counted, go to the review seat as
work, and are stored beside the audit for the version. They are about the
read, never about the stock: no verdict, no target, no instruction.

Codes: stale_print, street_gap, broken_shock, kernel_gap (the audit's four,
re-raised only with a reason the audit lacks), wrong_lever (the headline line
is not where the business is being decided), missing_mechanism (a live
mechanism the structure cannot express), evidence_thin, evidence_misread,
case_generic, label_wrong, other.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

ENABLED = os.getenv("XE_READ_CRITIC_ENABLED", "0").lower() in ("1", "true", "yes")
CRITIC_MODEL = os.getenv("DRIVER_CRITIC_MODEL", "claude-sonnet-5")
DAILY_CAP = int(os.getenv("DRIVER_CRITIC_DAILY_CAP", "10") or "10")
REVISIT_DAYS = int(os.getenv("DRIVER_CRITIC_REVISIT_DAYS", "30") or "30")
CODES = ("stale_print", "street_gap", "broken_shock", "kernel_gap", "wrong_lever", "missing_mechanism",
         "evidence_thin", "evidence_misread", "case_generic", "label_wrong", "other")

SYSTEM = """You review one read produced by a valuation model for a listed company. The read is the model's work, not yours: a
driver table (each line's last print, trend and the rate today's price needs from it), a sentence, a deterministic audit
that has already run, a comparison with the street, a bridge between the model's prior and its read, and a written case.

Your job is to find what is WRONG OR WEAK IN THE READ that the deterministic audit could not see. The audit already checks
staleness, the street gap, broken shocks, the kernel gap, drafts, collapses, thin prints and churn; do not repeat those
unless you have a reason the audit lacks. Look for: the headline line not being where the business is actually being
decided (wrong_lever); a live mechanism the structure cannot express (missing_mechanism); evidence that is thin or
misread against the case (evidence_thin, evidence_misread); a case that could be pasted onto any company (case_generic);
a driver label that misnames what the company reports (label_wrong).

Rules. Every finding names the line it concerns when there is one, says what is wrong in one or two sentences, and
proposes the fix in one sentence. Rank by how much it changes what a careful reader would take from the read. At most
six findings. Never a view on the stock, never a target, never an instruction to buy, sell, hold or trim. Use only the
codes given. If the read is sound, say so with zero findings."""

SCHEMA = {"findings": [{"code": "one of " + ", ".join(CODES), "severity": "high|medium|low", "driver_id": "driver id or null",
                        "text": "what is wrong, one or two sentences", "fix": "the fix, one sentence"}],
          "read_summary": "one sentence on the read's overall soundness, about the read not the company"}


def enabled() -> bool:
    return ENABLED


def packet(read: dict) -> dict[str, Any]:
    """What the critic is shown: the read compressed to what a reviewer reads."""
    drivers = {}
    for did, d in (read.get("drivers") or {}).items():
        rep, tr, pi, ev = d.get("reported") or {}, d.get("trend") or {}, d.get("price_implied") or {}, d.get("evidence_implied") or {}
        drivers[did] = {"label": d.get("label"), "unit": d.get("unit"), "kind": d.get("kind"), "segment": d.get("segment"),
                        "last_print": {"value": rep.get("value"), "period_end": rep.get("period_end"), "basis": rep.get("basis"), "n": rep.get("n_observations")},
                        "trend_year_one": (tr.get("path") or [None])[0], "trend_basis": tr.get("basis"), "unpriceable": tr.get("unpriceable"),
                        "price_needs": pi.get("value"), "price_needs_basis": pi.get("basis"),
                        "evidence": {"lean": ev.get("lean"), "for": ev.get("for"), "against": ev.get("against")}}
    sens = [{"driver_id": s.get("driver_id"), "shock_size": s.get("shock_size"), "basis": s.get("shock_basis"), "span_pct": s.get("span_pct")}
            for s in read.get("sensitivities") or []]
    x = read.get("expectations") or {}
    audit = read.get("audit") or {}
    case = read.get("case") or {}
    case_text = ""
    try:
        from .case import render_text
        case_text = render_text(case) if isinstance(case, dict) and case.get("ok") else (case.get("story") if isinstance(case, dict) else "") or ""
    except Exception:
        case_text = (case.get("story") if isinstance(case, dict) else "") or ""
    st = read.get("structure") or {}
    price = read.get("price") or {}
    return {"symbol": read.get("symbol"),
            "structure": {"version": st.get("version"), "status": st.get("status"), "archetype": st.get("archetype"), "collapsed": st.get("collapsed"),
                          "segments": [{"id": s.get("id"), "weight": s.get("weight"), "growth_expr": s.get("growth_expr")} for s in st.get("segments") or []]},
            "price": {"spot": price.get("spot"), "at_trend": price.get("at_trend"), "prior": price.get("model_baseline"),
                      "common_growth_delta": (price.get("needs_common_growth_delta") or {}).get("value"),
                      "street_total": (price.get("street_total") or {}).get("path")},
            "sentence": (x.get("sentence") or {}).get("text"), "sentence_sub": (x.get("sentence") or {}).get("sub"),
            "drivers": drivers, "sensitivities": sens,
            "audit": {"flags": audit.get("flags"), "checks": {k: audit.get("checks", {}).get(k) for k in ("newest_reported_period", "street", "kernel_gap", "bridge")}},
            "case": case_text[:2500]}


def critique(read: dict, *, model: str | None = None, call=None) -> dict[str, Any]:
    """One model call. Findings are filtered to the closed vocabulary and stripped of
    any instruction word; never raises."""
    mdl = model or CRITIC_MODEL
    if call is None:
        from ...integrations.openai_llm import _call_claude as call  # type: ignore
    try:
        out = call(SYSTEM, "READ:\n" + json.dumps(packet(read), default=str)[:60000], SCHEMA, mdl) or {}
    except Exception as e:
        return {"ok": False, "reason": str(e)[:160], "model": mdl}
    items = out.get("findings") if isinstance(out, dict) else None
    findings = []
    for it in (items or [])[:6]:
        if not isinstance(it, dict):
            continue
        code = str(it.get("code") or "").strip().lower()
        if code not in CODES:
            code = "other"
        sev = str(it.get("severity") or "medium").lower()
        if sev not in ("high", "medium", "low"):
            sev = "medium"
        txt = _scrub(str(it.get("text") or "").strip())
        fix = _scrub(str(it.get("fix") or "").strip())
        if not txt:
            continue
        findings.append({"code": code, "severity": sev, "driver_id": it.get("driver_id") or None, "text": txt[:600], "fix": fix[:300]})
    order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: order[f["severity"]])
    return {"ok": True, "model": mdl, "findings": findings, "read_summary": _scrub(str(out.get("read_summary") or ""))[:400] if isinstance(out, dict) else "",
            "critiqued_at": datetime.now(timezone.utc).isoformat()}


_BANNED = ("buy", "sell", "hold", "trim", "overweight", "underweight", "target price", "price target", "upside", "downside", "attractive", "cheap", "expensive")


def _scrub(s: str) -> str:
    """A finding is about the read. A sentence that carries an instruction or a verdict word is dropped whole."""
    import re as _re
    keep = []
    for sent in _re.split(r"(?<=[.!?])\s+", s.replace("\n", " ")):
        low = sent.lower()
        if any(f" {w}" in f" {low}" for w in _BANNED):
            continue
        keep.append(sent.strip())
    return " ".join(k for k in keep if k).strip()


def should_run(conn, symbol: str, region: str, version: int) -> tuple[bool, str]:
    """Once per version, again after REVISIT_DAYS, under the daily cap."""
    if not ENABLED:
        return False, "disabled"
    try:
        today = datetime.now(timezone.utc).date().isoformat()
        n_today = conn.execute(text("SELECT COUNT(*) FROM driver_read_audits WHERE critic_at IS NOT NULL AND critic_at >= :d"), {"d": today}).scalar() or 0
        if int(n_today) >= DAILY_CAP:
            return False, f"daily cap {DAILY_CAP} reached"
        row = conn.execute(text("""SELECT critic_at FROM driver_read_audits WHERE symbol = :s AND region = :r AND structure_version = :v AND critic_at IS NOT NULL
                                   ORDER BY critic_at DESC LIMIT 1"""), {"s": symbol.upper(), "r": region, "v": int(version)}).fetchone()
        if not row or not row[0]:
            return True, "no critique for this version"
        last = str(row[0])[:19]
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(last).replace(tzinfo=timezone.utc)
        except Exception:
            return True, "unparseable critic_at"
        return (age > timedelta(days=REVISIT_DAYS)), (f"{age.days} days since the last critique" if age > timedelta(days=REVISIT_DAYS) else f"critiqued {age.days} days ago")
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return False, f"check failed: {str(e)[:80]}"


def store(conn, symbol: str, region: str, version: int, result: dict) -> bool:
    """Onto the day's audit row for the version (created if the audit has not run today)."""
    try:
        day = (result.get("critiqued_at") or datetime.now(timezone.utc).isoformat())[:10]
        p = {"s": symbol.upper(), "r": region, "v": int(version), "d": day, "c": json.dumps(result, default=str), "at": result.get("critiqued_at")}
        with conn.begin_nested():
            n = conn.execute(text("""UPDATE driver_read_audits SET critic_json = :c, critic_at = :at
                                     WHERE symbol = :s AND region = :r AND structure_version = :v AND audit_day = :d"""), p).rowcount
            if not n:
                conn.execute(text("""INSERT INTO driver_read_audits (symbol, region, structure_version, audit_day, n_high, n_medium, flags_json, checks_json, audited_at, critic_json, critic_at)
                                     VALUES (:s, :r, :v, :d, 0, 0, '[]', '{}', :at, :c, :at)"""), p)
        conn.commit()
        return True
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("critic store %s: %s", symbol, e)
        return False


def latest(conn, symbol: str, region: str, version: int) -> dict | None:
    try:
        row = conn.execute(text("""SELECT critic_json FROM driver_read_audits WHERE symbol = :s AND region = :r AND structure_version = :v AND critic_json IS NOT NULL
                                   ORDER BY critic_at DESC LIMIT 1"""), {"s": symbol.upper(), "r": region, "v": int(version)}).fetchone()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    if not row or not row[0]:
        return None
    v = row[0]
    return json.loads(v) if isinstance(v, str) else v


def run(conn, read: dict, region: str = "us", *, model: str | None = None, call=None, force: bool = False) -> dict[str, Any]:
    """The policy, then the call, then the store. Never raises."""
    sym = str(read.get("symbol") or "").upper()
    version = int(((read.get("structure") or {}).get("version")) or 0)
    if not force:
        ok, why = should_run(conn, sym, region, version)
        if not ok:
            return {"ok": False, "skipped": True, "reason": why}
    res = critique(read, model=model, call=call)
    if res.get("ok"):
        store(conn, sym, region, version, res)
    return res
