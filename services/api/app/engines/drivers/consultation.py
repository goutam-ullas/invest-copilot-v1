"""The consultation read (driver-model plan, Phase 3): one object the symbol
page renders. Structure, the driver table with six sources, sensitivities,
the variant perception, coverage, and the identity that admitted the model.
Deterministic; the only model call it can trigger is on-demand authoring
when DRIVER_AUTHOR_ON_DEMAND is on and the name has no structure.
"""
from __future__ import annotations

import copy
import logging
from typing import Any

from . import inversion as I
from . import model as M
from . import sensitivity as S
from . import values as V
from . import margin_basis as MB
from . import taxonomy as TAX
from . import validity as DV
from .observations import coverage
from .structure_author import ensure_structure

log = logging.getLogger(__name__)


def _case(symbol: str, region: str, conn) -> dict | None:
    """Case v1 (story, mechanisms, where we differ); v2 replaces it in the
    read below when XE_CASE_V2 is on and a v2 case exists."""
    try:
        from ..expectations.case_layer import case_for_symbol
        c = case_for_symbol(symbol, region, conn=conn)
        if not c or not c.get("ok", True) or c.get("abstained"):
            return None
        return {k: c.get(k) for k in ("story", "bear_mechanism", "base_mechanism", "bull_mechanism",
                                       "street_where_we_differ", "street_driving_assumption", "drivers")}
    except Exception as e:
        log.debug("consult: no case for %s: %s", symbol, e)
        return None


def _case_v2(read: dict, region: str, conn) -> dict | None:
    """Seam C v2 (Phase 6): the case on driver deltas, from the cache only.
    Off unless XE_CASE_V2; a read never spends."""
    try:
        from .case import CASE_V2, case_for_consultation
        c = case_for_consultation(read, conn=conn, region=region, allow_generate=False)
        if c.get("ok") and (CASE_V2 or not c.get("stale")):
            return c
        if not CASE_V2:
            return None
        return c if c.get("ok") else None
    except Exception as e:
        log.debug("consult(%s): case v2 unavailable: %s", read.get("symbol"), e)
        return None


def _events(symbol: str, region: str, conn, version: int | None = None, structure: dict | None = None, limit: int = 5) -> list[dict]:
    """The material filings the read has seen, newest first: headline, date,
    items, link, and each claim with the driver Seam B tagged it to (or none),
    so the page can show what a filing said and where it lands."""
    try:
        from .filing_events import filing_events
        from ..expectations.claim_typer import _type_filing_events
        from .tagging import cached_tags
        evs = filing_events(conn, symbol, region, limit=limit)
        if not evs:
            return []
        tags = cached_tags(conn, symbol, region, version) if version else {}
        labels = {d["id"]: d.get("label") or d["id"] for d in M.all_drivers(structure)} if structure else {}
        typed = {}
        for k in _type_filing_events(symbol, region, conn):
            cj = k.get("claim_json") or {}
            typed[(cj.get("accession"), (k.get("claim_text") or "").split(": ", 1)[-1].split(". ", 1)[0])] = k["claim_id"]
        out = []
        for e in evs:
            if not e.get("claims"):
                continue                      # nothing the copyist could stand behind: not shown
            claims = []
            for c in e.get("claims") or []:
                cid = typed.get((e.get("accession"), c.get("title")))
                t = tags.get(cid) or {}
                did = t.get("driver_id")
                claims.append({"title": c.get("title"), "kind": c.get("kind"), "driver_id": did,
                               "driver_label": labels.get(did) if did else None, "polarity": t.get("polarity") if did else None})
            out.append({"filed": e.get("filed"), "items": e.get("items"), "url": e.get("url"), "headline": e.get("headline"),
                        "accession": e.get("accession"), "n_claims": len(claims), "claims": claims})
        return out
    except Exception as ex:
        log.debug("consult(%s): events unavailable: %s", symbol, ex)
        return []


