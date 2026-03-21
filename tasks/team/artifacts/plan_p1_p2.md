# P1 + P2 Implementation Plan — Product Vision Alignment

_Created: 2026-03-21_
_Context: Gap analysis against Product 1-Pager_

---

## P1 — UX Alignment (Code Changes)

### P1.1: Daily Pulse Card Refactor
**Priority**: P1 | **Effort**: Small (1 session) | **Risk**: Low

**Problem**: DailyBriefCard shows "Top Ideas" (stock picks) and is framed as a daily news brief. The 1-pager says "Not the goal: market recap, daily news brief, stock tips." But a daily pulse IS wanted — it's an anxiety reducer, not an anxiety inducer.

**Design**: The Daily Pulse has three layers:

1. **Portfolio Status** (always present, always first): "Your portfolio looks stable — nothing needs attention today." Or "1 item needs attention" → link to Review. This is the anxiety reducer. Most days it's green.
2. **Portfolio-Relevant Events** (threshold-triggered): Earnings for held stocks, thesis conviction changes, forensic flags, goal progress. Only surfaces when something actually changed for a holding you own.
3. **Market Context That Matters** (filtered, see P2.6): Sector/macro moves that intersect with user's actual exposure. NOT a market recap. Example: "Semiconductor sector down 8% this week — you have 22% exposure via NVDA + SMH." Only when a market event could change a decision.

**Changes**:

**Frontend** (`apps/web/src/components/artifacts/DailyBriefCard.tsx`):
- [ ] Remove the "Top Ideas" section (stock picks contradict non-goals)
- [ ] Rename card header from "Daily Brief" to "Daily Pulse"
- [ ] Reorder sections: Portfolio Status (always first) → Portfolio Events (if any) → Market Context (if any, powered by P2.6) → Upcoming Events (earnings only for held stocks)
- [ ] Default state: "Your portfolio looks stable. Nothing needs attention today." (green checkmark) — this should feel reassuring, not empty
- [ ] Remove any generic "market context" framing

**Frontend** (`apps/web/src/components/layout/CardStage.tsx`):
- [ ] Update permanent tab label from "Brief" to "Pulse"

**Frontend** (`apps/web/src/components/layout/MobileTabBar.tsx`):
- [ ] Update tab label from "Brief" to "Pulse"

**Backend** (Layer 1+2 already work — `advisor_insights.py` has `portfolio_all_clear`, `portfolio_pulse`, `earnings_upcoming`, `thesis_updated`, `forensic_flag`, `conviction_change`, `goal_behind`. Layer 3 requires P2.6.)

**Verification**: Card should lead with reassuring status. No stock tips. Market context only when portfolio-relevant.

---

### P1.2: Portfolio Summary Card Simplification
**Priority**: P1 | **Effort**: Medium (1-2 sessions) | **Risk**: Medium (moving existing sections)

**Problem**: PortfolioSummaryCard is 1,120 lines with 8+ dense sections (health metrics, X-ray, performance chart, quick wins, holdings, factor profile, risk snapshot, forensic alerts). This is dashboard bloat — violates "1 summary, 3-5 findings, 1-3 actions" and "reduce cognitive load."

**Changes**:

**Frontend** (`apps/web/src/components/artifacts/PortfolioSummaryCard.tsx`):
- [ ] Create a **Summary View** (default) showing:
  - Portfolio value + P&L + return (1-line header)
  - 3-5 key facts: top holding, biggest sector, concentration level (HHI label), # positions, coverage %
  - Risk flags (max 3, highest severity only) with one-line explanations
  - "Review your portfolio" CTA → opens PortfolioReviewCard
  - "Where should new money go?" CTA → opens ContributionCard
- [ ] Move everything else behind an **"Advanced Details"** toggle/accordion:
  - Performance chart (TWR/MWR)
  - Full sector/geography/theme breakdown
  - Factor profile
  - Risk snapshot (Sharpe, beta, alpha)
  - Full holdings table
  - Forensic alerts detail
