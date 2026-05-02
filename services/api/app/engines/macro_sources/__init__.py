"""Macro outlook source clients (Phase 1 of the top-down stack).

Each module exposes a thin, testable wrapper around one free public
data source. None raise; all return shapes ready for the
`macro_outlook.refresh_macro_outlook` orchestrator to upsert.
"""
