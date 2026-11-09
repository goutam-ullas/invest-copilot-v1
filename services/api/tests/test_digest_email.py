"""Tests for the weekly digest email fixes (2026-06-14):
F1 batch join cast, F2 Supabase email backfill, F3 per-symbol dedup, F4
failure-sentinel logging.
"""
from __future__ import annotations

from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import create_engine, text

import app.engines.digest_email as de
import app.engines.email_sender as es
from app.migrations.versions.v20261109_0296_retire_digest_email import upgrade as retire_digest_email


def test_automated_digest_channel_is_retired():
    assert de.DIGEST_EMAIL_ENABLED is False
    assert de.run_daily_digest_batch() == {
        "ok": True,
        "sent": 0,
        "skipped": True,
        "reason": "channel_retired",
    }


def test_retirement_migration_turns_existing_cadences_off(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'prefs.db'}")
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE app_users (id TEXT PRIMARY KEY, notify_cadence TEXT DEFAULT 'weekly')"
        ))
        conn.execute(text(
            "INSERT INTO app_users (id, notify_cadence) VALUES "
            "('daily-user', 'daily'), ('weekly-user', 'weekly'), ('legacy-user', NULL)"
        ))
        retire_digest_email(conn)
    with eng.connect() as conn:
        cadences = conn.execute(text(
            "SELECT notify_cadence FROM app_users ORDER BY id"
        )).scalars().all()
    assert cadences == ["off", "off", "off"]


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'd.db'}")
    with eng.connect() as c:
        c.execute(text("CREATE TABLE app_users (id TEXT PRIMARY KEY, email TEXT, digest_opt_in INTEGER DEFAULT 1, is_demo INTEGER DEFAULT 0, email_optout INTEGER DEFAULT 0, notify_cadence TEXT DEFAULT 'weekly', notify_depth TEXT DEFAULT 'concise')"))
        c.execute(text("CREATE TABLE portfolio_positions (account_id TEXT, symbol TEXT, user_id TEXT, qty REAL, PRIMARY KEY(account_id, symbol))"))
        c.execute(text("CREATE TABLE user_advisor_insights (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, type TEXT, symbol TEXT, headline TEXT, detail TEXT, urgency TEXT, insight_date TEXT, dismissed INTEGER DEFAULT 0, viewed_at TEXT, data_json TEXT)"))
        c.execute(text("CREATE TABLE email_log (id INTEGER PRIMARY KEY AUTOINCREMENT, email_lower TEXT, dedup_key TEXT, email_type TEXT, status TEXT DEFAULT 'sent', created_at TEXT, UNIQUE(email_lower, dedup_key))"))
        c.commit()
    monkeypatch.setattr(de, "get_engine", lambda: eng)
    monkeypatch.setattr(es, "get_engine", lambda: eng)
    monkeypatch.setattr(de, "DIGEST_EMAIL_ENABLED", True)
    return eng


def _insight(c, uid, typ, sym, urg="high", date=None):
    insight_date = date or datetime.now(timezone.utc).date().isoformat()
    c.execute(text("INSERT INTO user_advisor_insights (user_id, type, symbol, headline, detail, urgency, insight_date, dismissed) VALUES (:u,:t,:s,:h,:d,:ur,:dt,0)"),
              {"u": uid, "t": typ, "s": sym, "h": f"{sym} {typ}", "d": "detail", "ur": urg, "dt": insight_date})


def test_dedup_by_symbol(db):
    uid = "u1"
    with db.connect() as c:
        for _ in range(3):
            _insight(c, uid, "forensic_flag", "NVDA")
        c.commit()
    picks = de.pick_top_insights_for_digest(uid, limit=3)
    syms = [p["symbol"] for p in picks]
    assert syms == ["NVDA"], f"expected 1 NVDA row after dedup, got {syms}"


def test_dedup_keeps_distinct_symbols(db):
    uid = "u1"
    with db.connect() as c:
        _insight(c, uid, "forensic_flag", "NVDA")
        _insight(c, uid, "forensic_flag", "NVDA")
        _insight(c, uid, "rating_change", "AAPL")
        _insight(c, uid, "big_price_move", "TSLA")
        c.commit()
    picks = de.pick_top_insights_for_digest(uid, limit=3)
    assert sorted(p["symbol"] for p in picks) == ["AAPL", "NVDA", "TSLA"]


