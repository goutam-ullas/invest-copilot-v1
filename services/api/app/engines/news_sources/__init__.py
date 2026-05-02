"""News source clients for Phase A of the news-driven event pipeline.

Each module exposes a `fetch_*` function that returns
{"ok": bool, "rows": list[dict], ...} where each row has at least the
keys: url, source, headline, body_excerpt, published_at,
related_symbols_hint. Per-source failures never raise — they log a
warning and return ok=False so the orchestrator can continue.
"""
