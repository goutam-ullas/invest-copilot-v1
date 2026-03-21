# Onyx User Guide

Your AI equity research platform — institutional-grade stock analysis through an intuitive card-based interface with conversational AI support.

---

## Getting Started

1. **Sign up** at the login page.
2. **Upload a portfolio** by dropping a CSV into the chat, or connect a brokerage account (Plaid / Schwab).
3. Your **Portfolio Summary** card appears front and center with holdings, allocation, risk metrics, and actionable insights.
4. Use **tabs, sidebar, and chat** to explore your portfolio, research stocks, and get daily briefs.

---

## The Interface

### Cards (Center Stage)
The main area shows artifact cards — rich, interactive panels for each function:

- **Portfolio Summary**: Total value, P&L, sector breakdown, concentration risk, factor exposure, forensic alerts, performance chart, holdings table with conviction scores
- **Daily Brief**: Market context, portfolio alerts (earnings, thesis changes), top new ideas
- **Stock Research**: Full analysis for any stock (see details below)
- **Portfolio Review**: What needs attention, drift detection, urgency scoring
- **New Money**: Where to deploy new capital based on your goals and risk profile
- **Goals**: Investment goal tracking, retirement planning
- **Action Queue**: Prioritized buy/sell/rebalance recommendations
- **Broker Connect**: Link your brokerage via Plaid or Schwab OAuth

Switch between cards using the **tab bar** (Portfolio | Brief + dynamic tabs) or the **VizPanel** sidebar.

### Chat (Right Drawer)
Ask Alex anything about your portfolio or any stock. Chat is a collapsible right drawer — click the speech bubble icon to expand/collapse.

> "Analyze AAPL" → opens Stock Research card
> "Review my portfolio" → opens Portfolio Review card
> "Where should I invest $10K?" → opens New Money card

### VizPanel (Left Sidebar)
Quick summary of your portfolio: value, P&L, return, today's alerts, and top screener ideas. Click any item to open the relevant card.

### Mobile
Cards go full-width. Use the bottom tab bar to switch between Portfolio, Brief, Review, and Chat.

---

## Stock Research Card

When you research a stock, the card shows:

- **Verdict**: BUY / HOLD / SELL with conviction score (0–100)
- **Thesis**: Multi-sentence narrative grounded in SEC filings
- **Why Now**: Current catalyst driving the recommendation
- **Scenarios**: Bear / Base / Bull with price targets and trigger conditions
- **Bull & Bear Cases**: 3–4 structured arguments each side
- **Scorecard**: Composite, quality, valuation, risk, momentum scores
- **Key Metrics**: Forward P/E, EV/EBITDA, FCF yield, market cap
- **Financial Signals**: 15 quantitative signals with colored indicators
- **SEC Evidence**: Direct quotes from filings with context
- **Forensic Health**: Beneish M-score, Piotroski F-score, accruals ratio
- **Monitoring**: What would invalidate the thesis, what to watch next

---

## Understanding the Research

**Conviction (0–100)**: How confident the system is. 70+ is high, 45–70 is moderate, below 45 is preliminary.

**Evidence grade**: How much filing data supports the analysis. A = rich evidence, C = limited data.

**Signals**: Each stock is scored on 15 dimensions — revenue trend, cash generation, balance sheet health, insider activity, short interest, and more. Green = positive, amber = mixed, red = negative.

**Scenarios**: Bear/Base/Bull cases with probability weights and specific price targets. Each scenario includes a trigger condition explaining what would cause it.

**Forensic checks**: Beneish M-score flags potential earnings manipulation. Piotroski F-score measures financial strength. Both are computed from SEC XBRL filings.

---

## Important Notes

- Onyx is research software, not personalized financial advice.
- All analysis is grounded in SEC filings and market data, but outputs are informational.
- Combine with your own judgment. Past signals do not guarantee future results.
- For informational purposes only. Consult a qualified financial advisor before making investment decisions.
