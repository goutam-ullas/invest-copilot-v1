# Ideal Customer Profile (ICP)
_Owned by: Strategy (Role 01). Last updated: 2026-03-14._
_Read by: UX (to design for the right user), Business (to position correctly)._

---

## Primary ICP: "The Global Self-Directed Professional"

### Demographics
- **Age**: 35–55
- **Profession**: Technology, finance, medicine, law, consulting, entrepreneurship, or a senior corporate role — high earner, intellectually curious
- **Location**: Global. Initial English-language coverage prioritizes the US, Canada, UK, EU, Australia, and internationally mobile professionals.
- **Gender**: 70% male (by market data; product is gender-neutral)

### Portfolio Profile
- **Size**: $100k–$5M, primarily self-managed
- **Brokerage**: One or more local or global brokers, stock-plan custodians, and retirement accounts
- **Composition**: Individual equities, ETFs, employer equity, cash, and sometimes private-company exposure across multiple currencies
- **Activity**: Long-only, fundamental, buy-and-hold oriented (1–5 year horizon)
- **Self-description**: "I'm not a trader. I try to own great businesses for the long term."

### Time & Attention
- 2–5 hours/week on investing research
- Reads earnings transcripts occasionally; skims Seeking Alpha
- Follows 3–5 financial Twitter/X accounts
- Subscribed to 1–2 newsletters (Morning Brew, Stratechery, etc.)
- **Key tension**: wants to be informed but doesn't want investing to become a second job

### Current Tool Stack (and what's wrong with each)
| Tool | What they use it for | Why it's not enough |
|---|---|---|
| Seeking Alpha | Articles, community ratings | Opinion-based, inconsistent quality, too much noise |
| CNBC / Bloomberg TV | Market news | Entertainment, not research |
| Broker research (Fidelity/Schwab) | Consensus ratings | Generic, conflicted, no synthesis |
| Company IR pages | 10-K, earnings transcripts | Raw data — no synthesis, time-consuming |
| ChatGPT | Ad hoc questions | No portfolio context, no memory, no data |

### The Pain (What Keeps Them Up At Night)
- "I made a gut call on [stock] and it went 30% against me. I should have dug deeper."
- "I don't have a framework — I just read articles and hope I'm making the right call."
- "I outperform for a year, then give it all back. There's no discipline."
- "I don't know what I don't know about my own holdings, especially across accounts and currencies."
- "By the time I read the 10-K, the thesis has already played out."

### The Dream (What They Would Pay For)
> "Show me which portfolio decisions deserve attention, let me examine the evidence and compare the paths,
> and bring me back when something changes. I want institutional-quality reasoning without handing over
> control of the decision."

### Willingness to Pay
- $29/mo without hesitation if they believe it will help them
- $79/mo if they're serious investors or have had a painful investing mistake
- Annual billing preferred if there's a meaningful discount

### Behavioural Signals (How to Identify in the Wild)
- Has $100k–$5M invested across one or more accounts
- Holds meaningful individual-stock, employer-equity, or correlated thematic exposure
- Has a recurring trigger such as a vest, relocation, tax-residency change, inheritance, liquidity event, or annual portfolio review
- Follows $TSLA, $NVDA, $AAPL, $MSFT on social media
- Has read at least one 10-K or earnings transcript voluntarily
- Uses spreadsheets to track their portfolio
- Has opinions about analysts and research quality ("Seeking Alpha is noisy")

---

## Secondary ICP: "The Boutique Fund Manager"

_Elevated from secondary to active ICP for H2. Target: 5 design partner accounts by end of H2._

### Who They Are
- Founder of a boutique fund or emerging RIA, 20–50 client accounts
- Recently left a large bank, wirehouse, or hedge fund to go independent
- Manages $10M–$200M in AUM; stock-picker, not quant
- Probably already using the Pro individual tier — knows the product, wants more

### Pain
- Bloomberg Terminal is $25k/year per seat — the #1 cost at every small fund
- Research process is manual: read 10-Ks, write their own thesis in Word, repeat for each client
- No systematic framework → inconsistent decisions across client portfolios
- Client reporting takes 2 days per quarter (manual data pulls, Excel models)
- Can't hire a junior analyst because the economics don't work below $500M AUM

### Dream
- AI analyst team that never sleeps, works across all client portfolios simultaneously
- Client-ready research output they can share without rewriting (white-label)
- Systematic conviction framework so every decision has a documented thesis
- One dashboard to see all client portfolios scored against their strategy