def _watches(symbol: str, region: str, conn, structure: dict | None = None) -> list[dict]:
    """The named watches on this name's drivers, each condition answered
    with its last print (non-filing inputs, tiers 1 to 3). A name with none
    gets the template from its own pairs and sector."""
    try:
        from .watches import ensure_template, watches_for
        try:
            from ..symbol_enrichment import get_enriched_symbols
            enr = (get_enriched_symbols([symbol]) or {}).get(symbol) or {}
        except Exception:
            enr = {}
        ensure_template(conn, symbol, region, structure=structure, sector=enr.get("sector"), industry=enr.get("industry"))
        return watches_for(conn, symbol, region)
    except Exception as e:
        log.debug("consult(%s): watches unavailable: %s", symbol, e)
        return []


def _filing_occasion(symbol: str, region: str, conn) -> dict | None:
    try:
        from .filing_events import recent_occasion
        return recent_occasion(conn, symbol, region)
    except Exception as e:
        log.debug("consult(%s): filing occasion unavailable: %s", symbol, e)
        return None


def _user_context(symbol: str, region: str, conn, user_id: str | None) -> dict[str, Any]:
    if not user_id:
        return {"occasion": _filing_occasion(symbol, region, conn), "capture": None, "record": []}
    occasion = None
    try:
        from ..occasions import open_for_user
        mine = [o for o in (open_for_user(conn, user_id, limit=50) or []) if str(o.get("symbol", "")).upper() == symbol]
        if mine:
            o = mine[0]
            occasion = {"kind": o.get("kind"), "headline": o.get("headline"), "detail": o.get("detail"), "id": o.get("id")}
    except Exception as e:
        log.debug("consult: occasions unavailable: %s", e)
    try:
        from ..triage import driver_prints
        fired, _ = driver_prints(conn, user_id, symbol=symbol, resolve=False)
        if fired and not occasion:
            f = fired[0]
            occasion = {"kind": "driver_print", "headline": f["headline"], "detail": f["detail"], "id": f["id"]}
    except Exception as e:
        log.debug("consult: driver prints unavailable: %s", e)
    if not occasion:
        # A material filing this fortnight is the occasion when nothing of
        # the person's own is pending (NVIDIA's Hugging Face 8-K).
        occasion = _filing_occasion(symbol, region, conn)
    capture = None
    try:
        from ..examined_conviction import list_examined_convictions
        r = list_examined_convictions(user_id, symbol, region=region, limit=1)
        rows = (r or {}).get("convictions") or []
        capture = rows[0] if rows else None
    except Exception as e:
        log.debug("consult: capture unavailable: %s", e)
    record: list = []
    try:
        from ..decision_record import driver_scores
        record = driver_scores(conn, user_id, symbol, region)
    except Exception as e:
        log.debug("consult: record unavailable: %s", e)
    return {"occasion": occasion, "capture": capture, "record": record, "position": _position(conn, user_id, symbol, region)}


def _position(conn, user_id: str, symbol: str, region: str = "us") -> dict | None:
    """The user's position in this name, from the read itself: the page must
    not depend on how it was opened for the one fact that changes its
    wording (hold vs watch) and its consequence block."""
    try:
        from ..portfolio_holdings import current_position_for_symbol
        return current_position_for_symbol(conn, user_id, symbol, region=region)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _margin_bridge(ctx: dict, structure: dict, table: dict) -> dict[str, Any] | None:
    """What the read's margin line is and what the kernel priced from it
    (register 76): the basis, the reconciliation ratios, the stated and the
    kernel margin in year one and year five at trend."""
    br = ctx.get("margin_bridge")
    if not br:
        return None
    try:
        from . import margin_basis as MB
        from . import model as M
        paths = M.project_paths(structure, table.get("trend_paths") or {}, horizon=V.HORIZON)
        stated = paths.get("margin_path") or []
        kern = MB.bridge_path(stated, br["basis"], br["ratios"])
        pick = lambda p, i: (round(float(p[i]), 4) if len(p) > i and p[i] is not None else None)
        return {"basis": br["basis"], "label": MB.LABELS.get(br["basis"]), "ratios": br["ratios"], "text": MB.describe(br["basis"], br["ratios"]),
                "stated_y1": pick(stated, 0), "stated_y5": pick(stated, 4), "kernel_y1": pick(kern, 0), "kernel_y5": pick(kern, 4)}
    except Exception as e:
        log.debug("margin bridge: %s", e)
        return {"basis": br.get("basis"), "ratios": br.get("ratios")}


