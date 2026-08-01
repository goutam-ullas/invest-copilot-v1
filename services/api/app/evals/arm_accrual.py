# app/evals/arm_accrual.py
"""Write ledger arm cells to `signal_forward_ledger`. GATED LLM SPEND.

WHY THIS EXISTS. The arm registry has pre-registered a primary comparison, a
multiplicity plan and a kill criterion since 2026-07-30, and the sampler could
already ask an arm for a judgement — but nothing ever wrote an arm's judgement to
the forward ledger. `arm_id` appeared in no ledger module. So the experiment was
fully specified and accruing nothing, and every day of that is a day added to a
horizon that already runs to 2027-07. This is the missing writer.

WHAT IT DOES NOT DO. It does not score, rank, size, or trade. It records what an
arm said, at an anchor, with the anchor sealed write-once, and stops. Scoring
happens later against realised returns, under the readout rule that was fixed
before any outcome existed.

THREE PROPERTIES IT HAS TO HAVE, each learned from a specific failure here:

  * FORWARD-ONLY. An anchor sealed after the fact is a backtest wearing a
    forward label. `forward_ledger.is_forward_anchor` decides, and a stale anchor
    is REFUSED rather than warned about.
  * ONE PACK PER SYMBOL, MANY ARMS. Arms judged on different bytes are not
    comparable, and the difference would silently absorb whichever evidence each
    arm happened to get. The pack is built once per symbol and reused — except
    for the blind family, which by design reads a pack with the anchor removed.
  * A DECLARED SIGNAL. How a reply becomes the one number the ledger scores is
    read from `PRE_REGISTRATION["signal_derivation"]`, not chosen here. With
    outcomes in hand, "ordinal_score" versus "ordinal_score + w*ev_asymmetry" is
    two chances at a result.

Never raises per symbol; returns {"ok": bool, ...}.
"""
from __future__ import annotations

import json
import logging
import os

from sqlalchemy import text

from ..db import get_engine
from . import arm_registry as ar
from . import forward_ledger as fl
from . import measurement_universe as mu

log = logging.getLogger(__name__)

MODEL_VERSION_PREFIX = "arm:"

# Written to `universe` on every row. The arms are pre-registered against the
# measurement universe, and a row that cannot say which universe it belongs to
# cannot be paired at readout.
ARM_UNIVERSE = mu.MEASUREMENT_UNIVERSE_ID


def model_version_for(arm_id: str) -> str:
    """The ledger tag for an arm. `forward_ledger.registered_arm_model` parses this
    prefix to publish the model the arm ACTUALLY ran, rather than the global
    CURRENT_LLM_MODEL constant — which would label every generation identically."""
    return f"{MODEL_VERSION_PREFIX}{arm_id}"


def derive_signal(arm_id: str, output: dict, kernel: dict | None) -> dict | None:
    """One reply -> {column, value, components}. None when it cannot be derived.

    Returns None rather than 0.0 on failure. A zero is a legitimate signal value
    (the arm judging a name fairly priced), so collapsing a failure into one makes
    a broken conversion indistinguishable from a neutral view — the missing-vs-zero
    confusion this ledger already has a regression test for.
    """
    spec = (ar.PRE_REGISTRATION.get("signal_derivation") or {}).get(
        (ar.ARMS.get(arm_id) or {}).get("family"))
    if not spec or not isinstance(output, dict):
        return None
    src, col = spec["source"], spec["column"]

    if src == "ordinal_score":
        v = output.get("ordinal_score")
        if v is None:
            return None
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        # The prompt specifies -2..2. A reply outside it is a spec violation, not a
        # strong opinion, and silently clipping it would hide that the arm stopped
        # answering the question asked.
        if not -2.0 <= v <= 2.0:
            return None
        return {"column": col, "value": v,
                "components": {"ordinal_score": v,
                               "ev_asymmetry": output.get("ev_asymmetry")}}

    if src == "ev_div":
        if not kernel or not kernel.get("spot"):
            return None
        if output.get("g_base") is None:
            return None
        try:
            from .assumption_formation import assumption_signals
            sig = assumption_signals(output, kernel)
        except Exception as e:
            log.warning("assumption_signals failed for %s: %s", arm_id, e)
            return None
        v = sig.get("ev_div")
        if v is None:
            return None
        return {"column": col, "value": float(v), "components": sig}

    return None


