# app/engines/industry_sources/__init__.py
"""Per-source fetchers used by industry_outlook (Phase 2).

Each module exposes one or more `fetch_*()` functions that return a
structured dict shaped like `{"ok": bool, ...}` and never raise. The
orchestrator (`app/engines/industry_outlook.py`) calls each of these
defensively — failure to fetch one source produces a warning and
continues; synthesis runs on whatever was fetchable.

All clients use free public sources only (no paid feeds).
"""
