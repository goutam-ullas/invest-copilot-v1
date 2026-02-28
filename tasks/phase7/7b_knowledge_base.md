# Task 7B: Company Knowledge Base

## Objective
Build per-company persistent memory that accumulates across analyst runs. Management guidance
accuracy, earnings beat/miss patterns, competitive position insights, and key risks — all retrieved
before each analysis and updated after each earnings cycle. The LLM receives accumulated domain
expertise as context rather than starting fresh every run.

## Prerequisites
- Task 4A (earnings_engine) recommended — primary source for guidance accuracy updates.
- Task 3B (thesis_manager) recommended — thesis insights stored as knowledge entries.
- Task 2A (coverage_universe) required — knowledge is stored only for coverage symbols.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst.py` — search for the start of the per-symbol processing loop.
   Find where evidence_context string is constructed. This is where knowledge is injected.
3. `services/api/app/integrations/openai_llm.py` — LLM call pattern (for update_from_* functions).
4. `services/api/app/engines/earnings_engine.py` (Phase 4A) — source of review_json data.
5. `services/api/app/migrations/versions/v20260227_0024_watchlist_items.py` — migration format.

## Migration

**File**: `services/api/app/migrations/versions/v20260228_0038_company_knowledge.py`

```sql
company_knowledge (
  id               INTEGER PRIMARY KEY,
  symbol           TEXT NOT NULL,
  knowledge_type   TEXT NOT NULL,
               -- 'mgmt_track_record', 'earnings_pattern', 'competitive_position',
               -- 'guidance_accuracy', 'capital_allocation', 'key_risk', 'industry_dynamic'
  content          TEXT NOT NULL,    -- human-readable knowledge statement
  confidence       REAL DEFAULT 0.7, -- [0.0, 1.0] confidence in this entry
  evidence_refs    [JSONB/TEXT],     -- e.g. {"earnings_date": "2025-10-15", "source": "earnings_review"}
  valid_until      TEXT,             -- ISO date — NULL means indefinitely valid
  superseded       [BOOL/INTEGER] DEFAULT 0,  -- 1 if a newer entry replaces this one
  created_at       [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP],
  updated_at       [TIMESTAMPTZ/TEXT] DEFAULT [now()/CURRENT_TIMESTAMP]
)
-- Index: (symbol, knowledge_type) WHERE superseded = 0
-- Index: (symbol, valid_until) for expiry queries
```

**Register**: Append `("v20260228_0038", v0038)` to MIGRATIONS in `runner.py`.

## Engine

**File**: `services/api/app/engines/knowledge_base.py`

### Knowledge Types
- `mgmt_track_record`: Management credibility — have they delivered on promises?
- `earnings_pattern`: Consistent beat/miss pattern, seasonality, guidance conservatism
- `guidance_accuracy`: Quantified history: actual vs guided for revenue and EPS
- `competitive_position`: Competitive moat, share gains/losses vs peers
- `capital_allocation`: Buyback track record, M&A history, dividend history
- `key_risk`: Known persistent risk factors specific to this company
- `industry_dynamic`: Industry-specific dynamics affecting this company

### Functions to implement:

**`get_knowledge(symbol: str, knowledge_types: list[str] | None = None) -> list[dict]`**
Query `company_knowledge` where symbol = :sym AND superseded = 0 AND (valid_until IS NULL OR valid_until > today).
Optional filter by knowledge_types list.
Order by confidence DESC, updated_at DESC.
Return list of dicts.

**`format_for_context(knowledge_rows: list[dict]) -> str`**
Pure function. Format knowledge entries as a compact string for LLM injection:
```python
if not knowledge_rows:
    return ""

lines = ["=== Company Knowledge ==="]
by_type = {}
for row in knowledge_rows:
    by_type.setdefault(row["knowledge_type"], []).append(row)

for ktype, rows in by_type.items():
    lines.append(f"\n{ktype.replace('_', ' ').title()}:")
    for row in rows[:3]:  # cap at 3 per type to limit tokens
        conf = f" [confidence: {row['confidence']:.0%}]" if row['confidence'] < 0.9 else ""
        lines.append(f"  - {row['content']}{conf}")

