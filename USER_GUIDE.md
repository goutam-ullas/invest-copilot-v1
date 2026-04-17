# Dawo User Guide

Portfolio intelligence for self-directed investors — shows what you actually own, flags what needs attention, and helps you allocate new money more intelligently.

---

## Getting Started

1. **Sign up** at the login page.
2. **Upload a portfolio** by dropping a CSV into the chat, or connect a brokerage account (Plaid / Schwab).
3. Your **Portfolio Summary** card appears front and center with holdings, allocation, risk metrics, and actionable insights.
4. Use **tabs and sidebar** to navigate between portfolio views. Use **chat** for follow-up questions.

---

## The Interface

### Cards (Center Stage)
The main area shows cards — each focused on one decision or one question:

- **Portfolio Summary**: What you own — total value, sector breakdown, concentration, true exposure, risk flags, forensic alerts
- **Portfolio Review**: What needs attention — attention items with severity/urgency, recommended actions with tradeoffs, "all clear" when nothing needs action
- **New Money**: Where new contributions should go — asset-class allocation, rationale, impact, tradeoffs, assumptions
- **Action Queue**: What to do next — prioritized actions (contribute / rebalance / monitor / leave as is), Done/Skip tracking
- **Daily Pulse**: Your daily check-in — portfolio status ("all clear" or items needing attention), portfolio-relevant events (earnings, thesis changes, forensic flags), and market context that matters to your specific holdings
- **Goals**: Investment goal tracking, progress toward targets, monthly contribution needs
- **Stock Research**: Deep analysis for any stock (supports portfolio decisions, not standalone picks)
- **Broker Connect**: Link your brokerage via Plaid or Schwab OAuth

Switch between cards using the **tab bar** (Portfolio | Brief + dynamic tabs) or the **VizPanel** sidebar.

### Chat (Right Drawer)
Chat with Dawo is a collapsible right drawer — a power-user tool for follow-up questions, deeper analysis, or anything the cards don't cover. Click the speech bubble icon to expand/collapse.

> "Review my portfolio" → opens Portfolio Review card
> "Where should I invest $10K?" → opens New Money card
> "Analyze AAPL" → opens Stock Research card

### VizPanel (Left Sidebar)
Quick summary of your portfolio: value, P&L, return, today's alerts. Click any item to open the relevant card.

### Mobile
Cards go full-width. Use the bottom tab bar to switch between Portfolio, Brief, Review, and Chat.

---

## Understanding the Output

### Portfolio Review
The review answers three questions:
1. **What you own** — summary of holdings, accounts, top positions, sector tilt
2. **What needs attention** — attention items ranked by severity (high/medium/low) and urgency (act now / monitor / when convenient)
3. **What to consider** — 1-3 recommended actions, contribution-first when possible

Each attention item explains:
- **Why it's flagged** — what the system detected
- **Why it matters** — the risk or opportunity
- **If you act** — what improves
- **If you don't** — what stays at risk
- **Assumptions** — what this analysis assumes about your situation

### New Money Allocator
Enter an amount and get 3-5 allocation suggestions by asset class or sector. Each shows:
- **Rationale** — why this allocation helps your portfolio
- **Impact** — what changes in your exposure
- **Tradeoff** — what you give up
- **Suggested vehicle** — ETF or fund category (not individual stock picks)

### Daily Pulse
Your daily portfolio check-in — designed to reduce anxiety, not increase it. Three layers:

1. **Portfolio Status** (always present): "Your portfolio looks stable — nothing needs attention today." Or: "1 item needs attention" with a link to Review. This is the anxiety reducer. Most days it's green.
2. **Portfolio-Relevant Events** (when they exist): Things that matter to your holdings — AAPL reports earnings Thursday (you hold 15%), your MSFT thesis conviction dropped, a forensic flag appeared on a holding, a goal is falling behind. Threshold-triggered, not a feed.
3. **Market Context That Matters** (filtered): Sector or macro moves that intersect with your actual exposure — "Semiconductor sector down 8% this week, you have 22% exposure via NVDA + SMH." Only surfaces when a market event could change a decision about your portfolio. Not a market recap, not top movers, not news headlines.

### Stock Research
When you research a stock, the card shows a verdict (POSITIVE / NEUTRAL / NEGATIVE), conviction score (0–100), thesis, DCF + comps + stress scenarios, 15 quantitative signals, SEC evidence, forensic health, and monitoring triggers. This supports portfolio decisions — understanding what you hold and whether attention is needed.

---

## Plans

Dawo has two plans:

### Starter (Free)
- Portfolio upload (CSV or broker connect), holdings, P&L, sectors, concentration flags
- 1 stock research per day (verdict + 3 signals)
- 3 AI chat messages per day
- Top 3 daily stock ideas
- Your top holding gets deep coverage automatically (thesis, forward model, scorecard)
- Pro-only features are visible but locked — you'll see blurred previews and upgrade prompts showing what's available

### Pro ($19/mo, 14-day free trial)
- Unlimited stock research with full 15-signal depth
- Unlimited AI chat with portfolio-aware context
- All daily ideas with conviction scores
- Full portfolio review, new-money allocator, action queue
- Risk analytics (VaR, correlation, factor exposure)
- Deep coverage on all major holdings (thesis updates, forward models, catalysts, scorecard)
- Management sentiment, sell-side consensus, forensic checks

---

## Important Notes

- Dawo is portfolio analysis software, not personalized financial advice.
- All analysis is grounded in SEC filings and market data, but outputs are informational.
- Recommendations prefer contribution-based fixes over selling when possible.
- "No action needed" is a valid and common recommendation.
- Combine with your own judgment. Past signals do not guarantee future results.
- For informational purposes only. Consult a qualified financial advisor before making investment decisions.
