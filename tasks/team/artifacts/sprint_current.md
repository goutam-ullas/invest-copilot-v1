# Sprint 2 — Engagement, Conversion & Quality
_Sprint dates: 2026-03-29 → 2026-04-12_
_Owned by: Strategy. Written by Role 01._

---

## Sprint Goal
Make the product commercially launchable and defensibly high-quality.
Three pillars: (1) Stripe billing + plan gating — users can pay and tiers are enforced,
(2) conviction accuracy ≥ 60% — we can credibly claim institutional-grade quality,
(3) human-grade chat + guided UX — first-session aha moment for a non-technical investor.

**Pricing change in this sprint:** Investor drops $29 → $15/mo ("less than Netflix").
Fund Manager plan designed + waitlist page built, backend deferred.

---

## [UX] Task 1: Pricing Page Redesign
**Priority**: P0
**Depends on**: Business Task 1 (copy)
**Description**: Overhaul pricing page with new prices, new messaging, and Fund Manager waitlist.

**Acceptance criteria**:
- [ ] Investor plan shows $15/mo ($12/mo annual)
- [ ] New headline: "Institutional-grade equity research for less than your Netflix subscription"
- [ ] Value anchor row: "Bloomberg Terminal: $2,083/mo | Invest Copilot Pro: $79/mo"
- [ ] "Best value" badge on Investor card
- [ ] Fund Manager card ($299/mo) — greyed, "Join the waitlist" CTA, lists 5 key features
- [ ] "Who is this for?" section — individual investor card + fund manager card with distinct copy
- [ ] Competitor table updated to reflect $15 Investor pricing
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 2: UpgradeGate Component + 5 Upgrade Trigger Modals
**Priority**: P0
**Depends on**: Backend Task 1-4 (billing plan endpoint)
**Description**: Create reusable `<UpgradeGate>` component wrapping all tier-gated features.
When a user lacks the required tier, they see a value-led upgrade modal instead of the feature.

**Acceptance criteria**:
- [ ] `UpgradeGate` component in `apps/web/src/app/components/UpgradeGate.tsx`
- [ ] Props: `feature`, `requiredTier`, `children`
- [ ] 5 upgrade triggers wired:
  1. Active coverage → Investor upgrade modal
  2. Forward model / DCF → Pro upgrade modal
  3. Debate agent → Pro upgrade modal
  4. Chat message limit (5th message, Starter) → Investor upgrade modal
  5. Trade plan / rebalance → Investor upgrade modal
- [ ] Each modal: feature description, value prop, CTA ("Start 14-day free trial" or "Upgrade to Pro")
- [ ] Starter users see the gate; Investor/Pro users pass through
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 3: Settings Page — Plan & Billing Section
**Priority**: P0
**Depends on**: Backend Task 1-3 (billing/plan endpoint)
**Description**: Add billing/plan information to the settings drawer.

**Acceptance criteria**:
- [ ] "Plan & Billing" section at top of settings drawer
- [ ] Shows: current plan badge (Starter / Investor / Pro), status (active / trialing)
- [ ] Trial state: "Trial expires in N days — add payment to continue" with countdown
- [ ] "Upgrade plan" CTA → opens Stripe checkout
- [ ] "Manage billing" link → Stripe customer portal
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 4: Chat Streaming (SSE → Progressive Token Render)
**Priority**: P0
**Depends on**: Backend Task 5 (SSE endpoint)
**Description**: Replace the current "wait 15-30s for full response" chat with token-by-token
streaming so the advisor feels like a live conversation.

**Acceptance criteria**:
- [ ] Chat input calls new `GET /advisor/stream` SSE endpoint
- [ ] Tokens render progressively as they arrive (not all at once)
- [ ] "Thinking..." typing indicator before first token appears
- [ ] Method chips render after stream completes
- [ ] Error state: if stream fails, show retry button
- [ ] Works in both portfolio chat and stock panel chat
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 5: Onboarding — Plan Selection + Portfolio Preview
**Priority**: P1
**Description**: Add a plan picker step to onboarding and a portfolio preview after CSV/broker connect.

