#!/usr/bin/env python3
"""Run Lead Analyst for all active_coverage symbols with full quant briefing."""
from __future__ import annotations

import json
import logging
import sys
import time

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
logging.getLogger("openai_llm.agentic").setLevel(logging.INFO)
logging.getLogger("app.engines.lead_analyst").setLevel(logging.INFO)

def _load_prod_parity() -> None:
    """Make a local run use the same flags production runs on.

    Every flag in `config/prod-parity.env` is set ONLY if absent from the
    environment, so an explicit override still wins. Skip with
    LOCAL_PROD_PARITY=0.

    This exists because four conclusions were drawn on 2026-08-28 from local
    runs production has never run — a different scenario pipeline, different
    inversion channels, a different terminal-multiple scale and half the
    iteration budget. The results looked plausible every time.
    """
    import os as _os
    from pathlib import Path as _Path
    if _os.getenv("LOCAL_PROD_PARITY", "1").lower() in ("0", "false", "no"):
        print("  prod parity: SKIPPED (LOCAL_PROD_PARITY=0) — flags may differ from production")
        return
    f = _Path(__file__).resolve().parent.parent / "config" / "prod-parity.env"
    if not f.exists():
        print(f"  prod parity: {f} missing — running on code defaults, which may differ from production")
        return
    applied = 0
    for line in f.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if _os.getenv(k) is None:
            _os.environ[k] = v
            applied += 1
    print(f"  prod parity: applied {applied} flags from config/prod-parity.env")


_load_prod_parity()

from app.db import get_engine
from app.engines.lead_analyst import run_lead_analyst, persist_verdict
from sqlalchemy import text


