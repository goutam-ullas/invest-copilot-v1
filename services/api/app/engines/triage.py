"""One triage surface, two sources.

Two engines were checking whether anything touches this person's money, at
different altitudes, neither aware of the other:

  transition/today.py   PORTFOLIO — policy-band drift, open decisions
  engines/occasions.py  HOLDING   — price moves, earnings

They are complementary in coverage and duplicative in purpose, which is the
worst of both. This merges them into one ranked, capped list of one card type,
without rewriting either: the altitude distinction is real and both are tested.

THE AUDIT PROPERTY, taken from the older engine. An all-clear must name what it
checked. A surface that says "nothing needs you" because it looked at nothing
has told a lie with a reassuring face, and the two are indistinguishable to the
reader. So `checked` travels with the answer, every source declares itself
skipped when it could not run, and `all_clear` is false whenever nothing was
actually examined. The occasions engine shipped without this; it is the reason
this module leads with it.

RANKING IS ACROSS ALTITUDES, not within them. A band breach on 30% of the book
outranks an earnings date on 2%, and the cap is three TOTAL — three per source
is six, which is a feed.

Engine pattern: returns {"ok": bool, ...}, never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

MAX_CARDS = int(os.getenv("TRIAGE_MAX_CARDS", "3"))

# A portfolio-altitude breach is about the shape of the whole book, so it is
# scored against the exposure it governs rather than a single position's.
_PORTFOLIO_MATERIALITY = 2.0


def _from_occasions(conn, user_id: str) -> tuple[list[dict], dict]:
    """Holding-altitude cards, plus this source's audit entry."""
    try:
        from .occasions import open_for_user
        # No cap here — the merge caps once, across both sources.
        items = open_for_user(conn, user_id, limit=50)
        cards = [{
            "id": f"occasion:{o['id']}",
            "occasion_id": o["id"],
            "altitude": "holding",
            "symbol": o["symbol"],
            "kind": o["kind"],
            "headline": o["headline"],
            "exposure_pct": o.get("exposure_pct"),
            "materiality": o.get("materiality"),
            "detail": o.get("detail"),
        } for o in items]
        return cards, {"name": "holdings", "ran": True,
                       "detail": f"{len(cards)} on your holdings"}
    except Exception as e:
        log.warning("triage: holdings source failed: %s", e)
        return [], {"name": "holdings", "ran": False, "reason": str(e)}


def _from_policy(user_id: str, region: str = "us") -> tuple[list[dict], list[dict]]:
    """Portfolio-altitude cards, plus that engine's own audit entries.

    Its `checked` list is carried through verbatim rather than summarised: it
    already declares which checks ran and which were skipped, and re-describing
    that would be a second, less accurate account of the same thing.
    """
    try:
        from .transition import today as today_engine
        res = today_engine.daily_check(user_id, region=region) or {}
        if not res.get("ok"):
            return [], [{"name": "policy", "ran": False,
                         "reason": res.get("error") or "unavailable"}]
        checked = res.get("checked") or []
        cards = []
        for br in (res.get("breaches") or []):
            sym = br.get("symbol") or br.get("name")
            cards.append({
                "id": f"policy:{br.get('name') or sym}",
                "altitude": "portfolio",
                "symbol": sym,
                "kind": "policy_drift",
                "headline": br.get("detail") or res.get("headline"),
                # The weight the breach governs IS the money at stake.
                "exposure_pct": br.get("current_weight") if isinstance(
                    br.get("current_weight"), (int, float)) else None,
                "materiality": _PORTFOLIO_MATERIALITY,
                "detail": br,
            })
        return cards, checked
    except Exception as e:
        log.warning("triage: policy source failed: %s", e)
        return [], [{"name": "policy", "ran": False, "reason": str(e)}]


