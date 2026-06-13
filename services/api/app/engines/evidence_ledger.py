from __future__ import annotations

"""evidence_ledger — Evidence Ledger v2 (per-claim citable sources).

Builds a numbered, RICH evidence ledger for a single Lead-Analyst verdict.
Each entry is a self-contained source card a non-technical investor can trust:

    {
      "id": 1,                         # numbered superscript ([^1]) — what the
                                       #   reader sees; the citation marker id
      "evidence_id": "E001",           # internal id (never shown raw to users)
      "kind": "filing_bull",           # internal source kind (composer-pool compat)
      "source_type": "sec_filing",     # coarse type → friendly name mapping
      "source_name": "10-K management discussion",   # user-facing
      "provenance_class": "self_reported",            # independent|market_derived|self_reported|derived
      "source_url": "https://www.sec.gov/...",        # working deep link (or null)
      "as_of": "2025-09-28",           # the date the evidence is dated/filed/published
      "excerpt": "verbatim quote ...", # for news / filings / transcripts (<=300 chars)
      "datapoint": {"label": "Wall Street price target (mean of 32 analysts)",
                    "value": 324.21, "unit": "$"},     # for numeric sources
      "trust_tier": 1,                 # 1 = primary/high-trust ... 4 = low
      "label": "...",                  # short label (composer-pool compat)
      "source_line": "...",            # detailed line (composer-pool compat)
    }

This is a SUPERSET of `narrative_composer._build_source_pool`'s shape, so the
composer can consume the ledger directly as its citation pool — every claim it
writes resolves to a rich card. Reuses existing fetchers and the filing-evidence
items the Lead Analyst already produced (which carry the verbatim filing excerpt
in `body`). Gated by EVIDENCE_LEDGER_V2_ENABLED at the call site.

Engine pattern: never raises; returns a list (possibly empty). No LLM calls.
"""

import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

_MAX_LEDGER_SIZE = int(os.getenv("EVIDENCE_LEDGER_MAX_SIZE", "24"))
_EXCERPT_CHARS = int(os.getenv("EVIDENCE_LEDGER_EXCERPT_CHARS", "300"))
_NEWS_LOOKBACK_DAYS = int(os.getenv("EVIDENCE_LEDGER_NEWS_DAYS", "90"))
_NEWS_MAX = int(os.getenv("EVIDENCE_LEDGER_NEWS_MAX", "3"))


def v2_enabled() -> bool:
    return (os.getenv("EVIDENCE_LEDGER_V2_ENABLED", "0") or "0").strip().lower() in (
        "1", "true", "yes", "on",
    )


_READER_BUCKET_ORDER = ["independent", "market", "company", "model"]


def shape_ledger_for_reader(raw_ledger: Any) -> dict[str, Any]:
    """Shape a raw evidence_ledger_v2 list into reader-facing cards + buckets +
    an independence ratio.

    Single source of truth for the transform: both the /analyst/research route
    and the chat Sources panel call this so they produce byte-identical shapes
    (no internal jargon — every label runs through friendly_labels). Returns
    {evidence, evidence_buckets, independence_ratio, total, independent}; safe on
    empty/non-list input.
    """
    empty = {"evidence": [], "evidence_buckets": None,
             "independence_ratio": None, "total": 0, "independent": 0}
    if not isinstance(raw_ledger, list) or not raw_ledger:
        return empty
    from .friendly_labels import (
        source_name as _source_name,
        provenance_bucket as _bucket,
        provenance_label as _prov_label,
        BUCKET_TITLE as _BUCKET_TITLE,
        BUCKET_BLURB as _BUCKET_BLURB,
    )
    evidence: list[dict[str, Any]] = []
    for e in raw_ledger:
        if not isinstance(e, dict):
            continue
        prov = e.get("provenance_class")
        evidence.append({
            "id": e.get("id"),
            "source_name": e.get("source_name") or _source_name(e.get("source_type") or e.get("kind")),
            "source_type": e.get("source_type"),
            "provenance_class": prov,
            "provenance_label": _prov_label(prov),
            "bucket": _bucket(prov),
            "source_url": e.get("source_url") or None,
            "as_of": e.get("as_of") or None,
            "excerpt": e.get("excerpt") or None,
            "datapoint": e.get("datapoint") or None,
            "trust_tier": e.get("trust_tier"),
        })
    if not evidence:
        return empty
    grouped: dict[str, list[dict[str, Any]]] = {}
    for c in evidence:
        grouped.setdefault(c["bucket"], []).append(c)
    evidence_buckets = {
        "buckets": [
            {
                "key": bk,
                "title": _BUCKET_TITLE.get(bk, bk),
                "blurb": _BUCKET_BLURB.get(bk, ""),
                "items": grouped[bk],
            }
            for bk in _READER_BUCKET_ORDER
            if grouped.get(bk)
        ],
        "total": len(evidence),
    }
    # Independence ratio: independent + market-derived / all classified.
    indep = sum(1 for c in evidence if c["bucket"] in ("independent", "market"))
    total = len(evidence)
    return {
        "evidence": evidence,
        "evidence_buckets": evidence_buckets,
        "independence_ratio": (indep / total) if total else None,
        "total": total,
        "independent": indep,
    }