def _evidence(symbol: str, region: str, conn, structure: dict, version: int, table: dict) -> dict[str, Any]:
    """Seam B on the read path: the tagged claims behind each driver (rules and
    the cache only; the model runs from the tag route or script). Fills the
    table's evidence_implied column -- a lean word, never a magnitude."""
    try:
        from .tagging import evidence_for_table
        ev = evidence_for_table(symbol, conn, structure, version, region)
    except Exception as e:
        log.debug("consult(%s): evidence unavailable: %s", symbol, e)
        ev = {}
    # A carrier row (a segment carried by its own revenue growth because its
    # decomposition is unobserved) inherits the evidence tagged to that
    # segment's drivers -- the claims did not stop existing because the
    # decomposition could not be priced.
    try:
        from .tagging import aggregate_evidence, driver_signs
        seg_drivers = {s.get("id"): [d["id"] for d in s.get("drivers") or []] for s in structure.get("segments") or []}
        for seg_id, c in (table.get("carried") or {}).items():
            car = c.get("carrier")
            if car and car in (table.get("drivers") or {}) and ev:
                parts = [ev[d] for d in seg_drivers.get(seg_id, []) if d in ev]
                ev[car] = aggregate_evidence(parts, f"the claims on this segment's {len(parts)} drivers",
                                             driver_signs(structure, seg_id))
    except Exception as e:
        log.debug("consult(%s): carrier evidence: %s", symbol, e)
    # A structural remainder carrier (<seg>_growth beside stated lines, the
    # part of the segment the lines do not cover) has no claims of its own:
    # a claim about the segment lands on a line. It shows the segment's
    # evidence, each claim once, and says so.
    try:
        from .tagging import aggregate_evidence, driver_signs
        for seg in structure.get("segments") or []:
            ids = [d["id"] for d in seg.get("drivers") or []]
            car = f"{seg.get('id')}_growth"
            if len(ids) > 1 and car in ids and car in (table.get("drivers") or {}) and ev:
                parts = [ev[d] for d in ids if d != car and d in ev]
                agg = aggregate_evidence(parts, f"segment-level: the claims on this segment's {len(parts)} lines", driver_signs(structure, seg["id"]))
                agg["segment_level"] = True
                ev[car] = agg
    except Exception as e:
        log.debug("consult(%s): remainder evidence: %s", symbol, e)
    for did, row in (table.get("drivers") or {}).items():
        e = ev.get(did)
        if e:
            row["evidence_implied"] = {"lean": e.get("lean"), "basis": e.get("basis"), "for": e.get("for"),
                                       "against": e.get("against"), "n": len(e.get("claims") or []),
                                       **({"pending": e["pending"]} if e.get("pending") else {})}
    return ev


EXTREME_RATIO = 3.0


def _extreme(at_trend, spot) -> dict | None:
    """A trend read more than 3x either side of the price is outside the range
    the model can defend and is said so, rather than printed as a number a
    reader might take literally."""
    try:
        if not at_trend or not spot:
            return None
        r = float(at_trend) / float(spot)
        if r > EXTREME_RATIO or r < 1.0 / EXTREME_RATIO:
            return {"ratio": round(r, 2), "note": f"the trend read is {r:.1f}x today's price, outside the range the model can defend; "
                                                   "read the common delta and the per-driver needs, not the level"}
    except (TypeError, ValueError):
        return None
    return None