def _load_pro_portfolio_symbols(eng) -> list[str]:
    """Return distinct symbols held by *real Pro users with an email
    on file* (active subscription, mkt_value > 0).

    Schema:
      app_users(id UUID, email TEXT, ...)             ← user identity
      user_subscriptions(user_id TEXT, plan_tier, status, ...)
      portfolio_positions(user_id TEXT, symbol, mkt_value, ...)

    The id-column cast (`au.id::text`) bridges the UUID→TEXT mismatch
    between app_users and the other two tables.

    These holdings rank ahead of screener picks in the batch budget
    because they're real money users will see on their own dashboards.
    Ordered by holder count DESC then total mkt_value DESC.
    """
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT pp.symbol
            FROM portfolio_positions pp
            JOIN app_users au         ON pp.user_id = au.id::text
            JOIN user_subscriptions us ON us.user_id = au.id::text
            WHERE us.plan_tier IN ('pro', 'advisor')
              AND us.status = 'active'
              AND au.email IS NOT NULL AND au.email != ''
              AND COALESCE(au.is_demo, FALSE) = FALSE
              AND pp.mkt_value > 0
            GROUP BY pp.symbol
            ORDER BY COUNT(DISTINCT pp.user_id) DESC,
                     SUM(pp.mkt_value) DESC
        """)).fetchall()
        return [r[0] for r in rows]


def _load_screener_top_n(
    eng,
    *,
    methodology: str = "balanced",
    n: int = 30,
    region: str = "us",
) -> list[str]:
    """Return the top N symbols from the latest screener run for the
    given methodology, by user_score (descending).

    Used by --screener-top=N for manually-triggered batches that select
    candidates quantitatively rather than from the hand-curated
    coverage_universe. The screener runs nightly at 02:00 UTC across
    ~2,500 symbols; this helper picks the freshest run.
    """
    with eng.connect() as conn:
        # Per-methodology latest run (different methodologies may have
        # different run_ts because each user-pref'd screener is computed
        # independently).
        latest = conn.execute(text("""
            SELECT MAX(run_ts) FROM user_screener_rankings
            WHERE region = :region AND methodology = :meth
        """), {"region": region, "meth": methodology}).scalar()
        if not latest:
            print(f"WARN: no screener runs for methodology={methodology!r}")
            return []
        rows = conn.execute(text("""
            SELECT DISTINCT symbol
            FROM user_screener_rankings
            WHERE region = :region AND methodology = :meth
              AND run_ts = :ts
              AND user_score IS NOT NULL
            ORDER BY symbol
            -- de-dupe across per-user rows by picking distinct symbols
        """), {"region": region, "meth": methodology, "ts": latest}).fetchall()
        all_syms = [r[0] for r in rows]
        if not all_syms:
            return []
        # Rank by the METHODOLOGY-WEIGHTED ordering (user_rank / user_score),
        # NOT global_rank. global_rank is the methodology-agnostic balanced
        # ordering — using it here silently ignored --screener-methodology,
        # so e.g. `--screener-methodology=momentum` returned the balanced
        # top-N. Use the best (lowest) user_rank per symbol, tie-broken by
        # the methodology-weighted user_score.
        ranked = conn.execute(text("""
            SELECT symbol, MIN(user_rank) AS best_rank,
                   MAX(user_score) AS best_score
            FROM user_screener_rankings
            WHERE region = :region AND methodology = :meth
              AND run_ts = :ts
              AND user_score IS NOT NULL
            GROUP BY symbol
            ORDER BY best_rank ASC NULLS LAST, best_score DESC NULLS LAST
            LIMIT :n
        """), {"region": region, "meth": methodology, "ts": latest,
               "n": int(n)}).fetchall()
        return [r[0] for r in ranked]


def _build_rich_briefing(sym: str, sector: str, price: float, mcap: float, conn) -> str:
    """Build a rich quant briefing from all available data tables."""
    lines = [
        f"## QUANT BRIEFING: {sym}",
        f"Sector: {sector or 'Unknown'}",
    ]
    if price:
        lines.append(f"Price: ${float(price):,.2f}")
    if mcap:
        lines.append(f"Market Cap: ${float(mcap)/1e9:,.1f}B")

    # ── Forward model (DCF targets) ────────────────────────────────
    try:
        fm = conn.execute(text(
            "SELECT scenario_json, intrinsic_value_json, wacc "
            "FROM forward_models WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if fm:
            ivs = json.loads(fm[1]) if fm[1] else {}
            scenarios = json.loads(fm[0]) if fm[0] else {}
            lines.append("\n### FORWARD MODEL (DCF)")
            for sc in ("base", "bull", "bear"):
                iv = ivs.get(sc)
                if iv:
                    upside = ((iv / price) - 1) * 100 if price else 0
                    lines.append(f"  {sc}: ${iv:,.2f} ({upside:+.1f}% vs current)")
            if fm[2]:
                lines.append(f"  WACC: {float(fm[2]):.1%}")
    except Exception:
        pass

    # ── Consensus estimates ─────────────────────────────────────────
    try:
        ce = conn.execute(text(
            "SELECT eps_est_mean, rev_est_mean, period_end "
            "FROM consensus_estimates WHERE symbol = :sym "
            "ORDER BY period_end DESC LIMIT 2"
        ), {"sym": sym}).fetchall()
        if ce:
            lines.append("\n### CONSENSUS ESTIMATES")
            for row in ce:
                pe = row[2] or "?"
                if row[0]:
                    lines.append(f"  {pe}: EPS est=${float(row[0]):,.2f}, Rev est=${float(row[1] or 0)/1e9:,.2f}B")
    except Exception:
        pass

    # ── Sell-side ratings ───────────────────────────────────────────
    try:
        sr = conn.execute(text(
            "SELECT buy_count, hold_count, sell_count, consensus_rating, "
            "target_mean, target_high, target_low "
            "FROM sell_side_ratings WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if sr:
            lines.append("\n### SELL-SIDE RATINGS")
            lines.append(f"  Buy: {sr[0] or 0} | Hold: {sr[1] or 0} | Sell: {sr[2] or 0}")
            if sr[3]:
                lines.append(f"  Consensus: {sr[3]}")
            if sr[4]:
                upside = ((float(sr[4]) / price) - 1) * 100 if price else 0
                lines.append(f"  Target: ${float(sr[4]):,.2f} ({upside:+.1f}%) [${float(sr[6] or 0):,.2f} - ${float(sr[5] or 0):,.2f}]")
    except Exception:
        pass

    # ── Forensic signals ────────────────────────────────────────────
    try:
        fs = conn.execute(text(
            "SELECT beneish_m, beneish_flag, piotroski_f, accruals_ratio, "
            "cash_conversion_ratio "
            "FROM forensic_signals WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if fs:
            lines.append("\n### FORENSIC QUALITY")
            lines.append(f"  Piotroski F-score: {fs[2]}/9")
            flag = " ⚠ MANIPULATION RISK" if fs[1] else ""
            lines.append(f"  Beneish M-score: {fs[0]}{flag}")
            if fs[3] is not None:
                lines.append(f"  Accruals ratio: {float(fs[3]):.3f}")
            if fs[4] is not None:
                lines.append(f"  Cash conversion: {float(fs[4]):.2f}x")
    except Exception:
        pass

    # ── Technicals / momentum (MARKET-DERIVED) ──────────────────────
    # NB: there is no `technical_signals` table — RSI/SMA are computed
    # in-memory on the production analyst path, not persisted. Pull the
    # momentum/volatility/drawdown that screen_results DOES carry so the
    # block renders without aborting the per-symbol transaction (the old
    # technical_signals query raised relation-does-not-exist, which
    # cascaded and silently dropped every block after it — insider,
    # filing, comps, fundamentals, peer cross-read).
    try:
        ts = conn.execute(text(
            "SELECT mom_12m, vol_1y, drawdown_1y "
            "FROM screen_results WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if ts and any(v is not None for v in ts):
            lines.append("\n### TECHNICALS / MOMENTUM")
            if ts[0] is not None:
                lines.append(f"  12m momentum: {float(ts[0])*100:+.1f}%")
            if ts[1] is not None:
                lines.append(f"  1y volatility: {float(ts[1])*100:.1f}%")
            if ts[2] is not None:
                lines.append(f"  1y max drawdown: {float(ts[2])*100:.1f}%")
    except Exception:
        pass

    # ── Insider signals ─────────────────────────────────────────────
    try:
        ins = conn.execute(text(
            "SELECT net_buy_90d_usd, exec_buy_count, cluster_buy_flag "
            "FROM insider_signals WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if ins:
            lines.append("\n### INSIDER ACTIVITY")
            lines.append(f"  Net buy 90d: ${float(ins[0] or 0):,.0f}")
            lines.append(f"  Exec buys: {ins[1] or 0}")
            if ins[2]:
                lines.append("  ⚡ Cluster buy detected")
    except Exception:
        pass

    # ── Filing sentiment ────────────────────────────────────────────
    try:
        fl = conn.execute(text(
            "SELECT management_tone, guidance_direction, sentiment_score "
            "FROM filing_sentiment WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if fl:
            lines.append("\n### FILING SENTIMENT")
            if fl[0]:
                lines.append(f"  Management tone: {fl[0]}")
            if fl[1]:
                lines.append(f"  Guidance direction: {fl[1]}")
            if fl[2] is not None:
                lines.append(f"  Sentiment score: {float(fl[2]):.2f}")
    except Exception:
        pass

    # ── Comps ───────────────────────────────────────────────────────
    try:
        ca = conn.execute(text(
            "SELECT peer_symbols, relative_value_pct, regression_implied_value, "
            "valuation_band "
            "FROM comps_analysis WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if ca:
            lines.append("\n### PEER COMPS")
            peers = json.loads(ca[0]) if ca[0] else []
            lines.append(f"  Peers: {', '.join(peers[:8])}")
            if ca[1] is not None:
                lines.append(f"  Premium vs peers: {float(ca[1]):+.1f}%")
            if ca[2] is not None:
                reg_up = ((float(ca[2]) / price) - 1) * 100 if price else 0
                lines.append(f"  Regression implied: ${float(ca[2]):,.2f} ({reg_up:+.1f}%)")
            if ca[3]:
                lines.append(f"  Valuation band: {ca[3]}")
    except Exception:
        pass

    # ── Screen results (fundamentals) ───────────────────────────────
    try:
        scr = conn.execute(text(
            "SELECT pe_fwd, ps_fwd, ev_ebitda, ebitda_margin, roe, "
            "net_debt_ebitda, div_yield, peg, roic "
            "FROM screen_results WHERE symbol = :sym "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        if scr:
            lines.append("\n### FUNDAMENTALS")
            labels = ["P/E fwd", "P/S fwd", "EV/EBITDA", "EBITDA margin",
                       "ROE", "Net debt/EBITDA", "Div yield", "PEG", "ROIC"]
            for i, label in enumerate(labels):
                v = scr[i]
                if v is not None:
                    fv = float(v)
                    if label in ("EBITDA margin", "ROE", "Div yield", "ROIC"):
                        lines.append(f"  {label}: {fv:.1%}")
                    else:
                        lines.append(f"  {label}: {fv:.2f}")
    except Exception:
        pass

    # Phase 3 — peer cross-read (INDEPENDENT triangulation of the company's
    # growth/guidance narrative vs its peers).
    try:
        from app.engines.peer_crossread import fetch_peer_crossread
        xr = fetch_peer_crossread(sym, conn=conn)
        if xr:
            lines.append("\n### PEER CROSS-READ (independent triangulation)")
            if xr.get("growth_vs_peers"):
                lines.append(
                    f"  Growth vs peers: {xr['growth_vs_peers']} "
                    f"(subject {xr.get('subject_growth_5y')} vs peer median "
                    f"{xr.get('peer_median_growth_5y')}, n={xr.get('peer_count')})"
                )
            if xr.get("subject_guidance"):
                mix = xr.get("peer_guidance_mix") or {}
                lines.append(
                    f"  Guidance: company {xr['subject_guidance']}; peer cohort "
                    f"{xr.get('peer_guidance_direction')} (raised {mix.get('raised',0)} / "
                    f"lowered {mix.get('lowered',0)} / maintained {mix.get('maintained',0)})"
                )
            if xr.get("guidance_divergence"):
                lines.append(
                    "  DIVERGENCE: company guidance runs OPPOSITE its peers — weigh "
                    "this independent signal against management's framing."
                )
    except Exception:
        pass

    # Phase 3 — regulatory / government (INDEPENDENT, cached). Mirrors
    # quant_briefing.to_llm_context so the manual batch path surfaces the
    # same independent evidence as the production nightly path.
    try:
        from app.engines.regulatory_engine import fetch_regulatory_signal
        reg = fetch_regulatory_signal(sym)
        if reg and reg.get("note"):
            lines.append("\n### REGULATORY / GOVERNMENT (independent)")
            lines.append(f"  {reg['note']}")
    except Exception:
        pass

    # Phase 3 — alt-demand nowcast (INDEPENDENT, cached).
    try:
        from app.engines.alt_demand_engine import fetch_alt_demand_signal
        ad = fetch_alt_demand_signal(sym)
        if ad and ad.get("note"):
            lines.append("\n### ALT-DEMAND NOWCAST (independent)")
            lines.append(f"  {ad['note']}")
            lines.append("  (Triangulate against management's revenue guidance.)")
    except Exception:
        pass

    # D7.d — recent news (INDEPENDENT media). render_news_block already emits
    # a `### ...NEWS...` header so the text-based ledger credits it.
    try:
        from app.engines.news_summarizer import render_news_block
        news_block = render_news_block(sym)
        if news_block:
            lines.append("")
            lines.append(news_block)
    except Exception:
        pass

    # Phase L — regulatory & policy from classified news events
    # (export controls / antitrust / tariffs / litigation). The FDA/gov-award
    # regulatory engine above misses these for tech names; this surfaces them
    # with real article links so the LA can cite the regulation that actually
    # moves mega-caps. Mirrors quant_briefing.to_llm_context.
    try:
        from app.engines.news_summarizer import render_regulatory_news_block
        reg_news = render_regulatory_news_block(sym)
        if reg_news:
            lines.append("")
            lines.append(reg_news)
    except Exception:
        pass

    # 13F institutional flow (SEC EDGAR — MARKET_DERIVED). Top institutional
    # holders + aggregate QoQ flow from parsed 13F-HR info tables. Gated on
    # data — renders nothing when no holdings on file.
    try:
        from app.engines.institutional_engine import fetch_institutional_signal
        inst = fetch_institutional_signal(sym)
        if inst and inst.get("top_holders"):
            asof = inst.get("as_of") or "n/a"
            lines.append(f"\n### 13F INSTITUTIONAL FLOW (SEC EDGAR, as of {asof})")
            lines.append(f"  Reporting institutions: {inst.get('holder_count', 0)}")
            if inst.get("total_shares"):
                lines.append(f"  Aggregate shares held (reporting filers): {inst['total_shares']:,.0f}")
            ncp = inst.get("net_change_pct")
            if ncp is not None:
                direction = "↑" if ncp > 0 else ("↓" if ncp < 0 else "→")
                lines.append(f"  Net QoQ change (reporting filers): {ncp:+.1f}% {direction}")
            lines.append("  Top holders:")
            for h in (inst.get("top_holders") or [])[:5]:
                chg = h.get("change_pct")
                chg_str = f" ({chg:+.1f}% QoQ)" if chg is not None else ""
                lines.append(f"    - {h.get('institution_name', '?')}: {h.get('shares', 0):,.0f} sh{chg_str}")
    except Exception:
        pass

    # Short interest (FINRA bi-monthly consolidated — MARKET_DERIVED). Float
    # short %, days-to-cover, change vs prior settlement.
    try:
        from app.engines.short_interest import fetch_short_interest_signal
        si = fetch_short_interest_signal(sym)
        if si and si.get("short_interest_shares") is not None:
            asof = si.get("settlement_date") or "n/a"
            lines.append(f"\n### SHORT INTEREST (FINRA consolidated, as of {asof})")
            lines.append(f"  Shares short: {si['short_interest_shares']:,.0f}")
            if si.get("pct_of_shares_outstanding") is not None:
                lines.append(f"  % of shares outstanding: {si['pct_of_shares_outstanding']:.2f}%")
            if si.get("days_to_cover") is not None:
                lines.append(f"  Days to cover: {si['days_to_cover']:.2f}")
            if si.get("change_pct") is not None:
                direction = "↑" if si["change_pct"] > 0 else ("↓" if si["change_pct"] < 0 else "→")
                lines.append(f"  Change vs prior settlement: {si['change_pct']:+.1f}% {direction}")
    except Exception:
        pass

    # B2.b — DEF 14A proxy governance (SELF_REPORTED governance). Mirrors
    # quant_briefing. Renders only when there's a fresh row + meaningful
    # summary; many non-US listings won't have a US proxy.
    try:
        from app.engines.proxy_governance_engine import fetch_governance_signal
        gov = fetch_governance_signal(sym)
        if gov and (gov.get("summary") or gov.get("red_flags") or gov.get("anti_takeover_provisions")):
            fy = gov.get("fiscal_year")
            fy_str = f"FY{fy}" if fy else "most recent"
            lines.append(f"\n### GOVERNANCE (DEF 14A, {fy_str}, filed {gov.get('filing_date') or 'n/a'})")
            if gov.get("summary"):
                lines.append(f"  {gov['summary']}")
            bits = []
            if gov.get("board_size"):
                indep = gov.get("board_independence_pct")
                if indep is not None:
                    bits.append(f"Board: {gov['board_size']} ({indep:.0f}% independent)")
                else:
                    bits.append(f"Board: {gov['board_size']}")
            if gov.get("ceo_chair_combined") is True:
                if gov.get("lead_independent_director_present"):
                    bits.append("CEO/Chair combined (LID present)")
                else:
                    bits.append("CEO/Chair combined (NO LID)")
            pay_ratio = gov.get("ceo_pay_ratio")
            if pay_ratio is not None:
                bits.append(f"CEO pay ratio {int(pay_ratio):,}x")
            sop = gov.get("say_on_pay_opposition_pct")
            if sop is not None and sop > 10:
                bits.append(f"Say-on-pay opposition {sop:.0f}%")
            if bits:
                lines.append("  " + " | ".join(bits))
            atps = gov.get("anti_takeover_provisions") or []
            if atps:
                lines.append(f"  Anti-takeover provisions: {', '.join(str(x) for x in atps[:5])}")
            red = gov.get("red_flags") or []
            if red:
                lines.append("  Governance red flags:")
                for rf in red[:5]:
                    if isinstance(rf, dict):
                        cat = rf.get("category") or "?"
                        sev = rf.get("severity") or ""
                        note = (rf.get("note") or "")[:180]
                        lines.append(f"    - [{sev}] {cat}: {note}")
                    else:
                        lines.append(f"    - {rf}")
            url = gov.get("source_url")
            if url:
                lines.append(f"  (Source: {url})")
    except Exception:
        pass

    # B2.a — Schedule 13D / 13D-A activist filings (INDEPENDENT).
    # Mirrors quant_briefing.to_llm_context.
    try:
        from app.engines.activist_engine import fetch_activist_signal
        act = fetch_activist_signal(sym)
        if act and act.get("count"):
            known_n = act.get("known_activist_count") or 0
            header = f"\n### ACTIVIST FILINGS (Schedule 13D / 13D-A, last 180 days, {act['count']} filing(s)"
            if known_n:
                header += f", {known_n} from recognized activist firms"
            else:
                header += ", none from recognized activists — likely admin filings"
            header += ")"
            lines.append(header)
            known_filers = act.get("known_activist_filers") or []
            if known_filers:
                lines.append(f"  Recognized activists filing on this name: {', '.join(known_filers)}")
            most_recent = act.get("most_recent_at")
            if most_recent:
                lines.append(f"  Most recent: {most_recent[:10]}")
            lines.append("  Filings (recognized activists first, then most recent):")
            for f in (act.get("filings") or [])[:5]:
                if not isinstance(f, dict):
                    continue
                fd = (f.get("filing_date") or "")[:10] or "n/a"
                filer = f.get("filer_name") or "?"
                form = f.get("form_type") or "?"
                url = f.get("url") or ""
                tag = "[ACTIVIST] " if f.get("is_known_activist") else ""
                lines.append(f"    - {tag}[{fd}] {filer} ({form})  ({url})")
    except Exception:
        pass

    # B1.c — PDUFA upcoming decisions (INDEPENDENT, pharma binary catalysts).
    # Mirrors quant_briefing. Returns [] for non-pharma names so non-pharma
    # briefings degrade cleanly.
    try:
        from app.engines.pdufa_engine import fetch_pdufa_for_symbol
        pdufas = fetch_pdufa_for_symbol(sym)
        if pdufas:
            lines.append(f"\n### PDUFA UPCOMING DECISIONS (BioPharmCatalyst, next 12mo, {len(pdufas)} decision(s))")
            lines.append("  FDA Prescription Drug User Fee Act target action dates for filed NDAs/BLAs. Binary catalyst events for pharma.")
            for p in pdufas[:5]:
                if not isinstance(p, dict):
                    continue
                drug = (p.get("drug_name") or "?")[:80]
                dtype = p.get("drug_type") or "?"
                pdate = p.get("pdufa_date") or "n/a"
                indic = (p.get("indication") or "")[:80]
                url = p.get("source_url") or ""
                indic_suffix = f" — {indic}" if indic else ""
                lines.append(f"    - [{pdate}] {drug} ({dtype}){indic_suffix}  ({url})")
    except Exception:
        pass

    # B1.a — short-seller reports (INDEPENDENT, MARKET-MOVING). Mirrors
    # quant_briefing.to_llm_context. Sector-agnostic (short sellers target
    # any name). Renders nothing when no reports in the lookback window.
    try:
        from app.engines.short_seller_engine import fetch_short_seller_signal
        ss = fetch_short_seller_signal(sym)
        if ss and ss.get("count"):
            lines.append(f"\n### SHORT-SELLER REPORTS (last 365 days, {ss['count']} report(s))")
            firms = ss.get("firms") or []
            if firms:
                lines.append(f"  Firms publishing: {', '.join(firms)}")
            most_recent = ss.get("most_recent_at")
            if most_recent:
                lines.append(f"  Most recent: {most_recent[:10]}")
            lines.append("  Reports (most recent first):")
            for r in (ss.get("reports") or [])[:5]:
                if not isinstance(r, dict):
                    continue
                pub = (r.get("published_at") or "")[:10] or "n/a"
                firm = r.get("firm") or "?"
                title = (r.get("title") or "")[:140]
                url = r.get("url") or ""
                lines.append(f"    - [{pub}] {firm}: {title}  ({url})")
    except Exception:
        pass

    # B3.a — guidance consistency / track record (SELF_REPORTED).
    # Surfaces management's credibility (hits / over-promises / sandbags)
    # over the last N quarters. Discounts chronic over-promisers + boosts
    # high-credibility names. Mirrors quant_briefing.
    try:
        from app.engines.guidance_consistency_engine import fetch_guidance_consistency
        gc = fetch_guidance_consistency(sym)
        if gc and (gc.get("n_quarters_analyzed") or 0) > 0 and gc.get("band") != "INSUFFICIENT":
            n = gc["n_quarters_analyzed"]
            lines.append(
                f"\n### GUIDANCE CONSISTENCY ({n}Q track record, "
                f"band {gc.get('band') or 'n/a'})"
            )
            lines.append(f"  {gc.get('summary') or ''}")
            bits = []
            if gc.get("hits_count") is not None:
                bits.append(f"hits {gc['hits_count']}")
            if gc.get("misses_count") is not None:
                bits.append(f"misses {gc['misses_count']}")
            if gc.get("over_promise_count"):
                bits.append(f"over-promise {gc['over_promise_count']}")
            if gc.get("sandbag_count"):
                bits.append(f"sandbag {gc['sandbag_count']}")
            if gc.get("credibility_score") is not None:
                bits.append(f"credibility {gc['credibility_score']:.0f}/100")
            if bits:
                lines.append("  " + " | ".join(bits))
            records = gc.get("per_quarter_records") or []
            if records:
                lines.append("  Recent quarters:")
                for rec in records[-4:]:
                    if not isinstance(rec, dict):
                        continue
                    gq = rec.get("guidance_quarter") or "?"
                    oq = rec.get("outturn_quarter") or "?"
                    gd = rec.get("guidance_direction") or "?"
                    sp = rec.get("surprise_pct")
                    cl = rec.get("classification") or rec.get("outcome") or "?"
                    sp_str = f"{sp:+.1f}%" if isinstance(sp, (int, float)) else "n/a"
                    lines.append(
                        f"    - {gq} guided {gd} → {oq} EPS surprise {sp_str} ({cl})"
                    )
    except Exception:
        pass

    # B3.b — energy macro panel (INDEPENDENT, sector-gated). For energy
    # names, surface the latest Baker Hughes rig count + EIA weekly petroleum
    # status + most-recent OPEC press release. Mirrors quant_briefing.
    try:
        from app.engines.energy_macro_engine import (
            fetch_energy_macro_signal, is_energy_sector,
        )
        if is_energy_sector(sector):
            em = fetch_energy_macro_signal(region="us")
            if em and (em.get("summary") or em.get("rig") or em.get("eia") or em.get("opec")):
                asof = (em.get("as_of") or "")[:10] or "n/a"
                lines.append(
                    f"\n### ENERGY MARKET CONDITIONS "
                    f"(Baker Hughes + EIA + OPEC, as of {asof})"
                )
                if em.get("summary"):
                    lines.append(f"  {em['summary']}")
                rig = em.get("rig") or {}
                if rig.get("rig_count") is not None:
                    rc = rig["rig_count"]
                    d = rig.get("delta")
                    delta_str = (
                        f" ({'+' if (d or 0) >= 0 else ''}{d} wow)"
                        if d is not None else ""
                    )
                    asof_r = rig.get("as_of") or "n/a"
                    lines.append(
                        f"  - Baker Hughes NA rig count: {rc}{delta_str} "
                        f"(week ending {asof_r})"
                    )
                eia = em.get("eia") or {}
                if isinstance(eia, dict):
                    cs = eia.get("crude_stocks") or {}
                    if cs.get("value") is not None:
                        val_mb = cs["value"] / 1000.0
                        d = cs.get("delta")
                        d_mb = (d / 1000.0) if d is not None else None
                        delta_str = (
                            f" ({'+' if (d_mb or 0) >= 0 else ''}{d_mb:.1f}M bbl wow)"
                            if d_mb is not None else ""
                        )
                        lines.append(
                            f"  - EIA U.S. crude stocks: {val_mb:.1f}M bbl{delta_str}"
                        )
                    prod = eia.get("crude_production") or {}
                    if prod.get("value") is not None:
                        lines.append(
                            f"  - EIA U.S. field production: {prod['value']:,.0f} Mb/d"
                        )
                opec = em.get("opec") or {}
                if isinstance(opec, dict) and opec.get("headline"):
                    kind = opec.get("kind") or "general"
                    date_str = opec.get("date") or "n/a"
                    lines.append(
                        f"  - OPEC latest [{kind}, {date_str}]: "
                        f"{opec['headline'][:160]}"
                    )
    except Exception:
        pass

    # B2 — clinical-trial pipeline (INDEPENDENT). Sector-gated upstream in
    # the engine; returns None for non-pharma. Mirrors quant_briefing.
    try:
        from app.engines.clinical_trials_engine import fetch_clinical_signal
        ct = fetch_clinical_signal(sym)
        if ct and ct.get("note") and ct.get("note") != "no active clinical-trial signal":
            asof = (ct.get("as_of") or "n/a")[:10]
            lines.append(f"\n### CLINICAL TRIAL PIPELINE (ClinicalTrials.gov, as of {asof})")
            lines.append(f"  {ct['note']}")
            notable = ct.get("notable_trials") or []
            if notable:
                lines.append("  Most catalyst-relevant trials (Phase 3 first, then nearest completion):")
                for tr in notable[:3]:
                    if not isinstance(tr, dict):
                        continue
                    phase = tr.get("phase") or "?"
                    nct = tr.get("nct_id") or ""
                    title = (tr.get("title") or "")[:120]
                    comp = (tr.get("primary_completion") or tr.get("overall_completion") or "n/a")
                    conds = ", ".join((tr.get("conditions") or [])[:2])
                    cond_suffix = f" — {conds}" if conds else ""
                    lines.append(f"    - [{phase}] {title} (primary completion {comp}, NCT={nct}){cond_suffix}")
    except Exception:
        pass

    return "\n".join(lines)


def main():
    eng = get_engine()

    # Parse CLI flags
    custom_symbols = None
    force_all = False  # --force: skip freshness check
    screener_top_n: int | None = None  # --screener-top=N
    screener_methodology = "balanced"   # --screener-methodology=balanced|momentum|...
    include_demo_portfolio = False      # --include-demo: prepend the public-demo set
    include_pro_portfolios = False      # --include-pro: prepend Pro user holdings
    for arg in sys.argv[1:]:
        if arg.startswith("--symbols="):
            custom_symbols = arg.split("=", 1)[1].split(",")
        elif arg == "--force":
            force_all = True
        elif arg.startswith("--screener-top="):
            try:
                screener_top_n = int(arg.split("=", 1)[1])
            except ValueError:
                print(f"WARN: bad --screener-top value: {arg}")
        elif arg.startswith("--screener-methodology="):
            screener_methodology = arg.split("=", 1)[1].strip()
        elif arg == "--include-demo":
            include_demo_portfolio = True
        elif arg == "--include-pro" or arg == "--include-pro-portfolios":
            include_pro_portfolios = True
        elif arg.startswith("--tier=") or arg == "--watching" or arg == "--all":
            print(f"DEPRECATED: {arg} — batch runner now uses analysis_eligibility. Use --symbols= for overrides.")

    # Source A — explicit symbol list (manual override)
    if custom_symbols:
        target_symbols = [s.strip().upper() for s in custom_symbols if s.strip()]
        print(f"Manual override: {len(target_symbols)} symbols")
    # Source B — top N from the quant screener (new in 2026-05-21)
    elif screener_top_n is not None:
        # Two priority layers ALWAYS come first when the flags are set,
        # because they represent real obligations:
        #   --include-pro   → symbols actually held by paying users
        #   --include-demo  → symbols shown to logged-out users in the
        #                     marketing/demo experience
        # Screener picks fill whatever's left of the N-symbol budget.
        demo = ["GOOGL", "META", "TSLA", "AAPL", "JPM", "AMZN", "MSFT"]
        priority: list[str] = []
        seen: set[str] = set()

        if include_pro_portfolios:
            pro_syms = _load_pro_portfolio_symbols(eng)
            for s in pro_syms:
                if s not in seen:
                    priority.append(s)
                    seen.add(s)
            print(f"  --include-pro: {len(pro_syms)} symbols held by active Pro users with email")

        if include_demo_portfolio:
            for s in demo:
                if s not in seen:
                    priority.append(s)
                    seen.add(s)
            print(f"  --include-demo: 7 demo-portfolio symbols (after de-dupe: +{len([s for s in demo if s in priority and s not in {x for x in priority[:-7] if x}])})")

        screener_budget = max(0, screener_top_n - len(priority))
        if screener_budget > 0:
            # Pull 2× the budget so we can drop any that overlap with
            # priority symbols without short-batching.
            screener_syms = _load_screener_top_n(
                eng, methodology=screener_methodology, n=screener_budget * 2,
            )
            screener_filtered = [s for s in screener_syms if s not in seen][:screener_budget]
        else:
            screener_filtered = []

        target_symbols = priority + screener_filtered
        if not include_pro_portfolios and not include_demo_portfolio:
            print(
                f"Screener top-{screener_top_n} (methodology={screener_methodology}): "
                f"{len(target_symbols)} symbols"
            )
        else:
            print(
                f"  Total batch ({screener_top_n} requested): "
                f"{len(priority)} priority + {len(screener_filtered)} screener "
                f"(methodology={screener_methodology}) = {len(target_symbols)} symbols"
            )
    # Source C — analysis_eligibility default (legacy coverage_universe path)
    else:
        from app.engines.analysis_eligibility import (
            get_analysis_eligible_symbols,
            get_symbols_needing_analysis,
        )
        if force_all:
            target_symbols = sorted(get_analysis_eligible_symbols(region="us"))
            print(f"Force mode: {len(target_symbols)} eligible symbols (skipping freshness check)")
        else:
            target_symbols = get_symbols_needing_analysis(region="us")
            print(f"Found {len(target_symbols)} symbols needing analysis (eligible but stale/never-analyzed)")

    if not target_symbols:
        print("No symbols to process. Exiting.")
        return

    # Fetch screen_results metadata for selected symbols
    with eng.connect() as conn:
        params = {f"s{i}": s for i, s in enumerate(target_symbols)}
        placeholders = ", ".join(f":s{i}" for i in range(len(target_symbols)))
        rows = conn.execute(text(
            f"SELECT DISTINCT ON (sr.symbol) sr.symbol, sr.sector, sr.price, sr.market_cap "
            f"FROM screen_results sr "
            f"WHERE sr.symbol IN ({placeholders}) "
            f"ORDER BY sr.symbol, sr.run_ts DESC NULLS LAST"
        ), params).fetchall()

    print(f"Found metadata for {len(rows)}/{len(target_symbols)} symbols")

    # ── Pre-flight: ensure sell-side ratings exist for all batch symbols ──
    # The daily scheduler may not have fetched sell-side data for every symbol.
    # Missing sell-side targets weaken the blended valuation (fewer methods).
    try:
        with eng.connect() as pfconn:
            all_syms = [r[0] for r in rows]
            if all_syms:
                params = {f"s{i}": s for i, s in enumerate(all_syms)}
                placeholders = ", ".join(f":s{i}" for i in range(len(all_syms)))
                existing = {r[0] for r in pfconn.execute(text(
                    f"SELECT DISTINCT symbol FROM sell_side_ratings WHERE symbol IN ({placeholders})"
                ), params).fetchall()}
                missing = [s for s in all_syms if s not in existing]
                if missing:
                    print(f"Pre-flight: fetching sell-side ratings for {len(missing)} symbols: {missing}")
                    from app.engines.consensus_engine import run_consensus_refresh
                    refresh_result = run_consensus_refresh(missing)
                    print(f"  Consensus refresh: {refresh_result}")
    except Exception as pf_err:
        print(f"Pre-flight sell-side fetch warning: {pf_err}")

    # The pre-flight consensus refresh can leave a pooled connection in an
    # aborted-transaction state (a failed savepoint rollback). Dispose the
    # pool so every per-symbol `eng.connect()` below gets a fresh, clean
    # connection — otherwise the first symbols inherit the poisoned conn and
    # silently drop their conn-based blocks (notably PEER CROSS-READ).
    try:
        eng.dispose()
    except Exception:
        pass

    # Filter out test/demo symbols with no real data (no sector or no price)
    real_rows = [r for r in rows if r[1] and r[2] and float(r[2]) > 0]
    skipped = len(rows) - len(real_rows)
    if skipped:
        print(f"Skipped {skipped} symbols with no sector/price data (test/demo)")

    results = []
    for i, r in enumerate(real_rows):
        sym, sector, price, mcap = r[0], r[1], r[2], r[3]
        price = float(price) if price else None
        mcap = float(mcap) if mcap else None
        print(f"\n[{i+1}/{len(real_rows)}] {sym} (sector={sector})")

        # ── Price freshness ─────────────────────────────────────────────────
        # `screen_results.price` is the WEEKLY screener snapshot and can be
        # days-to-weeks stale. Because the LA anchors its entire valuation
        # (briefing price line, scenario targets, upside%) to this number, a
        # stale price silently skews every result — worst exactly on a
        # news-driven move (e.g. BSX: screener $57.78 vs live ~$48 after a
        # recall). The production path (analyst._compute_price_bundle, Phase Q7)
        # already force-refreshes before analysis; this standalone batch path
        # did not. Refresh the live close HERE, before the briefing is built,
        # so the LLM and all scenario math reason against the current price.
        # Falls back to the screener price on any failure (strictly additive).
        if price:
            try:
                from app.engines.pipeline_orchestrator import ensure_fresh as _ensure_fresh
                _ensure_fresh(sym, sources=["price"], region="us")
            except Exception as _pf_e:
                print(f"  warn: price ensure_fresh failed: {_pf_e}")
            try:
                from app.data import market_data as _md
                _ps = _md.fetch_price_snapshot(
                    sym, region="us", max_stored_age_hours=4,
                    # Without this the call returns None whenever no provider
                    # answers, and we silently valued against the WEEKLY
                    # screener price instead: MSFT $418.57 vs a $505.43 close.
                    allow_stale_store_fallback=True,
                )
                if _ps and getattr(_ps, "price", None):
                    _live = float(_ps.price)
                    if abs(_live - price) / max(price, 1e-6) > 0.02:
                        print(
                            f"  price refresh: screener ${price:.2f} → live ${_live:.2f} "
                            f"({(_live - price) / price * 100:+.1f}%)"
                        )
                    price = _live
                else:
                    # Previously silent. A stale anchor skews every target and
                    # every upside on the row, so it has to be visible.
                    print(
                        f"  WARN: no price snapshot for {sym}; valuing against "
                        f"the screener price ${price:.2f}, which may be days old"
                    )
            except Exception as _pf_e:
                print(f"  warn: price snapshot refresh failed: {_pf_e}")

        # Build rich briefing + fetch upcoming catalysts + guidance track
        # record so the LA's Phase 5.5c/e blocks render and
        # time_to_catalyst_days resolves on the persisted row. Production
        # batch path (analyst.py:_la_verdict) already passes these; the
        # standalone script needs to mirror.
        upcoming = None
        track_rec = None
        with eng.connect() as conn:
            briefing = _build_rich_briefing(sym, sector, price, mcap, conn)
            try:
                from app.engines.quant_briefing import (
                    get_upcoming_catalysts as _get_upc,
                    get_guidance_track_record as _get_track,
                )
                upcoming = _get_upc(sym, conn, limit=4)
                track_rec = _get_track(sym, conn, lookback_quarters=8)
            except Exception as _e:
                print(f"  warn: catalysts/track fetch failed: {_e}")

        # WS0 — evidence provenance ledger (independence ratio), computed from
        # the rendered briefing text so it persists on the batch path too.
        _ev_ledger = None
        try:
            from app.engines.evidence_provenance import compute_ledger_from_text
            _ev_ledger = compute_ledger_from_text(briefing)
        except Exception as _e:
            print(f"  warn: evidence ledger compute failed: {_e}")

        t0 = time.time()
        result = run_lead_analyst(
            symbol=sym,
            quant_briefing_text=briefing,
            evidence_context="No filing evidence available.",
            sector=sector,
            price=price,
            market_cap=mcap,
            upcoming_catalysts=upcoming,
            guidance_track_record=track_rec,
            evidence_ledger=_ev_ledger,
        )
        elapsed = time.time() - t0

        view = result.get("view", "?")
        conv = result.get("conviction_score", 0)
        rank = result.get("valuation_rank", 0)
        methods = result.get("methodology_used", [])
        thesis = str(result.get("thesis", ""))[:200]
        err = result.get("error")

        print(f"  {elapsed:.1f}s | {view} | conv={conv} | rank={rank} | methods={methods}")
        print(f"  Thesis: {thesis}")
        if err:
            print(f"  ERROR: {err}")

        # Persist verdict to analyst_research table
        # (write_research manages its own connection + auto-commit)
        if not err:
            try:
                ok = persist_verdict(
                    sym, result,
                    sector=sector, price=price,
                )
                if ok:
                    print(f"  Persisted to analyst_research ✓")
                else:
                    print(f"  Persistence failed (returned False)")
            except Exception as persist_err:
                print(f"  Persistence error: {persist_err}")

        results.append({
            "symbol": sym,
            "view": view,
            "conviction": conv,
            "rank": rank,
            "methods": methods,
            "elapsed": round(elapsed, 1),
            "error": err,
        })

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    ok = [r for r in results if not r["error"]]
    fail = [r for r in results if r["error"]]
    positives = [r for r in ok if r["view"] in ("POSITIVE", "BUY")]
    neutrals = [r for r in ok if r["view"] in ("NEUTRAL", "HOLD")]
    negatives = [r for r in ok if r["view"] in ("NEGATIVE", "SELL")]
    print(f"Total: {len(results)} | OK: {len(ok)} | Failed: {len(fail)}")
    print(f"Views: POSITIVE={len(positives)} NEUTRAL={len(neutrals)} NEGATIVE={len(negatives)}")
    avg_conv = sum(r["conviction"] for r in ok) / len(ok) if ok else 0
    ranks = [r["rank"] for r in ok if r["rank"]]
    print(f"Avg conviction: {avg_conv:.0f}")
    if ranks:
        import statistics
        # stdev needs >=2 points; single-symbol runs (--symbols=X) have 1.
        _sigma = f"σ={statistics.stdev(ranks):.1f} " if len(ranks) >= 2 else ""
        print(f"Rank stats: mean={statistics.mean(ranks):.0f} {_sigma}"
              f"range={min(ranks)}-{max(ranks)}")
    for r in results:
        tag = "OK" if not r["error"] else "FAIL"
        print(
            f"  {tag:4s} {r['symbol']:6s} {r['view']:8s} "
            f"conv={r['conviction']:3d} rank={r.get('rank', 0):3d} {r['elapsed']:5.1f}s {r['methods']}"
        )
    if fail:
        print("\nFailed symbols:")
        for r in fail:
            print(f"  {r['symbol']}: {r['error']}")


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('run lead analyst batch')

    main()