# ── small helpers ───────────────────────────────────────────────────────────

def _clean_excerpt(text: Any, n: int = _EXCERPT_CHARS) -> str | None:
    """Collapse whitespace, trim to a sentence-ish window <= n chars. Returns
    None when there's nothing meaningful (<40 chars)."""
    if not text:
        return None
    s = " ".join(str(text).split())
    if len(s) < 40:
        return None
    if len(s) <= n:
        return s
    # Trim to the last sentence boundary inside the window for a clean cut.
    window = s[:n]
    cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if cut >= int(n * 0.5):
        return window[: cut + 1]
    return window.rstrip() + "…"


def _as_of_from_source_line(source_line: str | None) -> str | None:
    """Pull a `· filed YYYY-MM-DD` date out of a filing source_line."""
    if not source_line:
        return None
    m = re.search(r"filed\s+(\d{4}-\d{2}-\d{2})", str(source_line))
    return m.group(1) if m else None


def _q1(conn, sql: str, params: dict):
    try:
        from sqlalchemy import text
        return conn.execute(text(sql), params).fetchone()
    except Exception as e:  # pragma: no cover - defensive
        log.debug("evidence_ledger query failed: %s", e)
        return None


# ── the builder ──────────────────────────────────────────────────────────────

def build_evidence_ledger(
    verdict: dict[str, Any],
    symbol: str,
    conn=None,
) -> list[dict[str, Any]]:
    """Build the rich, numbered evidence ledger for one verdict. Never raises.

    `conn` (optional open connection) lets us attach concrete datapoints from
    the consensus / sell-side / forensic / insider tables. When None, the
    ledger still carries the filing excerpts + news + scenario catalysts the
    verdict already has.
    """
    from .friendly_labels import friendly_provider

    ledger: list[dict[str, Any]] = []

    def _append(entry: dict[str, Any]) -> None:
        if len(ledger) >= _MAX_LEDGER_SIZE:
            return
        n = len(ledger) + 1
        entry["id"] = n
        entry["evidence_id"] = f"E{n:03d}"
        # Compat fields for the narrative composer pool + frontend.
        entry.setdefault("label", entry.get("source_name") or "Source")
        entry.setdefault("source_line", entry.get("source_name") or "Source")
        ledger.append(entry)

    sym = (symbol or "").strip().upper()
    # bull_champion / adversarial_challenge / transcript_meta live under
    # `_tool_derived` at composer time (they're only promoted to top-level
    # checklist keys in persist_verdict). Read either location.
    _td = verdict.get("_tool_derived") if isinstance(verdict.get("_tool_derived"), dict) else {}

    def _get(key):
        v = verdict.get(key)
        return v if v is not None else _td.get(key)

    try:
        # 1 + 2: filing evidence (bull = Item 7 MD&A opportunities; bear =
        # Item 1A risk factors). These items already carry the VERBATIM filing
        # excerpt in `body` + a working EDGAR link in `source_url`.
        for side_key, side_kind, side_name in (
            ("bull_champion", "filing_bull", "10-K management discussion"),
            ("adversarial_challenge", "filing_bear", "10-K risk factors"),
        ):
            block = _get(side_key)
            if not isinstance(block, dict):
                continue
            items = block.get("items") or []
            if not isinstance(items, list):
                continue
            # Cap filings at 2 per side (was 3) so company-filing excerpts
            # don't dominate the ledger — the independent/market datapoints
            # below now carry comparable weight.
            for item in items[:2]:
                if not isinstance(item, dict):
                    continue
                title = (item.get("title") or "").strip()
                body = item.get("body") or item.get("description") or ""
                src_line = item.get("source_line") or ""
                _append({
                    "kind": side_kind,
                    "source_type": "sec_filing",
                    "provenance_class": "self_reported",
                    "source_name": side_name,
                    "source_url": item.get("source_url") or None,
                    "as_of": _as_of_from_source_line(src_line),
                    "excerpt": _clean_excerpt(f"{title}. {body}" if title else body),
                    "datapoint": None,
                    "trust_tier": 1,
                    "label": title[:80] or _source_name(item.get("category"), "SEC filing"),
                    "source_line": src_line or "SEC 10-K filing",
                })
    except Exception as e:
        log.debug("evidence_ledger: filing items failed for %s: %s", sym, e)

    # 3: recent NEWS — token-exact + primary-pinned + STRICT headline
    # relevance (the headline must NAME this company) so the cited article is
    # genuinely about THIS symbol. This is stricter than the briefing path:
    # for a CITED source, precision beats recall — better no news than an
    # off-topic piece (the JPM/XRP + Intel-on-AAPL bugs). Deduped by url +
    # normalized headline.
    try:
        from .news_summarizer import get_recent_news, headline_about_symbol
        arts = get_recent_news(
            sym, lookback_days=_NEWS_LOOKBACK_DAYS,
            include_pr_wires=False, limit=120, require_primary=True,
        )
        _seen_news: set[str] = set()
        _added = 0
        for a in arts:
            if _added >= _NEWS_MAX:
                break
            url = a.get("url")
            if not url:
                continue
            headline = (a.get("headline") or "").strip()
            # Strict: require the headline to resolve to THIS company (drop
            # generic / off-topic pieces that name no recognized company).
            if not headline_about_symbol(headline, sym, strict=True):
                continue
            dedup_key = (url or "").strip().lower() or " ".join(headline.lower().split())
            if dedup_key in _seen_news:
                continue
            _seen_news.add(dedup_key)
            _added += 1
            body = a.get("full_text") or a.get("body_excerpt") or ""
            excerpt = _clean_excerpt(body) or _clean_excerpt(headline)
            tier = a.get("credibility_tier") or 3
            _append({
                "kind": "news",
                "source_type": "news",
                "provenance_class": "independent",
                "source_name": friendly_provider(a.get("source")) or "News article",
                "source_url": url,
                "as_of": str(a.get("published_at"))[:10] if a.get("published_at") else None,
                "excerpt": excerpt,
                "datapoint": None,
                "trust_tier": int(tier) if isinstance(tier, (int, float)) else 3,
                "label": headline[:90] or "News article",
                "source_line": headline[:160] or "Recent news",
            })
    except Exception as e:
        log.debug("evidence_ledger: news failed for %s: %s", sym, e)

    # 4: transcript — exact earnings-call date when persisted.
    try:
        tm = _get("transcript_meta") or {}
        if isinstance(tm, dict):
            call_date = tm.get("call_date") or tm.get("event_date")
            quarter = tm.get("quarter_label")
            if call_date or quarter:
                _append({
                    "kind": "earnings_call",
                    "source_type": "transcript",
                    "provenance_class": "self_reported",
                    "source_name": "Earnings call",
                    "source_url": tm.get("url") or None,
                    "as_of": str(call_date)[:10] if call_date else None,
                    "excerpt": _clean_excerpt(tm.get("quote") or tm.get("excerpt")),
                    "datapoint": None,
                    "trust_tier": 1,
                    "label": (f"{quarter} earnings call" if quarter else "Earnings call"),
                    "source_line": (
                        f"{quarter or 'Earnings'} call transcript"
                        + (f", {str(call_date)[:10]}" if call_date else "")
                    ),
                })
    except Exception as e:
        log.debug("evidence_ledger: transcript failed for %s: %s", sym, e)

    # 5–8: concrete numeric datapoints from the signal tables. Use a FRESH
    # connection (not the LA's `conn`, which at composer time may be inside an
    # aborted transaction — that silently killed every datapoint query in the
    # first live run). Falls back to the passed conn if a fresh one can't open.
    if sym:
        _dp_conn = None
        _own = False
        try:
            from ..db import get_engine
            _dp_conn = get_engine().connect()
            _own = True
        except Exception:
            _dp_conn = conn
        if _dp_conn is not None:
            try:
                _append_datapoints(ledger, _append, verdict, sym, _dp_conn)
            except Exception as e:
                log.debug("evidence_ledger: datapoints failed for %s: %s", sym, e)
            finally:
                if _own:
                    try:
                        _dp_conn.close()
                    except Exception:
                        pass

    # 9: per-scenario catalysts — Dawo's own scenario analysis. Internal but
    # citeable so the composer can ground "the base case rests on [^N]".
    try:
        per_scen = verdict.get("per_scenario_assumptions") or {}
        if isinstance(per_scen, dict):
            for name in ("base", "bull", "bear"):
                bundle = per_scen.get(name)
                if not isinstance(bundle, dict):
                    continue
                catalyst = bundle.get("catalyst")
                if not catalyst:
                    continue
                _append({
                    "kind": f"scenario_{name}",
                    "source_type": "scenario",
                    "provenance_class": "derived",
                    "source_name": "Dawo scenario analysis",
                    "source_url": None,
                    "as_of": None,
                    "excerpt": None,
                    "datapoint": {
                        "label": f"{name.capitalize()}-case catalyst",
                        "value": str(catalyst)[:160],
                        "unit": None,
                    },
                    "trust_tier": 3,
                    "label": f"{name.capitalize()}-case catalyst",
                    "source_line": f"{name.capitalize()}-case scenario catalyst: {str(catalyst)[:120]}",
                })
    except Exception as e:
        log.debug("evidence_ledger: scenarios failed for %s: %s", sym, e)

    return ledger