return "\n".join(lines)
```

**`upsert_knowledge(symbol: str, knowledge_type: str, content: str, confidence: float = 0.7,
                    evidence_refs: dict | None = None, valid_until: str | None = None, conn) -> dict`**
If an entry with same (symbol, knowledge_type) exists and is not superseded:
- If content is substantively similar (simple substring check): update confidence and updated_at
- If content differs significantly: mark old entry superseded=1, insert new entry
Return `{"ok": True, "action": "created"|"updated"|"superseded"}`.

**`update_from_earnings(symbol: str, earnings_review_json: dict, conn) -> dict`**
Called after each earnings review (from earnings_engine.py Phase 4A).

Extract and persist:
1. Guidance accuracy entry:
   ```python
   actual_eps = earnings_review_json.get("actual_eps")
   estimated_eps = earnings_review_json.get("estimated_eps")
   guidance_delta = earnings_review_json.get("guidance_delta")  # 'raised', 'maintained', 'lowered'
   surprise_pct = earnings_review_json.get("eps_surprise_pct", 0)

   # Build content:
   if abs(surprise_pct) > 0.05:
       beat_miss = f"beat by {surprise_pct:.0%}" if surprise_pct > 0 else f"missed by {abs(surprise_pct):.0%}"
       content = f"Q{period}: EPS {beat_miss} vs consensus. Guidance {guidance_delta}."
   ```
   knowledge_type = 'guidance_accuracy', confidence = 0.95 (hard data)

2. Earnings pattern LLM call (if 3+ earnings events exist for symbol):
   ```python
   # Query last 4 earnings_review_json entries for symbol from earnings_events table
   # LLM call: "Based on these earnings results, what pattern best describes this company's
   #   earnings quality and management communication style?"
   # Output: single sentence for 'earnings_pattern' knowledge entry
   ```
   knowledge_type = 'earnings_pattern', confidence = 0.75

Return `{"ok": True, "entries_written": N}`.

**`update_from_analyst(symbol: str, analyst_output: dict, conn) -> dict`**
Called after each analyst run for active_coverage symbols.

Extract insights from analyst_output (the dict returned by the analyst engine):
1. If analyst_output has `primary_risk` string: upsert as 'key_risk' (confidence 0.6 — LLM inferred)
2. If analyst_output has `debate.bear.key_risks` (from Phase 7A): extract top bear risk as 'key_risk'
3. If analyst_output has competitive mentions in net_thesis: extract as 'competitive_position'
   via LLM call:
   ```python
   # Simple LLM call: "Extract one sentence about competitive position from this analyst note.
   #   If no competitive insight present, return null."
   # Only make call if 'competi' appears in the net_thesis or narrative text
   ```
   knowledge_type = 'competitive_position', confidence = 0.65

Return `{"ok": True, "entries_written": N}`.

**`expire_stale_knowledge(symbol: str, conn) -> int`**
Mark superseded=1 for entries where valid_until < today. Return count of expired entries.

**`get_knowledge_summary(symbol: str) -> dict`**
Return count of active entries by type, total entries, most recently updated.
Used by routes for a quick knowledge status check.

### Env vars:
```python
KNOWLEDGE_BASE_ENABLED: bool = True
KNOWLEDGE_BASE_MAX_ENTRIES_PER_TYPE: int = 5  # cap entries per (symbol, type)
KNOWLEDGE_BASE_LLM_UPDATES: bool = True       # enable LLM-powered knowledge extraction
```

## Integration

### engines/analyst.py — Inject Knowledge Before LLM Synthesis
Find where `evidence_context` string is built (before passing to `analyze_narrative_and_facts()`
or equivalent). Add knowledge prepend:

```python
from .knowledge_base import get_knowledge, format_for_context

ANALYST_KNOWLEDGE_BASE_ENABLED = os.getenv("ANALYST_KNOWLEDGE_BASE_ENABLED", "1").lower() in ("1", "true", "yes")

