# Task 7C: Short Book

## Objective
Add short idea generation by inverting screener factor weights and reframing the analyst prompt
for deteriorating fundamentals. Reuse ALL existing infrastructure — screener, analyst, portfolio
constructor, recommendations. No new tables required. The short book is a separate "mode" layered
on top of existing engines via parameter flags and prompt adjustments.

## Prerequisites
- Task 1B (forensic_signals) recommended — Beneish flag + Piotroski F ≤ 2 are primary eligibility gates.
- Task 2A (coverage_universe) recommended — short ideas optionally added to coverage universe.
- No hard prerequisites — falls back gracefully if forensic data not available.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/screener.py` — read the factor scoring section fully. Understand how
   `run_hybrid_screener_configurable()` works, what parameters it accepts, and where the factor
   weights are defined. Find the `screener_mode` parameter (or equivalent) if it already exists.
3. `services/api/app/engines/analyst.py` — search for the system prompt or LLM prompt construction.
   Find where the analyst "view" direction is set (BUY bias in current prompts).
4. `services/api/app/engines/user_analyst_orchestrator.py` — how recommendations flow from analyst
   to user. Find where `action` field is set on recommendations.
5. `services/api/app/routes/engines.py` — find existing `/engines/analyst/ideas` or similar endpoint.

## No New Migration Required
Short recommendations use the existing `user_recommendations` table.
`action = 'SELL'` distinguishes short recs from long recs (`action = 'BUY'`).
Short-specific metadata (short rationale, downside target) stored in existing `metadata_json` field.

## Implementation — Three Targeted Modifications

### Modification 1: screener.py — Short Mode

Find `run_hybrid_screener_configurable()` (or `run_screener()`). Add `screener_mode: str = "long"` parameter.

When `screener_mode == "short"`:

**Invert quality factors** — stocks that SCORE HIGH (good quality) get LOW short scores.
Low-quality metrics should rank highest for short candidates:
```python
if screener_mode == "short":
    # Invert quality, profitability, momentum factors
    # High Beneish flag → high short score
    # Low Piotroski F (≤ 2) → high short score
    # Negative revenue growth → high short score
    # Deteriorating margins → high short score
    # Negative momentum → high short score (bearish price action confirms fundamental deterioration)

    # Eligibility gate: require at least one forensic red flag to be eligible as a short
    # (beneish_flag=True OR piotroski_f <= 2 OR accruals_ratio > 0.10)
    # Symbols without forensic data: include with lower confidence (don't exclude outright)
```

Specifically, in the factor weight dict, for short mode swap signs on:
- `quality_score` → multiply by -1
- `profitability_score` (if separate) → multiply by -1
- `momentum_score` → multiply by -1
- `valuation_score`: keep as-is or weight higher (overvalued = good short candidate)
- `forensic_score` (if exists): keep as-is (high forensic risk = good short)

**Return short candidates** — the top-N by inverted score. The function signature change is:
```python
def run_hybrid_screener_configurable(
    region: str = "us",
    top_n: int = 50,
    screener_mode: str = "long",  # ADD THIS — "long" or "short"
    **existing_kwargs
) -> list[dict]:
```

**Eligibility filter** (implement as a post-filter, not pre-filter):
```python
if screener_mode == "short":
    # Require: market_cap > 500M (avoid micro-cap traps)
    # Require: at least 90 days of price history (need volatility data)
    # Soft require: forensic red flag OR negative fundamentals
    #   (log warning if no forensic data, still include)
    eligible = [s for s in candidates if s.get("market_cap", 0) > SHORT_MIN_MARKET_CAP]
```

Add env var: `SHORT_MIN_MARKET_CAP: float = 500_000_000` (default 500M — avoid micro-cap).

### Modification 2: analyst.py — Short Analysis Mode

Find where the LLM system prompt is constructed. Add `analysis_mode: str = "long"` parameter
(or read from context dict) that flips the analyst to short mode.

When `analysis_mode == "short"`:

**System prompt change** — find the existing analyst system prompt and add a short-mode override:
```python
if analysis_mode == "short":
    system_prompt_prefix = f"""You are a short-seller equity analyst evaluating {symbol} as a SHORT candidate.
Your job: identify why this company will DISAPPOINT expectations.
Focus on:
- Earnings risk to consensus (where will they miss?)
- Accounting quality concerns (accruals, revenue recognition)
- Competitive deterioration (market share loss, pricing pressure)
- Margin compression risks
- Overvaluation vs fundamentals
- Catalyst for price decline (guidance cut, earnings miss, credit event)

Output action = SELL. Use the BEAR scenario from the forward model if available.
Target price = bear case intrinsic value or current price × (1 - downside_pct).
"""
```

**Conviction for shorts**: Short conviction maps to downside confidence. High conviction short = high confidence the stock will decline.

**Action field**: For shorts, set `action = "SELL"` and `analyst_view = "SELL"`.

**Target price**: Use bear scenario from `forward_model_result` if available. Else: current price × (1 - expected_downside_pct).

Add env var: `ANALYST_SHORT_ENABLED: bool = True` (default True — allows running short analysis).

### Modification 3: user_analyst_orchestrator.py — Short Recommendation Flow

Find where recommendations are generated and stored. Add a short ideas generation path:

```python
from .screener import run_hybrid_screener_configurable