def test_batch_join_runs_and_sends(db, monkeypatch):
    uid = str(uuid.uuid4())
    sent_to = []
    monkeypatch.setattr(de, "_send", lambda to, subj, body, **kw: sent_to.append(to) or True)
    monkeypatch.setattr(de, "sync_user_emails", lambda *a, **k: {"ok": True, "updated": 0})
    monkeypatch.setattr(de, "DIGEST_SEND_PACING_MS", 0)
    with db.connect() as c:
        c.execute(text("INSERT INTO app_users (id, email, digest_opt_in) VALUES (:i,:e,1)"), {"i": uid, "e": "contact@example.com"})
        c.execute(text("INSERT INTO portfolio_positions (account_id, symbol, user_id, qty) VALUES ('a','NVDA',:u,10)"), {"u": uid})
        _insight(c, uid, "forensic_flag", "NVDA")
        c.commit()
    res = de.run_daily_digest_batch()
    assert res["ok"] is True, res
    assert res["eligible"] == 1
    assert sent_to == ["contact@example.com"]


def test_cadence_routes_only_matching_users(db, monkeypatch):
    """run_daily_digest_batch(cadence=…) emails only users on that cadence; 'off'
    is never emailed (the notify_cadence gate). Legacy NULL counts as weekly."""
    sent = []
    monkeypatch.setattr(de, "_send", lambda to, subj, body, **kw: sent.append(to) or True)
    monkeypatch.setattr(de, "sync_user_emails", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(de, "DIGEST_SEND_PACING_MS", 0)
    rows = {"weekly": "contact@example.com", "daily": "contact@example.com", "off": "contact@example.com"}
    with db.connect() as c:
        for cad, email in rows.items():
            uid = f"u-{cad}"
            c.execute(text("INSERT INTO app_users (id, email, notify_cadence) VALUES (:i,:e,:c)"),
                      {"i": uid, "e": email, "c": cad})
            c.execute(text("INSERT INTO portfolio_positions (account_id, symbol, user_id, qty) VALUES (:a,'NVDA',:u,10)"),
                      {"a": f"a-{cad}", "u": uid})
            _insight(c, uid, "forensic_flag", "NVDA")
        # legacy user with NULL cadence → treated as weekly
        c.execute(text("INSERT INTO app_users (id, email, notify_cadence) VALUES ('u-legacy','contact@example.com',NULL)"))
        c.execute(text("INSERT INTO portfolio_positions (account_id, symbol, user_id, qty) VALUES ('a-l','NVDA','u-legacy',10)"))
        _insight(c, "u-legacy", "forensic_flag", "NVDA")
        c.commit()

    de.run_daily_digest_batch(cadence="weekly")
    assert sorted(sent) == ["contact@example.com", "contact@example.com"], sent  # weekly + legacy-NULL; not daily/off
    sent.clear()
    de.run_daily_digest_batch(cadence="daily")
    assert sent == ["contact@example.com"], sent  # only daily; 'off' is never emailed


def test_sync_user_emails_backfills(db, monkeypatch):
    uid = str(uuid.uuid4())
    with db.connect() as c:
        c.execute(text("INSERT INTO app_users (id, email) VALUES (:i, NULL)"), {"i": uid})
        c.commit()

    class FakeResp:
        status_code = 200
        def json(self):
            return {"users": [{"id": uid, "email": "contact@example.com"}]}

    class FakeSettings:
        SUPABASE_URL = "https://x.supabase.co"
        SUPABASE_SERVICE_ROLE_KEY = "svc"
    monkeypatch.setattr(de, "settings", FakeSettings())
    monkeypatch.setattr("requests.get", lambda *a, **k: FakeResp())
    res = de.sync_user_emails()
    assert res["ok"] is True
    assert res["updated"] == 1
    with db.connect() as c:
        em = c.execute(text("SELECT email FROM app_users WHERE id=:i"), {"i": uid}).scalar()
    assert em == "contact@example.com"


def test_record_batch_run_writes_sentinel(db):
    de._record_batch_run("failed", error="boom")
    with db.connect() as c:
        row = c.execute(text("SELECT email_type, status FROM email_log WHERE email_lower='__digest_batch__'")).fetchone()
    assert row is not None
    assert row[0] == "digest_batch"
    assert row[1] == "failed"


# --- Phase 2: the email renders the Analyst's Note -------------------------

_NOTE = {
    "headline": "Margin pressure is the week's thread",
    "market_take": "Late-cycle signals are firming while you sit growth-heavy.",
    "portfolio_read": "Compression touches NVDA and AMD; utilities are the offset.",
    "stock_notes": [{"symbol": "NVDA", "body": "The beat validates the datacenter thesis."}],
    "idea_pitch": {"symbol": "META", "body": "Estimates just turned and it fills a gap."},
    "watch_items": [{"symbol": "NVDA", "body": "Earnings in 12 days is the test."}],
}


def test_render_digest_html_with_narrative():
    html = de.render_digest_html([], "http://x/#updates", narrative=_NOTE)
    assert "Dawo&#39;s weekly perspective" in html
    assert "Late-cycle signals are firming" in html   # market take prose
    assert "What stands out" in html                  # section label
    assert "datacenter thesis" in html                # stock note body
    assert "What we&#39;re watching" in html          # watch section
    assert "Your brief" in html                        # narrative kicker


def test_render_digest_html_appendix_when_rows_present(db):
    # An insight row alongside a narrative → rendered as the "What changed" tier.
    insight = {"symbol": "TSLA", "type": "rating_change", "headline": "TSLA cut to Hold",
               "detail": "x", "urgency": "high"}
    html = de.render_digest_html([insight], "http://x/#updates", narrative=_NOTE)
    assert "What changed" in html
    assert "TSLA cut to Hold" in html


# --- IA redesign (2026-06-15): hero verdict + facts blocks --------------------

_BRIEF_FACTS = {
    "ok": True,
    "pulse": "attention",
    "narrative": dict(_NOTE),
    "portfolio_recap": {
        "total_value": 125000,
        "top_movers": [{"symbol": "NVDA", "change_pct": 4.2},
                       {"symbol": "AMD", "change_pct": -3.1}],
    },
    "thesis_dashboard": [{"symbol": "NVDA", "status": "threatened"},
                         {"symbol": "KO", "status": "on_track"}],
    "calendar": [{"symbol": "MSFT", "event_type": "earnings", "date": "2026-06-18"}],
    "market_snapshot": {
        "available": True,
        "index": {"SPY": {"change_pct": 0.4}, "QQQ": {"change_pct": -0.2}},
        "rotation": {"leading": ["Energy", "Financials"], "lagging": ["Technology"]},
        "notable_moves": [{"symbol": "XOM", "change_pct": 3.0}],
        "regime": {"regime": "late_cycle"},
        "breadth": {"pct_positive_mom_12m": 62},
        "vix": {"band": "calm"},
        "positioning": "You don't hold Energy — today's market leader.",
    },
}


def test_render_digest_html_with_brief_facts():
    html = de.render_digest_html([], "http://x/#updates",
                                 narrative=_NOTE, brief=_BRIEF_FACTS)
    assert "The market" in html                       # market facts card
    assert "Your portfolio" in html                   # portfolio facts card
    assert "Nasdaq" in html                            # index snapshot
    assert "Needs a look" in html                      # pulse=attention verdict chip
    assert "at risk" in html                           # NVDA threatened
    assert "$125,000" in html                          # de-emphasized value line
    assert "today&#39;s market leader" in html or "market leader" in html  # positioning
    assert "Energy" in html                            # rotation leader


def test_render_digest_html_facts_without_narrative_use_summary_clause():
    # No note, but brief facts present → a PORTFOLIO-derived summary clause leads
    # the hero (mirrors the frontend), NOT the market headline (which would
    # duplicate the 'The market' card's facts).
    brief = {k: v for k, v in _BRIEF_FACTS.items() if k != "narrative"}
    brief["market_snapshot"] = dict(_BRIEF_FACTS["market_snapshot"])
    brief["market_snapshot"]["headline"] = "Late cycle · broad uptrend · VIX calm"
    html = de.render_digest_html([], "http://x/#updates", narrative=None, brief=brief)
    assert "to review" in html                          # at-risk thesis count leads (NVDA threatened)
    assert "Late cycle · broad uptrend · VIX calm" not in html  # market headline NOT duplicated in hero
    assert "The market" in html                         # facts card still renders the rotation/risk
    assert "What stands out" not in html                # no note prose


def test_send_user_digest_gates_thesis_for_starter(db, monkeypatch):
    import app.engines.brief_synthesis as bs
    import app.engines.morning_brief as mb
    import app.engines.billing as billing
    sent = {}
    monkeypatch.setattr(de, "_send", lambda to, subj, body, **kw: sent.update(body=body) or True)
    monkeypatch.setattr(de, "is_email_opted_out", lambda e: False)
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(mb, "generate_morning_brief", lambda uid: dict(_BRIEF_FACTS))

    class _S:
        PLAN_GATING_ENABLED = True
    monkeypatch.setattr(de, "settings", _S())
    monkeypatch.setattr(billing, "is_plan_at_least", lambda uid, tier: False)  # Starter

    res = de.send_user_digest("u-starter", "contact@example.com")
    assert res["sent"] is True
    assert "tracked" in sent["body"]      # gated → '<n> tracked'
    assert "at risk" not in sent["body"]  # named at-risk symbols NOT leaked to Starter


def test_render_digest_html_without_narrative_falls_back():
    insight = {"symbol": "TSLA", "type": "rating_change", "headline": "TSLA cut to Hold",
               "detail": "x", "urgency": "high"}
    html = de.render_digest_html([insight], "http://x/#updates")  # no narrative
    assert "update" in html.lower()              # "1 update worth a look" title
    assert "TSLA cut to Hold" in html
    assert "What stands out" not in html         # no prose sections


def test_send_user_digest_uses_narrative_headline(db, monkeypatch):
    import app.engines.brief_synthesis as bs
    import app.engines.morning_brief as mb
    sent = {}
    monkeypatch.setattr(de, "_send", lambda to, subj, body, **kw: sent.update(to=to, subj=subj, body=body) or True)
    monkeypatch.setattr(de, "is_email_opted_out", lambda e: False)
    # Brief carries no usable facts (empty) → the note fallback path drives.
    monkeypatch.setattr(mb, "generate_morning_brief", lambda uid: {"ok": True, "empty": True})
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "get_persisted_note", lambda uid: dict(_NOTE))

    # No fresh insights, but a note exists → it still sends, led by the note.
    res = de.send_user_digest("u-note", "contact@example.com")
    assert res["sent"] is True
    assert res["had_narrative"] is True
    assert sent["subj"] == "Dawo · Margin pressure is the week's thread"
    assert "Late-cycle signals are firming" in sent["body"]


