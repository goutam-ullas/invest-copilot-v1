#!/usr/bin/env python3
"""Supply-chain extraction eval harness — A/B extraction models against the
golden anchors (GOLDEN below). Read-only (does NOT persist to supply_chain_edges).
Mirrors scripts/dcf_golden_regression.py.

The golden anchors are embedded here (not a tests/ fixture) ON PURPOSE: tests/
is excluded from the prod Docker image, and this harness must run on Fly where
the SEC filings + the Anthropic key live. The shape test imports GOLDEN from here.

Runs each golden symbol through the live extract->filter pipeline (filing text
-> _call_claude(model) -> _normalize_response -> confidence filter ->
_resolve_symbols -> _filter_counterparties), NO persist, and scores per arm:
  - recall   : fraction of must_include anchors caught (named-counterparty floor)
  - noise    : count + rate of must_exclude leaks (competitors/investors/own/generic)
  - count    : avg counterparties returned per symbol
  - variance : name-set Jaccard stability across N repeat runs (subset)

    fly ssh console -a api-morning-silence-6501 \
      -C "env PYTHONPATH=. python scripts/supply_chain_eval.py --models claude-haiku-4-5,claude-sonnet-4-6 --variance 3"
"""
from __future__ import annotations

import argparse
import sys

sys.path.insert(0, ".")  # make `app` importable when run as scripts/<file>

import app.engines.supply_chain_engine as sce  # noqa: E402
from app.db import get_engine  # noqa: E402
from app.integrations.openai_llm import _call_claude  # noqa: E402

# Golden anchors: must_include = NAMED counterparties a good extractor should
# catch (recall floor); must_exclude = known competitors / own-or-acquired
# entities / investors / bare category labels that must NOT appear (noise).
# Hand-curated 2026-06-17 from disclosed relationships + the 5-name diagnostic;
# anchors, not a complete oracle. Review quarterly.
GOLDEN: list[dict] = [
    {"symbol": "KO", "archetype": "named_customer_rich",
     "must_include": [{"name": "Coca-Cola FEMSA", "relation": "customer"},
                      {"name": "Coca-Cola Europacific Partners", "relation": "customer"},
                      {"name": "Coca-Cola HBC", "relation": "customer"},
                      {"name": "Arca Continental", "relation": "customer"}],
     "must_exclude": ["customers", "distributors", "bottlers", "retailers"]},
    {"symbol": "AVGO", "archetype": "named_customer_rich",
     "must_include": [],
     "must_exclude": ["KKR", "hyperscalers", "OEMs", "original equipment manufacturers",
                      "system integrators", "service providers", "enterprise customers", "customers"]},
    {"symbol": "LMT", "archetype": "named_customer_rich",
     "must_include": [{"name": "U.S. Government", "relation": "customer"}],
     "must_exclude": ["customers", "various government agencies"]},
    {"symbol": "PG", "archetype": "retailer_supplier_disclosed",
     "must_include": [{"name": "Walmart", "relation": "customer"}],
     "must_exclude": ["retailers", "customers", "wholesalers"]},
    {"symbol": "COST", "archetype": "retailer_supplier_disclosed",
     "must_include": [],
     "must_exclude": ["customers", "members", "consumers", "suppliers", "vendors"]},
    {"symbol": "NVDA", "archetype": "supplier_concentrated",
     "must_include": [{"name": "TSMC", "relation": "supplier"}],
     "must_exclude": ["Groq", "AMD", "Intel", "Mellanox", "hyperscalers", "hyperscale companies",
                      "cloud service providers", "CSPs", "AI model makers", "customers"]},
    {"symbol": "AAPL", "archetype": "anonymous_concentration",
     "must_include": [],
     "must_exclude": ["customers", "carriers", "cellular network carriers",
                      "manufacturing vendors", "resellers"]},
    {"symbol": "TSM", "archetype": "supplier_concentrated",
     "must_include": [],
     "must_exclude": ["customers", "fabless customers"]},
    {"symbol": "NVO", "archetype": "thin_foreign_adr",
     "must_include": [],
     "must_exclude": ["customers", "patients", "distributors", "wholesalers"]},
    {"symbol": "MSFT", "archetype": "anonymous_concentration",
     "must_include": [],
     "must_exclude": ["customers", "enterprises", "consumers", "partners", "cloud service providers"]},
    {"symbol": "WMT", "archetype": "retailer_supplier_disclosed",
     "must_include": [],
     "must_exclude": ["customers", "consumers", "members", "suppliers"]},
]