def _fragile(table_drivers: dict, sens: list[dict], variant: dict, limit: int = 3) -> list[dict]:
    """Where it breaks: the priced drivers where the price-implied value sits
    farthest from trend, weighted by how much the price responds to them.

    The largest valuation-sensitivity driver is included even when it lacks a
    solved variant delta. Otherwise the product can hide the very driver that
    moves valuation most.
    """
    span = {s["driver_id"]: (s.get("span_pct") or 0.0) for s in sens}
    out = []
    for did, v in variant.items():
        row = table_drivers.get(did) or {}
        if row and not DV.price_needs_allowed(str(did), row):
            continue
        admission = row.get("analysis_admission") or {}
        if admission.get("status") and admission.get("status") != "admitted":
            continue
        out.append({"driver_id": did, "label": row.get("label") or did, "trend": v["trend"], "price_implied": v["price_implied"],
                    "delta": v["delta"], "span_pct": span.get(did, 0.0), "score": abs(v["delta"]) * (span.get(did, 0.0) or 0.0),
                    "reported": (row.get("reported") or {}).get("value"), "n_observations": (row.get("reported") or {}).get("n_observations")})
    out.sort(key=lambda x: -x["score"])
    selected = out[:limit]
    if span:
        top_id, top_span = max(span.items(), key=lambda kv: kv[1])
        if top_id and top_span and top_id not in {x.get("driver_id") for x in selected}:
            row = table_drivers.get(top_id) or {}
            if row and not DV.price_needs_allowed(str(top_id), row):
                return selected
            admission = row.get("analysis_admission") or {}
            if admission.get("status") and admission.get("status") != "admitted":
                return selected
            trend_path = (row.get("trend") or {}).get("path") or []
            trend = trend_path[0] if trend_path else None
            price_implied = (row.get("price_implied") or {}).get("value")
            delta = (price_implied - trend) if price_implied is not None and trend is not None else None
            top_item = {
                "driver_id": top_id,
                "label": row.get("label") or top_id,
                "trend": trend,
                "price_implied": price_implied,
                "delta": delta,
                "span_pct": top_span,
                "score": abs(delta) * top_span if delta is not None else top_span,
                "reported": (row.get("reported") or {}).get("value"),
                "n_observations": (row.get("reported") or {}).get("n_observations"),
                "basis": "largest valuation sensitivity",
            }
            selected = [top_item] + [x for x in selected if x.get("driver_id") != top_id]
            selected = selected[:limit]
    return selected


