"""Vendor claims (non-filing inputs, tier 4, 2026-09-08).

A statement from research vendors or the sell side, recorded by a person
with its source URL and date. It joins the claim set as source "vendor",
tier C, labelled with the vendor's name, weighted lowest in the evidence
lean. An estimate is labelled as one; it may never be quoted as a print,
never becomes a series or a condition, and never reaches the arithmetic.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

KINDS = ("opportunity", "risk", "event")


def record(conn, symbol: str, *, vendor: str, kind: str, title: str, body: str | None, source_url: str, dated: str | None,
           recorded_by: str | None, region: str = "us") -> dict[str, Any]:
    if not (source_url or "").strip().startswith(("http://", "https://")):
        return {"ok": False, "reason": "a vendor claim needs a source URL"}
    if kind not in KINDS:
        return {"ok": False, "reason": f"kind must be one of {KINDS}"}
    if len((title or "").strip()) < 4 or len((vendor or "").strip()) < 2:
        return {"ok": False, "reason": "vendor and title are required"}
    try:
        with conn.begin_nested():
            conn.execute(text("""INSERT INTO driver_vendor_claims (symbol, region, vendor, kind, title, body, source_url, dated, recorded_by)
                                 VALUES (:s, :r, :v, :k, :t, :b, :u, :d, :by)"""),
                         {"s": symbol.upper(), "r": region, "v": vendor.strip()[:80], "k": kind, "t": title.strip()[:160], "b": (body or "").strip()[:600] or None,
                          "u": source_url.strip()[:400], "d": (dated or date.today().isoformat())[:10], "by": recorded_by})
        conn.commit()
        return {"ok": True}
    except Exception as e:
        conn.rollback()
        log.warning("vendor claim %s: %s", symbol, e)
        return {"ok": False, "reason": str(e)[:120]}


def claims_of(conn, symbol: str, region: str = "us", *, limit: int = 40) -> list[dict]:
    try:
        rows = conn.execute(text("""SELECT id, vendor, kind, title, body, source_url, dated FROM driver_vendor_claims
                                    WHERE symbol = :s AND region = :r ORDER BY dated DESC, id DESC LIMIT :n"""),
                            {"s": symbol.upper(), "r": region, "n": limit}).fetchall()
    except Exception:
        conn.rollback()
        return []
    return [{"id": r[0], "vendor": r[1], "kind": r[2], "title": r[3], "body": r[4], "source_url": r[5], "dated": r[6]} for r in rows]
