# Task 7A: Debate Agent

## Objective
Replace single-pass LLM thesis synthesis with an explicit 3-role pipeline: bull advocate →
bear advocate → adjudicator. Each call has a distinct adversarial role, reducing anchoring bias
and producing more balanced assessments. Bull and bear analysts see the same evidence but are
system-prompted to argue opposite sides; the adjudicator weighs both and delivers a verdict.

## Prerequisites
- Task 3B (thesis_manager) recommended — debate output feeds into thesis creation/update.
- Task 1B (forensic_signals) recommended — forensic flags strengthen bear case.
- Task 1A (consensus_engine) recommended — consensus data used in both cases.

## Context Files — Read These First
1. `CLAUDE.md`
2. `services/api/app/engines/analyst_modules/evidence.py` — read the `analyze_narrative_and_facts()`
   function fully. This is the function that gets replaced for active_coverage symbols.
3. `services/api/app/integrations/openai_llm.py` — read fully. Understand the LLM call pattern,
   temperature settings, response parsing, error handling.
4. `services/api/app/engines/analyst.py` — search for where `analyze_narrative_and_facts` is called.
   Understand what inputs it receives and what output shape is expected downstream.

## No Migration Needed
Debate output is stored via existing `analyst_rankings` table and `thesis_updates` table.
Debate metadata (bull_score, bear_score, adjudication) stored in the `metadata_json` field
of `analyst_rankings` if it exists, otherwise in `checklist_json`.

## Engine

**File**: `services/api/app/engines/debate_agent.py`

### LLM Call Pattern
Follow the exact pattern from `openai_llm.py` — do not call OpenAI directly. Use the existing
`call_llm(messages, temperature, max_tokens)` wrapper (or whatever the current function name is
in openai_llm.py — check the file).

Each of the 3 calls is independent. They are NOT parallelized — sequential ordering is required
so the bear analyst can see the bull case and the adjudicator can see both.

### Functions to implement:

**`argue_bull_case(symbol: str, evidence_context: str, facts_context: str, model: str | None = None) -> dict`**
LLM call with system prompt:
```
You are a buy-side equity analyst arguing the bull case for {symbol}.
Your job: make the strongest possible investment thesis using the provided evidence.
Focus on: growth opportunities, competitive advantages, margin expansion potential,
valuation support, and near-term catalysts.
Be specific. Use numbers from the evidence. Do not hedge.
```

User message: evidence_context + facts_context.

Output JSON schema:
```json
{
  "narrative": "2-3 sentence bull thesis",
  "key_arguments": [
    "Specific argument with supporting data point",
    "..."
  ],
  "conviction_score": 78,
  "target_upside_pct": 0.35,
  "key_risks_acknowledged": ["one honest risk the bull must concede"]
}
```

Parse with `json.loads()`. On parse failure: return `{"narrative": raw_text, "key_arguments": [], "conviction_score": 60}`.

**`argue_bear_case(symbol: str, evidence_context: str, facts_context: str, bull_case: dict, model: str | None = None) -> dict`**
LLM call with system prompt:
```
You are a short-seller analyst arguing the bear case for {symbol}.
You have reviewed the bull case but your job is to find the strongest counter-arguments.
Focus on: earnings risk to consensus, forensic accounting concerns, competitive threats,
valuation richness, overoptimistic assumptions in the bull case, and downside catalysts.
Be specific. Use numbers. Challenge every bull assumption you can.
```

User message: evidence_context + facts_context + f"\n\nBull case to rebut:\n{json.dumps(bull_case)}"

Output JSON schema:
```json
{
  "narrative": "2-3 sentence bear thesis",
  "key_risks": [
    "Specific risk with supporting data point",
    "..."
  ],
  "conviction_score": 55,
  "downside_target_pct": -0.25,
  "bull_arguments_rebutted": ["which bull argument is weakest and why"]
}
```

**`adjudicate(symbol: str, bull_case: dict, bear_case: dict, evidence_context: str, model: str | None = None) -> dict`**
LLM call with system prompt:
```
You are an investment committee chair reviewing a bull/bear debate on {symbol}.
Your job: make a balanced, final investment assessment.
Weigh the strength of both arguments against the evidence.
You are not obligated to side with either — the truth may lie in between.
Output a clear recommendation with your reasoning.
```

User message: evidence_context + f"\n\nBull case:\n{json.dumps(bull_case)}\n\nBear case:\n{json.dumps(bear_case)}"

Output JSON schema:
```json
{
  "net_view": "BUY",
  "conviction": 68,
  "net_thesis": "2-3 sentence balanced assessment",
  "key_disagreements": ["where bull and bear differ most"],
  "probability_bull": 0.62,
  "why_bull_wins": "explanation if BUY/HOLD",
  "why_bear_wins": null,
  "action": "BUY",
  "target_upside_pct": 0.22,
  "primary_risk": "the one risk that most threatens the thesis"
}
```

**`run_debate(symbol: str, evidence_context: str, facts_context: str, model: str | None = None) -> dict`**
Orchestrate all three calls. Return a merged dict compatible with existing
`analyze_narrative_and_facts()` return shape.