def _pack_for(conn, arm_id: str, symbol: str, anchor: str, cache: dict,
              region: str = "us") -> dict | None:
    """One pack per (symbol, pack_tier). Arms sharing a tier share bytes."""
    tier = (ar.ARMS.get(arm_id) or {}).get("pack_tier")
    key = (symbol, tier)
    if key in cache:
        return cache[key]
    from ..engines import quant_briefing as qb
    try:
        # region was hardcoded "us" here while accrue_anchor took a region
        # parameter -- latent, since mu:v1 is entirely US, but it would have
        # built US packs for a non-US anchor without complaint.
        pack = qb.build_pack(symbol, region, blind=(tier == "standard_blind"),
                             as_of=anchor, conn=conn)
    except Exception as e:
        log.warning("pack build failed %s@%s (%s): %s", symbol, anchor, tier, e)
        pack = None
    cache[key] = pack
    return pack


def accrue_anchor(*, anchor: str | None = None, symbols: list[str] | None = None,
                  arm_ids: list[str] | None = None, region: str = "us",
                  dry_run: bool = True, progress: str | None = None,
                  scope: str = "") -> dict:
    """Sample every arm on every symbol at `anchor` and write one ledger cell each.

    `dry_run` defaults TRUE. This spends money, and a spend path whose safe state
    is "go" is one typo from an unintended run.

    `scope` names the RUN, and each scope seals independently at the same anchor.
    Without it an exploratory run permanently burned a date: a 3-name smoke and the
    47-name real run were indistinguishable to the digest, so the second seal broke
    the first one's commitment and the anchor read `verified=False` forever, with
    nothing actually tampered with. Default "" is the plain production run; pass
    e.g. "smoke" for a test pass so it cannot poison the real one.
    """
    anchor = anchor or fl._today()
    arm_ids = list(arm_ids or ar.llm_arms())      # retired arms excluded by default
    syms = list(symbols or mu.members())

    est = ar.estimate_cost_usd(arm_ids, n_symbols=len(syms), calls_per_name=1)
    if dry_run:
        return {"ok": True, "dry_run": True, "anchor": anchor, "arms": arm_ids,
                "n_symbols": len(syms), "estimate": est, "scope": scope,
                "model_versions": [model_version_for(a) for a in arm_ids]}

    # A stale anchor is REFUSED, not warned about. Sealing one after the fact
    # produces a backtest carrying a forward label, and the label is the only
    # thing that makes the record worth anything.
    if not fl.is_forward_anchor(anchor, fl._today()):
        return {"ok": False, "anchor": anchor, "error": "anchor_not_forward",
                "detail": (f"anchor {anchor} is outside the "
                           f"{fl.FORWARD_SEAL_GRACE_DAYS}-day forward seal grace "
                           f"window; accruing it would label a backtest as forward")}

    ar.require_spend_authorization(arm_ids, n_symbols=len(syms), calls_per_name=1)

    from . import arm_sampler as smp
    from .assumption_formation import build_pit_kernel

    apply_fix = bool((ar.PRE_REGISTRATION.get("signal_derivation") or {})
                     .get("kernel_apply_fix", True))

    written = 0
    attempted = 0
    per_arm: dict[str, dict] = {a: {"written": 0, "no_signal": 0, "no_sample": 0}
                               for a in arm_ids}
    skipped: list[dict] = []
    eng = get_engine()
    with eng.connect() as conn:
        fl._ensure_table(conn)
        for sym in syms:
            pack_cache: dict = {}
            kernel = None
            try:
                kernel = build_pit_kernel(sym, conn, anchor, region=region,
                                          apply_fix=apply_fix)
            except Exception as e:
                log.warning("kernel failed %s@%s: %s", sym, anchor, e)
            if kernel is None:
                # Not fatal: the holistic arm needs no kernel. Recorded so a run
                # that quietly accrued only one family is visible as such.
                skipped.append({"symbol": sym, "reason": "no_pit_kernel"})

            # ONE inversion per symbol, not one per arm. It is deterministic, so
            # recomputing it per arm only cost time -- three inversions a name on a
            # CPU-throttled worker -- but it also meant the anchored arms could in
            # principle be shown bars computed at different moments.
            bar_anchored = _bar_text(conn, sym, region, "__anchored__", apply_fix)
            gap_meta = _consensus_gap(conn, sym, (kernel or {}).get("implied_5y_cagr"), anchor)
            for aid in arm_ids:
                attempted += 1
                try:
                    pack = _pack_for(conn, aid, sym, anchor, pack_cache, region)
                    if pack is None:
                        per_arm[aid]["no_sample"] += 1
                        continue
                    bar = ("(withheld)"
                           if (ar.ARMS.get(aid) or {}).get("family") == ar.FAMILY_BLIND
                           else bar_anchored)
                    out = smp.sample_arm(aid, symbol=sym, pack=pack, bar=bar,
                                         n_samples=1)
                    if not out:
                        per_arm[aid]["no_sample"] += 1
                        continue
                    sig = derive_signal(aid, out[0], kernel)
                    if sig is None:
                        per_arm[aid]["no_signal"] += 1
                        continue
                    _upsert(conn, symbol=sym, region=region, anchor=anchor,
                            arm_id=aid, kernel=kernel, sig=sig, output=out[0],
                            pack_sha=(pack or {}).get("pack_sha"), scope=scope,
                            gap_meta=gap_meta)
                    conn.commit()
                    written += 1
                    per_arm[aid]["written"] += 1
                    if progress and written % 10 == 0:
                        open(progress, "w").write(
                            f"anchor={anchor} written={written}/{attempted}")
                except Exception as e:
                    log.warning("accrue %s/%s@%s failed: %s", sym, aid, anchor, e)
                    try:
                        conn.rollback()
                    except Exception:
                        pass

        # Seal per arm — each model_version is its own record, and one digest
        # spanning several arms could not detect drift in a single one.
        seals = {}
        for aid in arm_ids:
            if per_arm[aid]["written"] <= 0:
                continue
            mv = model_version_for(aid)
            try:
                dig, n = fl._compute_signal_digest(conn, anchor, mv, scope)
                seals[aid] = fl._record_commitment(
                    conn, fl._COMMIT_LEDGER_SIGNAL, anchor, mv, scope, dig, n,
                    universe_id=mu.MEASUREMENT_UNIVERSE_ID,
                    universe_sha=getattr(mu, "universe_sha", lambda: None)(),
                    readout_rule=mu.READOUT_RULE)
            except Exception as e:
                log.warning("seal failed for %s@%s: %s", aid, anchor, e)

    return {"ok": True, "anchor": anchor, "arms": arm_ids, "attempted": attempted,
            "written": written, "per_arm": per_arm, "scope": scope,
            "registration_sha": ar.registration_sha(),
            "skipped": skipped[:50], "n_skipped": len(skipped),
            "seals": {k: {"digest": (v or {}).get("committed_digest"),
                          "first_seal": (v or {}).get("first_seal"),
                          "verified": (v or {}).get("verified")}
                      for k, v in seals.items()}}


