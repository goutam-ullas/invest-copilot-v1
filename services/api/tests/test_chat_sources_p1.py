"""P1 chat-citations: sources_json persistence round-trip + ground-check count
+ citation prompt. Exercises the route functions directly (passing user_id
bypasses the FastAPI Depends) against a fresh SQLite DB."""
import pytest
from sqlalchemy import create_engine, inspect

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


def test_migration_adds_sources_json(db_engine):
    cols = [c["name"] for c in inspect(db_engine).get_columns("chat_messages")]
    assert "sources_json" in cols


def test_sources_json_roundtrip(db_engine, monkeypatch):
    """upsert a message carrying sources_json, then read it back parsed."""
    import app.db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: db_engine)
    from app.routes.advisor import (
        upsert_chat_messages, get_chat_messages, ChatMessageItem, ChatMessagesBatch,
    )

    payload = {
        "symbols": ["LLY"],
        "by_symbol": {"LLY": {"evidence_buckets": {"buckets": [], "total": 8},
                              "independence_ratio": 0.0, "verdict_run_ts": "2026-06-13"}},
        "type": "sources",
        "ungrounded_figure_count": 2,
    }
    batch = ChatMessagesBatch(messages=[
        ChatMessageItem(id="m1", type="assistant", content="hello", sources_json=payload, ts=1000),
        # a message WITHOUT sources — must persist + read back with None
        ChatMessageItem(id="m2", type="user", content="hi", ts=999),
    ])
    res = upsert_chat_messages("sess1", batch, user_id="u1")
    assert res["ok"] is True and res["count"] == 2

    got = get_chat_messages("sess1", user_id="u1")
    assert got["ok"] is True
    by_id = {m["id"]: m for m in got["messages"]}
    # round-trips as a parsed dict, not a JSON string
    assert isinstance(by_id["m1"]["sources_json"], dict)
    assert by_id["m1"]["sources_json"]["symbols"] == ["LLY"]
    assert by_id["m1"]["sources_json"]["ungrounded_figure_count"] == 2
    # message without sources stays null
    assert by_id["m2"].get("sources_json") in (None, {})


def test_sources_json_upsert_overwrites(db_engine, monkeypatch):
    """Re-upserting the same id updates sources_json (ON CONFLICT path)."""
    import app.db as _db
    monkeypatch.setattr(_db, "get_engine", lambda: db_engine)
    from app.routes.advisor import (
        upsert_chat_messages, get_chat_messages, ChatMessageItem, ChatMessagesBatch,
    )
    upsert_chat_messages("s", ChatMessagesBatch(messages=[
        ChatMessageItem(id="x", type="assistant", content="v1", sources_json={"symbols": ["A"], "by_symbol": {}}, ts=1),
    ]), user_id="u")
    upsert_chat_messages("s", ChatMessagesBatch(messages=[
        ChatMessageItem(id="x", type="assistant", content="v2", sources_json={"symbols": ["B"], "by_symbol": {}}, ts=1),
    ]), user_id="u")
    got = get_chat_messages("s", user_id="u")
    m = got["messages"][0]
    assert m["content"] == "v2"
    assert m["sources_json"]["symbols"] == ["B"]


def test_numeric_selfcheck_grounds_against_sources():
    """The ground-check flags a figure absent from the grounding corpus and
    grounds one present in it — this is what the footer count is built on."""
    from app.routes.advisor import _numeric_selfcheck
    # tool/sources corpus contains 289 (a base target) but NOT 45 or 1068.
    grounding = [("get_la_verdict", {"target_base": 289.0, "conviction": 78})]
    answer = "Base case targets $289 [LA verdict]. Trades at 45x forward P/E. Street target $1,068."
    nsc = _numeric_selfcheck(answer, grounding)
    # $289 is grounded; 45 (×, no %) is NOT matched by the $/% regex, $1,068 is ungrounded.
    assert nsc["checked"] >= 2
    flat = " ".join(nsc["ungrounded"])
    assert "1,068" in flat or "1068" in flat
    assert "$289" not in flat  # grounded, not flagged


def test_ground_check_grounds_injected_context_numbers():
    """The footer count must treat numbers from the per-turn injected context
    (USER DATA / view / attached doc) as grounded — only figures absent from ALL
    of context + history + tools + sources are 'general knowledge'. This is the
    grounding-corpus fix: without the dynamic context, the user's own portfolio
    numbers would be falsely flagged."""
    from app.routes.advisor import _numeric_selfcheck
    dynamic_ctx = "--- USER DATA ---\nUBER is 34% of the portfolio. Cost basis $61.20.\n"
    history_text = "Earlier you said the base target was $88."
    tool_results = [("get_la_verdict", {"target_base": 289.0})]
    sources = {"by_symbol": {"LLY": {"evidence_buckets": {"buckets": [], "total": 1}}}}
    grounding = [dynamic_ctx, history_text] + tool_results + [sources]
    answer = ("UBER at 34% is your top weight, cost basis $61.20; base target $88 "
              "[Earlier]; verdict base $289. But it trades at a $1,068 target.")
    nsc = _numeric_selfcheck(answer, grounding)
    flagged = " ".join(nsc["ungrounded"])
    # context/history/tool numbers are grounded → NOT flagged
    assert "34%" not in flagged
    assert "$61.20" not in flagged
    assert "$88" not in flagged
    assert "$289" not in flagged
    # the fabricated figure (absent everywhere) IS flagged
    assert "1,068" in flagged or "1068" in flagged


def test_citation_prompt_constant_present():
    from app.routes.advisor import _CHAT_CITATION_PROMPT
    assert "EVIDENCE GROUNDING" in _CHAT_CITATION_PROMPT
    assert "Sources" in _CHAT_CITATION_PROMPT
    # names the fabrication pattern it's meant to kill
    assert "trial-efficacy" in _CHAT_CITATION_PROMPT or "capex" in _CHAT_CITATION_PROMPT
    # bridges to D3 rather than re-listing tag formats (no duplicated backtick tags)
    assert "D3" in _CHAT_CITATION_PROMPT