def _append_datapoints(ledger, _append, verdict, sym, conn) -> None:
    """Attach concrete numeric datapoints from the signal tables. Each is a
    self-contained, checkable figure with a plain-English label + as-of."""

    # Sell-side price target (independent).
    row = _q1(conn,
        "SELECT target_mean, target_low, target_high, "
        "buy_count, hold_count, sell_count, strong_buy_count, strong_sell_count, "
        "source, fetched_at FROM sell_side_ratings "
        "WHERE symbol = :s ORDER BY fetched_at DESC NULLS LAST LIMIT 1",
        {"s": sym})
    if row and row[0] is not None:
        n_analysts = sum(int(x or 0) for x in row[3:8])
        label = "Wall Street price target"
        if n_analysts:
            label = f"Wall Street price target (mean of {n_analysts} analysts)"
        _append({
            "kind": "sell_side_consensus",
            "source_type": "sell_side",
            "provenance_class": "independent",
            "source_name": "Sell-side analysts",
            "source_url": None,
            "as_of": str(row[9])[:10] if row[9] else None,
            "excerpt": None,
            "datapoint": {"label": label, "value": round(float(row[0]), 2), "unit": "$",
                          "range": [row[1], row[2]] if row[1] is not None and row[2] is not None else None},
            "trust_tier": 1,
            "label": label,
            "source_line": (f"Sell-side consensus, {n_analysts} analysts" if n_analysts else "Sell-side consensus"),
        })

    # Forward consensus estimates (independent).
    row = _q1(conn,
        "SELECT eps_est_mean, rev_est_mean, num_analysts, period_end, fetched_at "
        "FROM consensus_estimates WHERE symbol = :s "
        "ORDER BY fetched_at DESC NULLS LAST LIMIT 1",
        {"s": sym})
    if row and (row[0] is not None or row[1] is not None):
        n = int(row[2] or 0)
        period = str(row[3])[:10] if row[3] else None
        if row[0] is not None:
            label = "Consensus forward EPS estimate"
            if period:
                label += f" (period ending {period})"
            _append({
                "kind": "consensus",
                "source_type": "consensus",
                "provenance_class": "independent",
                "source_name": "Analyst consensus",
                "source_url": None,
                "as_of": str(row[4])[:10] if row[4] else None,
                "excerpt": None,
                "datapoint": {"label": label, "value": round(float(row[0]), 2), "unit": "$/sh"},
                "trust_tier": 1,
                "label": label,
                "source_line": (f"Forward consensus, {n} analysts" if n else "Forward consensus estimate"),
            })

    # Accounting-quality forensic check (company-reported XBRL).
    row = _q1(conn,
        "SELECT piotroski_f, beneish_m, beneish_flag, run_ts FROM forensic_signals "
        "WHERE symbol = :s ORDER BY run_ts DESC NULLS LAST LIMIT 1",
        {"s": sym})
    if row and row[0] is not None:
        _append({
            "kind": "forensic",
            "source_type": "forensic",
            "provenance_class": "self_reported",
            "source_name": "Accounting-quality check",
            "source_url": None,
            "as_of": str(row[3])[:10] if row[3] else None,
            "excerpt": None,
            "datapoint": {"label": "Piotroski F-Score (financial-health, 0–9)",
                          "value": int(row[0]), "unit": "/9"},
            "trust_tier": 2,
            "label": "Piotroski F-Score",
            "source_line": "Forensic accounting-quality screen on the company's XBRL filings",
        })

    # Insider activity (market-derived).
    row = _q1(conn,
        "SELECT net_buy_90d_usd, exec_buy_count, exec_sell_count, run_ts "
        "FROM insider_signals WHERE symbol = :s ORDER BY run_ts DESC NULLS LAST LIMIT 1",
        {"s": sym})
    if row and row[0] is not None and float(row[0]) != 0.0:
        net = float(row[0])
        direction = "net buying" if net > 0 else "net selling"
        _append({
            "kind": "insider",
            "source_type": "insider",
            "provenance_class": "market_derived",
            "source_name": "Insider transactions",
            "source_url": None,
            "as_of": str(row[3])[:10] if row[3] else None,
            "excerpt": None,
            "datapoint": {"label": f"Insider {direction}, trailing 90 days",
                          "value": round(net, 0), "unit": "$"},
            "trust_tier": 1,
            "label": f"Insider {direction} (90d)",
            "source_line": "Insider transactions from SEC Form 4 filings",
        })

    # The Sources panel is the *evidence base*, not just what the LA cited —
    # so enumerate EVERY wired independent/market/company signal that has data
    # for this symbol, via each engine's own fetcher (resilient to table/col
    # drift). Each is best-effort; a failing pull logs a WARNING (no silent
    # drop) and is skipped. A small adapter turns each fetcher's dict into a
    # ledger datapoint entry.
    sector = (verdict.get("sector") or (verdict.get("_tool_derived") or {}).get("sector") or "")

    def _try(label_for_log, fn):
        try:
            return fn()
        except Exception as e:
            log.warning("evidence_ledger: %s pull failed for %s: %s", label_for_log, sym, e)
            return None

    # 13F institutional ownership (market-derived).
    inst = _try("13f", lambda: _fetch("institutional_engine", "fetch_institutional_signal", sym))
    if isinstance(inst, dict) and inst.get("holder_count"):
        net_chg = inst.get("net_change_pct")
        if net_chg is not None:
            lbl = f"13F institutional holders ({'+' if net_chg >= 0 else ''}{net_chg:.1%} shares QoQ)"
            val = round(net_chg, 4)
            unit = "QoQ"
        else:
            lbl = "13F institutional holders"
            val = inst.get("holder_count")
            unit = "filers"
        _append({
            "kind": "institutional", "source_type": "institutional",
            "provenance_class": "market_derived", "source_name": "13F institutional filings",
            "source_url": None, "as_of": str(inst.get("as_of"))[:10] if inst.get("as_of") else None,
            "excerpt": None,
            "datapoint": {"label": lbl, "value": val, "unit": unit},
            "trust_tier": 1, "label": "13F institutional flow",
            "source_line": f"{inst.get('holder_count')} institutional filers (SEC 13F)",
        })

    # Short interest (market-derived).
    si = _try("short_interest", lambda: _fetch("short_interest", "fetch_short_interest_signal", sym))
    if isinstance(si, dict) and si.get("pct_of_shares_outstanding") is not None:
        pct = float(si["pct_of_shares_outstanding"])
        dtc = si.get("days_to_cover")
        _append({
            "kind": "short_interest", "source_type": "short_interest",
            "provenance_class": "market_derived", "source_name": "Short interest (FINRA)",
            "source_url": None, "as_of": str(si.get("settlement_date"))[:10] if si.get("settlement_date") else None,
            "excerpt": None,
            "datapoint": {"label": "Short interest, % of shares outstanding"
                          + (f"; {dtc} days to cover" if dtc is not None else ""),
                          "value": round(pct, 2), "unit": "%"},
            "trust_tier": 1, "label": "Short interest",
            "source_line": "FINRA consolidated short interest",
        })

    # Guidance consistency / management track record (self-reported track record).
    gc = _try("guidance_consistency", lambda: _fetch("guidance_consistency_engine", "fetch_guidance_consistency", sym))
    if isinstance(gc, dict) and gc.get("band") and gc.get("band") != "INSUFFICIENT":
        _append({
            "kind": "guidance_consistency", "source_type": "guidance_consistency",
            "provenance_class": "self_reported", "source_name": "Management guidance track record",
            "source_url": None, "as_of": str(gc.get("as_of"))[:10] if gc.get("as_of") else None,
            "excerpt": None,
            "datapoint": {"label": f"Guidance credibility ({gc.get('hits_count')}/"
                          f"{(gc.get('hits_count') or 0) + (gc.get('misses_count') or 0)} quarters hit)",
                          "value": gc.get("credibility_score"), "unit": f"/100 ({gc.get('band')})"},
            "trust_tier": 2, "label": "Guidance consistency",
            "source_line": f"{gc.get('n_quarters_analyzed')}Q guide-vs-outturn track record",
        })

    # Peer cross-read (independent triangulation).
    pc = _try("peer_crossread", lambda: _fetch("peer_crossread", "fetch_peer_crossread", sym, conn=conn))
    if isinstance(pc, dict) and pc.get("growth_vs_peers"):
        _append({
            "kind": "peer_crossread", "source_type": "peer_crossread",
            "provenance_class": "independent", "source_name": "Peer cross-read",
            "source_url": None, "as_of": None, "excerpt": None,
            "datapoint": {"label": f"Growth vs peers ({pc.get('growth_vs_peers')}, n={pc.get('peer_count')})"
                          + (" — guidance DIVERGES from peers" if pc.get("guidance_divergence") else ""),
                          "value": pc.get("subject_growth_5y"), "unit": "5y CAGR"},
            "trust_tier": 2, "label": "Peer cross-read",
            "source_line": "Independent peer-relative growth + guidance triangulation",
        })

    # Activist filings (independent).
    av = _try("activist", lambda: _fetch("activist_engine", "fetch_activist_signal", sym))
    if isinstance(av, dict) and (av.get("known_activist_count") or 0) > 0:
        filers = ", ".join((av.get("known_activist_filers") or [])[:3])
        _append({
            "kind": "activist", "source_type": "activist",
            "provenance_class": "independent", "source_name": "Activist 13D filings",
            "source_url": None, "as_of": None, "excerpt": None,
            "datapoint": {"label": f"Recognized activist filers: {filers}" if filers else "Activist 13D filings",
                          "value": av.get("known_activist_count"), "unit": "filers"},
            "trust_tier": 1, "label": "Activist filings",
            "source_line": "Schedule 13D/13D-A activist positions (SEC EDGAR)",
        })

    # Short-seller reports (independent).
    ssr = _try("short_seller", lambda: _fetch("short_seller_engine", "fetch_short_seller_signal", sym))
    if isinstance(ssr, dict) and (ssr.get("report_count") or ssr.get("reports")):
        n_rep = ssr.get("report_count") or len(ssr.get("reports") or [])
        if n_rep:
            _append({
                "kind": "short_seller", "source_type": "short_seller",
                "provenance_class": "independent", "source_name": "Short-seller reports",
                "source_url": (ssr.get("reports") or [{}])[0].get("url") if ssr.get("reports") else None,
                "as_of": None, "excerpt": None,
                "datapoint": {"label": "Activist short-seller report(s) published", "value": n_rep, "unit": "reports"},
                "trust_tier": 2, "label": "Short-seller reports",
                "source_line": "Published short-seller research (Hindenburg / Muddy Waters / etc.)",
            })

    # Proxy governance (company-reported DEF 14A).
    gov = _try("governance", lambda: _fetch("proxy_governance_engine", "fetch_governance_signal", sym))
    if isinstance(gov, dict) and (gov.get("summary") or gov.get("board_independence_pct") is not None):
        indep = gov.get("board_independence_pct")
        _append({
            "kind": "proxy_governance", "source_type": "proxy_governance",
            "provenance_class": "self_reported", "source_name": "Governance (DEF 14A proxy)",
            "source_url": gov.get("source_url") or None,
            "as_of": str(gov.get("filing_date"))[:10] if gov.get("filing_date") else None,
            "excerpt": _clean_excerpt(gov.get("summary")),
            "datapoint": ({"label": "Board independence", "value": round(float(indep), 0), "unit": "%"}
                          if indep is not None else None),
            "trust_tier": 2, "label": "Governance (DEF 14A)",
            "source_line": "DEF 14A proxy statement governance review",
        })

    # Alt-demand nowcast (independent).
    ad = _try("alt_demand", lambda: _fetch("alt_demand_engine", "fetch_alt_demand_signal", sym))
    if isinstance(ad, dict) and ad.get("note"):
        _append({
            "kind": "alt_demand", "source_type": "alt_demand",
            "provenance_class": "independent", "source_name": "Alt-demand nowcast",
            "source_url": None, "as_of": str(ad.get("as_of"))[:10] if ad.get("as_of") else None,
            "excerpt": _clean_excerpt(ad.get("note")), "datapoint": None,
            "trust_tier": 3, "label": "Alt-demand nowcast",
            "source_line": "Independent alt-demand nowcast (web/app activity)",
        })

    # Clinical pipeline (independent, pharma-gated inside the fetcher).
    ct = _try("clinical", lambda: _fetch("clinical_trials_engine", "fetch_clinical_signal", sym))
    if isinstance(ct, dict) and ct.get("note") and ct.get("note") != "no active clinical-trial signal":
        _append({
            "kind": "clinical_trials", "source_type": "clinical_trials",
            "provenance_class": "independent", "source_name": "Clinical trial pipeline (ClinicalTrials.gov)",
            "source_url": None, "as_of": str(ct.get("as_of"))[:10] if ct.get("as_of") else None,
            "excerpt": _clean_excerpt(ct.get("note")), "datapoint": None,
            "trust_tier": 1, "label": "Clinical pipeline",
            "source_line": "ClinicalTrials.gov active-trial pipeline",
        })

    # Energy macro (independent, energy-sector-gated by us — it's a global panel).
    if any(k in (sector or "").lower() for k in ("energy", "oil", "gas")):
        em = _try("energy_macro", lambda: _fetch("energy_macro_engine", "fetch_energy_macro_signal", region="us"))
        if isinstance(em, dict) and em.get("summary"):
            _append({
                "kind": "energy_macro", "source_type": "energy_macro",
                "provenance_class": "independent", "source_name": "Energy macro panel (Baker Hughes / EIA / OPEC)",
                "source_url": None, "as_of": str(em.get("as_of"))[:10] if em.get("as_of") else None,
                "excerpt": _clean_excerpt(em.get("summary")), "datapoint": None,
                "trust_tier": 2, "label": "Energy market conditions",
                "source_line": "Baker Hughes rig count + EIA petroleum + OPEC",
            })


def _fetch(module_name: str, fn_name: str, *args, **kwargs):
    """Import an engine fetcher lazily + call it. Isolated so a missing
    module/function never breaks the ledger build."""
    import importlib
    mod = importlib.import_module(f".{module_name}", package=__package__)
    fn = getattr(mod, fn_name)
    return fn(*args, **kwargs)