SHORT_BOOK_ENABLED = os.getenv("SHORT_BOOK_ENABLED", "1").lower() in ("1", "true", "yes")
SHORT_BOOK_TOP_N = int(os.getenv("SHORT_BOOK_TOP_N", "10"))
SHORT_BOOK_RISK_BUDGET_PCT = float(os.getenv("SHORT_BOOK_RISK_BUDGET_PCT", "0.20"))

def generate_short_ideas(user_id: str, account_id: str, region: str = "us", conn = None) -> dict:
    """
    Generate short recommendations.
    Returns {"ok": True, "count": N, "recommendations": [...]}
    """
    if not SHORT_BOOK_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        # Step 1: Screen for short candidates
        short_candidates = run_hybrid_screener_configurable(
            region=region,
            top_n=SHORT_BOOK_TOP_N,
            screener_mode="short",
        )
        if not short_candidates:
            return {"ok": True, "count": 0}

        # Step 2: For each candidate, run analyst in short mode
        short_recs = []
        for candidate in short_candidates:
            symbol = candidate["symbol"]
            try:
                analyst_result = _run_analyst_single(
                    symbol=symbol,
                    user_id=user_id,
                    analysis_mode="short",
                    conn=conn,
                )
                if analyst_result and analyst_result.get("action") == "SELL":
                    short_recs.append({
                        **analyst_result,
                        "action": "SELL",
                        "is_short": True,
                        "short_rationale": analyst_result.get("primary_risk", ""),
                    })
            except Exception as e:
                log.warning("short analysis failed for %s: %s", symbol, e)

        # Step 3: Upsert to user_recommendations with action='SELL'
        # Use existing upsert pattern from the long recommendation flow

        return {"ok": True, "count": len(short_recs), "recommendations": short_recs}
    except Exception as e:
        log.exception("generate_short_ideas failed: %s", e)
        return {"ok": False, "error": str(e)}
```

Note: `_run_analyst_single()` may not exist as a separate function — adapt to call whatever
the existing per-symbol analyst function is. Read `user_analyst_orchestrator.py` first to find it.

### routes/engines.py — Short Ideas Endpoint

```python
@router.get("/engines/analyst/short-ideas")
async def get_short_ideas(
    region: str = "us",
    top_n: int = 10,
    user=Depends(get_current_user_optional),
):
    """Return top short candidates with analysis."""
    from app.engines.user_analyst_orchestrator import generate_short_ideas
    from app.db import get_engine

    user_id = user["sub"] if user else "default"
    account_id = f"{user_id}_{region}"
    eng = get_engine()
    with eng.connect() as conn:
        result = generate_short_ideas(
            user_id=user_id,
            account_id=account_id,
            region=region,
            conn=conn,
        )
    if not result.get("ok"):
        raise HTTPException(500, detail=result.get("error", "short ideas generation failed"))
    return result
```

Also expose existing SELL recommendations via the standard recommendations endpoint — they should
already appear if `action='SELL'` is stored in `user_recommendations`.

### workers/scheduler.py
```python
def job_short_book():
    log.info("scheduler: starting short_book")
    try:
        from app.engines.user_analyst_orchestrator import generate_short_ideas
        from app.db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            # Run for default user (scheduler context — no specific user)
            result = generate_short_ideas(user_id="system", account_id="system_us", region="us", conn=conn)
            conn.commit()
        log.info("scheduler: short_book done: %s", result)
    except Exception as e:
        log.exception("scheduler: short_book failed: %s", e)

# Weekly Sunday 04:00 UTC (after forensic signals run)
scheduler.add_job(job_short_book, "cron", day_of_week="sun", hour=4,
                  id="short_book", replace_existing=True)
```

### Env vars:
```python
SHORT_BOOK_ENABLED: bool = True
SHORT_BOOK_TOP_N: int = 10
SHORT_BOOK_RISK_BUDGET_PCT: float = 0.20   # total portfolio % allocated to shorts
SHORT_MIN_MARKET_CAP: float = 500_000_000  # min market cap for short eligibility
ANALYST_SHORT_ENABLED: bool = True
```

## Tests

**File**: `services/api/tests/test_short_book.py`

Tests to write:
1. `test_screener_short_mode_inverts_quality` — seed screen_results with high-quality and low-quality stocks → short mode returns low-quality stocks first
2. `test_screener_short_mode_beneish_flagged_scores_higher` — seed forensic_signals with beneish_flag=True for one symbol → that symbol ranks higher in short screen
3. `test_screener_short_mode_excludes_small_cap` — symbol with market_cap < 500M → excluded from short candidates
4. `test_screener_short_mode_requires_min_market_cap` — all candidates above min market cap threshold
5. `test_generate_short_ideas_empty_candidates` — no eligible short candidates → count=0, no crash
6. `test_short_recommendation_action_is_sell` — generated short rec → action='SELL', is_short=True
7. `test_short_book_disabled` — SHORT_BOOK_ENABLED=False → skipped=True
8. `test_short_ideas_endpoint_returns_200` — mock generate_short_ideas → endpoint returns 200 with result

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_short_book.py -v

# Manual smoke test (no LLM call needed for screener step):
PYTHONPATH=. python -c "
from app.engines.screener import run_hybrid_screener_configurable
shorts = run_hybrid_screener_configurable(region='us', top_n=5, screener_mode='short')
for s in shorts:
    print(s['symbol'], 'score:', s.get('score_total'), 'beneish:', s.get('beneish_flag'))
"
```
Expected: `screener_mode='short'` returns stocks with deteriorating fundamentals / forensic red flags
at the top. Actions in recommendations are 'SELL'.
