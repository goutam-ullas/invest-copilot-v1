from __future__ import annotations

from typing import Any


def rank_stability(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> dict[str, Any]:
    prev_rank = {str(r.get("symbol")): int(r.get("rank") or 0) for r in previous}
    cur_rank = {str(r.get("symbol")): int(r.get("rank") or 0) for r in current}

    overlap = sorted(set(prev_rank).intersection(cur_rank))
    if not overlap:
        return {"overlap": 0, "avg_abs_rank_delta": None}

    deltas = [abs(prev_rank[s] - cur_rank[s]) for s in overlap]
    avg = sum(deltas) / len(deltas)
    return {"overlap": len(overlap), "avg_abs_rank_delta": round(avg, 3)}