# Before building evidence_context for active_coverage symbols:
if ANALYST_KNOWLEDGE_BASE_ENABLED and coverage_tier == "active_coverage":
    try:
        knowledge_rows = get_knowledge(symbol)
        if knowledge_rows:
            knowledge_str = format_for_context(knowledge_rows)
            # Prepend to evidence_context
            evidence_context = knowledge_str + "\n\n" + evidence_context
            log.debug("knowledge_base: injected %d entries for %s", len(knowledge_rows), symbol)
    except Exception as e:
        log.warning("knowledge_base fetch failed for %s: %s", symbol, e)
```

### engines/analyst.py — Update Knowledge After Analysis
At the END of symbol processing for active_coverage symbols (after analyst_rankings written):

```python
if ANALYST_KNOWLEDGE_BASE_ENABLED and coverage_tier == "active_coverage":
    try:
        with get_engine().connect() as kb_conn:
            update_from_analyst(symbol=symbol, analyst_output=analyst_result, conn=kb_conn)
            kb_conn.commit()
    except Exception as e:
        log.warning("knowledge_base update_from_analyst failed for %s: %s", symbol, e)
```

### engines/earnings_engine.py (Phase 4A) — Update Knowledge After Earnings
In `process_earnings_actuals()`, after writing to `earnings_events` table:

```python
from .knowledge_base import update_from_earnings

try:
    update_from_earnings(symbol=symbol, earnings_review_json=review_json, conn=conn)
except Exception as e:
    log.warning("knowledge_base update_from_earnings failed for %s: %s", symbol, e)
```

### routes/engines.py
```python
@router.get("/engines/knowledge/{symbol}")
async def get_company_knowledge(
    symbol: str,
    knowledge_type: str | None = None,
    user=Depends(get_current_user_optional),
):
    from app.engines.knowledge_base import get_knowledge, get_knowledge_summary
    knowledge_types = [knowledge_type] if knowledge_type else None
    rows = get_knowledge(symbol.upper(), knowledge_types=knowledge_types)
    summary = get_knowledge_summary(symbol.upper())
    return {"symbol": symbol.upper(), "knowledge": rows, "summary": summary}
```

## Tests

**File**: `services/api/tests/test_knowledge_base.py`

Tests to write:
1. `test_upsert_knowledge_new` — insert new entry → action='created', queryable
2. `test_upsert_knowledge_update_same_type` — upsert same type again → action='superseded' or 'updated'
3. `test_get_knowledge_filters_superseded` — superseded=1 entry not returned
4. `test_get_knowledge_filters_expired` — valid_until in past → not returned
5. `test_format_for_context_empty` — empty list → empty string
6. `test_format_for_context_multiple_types` — entries of 2 types → both sections present in output
7. `test_update_from_earnings_writes_guidance_accuracy` — seed earnings review data → guidance_accuracy entry created
8. `test_get_knowledge_summary_counts` — 3 entries for symbol → summary shows correct counts
9. `test_knowledge_disabled` — KNOWLEDGE_BASE_ENABLED=False → get_knowledge returns [] gracefully

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_knowledge_base.py -v

PYTHONPATH=. python -c "
from app.engines.knowledge_base import upsert_knowledge, get_knowledge, format_for_context
from app.db import get_engine
eng = get_engine()
with eng.connect() as conn:
    upsert_knowledge('AAPL', 'earnings_pattern',
                     'Consistently beats EPS by 3-8% through conservative guidance.',
                     confidence=0.85, conn=conn)
    upsert_knowledge('AAPL', 'mgmt_track_record',
                     'Cook has delivered on all major product cycle guidance since 2011.',
                     confidence=0.90, conn=conn)
    conn.commit()
rows = get_knowledge('AAPL')
print(f'Entries: {len(rows)}')
print(format_for_context(rows))
"
```
Expected: 2 entries stored, `format_for_context` returns multi-line string with both knowledge types.
