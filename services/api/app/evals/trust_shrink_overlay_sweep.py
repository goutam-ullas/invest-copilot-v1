# app/evals/trust_shrink_overlay_sweep.py
"""Cached trust-shrink sweep for V3 pod rank overlays.

Zero LLM calls. Reads cached pod/notch rows and tests conservative rank bridges:

    score = notch_z + lambda * (candidate_z - notch_z)

where candidate is a pod-derived rank surface such as raw pod proxy,
substrate-gated pod proxy, or regime-gated pod proxy. This keeps the incumbent
notch signal as the anchor and only lets pod disagreement in proportion to the
chosen trust coefficient.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from . import rank_ic_iterate as ri
from . import v3_pod_bridge_diagnostic as diag
from .rank_ic_probe import _sign_test


DEFAULT_REGION = "us"
DEFAULT_SYMBOLS = diag.DEFAULT_SYMBOLS
DEFAULT_ANCHORS = diag.DEFAULT_ANCHORS
DEFAULT_BASELINE_HASH = diag.DEFAULT_BASELINE_HASH
DEFAULT_HORIZONS = (180, 365)
DEFAULT_CANDIDATES = (
    "pod_proxy",
    "pod_substrate_gate",
    "pod_regime_gate",
    "pod_p_exceed",
)
DEFAULT_LAMBDAS = (0.0, 0.10, 0.25, 0.40, 0.50, 0.75, 1.0)


def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def _mean(vals: list[Any]) -> float | None:
    xs = [float(v) for v in vals if isinstance(v, (int, float))]
    return sum(xs) / len(xs) if xs else None


def _variant_key(candidate: str, lam: float) -> str:
    return f"trust_{candidate}_lambda_{lam:.2f}"


def _attach_trust_scores(rows: list[dict[str, Any]],
                         candidates: tuple[str, ...],
                         lambdas: tuple[float, ...]) -> list[str]:
    keys: list[str] = []
    for candidate in candidates:
        candidate_z = f"{candidate}_z"
        for lam in lambdas:
            key = _variant_key(candidate, float(lam))
            keys.append(key)
            for row in rows:
                notch = row.get("notch_proxy_z")
                cand = row.get(candidate_z)
                if notch is None or cand is None:
                    row[key] = None
                else:
                    row[key] = float(notch) + float(lam) * (
                        float(cand) - float(notch)
                    )
    return keys


def _score_key(rows: list[dict[str, Any]], key: str, horizon: int) -> dict:
    score = diag._score(rows, key, horizon)
    score["signal"] = key
    return score


def _score_sort_key(score: dict) -> tuple:
    sign = score.get("sign_test") or {}
    sn_sign = score.get("sector_neutral_sign_test") or {}
    return (
        score.get("pooled_rank_ic")
        if score.get("pooled_rank_ic") is not None else -9.0,
        score.get("pooled_sector_neutral_ic")
        if score.get("pooled_sector_neutral_ic") is not None else -9.0,
        int(sign.get("positive") or 0),
        int(sn_sign.get("positive") or 0),
    )


def _best_variant(rows: list[dict[str, Any]], keys: list[str],
                  horizon: int) -> dict:
    scored = [_score_key(rows, key, horizon) for key in keys]
    return max(scored, key=_score_sort_key)


def _leave_one_anchor_out(rows: list[dict[str, Any]], keys: list[str],
                          horizon: int) -> dict:
    folds = []
    for heldout in sorted({r["anchor"] for r in rows}):
        train = [r for r in rows if r["anchor"] != heldout]
        test = [r for r in rows if r["anchor"] == heldout]
        if not train or not test:
            continue
        selected = _best_variant(train, keys, horizon)
        test_score = _score_key(test, selected["signal"], horizon)
        anchor_score = (test_score.get("per_anchor") or [{}])[0]
        folds.append({
            "heldout_anchor": heldout,
            "selected_signal": selected["signal"],
            "train_pooled_rank_ic": selected.get("pooled_rank_ic"),
            "train_pooled_sector_neutral_ic":
                selected.get("pooled_sector_neutral_ic"),
            "rank_ic": anchor_score.get("rank_ic"),
            "sector_neutral_ic": anchor_score.get("sector_neutral_ic"),
        })
    freq: dict[str, int] = {}
    for fold in folds:
        freq[fold["selected_signal"]] = freq.get(fold["selected_signal"], 0) + 1
    return {
        "pooled_rank_ic": _mean([f["rank_ic"] for f in folds]),
        "pooled_sector_neutral_ic": _mean([f["sector_neutral_ic"] for f in folds]),
        "sign_test": _sign_test([f["rank_ic"] for f in folds]),
        "sector_neutral_sign_test": _sign_test(
            [f["sector_neutral_ic"] for f in folds]),
        "selected_signal_frequency": [
            {"signal": signal, "count": count}
            for signal, count in sorted(
                freq.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "folds": folds,
    }


def _fixed_scores(rows: list[dict[str, Any]], horizon: int) -> dict:
    signals = (
        "notch_proxy",
        "pod_proxy",
        "pod_substrate_gate",
        "pod_regime_gate",
        "pod_p_exceed",
        "pod_minus_notch",
    )
    return {
        sig: _score_key(rows, sig, horizon)
        for sig in signals
        if any(r.get(sig) is not None for r in rows)
    }


def _product_shape(rows: list[dict[str, Any]], signals: list[str],
                   horizon: int) -> dict:
    from . import bridge_overlay_portfolio as portfolio

    shaped_rows = []
    realized_key = f"realized_{int(horizon)}"
    for row in rows:
        r = dict(row)
        r["realized"] = row.get(realized_key)
        shaped_rows.append(r)
    return {
        sig: portfolio._by_anchor(shaped_rows, sig, q=0.2)
        for sig in signals
        if any(r.get(sig) is not None for r in shaped_rows)
    }


def run(*, symbols: list[str], anchors: list[str],
        region: str = DEFAULT_REGION,
        baseline_hash: str = DEFAULT_BASELINE_HASH,
        pod_hash: str = ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH,
        horizons: tuple[int, ...] = DEFAULT_HORIZONS,
        candidates: tuple[str, ...] = DEFAULT_CANDIDATES,
        lambdas: tuple[float, ...] = DEFAULT_LAMBDAS) -> dict:
    from ..db import get_engine

    with get_engine().connect() as conn:
        baseline_full = ri._resolve_hash(conn, baseline_hash, region) or baseline_hash
        pod_full = ri._resolve_hash(conn, pod_hash, region) or pod_hash
        rows = diag._load_rows(
            conn,
            symbols=symbols,
            anchors=anchors,
            region=region,
            baseline_hash=baseline_full,
            pod_hash=pod_full,
        )
    diag._attach_anchor_transforms(rows)
    trust_keys = _attach_trust_scores(rows, candidates, lambdas)

    by_horizon = {}
    for horizon in horizons:
        h = int(horizon)
        all_scores = {key: _score_key(rows, key, h) for key in trust_keys}
        ranked = sorted(all_scores.values(), key=_score_sort_key, reverse=True)
        product_signals = [
            "notch_proxy",
            "pod_proxy",
            "pod_substrate_gate",
            "pod_regime_gate",
            _variant_key("pod_regime_gate", 0.75),
            _variant_key("pod_substrate_gate", 0.75),
        ]
        if ranked:
            product_signals.insert(0, ranked[0]["signal"])
        by_horizon[str(h)] = {
            "n_rows": len(rows),
            "fixed_scores": _fixed_scores(rows, h),
            "best_full_sample": ranked[0] if ranked else None,
            "top_trust_variants": ranked[:20],
            "leave_one_anchor_out": _leave_one_anchor_out(rows, trust_keys, h),
            "product_shape": _product_shape(rows, product_signals, h),
        }

    return {
        "ok": True,
        "version": "trust_shrink_overlay_sweep:v1",
        "n_llm_calls_made": 0,
        "symbols": symbols,
        "anchors": anchors,
        "region": region,
        "baseline_hash": baseline_hash,
        "pod_hash": pod_full,
        "candidates": list(candidates),
        "lambdas": [float(x) for x in lambdas],
        "by_horizon": by_horizon,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=DEFAULT_SYMBOLS)
    ap.add_argument("--anchors", default=DEFAULT_ANCHORS)
    ap.add_argument("--region", default=DEFAULT_REGION)
    ap.add_argument("--baseline-hash", default=DEFAULT_BASELINE_HASH)
    ap.add_argument("--pod-hash", default=ri.ANALYST_POD_SUBSTRATE_CONTRACT_HASH)
    ap.add_argument("--horizons", default="180,365")
    ap.add_argument("--candidates", default=",".join(DEFAULT_CANDIDATES))
    ap.add_argument("--lambdas", default=",".join(str(x) for x in DEFAULT_LAMBDAS))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = run(
        symbols=[s.upper() for s in _csv(args.symbols)],
        anchors=_csv(args.anchors),
        region=args.region,
        baseline_hash=args.baseline_hash,
        pod_hash=args.pod_hash,
        horizons=tuple(int(x) for x in _csv(args.horizons)),
        candidates=tuple(_csv(args.candidates)),
        lambdas=tuple(float(x) for x in _csv(args.lambdas)),
    )
    if args.json:
        print(json.dumps(res, indent=2, sort_keys=True, default=str))
    else:
        print(json.dumps({
            "ok": res.get("ok"),
            "n_llm_calls_made": res.get("n_llm_calls_made"),
            "by_horizon": {
                h: {
                    "best": b.get("best_full_sample"),
                    "loo": b.get("leave_one_anchor_out"),
                }
                for h, b in (res.get("by_horizon") or {}).items()
            },
        }, indent=2, sort_keys=True, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