**Acceptance criteria**:
- [ ] Step 0 (new first step): 3 plan cards — Starter, Investor (pre-selected, "Most popular"), Pro
- [ ] Investor card shows "14-day free trial, no credit card required"
- [ ] Selected plan stored in localStorage; trial activated on Step 3 completion
- [ ] After Step 2 (portfolio connect): show portfolio preview card with mock conviction alignment
- [ ] "Go to dashboard →" button creates the aha moment
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 6: Conviction Score Visual + Plain-English Tooltips
**Priority**: P1
**Description**: Replace bare conviction % numbers with a labelled bar and add plain-English
tooltips to every piece of jargon in the dashboard.

**Acceptance criteria**:
- [ ] Conviction bar: `[████████░░] 72  HIGH CONVICTION  BUY` (labels: Low/Moderate/High/Very High)
- [ ] "?" tooltip next to: "Active Coverage", "Factor Exposure", "Beneish M-Score",
  "Piotroski F-Score", "Conviction Score" — each explains in plain English (1 sentence)
- [ ] Tooltip on first hover over conviction score: "Conviction score = how strongly the AI
  recommends this stock, based on 30+ signals. 70+ = high conviction."
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 7: Guided First-Run Experience + Empty States
**Priority**: P1
**Description**: Welcome banner for new users and helpful empty states across all tabs.

**Acceptance criteria**:
- [ ] Welcome banner for first 3 sessions: "Here's what to look at first →" with directional CTA
- [ ] Portfolio empty state: "Upload a CSV or connect your broker to see your portfolio scored"
  with clear upload CTA
- [ ] Earnings empty state: "No earnings this week for your holdings"
- [ ] Trade plan empty state (Starter): upgrade prompt, not blank
- [ ] Today tab: if no holdings, show "Start here" guidance card
- [ ] `npm run build` passes

**Completion note**:

---

## [UX] Task 8: Today Tab — Advisor Brief Card
**Priority**: P1
**Depends on**: Backend Task 14 (advisor insights endpoint)
**Description**: Add an "Advisor Brief" card to the Today tab showing proactive daily insights
from the AI advisor ("Alex").

**Acceptance criteria**:
- [ ] Card appears at top of Today tab when insights are available
- [ ] Shows 2-3 insights: earnings alert, conviction change, forensic flag, thesis update
- [ ] Each insight has: icon, symbol, headline (plain English), 1-sentence detail, action link
- [ ] Empty state: "Alex has no alerts for you today — your portfolio looks stable"
- [ ] Clicking an insight opens the relevant stock panel or tab
- [ ] `npm run build` passes

**Completion note**:

---

## [Backend] Task 1: Migration 0040 — user_subscriptions Table
**Priority**: P0
**Description**: Database foundation for billing. All plan state lives here.

**Acceptance criteria**:
- [ ] Migration file `v20260315_0040_user_subscriptions.py` in `app/migrations/versions/`
- [ ] Table: `user_subscriptions` with columns: id, user_id (UNIQUE), plan_tier, status,
  trial_ends_at, current_period_end, stripe_customer_id, stripe_subscription_id, created_at, updated_at
- [ ] plan_tier default: 'starter'; status default: 'active'
- [ ] Registered in `runner.py` MIGRATIONS list as v0040
- [ ] SQLite + PostgreSQL compatible
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 2: billing.py Engine + config.py Updates
**Priority**: P0
**Depends on**: Task 1
**Description**: Core billing engine with Stripe integration. All plan logic lives here.

**Acceptance criteria**:
- [ ] `app/engines/billing.py` implementing:
  - `get_user_plan(user_id) → dict` — `{tier, status, trial_ends_at, days_remaining, is_trial}`
  - `is_plan_at_least(user_id, required_tier) → bool`
  - `create_trial(user_id, tier, days=14) → dict` — upserts user_subscriptions, no Stripe
  - `create_checkout_session(user_id, tier, success_url, cancel_url) → str` — Stripe Checkout URL
  - `handle_stripe_webhook(event_type, event_data) → dict` — updates user_subscriptions
- [ ] config.py additions: STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, STRIPE_INVESTOR_PRICE_ID,
  STRIPE_PRO_PRICE_ID (all default to "")
