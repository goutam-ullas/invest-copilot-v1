"""Debug helper: dump Haiku's raw response for TSM informational extraction."""
from __future__ import annotations
import json
import os
import sys

_env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip("'").strip('"').split(" #")[0].strip())


def main() -> int:
    from app.db import get_engine
    from app.engines.informational_segments_extractor import (
        _get_latest_mda, _get_fy_revenue, _SYSTEM_PROMPT, _SCHEMA_HINT,
        INFORMATIONAL_SEGMENTS_MAX_INPUT_CHARS, INFORMATIONAL_SEGMENTS_MODEL,
    )
    from app.integrations.openai_llm import _call_claude

    eng = get_engine()
    with eng.connect() as conn:
        content, accession, filed_at = _get_latest_mda(conn, "TSM")
        print(f"mda len: {len(content) if content else 0}")
        print(f"accession: {accession}")
        print(f"filed_at: {filed_at}")
        print(f"fy 2025 rev: {_get_fy_revenue(conn, 'TSM', 2025)}")
        print(f"fy 2024 rev: {_get_fy_revenue(conn, 'TSM', 2024)}")
        print(f"fy 2023 rev: {_get_fy_revenue(conn, 'TSM', 2023)}")

    if not content:
        print("no MDA — abort")
        return 1

    text_in = content[:INFORMATIONAL_SEGMENTS_MAX_INPUT_CHARS]
    user_prompt = (
        f"Extract an informational revenue breakdown for TSM.\n"
        f"BEGIN MDA:\n{text_in}\nEND MDA."
    )
    raw = _call_claude(
        system=_SYSTEM_PROMPT,
        user=user_prompt,
        schema_hint=_SCHEMA_HINT,
        model=INFORMATIONAL_SEGMENTS_MODEL,
    )
    print("--- raw Haiku response ---")
    print(json.dumps(raw, indent=2, default=str))
    return 0


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('debug tsm informational')

    sys.exit(main())