- [ ] Keep Quick Wins section visible (it's action-oriented)

**Alternative approach** (simpler): Add a "collapsed" default that shows the header + risk flags + quick wins, with "Show full portfolio details" expand button.

**Verification**: Default view should fit in one viewport without scrolling. User can drill into details on demand.

---

## P2 — Engine Improvements (Sprint 4+)

### P2.1: Overlap-Aware New-Money Allocator
**Priority**: P2 | **Effort**: Small (1 session) | **Risk**: Low

**Problem**: `portfolio_new_money.py` reads overlap data but doesn't factor it into allocation scoring. If user holds VTI+VOO (90% overlap), allocator doesn't say "stop contributing to VOO, redirect to VTI."

**Changes**:

**Backend** (`services/api/app/engines/portfolio_new_money.py`):
- [ ] Read `compute_portfolio_overlap()` pairwise results
- [ ] If high-overlap pairs detected (>70%), add a "consolidate DCA" opportunity:
  - category: "Consolidate Redundant Holdings"
  - rationale: "You hold {fund_a} and {fund_b} with {overlap_pct}% overlap. Redirecting contributions to {lower_er_fund} saves fees and simplifies."
  - impact: "Reduces redundancy, same exposure, lower cost"
  - suggested_vehicle: the lower-expense-ratio fund of the pair
- [ ] Impact score for consolidation: `overlap_pct * 0.5` (moderate priority)
- [ ] Guard with `NEW_MONEY_OVERLAP_AWARE_ENABLED` env var (default: true)

**Tests** (`services/api/tests/test_portfolio_new_money.py`):
- [ ] Test: overlap pair detected → consolidation allocation appears
- [ ] Test: no overlap → no consolidation allocation
- [ ] Test: feature disabled → no consolidation

---

### P2.2: Post-Contribution Impact Preview
**Priority**: P2 | **Effort**: Small (1 session) | **Risk**: Low

**Problem**: `portfolio_new_money.py` returns `hhi_before` but `hhi_after` is always 0. User can't see before/after impact of their contribution.

**Changes**:

**Backend** (`services/api/app/engines/portfolio_new_money.py`):
- [ ] After computing allocations, simulate post-contribution portfolio:
  - Add allocation amounts to existing position values (or create new positions for new vehicles)
  - Recompute HHI, top-sector weight, top-position weight
- [ ] Return in summary:
  - `hhi_after`: projected HHI post-contribution
  - `top_sector_weight_after`: projected top sector % post-contribution
  - `concentration_change`: "HHI drops from 2,800 to 2,200 (High → Moderate)"

**Frontend** (`apps/web/src/components/artifacts/ContributionCard.tsx`):
- [ ] Show before/after comparison in summary section:
  - "Concentration: 2,800 → 2,200 (High → Moderate)" with green arrow
  - "Top sector: Tech 42% → 36%" with green arrow

---

### P2.3: Portfolio-Specific Allocation Rationales
**Priority**: P2 | **Effort**: Small (1 session) | **Risk**: Low

**Problem**: Allocation rationales are generic ("Reduce concentration") instead of portfolio-specific ("Your 35% tech weight via QQQ+AAPL+MSFT means adding VTI dilutes tech from 35% to 28%").

**Changes**:

**Backend** (`services/api/app/engines/portfolio_new_money.py`):
- [ ] Enrich `rationale` field with portfolio context:
  - For concentration dilution: include current HHI, top holdings that drive it
  - For missing sector: include current sector gap vs S&P reference weight
  - For underweight sector: include current % vs reference %, projected % after contribution
  - For international: include current US % and projected US % after
- [ ] Enrich `impact` field with projected numbers:
  - "Adds {sector} exposure at {new_pct}%, reducing tech from {current}% to {projected}%"

**Tests**: Update existing tests to verify rationale strings contain portfolio-specific data (symbol names, percentages).

---

### P2.4: Target Allocation Model
**Priority**: P2 | **Effort**: Medium (2 sessions) | **Risk**: Low (additive, new table)

**Problem**: Drift detection relies on goal-implied bond/equity targets. There's no way for users to set explicit allocation targets (e.g., "60/40 stocks/bonds" or "max 10% per sector").

**Changes**:

**Migration** (`services/api/app/migrations/versions/`):
- [ ] New table `user_allocation_targets`:
  ```
  id, user_id, target_type (asset_class | sector | position),
  target_key (e.g., "Equities", "Technology", "AAPL"),
  target_pct, tolerance_pct (default 5),
  created_at, updated_at
  ```

**Backend** (`services/api/app/engines/allocation_targets.py`):
- [ ] `set_allocation_target(user_id, target_type, target_key, target_pct, tolerance_pct)`
- [ ] `get_allocation_targets(user_id)` → list of targets
- [ ] `compute_drift(user_id)` → compares current weights from xray against targets, returns drift items with severity based on tolerance

**Backend** (`services/api/app/engines/portfolio_review.py`):
- [ ] If user has allocation targets, use those for drift detection instead of goal-implied targets
- [ ] Drift items include: target %, current %, delta, severity, suggested action

**Route** (`services/api/app/routes/engines.py`):
- [ ] `GET /engines/allocation-targets/{user_id}` → list targets
- [ ] `POST /engines/allocation-targets/{user_id}` → set/update target
- [ ] `DELETE /engines/allocation-targets/{user_id}/{target_id}` → remove target

**Frontend** (future sprint):
- [ ] Settings page section for allocation targets
- [ ] Or inline in PortfolioSummaryCard: "Set target" next to each sector/asset class weight

---

### P2.5: Stock Research Repositioning
**Priority**: P2 | **Effort**: Small (1 session) | **Risk**: Low (UX framing only)

**Problem**: Stock research is positioned as a standalone feature ("Analyze AAPL") rather than supporting portfolio decisions ("understand what you hold").

**Changes**:

**Frontend** (`apps/web/src/components/chat/ChatInput.tsx`):
- [ ] Change quick action from "Analyze a holding" to "Research a holding" (minor framing)
- [ ] Consider removing it from quick actions entirely (users can always type in chat)

**Frontend** (`apps/web/src/components/artifacts/PortfolioSummaryCard.tsx`):
- [ ] Holdings table: make symbol names clickable → opens StockResearchCard for that symbol
- [ ] This positions research as "drill into a holding" rather than "pick a stock"

**Frontend** (`apps/web/src/components/chat/EmptyState.tsx`):
- [ ] Update suggestion pills to lead with portfolio actions:
  - "Review my portfolio" (first)
  - "Where should I invest $10K?" (second)
  - "What needs attention?" (third)
  - Remove "Analyze AAPL" as a default suggestion

---

### P2.6: Portfolio-Relevant Market Context Engine
**Priority**: P2 | **Effort**: Medium (1-2 sessions) | **Risk**: Low (additive new insight type)

**Problem**: Daily Pulse Layer 3 doesn't exist yet. Users want to know when market events matter to *their* portfolio — but not get a generic market recap. The filter: does this market event intersect with this user's holdings in a way that could change a decision?

**Design**: This is NOT a news feed. It's a portfolio-aware filter that checks daily market moves against the user's actual exposure, and only surfaces an insight when the intersection is decision-relevant.

**Triggers** (checked daily, portfolio-specific):
- Sector the user is exposed to moves >3% in a week (e.g., "Semiconductors down 8% — you have 22% exposure")
- A held stock moves >10% in a day without an earnings event (unusual move)
- Interest rate change >25bps when user has 0% bond allocation and a near-term goal
- A sector the user is heavily overweight (>30%) underperforms SPY by >5% over 30 days (sector headwind)
- A sector the user has 0% exposure to outperforms SPY by >5% over 30 days (missed tailwind / opportunity)

**What stays out** (non-goals):
- Generic "S&P up 0.3%" market recap
- Top movers feed
- News headlines
- Macro commentary that doesn't connect to holdings
- Any market context for sectors/stocks the user has zero exposure to AND no plausible interest in

**Changes**:

**Backend** (`services/api/app/engines/market_context.py` — new file):
- [ ] `compute_market_context(user_id)` → returns list of context items
- [ ] Each context item:
  ```python
  {
      "type": "sector_move" | "unusual_move" | "rate_change" | "sector_headwind" | "sector_tailwind",
      "headline": str,      # 1-line: "Semiconductors down 8% this week"
      "relevance": str,     # "You have 22% exposure via NVDA, SMH, AVGO"
      "implication": str,   # "Your portfolio lost ~1.8% from this sector alone"
      "action_hint": str,   # "No action needed if thesis unchanged" or "Review concentration"
      "urgency": "normal",  # Almost always normal — context, not alerts
      "symbols": [str],     # User's held symbols in this sector
      "data": dict          # sector_return, user_exposure_pct, etc.
  }
  ```
- [ ] Reads: `portfolio_positions`, `portfolio_xray` (sector weights), `market_price_daily` (sector ETF proxies: XLK, XLV, XLF, etc.), `investment_goals` (for rate change relevance)
- [ ] Max 2 context items per day (only most relevant)
- [ ] Guard with `MARKET_CONTEXT_ENABLED` env var (default: true)

**Backend** (`services/api/app/engines/advisor_insights.py`):
- [ ] Add new insight type: `market_context`
- [ ] Call `compute_market_context(user_id)` during daily insight generation
- [ ] Market context insights inserted with urgency="normal", after portfolio_pulse and portfolio events
- [ ] Dedup by (type, sector/symbol) — don't repeat same sector move two days in a row

**Backend** (`services/api/app/workers/scheduler.py`):
- [ ] Market context data refresh: daily after market close (sector ETF returns computed from `market_price_daily`)
- [ ] Or computed on-demand inside `generate_proactive_insights()` (simpler, no separate job)

**Frontend** (`apps/web/src/components/artifacts/DailyBriefCard.tsx`):
- [ ] New section between Portfolio Events and Upcoming Events: "Market Context"
- [ ] Each item shows: headline (bold) + relevance (your exposure) + implication + action hint
- [ ] Muted styling — context, not alerts. Gray/blue tones, not red/yellow
- [ ] Section hidden entirely when no context items exist (most days)

**Tests** (`services/api/tests/test_market_context.py`):
- [ ] Test: user has 25% tech, tech drops 5% in week → sector_move insight generated
- [ ] Test: user has 0% healthcare, healthcare drops 5% → NO insight generated
- [ ] Test: user has near-term goal, 0% bonds, rates up 25bps → rate_change insight
- [ ] Test: max 2 items enforced
- [ ] Test: feature disabled → no insights
- [ ] Test: same sector move doesn't repeat next day

**Sector ETF proxies** (for return computation):
| Sector | Proxy ETF |
|--------|-----------|
| Technology | XLK |
| Healthcare | XLV |
| Financials | XLF |
| Consumer Discretionary | XLY |
| Industrials | XLI |
| Energy | XLE |
| Utilities | XLU |
| Materials | XLB |
| Real Estate | XLRE |
| Communication Services | XLC |
| Consumer Staples | XLP |
| Broad Market | SPY |
| Bonds | AGG |

---

## Implementation Order

```
Sprint 4 (Data Quality):
  P2.1 (Overlap-aware allocator)    — backend, small
  P2.2 (Impact preview)             — backend + frontend, small
  P2.3 (Specific rationales)        — backend, small

Sprint 4 or standalone PR:
  P1.1 (Daily Pulse refactor)       — frontend, small (Layer 1+2 work now, Layer 3 after P2.6)

Sprint 5:
  P2.6 (Market context engine)      — backend + frontend, medium (enables Daily Pulse Layer 3)
  P2.4 (Target allocation)          — backend, medium

Sprint 6 (Polish for Pilot):
  P1.2 (Portfolio Summary simplify) — frontend, medium
  P2.5 (Research repositioning)     — frontend, small
  P1.1 Layer 3 integration          — wire P2.6 market context into Daily Pulse card
```

## Dependencies

- P1.1 Layers 1+2 → no dependencies (already built in advisor_insights.py)
- P1.1 Layer 3 → depends on P2.6 (market context engine)
- P1.2 → no dependencies (frontend only)
- P2.1 → depends on `portfolio_overlap.py` (already built)
- P2.2 → benefits from P2.1 (overlap data enriches impact preview)
- P2.3 → no dependencies
- P2.4 → self-contained (new migration + engine + route)
- P2.5 → no dependencies (UX only)
- P2.6 → depends on `market_price_daily` table (already populated), `portfolio_xray` (already built)
