#!/usr/bin/env python3
"""Universe-wide deep SEC companyfacts backfill (Expectations Engine PR-0.5).

Ingests ~20 years of XBRL fundamentals for the whole screener universe
(~2,500 US filers) into company_facts — the free substrate for the Phase-1
base-rate library (growth durability / margin fade / ROIC fade cohorts).
The live pipeline's demand-driven loader only covers ~500 symbols at 6 years
(DOCLOADER_FACTS_YEARS_BACK=6, self-imposed); this script widens both.

RUNS IN PROD ONLY (the batch insert uses Postgres json_to_recordset; needs
the SEC-friendly egress + Neon DB on Fly):

    fly ssh console -a api-morning-silence-6501 -C \
      "sh -c 'cd /app/services/api && python scripts/backfill_company_facts_universe.py --limit 50 --dry-run'"

Resumable: symbols are processed in alphabetical order; --start-after SYMBOL
continues a stopped run, and symbols whose company_facts history already
reaches deep (MIN(period_end) older than --deep-years) are skipped unless
--force. Logical-dedup: only facts whose (concept, unit, period_end, accn)
key is NOT already in company_facts are inserted, so re-runs and overlap
with the live loader never duplicate rows (fact_hash alone would not dedup
across runs — it hashes target_run_ts).

════════════════════════════════════════════════════════════════════════════
CRITICAL GUARD — concept-alias shadowing (the regression found 2026-07-02)
════════════════════════════════════════════════════════════════════════════
forward_model._fetch_concept resolves each metric through a PRIORITY LIST of
XBRL concept aliases and takes the FIRST alias that has any rows (e.g.
revenue tries "Revenues" before "RevenueFromContractWithCustomer..."). A
deep backfill can insert rows for a DEPRECATED alias that sits earlier in
the list than the modern tag a filer uses today (e.g. 2009-2017
"SalesRevenueNet"/"Revenues" rows for a filer that now tags
RevenueFromContractWithCustomerExcludingAssessedTax). The first-match rule
then resolves the metric to the deprecated alias — whose newest row is
years old — silently truncating the live LA's fundamental history.

Guard: every symbol is probed (per-metric resolved concept + latest
period_end via the real _fetch_concept) BEFORE and AFTER its ingest. Any
metric whose latest period_end regressed is a shadowing violation; the
repair deletes ONLY this campaign's rows for the offending (symbol,
concept) — identified by target_run_ts == --campaign-ts — and re-verifies.
Repair LOOPS because shadowing CASCADES (observed on AMD in the first prod
run): after deleting the first offending alias's rows, the NEXT deprecated
alias in the priority list (also backfilled) can take over — iterate until
the before-state is restored or nothing deletable remains. Violations +
repairs land in the JSON report either way.

BOTH TABLES: docloader.insert_company_facts dual-writes every batch into
company_facts_canonical, and forensic_signals._fetch_annual_series reads
canonical FIRST — so the probe covers BOTH readers (raw via
forward_model._fetch_concept + canonical via the forensic first-alias-with-
2-FY-rows rule) and the repair deletes the campaign's rows from BOTH
tables. A raw-only repair would leave the live forensic engine (Beneish /
Piotroski / accruals in the LA quant briefing) permanently shadowed while
the guard reports fixed.

--repair-pass mode: probe + repair WITHOUT ingesting (no SEC calls) — for
sweeping cascade residuals left on symbols processed before the cascade fix
(and canonical residuals left by the raw-only repair). Without a
before-snapshot it uses the shadowing signature directly, in each table:
the resolved (first-match) alias's latest period_end is older than another
alias's latest AND the resolved alias has campaign rows in that table.

RESUME SAFETY: guard verification per symbol is recorded in
xe_backfill_guard_state (created if missing). On resume, a symbol that is
already_deep but has NO recorded verification (a prior run died between
ingest and probe) is re-probed via the snapshot-free repair-pass before
being skipped — a crash can't skip the guard forever.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, ".")

# ── Env must be set BEFORE importing docloader (module-level constants) ─────
_YEARS_BACK_DEFAULT = "20"
os.environ.setdefault("DOCLOADER_FACTS_YEARS_BACK", _YEARS_BACK_DEFAULT)
# The per-symbol row cap keeps only the MOST RECENT rows — with the full
# concept firehose a 20y payload blows through even 20k rows/symbol (AAPL:
# 19,976 rows reached only 2012 on the first prod run) and silently drops
# the old history this backfill exists to fetch.
os.environ.setdefault("DOCLOADER_FACTS_MAX_ROWS_PER_SYMBOL", "20000")

# Concepts allowlist: default to the aliases the models actually read
# (forward_model._CONCEPT_MAP — revenue/margins/ROIC/shares/debt etc., the
# exact inputs the Phase-1 base-rate cohorts need). This cuts companyfacts
# volume ~10× so 20 years fit under the cap, and shrinks the shadowing
# surface. Pass --all-concepts (or preset DOCLOADER_FACTS_CONCEPTS) to
# override. forward_model must be imported BEFORE docloader so the env is
# set when docloader reads it — forward_model does not import docloader.
from app.engines.forward_model import _CONCEPT_MAP, _fetch_concept  # noqa: E402

if "--all-concepts" not in sys.argv:
    _ALLOWLIST = sorted({c for aliases in _CONCEPT_MAP.values() for c in aliases})
    os.environ.setdefault("DOCLOADER_FACTS_CONCEPTS", ",".join(_ALLOWLIST))

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.engines import docloader  # noqa: E402

# 10 validation names spanning tag regimes: big tech (modern rev tags),
# banks (NII aggregates), energy/pharma (EBT-only), staples, retail.
DEFAULT_PROBE_SYMBOLS = ["AAPL", "MSFT", "GOOGL", "META", "NVDA",
                         "JPM", "XOM", "PFE", "WMT", "KO"]


# ---------------------------------------------------------------------------
# Probe + shadowing detection (pure helpers — unit-tested)
# ---------------------------------------------------------------------------

def probe_symbol(conn, symbol: str) -> dict[str, dict]:
    """Resolve every _CONCEPT_MAP metric through the real _fetch_concept.
    Returns {metric: {concept, latest_period_end, n_rows}} for metrics that
    resolve; unresolved metrics are absent."""
    out: dict[str, dict] = {}
    for metric, concepts in _CONCEPT_MAP.items():
        rows = _fetch_concept(symbol, conn, concepts, limit=25)
        if not rows:
            continue
        matched = None
        for c in concepts:
            probe = _fetch_concept(symbol, conn, [c], limit=1)
            if probe:
                matched = c
                break
        out[metric] = {
            "concept": matched,
            "latest_period_end": max(str(pe)[:10] for pe, _ in rows),
            "n_rows": len(rows),
        }
    return out


def _canonical_available(conn) -> bool:
    """Catalog check (never a failing SELECT — that would poison the PG
    transaction the caller keeps using)."""
    try:
        if conn.engine.dialect.name == "sqlite":
            row = conn.execute(text(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='company_facts_canonical'"
            )).fetchone()
        else:
            row = conn.execute(text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_name='company_facts_canonical' LIMIT 1"
            )).fetchone()
        return bool(row)
    except Exception:
        return False


def _canonical_alias_stats(conn, symbol: str, concept: str) -> tuple[str | None, int]:
    """(latest_period_end, n_distinct_FY_periods) for one alias in
    company_facts_canonical — the table forensic_signals reads FIRST."""
    try:
        rows = conn.execute(text(
            "SELECT period_end FROM company_facts_canonical "
            "WHERE symbol = :s AND concept = :c AND fp = 'FY' "
            "  AND value IS NOT NULL "
            "ORDER BY period_end DESC LIMIT 25"
        ), {"s": symbol, "c": concept}).fetchall()
    except Exception:
        return None, 0
    periods = sorted({str(r[0])[:10] for r in rows if r[0] is not None}, reverse=True)
    if not periods:
        return None, 0
    return periods[0], len(periods)


def probe_symbol_canonical(conn, symbol: str) -> dict[str, dict]:
    """Mirror the CANONICAL reader (forensic_signals._fetch_annual_series):
    company_facts_canonical is preferred over raw, and the FIRST alias with
    >= 2 deduped FY rows wins the race. Returns the same shape as
    probe_symbol; {} when the canonical table is absent."""
    if not _canonical_available(conn):
        return {}
    out: dict[str, dict] = {}
    for metric, concepts in _CONCEPT_MAP.items():
        for c in concepts:
            latest, n = _canonical_alias_stats(conn, symbol, c)
            if latest is not None and n >= 2:
                out[metric] = {"concept": c, "latest_period_end": latest,
                               "n_rows": n}
                break
    return out


def detect_regressions(before: dict[str, dict], after: dict[str, dict]) -> list[dict]:
    """Compare probe snapshots. A regression = a metric that resolved before
    whose latest period_end moved BACKWARD after ingest (the shadowing
    signature: an older alias now wins the first-match race)."""
    regressions = []
    for metric, b in before.items():
        a = after.get(metric)
        if a is None:
            regressions.append({
                "metric": metric, "kind": "lost_resolution",
                "before_concept": b["concept"], "before_latest": b["latest_period_end"],
            })
            continue
        if a["latest_period_end"] < b["latest_period_end"]:
            regressions.append({
                "metric": metric, "kind": "latest_period_regressed",
                "before_concept": b["concept"], "before_latest": b["latest_period_end"],
                "after_concept": a["concept"], "after_latest": a["latest_period_end"],
            })
    return regressions


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

def _existing_fact_keys(conn, symbol: str) -> set[tuple]:
    rows = conn.execute(text(
        "SELECT concept, unit, period_end, accn FROM company_facts "
        "WHERE symbol = :s"
    ), {"s": symbol}).fetchall()
    return {(str(r[0]), str(r[1]), str(r[2])[:10] if r[2] is not None else "",
             str(r[3]) if r[3] is not None else "") for r in rows}


def _row_key(f) -> tuple:
    return (str(f.concept), str(f.unit),
            f.period_end.date().isoformat() if f.period_end else "",
            str(f.accn) if f.accn else "")


def ingest_symbol(symbol: str, campaign_ts: datetime) -> dict:
    """Fetch + insert only logically-new facts for one symbol."""
    facts = docloader._extract_fact_rows_for_symbol(symbol, target_run_ts=campaign_ts)
    if not facts:
        return {"symbol": symbol, "fetched": 0, "inserted": 0, "skipped_existing": 0}
    with get_engine().connect() as conn:
        existing = _existing_fact_keys(conn, symbol)
    fresh = [f for f in facts if _row_key(f) not in existing]
    inserted = dup = 0
    if fresh:
        inserted, dup = docloader.insert_company_facts(facts=fresh)
    return {"symbol": symbol, "fetched": len(facts), "inserted": inserted,
            "skipped_existing": len(facts) - len(fresh) + dup}


def repair_shadowing(conn, symbol: str, concept: str, campaign_ts: datetime) -> int:
    """Delete ONLY this campaign's rows for the shadowing (symbol, concept)
    — from BOTH company_facts AND company_facts_canonical (docloader
    dual-writes every batch into canonical, and forensic_signals reads
    canonical first; a raw-only delete leaves the live forensic engine
    shadowed while the guard reports fixed). target_run_ts is bound as an
    ISO string — SQLAlchemy's datetime binding uses a space separator that
    never matches ISO-T stored text on SQLite; Postgres TIMESTAMPTZ casts
    either form."""
    ts = campaign_ts.isoformat() if hasattr(campaign_ts, "isoformat") else str(campaign_ts)
    res = conn.execute(text(
        "DELETE FROM company_facts "
        "WHERE symbol = :s AND concept = :c AND target_run_ts = :ts"
    ), {"s": symbol, "c": concept, "ts": ts})
    deleted = int(getattr(res, "rowcount", 0) or 0)
    if _canonical_available(conn):
        try:
            res2 = conn.execute(text(
                "DELETE FROM company_facts_canonical "
                "WHERE symbol = :s AND concept = :c AND target_run_ts = :ts"
            ), {"s": symbol, "c": concept, "ts": ts})
            deleted += int(getattr(res2, "rowcount", 0) or 0)
        except Exception as e:
            print(f"  warn: canonical repair delete failed ({symbol}/{concept}): {e}")
    conn.commit()
    return deleted


def _detect_both(before: dict, after: dict,
                 before_canonical: dict | None,
                 after_canonical: dict) -> list[dict]:
    """Raw + canonical regressions in one list (canonical tagged)."""
    regressions = detect_regressions(before, after)
    if before_canonical:
        for reg in detect_regressions(before_canonical, after_canonical):
            reg["table"] = "canonical"
            regressions.append(reg)
    return regressions


def repair_cascading(eng, symbol: str, before: dict, campaign_ts: datetime,
                     max_iters: int = 8,
                     before_canonical: dict | None = None,
                     ) -> tuple[list[dict], list[dict]]:
    """Iteratively repair shadowing until the before-state is restored.

    Shadowing cascades: deleting the first offending alias's campaign rows
    can hand the first-match race to the NEXT deprecated alias that also
    gained campaign rows. Loop: probe → detect → delete offenders → repeat,
    until clean, nothing left to delete, or max_iters. With
    `before_canonical`, the canonical reader's resolution is verified too
    (repair_shadowing deletes from both tables either way).

    Returns (repairs, residual_regressions). Empty residual == fully fixed.
    """
    repairs: list[dict] = []
    for _ in range(max_iters):
        with eng.connect() as conn:
            after = probe_symbol(conn, symbol)
            after_c = probe_symbol_canonical(conn, symbol) if before_canonical else {}
        regressions = _detect_both(before, after, before_canonical, after_c)
        if not regressions:
            return repairs, []
        progressed = False
        seen_concepts: set[str] = set()
        for reg in regressions:
            bad_concept = reg.get("after_concept")
            if not bad_concept or bad_concept in seen_concepts:
                continue
            seen_concepts.add(bad_concept)
            with eng.connect() as conn:
                deleted = repair_shadowing(conn, symbol, bad_concept, campaign_ts)
            repairs.append({"symbol": symbol, "metric": reg["metric"],
                            "concept": bad_concept, "rows_deleted": deleted})
            if deleted:
                progressed = True
        if not progressed:
            break  # nothing deletable left — genuine loss or non-campaign cause
    with eng.connect() as conn:
        residual = _detect_both(
            before, probe_symbol(conn, symbol), before_canonical,
            probe_symbol_canonical(conn, symbol) if before_canonical else {})
    for r in residual:
        r["symbol"] = symbol
    return repairs, residual


def _alias_latest(conn, symbol: str, concept: str) -> str | None:
    rows = _fetch_concept(symbol, conn, [concept], limit=1)
    return str(rows[0][0])[:10] if rows else None


def _has_campaign_rows(conn, symbol: str, concept: str, campaign_ts: datetime) -> bool:
    ts = campaign_ts.isoformat() if hasattr(campaign_ts, "isoformat") else str(campaign_ts)
    row = conn.execute(text(
        "SELECT 1 FROM company_facts "
        "WHERE symbol = :s AND concept = :c AND target_run_ts = :ts LIMIT 1"
    ), {"s": symbol, "c": concept, "ts": ts}).fetchone()
    return bool(row)


def _has_campaign_rows_canonical(conn, symbol: str, concept: str,
                                 campaign_ts: datetime) -> bool:
    ts = campaign_ts.isoformat() if hasattr(campaign_ts, "isoformat") else str(campaign_ts)
    try:
        row = conn.execute(text(
            "SELECT 1 FROM company_facts_canonical "
            "WHERE symbol = :s AND concept = :c AND target_run_ts = :ts LIMIT 1"
        ), {"s": symbol, "c": concept, "ts": ts}).fetchone()
        return bool(row)
    except Exception:
        return False


def repair_pass_symbol(eng, symbol: str, campaign_ts: datetime,
                       max_iters: int = 8) -> list[dict]:
    """Snapshot-free cascade repair (for symbols processed before the
    cascade fix, and canonical residuals left by the raw-only repair).
    Shadowing signature, checked in BOTH tables against each table's own
    resolution rule: the resolved first-match alias's latest period_end is
    older than another alias's latest AND the resolved alias holds campaign
    rows in that table — deleting those can only restore pre-campaign
    behavior."""
    repairs: list[dict] = []
    for _ in range(max_iters):
        offenders: dict[str, str] = {}  # concept → metric (deduped across tables)
        with eng.connect() as conn:
            canonical_ok = _canonical_available(conn)
            for metric, concepts in _CONCEPT_MAP.items():
                # raw table — forward_model's first-alias-with-any-rows rule
                resolved = None
                resolved_latest = None
                best_latest = None
                for c in concepts:
                    latest = _alias_latest(conn, symbol, c)
                    if latest is None:
                        continue
                    if resolved is None:
                        resolved, resolved_latest = c, latest
                    if best_latest is None or latest > best_latest:
                        best_latest = latest
                if (resolved and best_latest and resolved_latest < best_latest
                        and _has_campaign_rows(conn, symbol, resolved, campaign_ts)):
                    offenders.setdefault(resolved, metric)
                # canonical table — forensic's first-alias-with-2-FY-rows rule
                if canonical_ok:
                    c_resolved = None
                    c_resolved_latest = None
                    c_best_latest = None
                    for c in concepts:
                        latest, n = _canonical_alias_stats(conn, symbol, c)
                        if latest is None:
                            continue
                        if c_resolved is None and n >= 2:
                            c_resolved, c_resolved_latest = c, latest
                        if c_best_latest is None or latest > c_best_latest:
                            c_best_latest = latest
                    if (c_resolved and c_best_latest
                            and c_resolved_latest < c_best_latest
                            and _has_campaign_rows_canonical(
                                conn, symbol, c_resolved, campaign_ts)):
                        offenders.setdefault(c_resolved, metric)
        if not offenders:
            return repairs
        for concept, metric in offenders.items():
            with eng.connect() as conn:
                deleted = repair_shadowing(conn, symbol, concept, campaign_ts)
            repairs.append({"symbol": symbol, "metric": metric,
                            "concept": concept, "rows_deleted": deleted})
            if not deleted:
                return repairs  # can't make progress
    return repairs


# ---------------------------------------------------------------------------
# Guard-verification state (resume safety)
# ---------------------------------------------------------------------------

def ensure_guard_state_table(conn) -> None:
    """Tiny per-symbol ledger of completed guard probes so a crash between
    ingest and probe can't skip the guard forever (the freshly-inserted deep
    rows make already_deep() true on resume). SQLite/PG compatible."""
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS xe_backfill_guard_state ("
        "  symbol      TEXT PRIMARY KEY,"
        "  verified_at TEXT"
        ")"
    ))
    conn.commit()


def guard_verified(conn, symbol: str) -> bool:
    try:
        row = conn.execute(text(
            "SELECT 1 FROM xe_backfill_guard_state WHERE symbol = :s LIMIT 1"
        ), {"s": symbol}).fetchone()
        return bool(row)
    except Exception:
        return False


def mark_guard_verified(conn, symbol: str) -> None:
    try:
        conn.execute(text(
            "INSERT INTO xe_backfill_guard_state (symbol, verified_at) "
            "VALUES (:s, :ts) "
            "ON CONFLICT (symbol) DO UPDATE SET verified_at = excluded.verified_at"
        ), {"s": symbol, "ts": datetime.now(timezone.utc).isoformat()})
        conn.commit()
    except Exception as e:
        print(f"  warn: guard-state upsert failed ({symbol}): {e}")


# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------

def load_universe() -> list[str]:
    """Screener universe ∪ company_profiles ∪ active coverage, alphabetical.
    (Delisted-CIK survivorship coverage is a known gap — needs a historical
    constituent source; tracked for Phase 1.)"""
    syms: set[str] = set()
    with get_engine().connect() as conn:
        for sql in (
            "SELECT DISTINCT symbol FROM user_screener_rankings",
            "SELECT DISTINCT symbol FROM company_profiles",
            "SELECT DISTINCT symbol FROM coverage_universe WHERE removed_at IS NULL",
        ):
            try:
                for (s,) in conn.execute(text(sql)).fetchall():
                    if s and s.strip() and "." not in s and len(s.strip()) <= 6:
                        syms.add(s.strip().upper())
            except Exception as e:
                print(f"  warn: universe query failed ({sql.split('FROM')[1].strip()}): {e}")
    return sorted(syms)


def already_deep(conn, symbol: str, deep_years: int) -> bool:
    row = conn.execute(text(
        "SELECT MIN(period_end) FROM company_facts WHERE symbol = :s"
    ), {"s": symbol}).fetchone()
    if not row or row[0] is None:
        return False
    cutoff_year = datetime.now(timezone.utc).year - deep_years
    return str(row[0])[:4].isdigit() and int(str(row[0])[:4]) <= cutoff_year


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Deep universe-wide companyfacts backfill")
    ap.add_argument("--symbols", help="comma-separated explicit symbols (skips universe load)")
    ap.add_argument("--limit", type=int, default=0, help="cap symbols processed (0 = all)")
    ap.add_argument("--start-after", default="", help="resume after this symbol (alphabetical)")
    ap.add_argument("--sleep", type=float, default=0.5, help="seconds between symbols")
    ap.add_argument("--deep-years", type=int, default=12,
                    help="skip symbols whose history already reaches back this many years")
    ap.add_argument("--force", action="store_true", help="ingest even already-deep symbols")
    ap.add_argument("--campaign-ts", default="2026-07-02T00:00:00+00:00",
                    help="fixed target_run_ts stamped on every inserted row — "
                         "keeps re-runs idempotent and makes repair deletes surgical")
    ap.add_argument("--no-repair", action="store_true",
                    help="report shadowing violations without deleting the offending rows")
    ap.add_argument("--all-concepts", action="store_true",
                    help="ingest every concept (default: the _CONCEPT_MAP allowlist)")
    ap.add_argument("--repair-pass", action="store_true",
                    help="probe + cascade-repair only, no SEC ingest (sweep "
                         "residuals on already-processed symbols)")
    ap.add_argument("--report", default="backfill_company_facts_report.json")
    ap.add_argument("--dry-run", action="store_true", help="list the symbols, fetch nothing")
    args = ap.parse_args()

    campaign_ts = datetime.fromisoformat(args.campaign_ts)
    if campaign_ts.tzinfo is None:
        campaign_ts = campaign_ts.replace(tzinfo=timezone.utc)

    if args.symbols:
        universe = sorted({s.strip().upper() for s in args.symbols.split(",") if s.strip()})
    else:
        universe = load_universe()
    if args.start_after:
        universe = [s for s in universe if s > args.start_after.strip().upper()]
    if args.limit and args.limit > 0:
        universe = universe[: args.limit]

    n_allow = len([c for c in (os.environ.get("DOCLOADER_FACTS_CONCEPTS") or "").split(",") if c])
    print(f"Universe: {len(universe)} symbols | years_back="
          f"{os.environ['DOCLOADER_FACTS_YEARS_BACK']} | "
          f"concepts={'ALL' if not n_allow else n_allow} | campaign_ts={campaign_ts.isoformat()}"
          f"{' [DRY RUN]' if args.dry_run else ''}{' [REPAIR PASS]' if args.repair_pass else ''}")
    if args.dry_run:
        print("  " + ", ".join(universe[:80]) + (" ..." if len(universe) > 80 else ""))
        return 0

    if args.repair_pass:
        eng = get_engine()
        all_repairs: list[dict] = []
        for i, sym in enumerate(universe, 1):
            reps = repair_pass_symbol(eng, sym, campaign_ts)
            if reps:
                for r in reps:
                    print(f"  repaired {r['symbol']} {r['metric']}: {r['concept']} "
                          f"(-{r['rows_deleted']} rows)")
                all_repairs.extend(reps)
            if i % 50 == 0 or i == len(universe):
                print(f"  [{i}/{len(universe)}] repairs={len(all_repairs)}")
        with open(args.report, "w") as fh:
            json.dump({"mode": "repair_pass", "repairs": all_repairs,
                       "finished_at": datetime.now(timezone.utc).isoformat()},
                      fh, indent=2, default=str)
        print(f"Repair pass done: {len(all_repairs)} deletions. Report: {args.report}")
        return 0

    # Global before-probe on the validation names (context for the report).
    eng = get_engine()
    with eng.connect() as conn:
        ensure_guard_state_table(conn)
        global_before = {s: probe_symbol(conn, s) for s in DEFAULT_PROBE_SYMBOLS}

    report: dict = {
        "campaign_ts": campaign_ts.isoformat(),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "years_back": int(os.environ["DOCLOADER_FACTS_YEARS_BACK"]),
        "symbols_total": len(universe),
        "symbols_done": 0, "symbols_skipped_deep": 0, "symbols_no_data": 0,
        "symbols_reprobed_on_resume": 0,
        "rows_inserted": 0, "violations": [], "repairs": [], "errors": [],
    }

    for i, sym in enumerate(universe, 1):
        try:
            needs_resume_probe = False
            before: dict = {}
            before_canonical: dict = {}
            with eng.connect() as conn:
                if not args.force and already_deep(conn, sym, args.deep_years):
                    if guard_verified(conn, sym):
                        report["symbols_skipped_deep"] += 1
                        continue
                    # Deep history but no recorded guard verification — a
                    # prior run likely died between ingest and probe.
                    needs_resume_probe = True
                else:
                    before = probe_symbol(conn, sym)
                    before_canonical = probe_symbol_canonical(conn, sym)

            if needs_resume_probe:
                reps = repair_pass_symbol(eng, sym, campaign_ts)
                if reps:
                    report["repairs"].extend(reps)
                    print(f"  resume-probe repaired {sym}: "
                          f"{len(reps)} deletions")
                report["symbols_reprobed_on_resume"] += 1
                report["symbols_skipped_deep"] += 1
                with eng.connect() as conn:
                    mark_guard_verified(conn, sym)
                continue

            result = ingest_symbol(sym, campaign_ts)
            report["rows_inserted"] += result["inserted"]
            if result["fetched"] == 0:
                report["symbols_no_data"] += 1

            # ── CRITICAL GUARD: per-symbol cascading shadowing check ────────
            # (both readers: raw/forward_model + canonical/forensic)
            if result["inserted"] > 0:
                with eng.connect() as conn:
                    after = probe_symbol(conn, sym)
                    after_canonical = probe_symbol_canonical(conn, sym)
                regressions = _detect_both(before, after,
                                           before_canonical, after_canonical)
                for reg in regressions:
                    reg["symbol"] = sym
                    report["violations"].append(reg)
                    print(f"  !! SHADOWING {sym} {reg['metric']}"
                          f"{' [canonical]' if reg.get('table') == 'canonical' else ''}: "
                          f"{reg.get('before_concept')}@{reg.get('before_latest')} → "
                          f"{reg.get('after_concept')}@{reg.get('after_latest')}")
                if regressions and not args.no_repair:
                    repairs, residual = repair_cascading(
                        eng, sym, before, campaign_ts,
                        before_canonical=before_canonical)
                    report["repairs"].extend(repairs)
                    fixed = not residual
                    if residual:
                        report["violations"].extend(residual)
                    print(f"     repaired: {len(repairs)} deletions across "
                          f"{len({r['concept'] for r in repairs})} concepts "
                          f"(fixed={fixed})")

            with eng.connect() as conn:
                mark_guard_verified(conn, sym)
            report["symbols_done"] += 1
        except docloader.SecBlockedError as e:
            print(f"  {sym}: SEC cooldown — stopping for resume: {e}")
            report["errors"].append({"symbol": sym, "error": f"sec_blocked: {e}"})
            break
        except Exception as e:
            report["errors"].append({"symbol": sym, "error": str(e)[:200]})
            print(f"  {sym}: ERROR {str(e)[:120]}")
        if i % 20 == 0 or i == len(universe):
            print(f"  [{i}/{len(universe)}] done={report['symbols_done']} "
                  f"deep-skip={report['symbols_skipped_deep']} "
                  f"inserted={report['rows_inserted']:,} "
                  f"violations={len(report['violations'])}")
            with open(args.report, "w") as fh:  # checkpoint the report
                json.dump(report, fh, indent=2, default=str)
        if args.sleep > 0:
            time.sleep(args.sleep)

    # Global after-probe — the 10-name validation the plan requires.
    with eng.connect() as conn:
        global_after = {s: probe_symbol(conn, s) for s in DEFAULT_PROBE_SYMBOLS}
    global_regressions = []
    for s in DEFAULT_PROBE_SYMBOLS:
        for reg in detect_regressions(global_before.get(s, {}), global_after.get(s, {})):
            reg["symbol"] = s
            global_regressions.append(reg)
    report["global_probe_before"] = global_before
    report["global_probe_after"] = global_after
    report["global_probe_regressions"] = global_regressions
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    with open(args.report, "w") as fh:
        json.dump(report, fh, indent=2, default=str)

    print(f"\nDone. inserted={report['rows_inserted']:,} "
          f"violations={len(report['violations'])} "
          f"(repaired={len(report['repairs'])}) "
          f"global_probe_regressions={len(global_regressions)}")
    print(f"Report: {args.report}")
    return 1 if global_regressions else 0


if __name__ == "__main__":
    raise SystemExit(main())
