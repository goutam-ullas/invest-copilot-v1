# app/evals/forward_ledger.py
"""Track 1 FORWARD LEDGER — the live arbiter for the single-regime, forward-only combined architecture.

WHY (drifting-swimming-hopcroft "COMBINED 2-LAYER ARCHITECTURE"): the assumption-formation LLM overlay (af)
+ the base 1B are validated on the 2024-25 cutoff-clean grid — orthogonal to the FULL deterministic spine
(QV + momentum + Layer-A) at ~0.10 IC — but single-regime, so DURABILITY IS FORWARD-ONLY. The designated
arbiter is not more backtest bites (p-hacking) but a live ledger: persist the PREDICTION components NOW,
score them at 365d as the anchors mature over 2026-27.

DESIGN (confirmed with founder 2026-07-22):
  - Persist ALL COMPONENTS per (symbol, anchor) — QV(value,quality) + momentum + Layer-A (deterministic spine) AND
    1B + af_ev/af_base/af_convex (LLM overlay) + the implied bar + spot + the LLM assumption packet. lambda is
    NEVER baked in -> any blend/weighting can be scored forward as the regime evolves.
  - Universe = easy_games (the same under-covered mid-cap $1-15B invertible cohort the backtest used) -> the
    forward result is directly comparable to the backtest.
  - Generator = the SAME cutoff-clean GPT-4o (gpt-4o-2024-08-06) path as the backtest, for consistency. The
    forward ledger is LEAK-PROOF BY CONSTRUCTION: at anchor=today the 365d return is genuinely unrealized, so
    no model (any cutoff) can leak it. Using the same model keeps the forward test a faithful continuation.

Self-bootstrapping research table (no formal migration — worker-side research artifact; the prod scheduler is
OFF so this runs manually/worker-loop). Never raises to the caller.

    python -m app.evals.forward_ledger snapshot          # persist today's prediction snapshot (GATED LLM spend)
    python -m app.evals.forward_ledger score             # score matured (>=365d) anchors (free)
    python -m app.evals.forward_ledger status            # ledger coverage summary (free)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from . import alpha_phase_a as pa
from . import assumption_formation as af
from . import easy_games_universe as eg
from . import evidence_pack as ep
from . import measurement_universe as mu
from . import variant_expectations as ve

# The pre-registered primary readout, sealed with every commitment so it cannot be
# swapped after an outcome is known (see measurement_universe.READOUT_RULE).
_MU_READOUT_RULE = mu.READOUT_RULE

log = logging.getLogger(__name__)

LEDGER_MODEL_VERSION = "assumption_formation_ledger:v1"
FRONTIER_LEDGER_MODEL_VERSION = "assumption_formation_ledger:frontier_v1"  # parallel arm, Claude Opus reasoning
DEFAULT_UNIVERSE = "easy_games"

# ===========================================================================
# HONESTY GUARDS (Track-Along) — two load-bearing filters the whole public
# credibility of the record depends on. Both are reusable so EVERY surface
# (this module, the /track-record route, the public page) applies them
# identically. See services/api/docs/track-along-product-design.md §3–§4.
# ===========================================================================

# (1) FORWARD-vs-BACKTEST guard. The write-once seal proves "untampered since
# commit" — NOT "committed before the outcome existed." An anchor is genuinely
# FORWARD only if its seal was captured at (or within a short grace of) the
# anchor date, i.e. before the 365d return could be known. A seal captured long
# after the anchor is a BACKTEST anchor: the outcome may already have existed at
# seal time, so it must NEVER count as forward validation. (Real example: the one
# "settled" book, assumption_value_gap:v1 @2025-01-02 printing -6.04%, was sealed
# 2026-07-25 — 569 days late — a backtest anchor, not a forward result.)
FORWARD_SEAL_GRACE_DAYS = int(os.getenv("FORWARD_SEAL_GRACE_DAYS", "7"))


def anchor_provenance(
    anchor_date,
    committed_at,
    *,
    grace_days: int = FORWARD_SEAL_GRACE_DAYS,
    timestamp_verified: bool = False,
) -> str:
    """Classify a sealed anchor by the TIMING of its write-once seal:
      'forward'    — externally timestamped at/near the anchor → genuine forward prediction.
      'backtest'   — sealed materially after the anchor → outcome may have been known at seal; NOT forward.
      'unverified' — committed_at unknown (legacy pre-commitment anchor) → cannot prove forward → excluded
                     from forward performance (treated like backtest for the forward/perf split).
    Never raises."""
    # Database-only timestamps are not proof of when a seal existed and cannot
    # elevate a timely-looking record from unverified to forward.
    if not committed_at:
        return "unverified"
    try:
        ad = datetime.fromisoformat(str(anchor_date)[:10]).date()
        parsed = datetime.fromisoformat(str(committed_at).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "unverified"
        cd = parsed.astimezone(timezone.utc).date()
    except Exception:
        return "unverified"
    if (cd - ad).days > grace_days:
        return "backtest"
    return "forward" if timestamp_verified is True else "unverified"


def is_forward_anchor(
    anchor_date,
    committed_at,
    *,
    grace_days: int = FORWARD_SEAL_GRACE_DAYS,
    timestamp_verified: bool = False,
) -> bool:
    """True only when the anchor counts as genuine forward validation (see anchor_provenance)."""
    return anchor_provenance(
        anchor_date,
        committed_at,
        grace_days=grace_days,
        timestamp_verified=timestamp_verified,
    ) == "forward"


# (2) CURRENT-LLM-ONLY filter. The public LLM track must reflect the CURRENT
# production frontier LLM, never a dated backtest/capability-ladder model. The
# assumption-formation arm has TWO reasoning models: gpt-4o-2024-08-06 (dated,
# chosen only to match the backtest) and claude-opus-4-8 (the current frontier).
# We publish ONLY the current-LLM arm as a live LLM pod; dated-model arms are
# labeled 'llm_dated' and shown only as archival backtest, never as forward
# validation. Deterministic pods (factor/price/flow) use no LLM at all and are
# unaffected. Ambiguity resolves toward EXCLUSION (safer/more honest).
CURRENT_LLM_MODEL = os.getenv("TRACK_ALONG_CURRENT_LLM", "claude-opus-4-8")

# Ledger arm / book model_versions whose LLM signals came from a DATED model
# (gpt-4o-2024-08-06 / gpt-4o-mini) used for backtest-consistency, not the
# current production frontier LLM. Excluded from the live LLM forward record.
_LLM_DATED_MODEL_VERSIONS = {
    LEDGER_MODEL_VERSION,          # assumption_formation_ledger:v1 — gpt-4o-2024-08-06 (backtest-consistency)
    "assumption_value_gap:v1",     # dated gpt-4o/gpt-4o-mini-derived assumption pod (the -6.04% backtest pod)
}
# Model_versions whose LLM signals came from the CURRENT production frontier LLM.
_LLM_CURRENT_MODEL_VERSIONS = {
    FRONTIER_LEDGER_MODEL_VERSION,  # assumption_formation_ledger:frontier_v1 — claude-opus-4-8 (the live LLM pod)
}


def registered_arm_model(model_version: str) -> str | None:
    """The model an ARM REGISTRY arm actually ran, resolved per-arm.

    Exists because `CURRENT_LLM_MODEL` is one global constant standing in for a
    per-row fact. Every arm classed `llm_current` was labelled claude-opus-4-8
    regardless of what it ran, which was harmless only while exactly one frontier
    arm existed. The moment arms are repointed (opus-4-8 -> opus-5) or two
    generations accrue side by side, that constant publishes a false provenance —
    on the one surface whose entire claim is that the record is checkable.

    Ledger model_versions of the form `arm:<arm_id>` resolve through the registry,
    so the label follows the registration rather than a default. Lazy import: the
    registry is an eval-side module and this one is read by product paths.
    """
    if not model_version or not model_version.startswith("arm:"):
        return None
    try:
        from .arm_registry import arm as _arm
        spec = _arm(model_version.split("arm:", 1)[1])
        model = (spec or {}).get("model")
        return model if model not in (None, "deterministic", "null") else None
    except Exception:
        return None


def reasoning_model_for(model_version: str) -> str:
    """Human model label for a ledger arm / book model_version. Frontier arm = the current Claude frontier;
    dated LLM arm = gpt-4o-2024-08-06; deterministic pods have no LLM (labeled 'deterministic (no LLM)')."""
    if not model_version:
        return "deterministic (no LLM)"
    # Per-arm registration beats the global constant. See registered_arm_model.
    exact = registered_arm_model(model_version)
    if exact:
        return exact
    if model_version in _LLM_CURRENT_MODEL_VERSIONS or "frontier" in model_version:
        return CURRENT_LLM_MODEL
    if model_version in _LLM_DATED_MODEL_VERSIONS:
        return "gpt-4o-2024-08-06"
    return "deterministic (no LLM)"


def llm_provenance(model_version: str) -> str:
    """Classify a ledger arm / book by its LLM provenance:
      'llm_current'   — signals from the CURRENT production frontier LLM (the live LLM pod).
      'llm_dated'     — signals from a DATED backtest/pilot model (gpt-4o / gpt-4o-mini); archival only.
      'deterministic' — no LLM in the signal (factor/price/flow pods); the LLM filter does not apply.
    Never raises."""
    if not model_version:
        return "deterministic"
    # A registered LLM arm is llm_current by construction — it names the model it
    # ran, so there is nothing dated or ambiguous to resolve.
    if registered_arm_model(model_version):
        return "llm_current"
    if model_version in _LLM_CURRENT_MODEL_VERSIONS or "frontier" in model_version:
        return "llm_current"
    if model_version in _LLM_DATED_MODEL_VERSIONS:
        return "llm_dated"
    return "deterministic"


def is_publishable_llm_arm(model_version: str) -> bool:
    """Whether a model_version may appear as a LIVE forward record on the public LLM surface: current-LLM arms
    and pure-deterministic pods qualify; dated-LLM arms do NOT (archival-backtest only)."""
    return llm_provenance(model_version) != "llm_dated"


def _ensure_table(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    json_type = "TEXT" if is_sqlite else "JSONB"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS signal_forward_ledger (
          id            {pk},
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          anchor_date   TEXT NOT NULL,
          model_version TEXT NOT NULL,
          universe      TEXT,
          spot          REAL,
          implied_5y_cagr   REAL,
          terminal_margin   REAL,
          wacc          REAL,
          value           REAL,
          quality          REAL,
          momentum           REAL,
          macro_regime_tilt       REAL,
          llm_holistic_read        REAL,
          assumption_value_gap     REAL,
          assumption_value_gap_base   REAL,
          assumption_convexity REAL,
          packet_json   {json_type},
          realized_365d REAL,
          scored_at     {ts_type},
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_sfl_key "
        "ON signal_forward_ledger(symbol, region, anchor_date, model_version)"))
    _rename_legacy_columns(conn)  # self-heal old cryptic names -> descriptive names (BEFORE the additive loop)
    # Additive columns for the pursued orthogonal threads (2026-07-23): the logprob log-odds tilt + the
    # adversarial bull/bear fair-value divergences (dispersion = bull_case_gap - bear_case_gap is derived at scoring)
    # + the deterministic seats tornado + sell-side (the equal-weight ensemble's remaining seats).
    for col in ("beat_logodds REAL", "bull_case_gap REAL", "bear_case_gap REAL", "dcf_sensitivity_span REAL", "sellside_revision_momentum REAL",
                # scope: lets one anchor hold an exploratory run and a real one
                # without either seal invalidating the other. Default '' so every
                # pre-existing row stays in the default-scope digest.
                "scope TEXT DEFAULT ''"):
        _safe_add_column(conn, "signal_forward_ledger", col)
    conn.execute(text("UPDATE signal_forward_ledger SET scope='' WHERE scope IS NULL"))
    # Uniqueness must include scope, or the same symbol cannot exist under two
    # scopes and a DELETE-then-INSERT writer would remove the sealed row.
    #
    # A NEW NAME, not a drop-and-recreate of ux_sfl_key. _ensure_table runs on
    # every ledger operation, so rebuilding the index in place would re-do the work
    # each call AND leave a window on every call where uniqueness is unenforced.
    # Creating the wider index under its own name makes IF NOT EXISTS a real no-op
    # after the first run, and the narrow index is dropped only once it is redundant.
    try:
        with conn.begin_nested():
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_sfl_key_scoped ON "
                "signal_forward_ledger(symbol, region, anchor_date, model_version, scope)"))
    except Exception:
        pass
    try:
        with conn.begin_nested():
            conn.execute(text("DROP INDEX IF EXISTS ux_sfl_key"))
    except Exception:
        pass
    conn.commit()


def _safe_add_column(conn, table: str, col_def: str) -> None:
    """Idempotent ADD COLUMN. Postgres supports IF NOT EXISTS; SQLite errors on a dup -> nested-tx fallback."""
    try:
        with conn.begin_nested():
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col_def}"))
    except Exception:
        try:
            with conn.begin_nested():
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_def}"))
        except Exception:
            pass


# Legacy cryptic column name -> descriptive name (2026-07-24). The rename is VALUE-preserving, so the write-once
# seal commitments still verify (anchor_digest hashes VALUES in a fixed order, not column names).
_COLUMN_RENAMES = (
    ("val", "value"), ("qual", "quality"), ("mom", "momentum"),
    ("layer_a", "macro_regime_tilt"), ("sig_1b", "llm_holistic_read"),
    ("sig_af_ev", "assumption_value_gap"), ("sig_af_base", "assumption_value_gap_base"),
    ("sig_af_convex", "assumption_convexity"), ("sig_logit", "beat_logodds"),
    ("bull_div", "bull_case_gap"), ("bear_div", "bear_case_gap"),
    ("sig_tornado", "dcf_sensitivity_span"), ("sig_sellside", "sellside_revision_momentum"),
)


def _existing_columns(conn, table: str) -> set:
    """Current column names of `table` (dialect-branched). Empty set if the table doesn't exist yet."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    try:
        if is_sqlite:
            return {r[1] for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
        return {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name=:t"), {"t": table}).fetchall()}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return set()


def _rename_legacy_columns(conn) -> None:
    """Idempotent, self-healing rename of the legacy cryptic ledger columns to descriptive names. Only ALTERs when
    the OLD column exists AND the NEW one does not — so it applies ONCE on an existing (prod) table and is a no-op
    on a fresh table already created with the new names. Must run BEFORE the additive-column loop (else the new
    additive names get created empty and block the rename). Value-preserving -> sealed digests still verify."""
    cols = _existing_columns(conn, "signal_forward_ledger")
    if not cols:
        return
    for old, new in _COLUMN_RENAMES:
        if old in cols and new not in cols:
            try:
                with conn.begin_nested():
                    conn.execute(text(f"ALTER TABLE signal_forward_ledger RENAME COLUMN {old} TO {new}"))
            except Exception:
                pass
    conn.commit()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def persist_forward_snapshot(anchor: str | None = None, *, max_names: int = 100, region: str = "us",
                             universe: str = DEFAULT_UNIVERSE, progress: str = "/tmp/fl_snap.sum",
                             reasoning_model: str = "openai/gpt-4o",
                             model_version: str = LEDGER_MODEL_VERSION) -> dict:
    """GATED LLM spend. For each name in the `universe` cohort at `anchor` (default today), compute the full
    component set (spine + LLM) and upsert into the ledger. Returns coverage stats. Never raises.

    `reasoning_model` routes the LLM-REASONING calls (1B / assumption-formation / bull / bear) — pass a FRONTIER
    model (e.g. 'claude-opus-4-8') for the frontier ledger arm; `model_version` tags that parallel arm. The logit
    tilt stays on the OpenAI-direct path (Claude exposes no token logprobs) as the model-general floor. FRONTIER on
    the ledger is LEAK-SAFE (returns unrealized at anchor=today)."""
    anchor = anchor or _today()
    eng = get_engine()
    persisted = attempted = 0
    commit = None
    with eng.connect() as conn:
        _ensure_table(conn)
        try:
            names = eg.cohort(conn, anchor, pool=universe, source="docs", max_names=max_names)
        except Exception as e:
            log.warning("cohort failed @%s: %s", anchor, e)
            return {"ok": False, "error": f"cohort_failed: {e}", "anchor": anchor}
        for sym in names:
            try:
                imp = pa.implied_for(sym, anchor)
                if imp is None or imp.get("implied_5y_cagr") is None:
                    continue
                kernel = af.build_pit_kernel(sym, conn, anchor, region=region)
                if kernel is None:
                    continue
                ev = pa.raw_evidence(conn, sym, anchor, blind=False)
                if pa.evidence_richness(ev) == 0:
                    continue
                pack = ep.build_pack(conn, sym, anchor)
                attempted += 1
                jb = ve.judge_variant(ev, imp, sym=sym, blind=False, pack=pack, model=reasoning_model)
                ja = af.form_assumptions(ev, imp, sym=sym, blind=False, pack=pack, model=reasoning_model)
                if not jb and not ja:
                    continue
                v, q = pa._qv_raw(conn, sym, anchor)
                momentum = af._pit_momentum(conn, sym, anchor)
                la = af._pit_layer_a(conn, sym, anchor)
                from . import det_levers as dl
                tor = dl.tornado_span(conn, sym, anchor)
                sell = dl.sellside_momentum(conn, sym, anchor)
                asig = af.assumption_signals(ja, kernel) if ja else {}
                # Pursued orthogonal threads: logprob log-odds tilt (OpenAI-only) + adversarial bull/bear (frontier).
                from . import adversarial_arm as aa
                lp = aa.logprob_beat_tilt(ev, imp, sym=sym, blind=False, pack=pack)  # stays gpt-4o (logprobs)
                bear = aa.bear_challenge(ev, imp, sym=sym, pack=pack, model=reasoning_model)
                bull = aa.bull_champion(ev, imp, sym=sym, pack=pack, model=reasoning_model)
                advsig = aa._adv_signals(kernel, bear, bull, (lp["p_beat"] if lp else None)) if (bear and bull) else None
                row = {
                    "sym": sym, "reg": region, "anc": anchor, "mv": model_version, "uni": universe,
                    "spot": kernel["spot"], "ic5": imp.get("implied_5y_cagr"),
                    "tm": imp.get("terminal_margin"), "wacc": kernel.get("wacc"),
                    "value": v, "quality": q, "momentum": momentum, "la": la,
                    "s1b": ve._signal(jb) if jb else None,
                    "saev": asig.get("ev_div"), "sabase": asig.get("base_div"), "sacx": asig.get("convexity"),
                    "slogit": (lp["logit"] if lp else None),
                    "bulldiv": (advsig["bull_case_gap"] if advsig else None),
                    "beardiv": (advsig["bear_case_gap"] if advsig else None),
                    "stor": tor, "ssell": sell,
                    "pj": json.dumps({"assumptions": ja, "judge_1b": jb, "implied": imp,
                                      "bear": bear, "bull": bull, "p_beat": (lp["p_beat"] if lp else None)},
                                     default=str),
                }
                conn.execute(text(
                    "DELETE FROM signal_forward_ledger WHERE symbol=:sym AND region=:reg "
                    "AND anchor_date=:anc AND model_version=:mv"), row)
                is_sqlite = conn.engine.dialect.name == "sqlite"
                pj_expr = ":pj" if is_sqlite else "CAST(:pj AS JSONB)"
                conn.execute(text(f"""
                    INSERT INTO signal_forward_ledger
                      (symbol, region, anchor_date, model_version, universe, spot, implied_5y_cagr,
                       terminal_margin, wacc, value, quality, momentum, macro_regime_tilt, llm_holistic_read, assumption_value_gap, assumption_value_gap_base,
                       assumption_convexity, beat_logodds, bull_case_gap, bear_case_gap, dcf_sensitivity_span, sellside_revision_momentum, packet_json)
                    VALUES
                      (:sym,:reg,:anc,:mv,:uni,:spot,:ic5,:tm,:wacc,:value,:quality,:momentum,:la,:s1b,:saev,
                       :sabase,:sacx,:slogit,:bulldiv,:beardiv,:stor,:ssell,{pj_expr})"""), row)
                conn.commit()
                persisted += 1
                if persisted % 10 == 0:
                    open(progress, "w").write(f"anchor={anchor} persisted={persisted}/{attempted}")
            except Exception as e:
                log.warning("ledger persist %s@%s failed: %s", sym, anchor, e)
                try:
                    conn.rollback()
                except Exception:
                    pass
        # Seal the anchor: capture the digest WRITE-ONCE so the published commitment
        # is immutable and any later drift of these rows is detectable. Only on a run
        # that actually persisted rows (a crashed partial run leaves it uncommitted so
        # the completing re-run seals the full set).
        if persisted > 0:
            try:
                _dig, _n = _compute_signal_digest(conn, anchor, model_version)
                commit = _record_commitment(conn, _COMMIT_LEDGER_SIGNAL, anchor, model_version, "", _dig, _n)
            except Exception as _ce:
                log.warning("commitment seal failed @%s: %s", anchor, _ce)
    out = {"ok": True, "anchor": anchor, "universe": universe, "attempted": attempted, "persisted": persisted}
    if commit:
        out["commitment"] = {"digest": commit.get("committed_digest"),
                             "first_seal": commit.get("first_seal"), "verified": commit.get("verified")}
    return out


def settle(*, horizon: int = 365, model_version: str | None = None) -> dict:
    """FREE (deterministic). Join the realized forward return onto every ledger row whose horizon has MATURED
    (anchor_date <= today - horizon) and persist it. This is SETTLEMENT — the step that turns a sealed
    prediction into a scored one.

    `model_version=None` settles EVERY arm. That default matters: settlement used to happen only as a side
    effect of scoring the v1 arm, so the Claude-Opus frontier arm accumulated sealed rows that were never
    settled and could never appear in a published record.

    Returns {ok, horizon, cutoff, arms: {mv: {matured, settled, already}}}. Never raises."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    arms: dict[str, dict] = {}
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            sql = ("SELECT id, symbol, anchor_date, model_version, realized_365d FROM signal_forward_ledger "
                   "WHERE anchor_date <= :cut")
            params: dict = {"cut": cutoff}
            if model_version:
                sql += " AND model_version = :mv"
                params["mv"] = model_version
            for r in conn.execute(text(sql), params).fetchall():
                d = dict(r._mapping)
                a = arms.setdefault(d["model_version"], {"matured": 0, "settled": 0, "already": 0})
                a["matured"] += 1
                if d.get("realized_365d") is not None:
                    a["already"] += 1
                    continue
                try:
                    rr = pa._fwd_return(conn, d["symbol"], d["anchor_date"], horizon)
                except Exception:
                    rr = None
                if rr is None:
                    continue
                conn.execute(text(
                    "UPDATE signal_forward_ledger SET realized_365d=:rr, scored_at=:ts WHERE id=:id"),
                    {"rr": rr, "ts": datetime.now(timezone.utc).isoformat(), "id": d["id"]})
                a["settled"] += 1
            conn.commit()
    except Exception as e:
        log.warning("settle failed: %s", e)
        return {"ok": False, "error": str(e), "horizon": horizon, "cutoff": cutoff, "arms": arms}
    return {"ok": True, "horizon": horizon, "cutoff": cutoff, "arms": arms}


def _seat_dispersion(g) -> float | None:
    """Uncertainty seat's dispersion component = bull_case_gap - bear_case_gap.

    Returns None — not 0.0 — when either advocate failed to parse. A parse failure
    is an ABSENT observation, and 0.0 is a real, meaningful value on this scale
    (bull and bear agreed). Collapsing the two made a failed LLM call
    indistinguishable from a genuine no-disagreement read, and fed a raw-space
    zero into the cross-sectional z-score (see `_missing_aware` below).
    """
    bd, rd = g.get("bull_case_gap"), g.get("bear_case_gap")
    return (bd - rd) if (bd is not None and rd is not None) else None


def _missing_aware(rows, key: str) -> list:
    """Seat values for `key` with absence preserved as None.

    `pa._z` is already correct about missing data: it computes mu/sd over the
    PRESENT values and returns 0.0 — the cross-sectional mean in z-space — for the
    rest, i.e. it neutralises a missing observation. The call sites used to defeat
    that by writing `g.get(key) or 0.0`, which converts None into a RAW-space zero
    *before* standardisation. That is wrong twice over: the fabricated zero is
    included in mu/sd, and unless the raw distribution happens to be centred on
    zero the missing name receives an extreme z rather than a neutral one. On a
    signal like `macro_regime_tilt`, where ~20% of values were absent, that is a
    fifth of the cross-section pushed to one tail.
    """
    return [row.get(key) for row in rows]


def seat_coverage(rows, keys: tuple[str, ...]) -> dict:
    """Fraction of `rows` carrying a real value per seat.

    Imputation-at-the-mean is a defensible default but it must not be invisible:
    a seat scored on 60% coverage is a different claim from one scored on 100%.
    """
    n = len(rows) or 1
    cov = {}
    for k in keys:
        present = sum(1 for r in rows if isinstance(r.get(k), (int, float)))
        cov[k] = {"present": present, "n": len(rows), "frac": round(present / n, 4)}
    disp = sum(1 for r in rows if _seat_dispersion(r) is not None)
    cov["_dispersion"] = {"present": disp, "n": len(rows), "frac": round(disp / n, 4)}
    return cov


def ensemble_scores(rows, *, annotate: bool = True) -> dict:
    """THE deployable object: the EQUAL-WEIGHT 5-seat ensemble score for ONE anchor's cross-section.

    `rows` = ledger-shaped component dicts (value, quality, momentum, assumption_value_gap, beat_logodds, bull_case_gap, bear_case_gap,
    dcf_sensitivity_span, sellside_revision_momentum, symbol), ALL from the SAME anchor. Seats are z-scored WITHIN the group, so a
    score only exists relative to the other names at that anchor. Seats = {QV (0.5·value+0.5·quality), momentum,
    forward-analytical (af⊕logit), uncertainty (dispersion⊕tornado), street (sellside)}, combined 1/N.

    EQUAL-WEIGHT (1/N) is FROZEN — it beat IC/confidence weighting out-of-sample (DeMiguel). Do NOT reintroduce
    fitted seat weights here. Returns {symbol: ensemble_score}. When `annotate`, also writes g["_ensemble"],
    g["_overlay"], and per-seat g["_seat_*"] onto each row (the score_forward + book paths rely on that).
    """
    if not rows:
        return {}
    zval = pa._z(_missing_aware(rows, "value")); zqual = pa._z(_missing_aware(rows, "quality"))
    zmom = pa._z(_missing_aware(rows, "momentum"))
    zaf = pa._z(_missing_aware(rows, "assumption_value_gap")); zlg = pa._z(_missing_aware(rows, "beat_logodds"))
    zdisp = pa._z([_seat_dispersion(g) for g in rows]); ztor = pa._z(_missing_aware(rows, "dcf_sensitivity_span"))
    zsell = pa._z(_missing_aware(rows, "sellside_revision_momentum"))
    z1b = pa._z(_missing_aware(rows, "llm_holistic_read"))
    out = {}
    for i, g in enumerate(rows):
        seat_qv = 0.5 * zval[i] + 0.5 * zqual[i]
        seat_mom = zmom[i]
        seat_fwd = (zaf[i] + zlg[i]) / 2.0
        seat_unc = (zdisp[i] + ztor[i]) / 2.0
        seat_street = zsell[i]
        ens = (seat_qv + seat_mom + seat_fwd + seat_unc + seat_street) / 5.0
        if annotate:
            g["_ensemble"] = ens
            g["_overlay"] = (zaf[i] + z1b[i] + zlg[i]) / 3.0
            g["_seat_qv"] = seat_qv; g["_seat_mom"] = seat_mom; g["_seat_fwd"] = seat_fwd
            g["_seat_unc"] = seat_unc; g["_seat_street"] = seat_street
        out[g.get("symbol")] = ens
    return out


def spine_scores(rows, *, annotate: bool = True) -> dict:
    """The QV+momentum spine sub-book (2 of the 5 ensemble seats) — the baseline the alpha seats must beat.
    Equal-weight the two spine seats per anchor; writes g["_spine"] when `annotate`. Same z-within-anchor rule."""
    if not rows:
        return {}
    zval = pa._z(_missing_aware(rows, "value")); zqual = pa._z(_missing_aware(rows, "quality"))
    zmom = pa._z(_missing_aware(rows, "momentum"))
    out = {}
    for i, g in enumerate(rows):
        sp = (0.5 * zval[i] + 0.5 * zqual[i] + zmom[i]) / 2.0
        if annotate:
            g["_spine"] = sp
        out[g.get("symbol")] = sp
    return out


def ensemble_scores_plus(rows, extra_key: str, *, annotate: bool = False) -> dict:
    """A 6-SEAT 1/N ensemble = the 5 FROZEN seats + one EXTRA candidate signal (`extra_key`, a column already on
    each row), z-scored WITHIN the anchor and averaged at EQUAL weight (/6). Used ONLY to TEST whether an
    additive seat would improve the ensemble (the `ensemble:v2` evaluation) — the live 5-seat `ensemble_scores`
    is never changed by this. STILL 1/N (no fitted weights — the 6th seat enters at 1/6, honoring the frozen-
    weights rule). Returns {symbol: 6-seat score}. Never raises on empty."""
    if not rows:
        return {}
    ensemble_scores(rows, annotate=True)                       # populate the five _seat_* on each row
    zextra = pa._z(_missing_aware(rows, extra_key))
    out = {}
    for i, g in enumerate(rows):
        six = (g["_seat_qv"] + g["_seat_mom"] + g["_seat_fwd"] + g["_seat_unc"] + g["_seat_street"]
               + zextra[i]) / 6.0
        if annotate:
            g["_ensemble_v2"] = six
        out[g.get("symbol")] = six
    return out


_SEAT_KEY = {"qv": "_seat_qv", "momentum": "_seat_mom", "fwd": "_seat_fwd", "unc": "_seat_unc", "street": "_seat_street"}


def fund_scores(rows, spec, *, annotate: bool = True) -> dict:
    """Score a FUND's cross-section: recombine the EXPOSED ensemble seats for the fund's declared subset
    (equal-weight) + any extra raw ledger columns (z-scored within the anchor, e.g. `macro_regime_tilt`), per a
    fund_specs.FundSpec. Reuses `ensemble_scores`' per-seat annotation — NO rescore, NO refit; the equal-weight
    within the declared subset is the (frozen) rule, the SUBSET is the transparent style mandate. Returns
    {symbol: score}. `rows` must all be from the SAME anchor."""
    if not rows:
        return {}
    ensemble_scores(rows, annotate=True)  # populates g["_seat_qv"] ... g["_seat_street"]
    extra_z = {c: pa._z(_missing_aware(rows, c)) for c in spec.extra_cols}
    keys = [_SEAT_KEY[s] for s in spec.seats]
    n = len(spec.seats) + len(spec.extra_cols)
    out = {}
    for i, g in enumerate(rows):
        parts = [g[k] for k in keys] + [extra_z[c][i] for c in spec.extra_cols]
        sc = (sum(parts) / n) if n else 0.0
        if annotate:
            g["_fund_score"] = sc
        out[g.get("symbol")] = sc
    return out


def _null_control(row) -> float:
    """A deterministic pseudo-random value in [-1, 1] for (symbol, anchor).

    Scored on the SAME cells as every real seat, this measures the floor the
    pipeline produces from pure noise. That floor is not zero: on the 19-anchor
    2024-25 cohort the random control printed orth-IC -0.067, L/S -0.135, t -2.14 —
    residual structure of the same magnitude as the effects being claimed. Reporting
    it beside the seat ICs means a reader compares against a measured null rather
    than an assumed one, and no threshold can be quoted against zero by accident.

    Shares `assumption_formation._rand_for`'s hash so the eval and ledger paths
    agree on what "no signal" looks like. Computed at readout time, never stored:
    a null arm needs no accrual and can never drift.
    """
    h = 0
    for ch in f"{row.get('symbol')}|{row.get('anchor_date')}":
        h = (h * 131 + ord(ch)) & 0xFFFFFFFF
    return (h / 0xFFFFFFFF) * 2.0 - 1.0


def score_forward_paired(*, arm_a: str, arm_b: str, horizon: int = 365,
                         region: str = "us", min_cells: int = 20,
                         n_boot: int = 600) -> dict:
    """Compare two arms on the INTERSECTION of their cells.

    Why an intersection is required. `score_forward` filters
    `WHERE model_version = :mv`, so it scores one arm at a time, and per-arm row
    sets legitimately differ: a name is skipped when its LLM calls fail to parse,
    and parse-failure rates differ by model. Comparing two arms' independently
    pooled ICs therefore compares different universes, and the difference absorbs
    whichever arm happened to drop the harder names.

    Pairing also buys statistical power that absolute scoring cannot. Two arms
    reading the same packs at the same anchors share most of their variance, so the
    DIFFERENCE has far tighter dispersion than either level — which is what makes
    arm-vs-arm questions answerable in quarters while absolute performance takes
    years. The anchor-block bootstrap resamples ANCHORS, not names, because
    overlapping 365-day windows make names within an anchor correlated.

    A paired result says "A beats B", never "A is good": read it next to
    `null_floor`, and against the deterministic control arm.
    """
    eng = get_engine()
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    for mv in (arm_a, arm_b):
        settle(horizon=horizon, model_version=mv)

    with eng.connect() as conn:
        _ensure_table(conn)
        rows = [dict(r._mapping) for r in conn.execute(text(
            "SELECT * FROM signal_forward_ledger WHERE model_version IN (:a, :b) "
            "AND anchor_date <= :cut AND realized_365d IS NOT NULL"),
            {"a": arm_a, "b": arm_b, "cut": cutoff}).fetchall()]
        # Same forward-seal honesty guard the single-arm scorer applies: a paired
        # forward claim may only rest on forward-sealed anchors.
        keep = set()
        for mv in (arm_a, arm_b):
            for a in {r["anchor_date"] for r in rows if r["model_version"] == mv}:
                committed = (_get_commitment(conn, _COMMIT_LEDGER_SIGNAL, a, mv, "") or {}).get("committed_at")
                if is_forward_anchor(a, committed):
                    keep.add((mv, a))
        rows = [r for r in rows if (r["model_version"], r["anchor_date"]) in keep]

    a_cells = {(r["symbol"], r["anchor_date"]): r for r in rows if r["model_version"] == arm_a}
    b_cells = {(r["symbol"], r["anchor_date"]): r for r in rows if r["model_version"] == arm_b}
    shared = sorted(set(a_cells) & set(b_cells))

    coverage = {
        "arm_a_cells": len(a_cells), "arm_b_cells": len(b_cells),
        "shared_cells": len(shared),
        "dropped_a_only": len(set(a_cells) - set(b_cells)),
        "dropped_b_only": len(set(b_cells) - set(a_cells)),
    }
    if len(shared) < min_cells:
        return {"ok": True, "arm_a": arm_a, "arm_b": arm_b, "horizon": horizon,
                "note": "not_enough_shared_cells", "coverage": coverage,
                "min_cells": min_cells}

    # One row per shared cell carrying both arms' ensemble scores, so the pair is
    # scored on identical names at identical anchors.
    by_anchor: dict = {}
    for key in shared:
        by_anchor.setdefault(key[1], []).append(key)

    paired: list[dict] = []
    for anchor, keys in by_anchor.items():
        grp_a = [a_cells[k] for k in keys]
        grp_b = [b_cells[k] for k in keys]
        ensemble_scores(grp_a)
        ensemble_scores(grp_b)
        for k, ra, rb in zip(keys, grp_a, grp_b):
            paired.append({
                "symbol": k[0], "anchor": anchor,
                "a": ra.get("_ensemble"), "b": rb.get("_ensemble"),
                "null": _null_control(ra),
                "realized": ra.get("realized_365d"),
                # QV is identical across arms for the same cell (deterministic),
                # so residualising uses arm A's values.
                "value": ra.get("value"), "quality": ra.get("quality"),
            })

    def _orth(sig_key: str, sample=None) -> float | None:
        src = sample if sample is not None else paired
        xs, ys = [], []
        for a, grp in _group_by_anchor(src):
            if len(grp) < 6:
                continue
            zs = pa._z([g.get(sig_key) for g in grp])
            zv = pa._z([g.get("value") for g in grp])
            zq = pa._z([g.get("quality") for g in grp])
            zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
            try:
                import numpy as np
                b = float(np.polyfit(zqv, zs, 1)[0]) if np.std(zqv) > 0 else 0.0
            except Exception:
                b = 0.0
            for i, g in enumerate(grp):
                xs.append(zs[i] - b * zqv[i]); ys.append(g["realized"])
        return round(pa._spearman(xs, ys) or 0, 4) if len(xs) >= 6 else None

    ic_a, ic_b, ic_null = _orth("a"), _orth("b"), _orth("null")

    # Anchor-block bootstrap of the PAIRED difference on identical resamples.
    anchors = sorted(by_anchor)
    diffs: list[float] = []
    if len(anchors) >= 3:
        seed = 1234567
        for _ in range(n_boot):
            pick = []
            for _ in range(len(anchors)):
                seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
                pick.append(anchors[seed % len(anchors)])
            sample: list[dict] = []
            for a in pick:
                sample.extend([p for p in paired if p["anchor"] == a])
            da, db = _orth("a", sample), _orth("b", sample)
            if da is not None and db is not None:
                diffs.append(da - db)
    diffs.sort()

    def _pct(p):
        return round(diffs[min(len(diffs) - 1, int(p * len(diffs)))], 4) if diffs else None

    return {
        "ok": True, "arm_a": arm_a, "arm_b": arm_b, "horizon": horizon,
        "n_anchors": len(anchors), "coverage": coverage,
        "orth_ic": {"arm_a": ic_a, "arm_b": ic_b},
        # The floor pure noise produces on these same cells. A seat IC below it is
        # not a weak signal; it is no signal.
        "null_floor": ic_null,
        "paired_diff": {
            "point": (round(ic_a - ic_b, 4) if (ic_a is not None and ic_b is not None) else None),
            "p5": _pct(0.05), "p50": _pct(0.50), "p95": _pct(0.95),
            "frac_gt_0": (round(sum(1 for d in diffs if d > 0) / len(diffs), 4) if diffs else None),
            "n_boot": len(diffs),
        },
        "readout_rule": _MU_READOUT_RULE,
        "note": ("a_beats_b_is_not_a_is_good — read against null_floor and the "
                 "deterministic control arm"),
    }


def _group_by_anchor(rows):
    """(anchor, rows) pairs, anchors in sorted order."""
    buckets: dict = {}
    for r in rows:
        buckets.setdefault(r.get("anchor"), []).append(r)
    return sorted(buckets.items())


def score_forward(*, horizon: int = 365, lam: float = 0.25, region: str = "us",
                  min_names_per_anchor: int = 15,
                  model_version: str = LEDGER_MODEL_VERSION) -> dict:
    """FREE (deterministic). For ledger anchors whose horizon has MATURED (anchor <= today - horizon), join the
    realized forward return and compute per-component orthogonal-to-QV IC + the combined (spine + lam*blend) IC,
    per-anchor then pooled. This is the LIVE arbiter of the forward-only signal. Settles first, so a caller who
    only ever runs `score` still gets its rows settled — and `model_version` selects the arm to score."""
    eng = get_engine()
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    settle(horizon=horizon, model_version=model_version)
    with eng.connect() as conn:
        _ensure_table(conn)
        matured = [dict(r._mapping) for r in conn.execute(text(
            "SELECT * FROM signal_forward_ledger WHERE model_version=:mv AND anchor_date <= :cut "
            "AND realized_365d IS NOT NULL"),
            {"mv": model_version, "cut": cutoff}).fetchall()]
        # HONESTY GUARD (1): a forward IC may only be computed over FORWARD-sealed anchors. Drop any anchor
        # whose write-once seal was captured after the outcome window (backtest) or is unverifiable (legacy).
        _fwd = {a for a in {r["anchor_date"] for r in matured}
                if is_forward_anchor(
                    a, (_get_commitment(conn, _COMMIT_LEDGER_SIGNAL, a, model_version, "") or {}).get("committed_at"))}
        matured = [r for r in matured if r["anchor_date"] in _fwd]

    if len(matured) < min_names_per_anchor:
        return {"ok": True, "matured": len(matured), "note": "not_enough_matured_anchors_yet",
                "horizon": horizon, "as_of_cutoff": cutoff, "model_version": model_version}

    # build blend + combined per anchor, score components
    by_a: dict = {}
    for r in matured:
        by_a.setdefault(r["anchor_date"], []).append(r)

    def _ic(key_or_fn):
        xs, ys = [], []
        for a, grp in by_a.items():
            if len(grp) < 6:
                continue
            vals = [key_or_fn(g) for g in grp]
            zs = pa._z(vals)
            zv = pa._z([g["value"] for g in grp]); zq = pa._z([g["quality"] for g in grp])
            zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
            import numpy as np
            b = float(np.polyfit(zqv, zs, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
            for i, g in enumerate(grp):
                xs.append(zs[i] - b * zqv[i]); ys.append(g["realized_365d"])
        return round(pa._spearman(xs, ys) or 0, 4) if len(xs) >= 6 else None

    _dispersion = _seat_dispersion

    # THE deployable object: the EQUAL-WEIGHT ensemble of collapsed orthogonal seats (validated architecture —
    # equal-weight beat IC/confidence weighting OOS). Seats: QV, momentum, forward-analytical (af⊕logit),
    # uncertainty (dispersion⊕tornado), street (sellside). Each z per anchor; ensemble = mean of the 5 seats.
    # Computed by the shared `ensemble_scores` helper so the backtest, live paper book, and this scorer all use
    # ONE code path (no divergence). It annotates g["_ensemble"] + g["_overlay"] on each row in place.
    for a, grp in by_a.items():
        ensemble_scores(grp)

    def _raw_ic(key):
        xs, ys = [], []
        for a, grp in by_a.items():
            for g in grp:
                xs.append(g[key]); ys.append(g["realized_365d"])
        return round(pa._spearman(xs, ys) or 0, 4) if len(xs) >= 6 else None

    out = {
        "ok": True, "matured": len(matured), "anchors": len(by_a), "horizon": horizon,
        "model_version": model_version,
        # Every seat IC below neutralises absent values at the cross-sectional mean.
        # That is the right default, but it must be legible: an IC computed where a
        # third of the seat is imputed is a weaker claim than one at full coverage.
        "seat_coverage": seat_coverage(matured, (
            "value", "quality", "momentum", "assumption_value_gap", "beat_logodds",
            "dcf_sensitivity_span", "sellside_revision_momentum", "llm_holistic_read",
            "macro_regime_tilt",
        )),
        # The floor pure noise produces on THESE cells, computed the same way as
        # every seat IC below. It is not zero: on the 19-anchor 2024-25 cohort the
        # random control printed orth-IC -0.067 (L/S -0.135, t -2.14). Quoting a
        # seat IC against zero instead of against this overstates it.
        "null_floor": {"orth_to_qv": _ic(_null_control), "control": "deterministic_hash"},
        "readout_rule": _MU_READOUT_RULE,
        "ensemble_ic": {"raw": _raw_ic("_ensemble"), "orth_to_qv": _ic(lambda g: g.get("_ensemble", 0.0))},
        "seat_orth_to_qv_ic": {
            "forward_analytical_af": _ic(lambda g: g.get("assumption_value_gap")),
            "logit": _ic(lambda g: g.get("beat_logodds")),
            "uncertainty_dispersion": _ic(_dispersion),
            "uncertainty_tornado": _ic(lambda g: g.get("dcf_sensitivity_span")),
            "momentum": _ic(lambda g: g.get("momentum")),
            "street_sellside": _ic(lambda g: g.get("sellside_revision_momentum")),
            "llm_holistic_read": _ic(lambda g: g.get("llm_holistic_read")),
            "macro_regime_tilt": _ic(lambda g: g.get("macro_regime_tilt")),
            "llm_overlay_af1blogit": _ic(lambda g: g.get("_overlay", 0.0)),
        },
    }
    return out


def backfill_det_seats(region: str = "us") -> dict:
    """Cheap DETERMINISTIC backfill of dcf_sensitivity_span + sellside_revision_momentum for existing ledger rows (no LLM) — so the
    equal-weight ensemble is scoreable once anchors mature. Never raises."""
    from . import det_levers as dl
    eng = get_engine()
    n = 0
    with eng.connect() as conn:
        _ensure_table(conn)
        rows = conn.execute(text(
            "SELECT id, symbol, anchor_date FROM signal_forward_ledger "
            "WHERE dcf_sensitivity_span IS NULL OR sellside_revision_momentum IS NULL")).fetchall()
        for rid, sym, anc in rows:
            try:
                tor = dl.tornado_span(conn, sym, anc)
                sell = dl.sellside_momentum(conn, sym, anc)
                conn.execute(text("UPDATE signal_forward_ledger SET dcf_sensitivity_span=:t, sellside_revision_momentum=:s WHERE id=:id"),
                             {"t": tor, "s": sell, "id": rid})
                n += 1
            except Exception:
                conn.rollback()
        conn.commit()
    return {"ok": True, "backfilled": n}


# ===========================================================================
# PAPER / PROP BOOK — the A1 bootstrap: read the ledger components -> construct an investable book (weights) ->
# persist -> settle -> a sealed, auditable live track record. NEVER trades or moves money; a human executes any
# real capital. The book is a READ-AND-CONSTRUCT layer on top of signal_forward_ledger (which keeps the RAW
# components, no baked-in weights); construction lives in book_construction (winsor + capacity + caps + turnover).
# ===========================================================================

BOOK_TYPES = ("ls", "long_only")


def _ensure_book_table(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS paper_book_positions (
          id            {pk},
          anchor_date   TEXT NOT NULL,
          model_version TEXT NOT NULL,
          book_type     TEXT NOT NULL,
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          weight        REAL,
          sector        TEXT,
          realized_365d REAL,
          scored_at     {ts_type},
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_pbp_key "
        "ON paper_book_positions(anchor_date, model_version, book_type, symbol)"))
    conn.commit()


def _fetch_sectors(conn, syms: list[str]) -> dict:
    """{symbol: sector} from sharadar_tickers. None on miss. Read-only.

    KNOWN NON-PIT (mild): sharadar_tickers.sector is a CURRENT/static label — there is no dated sector column in
    the Sharadar tables (sharadar_sf1 has none), so a backtest anchor uses today's sector. This is a pipeline-wide
    property, not specific to the book: the whole factor stack (deep_backbone._sectors, factor_library's
    within-(anchor,sector) z) reads the same static source. GICS sector reassignments are rare (a handful/year
    across thousands of names), so the leak into sector-neutral construction is negligible; there is no PIT sector
    source to switch to. Flagged for honesty, not fixable with current data."""
    out: dict = {}
    for s in syms:
        try:
            r = conn.execute(text("SELECT sector FROM sharadar_tickers WHERE ticker=:t AND sector IS NOT NULL "
                                  "LIMIT 1"), {"t": s}).fetchone()
            out[s] = (r[0] if r else None)
        except Exception:
            conn.rollback()
            out[s] = None
    return out


def _prev_book(conn, anchor: str, model_version: str, book_type: str) -> dict:
    """The most recent PRIOR book (for turnover control) for the same arm+type. {symbol: weight} or {}."""
    try:
        prev_anchor = conn.execute(text(
            "SELECT MAX(anchor_date) FROM paper_book_positions "
            "WHERE model_version=:mv AND book_type=:bt AND anchor_date < :a"),
            {"mv": model_version, "bt": book_type, "a": anchor}).scalar()
        if not prev_anchor:
            return {}
        rows = conn.execute(text(
            "SELECT symbol, weight FROM paper_book_positions "
            "WHERE model_version=:mv AND book_type=:bt AND anchor_date=:a"),
            {"mv": model_version, "bt": book_type, "a": prev_anchor}).fetchall()
        return {s: float(w) for s, w in rows if w is not None}
    except Exception:
        conn.rollback()
        return {}


def _persist_book(conn, anchor: str, model_version: str, book_type: str, weights: dict, sectors: dict,
                  region: str = "us"):
    """Shared persistence tail for EVERY paper book (funds, event/deterministic pods, combined): replace the
    (anchor, model_version, book_type) positions, commit, then WRITE-ONCE seal the commitment. Callers own the
    scoring -> weights; this is the ONE persist+seal code path. Returns (diagnostics, commit_dict)."""
    from . import book_construction as bc
    conn.execute(text("DELETE FROM paper_book_positions WHERE anchor_date=:a AND model_version=:mv "
                      "AND book_type=:bt"), {"a": anchor, "mv": model_version, "bt": book_type})
    for sym, w in weights.items():
        conn.execute(text(
            "INSERT INTO paper_book_positions (anchor_date, model_version, book_type, symbol, region, "
            "weight, sector) VALUES (:a,:mv,:bt,:s,:reg,:w,:sec)"),
            {"a": anchor, "mv": model_version, "bt": book_type, "s": sym, "reg": region,
             "w": float(w), "sec": sectors.get(sym)})
    conn.commit()
    diag = bc.book_diagnostics(weights, sectors)
    dig = _book_anchor_digest(conn, anchor, model_version, book_type)
    commit = _record_commitment(conn, _COMMIT_LEDGER_BOOK, anchor, model_version, book_type, dig, len(weights))
    return diag, commit


def persist_book_snapshot(anchor: str | None = None, *, model_version: str = LEDGER_MODEL_VERSION,
                          book_type: str = "ls", region: str = "us", **book_kwargs) -> dict:
    """FREE (no LLM — reads existing ledger rows). Construct the paper book at `anchor` (default: the arm's LATEST
    ledger anchor) from the persisted ensemble components, and upsert its target weights. `book_kwargs` pass
    through to book_construction.book_weights (name_cap/sector_cap/turnover_budget/capacity_frac). Never raises."""
    from . import book_construction as bc
    from . import qv_capacity as qc
    eng = get_engine()
    commit = None
    try:
        with eng.connect() as conn:
            _ensure_table(conn)
            _ensure_book_table(conn)
            if anchor is None:
                anchor = conn.execute(text(
                    "SELECT MAX(anchor_date) FROM signal_forward_ledger WHERE model_version=:mv"),
                    {"mv": model_version}).scalar()
            if not anchor:
                return {"ok": False, "error": "no_ledger_rows", "model_version": model_version}
            rows = [dict(r._mapping) for r in conn.execute(text(
                "SELECT * FROM signal_forward_ledger WHERE model_version=:mv AND anchor_date=:a"),
                {"mv": model_version, "a": anchor}).fetchall()]
            if len(rows) < 4:
                return {"ok": False, "error": "too_few_ledger_names", "n": len(rows), "anchor": anchor}
            scores = ensemble_scores(rows)                       # ONE scoring code path (shared with score_forward)
            syms = [r["symbol"] for r in rows]
            sectors = _fetch_sectors(conn, syms)
            try:
                adv = qc._adv(conn, anchor)
            except Exception:
                conn.rollback(); adv = {}
            prev = _prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, adv=adv, prev=prev, book_type=book_type, **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = _persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_book_snapshot failed: %s", e)
        return {"ok": False, "error": str(e)}
    out = {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
           "n_positions": len(weights), "diagnostics": diag}
    if commit:
        out["commitment"] = {"digest": commit.get("committed_digest"),
                             "first_seal": commit.get("first_seal"), "verified": commit.get("verified")}
    return out


def persist_fund_snapshot(anchor: str | None = None, *, model_version: str = LEDGER_MODEL_VERSION,
                          spec=None, region: str = "us") -> dict:
    """FREE (no LLM — reads existing ledger rows). Construct + persist a FUND's paper book at `anchor` per its
    `fund_specs.FundSpec` (declared seat subset + construction shape + risk knobs), stored under
    book_type=spec.label. settle_book / book_public_record group by book_type generically, so a fund settles and
    records with no further change. Never raises."""
    from . import book_construction as bc
    from . import qv_capacity as qc
    if spec is None:
        return {"ok": False, "error": "no_spec"}
    eng = get_engine()
    commit = None
    try:
        with eng.connect() as conn:
            _ensure_table(conn)
            _ensure_book_table(conn)
            if anchor is None:
                anchor = conn.execute(text(
                    "SELECT MAX(anchor_date) FROM signal_forward_ledger WHERE model_version=:mv"),
                    {"mv": model_version}).scalar()
            if not anchor:
                return {"ok": False, "error": "no_ledger_rows", "model_version": model_version}
            rows = [dict(r._mapping) for r in conn.execute(text(
                "SELECT * FROM signal_forward_ledger WHERE model_version=:mv AND anchor_date=:a"),
                {"mv": model_version, "a": anchor}).fetchall()]
            if len(rows) < 4:
                return {"ok": False, "error": "too_few_ledger_names", "n": len(rows), "anchor": anchor}
            scores = fund_scores(rows, spec)                     # seat-subset style mandate (equal-weight within)
            syms = [r["symbol"] for r in rows]
            sectors = _fetch_sectors(conn, syms)
            try:
                adv = qc._adv(conn, anchor)
            except Exception:
                conn.rollback(); adv = {}
            prev = _prev_book(conn, anchor, model_version, spec.label)
            weights = bc.book_weights(scores, sectors, adv=adv, prev=prev, book_type=spec.shape,
                                      name_cap=spec.name_cap, sector_cap=spec.sector_cap,
                                      turnover_budget=spec.turnover_budget, capacity_frac=spec.capacity_frac)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor, "fund": spec.label}
            diag, commit = _persist_book(conn, anchor, model_version, spec.label, weights, sectors, region)
    except Exception as e:
        log.warning("persist_fund_snapshot(%s) failed: %s", getattr(spec, "label", "?"), e)
        return {"ok": False, "error": str(e)}
    out = {"ok": True, "anchor": anchor, "model_version": model_version, "fund": spec.label,
           "shape": spec.shape, "n_positions": len(weights), "diagnostics": diag}
    if commit:
        out["commitment"] = {"digest": commit.get("committed_digest"),
                             "first_seal": commit.get("first_seal"), "verified": commit.get("verified")}
    return out


# FX carry settlement hook — the fx_carry:v1 pod seals FX_<CCY> pseudo-symbols (G10 FX has no market_price_daily
# rows), so their forward return is computed from the FRED DEX spot series + the fx_short_rates panel. Mirrors
# fx_carry_pod.CCY_SPOT (ccy -> FRED DEX series, is_usd_per_ccy); kept inline to avoid an import cycle on the
# settlement hot path (fx_carry_pod -> combined_book -> forward_ledger).
_FX_SPOT_SETTLE = {
    "EUR": ("DEXUSEU", True), "GBP": ("DEXUSUK", True), "AUD": ("DEXUSAL", True),
    "NZD": ("DEXUSNZ", True), "JPY": ("DEXJPUS", False), "CAD": ("DEXCAUS", False),
    "CHF": ("DEXSZUS", False), "SEK": ("DEXSDUS", False), "NOK": ("DEXNOUS", False),
}


def _fx_fwd_return(conn, ccy: str, anchor: str, h: int):
    """Forward TOTAL return (spot appreciation + carry accrual) of a LONG-CCY-vs-USD position over the horizon,
    from the FRED DEX spot series + the fx_short_rates panel. Position SIGN is applied by the caller via `weight`
    (a short leg gets the negative automatically). PIT-safe at settlement: settle_book only calls this once the
    anchor has matured (anchor <= today - horizon), so the anchor+h spot is a realized price, not a leak. The rate
    differential is the one KNOWN at the anchor (the carry locked in), held flat over the period — matches the
    pod's net_return_series construction. Never raises. Returns None (leg simply defers) if data is missing."""
    try:
        m = _FX_SPOT_SETTLE.get(ccy)
        if not m:
            return None
        ser, usd_per = m
        ad = datetime.strptime(str(anchor)[:10], "%Y-%m-%d").date()

        def _spot(d):
            row = conn.execute(text("SELECT value FROM macro_fred_series WHERE series_id=:s AND value IS NOT NULL "
                                    "AND CAST(date AS text) <= :d ORDER BY date DESC LIMIT 1"),
                               {"s": ser, "d": d}).fetchone()
            if not row or float(row[0]) == 0:
                return None
            v = float(row[0])
            return v if usd_per else 1.0 / v

        def _rate(cc, d):
            row = conn.execute(text("SELECT rate_pct FROM fx_short_rates WHERE currency=:c AND rate_pct IS NOT NULL "
                                    "AND CAST(date AS text) <= :d ORDER BY date DESC LIMIT 1"),
                               {"c": cc, "d": d}).fetchone()
            return float(row[0]) if row else None

        d0 = str(anchor)[:10]
        p0 = _spot(d0)
        p1 = _spot((ad + timedelta(days=h)).isoformat())
        if not (p0 and p1 and p0 > 0):
            return None
        spot_ret = p1 / p0 - 1.0
        r_ccy, r_usd = _rate(ccy, d0), _rate("USD", d0)
        carry = ((r_ccy - r_usd) / 100.0) * (h / 365.0) if (r_ccy is not None and r_usd is not None) else 0.0
        return spot_ret + carry
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _fwd_return_any(conn, sym: str, anchor: str, h: int):
    """Forward return that works for BOTH equities (sharadar_sep, split+div-adjusted) AND ETFs/other symbols
    (market_price_daily fallback, split-adjusted only). The sector-rotation + multistrat books hold sector ETFs
    that are NOT in sharadar_sep, so settlement must fall back to market_price_daily or their legs never settle.
    FX_<CCY> pseudo-symbols (the fx_carry pod) settle via the DEX-based FX hook. Never raises. (Caveat:
    market_price_daily ETF closes are not dividend-adjusted -> ETF total return is slightly understated;
    consistent with the rotation backtest, which uses the same source.)"""
    if sym.startswith("FX_"):
        return _fx_fwd_return(conn, sym[3:], anchor, h)
    try:
        r = pa._fwd_return(conn, sym, anchor, h)
        if r is not None:
            return r
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    try:
        ad = datetime.strptime(str(anchor)[:10], "%Y-%m-%d").date()

        def _mpd(d):
            row = conn.execute(text("SELECT close FROM market_price_daily WHERE symbol=:s "
                                    "AND substr(CAST(ts AS text),1,10) <= :d AND close IS NOT NULL "
                                    "ORDER BY ts DESC LIMIT 1"), {"s": sym, "d": d}).fetchone()
            return float(row[0]) if row else None
        p0 = _mpd(str(anchor)[:10]); p1 = _mpd((ad + timedelta(days=h)).isoformat())
        if p0 and p1 and p0 > 0:
            return p1 / p0 - 1.0
        # F3b: no forward price. If the name DELISTED inside the holding window, it earned a terminal
        # return — it did not fail to have one. Returning None here put a SURVIVORSHIP FILTER on the
        # PUBLIC RECORD: a delisted name never settles, so its anchor's `scored < n` forever,
        # `fully_settled` is never true, and the whole anchor is silently dropped from published
        # performance. Anchors containing delistings are exactly the anchors containing bankruptcies
        # and takeouts, so the exclusion is not random with respect to outcome.
        #
        # Uses the SAME _forward_mark the research path uses, so the ledger and the backtest cannot
        # disagree about what a delisted position earned.
        from .deep_backbone import _forward_mark, _delist_state, _mna_targets
        dl = _delist_state(conn).get(sym)
        if dl and p0 and p0 > 0:
            return _forward_mark(
                entry_px=p0, fwd_px=None, last_px=dl[2], is_delisted=True,
                delist_kind=_mna_targets(conn).get(sym),
                last_date=dl[1], anchor=str(anchor)[:10],
                horizon_end=(ad + timedelta(days=h)).isoformat())
        return None
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def settle_book(*, horizon: int = 365, model_version: str | None = None, book_type: str | None = None) -> dict:
    """FREE (deterministic). Join the realized forward return onto every matured book position (anchor <= today -
    horizon). Book-level return per anchor = sum(weight * realized) is computed at read time from these. Settles
    EVERY arm/type by default. Leak-proof: the 365d return was unrealized when the book was sealed. Never raises."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    settled = matured = 0
    try:
        with get_engine().connect() as conn:
            _ensure_book_table(conn)
            sql = "SELECT id, symbol, anchor_date, realized_365d FROM paper_book_positions WHERE anchor_date <= :c"
            params: dict = {"c": cutoff}
            if model_version:
                sql += " AND model_version=:mv"; params["mv"] = model_version
            if book_type:
                sql += " AND book_type=:bt"; params["bt"] = book_type
            for r in conn.execute(text(sql), params).fetchall():
                d = dict(r._mapping); matured += 1
                if d.get("realized_365d") is not None:
                    continue
                try:
                    rr = _fwd_return_any(conn, d["symbol"], d["anchor_date"], horizon)  # equities + ETFs
                except Exception:
                    rr = None
                if rr is None:
                    continue
                conn.execute(text("UPDATE paper_book_positions SET realized_365d=:rr, scored_at=:ts WHERE id=:id"),
                             {"rr": rr, "ts": datetime.now(timezone.utc).isoformat(), "id": d["id"]})
                settled += 1
            conn.commit()
    except Exception as e:
        log.warning("settle_book failed: %s", e)
        return {"ok": False, "error": str(e), "cutoff": cutoff}
    return {"ok": True, "horizon": horizon, "cutoff": cutoff, "matured_positions": matured, "settled": settled}


def _book_anchor_digest(conn, anchor: str, model_version: str, book_type: str) -> str | None:
    """SHA-256 over the sealed (symbol, weight) rows of one book — the same commitment mechanism as the signal
    ledger's anchor_digest, so a book published at seal time can be re-derived and checked later. Weight only;
    realized/scored excluded so the digest is stable through settlement."""
    try:
        rows = conn.execute(text(
            "SELECT symbol, region, weight FROM paper_book_positions "
            "WHERE anchor_date=:a AND model_version=:mv AND book_type=:bt ORDER BY symbol"),
            {"a": anchor, "mv": model_version, "bt": book_type}).fetchall()
    except Exception:
        conn.rollback(); return None
    if not rows:
        return None
    h = hashlib.sha256()
    for s, reg, w in rows:
        h.update((f"{s}|{reg or ''}|{anchor}|{model_version}|{book_type}|"
                  f"{'' if w is None else f'{float(w):.6f}'}\n").encode())
    return h.hexdigest()


def book_public_record(*, horizon: int = 365, model_version: str | None = None) -> dict:
    """The E1 book-level product object: a publishable, auditable summary of the paper book. HONEST about
    maturity — reports `status: sealed` with the commitment digest and NO performance until anchors settle
    (first reads 90d ~2026-10, 365d ~2027-07). Book-level performance appears only with >= 2 settled anchors.
    Never raises."""
    from . import portfolio_metrics as pm
    settle_book(horizon=horizon, model_version=model_version)
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=horizon)).isoformat()
    try:
        with get_engine().connect() as conn:
            _ensure_book_table(conn)
            sql = ("SELECT model_version, book_type, anchor_date, COUNT(*) n, "
                   "SUM(CASE WHEN realized_365d IS NOT NULL THEN 1 ELSE 0 END) scored, "
                   "SUM(weight * COALESCE(realized_365d,0)) book_ret, "
                   "SUM(CASE WHEN realized_365d IS NOT NULL THEN 1 ELSE 0 END) settled_names, "
                   # F3b: settled WEIGHT, not just settled COUNT. A book can be 95% settled by name
                   # and still have a large unsettled weight, and the reverse. Publishing the
                   # coverage makes a partially-settled anchor legible instead of merely absent.
                   "SUM(ABS(weight)) gross_weight, "
                   "SUM(CASE WHEN realized_365d IS NOT NULL THEN ABS(weight) ELSE 0 END) settled_weight "
                   "FROM paper_book_positions ")
            params: dict = {}
            if model_version:
                sql += "WHERE model_version=:mv "; params["mv"] = model_version
            sql += "GROUP BY model_version, book_type, anchor_date ORDER BY model_version, book_type, anchor_date"
            rows = [dict(r._mapping) for r in conn.execute(text(sql), params).fetchall()]
            books: dict = {}
            # Benchmark row sets are inputs to an active return, not books in their own right --
            # publishing them as separate "books" would put the market's return on the surface under
            # its own heading, which is the defect this machinery exists to prevent.
            bench_ret = {(r["model_version"], r["book_type"][:-len(BENCH_SUFFIX)], r["anchor_date"]):
                         (r["book_ret"], r["scored"], r["n"])
                         for r in rows if r["book_type"].endswith(BENCH_SUFFIX)}
            rows = [r for r in rows if not r["book_type"].endswith(BENCH_SUFFIX)]
            for r in rows:
                key = (r["model_version"], r["book_type"])
                b = books.setdefault(key, {"anchors": [], "returns": [], "backtest_returns": []})
                # ACTIVE return for benchmark-relative books. The absolute return of a long-only
                # equity book is market beta; see BENCHMARK_RELATIVE_BOOKS.
                if is_benchmark_relative(r["book_type"]):
                    bk = (r["model_version"], r["book_type"], r["anchor_date"])
                    bench = bench_ret.get(bk)
                    if bench is None:
                        # REFUSE rather than fall back to the absolute number.
                        r["book_ret"] = None
                        r["benchmark_missing"] = True
                    else:
                        r["book_ret"] = r["book_ret"] - bench[0]
                        r["benchmark_ret"] = bench[0]
                    r["readout"] = "ACTIVE (book - sector-matched benchmark)"
                matured = r["anchor_date"] <= cutoff
                fully_settled = matured and r["scored"] == r["n"]
                current = _book_anchor_digest(conn, r["anchor_date"], r["model_version"], r["book_type"])
                comm = _get_commitment(conn, _COMMIT_LEDGER_BOOK, r["anchor_date"], r["model_version"], r["book_type"])
                committed = (comm or {}).get("committed_digest")
                committed_at = (comm or {}).get("committed_at")
                # HONESTY GUARD (1): forward vs backtest by seal timing — a settled return only counts as
                # FORWARD validation if the seal predates the outcome window; otherwise it is a backtest anchor.
                prov = anchor_provenance(r["anchor_date"], committed_at)
                b["anchors"].append({
                    "anchor_date": r["anchor_date"], "n_positions": int(r["n"] or 0),
                    "settled_positions": int(r["scored"] or 0),
                    "matures_on": (datetime.fromisoformat(r["anchor_date"]).date()
                                   + timedelta(days=horizon)).isoformat(),
                    "status": "settled" if fully_settled else ("matured" if matured else "sealed"),
                    # F3b: what share of the book's GROSS actually settled. A matured anchor stuck
                    # below 1.0 is one the record would otherwise drop without saying so.
                    "settled_weight_fraction": (
                        round(float(r["settled_weight"]) / float(r["gross_weight"]), 4)
                        if r.get("gross_weight") else None),
                    "provenance": prov,     # 'forward' | 'backtest' | 'unverified'
                    "commitment_digest": committed or current,      # immutable write-once seal (legacy: current)
                    "current_digest": current,
                    "commitment_verified": (committed == current) if committed else None,
                    "committed_at": committed_at,
                    "book_return_365d": (round(float(r["book_ret"]), 5) if fully_settled else None),
                })
                if fully_settled and r["book_ret"] is not None:
                    # Forward-sealed settled returns feed `performance`; backtest/unverified settled returns
                    # feed `backtest_performance` ONLY — never the forward headline.
                    (b["returns"] if prov == "forward" else b["backtest_returns"]).append(float(r["book_ret"]))
    except Exception as e:
        log.warning("book_public_record failed: %s", e)
        return {"ok": False, "error": str(e), "books": []}

    out_books = []
    for (mv, bt), b in books.items():
        # `performance` is FORWARD-sealed settled returns only (never backtest anchors).
        perf = pm._perf(b["returns"], 1.0) if len(b["returns"]) >= 2 else None
        backtest_perf = pm._perf(b["backtest_returns"], 1.0) if len(b["backtest_returns"]) >= 2 else None
        out_books.append({
            "model_version": mv, "book_type": bt,
            "reasoning_model": reasoning_model_for(mv),
            "llm_provenance": llm_provenance(mv),   # 'llm_current' | 'llm_dated' | 'deterministic'
            "n_anchors": len(b["anchors"]), "anchors": b["anchors"],
            "performance": perf,
            # Backtest-anchor returns kept STRICTLY separate — surfaced only in a labeled "backtest" area,
            # never as forward validation. A single backtest anchor (n<2) still has no aggregate perf but its
            # per-anchor `book_return_365d` + `provenance: backtest` is carried for honest, badged display.
            "backtest_performance": backtest_perf,
            "has_settled_backtest": len(b["backtest_returns"]) > 0,
            "performance_note": None if perf else
            "No forward-sealed anchor has settled to the horizon yet — no forward performance is claimed. "
            "(Any backtest anchors are shown separately and never counted as forward validation.)",
        })
    return {"ok": True, "horizon_days": horizon,
            "as_of": datetime.now(timezone.utc).date().isoformat(), "maturity_cutoff": cutoff,
            "universe": DEFAULT_UNIVERSE, "books": out_books,
            "current_llm_model": CURRENT_LLM_MODEL,
            "forward_guard": {"grace_days": FORWARD_SEAL_GRACE_DAYS,
                              "rule": "A timely database seal remains unverified. Forward status additionally "
                                      "requires an external timestamp attestation; none is implemented, so "
                                      "database-only anchors are excluded from forward performance."},
            "disclaimer": "Paper/prop book — target weights only. No trade was placed and no capital moved. "
                          "IN-SAMPLE construction; forward performance is unavailable pending external "
                          "timestamp attestation."}


def _resolve_book_mv(conn, book_type: str, model_version: str | None) -> str | None:
    """The model_version to use for a book_type: the caller's if given, else the arm with the most recent
    anchor for that book_type (a book_type can exist under multiple arms)."""
    if model_version:
        return model_version
    try:
        return conn.execute(text(
            "SELECT model_version FROM paper_book_positions WHERE book_type=:bt "
            "ORDER BY anchor_date DESC LIMIT 1"), {"bt": book_type}).scalar()
    except Exception:
        conn.rollback()
        return None


def latest_book_positions(book_type: str, model_version: str | None = None) -> dict:
    """Current target weights per name at the LATEST anchor for a book — the Pro replication surface (weights are
    NOT public). Returns {ok, book_type, model_version, anchor_date, positions:[{symbol,weight,sector}], n}. Never
    raises. NOTE: PAPER target weights; observational ('the model holds'), never a recommendation to buy."""
    try:
        with get_engine().connect() as conn:
            _ensure_book_table(conn)
            mv = _resolve_book_mv(conn, book_type, model_version)
            if not mv:
                return {"ok": False, "error": "no_book", "book_type": book_type}
            anchor = conn.execute(text(
                "SELECT MAX(anchor_date) FROM paper_book_positions WHERE book_type=:bt AND model_version=:mv"),
                {"bt": book_type, "mv": mv}).scalar()
            rows = conn.execute(text(
                "SELECT symbol, weight, sector FROM paper_book_positions "
                "WHERE book_type=:bt AND model_version=:mv AND anchor_date=:a ORDER BY weight DESC NULLS LAST, symbol"),
                {"bt": book_type, "mv": mv, "a": anchor}).fetchall()
            comm = _get_commitment(conn, _COMMIT_LEDGER_BOOK, anchor, mv, book_type)
    except Exception as e:
        log.warning("latest_book_positions(%s) failed: %s", book_type, e)
        return {"ok": False, "error": str(e), "book_type": book_type}
    committed_at = (comm or {}).get("committed_at")
    return {"ok": True, "book_type": book_type, "model_version": mv, "anchor_date": anchor,
            "provenance": anchor_provenance(anchor, committed_at),
            "committed_at": committed_at, "commitment_digest": (comm or {}).get("committed_digest"),
            "reasoning_model": reasoning_model_for(mv), "llm_provenance": llm_provenance(mv),
            "n": len(rows),
            "positions": [{"symbol": s, "weight": (round(float(w), 6) if w is not None else None), "sector": sec}
                          for s, w, sec in rows],
            "disclaimer": "PAPER target weights on a model book — observational ('what the model holds'), not a "
                          "recommendation to buy. No trade was placed, no capital moved."}


def book_rebalances(book_type: str, model_version: str | None = None, limit: int = 6) -> dict:
    """The diff between consecutive anchors for a book (the monthly rebalance timeline): per name, whether it was
    added / removed / increased / decreased / held, with prev+new weights. The paid surface's core content. Never
    raises. Returns {ok, book_type, model_version, rebalances:[{anchor_date, prev_anchor, changes:[...]}]}."""
    try:
        with get_engine().connect() as conn:
            _ensure_book_table(conn)
            mv = _resolve_book_mv(conn, book_type, model_version)
            if not mv:
                return {"ok": False, "error": "no_book", "book_type": book_type}
            anchors = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT anchor_date FROM paper_book_positions WHERE book_type=:bt AND model_version=:mv "
                "ORDER BY anchor_date DESC LIMIT :lim"), {"bt": book_type, "mv": mv, "lim": limit + 1}).fetchall()]
            anchors = list(reversed(anchors))   # ascending
            weights_by_anchor: dict[str, dict] = {}
            for a in anchors:
                rows = conn.execute(text(
                    "SELECT symbol, weight FROM paper_book_positions "
                    "WHERE book_type=:bt AND model_version=:mv AND anchor_date=:a"),
                    {"bt": book_type, "mv": mv, "a": a}).fetchall()
                weights_by_anchor[a] = {s: float(w) for s, w in rows if w is not None}
    except Exception as e:
        log.warning("book_rebalances(%s) failed: %s", book_type, e)
        return {"ok": False, "error": str(e), "book_type": book_type}

    rebalances = []
    for i in range(1, len(anchors)):
        prev, cur = weights_by_anchor[anchors[i - 1]], weights_by_anchor[anchors[i]]
        changes = []
        for sym in sorted(set(prev) | set(cur)):
            pw, nw = prev.get(sym, 0.0), cur.get(sym, 0.0)
            if abs(nw - pw) < 1e-6:
                change = "held"
            elif pw == 0.0:
                change = "added"
            elif nw == 0.0:
                change = "removed"
            else:
                change = "increased" if nw > pw else "decreased"
            if change != "held":
                changes.append({"symbol": sym, "change": change,
                                "prev_weight": round(pw, 6), "new_weight": round(nw, 6),
                                "delta": round(nw - pw, 6)})
        changes.sort(key=lambda c: abs(c["delta"]), reverse=True)
        rebalances.append({"anchor_date": anchors[i], "prev_anchor": anchors[i - 1],
                           "n_changes": len(changes), "changes": changes})
    return {"ok": True, "book_type": book_type, "model_version": mv,
            "reasoning_model": reasoning_model_for(mv), "llm_provenance": llm_provenance(mv),
            "rebalances": list(reversed(rebalances))}   # most-recent first


def status(region: str = "us", model_version: str | None = None) -> dict:
    """FREE. Ledger coverage: rows per anchor, matured vs pending — for EVERY arm by default (pass
    `model_version` to narrow). Reporting one hard-coded arm hid the frontier arm entirely."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=365)).isoformat()
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            sql = ("SELECT model_version, anchor_date, COUNT(*) AS n, "
                   "SUM(CASE WHEN realized_365d IS NOT NULL THEN 1 ELSE 0 END) AS scored "
                   "FROM signal_forward_ledger ")
            params: dict = {}
            if model_version:
                sql += "WHERE model_version=:mv "
                params["mv"] = model_version
            sql += "GROUP BY model_version, anchor_date ORDER BY model_version, anchor_date"
            rows = [dict(r._mapping) for r in conn.execute(text(sql), params).fetchall()]
    except Exception as e:
        log.warning("status failed: %s", e)
        return {"ok": False, "error": str(e), "arms": {}}

    arms: dict[str, dict] = {}
    for r in rows:
        a = arms.setdefault(r["model_version"], {"model_version": r["model_version"], "total_rows": 0, "anchors": []})
        a["total_rows"] += int(r["n"] or 0)
        a["anchors"].append({"anchor_date": r["anchor_date"], "n": int(r["n"] or 0),
                             "scored": int(r["scored"] or 0)})
    return {"ok": True, "matured_cutoff": cutoff,
            "total_rows": sum(a["total_rows"] for a in arms.values()),
            "arms": list(arms.values())}


# ---------------------------------------------------------------------------
# E1 — the ledger AS a public, auditable record.
#
# The credibility claim is "these predictions were sealed before the outcome
# existed." Publishing an IC number alone asks the reader to take that on faith.
# The SHA-256 digest makes it checkable: it hashes the sealed prediction rows for
# an anchor (outcome columns excluded), so the published digest can be re-derived
# later from the disclosed rows and a changed prediction changes the digest.
#
# BUT a digest recomputed from the CURRENT rows only proves the current content —
# it does not, by itself, prove the rows were not changed after sealing (persist
# does DELETE-then-INSERT). So the digest is CAPTURED WRITE-ONCE at first seal in
# `ledger_seal_commitments` and republished from there. The published commitment
# is therefore immutable, and any later drift of the underlying rows is DETECTABLE
# (recomputed digest != committed digest -> `commitment_verified: false`). That is
# the actual commitment: you cannot un-commit, you can only be caught changing.
# ---------------------------------------------------------------------------

# Columns covered by the commitment digest — the PREDICTION only. Outcome columns
# (realized_365d, scored_at) are deliberately excluded so the digest is stable
# from seal time through settlement.
_DIGEST_COLUMNS = (
    "spot", "implied_5y_cagr", "terminal_margin", "wacc", "value", "quality", "momentum", "macro_regime_tilt",
    "llm_holistic_read", "assumption_value_gap", "assumption_value_gap_base", "assumption_convexity", "beat_logodds",
    "bull_case_gap", "bear_case_gap", "dcf_sensitivity_span", "sellside_revision_momentum",
)

_COMMIT_LEDGER_SIGNAL = "signal"
_COMMIT_LEDGER_BOOK = "paper_book"


def _ensure_commitments_table(conn) -> None:
    """Write-once seal commitments for BOTH ledgers (signal + paper-book). One row per
    (ledger, anchor, model_version, scope) — scope is '' for the signal ledger and the
    book_type for the paper book. Self-bootstrapping (no migration), like the ledgers."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS ledger_seal_commitments (
          ledger          TEXT NOT NULL,
          anchor_date     TEXT NOT NULL,
          model_version   TEXT NOT NULL,
          scope           TEXT NOT NULL DEFAULT '',
          committed_digest TEXT NOT NULL,
          n_rows          INTEGER,
          committed_at    {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (ledger, anchor_date, model_version, scope)
        )
    """))
    # Seal the UNIVERSE and the READOUT RULE alongside the digest.
    #
    # Both were unsealed: `universe` is stored on the ledger row but appears in no
    # WHERE clause, no unique index and not in the digest, so membership could
    # change invisibly; and lambda is deliberately never baked, so the seal locked
    # the inputs while leaving the readout free to be chosen after the outcome.
    #
    # These are added as COMMITMENT COLUMNS rather than as digest inputs on
    # purpose. Changing `_DIGEST_COLUMNS` or the digest recipe would make every one
    # of the existing verified commitments recompute to a different value — which
    # is indistinguishable from tampering, the exact signal the seal exists to
    # carry. Extending the commitment row is additive: old rows keep verifying and
    # simply carry NULL for the new fields.
    for col in ("universe_id TEXT", "universe_sha TEXT", "readout_rule TEXT"):
        try:
            with conn.begin_nested():
                conn.execute(text(f"ALTER TABLE ledger_seal_commitments ADD COLUMN {col}"))
        except Exception:
            pass  # already present
    conn.commit()


