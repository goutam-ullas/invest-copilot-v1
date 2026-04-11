"""Test trigger detection in production."""
from app.engines.reanalysis_triggers import detect_reanalysis_candidates
import json

result = detect_reanalysis_candidates(region="us")
print(json.dumps({
    "ok": result.get("ok"),
    "num_candidates": len(result.get("candidates", [])),
    "candidates": result.get("candidates", [])[:20],
    "trigger_counts": {k: len(v) for k, v in result.get("triggers", {}).items()},
    "error": result.get("error"),
}, indent=2))