def _bar_on(conn, symbol: str, region: str, driver_id: str, day: str) -> dict | None:
    """What the price needed on `day` (the latest read-ledger row at or before
    it; else the earliest after it, which is the first day a bar existed)."""
    from sqlalchemy import text as _t
    try:
        row = conn.execute(_t("""SELECT read_at, price_needs FROM driver_read_ledger
                                 WHERE symbol = :s AND region = :r AND driver_id = :d AND read_at <= :day
                                 ORDER BY read_at DESC LIMIT 1"""),
                           {"s": symbol, "r": region, "d": driver_id, "day": day}).fetchone()
        if not row:
            row = conn.execute(_t("""SELECT read_at, price_needs FROM driver_read_ledger
                                     WHERE symbol = :s AND region = :r AND driver_id = :d
                                     ORDER BY read_at ASC LIMIT 1"""),
                               {"s": symbol, "r": region, "d": driver_id}).fetchone()
        return {"read_at": str(row[0])[:10], "price_needs": float(row[1])} if row else None
    except Exception as e:
        log.warning("triage: bar lookup failed for %s/%s: %s", symbol, driver_id, e)
        return None


def driver_prints(conn, user_id: str, *, symbol: str | None = None, resolve: bool = True) -> tuple[list[dict], dict]:
    """Holding-altitude cards from the driver model (Phase 4): an open
    conviction whose revisit watches a driver ('driver:<id>') fires when an
    observation for that driver, printed after the capture, crosses the
    threshold. The card names the print and the condition; when `resolve` the
    conviction is closed as condition_fired, so it fires once."""
    from sqlalchemy import text as _t
    from datetime import datetime, timezone
    cards: list[dict] = []
    try:
        # A revisit is either a fixed threshold or relative to the bar: the
        # latter compares the print to what the price needed on the day of the
        # print (the read ledger), so it needs no threshold of its own.
        sql = ("SELECT id, symbol, region, revisit_metric, revisit_comparator, revisit_threshold, created_at, stance_action, "
               "COALESCE(revisit_relative_to_bar, 0) "
               "FROM examined_conviction WHERE user_id = :u AND resolved_outcome IS NULL "
               "AND revisit_metric LIKE 'driver:%' AND (revisit_threshold IS NOT NULL OR COALESCE(revisit_relative_to_bar, 0) IN (1, TRUE))")
        params: dict = {"u": user_id}
        if symbol:
            sql += " AND symbol = :s"; params["s"] = symbol.upper()
        rows = conn.execute(_t(sql), params).fetchall()
        checked = 0
        for cid, sym, region, metric, comp, thr, created, action, relative in rows:
            did = str(metric)[len("driver:"):]
            since = str(created)[:10] if created else "1900-01-01"
            obs = conn.execute(_t("""SELECT period_end, value, source, quote FROM driver_kpi_observations
                                     WHERE symbol = :s AND region = :r AND driver_id = :d AND period_end > :since
                                     ORDER BY period_end DESC LIMIT 1"""),
                               {"s": sym, "r": region or "us", "d": did, "since": since}).fetchone()
            checked += 1
            if not obs:
                continue
            pe, val, src, quote = str(obs[0])[:10], float(obs[1]), obs[2], obs[3]
            bar_day = None
            if relative in (1, True, "1", "true"):
                bar = _bar_on(conn, sym, region or "us", did, pe)
                if bar is None:
                    continue                      # no bar recorded for that day: nothing to measure against
                thr, bar_day = float(bar["price_needs"]), bar["read_at"]
                comp = comp or "<"
            else:
                thr = float(thr)
            fired = {"<": val < thr, "<=": val <= thr, ">": val > thr, ">=": val >= thr}.get(str(comp), False)
            if not fired:
                continue
            against = (f"the bar of {thr:+.1%} the price needed on {bar_day}" if bar_day
                       else f"your {comp} {thr:+.1%}")
            cards.append({
                "id": f"driver_print:{cid}", "conviction_id": cid, "altitude": "holding", "symbol": sym,
                "kind": "driver_print", "materiality": 1.5, "exposure_pct": None,
                "headline": f"{did.replace('_', ' ')} printed {val:+.1%} against {against} at {pe}",
                "detail": {"driver_id": did, "printed": val, "period_end": pe, "comparator": comp, "threshold": thr,
                           "relative_to_bar": bool(bar_day), "bar_day": bar_day,
                           "source": src, "quote": quote, "your_call": action},
            })
            if resolve:
                try:
                    with conn.begin_nested():
                        conn.execute(_t("UPDATE examined_conviction SET resolved_outcome = 'condition_fired', resolved_at = :now "
                                        "WHERE id = :id AND resolved_outcome IS NULL"),
                                     {"now": datetime.now(timezone.utc), "id": cid})
                    conn.commit()
                except Exception as e:
                    log.warning("triage: could not resolve conviction %s: %s", cid, e)
        return cards, {"name": "driver_prints", "ran": True, "detail": f"{checked} watched drivers, {len(cards)} fired"}
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("triage: driver-print source failed: %s", e)
        return [], {"name": "driver_prints", "ran": False, "reason": str(e)}