def test_send_user_digest_renders_brief_facts(db, monkeypatch):
    import app.engines.brief_synthesis as bs
    import app.engines.morning_brief as mb
    sent = {}
    monkeypatch.setattr(de, "_send", lambda to, subj, body, **kw: sent.update(body=body) or True)
    monkeypatch.setattr(de, "is_email_opted_out", lambda e: False)
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    # Full brief (facts + note) → the email renders the hero + facts tiers.
    monkeypatch.setattr(mb, "generate_morning_brief", lambda uid: dict(_BRIEF_FACTS))

    res = de.send_user_digest("u-facts", "contact@example.com")
    assert res["sent"] is True
    assert res["had_narrative"] is True
    assert "The market" in sent["body"]
    assert "Your portfolio" in sent["body"]
    assert "Needs a look" in sent["body"]   # pulse verdict from the brief


# --- Light theme + email-native structure (2026-06-15) -----------------------

def test_render_digest_html_is_light_not_dark():
    html = de.render_digest_html([], "http://x/#updates", narrative=_NOTE, brief=_BRIEF_FACTS)
    # No dark page / floating-card / dark-text hexes leaked into the light email.
    for dark in ("#0a0b0d", "#12141a", "#1a1d26", "#e8eaed", "#b8c0c8", "#8899a6", "#1A8FD4"):
        assert dark not in html, f"dark hex {dark} leaked into the light email"
    assert "rgba(255,255,255" not in html          # no white-on-dark borders
    assert "#0b1220" in html                        # light ink text present
    assert "#15803d" in html or "#b91c1c" in html   # light AA tones present
    assert "color-scheme" in html                   # light-only hint present


