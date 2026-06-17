#!/usr/bin/env python3
"""Supply-chain extraction eval harness — A/B extraction models against the
golden anchors (tests/golden/supply_chain_golden.json). Read-only (does NOT
persist to supply_chain_edges). Mirrors scripts/dcf_golden_regression.py.

Runs each golden symbol through the live extract->filter pipeline (filing text
-> _call_claude(model) -> _normalize_response -> confidence filter ->
_resolve_symbols -> _filter_counterparties), with NO persist, and scores per
model arm:
  - recall   : fraction of must_include anchors caught (named-counterparty floor)
  - noise    : count + rate of must_exclude leaks (competitors/investors/own/generic)
  - count    : avg counterparties returned per symbol
  - variance : name-set Jaccard stability across N repeat runs (subset)

Runs in the PROD env (needs company_docs filings + the Anthropic key):
    fly ssh console -a api-morning-silence-6501 \
      -C "python scripts/supply_chain_eval.py --models claude-haiku-4-5,claude-sonnet-4-6"
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import app.engines.supply_chain_engine as sce
from app.db import get_engine
from app.integrations.openai_llm import _call_claude

_GOLDEN = Path(__file__).resolve().parent.parent / "tests" / "golden" / "supply_chain_golden.json"


def _extract(symbol: str, model: str) -> list[dict]:
    """Run the full extract->filter pipeline for one symbol at a given model,
    WITHOUT persisting. Returns the cleaned counterparty list (or [])."""
    eng = get_engine()
    with eng.connect() as c:
        content, _acc, _filed = sce._get_filing_text(c, symbol)
    if not content:
        return []
    txt = content[: sce.SUPPLY_CHAIN_MAX_INPUT_CHARS]
    try:
        raw = _call_claude(
            system=sce._SYSTEM_PROMPT,
            user=(f"Extract customer and supplier relationships from this SEC filing for {symbol}.\n\n"
                  f"BEGIN FILING TEXT:\n{txt}\nEND FILING TEXT."),
            schema_hint=sce._SCHEMA_HINT,
            model=model,
        )
    except Exception as e:
        print(f"    {symbol}: LLM error {str(e)[:70]}")
        return []
    cps = [c for c in sce._normalize_response(raw)
           if c.get("confidence", 0) >= sce.SUPPLY_CHAIN_MIN_CONFIDENCE]
    sce._resolve_symbols(eng, cps)
    return sce._filter_counterparties(eng, symbol, cps)


def _names(cps: list[dict]) -> list[str]:
    return [sce._norm_cp_name(c.get("counterparty_name")) for c in cps if c.get("counterparty_name")]


def _hit(anchor_norm: str, pred_norms: list[str]) -> bool:
    """must_include hit: anchor name contains-or-is-contained-by a predicted name."""
    return any(anchor_norm and (anchor_norm in p or p in anchor_norm) for p in pred_norms)


def _leak(excl_norm: str, pred_norms: list[str]) -> bool:
    """must_exclude leak: an excluded token appears as a substring of a predicted name."""
    return any(excl_norm and excl_norm in p for p in pred_norms)


def _score_symbol(sym_spec: dict, cps: list[dict]) -> dict:
    preds = _names(cps)
    inc = sym_spec.get("must_include") or []
    exc = sym_spec.get("must_exclude") or []
    inc_norms = [sce._norm_cp_name(a["name"]) for a in inc]
    exc_norms = [sce._norm_cp_name(x) for x in exc]
    hits = sum(1 for a in inc_norms if _hit(a, preds))
    leaks = sum(1 for x in exc_norms if _leak(x, preds))
    return {
        "count": len(cps),
        "recall_hits": hits,
        "recall_total": len(inc_norms),
        "noise_leaks": leaks,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Supply-chain extraction eval")
    ap.add_argument("--models", default=sce.SUPPLY_CHAIN_MODEL,
                    help="comma-separated model ids to A/B (default: engine default)")
    ap.add_argument("--symbols", help="comma-separated subset (default: all golden)")
    ap.add_argument("--variance", type=int, default=0,
                    help="repeat-run count on the first symbol to measure stability (0=skip)")
    args = ap.parse_args()

    sce.SUPPLY_CHAIN_ENABLED = True  # process-only enable; never persists here
    golden = json.loads(_GOLDEN.read_text())["symbols"]
    if args.symbols:
        want = {s.strip().upper() for s in args.symbols.split(",")}
        golden = [g for g in golden if g["symbol"] in want]
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    print(f"Eval: {len(golden)} symbols x {len(models)} model(s)\n")
    for model in models:
        rows = []
        for spec in golden:
            sym = spec["symbol"]
            cps = _extract(sym, model)
            sc = _score_symbol(spec, cps)
            rows.append((sym, spec, sc))
            rc = f"{sc['recall_hits']}/{sc['recall_total']}" if sc["recall_total"] else "-"
            print(f"  [{model}] {sym:5s} count={sc['count']:2d} recall={rc:4s} noise={sc['noise_leaks']}")
        tot_pred = sum(r[2]["count"] for r in rows)
        rec_h = sum(r[2]["recall_hits"] for r in rows)
        rec_t = sum(r[2]["recall_total"] for r in rows)
        leaks = sum(r[2]["noise_leaks"] for r in rows)
        print(f"  === {model} === recall={rec_h}/{rec_t} ({(rec_h/rec_t*100 if rec_t else 0):.0f}%) "
              f"| noise_leaks={leaks} | noise_rate={(leaks/tot_pred*100 if tot_pred else 0):.1f}% "
              f"| total_predicted={tot_pred}\n")

        if args.variance and golden:
            sym = golden[0]["symbol"]
            runs = [set(_names(_extract(sym, model))) for _ in range(args.variance)]
            inter = set.intersection(*runs) if runs else set()
            union = set.union(*runs) if runs else set()
            jac = (len(inter) / len(union)) if union else 1.0
            counts = [len(r) for r in runs]
            print(f"  variance[{model}] {sym}: counts={counts} jaccard={jac:.2f} "
                  f"(1.0 = identical across {args.variance} runs)\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