def _record_commitment(conn, ledger: str, anchor: str, model_version: str, scope: str,
                       digest: str | None, n: int,
                       universe_id: str | None = None,
                       universe_sha: str | None = None,
                       readout_rule: str | None = None) -> dict:
    """Capture the seal digest WRITE-ONCE. On first seal, insert it. On a later seal,
    do NOT overwrite — return the ORIGINAL commitment and whether the new digest still
    matches it (`verified`). Returns {committed_digest, committed_at, first_seal, verified,
    n_rows}. Never raises; the sealing write must not fail if the commitment write does.

    `universe_id` / `universe_sha` / `readout_rule` are sealed the same way: captured
    on first seal, never overwritten, and re-compared on later seals. A membership
    edit or a swapped primary readout therefore surfaces as `universe_drift` /
    `readout_drift` rather than being invisible. They are separate columns rather
    than digest inputs so that existing commitments keep verifying (changing the
    digest recipe would make every historical seal look tampered with).
    """
    if not digest:
        return {"committed_digest": None, "first_seal": False, "verified": None}
    try:
        _ensure_commitments_table(conn)
        row = conn.execute(text(
            "SELECT committed_digest, committed_at, n_rows, universe_id, universe_sha, readout_rule "
            "FROM ledger_seal_commitments "
            "WHERE ledger=:l AND anchor_date=:a AND model_version=:mv AND scope=:sc"),
            {"l": ledger, "a": anchor, "mv": model_version, "sc": scope}).fetchone()
        if row is None:
            conn.execute(text(
                "INSERT INTO ledger_seal_commitments (ledger, anchor_date, model_version, scope, "
                "committed_digest, n_rows, committed_at, universe_id, universe_sha, readout_rule) "
                "VALUES (:l,:a,:mv,:sc,:d,:n,:ts,:ui,:ush,:rr)"),
                {"l": ledger, "a": anchor, "mv": model_version, "sc": scope, "d": digest, "n": n,
                 "ts": datetime.now(timezone.utc).isoformat(),
                 "ui": universe_id, "ush": universe_sha, "rr": readout_rule})
            conn.commit()
            return {"committed_digest": digest, "committed_at": None, "first_seal": True,
                    "verified": True, "n_rows": n, "universe_id": universe_id,
                    "universe_sha": universe_sha, "readout_rule": readout_rule,
                    "universe_drift": False, "readout_drift": False}
        committed = row[0]
        verified = (committed == digest)
        # A committed universe/readout that no longer matches is reported, never
        # rewritten — same posture as the digest.
        universe_drift = bool(row[4] and universe_sha and row[4] != universe_sha)
        readout_drift = bool(row[5] and readout_rule and row[5] != readout_rule)
        if universe_drift:
            log.warning("SEAL UNIVERSE DRIFT: %s/%s/%s/%s committed=%s current=%s — "
                        "commitment PRESERVED", ledger, anchor, model_version, scope,
                        str(row[4])[:12], str(universe_sha)[:12])
        if readout_drift:
            log.warning("SEAL READOUT DRIFT: %s/%s/%s/%s committed=%r current=%r — "
                        "commitment PRESERVED", ledger, anchor, model_version, scope,
                        row[5], readout_rule)
        if not verified:
            log.warning("SEAL VIOLATION: %s ledger anchor %s/%s/%s digest changed after commitment "
                        "(committed=%s current=%s) — commitment PRESERVED, drift is now public.",
                        ledger, anchor, model_version, scope, committed[:12], digest[:12])
        return {"committed_digest": committed, "committed_at": row[1], "first_seal": False,
                "verified": verified, "n_rows": row[2],
                "universe_id": row[3], "universe_sha": row[4], "readout_rule": row[5],
                "universe_drift": universe_drift, "readout_drift": readout_drift}
    except Exception as e:
        log.warning("_record_commitment(%s/%s) failed softly: %s", ledger, anchor, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return {"committed_digest": None, "first_seal": False, "verified": None, "error": str(e)}


def _get_commitment(conn, ledger: str, anchor: str, model_version: str, scope: str = "") -> dict | None:
    """Read the write-once commitment for one (ledger, anchor, mv, scope), or None if the
    anchor was sealed before commitments existed (legacy) or never committed."""
    try:
        _ensure_commitments_table(conn)
        row = conn.execute(text(
            "SELECT committed_digest, committed_at, n_rows FROM ledger_seal_commitments "
            "WHERE ledger=:l AND anchor_date=:a AND model_version=:mv AND scope=:sc"),
            {"l": ledger, "a": anchor, "mv": model_version, "sc": scope}).fetchone()
        if not row:
            return None
        return {"committed_digest": row[0], "committed_at": row[1], "n_rows": row[2]}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def backfill_commitments() -> dict:
    """One-time, DELIBERATE (never auto): record a commitment NOW for every already-sealed
    anchor that lacks one — the signal ledger's (anchor, mv) and each paper book's
    (anchor, mv, book_type). `committed_at` is the backfill time, NOT the original seal date
    (an honest limitation: rows sealed before commitments existed can only be locked from now
    forward). Idempotent — skips anchors that already have a commitment. Never raises."""
    counts = {"signal": 0, "book": 0, "skipped": 0}
    try:
        with get_engine().connect() as conn:
            _ensure_commitments_table(conn)
            try:
                _ensure_table(conn)
                sig = conn.execute(text(
                    "SELECT DISTINCT anchor_date, model_version FROM signal_forward_ledger")).fetchall()
            except Exception:
                conn.rollback(); sig = []
            for anc, mv in sig:
                if _get_commitment(conn, _COMMIT_LEDGER_SIGNAL, anc, mv, "") is not None:
                    counts["skipped"] += 1; continue
                dig, n = _compute_signal_digest(conn, anc, mv)
                r = _record_commitment(conn, _COMMIT_LEDGER_SIGNAL, anc, mv, "", dig, n)
                counts["signal"] += 1 if r.get("first_seal") else 0
            try:
                _ensure_book_table(conn)
                bk = conn.execute(text(
                    "SELECT DISTINCT anchor_date, model_version, book_type FROM paper_book_positions")).fetchall()
            except Exception:
                conn.rollback(); bk = []
            for anc, mv, bt in bk:
                if _get_commitment(conn, _COMMIT_LEDGER_BOOK, anc, mv, bt) is not None:
                    counts["skipped"] += 1; continue
                dig = _book_anchor_digest(conn, anc, mv, bt)
                n = conn.execute(text("SELECT COUNT(*) FROM paper_book_positions "
                                      "WHERE anchor_date=:a AND model_version=:mv AND book_type=:bt"),
                                 {"a": anc, "mv": mv, "bt": bt}).scalar() or 0
                r = _record_commitment(conn, _COMMIT_LEDGER_BOOK, anc, mv, bt, dig, n)
                counts["book"] += 1 if r.get("first_seal") else 0
    except Exception as e:
        log.warning("backfill_commitments failed: %s", e)
        return {"ok": False, "error": str(e), **counts}
    return {"ok": True, **counts}


def _get_commitment_open(ledger: str, anchor: str, model_version: str, scope: str = "") -> dict | None:
    """_get_commitment with its own short-lived connection (for the read-path records)."""
    try:
        with get_engine().connect() as conn:
            return _get_commitment(conn, ledger, anchor, model_version, scope)
    except Exception:
        return None


def _compute_signal_digest(conn, anchor_date: str, model_version: str,
                           scope: str = "") -> tuple[str | None, int]:
    """(digest, n) over the signal ledger's sealed prediction columns for one
    (anchor, arm, SCOPE). Shared by anchor_digest (read) and the seal-time
    commitment (write).

    `scope` defaults to "" and every pre-existing row is "", so the row set behind
    every historical digest is unchanged byte-for-byte — which is the only reason
    this can be added to a table backing a published record. Scope deliberately
    does NOT enter the canonical string below: changing the recipe would make every
    historical seal look tampered with, the exact failure it exists to detect.

    Without this, a 3-name smoke run and the 47-name real run at one anchor were
    indistinguishable, so the second seal broke the first one's commitment.
    """
    rows = conn.execute(text(
        "SELECT * FROM signal_forward_ledger WHERE anchor_date=:a AND model_version=:mv "
        "AND COALESCE(scope,'')=:sc ORDER BY symbol"),
        {"a": anchor_date, "mv": model_version, "sc": scope or ""}).fetchall()
    h = hashlib.sha256()
    n = 0
    for r in rows:
        d = dict(r._mapping)
        parts = [str(d.get("symbol") or ""), str(d.get("region") or ""), anchor_date, model_version]
        for c in _DIGEST_COLUMNS:
            v = d.get(c)
            parts.append("" if v is None else f"{float(v):.6f}")
        h.update(("|".join(parts) + "\n").encode())
        n += 1
    return (h.hexdigest() if n else None), n


def sealed_signal_rows(anchor_date: str, model_version: str = FRONTIER_LEDGER_MODEL_VERSION) -> dict:
    """The 'verify it yourself' payload for the signal ledger (design §3.3b): the sealed PREDICTION rows for one
    (anchor, arm) — symbol + region + the digest columns only (NO outcome, NO book weights) — plus the exact
    canonical-string recipe and the committed digest, so a skeptic can re-derive the SHA-256 and confirm it
    matches. Publishing the signal components is safe (they are research signals, not the rivalrous book weights).
    Never raises."""
    try:
        with get_engine().connect() as conn:
            _ensure_table(conn)
            rows = conn.execute(text(
                "SELECT * FROM signal_forward_ledger WHERE anchor_date=:a AND model_version=:mv ORDER BY symbol"),
                {"a": anchor_date, "mv": model_version}).fetchall()
            out_rows = []
            for r in rows:
                d = dict(r._mapping)
                rec = {"symbol": d.get("symbol"), "region": d.get("region") or ""}
                for c in _DIGEST_COLUMNS:
                    rec[c] = d.get(c)
                out_rows.append(rec)
            dig, n = _compute_signal_digest(conn, anchor_date, model_version)
            comm = _get_commitment(conn, _COMMIT_LEDGER_SIGNAL, anchor_date, model_version, "")
    except Exception as e:
        log.warning("sealed_signal_rows(%s) failed: %s", anchor_date, e)
        return {"ok": False, "error": str(e), "anchor_date": anchor_date}
    committed = (comm or {}).get("committed_digest")
    return {
        "ok": True, "anchor_date": anchor_date, "model_version": model_version,
        "reasoning_model": reasoning_model_for(model_version), "llm_provenance": llm_provenance(model_version),
        "n": n, "rows": out_rows,
        "current_digest": dig, "committed_digest": committed,
        "committed_at": (comm or {}).get("committed_at"),
        "commitment_verified": (committed == dig) if committed else None,
        "provenance": anchor_provenance(anchor_date, (comm or {}).get("committed_at")),
        # The EXACT recipe a reader recomputes to confirm the digest — must match _compute_signal_digest.
        "digest_recipe": {
            "hash": "sha256",
            "columns_prefix": ["symbol", "region", "anchor_date", "model_version"],
            "digest_columns": list(_DIGEST_COLUMNS),
            "float_format": "%.6f (empty string for null)",
            "field_delimiter": "|",
            "row_terminator": "\\n",
            "row_order": "symbols sorted ascending",
            "note": "For each row, join [symbol, region, anchor_date, model_version, *digest_columns] with '|' "
                    "(nulls -> '', floats -> 6dp), append '\\n', concatenate all rows in symbol order, "
                    "sha256(utf-8) -> hex. Outcome columns are excluded so the digest is stable through settlement.",
        },
    }


def anchor_digest(anchor_date: str, model_version: str = LEDGER_MODEL_VERSION) -> dict:
    """SHA-256 over the CURRENT sealed predictions for one (anchor, arm) — the re-derivable
    digest. For the immutable published commitment + a tamper check, see public_record's
    `commitment_digest` / `commitment_verified` (which reads the write-once record).

    Deterministic: symbols sorted, floats fixed to 6dp, outcome columns excluded.
    Returns {ok, anchor_date, model_version, n, digest}. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            _ensure_table(conn)
            digest, n = _compute_signal_digest(conn, anchor_date, model_version)
    except Exception as e:
        log.warning("anchor_digest(%s) failed: %s", anchor_date, e)
        return {"ok": False, "error": str(e), "anchor_date": anchor_date}
    return {"ok": True, "anchor_date": anchor_date, "model_version": model_version,
            "n": n, "digest": digest}


def public_record(*, horizon: int = 365, model_version: str | None = None) -> dict:
    """The E1 product object: a publishable, auditable summary of the forward ledger.

    Deliberately honest about maturity — an arm whose anchors have not matured
    reports `status: "sealed"` with zero performance numbers rather than an
    in-sample stand-in. Scored numbers appear only once real anchors settle.
    Never raises; a failure returns ok=False with an empty record."""
    st = status(model_version=model_version)
    if not st.get("ok"):
        return {"ok": False, "error": st.get("error"), "horizon": horizon, "arms": []}

    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=horizon)).isoformat()
    arms = []
    for arm in st.get("arms", []):
        mv = arm["model_version"]
        anchors = []
        for a in arm.get("anchors", []):
            matured = a["anchor_date"] <= cutoff
            current = anchor_digest(a["anchor_date"], mv).get("digest")
            comm = _get_commitment_open(_COMMIT_LEDGER_SIGNAL, a["anchor_date"], mv, "")
            committed = (comm or {}).get("committed_digest")
            committed_at = (comm or {}).get("committed_at")
            anchors.append({
                "anchor_date": a["anchor_date"],
                "sealed_predictions": a["n"],
                "settled": a["scored"],
                "matures_on": (datetime.fromisoformat(a["anchor_date"]).date()
                               + timedelta(days=horizon)).isoformat(),
                "status": "settled" if (matured and a["scored"]) else ("matured" if matured else "sealed"),
                "provenance": anchor_provenance(a["anchor_date"], committed_at),
                # The immutable write-once commitment (falls back to the current digest for
                # anchors sealed before commitments existed). `commitment_verified` is the
                # tamper check: current rows still hash to the committed digest.
                "commitment_digest": committed or current,
                "current_digest": current,
                "commitment_verified": (committed == current) if committed else None,
                "committed_at": committed_at,
            })
        # HONESTY GUARD (1): only score FORWARD-settled anchors — score_forward filters backtest anchors out.
        scored = score_forward(horizon=horizon, model_version=mv) if any(
            x["status"] == "settled" and x["provenance"] == "forward" for x in anchors) else None
        arms.append({
            "model_version": mv,
            "reasoning_model": reasoning_model_for(mv),
            "llm_provenance": llm_provenance(mv),   # 'llm_current' | 'llm_dated' | 'deterministic'
            "total_sealed": arm["total_rows"],
            "anchors": anchors,
            "performance": scored if (scored and scored.get("ensemble_ic")) else None,
            "performance_note": None if (scored and scored.get("ensemble_ic"))
            else "No forward-sealed anchor has matured to the scoring horizon yet — no performance is claimed.",
        })

    return {
        "ok": True,
        "horizon_days": horizon,
        "as_of": today.isoformat(),
        "maturity_cutoff": cutoff,
        "universe": DEFAULT_UNIVERSE,
        "arms": arms,
        "current_llm_model": CURRENT_LLM_MODEL,
        "forward_guard": {"grace_days": FORWARD_SEAL_GRACE_DAYS,
                          "rule": "A timely database seal remains unverified. Forward status additionally "
                                  "requires an external timestamp attestation; none is implemented, so "
                                  "database-only anchors are excluded from forward performance."},
        "methodology": {
            "leak_proof": "Database commitments preserve row consistency but do not prove seal time. Until "
                          "external timestamp attestation exists, no anchor contributes forward performance.",
            "commitment": "Each anchor's SHA-256 digest (over its sealed prediction rows, outcome columns "
                          "excluded) is captured WRITE-ONCE at seal time; the published commitment is "
                          "rechecked for row consistency but is not treated as external proof of time.",
            "metric": "Spearman rank IC of the equal-weight seat ensemble against the realized forward "
                      "return, orthogonalized to a 50/50 value+quality composite.",
            "no_survivorship": "The universe is fixed at the anchor date; names are never dropped after "
                               "the fact.",
        },
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    if mode == "snapshot":
        anchor = sys.argv[2] if len(sys.argv) > 2 else None
        print(json.dumps(persist_forward_snapshot(anchor=anchor), indent=2, default=str))
    elif mode == "score":
        mv = sys.argv[2] if len(sys.argv) > 2 else LEDGER_MODEL_VERSION
        print(json.dumps(score_forward(model_version=mv), indent=2, default=str))
    elif mode == "settle":
        print(json.dumps(settle(), indent=2, default=str))
    elif mode == "record":
        print(json.dumps(public_record(), indent=2, default=str))
    elif mode == "digest":
        print(json.dumps(anchor_digest(sys.argv[2]), indent=2, default=str))
    elif mode == "backfill_seats":
        print(json.dumps(backfill_det_seats(), indent=2, default=str))
    elif mode == "backfill_commitments":
        print(json.dumps(backfill_commitments(), indent=2, default=str))
    elif mode == "book_snapshot":
        # book_snapshot [model_version] [book_type]  -> construct+persist the paper book at the latest anchor
        mv = sys.argv[2] if len(sys.argv) > 2 else LEDGER_MODEL_VERSION
        bt = sys.argv[3] if len(sys.argv) > 3 else "ls"
        print(json.dumps(persist_book_snapshot(model_version=mv, book_type=bt), indent=2, default=str))
    elif mode == "settle_book":
        print(json.dumps(settle_book(), indent=2, default=str))
    elif mode == "book_record":
        print(json.dumps(book_public_record(), indent=2, default=str))
    else:
        print(json.dumps(status(), indent=2, default=str))


# ---- BENCHMARK-RELATIVE BOOKS --------------------------------------------------------------------
# A long-only equity book's ABSOLUTE return is market beta. `qv_active:v1` measured standalone shows
# market beta 1.011, R^2 0.835, FF5+MOM alpha -0.02% at t -0.01 -- as clean a null as this stack has
# produced. Publishing `SUM(weight * realized)` for such a book therefore publishes THE MARKET'S
# RETURN AS THE STRATEGY'S. `persist_qv_active_book` has always warned about this in its docstring,
# but nothing in the read path acted on it: every book_type was summed the same way.
#
# Caught 2026-08-02 while building the daily-mark layer, BEFORE any long-only anchor matured (the
# first settles ~2027-07), so nothing wrong was ever published. The fix stores the benchmark AS ITS
# OWN SEALED BOOK under `<book_type>__bench`, which means it settles through the same `settle_book`
# path, uses the same `_fwd_return_any`, and is auditable by the same digest machinery. Active return
# is then simply book minus benchmark, with both sides settled by identical code.

BENCH_SUFFIX = "__bench"

# book_type -> what its published number MUST be measured against.
BENCHMARK_RELATIVE_BOOKS = {
    "qv_active_lo": "sector_matched_universe",
    "qv_calib_lo": "sector_matched_universe",
    "qv_excl_lo": "sector_matched_universe",
}


def is_benchmark_relative(book_type: str) -> bool:
    return book_type in BENCHMARK_RELATIVE_BOOKS


def bench_book_type(book_type: str) -> str:
    return f"{book_type}{BENCH_SUFFIX}"


def sector_matched_benchmark(scores: dict, sectors: dict, *, min_names: int = 12) -> dict:
    """Equal weight WITHIN each qualifying sector, then equal weight ACROSS sectors. Sums to 1.

    This is the same construction the backtest measured the active return against, reproduced here so
    the forward track and the research number mean the same thing. Sectors below `min_names` are
    excluded exactly as the book's own construction excludes them — a benchmark spanning sectors the
    book cannot hold would not be a fair comparison in either direction."""
    bysec: dict = {}
    for s in scores:
        bysec.setdefault(sectors.get(s) or "_UNK_", []).append(s)
    qual = {k: v for k, v in bysec.items() if len(v) >= min_names}
    if not qual:
        return {}
    n_sec = len(qual)
    out: dict = {}
    for _sec, syms in qual.items():
        w = 1.0 / (n_sec * len(syms))
        for s in syms:
            out[s] = out.get(s, 0.0) + w
    return out


def persist_benchmark_book(conn, anchor: str, model_version: str, book_type: str,
                           scores: dict, sectors: dict, region: str = "us") -> dict:
    """Seal the benchmark for a benchmark-relative book, as its own book_type. Never raises."""
    if not is_benchmark_relative(book_type):
        return {"ok": True, "skipped": "not benchmark-relative"}
    try:
        bw = sector_matched_benchmark(scores, sectors)
        if not bw:
            return {"ok": False, "error": "degenerate_benchmark"}
        diag, commit = _persist_book(conn, anchor, model_version, bench_book_type(book_type),
                                     bw, sectors, region)
        return {"ok": True, "n_positions": len(bw), "book_type": bench_book_type(book_type),
                "commitment_digest": (commit or {}).get("committed_digest"),
                "first_seal": (commit or {}).get("first_seal")}
    except Exception as e:  # noqa: BLE001
        log.warning("persist_benchmark_book(%s, %s) failed: %s", anchor, book_type, e)
        return {"ok": False, "error": str(e)[:200]}
