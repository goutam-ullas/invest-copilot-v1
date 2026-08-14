# Launch Plan — Real Users

_Last updated: 2026-08-03_

## P0 — Must fix before any real user

| # | Item | Status | Effort |
|---|---|---|---|
| 1 | Run analyst pipeline with FMP data and verify non-NEUTRAL ideas | Consensus refresh triggered, need to verify | 1 hour |
| 2 | Plaid production access | Currently sandbox — real users can't connect brokerages | Apply (1-2 week approval) |
| 3 | CSV upload works end-to-end (upload → parse → positions → research) | Needs testing | 2 hours |
| 4 | "Not financial advice" disclaimer on every research output + terms | Missing | 1 hour |
| 5 | Stripe checkout completes a real payment flow | Needs testing | 2 hours |
| 6 | Trial activation message shows in wrong card (Broker Connections instead of Plan & Billing) | Known bug | 30 min |

## P1 — Should fix before inviting users

| # | Item | Status | Effort |
|---|---|---|---|
| 7 | Onboarding flow (sign up → guided portfolio upload/connect) | Missing | 1-2 days |
| 8 | Empty states (new user with 0 holdings sees useful content, not errors) | Needs audit | 1 day |
| 9 | Transactional emails (welcome, trial ending reminder, weekly digest) | Missing — need email provider (Resend/SendGrid) | 1-2 days |
| 10 | Error pages (API failures show friendly messages, not raw JSON) | Missing | 1 day |
| 11 | Mobile responsiveness (3-column layout breaks on phone) | Partial (MobileTabBar exists) | 1-2 days |
| 12 | Per-user rate limiting (prevent one user exhausting LLM budget) | Missing | 1 day |
| 13 | Data freshness monitoring (alert if scheduler jobs fail silently) | Missing | 1 day |

## P2 — Should fix before marketing/growth

| # | Item | Status | Effort |
|---|---|---|---|
| 14 | SEO basics (sitemap.xml, robots.txt, OG images for social sharing) | Missing | Half day |
| 15 | Analytics (Mixpanel/PostHog/GA — activation, retention, conversion) | Missing | Half day |
| 16 | Custom domain (currently web-inky-tau-12.vercel.app → dawo.ai or similar) | Need domain + DNS | 1 hour |
| 17 | Social proof (testimonials, user count) | None yet | Ongoing |
| 18 | Demo mode (explore without signing up — preview sample portfolio) | Missing | 1-2 days |

## Recommended Sequence

```
Week 1: P0 items (verify data, test CSV, add disclaimer, fix trial bug)
         Apply for Plaid production access (starts 1-2 week clock)
         Buy domain, point DNS

Week 2: P1 items (onboarding, empty states, error handling, mobile)
         Set up email provider + transactional emails
         Set up analytics (PostHog — free tier)

Week 3: Plaid production approved → enable real broker connections
         P2 items (SEO, demo mode)
         Invite 5-10 beta users (friends/family)

Week 4: Gather feedback, fix bugs, iterate
         Open to public with landing page + "Get started free"
```

## Critical Path

The single most important thing: verify the analyst pipeline produces quality ideas with real FMP forward estimates. Everything else is fixable, but if the core research output is still mostly NEUTRAL or wrong, users won't stick around.

## Strategy Lab Launch Gate

Strategy Lab is a later, demand-gated extension of the core portfolio product. It must not be bundled into broad launch messaging as a backtesting or performance product.

1. Complete the [adversarial review](strategy_lab_adversarial_review.md) and [product plan](strategy_lab_plan.md).
2. Run a concierge fit-and-failure workflow with 10-15 target users using existing portfolio strategy, stress, Monte Carlo, historical replay, workspace, and forward-tracking primitives.
3. Add versioned strategy definitions, run manifests, evidence states, cost assumptions, and immutable run history before exposing self-serve results.
4. Obtain counsel review of the interactive workflow, disclosures, performance communications, data retention, and jurisdictional scope.
5. Invite a small private-beta cohort only after reproducibility, calculation, evidence-comprehension, compute-cost, and permission tests pass.

The public launch bar is repeated decision value and clear understanding of hypothetical results, not a headline backtest return.