def _public_audit(audit: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strip operator-only diagnosis before the read leaves the API."""
    if not isinstance(audit, dict):
        return audit
    clean = copy.deepcopy(audit)
    clean.pop("repair", None)
    clean.pop("operator_message", None)
    gate = clean.get("gate")
    if isinstance(gate, dict):
        for key in ("blockers", "warnings"):
            items = gate.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        item.pop("root_cause", None)
                        item.pop("repair", None)
    return clean


def _record_operator_message(conn, symbol: str, region: str, version: int, audit: dict[str, Any]) -> None:
    try:
        from . import operator_messages as OM
        msg = OM.record(conn, symbol, region, version, audit)
        if msg:
            audit["operator_message"] = msg
    except Exception as e:
        log.warning("consult(%s): integrity operator message failed: %s", symbol, e)


_ACTIONABLE_GATE_WARNING_CODES = {
    "material_definition_missing",
    "stale_material_driver",
    "kernel_gap_unexplained",
    "street_gap_unexplained",
    "forecast_calibration_bias",
    "kernel_inputs_reconciliation_required",
    "invalid_displayed_observation",
    "provider_contradiction",
    "read_rationale_stale_or_contradictory",
    "usefulness_case_misses_top_driver",
    "usefulness_missing_evidence",
    "usefulness_missing_case",
    "usefulness_missing_price_needs_summary",
    "usefulness_missing_scenario",
    "usefulness_missing_sensitivity_map",
    "usefulness_missing_watch",
    "usefulness_stale_case",
    "usefulness_top_driver_hidden",
    "usefulness_top_driver_unsupported",
    "usefulness_unbalanced_case",
}


def _needs_integrity_repair(audit: dict[str, Any] | None) -> bool:
    if any(
        isinstance(f, dict) and f.get("code") == "provider_conflict"
        for f in ((audit or {}).get("flags") or [])
    ):
        return True
    gate = (audit or {}).get("gate") or {}
    if gate.get("status") == "blocked":
        return True
    if gate.get("status") != "degraded":
        return False
    return any(
        isinstance(w, dict) and w.get("code") in _ACTIONABLE_GATE_WARNING_CODES
        for w in (gate.get("warnings") or [])
    )


def consult(symbol: str, region: str = "us", *, conn=None, persist: bool = True, user_id: str | None = None,
            _repair_attempted: bool = False, _sanitize_audit: bool = True) -> dict[str, Any]:
    sym = symbol.upper()
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        row = ensure_structure(sym, region, conn=conn)
        if not row:
            return {"ok": False, "symbol": sym, "reason": "no structure"}
        structure = row["structure"]
        try:
            TAX.admit_structure(sym, region, conn, structure, repair=False)
        except Exception as e:
            log.warning("consult(%s): taxonomy admission failed: %s", sym, e)
            structure["taxonomy_admission"] = {
                "status": "blocked",
                "blockers": [{
                    "status": "rejected",
                    "root_cause": "taxonomy_admission_failed",
                    "repair": "rerun taxonomy admission after refreshing stated KPIs and the issuer segment layer",
                    "error": str(e)[:160],
                }],
                "repairs": [],
            }
        ctx = V.pricing_context(sym, conn, region)
        ctx = V.enrich_pricing_context(sym, conn, structure, ctx, region)
        if not ctx:
            return {"ok": False, "symbol": sym, "reason": "no DCF inputs for this name",
                    "structure": {"archetype": structure.get("archetype"), "status": row["status"], "version": row["version"]}}
        table = V.build_table(sym, conn, structure, ctx, region)
        variant = I.solve_all(ctx, structure, table)          # adds the carrier rows to the table
        try:
            levers = I.solve_levers(ctx, structure, table.get("trend_paths") or {}, ctx.get("spot"))   # register 78
        except Exception as e:
            log.warning("solve_levers %s: %s", sym, e)
            levers = None
        try:
            from .relative import relative as _relative
            rel = _relative(conn, sym, region, spot=ctx.get("spot"))                                   # register 78, phase 3
        except Exception as e:
            log.warning("relative %s: %s", sym, e)
            rel = None
        evidence = _evidence(sym, region, conn, structure, row["version"], table)
        obs = V.observations(sym, conn, region)
        sens = S.measure(ctx, structure, table, obs)
        if persist:
            try:
                V.persist_values(conn, sym, row["version"], table, region)
                S.persist(conn, sym, row["version"], sens, region)
            except Exception as e:
                log.warning("consult(%s): persist failed: %s", sym, e)
                conn.rollback()
        user_ctx = _user_context(sym, region, conn, user_id)
        read = {"ok": True, "symbol": sym, "structure": {"version": row["version"]}, "drivers": table["drivers"],
                "sensitivities": sens, "evidence": evidence, "variant_perception": variant,
                "fragile": [], "price": {"spot": ctx.get("spot"), "at_trend": table.get("trend_price"),
                                                                                "needs_common_growth_delta": table.get("common_growth_delta"),
                                                                                "street_total": table.get("street_total"),
                                                                                "levers": levers, "relative": rel}}
        DV.annotate_read(read)
        # What the Price Needs (release 1): the sentence, the ruler, the path
        # and the yardsticks against the bar -- deterministic views of this
        # same read, attached so every surface (app, public page, connector)
        # says the same thing.
        from . import expectations as X
        read_for_x = {**read, "watches": _watches(sym, region, conn, structure)}
        admissions = X.driver_admissions(read_for_x)
        for did, meta in admissions.items():
            if did in table.get("drivers", {}):
                table["drivers"][did]["analysis_admission"] = meta
        read["fragile"] = _fragile(table["drivers"], sens, variant)
        read_for_x = {**read, "drivers": table["drivers"], "watches": _watches(sym, region, conn, structure)}
        expectations = X.build(read_for_x, ctx)
        case = _case_v2(read_for_x, region, conn) or _case(sym, region, conn)
        if persist:
            # The read ledger: today's claim per priced driver, appended once a
            # day and never edited; the next print scores the business bar, and
            # the public ledger can add the market window once prices exist. It
            # runs only after issuer-driver validity and admission metadata are attached.
            try:
                from . import read_ledger as RL
                RL.record_reads(conn, sym, row["version"], table, ctx.get("spot"), region)
            except Exception as e:
                log.warning("consult(%s): read ledger failed: %s", sym, e)
                conn.rollback()
        out = {"ok": True, "symbol": sym,
                "case": case,
                "expectations": expectations,
                "fragile": read["fragile"],
                **user_ctx,
                "structure": {"archetype": structure.get("archetype"), "status": row["status"], "version": row["version"],
                              "authored_by": row.get("authored_by"), "reviewed_by": row.get("reviewed_by"),
                              "segments": structure.get("segments"), "margin_expr": structure.get("margin_expr"),
                              "margin_basis": MB.basis_of(structure),
                              "collapsed": structure.get("collapsed") or [], "rationale": structure.get("rationale"),
                              "taxonomy_admission": structure.get("taxonomy_admission"),
                              "identity": row.get("identity")},
                "price": {"spot": ctx.get("spot"), "model_baseline": ctx.get("baseline_price"),
                          "at_trend": table.get("trend_price"), "wacc": ctx.get("wacc"), "terminal": ctx.get("terminal"),
                          "needs_common_growth_delta": table.get("common_growth_delta"),
                          "street_total": table.get("street_total"),
                          "margin_bridge": _margin_bridge(ctx, structure, table),
                          "levers": levers,
                          "relative": rel,
                          "extreme": _extreme(table.get("trend_price"), ctx.get("spot")),
                          "stamp": ctx.get("stamp")},
                "carried": table.get("carried") or {},
                "events": _events(sym, region, conn, row["version"], structure),
                "watches": _watches(sym, region, conn, structure),
                "drivers": table["drivers"],
                "evidence": evidence,
                "sensitivities": sens,
                "variant_perception": variant,
                "coverage": coverage(sym, conn, region)}
        # The read audit (2026-09-13): deterministic checks over this read,
        # the read's known weaknesses, stored per version and shown on the
        # model card. Never a model call; never blocks the read.
        try:
            from . import audit as A
            out["audit"] = A.audit(out, conn, region, observations=obs)
            if persist and not _repair_attempted and _needs_integrity_repair(out.get("audit")):
                try:
                    from . import repair as R
                    repair = R.repair_read(sym, region, out, conn)
                    if repair.get("changed"):
                        repaired = consult(sym, region, conn=conn, persist=persist, user_id=user_id,
                                           _repair_attempted=True, _sanitize_audit=False)
                        if isinstance(repaired, dict):
                            repaired.setdefault("audit", {})
                            repaired["audit"]["repair"] = repair
                            version = int(((repaired.get("structure") or {}).get("version")) or repair.get("version") or row["version"])
                            _record_operator_message(conn, sym, region, version, repaired["audit"])
                            A.persist(conn, sym, region, version, repaired["audit"])
                            if _sanitize_audit:
                                repaired["audit"] = _public_audit(repaired.get("audit"))
                        return repaired
                    out["audit"]["repair"] = repair
                except Exception as e:
                    log.warning("consult(%s): integrity repair failed: %s", sym, e)
                    out["audit"]["repair"] = {"ok": False, "changed": False, "error": str(e)[:200]}
            if persist:
                if not _repair_attempted:
                    _record_operator_message(conn, sym, region, row["version"], out["audit"])
                A.persist(conn, sym, region, row["version"], out["audit"])
            # The critic (a model, sparingly: once per version, again after thirty
            # days, under a daily cap, only when enabled). Its stored findings ride
            # on the read for the seat; it never runs on a read that is not persisted.
            from . import critic as CR
            if persist and CR.enabled():
                try:
                    CR.run(conn, out, region)
                except Exception as e:
                    log.warning("consult(%s): critic failed: %s", sym, e)
            out["audit"]["critic"] = CR.latest(conn, sym, region, row["version"])
            if persist:
                try:
                    from . import forecast_ledger as FL
                    FL.record_read_forecasts(conn, out, region)
                    FL.score_symbol_forecasts(conn, sym, region)
                except Exception as e:
                    log.warning("consult(%s): forecast ledger failed: %s", sym, e)
                    conn.rollback()
            if _sanitize_audit:
                out["audit"] = _public_audit(out.get("audit"))
        except Exception as e:
            log.warning("consult(%s): audit failed: %s", sym, e)
            out["audit"] = {"flags": [], "n_high": 0, "n_medium": 0, "checks": {"error": str(e)[:120]}}
        if persist:
            try:
                from .public_read import store_public_read
                store_public_read(out, region, conn=conn)
            except Exception as e:
                log.debug("consult(%s): public read cache skipped: %s", sym, e)
        return out
    except Exception as e:
        log.exception("consult(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass
