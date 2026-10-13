"""digest_email — weekly Updates digest email (2026-05-18, C3).

Sends each opt-in user the same brief the Today surface shows, rendered as a
written email and laid out in the SAME 4-tier IA (2026-06-15):
  1. Hero — pulse verdict + Dawo's headline + portfolio value (de-emphasized).
  2. Facts — 'The market' + 'Your portfolio' cards (structured facts).
  3. Dawo's weekly perspective — the portfolio narrative.
  4. What changed — the top flagged insights.
Skips users whose only material picks have all been viewed in-app and who have
no note (suppression rule: if you already saw it, you don't get an email).

Flow:
1. `pick_top_insights_for_digest(user_id, limit=3)` reads
   user_advisor_insights, applies the same urgency × type-priority ordering
   the in-app feed uses, filters viewed_at IS NULL (the 'What changed' tier).
2. `send_user_digest` fetches the full `morning_brief` (facts + note) and calls
   `render_digest_html(insights, url, narrative=…, brief=…)` to build the body.
3. `send_user_digest(user_id, email)` ties them together + calls
   email_sender._send.
4. `job_send_daily_digest` (in workers/scheduler.py) iterates active opt-in
   users Monday at 12:00 UTC.

Env flags:
- DIGEST_EMAIL_ENABLED — kill switch (default "0", flip to "1" to send live)
- APP_BASE_URL — already used by email_sender; CTA deep-links to
  {APP_BASE_URL}/#updates

Reuses `email_sender._send` for delivery (List-Unsubscribe header,
CAN-SPAM footer, opt-out check all already wired).
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine
from . import email_sender
from .email_sender import APP_BASE_URL, _send, is_email_opted_out, with_email_src

log = logging.getLogger(__name__)

DIGEST_EMAIL_ENABLED = os.getenv("DIGEST_EMAIL_ENABLED", "0").lower() in ("1", "true", "yes")
DIGEST_LIMIT = int(os.getenv("DIGEST_EMAIL_LIMIT", "3"))
DIGEST_SEND_PACING_MS = int(os.getenv("DIGEST_EMAIL_PACING_MS", "200"))

# Same priority order as advisor_insights._build_insights so the digest
# matches what the user would see in the Updates feed.
_URGENCY_RANK = {"high": 0, "normal": 1, "low": 2}
_TYPE_PRIORITY = {
    "forensic_flag": 0, "big_price_move": 1, "earnings_beat_miss": 2,
    "rating_change": 10, "estimate_revision": 11, "material_event": 12,
    "thesis_updated": 13, "conviction_change": 14, "portfolio_pulse": 15,
    "news_sentiment": 20, "earnings_upcoming": 21, "market_context": 22,
    "goal_behind": 23, "goal_on_track": 24, "action_reminder": 25,
    "portfolio_all_clear": 26,
}


def pick_top_insights_for_digest(user_id: str, limit: int = DIGEST_LIMIT) -> list[dict]:
    """Return up to `limit` unviewed insights for the user, sorted by priority.

    Source: today's `user_advisor_insights` rows where dismissed=false and
    viewed_at IS NULL. Sorted by urgency then type priority.
    """
    eng = get_engine()
    # Weekly digest → look back 7 days so a Monday email captures the week.
    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    is_sqlite = eng.dialect.name == "sqlite"
    dismissed_expr = "dismissed = 0" if is_sqlite else "dismissed = false"
    try:
        with eng.connect() as conn:
            rows = conn.execute(text(
                f"""
                SELECT id, type, symbol, headline, detail, urgency, data_json
                FROM user_advisor_insights
                WHERE user_id = :uid
                  AND insight_date >= :since
                  AND {dismissed_expr}
                  AND viewed_at IS NULL
                """
            ), {"uid": user_id, "since": since}).all()
    except Exception as exc:
        log.warning("digest_email: pick query failed for %s: %s", user_id, exc)
        return []

    items: list[dict] = []
    for r in rows:
        d = dict(r._mapping)
        if isinstance(d.get("data_json"), str):
            try:
                d["data_json"] = json.loads(d["data_json"])
            except Exception:
                d["data_json"] = {}
        items.append(d)

    items.sort(key=lambda i: (
        _URGENCY_RANK.get(str(i.get("urgency", "normal")), 1),
        _TYPE_PRIORITY.get(str(i.get("type", "")), 99),
    ))
    # Dedup so the "N updates" are N DISTINCT things: keep only the top-ranked
    # insight per symbol (portfolio-level / symbol-less items are keyed by type
    # so unrelated ones aren't collapsed). Prevents e.g. "NVDA forensic flag" ×3.
    seen: set[str] = set()
    deduped: list[dict] = []
    for i in items:
        key = str(i.get("symbol") or "").upper() or f"_type:{i.get('type')}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(i)
    return deduped[:limit]


def _esc(s) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _render_narrative_html(n: dict, held_set: set[str] | None = None) -> str:
    """Render the Analyst's Note as prose HTML for the email body — the same
    object the Today surface renders, here as a written note (lede →
    portfolio read → what stands out → worth a look → what we're watching).

    `held_set` (uppercase tickers) marks which symbols the reader owns so held
    names render in accent and adjacent context ('Worth a look', watch items)
    reads as not-yours.
    """
    held_set = held_set or set()

    def _held(symbol: str | None) -> bool:
        return (symbol or "").strip().upper() in held_set
    label = (f'<div style="font-size:0.7rem;font-weight:700;letter-spacing:0.08em;'
             f'text-transform:uppercase;color:{_C_MUTED};margin:18px 0 8px;">{{}}</div>')
    p_lead = f'<p style="font-size:1rem;font-weight:600;color:{_C_TEXT};line-height:1.5;margin:0 0 12px;">{{}}</p>'
    p_body = f'<p style="font-size:0.9rem;color:{_C_TEXT2};line-height:1.6;margin:0 0 10px;">{{}}</p>'
    sym = f'<span style="font-weight:700;color:{_C_TEXT};">{{}} </span>'
    parts: list[str] = []
    if n.get("market_take"):
        parts.append(p_lead.format(_esc(n["market_take"])))
    market_news = n.get("market_news") or []
    if market_news:
        parts.append(label.format("What&#39;s moving markets"))
        for m in market_news:
            head = _esc(m.get("headline"))
            parts.append(p_body.format(f"{sym.format(head)}{_esc(m.get('analysis'))}"))
    if n.get("portfolio_read"):
        parts.append(p_body.format(_esc(n["portfolio_read"])))
    stock_notes = n.get("stock_notes") or []
    if stock_notes:
        parts.append(label.format("What stands out"))
        for s in stock_notes:
            pill = _sym_link(s.get("symbol"), held=_held(s.get("symbol")))
            parts.append(p_body.format(pill + _esc(s.get("body"))))
    pitch = n.get("idea_pitch")
    if pitch and pitch.get("body"):
        parts.append(label.format("Worth a look"))
        # The idea pitch is, by schema, the most compelling NOT-held idea.
        pill = _sym_link(pitch.get("symbol"), held=_held(pitch.get("symbol")))
        parts.append(p_body.format(pill + _esc(pitch.get("body"))))
    watch = n.get("watch_items") or []
    if watch:
        parts.append(label.format("What we&#39;re watching"))
        for w in watch:
            pill = _sym_link(w.get("symbol"), held=_held(w.get("symbol")))
            parts.append(p_body.format(pill + _esc(w.get("body"))))
    return f'<div style="padding:4px 16px 8px;">{"".join(parts)}</div>'


# ── Email palette (LIGHT; email clients can't resolve CSS variables). Values
# are the app's [data-theme="light"] tokens (WCAG-checked) so the email reads
# like a native light email, not a dark graphic. Color = signal only.
_C_TEXT = "#0b1220"          # ink / primary
_C_TEXT2 = "#475467"         # secondary
_C_MUTED = "#667085"         # muted labels / footer
_C_ACCENT = "#1183D1"        # CTA button background (white text on it)
_C_ACCENT_TEXT = "#0A6BAF"   # accent as small text / links (AA on white)
_C_ACCENT_BG = "#dceffb"     # accent tint fill (symbol pills)
_C_ACCENT_BORDER = "#8fc8ea"  # accent tint outline
_C_GOOD = "#15803d"          # tones darkened for AA on white
_C_WARN = "#b45309"
_C_BAD = "#b91c1c"
_C_SUBBORDER = "rgba(15,23,42,0.08)"   # hairline divider (border-soft on white)

_PULSE_LABEL = {"strong": "On track", "steady": "Steady", "attention": "Needs a look"}
_PULSE_HEX = {"strong": _C_GOOD, "steady": _C_WARN, "attention": _C_BAD}
_PULSE_TINT = {"strong": "#dcf2e3", "steady": "#fceacb", "attention": "#fbdddd"}
_INDEX_LABEL = {"SPY": "S&amp;P 500", "QQQ": "Nasdaq", "DIA": "Dow"}

_SECTION_LABEL = (
    f"font-size:0.7rem;font-weight:700;letter-spacing:0.08em;"
    f"text-transform:uppercase;color:{_C_MUTED};"
)


def _sym_link(symbol: str | None, held: bool = True) -> str:
    """Ticker link that deep-links to the symbol's deep-dive on the web app
    ({APP_BASE_URL}/#symbol/<TICKER>) so an email reader jumps straight to the
    specific name. Held names render in accent (yours); not-held names render
    muted with a small 'watch' tag so adjacent context isn't mistaken for a
    holding. '' for a missing symbol."""
    s = _esc((symbol or "").strip().upper())
    if not s:
        return ""
    href = with_email_src(f"{APP_BASE_URL}/#symbol/{s}")
    if held:
        return (f'<a href="{href}" '
                f'style="font-weight:700;color:{_C_ACCENT_TEXT};text-decoration:none;">{s} </a>')
    watch_tag = (f'<span style="font-size:0.62rem;font-weight:600;color:{_C_MUTED};'
                 f'border:1px solid {_C_SUBBORDER};border-radius:4px;padding:0 4px;'
                 f'margin-left:2px;text-transform:uppercase;letter-spacing:0.04em;'
                 f'vertical-align:1px;">watch</span>')
    return (f'<a href="{href}" '
            f'style="font-weight:700;color:{_C_TEXT2};text-decoration:none;">{s}</a>{watch_tag} ')


def _trim_to_word(s: str, limit: int = 250) -> str:
    """Trim to a sentence boundary under `limit` (else the last whole word), so a
    digest detail never ends mid-word with an ellipsis."""
    s = (s or "").strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    for term in (". ", "! ", "? "):
        idx = cut.rfind(term)
        if idx >= limit * 0.5:
            return cut[: idx + 1].strip()
    idx = cut.rfind(" ")
    return (cut[:idx] if idx > 0 else cut).rstrip(" ,;:") + "…"


def _money(n) -> str:
    try:
        return f"${float(n):,.0f}"
    except Exception:
        return ""


def _pct(n) -> str:
    try:
        v = float(n)
    except Exception:
        return ""
    return f"{'+' if v >= 0 else ''}{v:.1f}%"


def _tone_hex(n) -> str:
    try:
        return _C_GOOD if float(n) >= 0 else _C_BAD
    except Exception:
        return _C_MUTED


def _fmt_event_date(s) -> str:
    """ISO 'YYYY-MM-DD' → a reader-proof date. Upcoming dates render relative
    ('today' / 'tomorrow' / 'in 6 days') so a same-week read is instant; dates
    beyond two weeks (or in the past, for an archived email) keep the year
    ('Jun 17, 2026') so they're never ambiguous. Falls back to the raw value."""
    try:
        dt = datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
        today = datetime.now(timezone.utc).date()
        delta = (dt - today).days
        if delta == 0:
            return "today"
        if delta == 1:
            return "tomorrow"
        if 2 <= delta <= 14:
            return f"in {delta} days"
        return dt.strftime("%b ") + f"{dt.day}, {dt.year}"
    except Exception:
        return _esc(s)


def _subcard(inner: str) -> str:
    # A hairline-divider section, NOT a filled box — filled boxes inside an email
    # body re-create the "pasted panel" look. Facts flow as body text.
    return (f'<div style="border-top:1px solid {_C_SUBBORDER};'
            f'padding:14px 16px 4px;">{inner}</div>')


def _render_market_block_html(snap: dict | None) -> str:
    """'The market' — structured broad-market facts (index/rotation/notable/risk),
    mirroring the Today 'Market' card. The deterministic market headline is NOT
    shown here (it leads the hero only when the note is absent), matching Today."""
    if not snap or not snap.get("available"):
        return ""
    bits: list[str] = [f'<div style="{_SECTION_LABEL}margin-bottom:7px;">The market</div>']
    # Index snapshot
    idx = snap.get("index") or {}
    iparts = []
    for s in ("SPY", "QQQ", "DIA"):
        cell = idx.get(s)
        if cell and cell.get("change_pct") is not None:
            cp = cell["change_pct"]
            iparts.append(f'{_INDEX_LABEL.get(s, s)} '
                          f'<span style="color:{_tone_hex(cp)};font-weight:600;">{_pct(cp)}</span>')
    if iparts:
        bits.append(f'<div style="font-size:0.82rem;color:{_C_TEXT2};margin-bottom:6px;">{" · ".join(iparts)}</div>')
    # Sector rotation
    rot = snap.get("rotation") or {}
    lead = ", ".join((rot.get("leading") or [])[:2])
    lag = ", ".join((rot.get("lagging") or [])[:2])
    rbits = []
    if lead:
        rbits.append(f'<span style="color:{_C_MUTED};">Leading:</span> {_esc(lead)}')
    if lag:
        rbits.append(f'<span style="color:{_C_MUTED};">Lagging:</span> {_esc(lag)}')
    if rbits:
        bits.append(f'<div style="font-size:0.8rem;color:{_C_TEXT2};margin-bottom:6px;">{" · ".join(rbits)}</div>')
    # Notable moves (curated, not a leaderboard)
    moves = snap.get("notable_moves") or []
    if moves:
        mparts = [f'{_esc(m.get("symbol"))} '
                  f'<span style="color:{_tone_hex(m.get("change_pct"))};font-weight:600;">{_pct(m.get("change_pct"))}</span>'
                  for m in moves[:3]]
        bits.append(f'<div style="font-size:0.8rem;color:{_C_TEXT2};margin-bottom:6px;">'
                    f'<span style="color:{_C_MUTED};">Notable:</span> {" · ".join(mparts)}</div>')
    # Risk gauge — each cryptic term gets a plain-English read so a new reader
    # knows whether it's good or bad without already speaking the dialect.
    gauge: list[str] = []
    regime = snap.get("regime") or {}
    if regime.get("regime"):
        gauge.append(_esc(str(regime["regime"]).replace("_", " ")))
    breadth = snap.get("breadth") or {}
    p = breadth.get("pct_positive_mom_12m")
    if p is not None:
        if p >= 60:
            gauge.append("breadth broad (healthy)")
        elif p < 40:
            gauge.append("breadth weak (fragile)")
        else:
            gauge.append("breadth mixed")
    vix = snap.get("vix") or {}
    if vix.get("band"):
        band = str(vix["band"]).strip().lower()
        read = {"elevated": " (caution)", "high": " (caution)",
                "low": " (calm)", "calm": ""}.get(band, "")
        gauge.append(f'VIX {_esc(vix["band"])}{read}')
    if gauge:
        bits.append(f'<div style="font-size:0.76rem;color:{_C_MUTED};">{" · ".join(gauge)}</div>')
    return _subcard("".join(bits))


def _thesis_summary_line(td) -> str:
    """'NVDA, AMD at risk · 4 on track' — or 'all 6 on track', or the gated count."""
    if not td:
        return ""
    if isinstance(td, dict):  # gated shape (Starter)
        cnt = td.get("count")
        if cnt:
            return (f'<div style="font-size:0.8rem;color:{_C_TEXT2};margin-bottom:6px;">'
                    f'<span style="color:{_C_MUTED};">Theses:</span> {int(cnt)} tracked</div>')
        return ""
    if not isinstance(td, list):
        return ""
    at_risk = [t for t in td if isinstance(t, dict) and t.get("status") in ("threatened", "watch")]
    total = len(td)
    on_track = total - len(at_risk)
    if at_risk:
        syms = ", ".join(_esc(t.get("symbol")) for t in at_risk[:3])
        extra = (f'<span style="color:{_C_MUTED};"> · {on_track} on track</span>'
                 if on_track > 0 else "")
        # One-line legend: 'at risk' is jargon until defined, and an email can't
        # tooltip — so the reader knows whether a click is warranted.
        legend = (f'<div style="font-size:0.72rem;color:{_C_MUTED};margin:-2px 0 6px;">'
                  f'at risk = a thesis assumption broke or a catalyst slipped</div>')
        return (f'<div style="font-size:0.8rem;margin-bottom:2px;">'
                f'<span style="color:{_C_MUTED};">Theses:</span> '
                f'<span style="color:{_C_BAD};">{syms} at risk</span>{extra}</div>{legend}')
    if total > 0:
        return (f'<div style="font-size:0.8rem;margin-bottom:6px;">'
                f'<span style="color:{_C_MUTED};">Theses:</span> '
                f'<span style="color:{_C_GOOD};">all {total} on track</span></div>')
    return ""


def _render_portfolio_block_html(recap: dict | None, thesis_dashboard,
                                 calendar: list | None, positioning: str | None) -> str:
    """'Your portfolio' — structured facts (movers, thesis summary, this week,
    positioning), mirroring the Today 'Portfolio' card. Returns '' when empty."""
    recap = recap or {}
    bits: list[str] = [f'<div style="{_SECTION_LABEL}margin-bottom:7px;">Your portfolio</div>']
    rendered = False
    # Movers
    movers = (recap.get("top_movers") or [])[:4]
    if movers:
        mparts = [f'{_esc(m.get("symbol"))} '
                  f'<span style="color:{_tone_hex(m.get("change_pct"))};font-weight:600;">{_pct(m.get("change_pct"))}</span>'
                  for m in movers]
        bits.append(f'<div style="font-size:0.8rem;color:{_C_TEXT2};margin-bottom:6px;">'
                    f'<span style="color:{_C_MUTED};">Movers:</span> {" · ".join(mparts)}</div>')
        rendered = True
    # Thesis summary
    tline = _thesis_summary_line(thesis_dashboard)
    if tline:
        bits.append(tline)
        rendered = True
    # This week (earnings / catalysts in the next 7 days)
    cal = (calendar or [])[:4]
    if cal:
        cparts = [f'<span style="color:{_C_TEXT};font-weight:600;">{_esc(e.get("symbol"))}</span> {_fmt_event_date(e.get("date"))}'
                  for e in cal]
        bits.append(f'<div style="font-size:0.8rem;color:{_C_TEXT2};margin-bottom:6px;">'
                    f'<span style="color:{_C_MUTED};">This week:</span> {" · ".join(cparts)}</div>')
        rendered = True
    # Positioning — the "what you might be missing" read
    if positioning:
        bits.append(f'<div style="font-size:0.78rem;color:{_C_WARN};margin-top:2px;">{_esc(positioning)}</div>')
        rendered = True
    if not rendered:
        return ""
    return _subcard("".join(bits))


def _summary_clause(thesis_dashboard, calendar: list | None, n_insights: int) -> str:
    """Portfolio-derived one-liner for the no-note hero — mirrors the frontend
    MorningBriefCard fallback. It deliberately does NOT lead with the market
    headline: 'The market' card already carries those facts, so repeating them
    in the hero would violate the one-home-per-facet dedup principle."""
    parts: list[str] = []
    if isinstance(thesis_dashboard, list):
        at_risk = sum(1 for t in thesis_dashboard
                      if isinstance(t, dict) and t.get("status") in ("threatened", "watch"))
        if at_risk:
            parts.append(f"{at_risk} {'thesis' if at_risk == 1 else 'theses'} to review")
    earnings = sum(1 for e in (calendar or []) if e.get("event_type") == "earnings")
    if earnings:
        parts.append(f"{earnings} {'name reports' if earnings == 1 else 'names report'} this week")
    if n_insights:
        parts.append(f"{n_insights} update{'' if n_insights == 1 else 's'}")
    return " · ".join(parts) if parts else "Nothing needs your attention today."


def render_digest_html(insights: list[dict], updates_url: str,
                       narrative: dict | None = None, *, brief: dict | None = None) -> str:
    """Render the digest body, mirroring the Today surface's 4-tier IA:

      1. Hero — pulse verdict + Dawo's headline + portfolio value (de-emphasized;
         no daily-P&L hero, per the trust-based-engagement guardrail).
      2. Facts — 'The market' + 'Your portfolio' cards (stacked for email
         robustness; structured facts only).
      3. Dawo's weekly perspective — the portfolio narrative (incl. 'What's moving markets').
      4. What changed — the top flagged insights.

    Every tier degrades gracefully: with `brief` facts absent only the note
    renders; with neither a note nor facts it falls back to the original compact
    insight list. `brief` is keyword-only with a None default (additive).
    """
    brief = brief or {}
    has_facts = bool(brief.get("ok") and not brief.get("empty") and not brief.get("skipped"))
    recap = (brief.get("portfolio_recap") or {}) if has_facts else {}
    snap = (brief.get("market_snapshot") or {}) if has_facts else {}
    thesis_dashboard = brief.get("thesis_dashboard") if has_facts else None
    calendar = (brief.get("calendar") or []) if has_facts else []
    pulse = brief.get("pulse") if has_facts else None

    # Insight rows (shared by the 'What changed' section + the bare fallback).
    rows: list[str] = []
    for ins in insights:
        symbol = (ins.get("symbol") or "").strip()
        sym_u = _esc(symbol.upper())
        sym_pill = (
            f'<a href="{with_email_src(f"{APP_BASE_URL}/#symbol/{sym_u}")}" '
            f'style="display:inline-block;padding:2px 8px;margin-right:8px;'
            f'background:{_C_ACCENT_BG};border:1px solid {_C_ACCENT_BORDER};'
            f'color:{_C_ACCENT_TEXT};border-radius:6px;font-size:0.78rem;font-weight:600;'
            f'letter-spacing:0.04em;text-decoration:none;">{_esc(symbol)}</a>'
            if symbol else ""
        )
        urgency = str(ins.get("urgency", "normal"))
        urgency_color = _C_BAD if urgency == "high" else _C_MUTED
        urgency_dot = (
            f'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;'
            f'background:{urgency_color};margin-right:8px;"></span>'
        )
        headline = (ins.get("headline") or "").strip()
        detail = _trim_to_word(ins.get("detail") or "", 250)
        # Per-insight action: a high-value surface should be transactional, not
        # just informational. Deep-link straight to the name's brief.
        action_link = ""
        if symbol:
            action_link = (
                f'<div style="margin-top:8px;">'
                f'<a href="{with_email_src(f"{APP_BASE_URL}/#symbol/{sym_u}")}" '
                f'style="font-size:0.8rem;font-weight:600;color:{_C_ACCENT_TEXT};'
                f'text-decoration:none;">Review {_esc(symbol.upper())} &rarr;</a></div>'
            )
        rows.append(
            f"""
            <tr><td style="padding:14px 16px;border-bottom:1px solid {_C_SUBBORDER};">
              <div style="margin-bottom:6px;">{urgency_dot}{sym_pill}
                <span style="font-weight:600;color:{_C_TEXT};">{_esc(headline)}</span>
              </div>
              <div style="font-size:0.86rem;color:{_C_MUTED};line-height:1.5;">{_esc(detail)}</div>
              {action_link}
            </td></tr>
            """
        )

    # ── Tier 1: hero (kicker + verdict + headline + value) ──
    if narrative and narrative.get("headline"):
        kicker = "Dawo &middot; Your brief"
        title = _esc(narrative["headline"])
    elif has_facts:
        # No note, but brief facts present → a portfolio-derived summary clause
        # leads (matching the frontend); never the market headline (the 'The
        # market' card already carries it).
        kicker = "Dawo &middot; Your brief"
        title = _esc(_summary_clause(thesis_dashboard, calendar, len(insights)))
    else:
        kicker = "Dawo &middot; Today"
        title = f"{len(insights)} update{'s' if len(insights) != 1 else ''} worth a look"

    verdict_chip = ""
    if pulse in _PULSE_LABEL:
        # Anchor the mood word to a concrete number: portfolio move vs the S&P
        # over the same window ('Steady · -0.4% vs S&P -0.7%'). Prefers
        # week-to-date (weekly cadence) and degrades to nothing if the recap
        # didn't carry deltas.
        anchor = ""
        port_d = recap.get("wtd_change_pct")
        spy_d = recap.get("spy_wtd_change_pct")
        if port_d is None:
            port_d, spy_d = recap.get("day_change_pct"), recap.get("spy_change_pct")
        if port_d is not None:
            spy_bit = (f' <span style="color:{_C_MUTED};">vs S&amp;P '
                       f'<span style="color:{_tone_hex(spy_d)};">{_pct(spy_d)}</span></span>'
                       if spy_d is not None else "")
            anchor = (
                f'<span style="font-size:0.78rem;color:{_C_MUTED};margin-left:8px;">'
                f'<span style="color:{_tone_hex(port_d)};font-weight:600;">{_pct(port_d)}</span>'
                f'{spy_bit}</span>'
            )
        verdict_chip = (
            f'<div style="margin-bottom:8px;">'
            f'<span style="display:inline-block;padding:3px 10px;border-radius:999px;'
            f'background:{_PULSE_TINT[pulse]};color:{_PULSE_HEX[pulse]};'
            f'font-size:0.66rem;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;">'
            f'{_PULSE_LABEL[pulse]}</span>{anchor}</div>'
        )
    value_line = ""
    if has_facts and recap.get("total_value"):
        value_line = (f'<div style="font-size:0.82rem;color:{_C_MUTED};margin-top:6px;">'
                      f'Portfolio &middot; {_money(recap["total_value"])}</div>')

    header = f"""
        <div style="padding:20px 16px 8px;">
          <div style="font-size:0.7rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:{_C_ACCENT_TEXT};">{kicker}</div>
          {verdict_chip}
          <h1 style="margin:6px 0 0;font-size:1.25rem;font-weight:700;color:{_C_TEXT};line-height:1.35;">
            {title}
          </h1>
          {value_line}
        </div>
    """

    # ── Tier 2: facts (market + portfolio) ──
    market_block = _render_market_block_html(snap)
    portfolio_block = _render_portfolio_block_html(
        recap, thesis_dashboard, calendar, snap.get("positioning")
    )
    facts = ""
    if market_block or portfolio_block:
        facts = f'<div style="padding:8px 16px 0;">{market_block}{portfolio_block}</div>'

    # ── Tier 3: Dawo's weekly perspective (the note prose) ──
    # Held symbols (from the recap movers + tracked theses) drive accent vs
    # 'watch' ticker styling so the reader can tell their names from context.
    held_set: set[str] = set()
    for m in (recap.get("top_movers") or []):
        if isinstance(m, dict) and m.get("symbol"):
            held_set.add(str(m["symbol"]).strip().upper())
    if isinstance(thesis_dashboard, list):
        for t in thesis_dashboard:
            if isinstance(t, dict) and t.get("symbol"):
                held_set.add(str(t["symbol"]).strip().upper())
    analysis = ""
    if narrative:
        analysis = (
            f'<div style="{_SECTION_LABEL}padding:14px 16px 0;">Dawo&#39;s weekly perspective</div>'
            f'{_render_narrative_html(narrative, held_set)}'
        )

    # ── Tier 4: What changed (or the bare fallback list) ──
    changed = ""
    if rows:
        if narrative or facts:
            changed = (
                f'<div style="{_SECTION_LABEL}padding:10px 16px 0;">What changed</div>'
                f'<table cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;margin-top:4px;">'
                f'{"".join(rows)}</table>'
            )
        else:
            changed = (
                f'<table cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;margin-top:8px;">'
                f'{"".join(rows)}</table>'
            )

    content = f"{facts}{analysis}{changed}"

    # Card-less, light, email-native: content flows on a full-bleed white body
    # (no dark page, no floating rounded card — that was what read as a "pasted
    # graphic"). A <table> centers a fluid max-width:600px column (Outlook-safe).
    body = f"""
    <meta name="color-scheme" content="light only">
    <meta name="supported-color-schemes" content="light only">
    <style>:root {{ color-scheme: light only; supported-color-schemes: light only; }}</style>
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#ffffff;">
      <tr><td align="center" style="padding:24px 12px;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px;margin:0 auto;">
          <tr><td style="font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:{_C_TEXT};">
            {header}
            {content}
            <div style="padding:18px 16px 4px;">
              <a href="{updates_url}" style="display:inline-block;background:{_C_ACCENT};color:#ffffff;text-decoration:none;padding:11px 20px;border-radius:8px;font-weight:600;font-size:0.9rem;">
                Open your dashboard →
              </a>
            </div>
            <div style="padding:14px 16px 4px;">
              <div style="font-size:0.74rem;color:{_C_MUTED};line-height:1.5;">
                Research output &middot; not personalized investment advice. Outputs depend on the data and assumptions visible to you.
              </div>
            </div>
          </td></tr>
        </table>
      </td></tr>
    </table>
    """
    return body


def _light_footer(email: str) -> str:
    """Light CAN-SPAM footer embedded in the digest body. Because it contains
    '/unsubscribe?u=', email_sender._send will NOT append its shared DARK footer
    (it appends only when that substring is absent). Reuses the same HMAC
    unsubscribe token the /unsubscribe route verifies + the physical address."""
    token = email_sender.make_unsubscribe_token(email)
    unsub_url = f"{APP_BASE_URL}/unsubscribe?u={token}"
    return (
        f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#ffffff;">'
        f'<tr><td align="center" style="padding:4px 12px 28px;">'
        f'<div style="max-width:600px;margin:0 auto;font-family:-apple-system,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif;">'
        f'<hr style="border:none;border-top:1px solid rgba(15,23,42,0.12);margin:8px 0 14px;" />'
        f'<p style="color:{_C_MUTED};font-size:0.74rem;line-height:1.5;margin:0;">'
        f'You received this because you signed up for Dawo. '
        f'<a href="{unsub_url}" style="color:{_C_MUTED};">Unsubscribe</a> '
        f'&middot; <a href="{APP_BASE_URL}/settings" style="color:{_C_MUTED};">Email preferences</a></p>'
        f'<p style="color:{_C_MUTED};font-size:0.7rem;margin:8px 0 0;">{email_sender.PHYSICAL_ADDRESS}</p>'
        f'</div></td></tr></table>'
    )


def send_user_digest(user_id: str, email: str, cadence: str = "weekly", depth: str = "concise") -> dict:
    """Send a digest email to a single user. Returns {ok, sent, count}.

    `cadence` ('weekly' | 'daily') sets the dedup window so daily + weekly sends
    don't collide. `depth` ('concise' | 'detailed') trims the Analyst's Note:
    concise = headline + the one-line market take; detailed = the full note.
    """
    if not DIGEST_EMAIL_ENABLED:
        return {"ok": True, "sent": False, "reason": "feature_disabled"}
    if not email:
        return {"ok": True, "sent": False, "reason": "no_email"}
    if is_email_opted_out(email):
        return {"ok": True, "sent": False, "reason": "opted_out"}
    insights = pick_top_insights_for_digest(user_id)

    # The full morning brief — supplies the structured facts the email's hero +
    # 'The market' + 'Your portfolio' blocks render (the same object the Today
    # surface uses). It also carries the Analyst's Note when one is authored.
    # Best-effort: an empty/failed brief degrades to the note-led layout.
    brief = None
    narrative = None
    try:
        from .morning_brief import generate_morning_brief
        b = generate_morning_brief(user_id)
        if b and b.get("ok") and not b.get("empty") and not b.get("skipped"):
            brief = b
            narrative = b.get("narrative")
    except Exception as e:
        log.warning("digest_email: morning brief fetch failed (non-blocking): %s", e)

    # The weekly portfolio perspective — when the brief didn't already carry
    # the current period, read the persisted row or author one. Same object the
    # Today surface shows; two renderers.
    if narrative is None:
        try:
            from .brief_synthesis import (BRIEF_SYNTHESIS_ENABLED,
                                           generate_analyst_note, get_persisted_note)
            if BRIEF_SYNTHESIS_ENABLED:
                narrative = get_persisted_note(user_id)
                # Author synchronously ONLY when there was no brief. When a brief
                # was returned, generate_morning_brief's _attach_narrative already
                # spawned the async author on a miss, so a second synchronous
                # author would double the Sonnet call for one user — let that
                # async author warm the next run instead.
                if not narrative and brief is None:
                    res = generate_analyst_note(user_id)
                    narrative = res.get("narrative") if res.get("ok") else None
        except Exception as e:
            log.warning("digest_email: narrative fetch failed (non-blocking): %s", e)
            narrative = None

    # Weekly email cadence → replace the standing perspective with a TRUE week-in-review
    # (week-windowed context, same voice/schema/renderer). Falls back to the
    # standing perspective fetched above when the weekly author returns empty, so the
    # Monday email reads as a week recap, not Monday-morning's snapshot.
    if cadence == "weekly":
        try:
            from .brief_synthesis import WEEKLY_REVIEW_ENABLED, generate_weekly_review
            if WEEKLY_REVIEW_ENABLED:
                wk = generate_weekly_review(user_id)
                if wk.get("ok") and wk.get("narrative"):
                    narrative = wk["narrative"]
        except Exception as e:
            log.warning("digest_email: weekly review fetch failed (non-blocking): %s", e)

    # Mirror the morning-brief route's Pro gate: the email bypasses the route, so
    # for Starter users (when plan gating is on) collapse the thesis dashboard to
    # the same gated count shape the frontend shows. Copy the brief — never mutate
    # generate_morning_brief's cached object.
    if brief and settings.PLAN_GATING_ENABLED and isinstance(brief.get("thesis_dashboard"), list):
        try:
            from .billing import is_plan_at_least
            if not is_plan_at_least(user_id, "pro"):
                td = brief["thesis_dashboard"]
                counts: dict[str, int] = {}
                for item in td:
                    if isinstance(item, dict):
                        st = item.get("status", "on_track")
                        counts[st] = counts.get(st, 0) + 1
                brief = {**brief, "thesis_dashboard": {
                    "gated": True, "count": len(td),
                    "pulse": brief.get("pulse", "steady"), "status_counts": counts,
                }}
        except Exception as e:
            log.warning("digest_email: thesis gate failed (non-blocking): %s", e)

    if not insights and not narrative:
        # Suppression rule: nothing material AND no note → no email. (Brief facts
        # alone — standing portfolio state — are not a reason to email weekly.)
        return {"ok": True, "sent": False, "reason": "no_fresh_insights"}

    # Depth: 'concise' trims the note to its headline + one-line market take (a
    # short, scannable email); 'detailed' keeps the full multi-section note.
    if narrative and depth != "detailed":
        narrative = {k: narrative[k] for k in ("headline", "market_take", "generated_at") if k in narrative}

    updates_url = with_email_src(f"{APP_BASE_URL}/#updates")
    if narrative and narrative.get("headline"):
        subject = f"Dawo · {narrative['headline']}"
    else:
        subject = f"Dawo · {len(insights)} update{'s' if len(insights) != 1 else ''} worth looking at"
    body = render_digest_html(insights, updates_url, narrative=narrative, brief=brief)
    body += _light_footer(email)  # embeds /unsubscribe?u= → _send skips its dark shared footer
    if cadence == "daily":
        dedup = f"digest:daily:{datetime.now(timezone.utc).strftime('%Y-%m-%d')}"
    else:
        dedup = f"digest:{datetime.now(timezone.utc).strftime('%G-W%V')}"
    sent_ok = _send(email, subject, body, email_type="digest", dedup_key=dedup)
    return {"ok": True, "sent": sent_ok, "count": len(insights), "had_narrative": bool(narrative)}


def sync_user_emails(per_page: int = 1000, max_pages: int = 50) -> dict:
    """Backfill app_users.email from Supabase auth (the source of truth).

    app_users rows are created from portfolio_positions with a NULL email
    ("filled on next login via JWT") and most never get one — so the digest's
    `au.email IS NOT NULL` filter excludes ~95% of real users. Pull emails from
    the Supabase Admin API and populate app_users.email where missing.

    app_users.id == the Supabase auth user id. Best-effort; never raises.
    """
    url = (settings.SUPABASE_URL or "").rstrip("/")
    key = settings.SUPABASE_SERVICE_ROLE_KEY
    if not url or not key:
        return {"ok": False, "reason": "supabase_admin_not_configured"}
    import requests
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    seen, updated = 0, 0
    try:
        eng = get_engine()
        for page in range(1, max_pages + 1):
            resp = requests.get(
                f"{url}/auth/v1/admin/users", headers=headers,
                params={"page": page, "per_page": per_page}, timeout=20,
            )
            if resp.status_code != 200:
                log.warning("sync_user_emails: admin/users HTTP %s: %s", resp.status_code, resp.text[:200])
                break
            data = resp.json()
            users = data.get("users", []) if isinstance(data, dict) else (data or [])
            if not users:
                break
            with eng.connect() as conn:
                for u in users:
                    uid = u.get("id")
                    em = (u.get("email") or "").strip()
                    seen += 1
                    if not uid or not em:
                        continue
                    res = conn.execute(text(
                        "UPDATE app_users SET email = :em "
                        "WHERE CAST(id AS TEXT) = :uid AND (email IS NULL OR email = '')"
                    ), {"em": em, "uid": str(uid)})
                    updated += (res.rowcount or 0)
                conn.commit()
            if len(users) < per_page:
                break
        log.info("sync_user_emails: seen=%d updated=%d", seen, updated)
        return {"ok": True, "seen": seen, "updated": updated}
    except Exception as e:
        log.warning("sync_user_emails failed (non-blocking): %s", e)
        return {"ok": False, "error": str(e)}


def _record_batch_run(status: str, *, cadence: str = "weekly", eligible: int = 0, sent: int = 0,
                      skipped: int = 0, failed: int = 0, error: str | None = None) -> None:
    """Persist a per-run sentinel to email_log so the digest batch's outcome is
    queryable (an empty email_log otherwise can't tell 'quiet' from 'crashed' —
    which is exactly how the uuid=text join bug sat undetected). Best-effort;
    never raises into the batch. The key includes cadence so the daily + weekly
    batches (which can run the same Monday) don't overwrite each other's row."""
    try:
        eng = get_engine()
        now = datetime.now(timezone.utc).isoformat()
        if cadence == "daily":
            dk = f"run:daily:{datetime.now(timezone.utc).strftime('%Y-%m-%d')}"
        else:
            dk = f"run:{datetime.now(timezone.utc).strftime('%G-W%V')}"
        with eng.connect() as conn:
            try:
                conn.execute(text(
                    "INSERT INTO email_log (email_lower, dedup_key, email_type, status, created_at) "
                    "VALUES ('__digest_batch__', :dk, 'digest_batch', :st, :now)"
                ), {"dk": dk, "st": status, "now": now})
            except Exception:
                conn.rollback()
                conn.execute(text(
                    "UPDATE email_log SET status = :st, created_at = :now "
                    "WHERE email_lower = '__digest_batch__' AND dedup_key = :dk"
                ), {"dk": dk, "st": status, "now": now})
            conn.commit()
        log.info("digest_email: batch recorded — status=%s eligible=%d sent=%d skipped=%d failed=%d%s",
                 status, eligible, sent, skipped, failed, f" error={error}" if error else "")
    except Exception as e:
        log.warning("digest_email: _record_batch_run failed (non-blocking): %s", e)


def run_daily_digest_batch(cadence: str = "weekly") -> dict:
    """Iterate active users on the given email cadence ('weekly' | 'daily') and
    send the digest. Returns summary. Users pick cadence in Settings → Notifications
    (`app_users.notify_cadence`); 'off' is excluded; legacy NULL = 'weekly'."""
    if not DIGEST_EMAIL_ENABLED:
        log.info("digest_email: DIGEST_EMAIL_ENABLED=0 — skipping batch")
        return {"ok": True, "sent": 0, "skipped": True}
    # Refresh emails from Supabase auth first so newly-onboarded users (whose
    # app_users.email is NULL until a login happens to write it) are reachable.
    try:
        sync_user_emails()
    except Exception as e:
        log.warning("digest_email: pre-batch email sync failed (non-blocking): %s", e)
    eng = get_engine()
    sent = 0
    skipped = 0
    failed = 0
    try:
        with eng.connect() as conn:
            # Active users (hold ≥1 position) with an email, who haven't opted
            # out of the digest. digest_opt_in defaults TRUE; the global
            # email_optout still hard-gates every send in _send().
            # NOTE (2026-06-14): app_users.id is uuid, portfolio_positions.user_id
            # is text — CAST so the join doesn't raise `operator uuid = text`
            # (that error silently zeroed every batch). Demo users have no email
            # so the email filter already excludes them.
            # Gate on notify_cadence (the user-facing control; supersedes the
            # never-exposed digest_opt_in, which the 0185 migration backfilled to
            # cadence='off'). Legacy NULL → 'weekly'. Also reads notify_depth so
            # the per-user concise/detailed choice flows into send_user_digest.
            # 2026-07-30 — the email filter is no longer the only thing keeping
            # demo sessions out: `is_demo` is now written, so say it explicitly
            # rather than relying on demo users happening to have no address.
            from ..core.demo_users import not_demo_clause
            rows = conn.execute(text(f"""
                SELECT DISTINCT pp.user_id, au.email,
                       COALESCE(au.notify_depth, 'concise') AS depth
                FROM portfolio_positions pp
                JOIN app_users au ON CAST(au.id AS TEXT) = pp.user_id
                WHERE pp.qty > 0
                  AND au.email IS NOT NULL
                  AND {not_demo_clause("au")}
                  AND COALESCE(au.notify_cadence, 'weekly') = :cadence
                LIMIT 500
            """), {"cadence": cadence}).fetchall()
    except Exception as exc:
        log.exception("digest_email: batch query failed: %s", exc)
        _record_batch_run("failed", cadence=cadence, error=str(exc)[:300])
        return {"ok": False, "error": str(exc)}

    for r in rows:
        uid = str(r[0])
        email = str(r[1] or "")
        depth = str(r[2] or "concise")
        try:
            result = send_user_digest(uid, email, cadence=cadence, depth=depth)
            if result.get("sent"):
                sent += 1
            else:
                skipped += 1
            # Respect Resend rate limits with a small pacing pause
            if DIGEST_SEND_PACING_MS > 0:
                time.sleep(DIGEST_SEND_PACING_MS / 1000.0)
        except Exception as exc:
            log.warning("digest_email: send failed for %s: %s", uid, exc)
            failed += 1
    log.info("digest_email: %s batch done — eligible=%d sent=%d skipped=%d failed=%d", cadence, len(rows), sent, skipped, failed)
    _record_batch_run("ok", cadence=cadence, eligible=len(rows), sent=sent, skipped=skipped, failed=failed)
    return {"ok": True, "eligible": len(rows), "sent": sent, "skipped": skipped, "failed": failed}