- [ ] Graceful degradation: if STRIPE_SECRET_KEY is empty, checkout raises HTTP 503
- [ ] Tests in `tests/test_billing.py`: plan fetch, trial activation, plan gating (12+ tests)
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 3: billing_router — /billing/* Endpoints
**Priority**: P0
**Depends on**: Task 2
**Description**: API surface for billing features.

**Acceptance criteria**:
- [ ] New file `app/routes/billing.py` with router registered in `main.py`
- [ ] `GET /billing/plan` — returns current user plan + trial status
- [ ] `POST /billing/checkout` — body: `{tier, success_url, cancel_url}` → returns `{url}`
- [ ] `POST /billing/webhook` — Stripe webhook (no auth, verifies via stripe-signature header)
- [ ] `POST /billing/trial/activate` — body: `{tier}` → activates 14-day trial
- [ ] `GET /billing/portal` — returns Stripe customer portal URL
- [ ] client.ts additions: `getUserPlan()`, `createCheckoutSession(tier)`, `getBillingPortalUrl()`
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 4: Plan Gating Middleware
**Priority**: P0
**Depends on**: Task 2
**Description**: `require_plan()` FastAPI dependency that blocks routes for users below required tier.

**Acceptance criteria**:
- [ ] `require_plan(min_tier: str)` in `app/core/auth.py` (or new `app/core/plan_gate.py`)
- [ ] Returns HTTP 403 with `{"detail": "upgrade_required", "required_tier": "...", "upgrade_url": "/pricing"}`
- [ ] Plan hierarchy: starter < investor < pro < fund_manager
- [ ] Applied to: `/portfolio/rebalance-plan` (investor+), forward model routes (pro+),
  debate routes (pro+), `/portfolio/factor-exposure` (investor+)
- [ ] Starter user with active trial passes through (trial counts as active plan)
- [ ] Tests cover: correct tier passes, tier below fails, trial user passes
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 5: Advisor Streaming Endpoint (SSE)
**Priority**: P0
**Description**: New `GET /advisor/stream` endpoint that streams Claude responses as Server-Sent Events,
replacing the current single-response endpoint for chat.

**Acceptance criteria**:
- [ ] Endpoint in `app/routes/advisor.py`: `GET /advisor/stream?message=...&session_id=...`
- [ ] Returns `StreamingResponse` with `media_type="text/event-stream"`
- [ ] Each chunk: `data: {"token": "word ", "done": false}\n\n`
- [ ] Final chunk: `data: {"token": "", "done": true, "method_chips": [...]}\n\n`
- [ ] Uses `anthropic.messages.stream()` (Claude streaming API)
- [ ] Persists completed message to `agent_messages` table after stream ends
- [ ] ADVISOR_STREAMING_ENABLED env var (default True); fallback to non-streaming if False
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 6: Advisor "Alex" Persona + Portfolio Context Injection
**Priority**: P0
**Description**: Rewrite the advisor system prompt so it feels like talking to a trusted human
advisor named Alex, and inject the user's live portfolio into every message automatically.

**Acceptance criteria**:
- [ ] New system prompt in `app/engines/analyst_agent.py` (or advisor route):
  - Persona: "You are Alex, a senior equity analyst and personal financial advisor. Speak
    plainly and directly — like a trusted friend who happens to be a Harvard MBA CFA."
  - Rules: no jargon without explanation, always give concrete recommendation, use first person
    ("I think you should..."), max 3 paragraphs, end with one specific action
- [ ] `_build_portfolio_context(user_id)` helper: fetches enriched holdings, formats as
  "Your portfolio: AAPL (conviction 78, BUY, earnings in 3 days), NVDA (conviction 65, HOLD)..."
  including: any forensic flags, recent conviction changes, upcoming earnings
- [ ] Portfolio context prepended to every user message sent to LLM
- [ ] ADVISOR_PORTFOLIO_CONTEXT_ENABLED env var (default True)
- [ ] Prompt before/after comparison documented in completion note
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 7: Conviction Quality — Forensic Cap + Evidence Floor
**Priority**: P1
**Description**: Two targeted improvements to `analyst.py` that should add +8-12% to conviction
accuracy hit rate.

**Acceptance criteria**:
- [ ] Read all of `analyst.py` (5000 LOC) before editing
- [ ] `_apply_conviction_caps()` additions (guarded by ANALYST_FORENSIC_CAP_ENABLED):
  - Beneish M > -2.22 → cap conviction at 50, add "forensic_flag_beneish" to cap_reasons
  - Piotroski F < 4 → cap conviction at 55, add "forensic_flag_piotroski"
  - Beneish < -3.0 AND Piotroski ≥ 7 → +8 bonus ("forensic_quality_bonus")
- [ ] Evidence floor tightened: `evidence_count < 3` → cap 50 (was < 2); `< 5` → cap 60 (was < 3)
- [ ] Tests in `tests/test_conviction_improvements.py`: 5+ tests covering all new caps/bonuses
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 8: Conviction Quality — Sector Momentum + Consensus Disagreement
**Priority**: P1
**Description**: Two more signal calibration improvements to `analyst.py`.

**Acceptance criteria**:
- [ ] Sector momentum penalty (ANALYST_SECTOR_MOMENTUM_PENALTY_ENABLED):
  - In signal assembly: underperforming sector + POSITIVE view → `sector_headwind_penalty = -15`
  - Outperforming sector → `sector_tailwind_bonus = +8`
- [ ] Consensus disagreement penalty (ANALYST_CONSENSUS_DISAGREEMENT_ENABLED):
  - In `finalize_symbol_decision()`: model POSITIVE + street sell/strong_sell → conviction -20
  - model NEGATIVE + street strong_buy/buy → conviction -15
- [ ] env vars added to config.py (default True)
- [ ] Tests extend `tests/test_conviction_improvements.py`
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Backend] Task 9: Migrations 0041-0042 + advisor_insights Engine
**Priority**: P1
**Description**: Proactive advisor insights infrastructure — the engine that generates daily
"Alex flagged something for you" cards.

**Acceptance criteria**:
- [ ] Migration 0041: `signal_weight_overrides` table (signal_name PK, weight_multiplier, enabled, notes)
- [ ] Migration 0042: `user_advisor_insights` table (id, user_id, symbol, insight_type, headline,
  detail, action_label, action_url, urgency, shown_at, created_at)
- [ ] `app/engines/advisor_insights.py`:
  - `generate_proactive_insights(user_id) → list[dict]`
  - Triggers: earnings in ≤3 days for held symbols, conviction change >10pts, forensic flag raised,
    thesis updated in last 24h
  - Max 3 insights per day per user (prioritised by urgency)
  - Returns `{"ok": True, "count": N}`
- [ ] Scheduler job added (daily 06:30 UTC) in `scheduler.py`
- [ ] `GET /advisor/insights` endpoint in `advisor.py` — returns today's insights for user
- [ ] Tests in `tests/test_advisor_insights.py`
- [ ] `./scripts/test_local.sh` passes

**Completion note**:

---

## [Analytics] Task 1: Analytics Plan Document
**Priority**: P0
**Description**: Write the full metrics framework so the team is measuring the right things
from day one. This is the source of truth for what "good" looks like.

**Acceptance criteria**:
- [ ] `tasks/team/artifacts/analytics_plan.md` written
- [ ] Covers all 4 metric tiers from the Analytics role file with data sources + calculations:
  - Tier 1 (North Star): conviction accuracy, DAU/MAU, 7-day retention
  - Tier 2 (Research Quality): data freshness, narrative grounding, pipeline success, signal coverage
  - Tier 3 (Product Health): onboarding completion, portfolio connect rate, stock panel engagement, chat msgs
  - Tier 4 (Business): MRR, trial-to-paid conversion, churn, LTV/CAC
- [ ] Each metric has: definition, data source (which table/endpoint), calculation formula,
  target, current baseline (or "TBD — run on [date]"), alert condition
- [ ] User events tracking: migration for `user_events (user_id, event_type, event_data_json, ts)`
  registered as part of this task (migration 0043 if not already taken)

**Completion note**:

---

## [Analytics] Task 2: Eval Baseline + Post-Improvement Delta
**Priority**: P0
**Description**: Run the eval suite against production before and after the conviction improvements
(Backend Tasks 7-8) to document the actual baseline and delta.

**Acceptance criteria**:
- [ ] Report written: `tasks/team/artifacts/reports/eval_baseline_2026-03-15.md`
- [ ] Report includes: G1-G6 gate status, overall holistic score, conviction accuracy % (current)
- [ ] Post-improvement report: same format, run after Tasks 7-8 deployed
- [ ] Delta documented: "Conviction accuracy: X% → Y% (+Z%)"
- [ ] If G1 < 60% after improvements, root cause documented with next steps

**Completion note**:

---

## [Business] Task 1: Pricing Copy for Both ICPs
**Priority**: P0
**Description**: Write the value prop copy that the UX role will implement in Tasks 1 and 10.

**Acceptance criteria**:
- [ ] `tasks/team/artifacts/ux_specs/UX_001_pricing_copy.md` written with:
  - Individual ICP: headline, subheadline, 3 proof points (specific, not generic)
  - Fund manager ICP: headline, subheadline, 3 proof points with Bloomberg ROI comparison
  - Plan card copy for each tier (1-sentence value prop per plan)
  - "Who is this for?" section copy — individual investor description + fund manager description
  - Fund Manager waitlist copy ("Join 50+ fund managers on the waitlist")

**Completion note**:

---

## [Business] Task 2: Fund Manager Plan Spec + Acquisition Plan
**Priority**: P0
**Description**: Define the Fund Manager plan so precisely that a fund manager reading the pricing
page knows exactly what they'll get — and so the backend team can build it in Sprint 3.

**Acceptance criteria**:
- [ ] `tasks/team/artifacts/ux_specs/UX_002_fund_manager_plan.md` written with:
  - Full feature list for $299/mo (team seats, client portfolios, white-label, shared coverage)
  - What's NOT in Pro that IS in Fund Manager (the differentiating features)
  - "Design partner" offer: 6-month free in exchange for weekly feedback calls
  - Acquisition plan: 5 target channels (ex-buyside, Twitter/LinkedIn, individual Pro users who mention client money, newsletter targeting, cold-email of RIA databases)
  - Definition of "design partner": what we ask of them, what they get
  - Waitlist goal: 25 waitlisted before we start building

**Completion note**:

---

## [Business] Task 3: Pricing Rationale Document
**Priority**: P1
**Description**: Document why we price the way we do — so pricing decisions are defensible
and consistent across all team sessions.

**Acceptance criteria**:
- [ ] `tasks/team/artifacts/pricing_rationale.md` written with:
  - Why $15/mo Investor (Netflix parity, acquisition-first, LTV math at $15 vs $29)
  - Why $79/mo Pro (Bloomberg at 1/300th the cost; power user willingness-to-pay)
  - Why $299/mo Fund Manager (replaces 1 Bloomberg seat = $2,083/mo saved)
  - Annual discount rationale (10 months paid = 12 months access)
  - What would trigger a price change upward (when conviction accuracy > 70% + testimonials)
  - What would NOT trigger a change (churn, seasonality, competitor moves)

**Completion note**:

---

## Cross-Role Requests

### [REQUEST → UX] from Backend
- Streaming endpoint `/advisor/stream` will be available before Task 4 is implemented.
  SSE format: `data: {"token": "...", "done": bool, "method_chips": [...]}\n\n`
- `GET /billing/plan` returns: `{tier, status, is_trial, trial_ends_at, days_remaining}`
  UX should fetch this on app load and store in React state for UpgradeGate checks.
- HTTP 403 from gated endpoints returns: `{"detail": "upgrade_required", "required_tier": "X"}`
  UX can catch this and show UpgradeGate modal automatically.

### [REQUEST → Backend] from UX
- Need `GET /advisor/insights` to return: `[{symbol, insight_type, headline, detail, action_url, urgency}]`
  Urgency values: "high" (red), "medium" (amber), "low" (blue) — for colour-coding in Today tab.

---

## Sprint Definition of Done
- [ ] `npm run build` passes (zero TS errors)
- [ ] `./scripts/test_local.sh` passes (440+ tests + new tests)
- [ ] Stripe test checkout: founder can complete a test payment for Investor plan
- [ ] Trial activates: new signup gets 14-day Investor trial, settings shows countdown
- [ ] Upgrade gate: Starter user clicking "Forward Model" sees upgrade modal, not feature
- [ ] Chat streams: tokens appear progressively, no 15-30s wait
- [ ] Advisor says "I think you should..." — not "Based on the analysis..."
- [ ] Pricing page: $15 Investor, Fund Manager waitlist CTA visible
- [ ] Conviction accuracy G1 ≥ 60% (or delta documented if not yet achievable)
- [ ] Eval holistic score ≥ 80/100
- [ ] Analytics plan written with baselines recorded
- [ ] Fund Manager spec written; waitlist CTA live

## Next Sprint Preview (Sprint 3)
- Build Fund Manager backend (team seats, client portfolio dashboard, white-label PDF)
- Morning brief email (daily digest of portfolio changes)
- Earnings countdown alert (3 days before earnings for held stocks)
- Alternative consensus data source (Finnhub 403 replacement)
- 13F institutional holdings tracker
