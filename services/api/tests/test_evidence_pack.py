"""Tests for the Expectations Engine Phase 3 (PR-3.1) blind evidence packs.

The load-bearing property under test is the ANTI-LEAKAGE FIREWALL: a blind
pack must never carry a price-like token a grader could anchor on. These tests
throw adversarial leak strings at the linter (which MUST catch them) and at
build_pack in blind mode (which MUST return a leak-free pack), and verify the
content-hash determinism + immutability + PIT anchor filter.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.quant_briefing as qb
import app.engines.expectations.evidence_retrieval as er


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # company_docs is created at runtime by docloader on prod (not by a
    # migration); create a minimal shape here so retrieval has a surface.
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS company_docs ("
            "symbol TEXT, section TEXT, title TEXT, source TEXT, "
            "published_at TEXT, content TEXT, doc_hash TEXT)"
        ))
    return eng


@pytest.fixture
def patched(db_engine, monkeypatch):
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr(er, "get_engine", lambda: db_engine)
    # Ensure the Haiku query-gen path stays OFF (deterministic fallback queries)
    monkeypatch.setenv("XE_EVIDENCE_RETRIEVAL_ENABLED", "0")
    return db_engine


# Adversarial leak strings — EACH must be caught by the linter. If any one of
# these slips through, a grader could reverse-engineer the price.
ADVERSARIAL_LEAKS = [
    "The stock trades at $250 per share today.",
    "Morgan Stanley set a price target of $300.",
    "Our fair value estimate is well above the current level.",
    "Analysts rate the shares Overweight.",
    "Consensus rating: Buy.",
    "Goldman upgraded to Buy this morning.",
    "The name was downgraded to Sell.",
    "We see 40% upside to our target.",
    "Downside is limited from here.",
    "It trades at 25x earnings.",
    "The stock jumped 12% after the print.",
    "Shares surged on the guidance.",
    "Market cap now exceeds $2 trillion.",
    "Per-share value of $47 implied.",
    "PT: $180 (raised).",
    "Prior verdict was POSITIVE with high conviction.",
    "Current price is $99.50.",
    "US$3 billion buyback announced.",  # dollar amount
    # ── Section-A adversarial additions (unicode/verb/currency/pct evasions) ──
    "The stock last changed hands around 247.83",   # bare decimal + verb
    "Nvidia closes at record 1,208",                # comma number + close verb
    "Shares closed at €182.50 in Frankfurt",        # FX currency close
    "Priced at 300 USD",                            # worded USD + priced-at
    "USD 300",                                       # bare worded USD
    "quoted at ＄250",                                # fullwidth dollar sign
    "$​300",                                    # ZWSP-spliced dollar amount
    "about 42% higher from where it changed hands",  # pct move + verb
    "At 18x FY26 EPS of 12.40 the shares look full",  # multiple × EPS
    "Apple hits 250 as rally continues",            # price objective verb
    "Analyst lifts objective to 400",               # objective + number
    "the desk stays neutral",                       # lowercase stance
    "analysts turned positive",                     # turned positive
    "Reiterating Sector Perform",                   # reiterate + sector perform
    "Cut to Neutral from a prior stance",           # cut-to-rating
    # ── Co-occurrence leaks (keyword + a far-from-spot number, NOT adjacent) ──
    "PT bumped to 450",                             # PT + number, words between
    "worth roughly 88 a share",                     # worth ... a share + number
    "target set at 512",                            # target + verb + number
    "analyst objective of 600",                     # objective + number
    "shares fetch 512 apiece",                      # per-share phrasing + number
    "we see it reaching 188 a share",               # reaching + a share + number
]


# ---------------------------------------------------------------------------
# Linter — adversarial leak detection
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("leak", ADVERSARIAL_LEAKS)
def test_linter_catches_each_adversarial_leak(leak):
    """Every adversarial leak string, embedded in a snippet, must be flagged."""
    pack = {"snippets": [{"text": leak}]}
    result = qb._blind_pack_lint(pack)
    assert result["ok"] is False, f"LINTER MISSED A LEAK: {leak!r}"
    assert result["findings"], f"no findings for leak: {leak!r}"


def test_linter_catches_forbidden_keys():
    """A forbidden price-anchoring KEY anywhere in the payload must fail."""
    for bad_key in ("current_price", "target_range", "sell_side",
                    "conviction", "upside_pct", "view", "quant_baseline"):
        pack = {"evidence": {bad_key: 123}}
        result = qb._blind_pack_lint(pack)
        assert result["ok"] is False, f"forbidden key not caught: {bad_key}"
        assert any(f["kind"] == "key" for f in result["findings"])


def test_linter_passes_clean_blind_safe_pack():
    """A genuinely price-blind pack (ratios, fractions, growth narrative) passes."""
    clean = {
        "fundamentals": {"piotroski_f": 7, "beneish_m": -2.1,
                         "cash_conversion_ratio": 1.05},
        "growth_margin_history": {"revenue_cagr": 0.22, "ebitda_margin_avg": 0.41},
        "segments": [{"name": "Data Center", "fraction_of_revenue": 0.78,
                      "operating_margin": 0.55}],
        "consensus_growth": {"revision_momentum_90d": "positive",
                             "beat_rate_8q": 0.88, "num_analysts": 45},
        "snippets": [{"text": "Management expects double-digit revenue growth "
                              "driven by AI compute demand and hyperscaler capex."}],
    }
    result = qb._blind_pack_lint(clean)
    assert result["ok"] is True, f"clean pack flagged: {result['findings']}"


def test_linter_numeric_fundamentals_are_safe():
    """Bare numbers (ratios/counts/fractions) are blind-safe and NOT flagged —
    only STRING price tokens and forbidden keys leak."""
    pack = {"fundamentals": {"pe_ratio": 25.0, "roe": 0.31, "count": 9}}
    assert qb._blind_pack_lint(pack)["ok"] is True


def test_linter_fails_closed_on_internal_error(monkeypatch):
    """If the scan itself errors, the linter must FAIL CLOSED (ok=False) rather
    than pass an unscanned pack."""
    # Force _scan to blow up by feeding a self-referential structure.
    bad = {}
    bad["self"] = bad  # recursion → RecursionError inside _scan
    result = qb._blind_pack_lint(bad)
    assert result["ok"] is False


# ---------------------------------------------------------------------------
# Scrubber
# ---------------------------------------------------------------------------

def test_scrubber_removes_all_leaks_and_relints_clean():
    """After scrubbing, a formerly-leaky pack must lint clean."""
    leaky = {"snippets": [{"text": leak} for leak in ADVERSARIAL_LEAKS]}
    assert qb._blind_pack_lint(leaky)["ok"] is False
    scrubbed = qb._scrub_leaky_strings(leaky)
    assert qb._blind_pack_lint(scrubbed)["ok"] is True


def test_scrubber_preserves_clean_content():
    """Scrubbing keeps the blind-safe sentences intact."""
    mixed = {"snippets": [{"text": "AI demand is strong. The stock trades at $250. "
                                   "Margins are expanding on operating leverage."}]}
    scrubbed = qb._scrub_leaky_strings(mixed)
    txt = scrubbed["snippets"][0]["text"]
    assert "AI demand is strong" in txt
    assert "Margins are expanding" in txt
    assert "$250" not in txt and "trades at" not in txt


def test_scrubber_drops_forbidden_keys():
    scrubbed = qb._scrub_leaky_strings({"current_price": 99.5, "keep": "ok"})
    assert "current_price" not in scrubbed
    assert scrubbed.get("keep") == "ok"


# ---------------------------------------------------------------------------
# Legit fundamentals must NOT be over-flagged by the pattern linter
# ---------------------------------------------------------------------------

# Blind-safe fundamental sentences far from any price — the pattern linter must
# NOT flag these (only STRING price tokens / forbidden keys leak; genuine
# fundamentals in narrative are fine).
LEGIT_FUNDAMENTALS = [
    "Gross margin expanded to 45% on operating leverage.",
    "The company reported a 45% margin in the segment.",
    "Free cash flow conversion improved on working-capital discipline.",
    "Revenue grew as data center demand accelerated.",
    "Share count declined modestly on continued buybacks.",
    "Management expects double-digit revenue growth into next year.",
    # Co-occurrence guard: a % / year / bps / headcount + an ambiguous word
    # must stay clean (no price keyword + plain price number).
    "operating margin was 45%",
    "revenue reached 60 billion",
    "raised guidance by 300 bps",
    "employs 26,000 people",
    "targets 20% margin by 2026",
]


@pytest.mark.parametrize("legit", LEGIT_FUNDAMENTALS)
def test_linter_does_not_overflag_legit_fundamentals(legit):
    """A blind-safe fundamental sentence must lint clean (no price token)."""
    result = qb._blind_pack_lint({"snippets": [{"text": legit}]})
    assert result["ok"] is True, f"OVER-FLAGGED legit text: {legit!r} -> {result['findings']}"


# ---------------------------------------------------------------------------
# Spot-proximity redaction — the robust catch-all
# ---------------------------------------------------------------------------

def test_redact_near_spot_redacts_numbers_near_spot():
    """Numbers within ±band of spot are redacted; far numbers are kept."""
    spot = 250.0
    band = 0.30  # ±30% → [175, 325]
    # A bare decimal near spot → redacted.
    assert "[redacted]" in qb._redact_near_spot("last changed hands around 247.83", spot, band)
    # A comma-grouped number near spot → redacted.
    assert "[redacted]" in qb._redact_near_spot("closed at 260", spot, band)


def test_redact_near_spot_keeps_far_numbers():
    """A margin %, a revenue, a share count FAR from spot are NOT redacted —
    spot-proximity only redacts numbers near the spot (over-redaction of a
    number that genuinely collides with spot is the accepted safe tradeoff, so
    the test uses figures well outside the ±band)."""
    spot = 250.0
    band = 0.30  # ±30% → [175, 325]
    # 45% margin, an 18000M revenue, a 9-figure share count → all far from 250.
    out = qb._redact_near_spot(
        "Gross margin was 45% and revenue hit 18000 million on 9 segments",
        spot, band)
    assert "45" in out and "18000" in out and "9 segments" in out
    assert "[redacted]" not in out


def test_redact_near_spot_handles_fx_and_commas():
    spot = 1200.0
    band = 0.30  # ±30% → [840, 1560]
    assert "[redacted]" in qb._redact_near_spot("Nvidia closes at record 1,208", spot, band)
    # A euro price near spot is redacted too.
    assert "[redacted]" in qb._redact_near_spot("Shares closed at €1,150 in Frankfurt", spot, band)


def test_redact_near_spot_noop_without_spot():
    """No spot → no redaction (the pattern linter/scrubber still guards)."""
    assert qb._redact_near_spot("trades at 247.83", None, 0.30) == "trades at 247.83"
    assert qb._redact_near_spot("trades at 247.83", 0.0, 0.30) == "trades at 247.83"


def test_normalize_folds_fullwidth_and_zero_width():
    """NFKC folds fullwidth ＄ → $ and strips ZWSP so the ASCII patterns catch
    an evasion written in those forms."""
    assert "$250" in qb._normalize_text_nfkc("quoted at ＄250")
    assert qb._normalize_text_nfkc("$​300") == "$300"


# ---------------------------------------------------------------------------
# Co-occurrence leak detection — keyword + a non-adjacent price number
# ---------------------------------------------------------------------------

# Price keyword + a plain number with words between them — the adjacency
# patterns miss these; the co-occurrence check must catch them.
COOCCURRENCE_LEAKS = [
    "PT bumped to 450",
    "worth roughly 88 a share",
    "target set at 512",
    "analyst objective of 600",
    "shares fetch 512 apiece",
    "we see it reaching 188 a share",
]


@pytest.mark.parametrize("leak", COOCCURRENCE_LEAKS)
def test_cooccurrence_leak_helper_catches(leak):
    """The co-occurrence helper flags a price keyword paired with a plain
    price-like number (not adjacent)."""
    assert qb._price_cooccurrence_leak(leak) is not None, f"missed: {leak!r}"


@pytest.mark.parametrize("leak", COOCCURRENCE_LEAKS)
def test_cooccurrence_leak_caught_by_full_linter(leak):
    """End-to-end: each co-occurrence leak is flagged by _blind_pack_lint (so it
    can't survive far from spot where proximity redaction can't help)."""
    r = qb._blind_pack_lint({"snippets": [{"text": leak}]})
    assert r["ok"] is False, f"LINTER MISSED co-occurrence leak: {leak!r}"


# A number that is ONLY a percentage / year / bps + an ambiguous word must NOT
# trip the co-occurrence check (no plain price number, or no price keyword).
COOCCURRENCE_CLEAN = [
    "operating margin was 45%",
    "revenue reached 60 billion",       # 'reaching' verb but no plain price num? has 60 → but no per-share/target kw
    "raised guidance by 300 bps",
    "employs 26,000 people",
    "targets 20% margin by 2026",       # target kw but the only number is 20% / 2026
    "we expect margins to reach 45% by 2027",
]


@pytest.mark.parametrize("clean", COOCCURRENCE_CLEAN)
def test_cooccurrence_helper_does_not_overflag(clean):
    assert qb._price_cooccurrence_leak(clean) is None, f"OVER-FLAGGED: {clean!r}"


def test_cooccurrence_has_price_number_excludes_pct_and_year():
    """The number gate excludes a bare % and a lone 4-digit year, but keeps a
    plain integer/decimal/comma number."""
    assert qb._has_price_number("worth 88 a share") is True
    assert qb._has_price_number("1,208 target") is True
    assert qb._has_price_number("12.40 eps") is True
    assert qb._has_price_number("margin was 45%") is False   # only a percentage
    assert qb._has_price_number("by 2026") is False          # only a year
    assert qb._has_price_number("grew 20% by 2030") is False  # pct + year only


# ---------------------------------------------------------------------------
# Content hash — determinism + immutability
# ---------------------------------------------------------------------------

def test_content_hash_stable_across_key_order_and_run_ts():
    a = qb._canonical_hash({"a": 1, "b": {"x": 2, "y": 3}, "run_ts": "T1"})
    b = qb._canonical_hash({"b": {"y": 3, "x": 2}, "a": 1, "run_ts": "T2"})
    assert a == b  # key order + run_ts do not change the hash


def test_content_hash_changes_with_content():
    a = qb._canonical_hash({"a": 1})
    b = qb._canonical_hash({"a": 2})
    assert a != b


# ---------------------------------------------------------------------------
# build_pack — blind mode end-to-end
# ---------------------------------------------------------------------------

def _seed_docs(eng, *, clean_text, leaky_text, published="2026-01-15"):
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO company_profiles (symbol, sector, name) "
            "VALUES ('NVDA', 'Technology', 'NVIDIA Corp')"
        ))
        c.execute(text(
            "INSERT INTO company_docs (symbol, section, content, published_at, "
            "title, source, doc_hash) VALUES "
            "('NVDA','ITEM_1A_RISK_FACTORS',:c,:p,'10-K','edgar','h1')"
        ), {"c": clean_text, "p": published})
        c.execute(text(
            "INSERT INTO company_docs (symbol, section, content, published_at, "
            "title, source, doc_hash) VALUES "
            "('NVDA','ITEM_7_MDA',:c,:p,'MDA','edgar','h2')"
        ), {"c": leaky_text, "p": published})


def test_build_pack_blind_has_no_price_tokens(patched):
    eng = patched
    clean = ("Demand for our data center products depends on AI compute "
             "adoption and hyperscaler capex cycles. ") * 8
    leaky = ("Revenue grew strongly. The stock trades at $250 and analysts "
             "set a price target of $300 with an Overweight rating. ") * 6
    _seed_docs(eng, clean_text=clean, leaky_text=leaky)

    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)

    assert pack["ok"] is True
    assert pack["blind"] is True
    assert pack["content_hash"]
    # No price-like token anywhere in the blind evidence.
    blob = json.dumps(pack["evidence"]).lower()
    for token in ("$250", "$300", "price target", "overweight", "trades at"):
        assert token not in blob, f"LEAK IN BLIND PACK: {token}"
    # And the linter agrees the (scrubbed) evidence is clean.
    assert qb._blind_pack_lint(pack["evidence"])["ok"] is True


def test_build_pack_blind_redacts_bare_near_spot_number(monkeypatch, patched):
    """End-to-end: a bare decimal near the seeded spot (no dollar sign, so the
    pattern set alone might miss it) must be REDACTED by the spot-proximity
    catch-all before it reaches the returned pack."""
    eng = patched
    # Seed a spot of 250 for NVDA.
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO company_profiles (symbol, sector, name) "
            "VALUES ('NVDA', 'Technology', 'NVIDIA Corp')"
        ))
        c.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES ('NVDA', 'us', '2026-01-14', 250.0)"
        ))

    # Retrieval hands back a snippet with a BARE near-spot number (247.83) — no
    # currency sign — plus a legit far-from-spot fundamental (a 45% margin).
    def _bare_retrieve(*a, **k):
        return {"ok": True, "symbol": "NVDA", "as_of": None, "queries": [],
                "snippets": [{"id": "x", "source": "news", "section": "news",
                              "published_at": "2026-01-10",
                              "title": "Apple hits 247 today",
                              "text": "It last changed hands around 247.83. "
                                      "Gross margin was 45% on leverage.",
                              "score": 1.0}], "n": 1}
    monkeypatch.setattr(er, "retrieve_evidence", _bare_retrieve)

    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)

    blob = json.dumps(pack["evidence"])
    # The near-spot bare number is gone (redacted); the far margin survives.
    assert "247.83" not in blob
    assert "247" not in pack["evidence"]["snippets"][0]["title"]
    assert "45%" in blob  # legit fundamental far from spot preserved


def test_build_pack_blind_scrubs_cooccurrence_leak_far_from_spot(monkeypatch, patched):
    """A price-target co-occurrence leak whose number sits FAR from spot (so the
    proximity redactor can't help) must still be scrubbed by the co-occurrence
    firewall before it reaches the returned pack."""
    eng = patched
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO company_profiles (symbol, sector, name) "
            "VALUES ('NVDA', 'Technology', 'NVIDIA Corp')"
        ))
        # Spot ~120 → 450 is far outside the ±30% band, so only co-occurrence
        # (not spot-proximity) can catch "PT bumped to 450".
        c.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close) "
            "VALUES ('NVDA', 'us', '2026-01-14', 120.0)"
        ))

    def _cooc_retrieve(*a, **k):
        return {"ok": True, "symbol": "NVDA", "as_of": None, "queries": [],
                "snippets": [{"id": "x", "source": "news", "section": "news",
                              "published_at": "2026-01-10", "title": "",
                              "text": "Growth stayed strong. PT bumped to 450 by the desk. "
                                      "Data center demand remains durable.",
                              "score": 1.0}], "n": 1}
    monkeypatch.setattr(er, "retrieve_evidence", _cooc_retrieve)

    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)

    assert pack["leaked"] is True
    assert pack["linter_ok"] is True     # scrubbed clean
    blob = json.dumps(pack["evidence"])
    assert "450" not in blob             # the far-from-spot target is gone
    assert "Data center demand" in blob  # the clean sentence survives


def test_build_pack_pack_level_linter_backstop(monkeypatch, patched):
    """The pack-level linter is the BACKSTOP behind retrieval's own scrubber:
    if a leak reaches build_pack's evidence (simulating a field the retrieval
    scrubber never touches), build_pack must flag linter_ok=False AND scrub the
    returned pack clean."""
    eng = patched
    clean = ("AI compute demand supports data center growth strongly. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean)
    # Make retrieval hand back an UN-scrubbed leaky snippet (bypass its scrubber)
    # so we exercise the pack-level backstop specifically.
    def _leaky_retrieve(*a, **k):
        return {"ok": True, "symbol": "NVDA", "as_of": None, "queries": [],
                "snippets": [{"id": "x", "source": "news", "section": "news",
                              "published_at": "2026-01-10", "title": "",
                              "text": "The stock trades at $250 with an Overweight rating.",
                              "score": 1.0}], "n": 1}
    monkeypatch.setattr(er, "retrieve_evidence", _leaky_retrieve)
    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)
    # A leak was DETECTED + reported (source-quality signal)...
    assert pack["leaked"] is True
    assert pack["linter_findings"]
    # ...the pack was SCRUBBED clean, so the returned pack is safe (linter_ok
    # = "returned pack is clean", True after a successful scrub)...
    assert pack["linter_ok"] is True
    # ...and no leaky token survives in the returned evidence.
    blob = json.dumps(pack["evidence"]).lower()
    assert "$250" not in blob and "overweight" not in blob


def test_build_pack_leaf_read_failure_is_contained(monkeypatch, patched):
    """Finding #3: a leaf read that RAISES (simulating a missing relation that
    would POISON the transaction on Postgres) must be contained by its
    savepoint — the other evidence blocks still assemble, and the pack is NOT
    silently returned empty with ok:True."""
    eng = patched
    clean = ("AI compute demand supports data center growth strongly. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean)

    # Make ONE leaf read blow up (as a missing table would on a fresh PG).
    def _boom(*a, **k):
        raise RuntimeError("relation \"company_docs\" does not exist")
    monkeypatch.setattr(qb, "_pack_fundamentals", _boom)

    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)

    assert pack["ok"] is True
    # The failed block degraded to its default ({}), the others still populated.
    assert pack["evidence"]["fundamentals"] == {}
    assert pack["evidence"]["name"] == "NVIDIA Corp"     # name lookup survived
    assert pack["evidence"]["snippets"]                  # retrieval survived
    assert pack["content_hash"]


def test_build_pack_non_blind_is_additive(patched):
    """Non-blind build assembles the same structure without scrubbing; it does
    not touch existing quant_briefing behavior."""
    eng = patched
    clean = ("AI compute demand supports data center growth. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean)
    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=False, conn=conn)
    assert pack["ok"] is True
    assert pack["blind"] is False
    assert pack["evidence"]["name"] == "NVIDIA Corp"
    assert pack["evidence"]["sector"] == "Technology"


def test_build_pack_deterministic_hash(patched):
    eng = patched
    clean = ("AI compute demand supports data center growth. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean)
    with eng.connect() as conn:
        p1 = qb.build_pack("NVDA", "us", blind=True, conn=conn)
        p2 = qb.build_pack("NVDA", "us", blind=True, conn=conn)
    assert p1["content_hash"] == p2["content_hash"]


def test_build_pack_pit_anchor_excludes_future_evidence(patched):
    """as_of BEFORE the docs' publish date must exclude those snippets — the
    PIT-leak guard Phase 5.2 relies on."""
    eng = patched
    clean = ("AI compute demand supports data center growth strongly. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean, published="2026-01-15")
    with eng.connect() as conn:
        pit = qb.build_pack("NVDA", "us", blind=True, as_of="2026-01-01", conn=conn)
        now = qb.build_pack("NVDA", "us", blind=True, as_of="2026-06-01", conn=conn)
    assert pit["n_snippets"] == 0
    assert now["n_snippets"] >= 1


def test_build_pack_empty_symbol():
    pack = qb.build_pack("", "us", blind=True)
    assert pack["ok"] is False


# ---------------------------------------------------------------------------
# persist_pack — immutability + flag gate + boolean binds
# ---------------------------------------------------------------------------

def test_persist_pack_flag_off_no_write(patched, monkeypatch):
    monkeypatch.setenv("XE_BLIND_PACKS_ENABLED", "0")
    eng = patched
    clean = ("AI compute demand supports data center growth. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean)
    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)
    assert qb.persist_pack(pack) is False
    with eng.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM evidence_packs")).scalar()
    assert n == 0


def test_persist_pack_writes_and_dedups(patched, monkeypatch):
    monkeypatch.setenv("XE_BLIND_PACKS_ENABLED", "1")
    eng = patched
    clean = ("AI compute demand supports data center growth. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean)
    with eng.connect() as conn:
        pack = qb.build_pack("NVDA", "us", blind=True, conn=conn)
    assert qb.persist_pack(pack) is True      # fresh
    assert qb.persist_pack(pack) is False     # same content_hash → dedup
    with eng.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM evidence_packs")).scalar()
        row = conn.execute(text(
            "SELECT blind, linter_ok, n_snippets FROM evidence_packs LIMIT 1"
        )).fetchone()
    assert n == 1
    # Booleans stored as 1/0 on SQLite (bound as Python bool — never int literal)
    assert row[0] in (1, True)
    assert row[1] in (1, True)


# ---------------------------------------------------------------------------
# evidence_retrieval — anchor filter + graceful degradation
# ---------------------------------------------------------------------------

def test_retrieve_evidence_degrades_when_no_docs(patched):
    """No company_docs rows → empty snippets, still ok=True (never raises)."""
    ev = er.retrieve_evidence("ZZZZ", "us")
    assert ev["ok"] is True
    assert ev["snippets"] == []


def test_retrieve_evidence_carries_published_at(patched):
    eng = patched
    clean = ("AI compute demand supports data center growth strongly. ") * 8
    _seed_docs(eng, clean_text=clean, leaky_text=clean, published="2026-01-15")
    ev = er.retrieve_evidence("NVDA", "us")
    assert ev["n"] >= 1
    for s in ev["snippets"]:
        assert s["published_at"] == "2026-01-15"
        assert s["text"]


def test_retrieve_evidence_scrubs_price_lines(patched):
    """Retrieval's own defence-in-depth scrubber drops price lines from a raw
    snippet before it ever reaches the pack."""
    eng = patched
    leaky = ("The stock trades at $250 per share. " * 10)
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO company_docs (symbol, section, content, published_at, "
            "title, source, doc_hash) VALUES "
            "('AAPL','ITEM_7_MDA',:c,'2026-01-10','MDA','edgar','hx')"
        ), {"c": leaky})
    ev = er.retrieve_evidence("AAPL", "us")
    for s in ev["snippets"]:
        assert "$250" not in s["text"]
        assert "trades at" not in s["text"].lower()
