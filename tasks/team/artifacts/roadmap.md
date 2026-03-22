# Product Roadmap

_Owned by: Strategy. Last updated: 2026-03-14._

---

## Long-Term Vision (North Star)

> A two-sided platform: individual investors and boutique fund managers both use institutional-grade
> AI research. Investors grow their own portfolios **or** invest into funds managed by professionals
> on the platform. Fund managers raise capital from the investor network. The research engine is
> the trust layer that connects both sides.

**Three layers — built sequentially, not simultaneously:**
1. **Research Tool** (now): Individual investors + fund managers as power users of the same product
2. **Fund Manager OS** (6–12 months): Team seats, client portfolios, white-label reports, LP reporting
3. **Investment Network** (18+ months): Verified fund managers raise from investors on-platform — requires regulatory groundwork (FCA/SEC); do not build until legal framework is in place

---

## Horizon 1: Launch Readiness (Now → 4 weeks)
Goal: Get first 50 paying users. Every user who signs up must have an "aha moment" in their first session.

### Must-Have Before First 50 Users
- [x] Auth + onboarding flow
- [x] Pricing page
- [x] Password reset
- [x] Terms of Service
- [x] In-app feedback mechanism
- [x] Analyst runs daily (not weekly)
- [x] Startup bootstrap (data appears for new users automatically)
- [x] **CSV portfolio upload** — instant gratification without broker OAuth
- [x] **Live demo mode** — 1 stock analysed without login (AAPL)
- [x] **Conviction accuracy baseline** — measure our north star metric
- [x] **Data freshness monitor** — know when data is stale before users do

### Quality Gates Before Wider Launch
- Conviction accuracy ≥ 50% (buy calls beating S&P over 90 days)
- Data freshness ≥ 90% (analyst_rankings < 25h old)
- Zero P0 bugs for 7 consecutive days
- 3 beta users complete full onboarding and send unsolicited positive feedback

---

## Horizon 2: Product-Market Fit (4–12 weeks)
Goal: 200 paid subscribers across individuals + first 5 fund manager accounts.

### Individual: Core Loop Improvements
- Morning brief: personalised daily email digest
- Earnings countdown: alert 3 days before earnings for owned stocks
- Thesis update notifications: push when analyst changes view on a holding
- Portfolio comparison: how does your portfolio score vs similar investors?

### Fund Manager Plan (Layer 2 — start here)
- **Fund Manager plan ($299/mo)**: 5-seat team, manage up to 50 client portfolios
- White-label PDF research reports (firm branding, client-ready)
- Client portfolio view: see all client holdings scored by conviction, one dashboard
- LP/client summary: one-page portfolio health report per client (exportable)
- Onboard 3 boutique RIAs or emerging fund managers as design partners
- _Trigger for next phase_: 10+ fund manager accounts asking "how do I get more investors?"

### Research Quality
- Alternative consensus data source (Finnhub 403 is blocking this)
- 13F institutional holdings tracker
- Earnings whisper model (beat probability score)
- Macro overlay: rate sensitivity, sector rotation

### Business
- Upgrade flow: smooth, value-led prompts when hitting tier limits
- Social proof: first testimonials on pricing page

---

## Horizon 3: Category Leadership (3–9 months)
Goal: 2,000 paid subscribers. 50+ fund manager accounts. Press coverage.

### Individual Platform
- API access (Pro tier)
- CSV export of research reports
- Watchlist sharing (research-sharing, not tips-sharing — careful)

### Fund Manager OS (mature Layer 2)
- 20-seat team plan ($599/mo)
- Compliance-friendly audit trail (FCA/SEC record-keeping requirements)
- Multi-strategy support: long-only, long/short, sector-specialist
- Verified Fund badge: public profile for fund managers who pass quality threshold
- Investor-facing fund pages: performance, strategy, thesis examples (read-only, no solicitation)

### Research
- Alternative data pipeline (satellite, job postings, app downloads)
- Custom sector models (deep expertise in tech, healthcare, energy)
- Adversarial debate agent (fully scored bull vs bear)

### Business
- Partnership with brokers (refer users, receive data)
- Begin regulatory consultation (FCA/SEC) for investment network (Layer 3)
- Embedded research widget for fintech apps (API revenue)

---

## Horizon 4: Investment Network (18+ months — Layer 3)
Goal: Fund managers raise capital from the investor network. Platform takes a distribution fee.

> **Do not build any of this until**: (a) 50+ verified fund managers on platform, (b) regulatory
> framework confirmed with lawyers (FCA authorisation or SEC exemptions), (c) custody/settlement
> partner identified.

- Fund pages go live (currently read-only → become invest-able for accredited investors)
- Investor → Fund flow: accredited investor commits capital to a verified fund manager
- Revenue model: platform fee on AUM raised (0.25–0.50%) or per-commitment fee
- Network effect: more fund managers → more investor choice → more investors → more fund managers

---

## What We Are NOT Building
(Deliberate non-goals that keep us focused)
- Day trading tools (technical analysis, charts, alerts)
- Crypto (different market structure, different users)
- Automated execution / robo-advisor (regulatory complexity, liability)
- Generic financial news (there is enough of this)
- Social network / forums (tips sharing, not thesis sharing)
- Investment network features before regulatory framework is in place