Steps:
1. `bull = argue_bull_case(symbol, evidence_context, facts_context, model)`
2. `bear = argue_bear_case(symbol, evidence_context, facts_context, bull, model)`
3. `adjudication = adjudicate(symbol, bull, bear, evidence_context, model)`
4. Merge into output compatible with existing analyst output:
   ```python
   return {
     # Fields expected by existing analyst pipeline:
     "analyst_view": adjudication.get("net_view", "HOLD"),
     "conviction": adjudication.get("conviction", 60),
     "upside_pct": adjudication.get("target_upside_pct", 0.10),
     "primary_risk": adjudication.get("primary_risk", ""),
     "net_thesis": adjudication.get("net_thesis", ""),
     "action": adjudication.get("action", "HOLD"),
     # Debate-specific metadata:
     "debate": {
       "bull": bull,
       "bear": bear,
       "adjudication": adjudication,
       "probability_bull": adjudication.get("probability_bull", 0.5),
     }
   }
   ```

**`is_debate_eligible(symbol: str, coverage_tier: str | None) -> bool`**
Returns True if ANALYST_USE_DEBATE is enabled AND coverage_tier == 'active_coverage'.
Quick guard to avoid 3x LLM cost for non-coverage symbols.

### Env vars:
```python
ANALYST_USE_DEBATE: bool = True      # debate enabled globally
DEBATE_ACTIVE_COVERAGE_ONLY: bool = True  # only for active_coverage tier
DEBATE_MODEL: str = ""               # override model for debate (empty = use default)
```

## Integration

### engines/analyst_modules/evidence.py — Replace for active_coverage
Find `analyze_narrative_and_facts()`. Add debate path BEFORE existing single-pass call:

```python
from ..debate_agent import run_debate, is_debate_eligible

ANALYST_USE_DEBATE = os.getenv("ANALYST_USE_DEBATE", "1").lower() in ("1", "true", "yes")

# In analyze_narrative_and_facts() (or wherever LLM synthesis happens):
coverage_tier = context.get("coverage_tier")
if ANALYST_USE_DEBATE and is_debate_eligible(symbol, coverage_tier):
    try:
        debate_result = run_debate(
            symbol=symbol,
            evidence_context=evidence_context,
            facts_context=facts_context,
        )
        # Merge debate output with existing result structure
        result["debate"] = debate_result.get("debate")
        result["net_thesis"] = debate_result.get("net_thesis")
        # Override conviction and view with adjudicated values
        if debate_result.get("conviction"):
            result["conviction"] = debate_result["conviction"]
        if debate_result.get("analyst_view"):
            result["analyst_view"] = debate_result["analyst_view"]
        log.info("debate_agent: used for %s (prob_bull=%.2f)", symbol,
                 debate_result.get("debate", {}).get("probability_bull", 0.5))
    except Exception as e:
        log.warning("debate_agent failed for %s: %s — using single-pass", symbol, e)
        # Fall through to existing single-pass synthesis
```

Keep the existing `analyze_narrative_and_facts()` call unchanged as fallback.

### analyst.py — Store Debate Metadata
After analyst_rankings is written, if debate metadata present in result:
```python
if result.get("debate"):
    # Store debate in metadata_json field of analyst_rankings if available
    # (check if the column exists before writing)
    log.debug("debate metadata stored for %s", symbol)
```

## Tests

**File**: `services/api/tests/test_debate_agent.py`

Tests to write (mock LLM calls with monkeypatch):
1. `test_argue_bull_case_returns_dict` — mock LLM → returns dict with narrative and conviction_score
2. `test_argue_bear_case_includes_bull_rebuttal` — bear call receives bull case in prompt (check via monkeypatch capture)
3. `test_adjudicate_returns_valid_view` — mock LLM → net_view in ('BUY', 'HOLD', 'SELL')
4. `test_run_debate_full_pipeline` — mock all 3 LLM calls → merged dict has analyst_view, conviction, debate key
5. `test_run_debate_bull_parse_failure` — mock LLM returns invalid JSON → graceful fallback, no crash
6. `test_is_debate_eligible_active_coverage` — active_coverage tier → True when enabled
7. `test_is_debate_eligible_watching` — watching tier → False (active_coverage_only=True)
8. `test_debate_disabled` — ANALYST_USE_DEBATE=False → falls through to single-pass, debate not called

Use `monkeypatch.setattr("app.engines.debate_agent.call_llm", mock_fn)` where `call_llm`
is the actual function name from openai_llm.py (check the import).

## Verification

```bash
cd services/api
./scripts/test_local.sh tests/test_debate_agent.py -v

# Smoke test (requires LLM API key):
PYTHONPATH=. python -c "
from app.engines.debate_agent import run_debate
result = run_debate(
    symbol='AAPL',
    evidence_context='Revenue: 400B. Growing 6% YoY. Strong FCF. High P/E at 30x.',
    facts_context='iPhone market share stable. Services growing 15%. No major competitive threat near term.',
)
print('View:', result['analyst_view'])
print('Conviction:', result['conviction'])
print('Prob bull:', result['debate']['probability_bull'])
print('Net thesis:', result['net_thesis'][:100])
"
```
Expected: 3 LLM calls made, `analyst_view` in ('BUY','HOLD','SELL'), `probability_bull` is float 0-1.