def _consensus_gap(conn, symbol: str, implied: float | None,
                   anchor: str | None = None) -> dict | None:
    """implied 5y CAGR minus sell-side consensus revenue growth, at the anchor.

    Recorded on every cell so the PRE-DECLARED bar-quality stratification is
    computable later without re-deriving the kernel — impossible after any kernel
    change, since `implied_expectations` holds no rows.

    Consensus is a legitimate YARDSTICK even though it is NOT a legitimate PRIOR:
    measuring against the street is fine, being anchored to it is not.

    THREE DEFECTS FIXED HERE, all measured on prod (n=103, 65,432 annual rows):

    1. VINTAGE MIXING. `consensus_estimates` stores estimate SNAPSHOTS — hundreds
       of rows per symbol, many sharing a `period_end` with different `fetched_at`.
       Ordering by period_end alone picks an ARBITRARY vintage at each end, so the
       CAGR was computed between two estimates made at different times. Same defect
       class already recorded against the growth priors (68% of symbol-concept
       triples multi-vintage). Now one row per period_end, latest vintage AS OF the
       anchor — which also keeps it point-in-time rather than using estimates that
       did not exist yet.
    2. PAST PERIODS IN A FORWARD RATE. 25 of 103 symbols carry period_ends at or
       before the anchor, so the growth base was partly historical. Forward only.
    3. UNPINNED HORIZON. The span was whatever the data happened to cover. Now a
       FIXED first→last forward window, and the span is still recorded so a reader
       can check rather than trust.

    CORRECTION to an earlier claim in this workstream: spans were asserted to vary
    1-4 years. Measured, 98 of 103 span 4 years — the horizon is nearly uniform, so
    the real defect was vintage mixing, not horizon heterogeneity. The 4y-vs-5y
    mismatch against the implied CAGR is genuine but consistent, and therefore a
    level offset rather than the per-name noise it was described as.
    """
    if implied is None:
        return None
    try:
        from datetime import date, datetime

        def _d(x):
            if isinstance(x, datetime):
                return x.date()
            if isinstance(x, date):
                return x
            return datetime.strptime(str(x)[:10], "%Y-%m-%d").date()

        as_of_d = _d(anchor) if anchor else datetime.utcnow().date()
        # period_end is TEXT in Postgres, so it must be compared to an ISO STRING.
        # Passing a date object raises (text vs date), and the broad `except` below
        # turned that into a silent None for every name -- two A/B rounds reported
        # "0 results" with no error before this was found. ISO-8601 sorts
        # lexicographically, so a string comparison is correct here, not a hack.
        as_of = as_of_d.isoformat()
        # One row per period_end: the latest vintage KNOWN AT the anchor.
        rows = conn.execute(text("""
            SELECT DISTINCT ON (period_end) period_end, rev_est_mean, fetched_at
            FROM consensus_estimates
            WHERE symbol = :s AND period_type = 'annual' AND rev_est_mean > 0
              AND period_end > :as_of
              -- DATE() on both sides. Comparing a TIMESTAMP fetched_at against a
              -- DATE anchor treats the anchor as midnight, so every row fetched
              -- during the anchor day is excluded -- which returned zero rows for
              -- all 88 names on the first attempt. A vintage cutoff that silently
              -- empties the result is worse than no cutoff.
              AND (fetched_at IS NULL OR DATE(fetched_at) <= :cut)
            ORDER BY period_end, fetched_at DESC NULLS LAST
        """), {"s": symbol, "as_of": as_of, "cut": as_of}).fetchall()
        if len(rows) < 2:
            return None
        d0, r0 = _d(rows[0][0]), float(rows[0][1])
        d1, r1 = _d(rows[-1][0]), float(rows[-1][1])
        yrs = (d1 - d0).days / 365.25
        if yrs < 0.9 or r0 <= 0:
            return None
        cg = (r1 / r0) ** (1 / yrs) - 1
        return {"consensus_rev_cagr": round(cg, 6),
                "consensus_span_years": round(yrs, 2),
                "consensus_n_periods": len(rows),
                "consensus_first_period": d0.isoformat(),
                "consensus_last_period": d1.isoformat(),
                "consensus_vintage_pinned": True,
                "implied_minus_consensus": round(float(implied) - cg, 6),
                "bar_well_behaved": abs(float(implied) - cg) < 0.05}
    except Exception as e:
        # LOG it. A bare swallow here reported "no consensus data" for every name
        # while the real fault was a type mismatch in the query -- indistinguishable
        # from a genuine data gap, and it cost two measurement rounds.
        log.warning("_consensus_gap(%s) failed: %s", symbol, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _bar_text(conn, symbol: str, region: str, arm_id: str, apply_fix: bool) -> str:
    """The implied-expectations line shown to anchored arms.

    The BLIND family must never receive it — withholding the anchor is the entire
    architecture under test, and its prompt has no {bar} slot to fill. Returning a
    placeholder here rather than the real bar keeps a future prompt edit from
    silently re-anchoring the one arm designed not to be.
    """
    if (ar.ARMS.get(arm_id) or {}).get("family") == ar.FAMILY_BLIND:
        return "(withheld)"
    try:
        from ..engines.expectations import expectations_inversion as xinv
        inv = xinv.invert_expectations(symbol, region, conn, apply_fix=apply_fix)
        if isinstance(inv, dict) and inv.get("invertible"):
            g = (inv.get("implied") or {}).get("implied_5y_cagr")
            if g is not None:
                return f"implied 5y revenue CAGR {float(g):.1%}"
    except Exception:
        pass
    return "(not invertible for this name)"


def _upsert(conn, *, symbol: str, region: str, anchor: str, arm_id: str,
            kernel: dict | None, sig: dict, output: dict,
            pack_sha: str | None, scope: str = "",
            gap_meta: dict | None = None) -> None:
    mv = model_version_for(arm_id)
    col = sig["column"]
    # Column name comes from the sealed registration, never from a caller. Checked
    # against the real table so a typo cannot become an SQL injection point or a
    # silently-dropped write.
    allowed = {v["column"] for k, v in
               (ar.PRE_REGISTRATION.get("signal_derivation") or {}).items()
               if isinstance(v, dict) and "column" in v}
    if col not in allowed:
        raise ValueError(f"signal column {col!r} is not a declared derivation target")

    row = {
        "sym": symbol, "reg": region, "anc": anchor, "mv": mv, "uni": ARM_UNIVERSE,
        "scope": scope or "",
        "spot": (kernel or {}).get("spot"),
        "ic5": (kernel or {}).get("implied_5y_cagr"),
        "tm": output.get("terminal_margin") if isinstance(output, dict) else None,
        "wacc": (kernel or {}).get("wacc"),
        "sigval": sig["value"],
        "pj": json.dumps({"arm_id": arm_id, "output": output,
                          "components": sig.get("components"),
                          "pack_sha": pack_sha,
                          # WHICH KERNEL priced this cell. apply_fix=True alone
                          # does not identify it -- four independent channels do --
                          # so without this a later kernel change makes old and new
                          # cells incomparable while both cite the same registration.
                          "kernel": ar.kernel_fingerprint(),
                          # Bar quality at the anchor — the covariate the
                          # pre-declared stratified secondary splits on.
                          "bar_quality": gap_meta,
                          "registration_sha": ar.registration_sha()}, default=str),
    }
    try:
        row["tm"] = float(row["tm"]) if row["tm"] is not None else None
    except (TypeError, ValueError):
        row["tm"] = None

    # DELETE is SCOPE-QUALIFIED. Without the scope predicate this would delete the
    # sealed row of a different run for the same symbol — silently destroying
    # committed evidence to make room for a re-run.
    conn.execute(text("DELETE FROM signal_forward_ledger WHERE symbol=:sym AND "
                      "region=:reg AND anchor_date=:anc AND model_version=:mv "
                      "AND COALESCE(scope,'')=:scope"), row)
    pj_expr = ":pj" if conn.engine.dialect.name == "sqlite" else "CAST(:pj AS JSONB)"
    conn.execute(text(f"""
        INSERT INTO signal_forward_ledger
          (symbol, region, anchor_date, model_version, universe, spot,
           implied_5y_cagr, terminal_margin, wacc, {col}, packet_json, scope)
        VALUES (:sym,:reg,:anc,:mv,:uni,:spot,:ic5,:tm,:wacc,:sigval,{pj_expr},:scope)
    """), row)


def coverage(anchor: str | None = None, scope: str | None = None) -> dict:
    """What each arm has accrued at an anchor. Read-only; costs nothing.

    `scope=None` counts EVERY scope, so a coverage read cannot report a run as
    empty just because it landed under a different one."""
    anchor = anchor or fl._today()
    out: dict = {"anchor": anchor, "scope": scope, "arms": {}}
    try:
        with get_engine().connect() as conn:
            for aid in ar.llm_arms(include_retired=True):
                mv = model_version_for(aid)
                q = ("SELECT COUNT(*) FROM signal_forward_ledger "
                     "WHERE anchor_date=:a AND model_version=:mv")
                p = {"a": anchor, "mv": mv}
                if scope is not None:
                    q += " AND COALESCE(scope,'')=:sc"; p["sc"] = scope
                n = conn.execute(text(q), p).scalar() or 0
                out["arms"][aid] = {"model_version": mv, "n_cells": int(n),
                                    "retired": ar.ARMS[aid].get("role") == "retired",
                                    "model": ar.ARMS[aid]["model"]}
        out["ok"] = True
    except Exception as e:
        out["ok"] = False
        out["error"] = str(e)
    return out