def _rank(cards: list[dict]) -> list[dict]:
    def key(c: dict) -> float:
        expo = c.get("exposure_pct")
        # A card whose size is unknown is not a card with no size. Ranking it
        # at zero would bury exactly the checks that could not measure
        # themselves, so it sits mid-table on materiality alone.
        expo = float(expo) if isinstance(expo, (int, float)) else 10.0
        return expo * float(c.get("materiality") or 1.0)
    return sorted(cards, key=key, reverse=True)


def watch_fires(conn, user_id: str, region: str = "us", *, days: int = 45) -> tuple[list[dict], dict]:
    """Holding-altitude cards from the driver watches (non-filing inputs):
    a condition on a held name that has fired on a print within `days`. The
    card names the condition, the print and its source; it shows while the
    print is recent, and again only on a newer print."""
    from sqlalchemy import text as _t
    from datetime import date, timedelta
    cards: list[dict] = []
    try:
        held = [r[0] for r in conn.execute(_t("SELECT DISTINCT symbol FROM portfolio_positions WHERE user_id = :u AND symbol IS NOT NULL"), {"u": user_id}).fetchall()]
        if not held:
            return [], {"name": "watch_fires", "ran": True, "detail": "no holdings"}
        from .drivers.watches import watches_for
        cutoff = (date.today() - timedelta(days=days)).isoformat()
        checked = 0
        for sym in held:
            for w in watches_for(conn, sym, region):
                for k in w.get("conditions") or []:
                    checked += 1
                    if not k.get("fired"):
                        continue
                    period = str((k.get("last_print") or {}).get("period") or "")
                    if period and period[:7] < cutoff[:7]:
                        continue
                    cards.append({
                        "id": f"watch_fire:{w.get('id')}:{k.get('id')}:{period}", "altitude": "holding", "symbol": sym,
                        "kind": "watch_fired", "materiality": 1.2, "exposure_pct": None,
                        "headline": f"{w['label']} on {sym}: {k.get('note')} fired",
                        "detail": {"watch": w["label"], "driver_id": w.get("driver_id"), "condition": k.get("id"), "note": k.get("note"),
                                   "what": k.get("detail"), "last_print": k.get("last_print"), "source_url": k.get("source_url"),
                                   "tier": k.get("tier"), "hits": k.get("hits")},
                    })
        return cards, {"name": "watch_fires", "ran": True, "detail": f"{checked} conditions on {len(held)} holdings, {len(cards)} fired"}
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("triage: watch source failed: %s", e)
        return [], {"name": "watch_fires", "ran": False, "reason": str(e)}


