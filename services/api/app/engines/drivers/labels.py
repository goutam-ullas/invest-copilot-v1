"""Driver labels a person can read (legibility pass 0, 2026-09-12).

Structures name their drivers the way an author or an id does: "Total revenue
revenue growth", "Semiconductor solutions revenue growth YoY", "total_growth".
Every surface says what kind of quantity a driver is (a growth rate, a ratio)
in its own column, so the label is the company's line, nothing more.
"""
from __future__ import annotations

import re

_SUFFIXES = (" revenue growth yoy", " revenue growth", " net sales growth", " sales growth", " growth yoy", " growth", " yoy")


def humanize_label(label: str | None, driver_id: str | None = None) -> str:
    raw = (label or driver_id or "").strip()
    if not raw:
        return ""
    if raw == driver_id or "_" in raw and " " not in raw:
        raw = raw.replace("_", " ")
    t = raw.strip()
    low = t.lower()
    if low in ("total growth", "total revenue growth", "revenue growth", "total revenue", "revenue"):
        return "Revenue"
    # A doubled word ("revenue revenue") collapses.
    t = re.sub(r"\b(\w+)( \1\b)+", r"\1", t, flags=re.IGNORECASE)
    low = t.lower()
    for suf in _SUFFIXES:
        if low.endswith(suf):
            keep = t[: len(t) - len(suf)].rstrip()
            # "X revenue growth" -> "X revenue"; "X growth" -> "X" ; "X net sales growth" -> "X net sales"
            if suf.startswith(" revenue"):
                keep += " revenue"
            elif suf.startswith(" net sales"):
                keep += " net sales"
            elif suf.startswith(" sales"):
                keep += " sales"
            t = keep
            break
    t = re.sub(r"\s+", " ", t).strip()
    if t.lower().startswith("total revenue"):
        t = "Revenue" + t[len("total revenue"):]
    return t[:1].upper() + t[1:] if t else raw
