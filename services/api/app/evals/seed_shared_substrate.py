# app/evals/seed_shared_substrate.py
"""Seed curated shared-substrate maps and deterministic research artifacts.

Zero LLM calls by default. This turns cached PIT segment data into persisted
segment→industry/value-chain maps and creates macro/industry brief artifacts
for a validation anchor grid.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import llm_rank_overlay
from ..engines.expectations import research_artifacts
from ..engines.expectations import value_chain_taxonomy as taxonomy
from . import rank_ic_iterate as ri
from .substrate_overlay_validation import (
    DEFAULT_ANCHORS,
    DEFAULT_CONTRACT_HASH,
    DEFAULT_REGION,
    _csv_dates,
    _find_sector,
)


def _segment_upsert_sql(dialect: str):
    if dialect == "postgresql":
        return text("""
            INSERT INTO segment_industry_map
              (symbol, segment_name, industry, value_chain_role, confidence,
               exposure_json, source)
            VALUES
              (:symbol, :segment_name, :industry, :value_chain_role, :confidence,
               CAST(:exposure_json AS JSONB), :source)
            ON CONFLICT(symbol, segment_name) DO UPDATE SET
              industry=EXCLUDED.industry,
              value_chain_role=EXCLUDED.value_chain_role,
              confidence=EXCLUDED.confidence,
              exposure_json=EXCLUDED.exposure_json,
              source=EXCLUDED.source,
              mapped_at=now()
        """)
    return text("""
        INSERT INTO segment_industry_map
          (symbol, segment_name, industry, value_chain_role, confidence,
           exposure_json, source)
        VALUES
          (:symbol, :segment_name, :industry, :value_chain_role, :confidence,
           :exposure_json, :source)
        ON CONFLICT(symbol, segment_name) DO UPDATE SET
          industry=excluded.industry,
          value_chain_role=excluded.value_chain_role,
          confidence=excluded.confidence,
          exposure_json=excluded.exposure_json,
          source=excluded.source
    """)


def _load_validation_symbols(conn, *, contract_hash: str, region: str,
                             anchors: list[str]) -> tuple[str, list[dict[str, Any]]]:
    full_hash = ri._resolve_hash(conn, contract_hash, region) or contract_hash
    rows = conn.execute(text("""
        SELECT a.symbol, a.anchor, c.inversion_json, c.prior_growth_json
          FROM xe_iter_analyst a
          JOIN xe_iter_context c
            ON a.symbol=c.symbol AND a.region=c.region AND a.anchor=c.anchor
         WHERE a.region=:region
           AND a.contract_hash=:contract_hash
           AND a.anchor = ANY(:anchors)
           AND a.proxy_scalar IS NOT NULL
         ORDER BY a.anchor, a.symbol
    """), {
        "region": region,
        "contract_hash": full_hash,
        "anchors": anchors,
    }).mappings().all()
    return full_hash, [dict(r) for r in rows]


def seed(*, contract_hash: str = DEFAULT_CONTRACT_HASH,
         region: str = DEFAULT_REGION,
         anchors: list[str] | None = None) -> dict[str, Any]:
    anchors = anchors or _csv_dates(DEFAULT_ANCHORS)
    summary: dict[str, Any] = {
        "ok": True,
        "anchors": anchors,
        "segment_map_upserts": 0,
        "macro_artifacts": 0,
        "industry_artifacts": 0,
        "segments": {},
        "industries": [],
    }
    with get_engine().begin() as conn:
        full_hash, rows = _load_validation_symbols(
            conn, contract_hash=contract_hash, region=region, anchors=anchors)
        symbols = sorted({str(r["symbol"]).upper() for r in rows})
        sectors_by_symbol = {}
        for r in rows:
            inv = ri._json_load(r["inversion_json"]) or {}
            prior = ri._json_load(r["prior_growth_json"]) or {}
            sectors_by_symbol[str(r["symbol"]).upper()] = (
                _find_sector(inv) or _find_sector(prior) or "UNKNOWN")

        seg_rows = conn.execute(text("""
            SELECT DISTINCT symbol, segment_name
              FROM company_segments
             WHERE symbol = ANY(:symbols)
               AND period_end <= :max_anchor
               AND segment_name NOT LIKE :geo_pat
               AND segment_name NOT LIKE :info_pat
             ORDER BY symbol, segment_name
        """), {
            "symbols": symbols,
            "max_anchor": max(anchors),
            "geo_pat": "geo:%",
            "info_pat": "info:%",
        }).mappings().all()

        upsert = _segment_upsert_sql(conn.engine.dialect.name)
        seen_industries: dict[str, dict[str, Any]] = {}
        for r in seg_rows:
            sym = str(r["symbol"]).upper()
            name = str(r["segment_name"])
            mapped = taxonomy.map_segment(name, sectors_by_symbol.get(sym))
            exposure = taxonomy.clean_exposure(mapped.get("exposure"))
            conn.execute(upsert, {
                "symbol": sym,
                "segment_name": name,
                "industry": mapped["industry"],
                "value_chain_role": mapped["value_chain_role"],
                "confidence": float(mapped["confidence"]),
                "exposure_json": json.dumps(exposure, sort_keys=True),
                "source": mapped["source"],
            })
            summary["segment_map_upserts"] += 1
            summary["segments"].setdefault(sym, 0)
            summary["segments"][sym] += 1
            seen_industries[mapped["industry"]] = mapped["profile"]

        for anchor in anchors:
            gate = llm_rank_overlay.regime_gate(conn, anchor, region)
            macro = taxonomy.macro_brief_from_gate(anchor, gate, region=region)
            research_artifacts.upsert_research_artifact(
                conn,
                artifact_type="macro_brief",
                region=region,
                scope_key="desk",
                vintage_date=anchor,
                model_version="deterministic_shared_substrate:v1",
                brief=macro,
                typed_claims=[
                    {"channel": k, "pressure": v}
                    for k, v in macro.get("channel_pressure", {}).items()
                ],
                source_refs=[{"source": "regime_gate", "anchor": anchor}],
                metadata={"ship_dark": True, "contract_hash": full_hash},
            )
            summary["macro_artifacts"] += 1
            for industry in sorted(seen_industries):
                brief = taxonomy.industry_brief(industry, anchor=anchor, region=region)
                research_artifacts.upsert_research_artifact(
                    conn,
                    artifact_type="industry_brief",
                    region=region,
                    scope_key=industry,
                    vintage_date=anchor,
                    model_version="deterministic_shared_substrate:v1",
                    brief=brief,
                    typed_claims=[
                        {"kind": "kpi", "name": k}
                        for k in brief.get("kpis", [])
                    ],
                    source_refs=[{
                        "source": "value_chain_taxonomy:v1",
                        "industry": industry,
                    }],
                    metadata={"ship_dark": True, "contract_hash": full_hash},
                )
                summary["industry_artifacts"] += 1

        summary["contract_hash"] = full_hash
        summary["symbols"] = len(symbols)
        summary["industries"] = sorted(seen_industries)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract-hash", default=DEFAULT_CONTRACT_HASH)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = seed(
        contract_hash=args.contract_hash,
        region=args.region,
        anchors=_csv_dates(args.anchors),
    )
    print(json.dumps(res, indent=2, sort_keys=True) if args.json else res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
