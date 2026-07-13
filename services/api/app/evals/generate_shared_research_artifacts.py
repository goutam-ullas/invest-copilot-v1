# app/evals/generate_shared_research_artifacts.py
"""Generate real shared-substrate macro and industry brief artifacts.

The deterministic seed gives V3 a stable schema and value-chain map. This CLI
adds the next layer: price-blind, vintage-pinned brief content that is produced
on its own cadence and cached in research_artifacts for PIT replay.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import llm_rank_overlay
from ..engines.expectations import research_artifacts
from ..engines.expectations import value_chain_taxonomy as taxonomy
from ..integrations.openai_llm import complete_json
from .substrate_overlay_validation import DEFAULT_ANCHORS, DEFAULT_REGION, _csv_dates


MODEL_VERSION = "shared_research_substrate_content:v1"
MACRO_USE_CASE = "shared_macro_brief"
INDUSTRY_USE_CASE = "shared_industry_brief"


def _clamp(x: Any, lo: float = -1.0, hi: float = 1.0) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        v = 0.0
    return max(lo, min(hi, v))


def _as_list(v: Any, limit: int = 8) -> list[Any]:
    if isinstance(v, list):
        return v[:limit]
    if v in (None, ""):
        return []
    return [v]


def _as_dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _auto_industries(conn, *, region: str = DEFAULT_REGION) -> list[str]:
    if research_artifacts.table_exists(conn, "segment_industry_map"):
        rows = conn.execute(text("""
            SELECT DISTINCT industry
              FROM segment_industry_map
             WHERE industry IS NOT NULL AND industry <> ''
             ORDER BY industry
        """)).fetchall()
        inds = [str(r[0]) for r in rows if r[0]]
        if inds:
            return inds
    return sorted(taxonomy.INDUSTRY_PROFILES)


def _macro_schema() -> dict[str, Any]:
    return {
        "state": "short regime label",
        "summary": "2-4 sentence price-blind macro/regime brief",
        "rates_path": "directional rates path as of the vintage",
        "liquidity": "directional liquidity/credit condition read",
        "cycle_stage": "cycle stage label",
        "channel_pressure": "object with numeric channel pressures from -1 to 1 for duration, inflation_beneficiary, consumer_discretionary, capex_cycle, credit_sensitivity, fx_sensitivity, regulatory_sensitivity",
        "falsifiers": "list of falsifier strings",
        "typed_claims": "list of {channel, direction, confidence, claim, falsifier}",
        "source_refs": "list of short source labels; no URLs required",
    }


def _industry_schema() -> dict[str, Any]:
    return {
        "summary": "2-4 sentence price-blind industry/value-chain brief",
        "demand_cycle": "directional demand cycle position",
        "supply_cycle": "directional supply cycle position",
        "pricing_power": "directional pricing power",
        "margin_direction": "directional margin pressure or expansion",
        "regulatory_state": "directional regulatory state",
        "value_chain": "list of value-chain nodes",
        "value_capture": "who captures value and why",
        "kpis": "list of key KPIs to monitor",
        "macro_exposure": "object with numeric channel exposures from 0 to 1",
        "falsifiers": "list of falsifier strings",
        "typed_claims": "list of {kind, name, direction, confidence, claim, falsifier}",
        "source_refs": "list of short source labels; no URLs required",
    }


def _macro_prompt(anchor: str, region: str, gate: dict[str, Any],
                  deterministic: dict[str, Any]) -> tuple[str, str]:
    system = (
        "You are a price-blind macro/regime strategist for an investment "
        "research substrate. Use only information that would have been knowable "
        "on or before the vintage date. Do not mention individual stock prices, "
        "future realized returns, or events after the vintage. Return JSON only."
    )
    user = (
        f"Vintage date: {anchor}\nRegion: {region}\n\n"
        "Deterministic regime gate and prior scaffold:\n"
        f"{json.dumps({'gate': gate, 'scaffold': deterministic}, sort_keys=True)[:12000]}\n\n"
        "Write a reusable desk-level macro brief decomposed into exposure "
        "channels so company analysts can map it to each symbol's segment mix. "
        "Channel pressure should be directional: positive means the channel is "
        "a headwind for exposed equities; negative means supportive."
    )
    return system, user


def _industry_prompt(industry: str, anchor: str, region: str,
                     profile: dict[str, Any],
                     macro_brief: dict[str, Any] | None) -> tuple[str, str]:
    system = (
        "You are a price-blind industry/value-chain strategist. Use only "
        "information knowable on or before the vintage date. Do not mention "
        "individual stock prices, future realized returns, or events after the "
        "vintage. Return JSON only."
    )
    user = (
        f"Vintage date: {anchor}\nRegion: {region}\nIndustry: {industry}\n\n"
        "Curated value-chain scaffold:\n"
        f"{json.dumps(profile, sort_keys=True)[:12000]}\n\n"
        "Desk macro brief for context:\n"
        f"{json.dumps(macro_brief or {}, sort_keys=True)[:12000]}\n\n"
        "Write a reusable industry brief: demand/supply cycle, pricing power, "
        "margin direction, regulatory state, value-chain nodes, who captures "
        "value, KPIs, and typed claims. Keep it reusable across symbols and "
        "price-blind."
    )
    return system, user


def _normalize_macro(anchor: str, region: str, raw: dict[str, Any],
                     fallback: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    raw = _as_dict(raw)
    channels = dict(fallback.get("channel_pressure") or {})
    for k in taxonomy.CHANNELS:
        channels[k] = round(_clamp(_as_dict(raw.get("channel_pressure")).get(k, channels.get(k, 0.0))), 4)
    brief = {
        "kind": "macro_regime_brief",
        "region": region,
        "anchor": str(anchor)[:10],
        "state": str(raw.get("state") or fallback.get("state") or "unknown"),
        "summary": str(raw.get("summary") or fallback.get("summary") or ""),
        "rates_path": str(raw.get("rates_path") or ""),
        "liquidity": str(raw.get("liquidity") or ""),
        "cycle_stage": str(raw.get("cycle_stage") or ""),
        "channel_pressure": channels,
        "falsifiers": [str(x) for x in _as_list(raw.get("falsifiers") or fallback.get("falsifiers"), 8)],
        "source_gate": fallback.get("source_gate"),
    }
    claims = []
    for item in _as_list(raw.get("typed_claims"), 12):
        d = _as_dict(item)
        claim = str(d.get("claim") or "").strip()
        channel = str(d.get("channel") or "").strip()
        if claim and channel:
            claims.append({
                "kind": "macro_channel",
                "channel": channel,
                "direction": str(d.get("direction") or ""),
                "confidence": _clamp(d.get("confidence"), 0.0, 1.0),
                "claim": claim,
                "falsifier": str(d.get("falsifier") or ""),
            })
    refs = [{"source": str(x)} for x in _as_list(raw.get("source_refs"), 8) if str(x).strip()]
    if not refs:
        refs = [{"source": "macro_view"}, {"source": "regime_gate"}]
    return brief, claims, refs


def _normalize_industry(industry: str, anchor: str, region: str,
                        raw: dict[str, Any],
                        fallback: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    raw = _as_dict(raw)
    exposure = taxonomy.clean_exposure({
        **(fallback.get("macro_exposure") or {}),
        **_as_dict(raw.get("macro_exposure")),
    })
    brief = {
        "kind": "industry_value_chain_brief",
        "region": region,
        "anchor": str(anchor)[:10],
        "industry": fallback["industry"],
        "sector": fallback["sector"],
        "summary": str(raw.get("summary") or ""),
        "demand_cycle": str(raw.get("demand_cycle") or ""),
        "supply_cycle": str(raw.get("supply_cycle") or ""),
        "pricing_power": str(raw.get("pricing_power") or ""),
        "margin_direction": str(raw.get("margin_direction") or ""),
        "regulatory_state": str(raw.get("regulatory_state") or ""),
        "value_chain": [str(x) for x in _as_list(raw.get("value_chain") or fallback.get("value_chain"), 12)],
        "kpis": [str(x) for x in _as_list(raw.get("kpis") or fallback.get("kpis"), 12)],
        "macro_exposure": exposure,
        "value_capture": str(raw.get("value_capture") or fallback.get("value_capture") or ""),
        "falsifiers": [str(x) for x in _as_list(raw.get("falsifiers") or fallback.get("falsifiers"), 8)],
    }
    claims = []
    for item in _as_list(raw.get("typed_claims"), 12):
        d = _as_dict(item)
        claim = str(d.get("claim") or "").strip()
        name = str(d.get("name") or d.get("kind") or "").strip()
        if claim and name:
            claims.append({
                "kind": str(d.get("kind") or "industry_claim"),
                "name": name,
                "direction": str(d.get("direction") or ""),
                "confidence": _clamp(d.get("confidence"), 0.0, 1.0),
                "claim": claim,
                "falsifier": str(d.get("falsifier") or ""),
            })
    if not claims:
        claims = [{"kind": "kpi", "name": k} for k in brief["kpis"]]
    refs = [{"source": str(x)} for x in _as_list(raw.get("source_refs"), 8) if str(x).strip()]
    if not refs:
        refs = [{"source": "industry_outlook"}, {"source": "value_chain_taxonomy:v1"}]
    return brief, claims, refs


def _write_artifact(conn, *, artifact_type: str, scope_key: str, vintage_date: str,
                    region: str, brief: dict[str, Any], typed_claims: list[dict[str, Any]],
                    source_refs: list[dict[str, Any]], metadata: dict[str, Any],
                    dry_run: bool) -> dict[str, Any]:
    if dry_run:
        content_hash = research_artifacts.stable_content_hash(
            artifact_type, region, scope_key, vintage_date, brief, typed_claims,
            source_refs, metadata)
        return {
            "artifact_type": artifact_type,
            "scope_key": scope_key,
            "vintage_date": vintage_date,
            "content_hash": content_hash,
            "dry_run": True,
        }
    return research_artifacts.upsert_research_artifact(
        conn,
        artifact_type=artifact_type,
        region=region,
        scope_key=scope_key,
        vintage_date=vintage_date,
        model_version=MODEL_VERSION,
        brief=brief,
        typed_claims=typed_claims,
        source_refs=source_refs,
        metadata=metadata,
    )


def _existing_artifact(conn, *, artifact_type: str, scope_key: str,
                       vintage_date: str, region: str) -> dict[str, Any] | None:
    row = research_artifacts.latest_artifact_asof(
        conn, artifact_type=artifact_type, scope_key=scope_key,
        as_of=vintage_date, region=region)
    if not row:
        return None
    if str(row.get("vintage_date"))[:10] != str(vintage_date)[:10]:
        return None
    if row.get("model_version") != MODEL_VERSION:
        return None
    return row


def _write_progress(path: str | None, summary: dict[str, Any], *,
                    current: dict[str, Any] | None = None) -> None:
    if not path:
        return
    payload = {
        "ok": summary.get("ok"),
        "version": summary.get("version"),
        "run_llm": summary.get("run_llm"),
        "dry_run": summary.get("dry_run"),
        "macro_artifacts": summary.get("macro_artifacts"),
        "industry_artifacts": summary.get("industry_artifacts"),
        "skipped_artifacts": summary.get("skipped_artifacts"),
        "llm_calls": summary.get("llm_calls"),
        "errors": summary.get("errors"),
        "current": current,
    }
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True))


def generate(*, anchors: list[str], industries: list[str] | None = None,
             region: str = DEFAULT_REGION, run_llm: bool = False,
             dry_run: bool = True, max_industries: int | None = None,
             model: str | None = None,
             progress_path: str | None = None,
             skip_existing: bool = True) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "ok": True,
        "version": MODEL_VERSION,
        "region": region,
        "anchors": anchors,
        "run_llm": run_llm,
        "dry_run": dry_run,
        "macro_artifacts": 0,
        "industry_artifacts": 0,
        "skipped_artifacts": 0,
        "llm_calls": 0,
        "errors": [],
        "artifacts": [],
    }
    engine = get_engine()
    with engine.connect() as conn:
        selected_industries = industries or _auto_industries(conn, region=region)
    if max_industries is not None:
        selected_industries = selected_industries[:max(0, int(max_industries))]
    summary["industries"] = selected_industries
    _write_progress(progress_path, summary)

    for anchor in anchors:
        with engine.connect() as conn:
            gate = llm_rank_overlay.regime_gate(conn, anchor, region)
            existing_macro = (
                _existing_artifact(
                    conn, artifact_type="macro_brief", scope_key="desk",
                    vintage_date=anchor, region=region)
                if skip_existing and not dry_run else None
            )
        fallback_macro = taxonomy.macro_brief_from_gate(anchor, gate, region=region)
        if existing_macro:
            macro_brief = existing_macro["brief"]
            row = existing_macro
            summary["skipped_artifacts"] += 1
        else:
            macro_raw = fallback_macro
            if run_llm:
                _write_progress(progress_path, summary, current={
                    "type": "macro_brief", "scope_key": "desk",
                    "vintage_date": anchor, "phase": "llm_call",
                })
                system, user = _macro_prompt(anchor, region, gate, fallback_macro)
                macro_raw = complete_json(
                    MACRO_USE_CASE, system, user, _macro_schema(), model=model)
                summary["llm_calls"] += 1
            macro_brief, macro_claims, macro_refs = _normalize_macro(
                anchor, region, macro_raw, fallback_macro)
            meta = {
                "ship_dark": True,
                "price_blind": True,
                "vintage_pinned": True,
                "run_llm": run_llm,
            }
            if dry_run:
                row = _write_artifact(
                    None,
                    artifact_type="macro_brief",
                    scope_key="desk",
                    vintage_date=anchor,
                    region=region,
                    brief=macro_brief,
                    typed_claims=macro_claims,
                    source_refs=macro_refs,
                    metadata=meta,
                    dry_run=dry_run,
                )
            else:
                with engine.begin() as conn:
                    row = _write_artifact(
                        conn,
                        artifact_type="macro_brief",
                        scope_key="desk",
                        vintage_date=anchor,
                        region=region,
                        brief=macro_brief,
                        typed_claims=macro_claims,
                        source_refs=macro_refs,
                        metadata=meta,
                        dry_run=dry_run,
                    )
        if not existing_macro and run_llm:
            phase = "written" if not dry_run else "dry_run"
        else:
            phase = "skipped_existing" if existing_macro else ("written" if not dry_run else "dry_run")
        summary["macro_artifacts"] += 1
        summary["artifacts"].append({
            "type": "macro_brief",
            "scope_key": "desk",
            "vintage_date": anchor,
            "content_hash": row.get("content_hash"),
        })
        _write_progress(progress_path, summary, current={
            "type": "macro_brief", "scope_key": "desk",
            "vintage_date": anchor, "phase": phase,
        })

        for industry in selected_industries:
            fallback_industry = taxonomy.industry_brief(
                industry, anchor=anchor, region=region)
            with engine.connect() as conn:
                existing_industry = (
                    _existing_artifact(
                        conn, artifact_type="industry_brief",
                        scope_key=fallback_industry["industry"],
                        vintage_date=anchor, region=region)
                    if skip_existing and not dry_run else None
                )
            if existing_industry:
                brief = existing_industry["brief"]
                row = existing_industry
                summary["skipped_artifacts"] += 1
            else:
                industry_raw = fallback_industry
                if run_llm:
                    _write_progress(progress_path, summary, current={
                        "type": "industry_brief", "scope_key": industry,
                        "vintage_date": anchor, "phase": "llm_call",
                    })
                    profile = taxonomy.profile_for_industry(industry)
                    system, user = _industry_prompt(
                        industry, anchor, region, profile, macro_brief)
                    industry_raw = complete_json(
                        INDUSTRY_USE_CASE, system, user, _industry_schema(),
                        model=model)
                    summary["llm_calls"] += 1
                brief, claims, refs = _normalize_industry(
                    industry, anchor, region, industry_raw, fallback_industry)
                if dry_run:
                    row = _write_artifact(
                        None,
                        artifact_type="industry_brief",
                        scope_key=brief["industry"],
                        vintage_date=anchor,
                        region=region,
                        brief=brief,
                        typed_claims=claims,
                        source_refs=refs,
                        metadata=meta,
                        dry_run=dry_run,
                    )
                else:
                    with engine.begin() as conn:
                        row = _write_artifact(
                            conn,
                            artifact_type="industry_brief",
                            scope_key=brief["industry"],
                            vintage_date=anchor,
                            region=region,
                            brief=brief,
                            typed_claims=claims,
                            source_refs=refs,
                            metadata=meta,
                            dry_run=dry_run,
                        )
            summary["industry_artifacts"] += 1
            summary["artifacts"].append({
                "type": "industry_brief",
                "scope_key": brief["industry"],
                "vintage_date": anchor,
                "content_hash": row.get("content_hash"),
            })
            _write_progress(progress_path, summary, current={
                "type": "industry_brief",
                "scope_key": brief["industry"],
                "vintage_date": anchor,
                "phase": "skipped_existing" if existing_industry else ("written" if not dry_run else "dry_run"),
            })
    _write_progress(progress_path, summary, current={"phase": "done"})
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--industries", default="auto",
                    help="'auto' or comma-separated industry names")
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--run-llm", action="store_true")
    ap.add_argument("--yes", action="store_true",
                    help="write artifacts; without this the command is a dry-run")
    ap.add_argument("--max-industries", type=int)
    ap.add_argument("--model")
    ap.add_argument("--progress-path")
    ap.add_argument("--no-skip-existing", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    industries = None if args.industries == "auto" else [
        x.strip() for x in args.industries.split(",") if x.strip()]
    res = generate(
        anchors=_csv_dates(args.anchors),
        industries=industries,
        region=args.region,
        run_llm=args.run_llm,
        dry_run=not args.yes,
        max_industries=args.max_industries,
        model=args.model,
        progress_path=args.progress_path,
        skip_existing=not args.no_skip_existing,
    )
    print(json.dumps(res, indent=2, sort_keys=True) if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