def test_light_footer_is_light_with_unsubscribe():
    f = de._light_footer("contact@example.com")
    assert "/unsubscribe?u=" in f                   # so _send skips its dark shared footer
    assert "Unsubscribe" in f
    assert "#2a2a2a" not in f                        # not the shared dark footer divider


def test_send_user_digest_embeds_light_footer(db, monkeypatch):
    import app.engines.brief_synthesis as bs
    import app.engines.morning_brief as mb
    sent = {}
    monkeypatch.setattr(de, "_send", lambda to, subj, body, **kw: sent.update(body=body) or True)
    monkeypatch.setattr(de, "is_email_opted_out", lambda e: False)
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(mb, "generate_morning_brief", lambda uid: dict(_BRIEF_FACTS))
    res = de.send_user_digest("u-foot", "contact@example.com")
    assert res["sent"] is True
    # Body carries /unsubscribe?u= → the real _send would NOT append the dark footer.
    assert "/unsubscribe?u=" in sent["body"]
    assert "#0a0b0d" not in sent["body"] and "#12141a" not in sent["body"]


# --- Email quality pass (2026-06-30): anchor, watch pills, reads, CTAs --------

def test_status_anchor_and_regime_reads_and_action_cta():
    brief = dict(_BRIEF_FACTS)
    brief["pulse"] = "steady"
    brief["portfolio_recap"] = {
        "total_value": 364558, "day_change_pct": -0.4, "spy_change_pct": -0.7,
        "top_movers": [{"symbol": "NVDA", "change_pct": 4.2}],
    }
    brief["market_snapshot"] = dict(_BRIEF_FACTS["market_snapshot"])
    brief["market_snapshot"]["vix"] = {"band": "elevated"}
    insight = {"symbol": "NVDA", "type": "news_sentiment", "headline": "News worth a look",
               "detail": "Competitive pricing pressure on margins.", "urgency": "high"}
    html = de.render_digest_html([insight], "http://x/#updates", narrative=_NOTE, brief=brief)
    assert "vs S&amp;P" in html and "-0.4%" in html          # B1 status anchor
    assert "(healthy)" in html and "(caution)" in html       # C1 regime reads
    assert "Review NVDA" in html                             # C4 per-insight CTA
    assert "Open your dashboard" in html                     # C5 footer rename
    assert "news trend (" not in html                        # old label gone


