"""Monthly forward-ledger + paper-book accrual (the A1 prop-book cadence).

One command that grows the live track record by one anchor:
  1. persist a fresh ensemble snapshot for each arm (gpt-4o v1 + Claude-Opus frontier) — GATED LLM spend,
  2. settle any signal anchors that have matured to the 365d horizon (free),
  3. construct + persist the paper book for each arm x {ls, long_only} from the just-written components (free),
  4. settle any book positions that have matured (free).

Leak-proof by construction: the 365d return is unrealized at seal time. NEVER places a trade or moves money.

Run via the cost-guarded wrapper `scripts/monthly_forward_book_run.sh --go` (which is what enforces the spend
gate). Direct invocation is for the scheduled task / manual pilots:

    python scripts/run_monthly_forward_book.py --smoke               # ~4 names, ~$1, validates the pipeline
    python scripts/run_monthly_forward_book.py --max-names 320        # ~150 persisted, ~$40 both arms
    python scripts/run_monthly_forward_book.py --arms gpt4o --max-names 320   # cheap arm only (~$8)
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
import os


def _ensure_env() -> None:
    """Load NEON/API keys from a repo .env ONLY if not already set — MUST run before importing app.core.config
    (settings caches NEON_CONN_STR at class-definition time). No-op on Fly / a configured shell."""
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def _equity_anchor_for_utc_day(today) -> str:
    if today.day >= 2:
        return f"{today.year}-{today.month:02d}-02"
    previous_month = today.replace(day=1) - timedelta(days=1)
    return f"{previous_month.year}-{previous_month.month:02d}-02"


def main() -> None:
    ap = argparse.ArgumentParser(description="Monthly forward-ledger + paper-book accrual.")
    ap.add_argument("--max-names", type=int, default=320,
                    help="candidate cap per snapshot (~45-50%% persist after invertibility/evidence filters; "
                         "320 targets ~150 persisted)")
    ap.add_argument("--smoke", action="store_true", help="tiny validation run (~4 names, ~$1)")
    ap.add_argument("--arms", default="both", choices=["both", "gpt4o", "opus"])
    args = ap.parse_args()

    _ensure_env()

    # Keep pod INSTRUMENT prices fresh (sector/country/vol ETFs — yfinance-sourced, NOT in the Polygon pipeline;
    # prod scheduler is off) so the deterministic ETF pods can seal at the CURRENT month. Best-effort — never
    # blocks the cadence. (Futures @SYM have their own scripts/backfill_futures.py.)
    try:
        from scripts.refresh_pod_instruments import refresh as _refresh_pod_prices
        _rp = _refresh_pod_prices()
        print("REFRESH_PODS " + json.dumps({k: _rp.get(k) for k in ("ok", "n_instruments", "total_rows", "error")}),
              flush=True)
    except Exception as _e:
        print("REFRESH_PODS skipped: " + str(_e), flush=True)

    from app.evals import forward_ledger as fl

    max_names = 4 if args.smoke else args.max_names
    arms = []
    if args.arms in ("both", "gpt4o"):
        arms.append(("openai/gpt-4o", fl.LEDGER_MODEL_VERSION))
    if args.arms in ("both", "opus"):
        arms.append(("claude-opus-4-8", fl.FRONTIER_LEDGER_MODEL_VERSION))

    out: dict = {"max_names": max_names, "smoke": args.smoke, "snapshots": [], "books": []}

    for rm, mv in arms:
        r = fl.persist_forward_snapshot(max_names=max_names, reasoning_model=rm, model_version=mv)
        rec = {"arm": mv, "reasoning_model": rm,
               **{k: r.get(k) for k in ("ok", "anchor", "attempted", "persisted", "error")}}
        out["snapshots"].append(rec)
        print("SNAPSHOT " + json.dumps(rec, default=str), flush=True)

    out["settle"] = fl.settle()
    print("SETTLE " + json.dumps(out["settle"], default=str), flush=True)

    # Construct + persist the FUND SUITE for every arm (free — reconstructs from the just-written components).
    from app.evals import fund_specs as fs
    from app.evals import combined_book as cb
    for rm, mv in arms:
        for spec in fs.FUNDS:
            b = fl.persist_fund_snapshot(model_version=mv, spec=spec)
            rec = {"arm": mv, "fund": spec.label,
                   **{k: b.get(k) for k in ("ok", "anchor", "n_positions", "error")}}
            out["books"].append(rec)
            print("BOOK " + json.dumps(rec, default=str), flush=True)
        # the multi-strat capstone — equal-capital pod aggregation (sealed like the funds, its own live track).
        cbk = cb.persist_combined_book(model_version=mv, pods=cb.DEFAULT_PODS)
        rec = {"arm": mv, "fund": "combined",
               **{k: cbk.get(k) for k in ("ok", "anchor", "n_positions", "error")}}
        out["books"].append(rec)
        print("BOOK " + json.dumps(rec, default=str), flush=True)

    # DETERMINISTIC pods (arm-independent, own model_version) — persist ONCE at the funds' anchor so the
    # cross-model-version multistrat merge can align them. EACH pod also accrues its OWN sealed forward track,
    # whether or not it is admitted to the combined book (admission is a corr/crisis-hedge decision, not a
    # reason to stop tracking a pod). The equity hedges (rating_drift/forensic) are tracked here; whether they
    # join the multistrat is governed by default_multistrat_specs (the admitted set).
    from app.evals import event_pod as evp
    from app.evals import rotation_pod as rp
    from app.evals import trend_pod as tp
    from app.evals import carry_pod as cp
    from app.evals import revision_pod as rv
    from app.evals import forensic_pod as frp
    from app.evals import insider_pod as ip
    from app.evals import assumption_pod as apd
    from app.evals import futures_pod as fp          # E7/10x-plan 2A — futures TSMOM (upgrades trend)
    from app.evals import tailhedge_pod as th        # E7-3 — VIXM crisis-hedge sleeve
    from app.evals import options_pod as op          # E4-4 — options-flow positioning
    from app.evals import universe_breadth as ub     # E6-2/E7-2 — high-capacity deterministic book
    from app.evals import qv_pod as qp                # deterministic QV equity book — separate track + MV-multistrat leg
    from app.evals import country_rotation_pod as crp # 1G — cross-country ETF rotation (crisis-hedge diversifier)
    from app.evals import cot_pod as ctp              # breadth Tier-1 #1 — COT positioning (fade crowded specs)
    from app.evals import credit_pod as cdp           # breadth Tier-1 #2 — IG credit carry (LQD-vs-IEF, Baa spread)
    from app.evals import fx_carry_pod as fxp          # breadth — G10 FX carry (new asset class; DEX+rate panel)
    from app.evals import merger_pod as mgp            # 2C — merger-arb (deal-completion premium; rescued 2026-07-28)
    from app.evals import macro_revision_pod as mrev   # P6-B — revision-reactive cross-asset sleeve (WEO vintages)
    book_anchor = next((b.get("anchor") for b in out["books"] if b.get("anchor")), None)
    # Every pod persists its OWN sealed track (deterministic pods + the LLM assumption pod). insider no-ops until
    # the Form-4 crawl runs; assumption reads existing packets (no LLM). All return {ok:False} gracefully on no-data.
    pod_persisters = [
        ("event_pead", evp.EVENT_POD_MODEL_VERSION, evp.EVENT_POD_HORIZON_DAYS,
         lambda a: evp.persist_event_book(anchor=a)),
        ("macro_rotation", rp.ROTATION_MODEL_VERSION, rp.ROTATION_HORIZON_DAYS,
         lambda a: rp.persist_rotation_book(anchor=a)),
        ("trend_tsmom", tp.TREND_MODEL_VERSION, tp.TREND_HORIZON_DAYS,
         lambda a: tp.persist_trend_book(anchor=a)),
        ("carry_curve", cp.CARRY_MODEL_VERSION, cp.CARRY_HORIZON_DAYS,
         lambda a: cp.persist_carry_book(anchor=a)),
        ("rating_drift", rv.REVISION_MODEL_VERSION, rv.REVISION_HORIZON_DAYS,
         lambda a: rv.persist_revision_book(anchor=a)),
        ("forensic_quality", frp.FORENSIC_MODEL_VERSION, frp.FORENSIC_HORIZON_DAYS,
         lambda a: frp.persist_forensic_book(anchor=a)),
        ("insider_flow", ip.INSIDER_MODEL_VERSION, ip.INSIDER_HORIZON_DAYS,
         lambda a: ip.persist_insider_book(anchor=a)),
        ("assumption_value_gap", apd.ASSUMPTION_MODEL_VERSION, apd.ASSUMPTION_HORIZON_DAYS,
         lambda a: apd.persist_assumption_book(anchor=a)),
        # E7/10x-plan — the four previously-orphaned books (hand-seeded at one anchor; now accumulate each run):
        ("futures_tsmom", fp.FUTURES_MODEL_VERSION, fp.FUTURES_HORIZON_DAYS,
         lambda a: fp.persist_futures_book(anchor=a)),
        ("long_vol_tail_mt", th.TAIL_MT_MODEL_VERSION, th.TAIL_HORIZON_DAYS,
         lambda a: th.persist_tail_book(anchor=a)),           # defaults to mid-term VIXM
        ("options_flow", op.OPTIONS_MODEL_VERSION, op.OPTIONS_HORIZON_DAYS,
         lambda a: op.persist_options_book(anchor=a)),
        ("univ_breadth_lo", ub.UNIV_MODEL_VERSION, 90,
         lambda a: ub.persist_universe_book(anchor=a)),       # long-only, N=1000
        # DETERMINISTIC QV factor book — sealed SEPARATELY from the LLM neutral_ls so the forward ledger can
        # answer "is the LLM equity book worth its cost vs a free factor book?" (its own qv_factor:v1 track).
        ("qv_factor", qp.QV_MODEL_VERSION, qp.QV_HORIZON_DAYS,
         lambda a: qp.persist_qv_book(anchor=a)),
        # v2 (QV + net-share-issuance seat) — sealed as a PARALLEL track each cadence so the forward ledger can
        # arbitrate v1 vs v2 before any swap of the live multistrat equity leg (Lever-2, commit cae47a91).
        ("qv_factor_v2", qp.QV2_MODEL_VERSION, qp.QV_HORIZON_DAYS,
         lambda a: qp.persist_qv2_book(anchor=a)),
        # 1G — country/regional-equity rotation (crisis-hedge diversifier; corr +0.065 to the US-sector pod, not
        # redundant). Flat in a credit crisis (guard reused from rotation_pod).
        ("country_rotation", crp.COUNTRY_MODEL_VERSION, crp.COUNTRY_HORIZON_DAYS,
         lambda a: crp.persist_country_book(anchor=a)),
        # breadth Tier-1 #1 — COT positioning (fade crowded-spec extremes on 14 futures; admitted 2026-07-28).
        ("cot_positioning", ctp.COT_MODEL_VERSION, ctp.COT_HORIZON_DAYS,
         lambda a: ctp.persist_cot_book(anchor=a)),
        # breadth Tier-1 #2 — IG credit carry (LQD-vs-IEF duration-hedged, Baa spread level-z; admitted 2026-07-28).
        ("credit_carry", cdp.CREDIT_MODEL_VERSION, cdp.CREDIT_HORIZON_DAYS,
         lambda a: cdp.persist_credit_book(anchor=a)),
        # breadth — G10 FX carry (LS top/bottom-3 by rate differential; admitted 2026-07-28). Seals FX_<CCY>
        # pseudo-symbols as a dated commitment; live settlement pending a DEX-based FX return hook in the ledger.
        ("fx_carry", fxp.FX_MODEL_VERSION, fxp.FX_HORIZON_DAYS,
         lambda a: fxp.persist_fx_book(anchor=a)),
        # 2C — merger-arb (deal-completion premium; admitted, rescued from an orphaned branch 2026-07-28). Reads the
        # merger_arb_deals snapshot (EDGAR cash deals 2001+); re-crawl periodically so the snapshot doesn't decay.
        ("merger_arb", mgp.MERGER_MODEL_VERSION, mgp.MERGER_HORIZON_DAYS,
         lambda a: mgp.persist_merger_book(anchor=a)),
        # P6-B — revision-reactive cross-asset sleeve (CANDIDATE-ADMIT per
        # result-macro-revision-pod-v1). Seals its OWN forward track only; NOT
        # in the multistrat roster (fair-weather delta + operational evidence
        # pack pending as a separate declaration).
        ("macro_revision", mrev.MACRO_REVISION_MODEL_VERSION, mrev.MACRO_REVISION_HORIZON_DAYS,
         lambda a: mrev.persist_revision_book(anchor=a)),
    ]
    for label, mv, _hz, fn in pod_persisters:
        r = fn(book_anchor)
        out["books"].append({"arm": mv, "fund": label,
                             **{k: r.get(k) for k in ("ok", "anchor", "n_positions", "flat", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)

    # The MULTI-STRAT DUAL-TRACK: equal-capital + PIT risk-parity, over the ADMITTED pods only
    # (default_multistrat_specs = the admitted set; admission by pod_admission on measured correlation/crisis-hedge).
    # Both schemes are sealed as parallel tracks so the forward ledger picks the winner. FRESH anchor each run —
    # never retrofit a sealed anchor with a changed composition (that trips the write-once seal).
    if book_anchor:
        specs = cb.default_multistrat_specs()
        print("MULTISTRAT_ADMITTED " + json.dumps([f"{mv}/{bt}" for mv, bt in specs]), flush=True)
        # Canonical 3-pod dual-track book_types (multistrat_ec / multistrat_rp), consistent across all anchors.
        # The legacy 2-pod 'multistrat' (sealed 2026-07-24, pre-trend) is frozen history, not written here.
        ec = cb.persist_multistrat_book(book_anchor, pod_specs=specs, label="multistrat_ec")
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_ec",
                             **{k: ec.get(k) for k in ("ok", "anchor", "n_positions", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
        rpk = cb.persist_multistrat_riskparity(book_anchor, pod_specs=specs)
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_rp",
                             **{k: rpk.get(k) for k in ("ok", "anchor", "n_positions", "leverage",
                                                        "derisk_factor", "crisis", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)

        # FULLY-DETERMINISTIC multistrat (QV factor equity leg + 4 deterministic pods) — needs NO LLM arm, so it
        # seals FREE every run. Dual EC vs MV tracks so the forward ledger arbitrates equal-capital vs the
        # walk-forward-validated edge-weighting (mean-variance) live. All-deterministic legs => MV can PIT-estimate
        # every pod's edge (impossible with the LLM neutral_ls leg, which has no net series).
        det = cb.deterministic_multistrat_specs()
        print("MULTISTRAT_DETERMINISTIC " + json.dumps([f"{mv}/{bt}" for mv, bt in det]), flush=True)
        dec = cb.persist_multistrat_book(book_anchor, pod_specs=det, label="multistrat_det_ec")
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_det_ec",
                             **{k: dec.get(k) for k in ("ok", "anchor", "n_positions", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
        dmv = cb.persist_multistrat_mv(book_anchor, pod_specs=det)
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_mv",
                             **{k: dmv.get(k) for k in ("ok", "anchor", "n_positions", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
        # CONCENTRATION-FLOORED mean-var: pins the equity leg at a floor and edge-weights the rest. Fixes the
        # score-proportional dilution that made adding proven pods LOOK like it degraded OOS Sharpe (9-pod
        # score-prop ~1.01 vs floored ~1.54). Fourth allocator track for the ledger to arbitrate.
        dmvf = cb.persist_multistrat_mvf(book_anchor, pod_specs=det)
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_mvf",
                             **{k: dmvf.get(k) for k in ("ok", "anchor", "n_positions", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
        # VOL-TARGETED floored-MV — the investable-PRODUCT track: the best Sharpe allocator scaled (notional/gross,
        # PIT vol-target, retail-2x cap) so the ~3%-vol book delivers a competitive absolute RETURN. 5th allocator.
        dvt = cb.persist_multistrat_mvf_vt(book_anchor, pod_specs=det)
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_mvf_vt",
                             **{k: dvt.get(k) for k in ("ok", "anchor", "n_positions", "leverage", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
        # Phase 6-A: the macro-aware sizing track (book:v1-mo, prereg-macro-overlay-v1.md) —
        # mvf_vt + crisis/drawdown de-risk + fragile-trio scalar + inflation-state vol uplift.
        dmo = cb.persist_multistrat_mvf_mo(book_anchor, pod_specs=det)
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_mvf_mo",
                             **{k: dmo.get(k) for k in ("ok", "anchor", "n_positions", "leverage", "error")},
                             "macro_overlay": dmo.get("macro_overlay")})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
        # 1A-b: equal-capital + mechanical per-pod DRAWDOWN STOPS — the parallel track that tests whether stops
        # rescue equal-capital (the worst OOS scheme). MV already self-de-risks, so stops matter most for EC.
        dds = cb.persist_multistrat_book(book_anchor, pod_specs=det, label="multistrat_det_ec_ds", drawdown_stops=True)
        out["books"].append({"arm": "combined_multistrat:v1", "fund": "multistrat_det_ec_ds",
                             **{k: dds.get(k) for k in ("ok", "anchor", "n_positions", "error")}})
        print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)

    # Settle each DETERMINISTIC pod at its OWN horizon FIRST (90d for the fast pods, ~252d for forensic), so the
    # 365d default pass below doesn't mis-settle a matured pod at the wrong horizon.
    out["settle_pods"] = {}
    for label, mv, hz, _fn in pod_persisters:
        out["settle_pods"][label] = fl.settle_book(horizon=hz, model_version=mv)
    print("SETTLE_PODS " + json.dumps(out["settle_pods"], default=str), flush=True)
    # Then the 365d books: the LLM funds, the within-arm combined, and the cross-arm multistrat merges (equity
    # legs dominate the horizon; ETF legs price via the market_price_daily fallback in _fwd_return_any).
    out["settle_book"] = fl.settle_book()
    print("SETTLE_BOOK " + json.dumps(out["settle_book"], default=str), flush=True)

    # FORWARD paper VOL-RISK-PREMIUM track ($0) — seal the current cycle's delta-neutral short strangle + settle
    # any matured cycle. Keeps the options question open at zero cost, accumulating a clean cross-regime VRP read
    # (the standalone verdict was under-powered, not settled). Best-effort: the seal needs the S3 flat files
    # (worker-only creds), so it no-ops gracefully off-worker. NEVER trades.
    try:
        from app.evals import options_vrp_track as vrp
        out["vrp_seal"] = vrp.seal_month()
        out["vrp_settle"] = vrp.settle()
        print("VRP " + json.dumps({"seal": out["vrp_seal"], "settle": out["vrp_settle"]}, default=str), flush=True)
    except Exception as e:
        print("VRP skipped: " + str(e), flush=True)

    # ---- THE EQUITY ARBITRATION TRACKS ---------------------------------------------------------
    # Three constructions of the SAME QV signal, judged PAIRWISE against the incumbent
    # (prereg-forward-arm-c-v1.md, prereg-forward-exclusion-v1.md). They must seal on the SAME
    # anchor as each other, on the YYYY-MM-02 grid the backtest measured, or the comparison has no
    # overlapping anchors to compare. They were NOT wired here when first sealed: each had exactly
    # ONE anchor and would never have accrued a second, which would have made every decision rule in
    # those registrations unreachable while looking like evidence was being gathered.
    # The anchor is the GRID date, not the run date. Guard against sealing a future-dated anchor:
    # run on the 1st and the current month's 2nd has not happened yet, so fall back to last month's.
    # This is what makes a DAILY cadence safe — the seal is write-once, so every run after the first
    # success in a month is a no-op, and a missed day costs nothing.
    eq_anchor = _equity_anchor_for_utc_day(datetime.now(timezone.utc).date())
    out["equity_tracks"] = []
    for label, fn in (("qv_active_lo", qp.persist_qv_active_book),
                      ("qv_calib_lo", qp.persist_calibrated_active_book),
                      ("qv_excl_lo", qp.persist_exclusion_active_book)):
        try:
            r = fn(eq_anchor)
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "error": str(e)[:200]}
        out["equity_tracks"].append({"track": label, "anchor": eq_anchor,
                                     **{k: r.get(k) for k in ("ok", "n_positions", "first_seal",
                                                              "commitment_digest", "error")}})
        print("EQTRACK " + json.dumps(out["equity_tracks"][-1], default=str), flush=True)

    # ---- DAILY MARKS — the control instrument (monitoring only, never touches a seal) -----------
    try:
        from app.evals.daily_marks import mark_all
        out["marks"] = {k: v for k, v in mark_all().items() if k != "detail"}
        print("MARKS " + json.dumps(out["marks"], default=str), flush=True)
    except Exception as e:  # noqa: BLE001
        print("MARKS skipped: " + str(e), flush=True)

    persisted = sum(int(s.get("persisted") or 0) for s in out["snapshots"])
    books_ok = sum(1 for b in out["books"] if b.get("ok"))
    print("SUMMARY " + json.dumps({
        "arms": [s["arm"] for s in out["snapshots"]],
        "names_persisted_total": persisted,
        "books_persisted": books_ok,
        "signal_settled": (out["settle"] or {}).get("horizon"),
        "book_settled": (out["settle_book"] or {}).get("settled"),
        "equity_tracks_sealed": sum(1 for t in out.get("equity_tracks", []) if t.get("ok")),
        "marks": (out.get("marks") or {}).get("marked"),
    }, default=str), flush=True)


if __name__ == "__main__":
    main()