### Willingness to Pay
- $299/mo without hesitation if it saves 10 hours/week of research time
- $599/mo if it replaces even 1 Bloomberg seat ($2k/mo) — instant ROI
- Annual contract preferred if they can expense it (which they can: operating cost)

### Acquisition Path
1. Individual Pro users who mention "I manage client money" in feedback → proactive outreach
2. Twitter/LinkedIn: fund manager communities (emerging managers, ex-buyside)
3. Referral from individual ICPs who have RIA friends
4. NOT: cold outbound, trade shows, enterprise sales — too slow for this stage

### When to Serve This ICP
- **Now**: Use Pro plan — it already works for them
- **H2**: Launch Fund Manager plan ($299/mo) with team seats + client portfolios + white-label
- **H3**: Scale plan ($599/mo) + compliance features + Verified Fund badge
- **H4**: Investment network — investors can allocate to Verified Funds (needs regulatory work)

---

## Anti-ICP (Do NOT Target)

### Passive Index Investors
- Buys SPY/VTI and never individual stocks
- **Reason**: Our product is about individual stock research — no value for them
- **Signal**: "I just buy index funds, I don't pick stocks"

### Day Traders
- Holds positions for hours or days, focuses on price action and volume
- **Reason**: Our product is fundamental research for long-term investing, not chart patterns
- **Signal**: "What's your stop loss recommendation?" / "Do you have a scanner?"

### Institutional Players
- Hedge funds, large asset managers, bank research desks
- **Reason**: Different sales motion, compliance requirements, not a self-serve product
- **Signal**: AUM > $1B, multiple Bloomberg seats, internal research team

### Crypto-First Investors
- Primary focus is BTC/ETH/altcoins
- **Reason**: Different market structure, no SEC filings, no earnings — our entire engine is equity-specific
- **Signal**: "Can you analyse SOL?" / "What about DeFi protocols?"

---

## Acquisition Channels (Ranked by Expected CAC)

| Rank | Channel | CAC Estimate | Notes |
|---|---|---|---|
| 1 | Founder's own network | ~$0 | Highest trust — do this first |
| 2 | Twitter/X (investing community) | $10–$30 | $AAPL, $NVDA threads, "I built this" posts |
| 3 | Hacker News / Product Hunt | $5–$20 | Tech-adjacent investors — exact ICP |
| 4 | Substack / newsletter ads | $30–$80 | Investing newsletters — high intent |
| 5 | Reddit (r/investing, r/financialindependence) | $15–$40 | High volume but noisy; must be authentic |
| 6 | SEO / content (long-tail) | $5–$20 (long-term) | "AAPL stock analysis AI" — takes 6–12 months |
| 7 | Paid social (Meta/Google) | $50–$150 | Expensive; only after product-market fit |

---

## Messaging That Resonates vs. Falls Flat

### Messages That Resonate
1. **"The same research your fund manager uses — at 1% of the cost."**
   → Anchors on Bloomberg/institutional quality; makes the price feel trivial
2. **"Know when your thesis changes — before it hits the price."**
   → Speaks to the fear of being last to know; thesis monitoring is our differentiation
3. **"One bad trade costs more than a year of Pro."**
   → Reframes pricing as insurance, not cost

### Messages That Fall Flat
1. **"AI-powered investing"** → Too generic; every fintech says this now
2. **"Beat the market"** → Sounds like a trading newsletter; triggers skepticism
3. **"Easy to use"** → Our ICP is sophisticated; they don't want "easy", they want "right"
4. **"Join thousands of investors"** → We don't have thousands yet; it sounds fake

---

## Customer Journey to First Value

```
Discovery (finds us via Twitter/HN/referral)
    ↓
Landing page → "Institutional-grade equity research. Built for your portfolio."
    ↓ [30 seconds]
Demo mode (AAPL analysis, no login required)
    ↓ [sees real conviction score + thesis + signals]
Signup (email/Google — 30 seconds)
    ↓
Onboarding (3 steps: connect portfolio OR upload CSV OR enter stocks manually)
    ↓ [2 minutes]
AHA MOMENT: sees their OWN portfolio scored with conviction alignment
    ↓
"This is interesting — what does it say about my NVDA position?"
    ↓ [reads thesis, sees forensic flag, checks trade plan]
"This is valuable — I need to upgrade to see the full trade plan and monitor my stocks"
    ↓
Upgrade to Investor ($29/mo or 14-day trial)
```

**Critical insight**: The aha moment requires their own portfolio data. Everything before that is
appetizer. The product becomes irreplaceable the moment it knows their holdings.