def test_watch_pill_marks_not_held_idea():
    note = dict(_NOTE)
    note["idea_pitch"] = {"symbol": "EOG", "body": "energy idea you don't own."}
    note["stock_notes"] = [{"symbol": "NVDA", "body": "your holding."}]
    brief = dict(_BRIEF_FACTS)
    brief["portfolio_recap"] = {"total_value": 1, "top_movers": [{"symbol": "NVDA", "change_pct": 1}]}
    brief["thesis_dashboard"] = [{"symbol": "NVDA", "status": "on_track"}]
    html = de.render_digest_html([], "http://x/#updates", narrative=note, brief=brief)
    assert ">watch</span>" in html                           # B2: EOG (not held) tagged


def test_fmt_event_date_relative_and_year():
    from datetime import datetime, timezone, timedelta
    today = datetime.now(timezone.utc).date()
    assert de._fmt_event_date((today + timedelta(days=6)).isoformat()) == "in 6 days"
    assert de._fmt_event_date((today + timedelta(days=1)).isoformat()) == "tomorrow"
    far = de._fmt_event_date((today + timedelta(days=60)).isoformat())
    assert str(today.year + (1 if today.month > 10 else 0)) in far or "," in far  # year present


def test_at_risk_legend_present():
    td = [{"symbol": "ADBE", "status": "threatened"}, {"symbol": "KO", "status": "on_track"}]
    line = de._thesis_summary_line(td)
    assert "at risk" in line and "catalyst slipped" in line