def surface(conn, user_id: str, region: str = "us") -> dict:
    """The whole of Today, from both altitudes. Never raises."""
    try:
        holding_cards, holding_check = _from_occasions(conn, user_id)
        policy_cards, policy_checks = _from_policy(user_id, region=region)
        print_cards, print_check = driver_prints(conn, user_id)
        watch_cards, watch_check = watch_fires(conn, user_id, region)
        try:
            from .drivers.book import bar_moved
            moved_cards, moved_check = bar_moved(conn, user_id, region)
        except Exception as e:
            moved_cards, moved_check = [], {"name": "bar_moved", "ran": False, "reason": str(e)}

        checked = [holding_check, print_check, watch_check, moved_check] + list(policy_checks)
        ran_any = any(bool(c.get("ran")) for c in checked)
        cards = _rank(holding_cards + print_cards + watch_cards + moved_cards + policy_cards)[:MAX_CARDS]

        return {
            "ok": True,
            "cards": cards,
            "cap": MAX_CARDS,
            # An all-clear requires that something was actually examined.
            # Without this the quietest possible answer and the most broken one
            # are the same string.
            "all_clear": bool(ran_any and not cards),
            "nothing_examined": not ran_any,
            "checked": checked,
            "held_over": max(0, len(holding_cards) + len(print_cards) + len(watch_cards) + len(moved_cards) + len(policy_cards) - MAX_CARDS),
        }
    except Exception as e:
        log.warning("triage.surface(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e), "cards": [], "checked": [],
                "all_clear": False, "nothing_examined": True}


# ---------------------------------------------------------------------------
# The downward seam
# ---------------------------------------------------------------------------

def contributors(conn, user_id: str, card_id: str, region: str = "us",
                 limit: int = 8) -> dict:
    """The holdings that CAUSE a portfolio-altitude card, largest first.

    "78% of your money is one sector" is true and unactionable on its own. The
    seven names behind it are what a person can actually decide about, so a
    portfolio card has to be able to open into them.

    Contribution is share of the breached exposure, not share of the portfolio:
    within a sector breach the question is which names are carrying the sector,
    and portfolio weight would rank a large holding outside the sector above a
    small one inside it.

    Never raises.
    """
    try:
        if not card_id.startswith("policy:"):
            return {"ok": False, "reason": "not_a_portfolio_card"}

        rows = conn.execute(text("""
            SELECT symbol, mkt_value FROM portfolio_positions
            WHERE user_id = :u AND mkt_value IS NOT NULL
        """), {"u": user_id}).fetchall()
        if not rows:
            return {"ok": False, "reason": "no_positions"}

        # Batch enrichment: one call for the whole book rather than one per
        # holding. `get_enriched_symbols` issues at most three queries for any
        # number of symbols, and a per-symbol loop would turn a page load into
        # dozens.
        from .symbol_enrichment import get_enriched_symbols
        key = card_id.split(":", 1)[1].strip().lower()
        held = [str(sym) for sym, _ in rows if sym]
        meta_by_symbol = get_enriched_symbols(held, region=region) or {}

        members: list[tuple[str, float]] = []
        for sym, val in rows:
            v = float(val or 0.0)
            if v <= 0:
                continue
            meta = meta_by_symbol.get(str(sym).upper()) or {}
            sector = str(meta.get("sector") or "").lower()
            asset = str(meta.get("asset_class") or "").lower()
            # A card keyed on something we cannot attribute returns every
            # holding rather than a confident subset — a wrong shortlist is
            # worse than a long one, because it looks authoritative.
            if key in ("drift", "policy_drift", "") or key in sector or key in asset:
                members.append((sym, v))

        if not members:
            members = [(s, float(v or 0.0)) for s, v in rows if float(v or 0.0) > 0]

        breached_total = sum(v for _, v in members) or 0.0
        members.sort(key=lambda t: t[1], reverse=True)
        return {
            "ok": True,
            "card_id": card_id,
            "basis": ("share of the exposure that breached, not of the whole "
                      "portfolio — the question is which names carry it"),
            "contributors": [{
                "symbol": s,
                "value": round(v, 2),
                "share_of_breach": round(v / breached_total, 4) if breached_total else None,
            } for s, v in members[:limit]],
            "count": len(members),
        }
    except Exception as e:
        log.warning("triage.contributors(%s/%s) failed: %s", user_id, card_id, e)
        return {"ok": False, "error": str(e)}