def _extract(symbol: str, model: str, verify: bool = False) -> list[dict]:
    """Full extract->filter (->verify) pipeline for one symbol, NO persist."""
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
    cps = sce._filter_counterparties(eng, symbol, cps)
    if verify:
        cps = sce._verify_counterparties(symbol, cps)
    return cps


def _names(cps: list[dict]) -> list[str]:
    return [sce._norm_cp_name(c.get("counterparty_name")) for c in cps if c.get("counterparty_name")]


def _hit(anchor_norm: str, pred_norms: list[str]) -> bool:
    """must_include hit: anchor name contains-or-is-contained-by a predicted name."""
    return any(anchor_norm and (anchor_norm in p or p in anchor_norm) for p in pred_norms)


def _leak(excl_norm: str, pred_norms: list[str]) -> bool:
    """must_exclude leak: an excluded token EXACTLY matches a predicted name
    (normalized). Exact (not substring) so a real entity that merely contains a
    generic word — "Coca-Cola Bottlers' Sales" vs excluded "bottlers", or
    "Groq, Inc." vs "groq" — is judged on the whole normalized name, not a
    coincidental substring."""
    return any(excl_norm and excl_norm == p for p in pred_norms)


def _score_symbol(spec: dict, cps: list[dict]) -> dict:
    all_preds = _names(cps)
    # A bare generic/junk label with NO concentration % is noise; a category WITH
    # a disclosed % ("distributors 42%") is a real signal, so exclude %-bearing
    # rows from the noise check.
    noise_preds = [sce._norm_cp_name(c.get("counterparty_name")) for c in cps
                   if c.get("counterparty_name")
                   and c.get("concentration_pct") is None and c.get("revenue_pct") is None]
    inc_norms = [sce._norm_cp_name(a["name"]) for a in (spec.get("must_include") or [])]
    exc_norms = [sce._norm_cp_name(x) for x in (spec.get("must_exclude") or [])]
    return {
        "count": len(cps),
        "recall_hits": sum(1 for a in inc_norms if _hit(a, all_preds)),
        "recall_total": len(inc_norms),
        "noise_leaks": sum(1 for x in exc_norms if _leak(x, noise_preds)),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Supply-chain extraction eval")
    ap.add_argument("--models", default=sce.SUPPLY_CHAIN_MODEL,
                    help="comma-separated model ids to A/B (default: engine default)")
    ap.add_argument("--symbols", help="comma-separated subset (default: all golden)")
    ap.add_argument("--variance", type=int, default=0,
                    help="repeat-run count on the first symbol to measure stability (0=skip)")
    ap.add_argument("--verify", action="store_true",
                    help="run the Phase-2 semantic verifier pass after the deterministic filter")
    args = ap.parse_args()

    sce.SUPPLY_CHAIN_ENABLED = True  # process-only enable; never persists here
    golden = GOLDEN
    if args.symbols:
        want = {s.strip().upper() for s in args.symbols.split(",")}
        golden = [g for g in golden if g["symbol"] in want]
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    print(f"Eval: {len(golden)} symbols x {len(models)} model(s)\n")
    for model in models:
        rows = []
        for spec in golden:
            sym = spec["symbol"]
            sc = _score_symbol(spec, _extract(sym, model, verify=args.verify))
            rows.append(sc)
            rc = f"{sc['recall_hits']}/{sc['recall_total']}" if sc["recall_total"] else "-"
            print(f"  [{model}] {sym:5s} count={sc['count']:2d} recall={rc:4s} noise={sc['noise_leaks']}")
        tot = sum(r["count"] for r in rows)
        rec_h = sum(r["recall_hits"] for r in rows)
        rec_t = sum(r["recall_total"] for r in rows)
        leaks = sum(r["noise_leaks"] for r in rows)
        print(f"  === {model} === recall={rec_h}/{rec_t} ({(rec_h/rec_t*100 if rec_t else 0):.0f}%) "
              f"| noise_leaks={leaks} | noise_rate={(leaks/tot*100 if tot else 0):.1f}% "
              f"| total_predicted={tot}\n")

        if args.variance and golden:
            sym = golden[0]["symbol"]
            runs = [set(_names(_extract(sym, model, verify=args.verify))) for _ in range(args.variance)]
            inter = set.intersection(*runs) if runs else set()
            union = set.union(*runs) if runs else set()
            jac = (len(inter) / len(union)) if union else 1.0
            print(f"  variance[{model}] {sym}: counts={[len(r) for r in runs]} jaccard={jac:.2f} "
                  f"(1.0 = identical across {args.variance} runs)\n")

    return 0


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('supply chain eval')

    raise SystemExit(main())
