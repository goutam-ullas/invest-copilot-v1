# B3.c — Tier-1 News Full-Text Subscription Memo

**Date:** 2026-05-28
**Author:** auto-generated decision memo for B3.c subscription evaluation
**Status:** Decision pending

## Question

Should we subscribe to WSJ + FT + Bloomberg.com RSS-with-full-text (or
equivalent) to expose article body text to the Lead Analyst? Plan
estimate: **$50–150/month recurring**.

## What's already captured (live probe, last 30 days)

From `news_articles_raw` on Neon prod:

```
Top 4 T1 financial publishers by domain (last 30 days):
  reuters.com:    145 articles
  wsj.com:         96 articles
  ft.com:          88 articles
  bloomberg.com:   62 articles
  ───────────────────────────────
  T1 total:       391 articles/month  (~13/day)

Total ingested:     15,971 articles/month
T1 share:           2.4% of corpus
```

Coverage comes via three indirect paths today (no subscription):

1. **Yahoo Finance redistribution** — 7,129 articles/month surface T1
   wires (Reuters + Dow Jones syndicates) at headline level.
2. **Polygon Insights** — 278 Motley Fool + 126 Benzinga, occasionally
   carries Bloomberg + WSJ summaries.
3. **GDELT crawl** — picks up T1 URLs as references in other publishers'
   coverage.

So T1 **URLs + headlines are captured** today. What's missing is the
article **body text** behind the paywall.

## What body coverage looks like today

```
Last-30d body_excerpt length:
  Total articles:                  15,971
  Headline-only (<200 chars):       4,477   (28%)
  Short summary (200–500 chars):   10,109   (63%)
  Full text-ish (≥500 chars):       1,385   (8.7%)
```

The 8.7% with ≥500-char excerpts are dominated by PR Newswire +
GlobeNewswire press releases (which are full-text by design — companies
publish them for redistribution). Almost no T1 paid articles cross the
500-char bar.

## What B3.c would unlock

WSJ + FT + Bloomberg.com **with subscription** → full body text on the
~390 monthly T1 articles. Specifically, paid RSS feeds carry full body
in the `<content:encoded>` block, not just `<description>`.

Expected LA impact:
- **Investigative reporting depth.** A WSJ exposé on accounting
  irregularities is materially different from a 200-char headline. The
  LA's `forensic_check` tool can't read what isn't ingested.
- **Forward-looking management commentary.** Bloomberg interviews
  surface CEO/CFO comments NOT in the prepared earnings call — directly
  feeds `assumptions_researcher.py` if/when re-enabled.
- **Cross-firm investigation context.** FT's pharma + energy beats
  consistently break stories 1–2 weeks before mainstream wires.

## What B1.b already closes

The specialist-RSS layer (B1.b, shipped 2026-05-28) provides full body
on **9 specialist publishers** at no extra cost:

```
Specialist feed ingestion (last 30 days, full body):
  stat_news:       27 articles  (pharma scoops)
  fierce_biotech:  25 articles  (FDA + clinical pipeline)
  oil_price:       25 articles  (energy macro)
  fierce_pharma:   24 articles  (drug pricing + M&A)
```

These four working specialist feeds already cover the
**sector-deep investigative reporting** angle for pharma, biotech, and
energy. They're zero recurring cost.

## Cost–benefit comparison

| Path | Cost (recurring) | T1 articles/mo with full body | LA-visible signal lift |
|---|---|---|---|
| **Today (status quo)** | $0 | ~0 (paywall) | URLs + headlines only |
| **B3.c subscription** | $50–150/mo | ~390 | Body text on ~13/day T1 stories |
| **Mercury Parser path** | $0 self-host / $30/mo Mercury cloud | ~150–250 (only non-paywalled URLs) | Body text on freely accessible T1 URLs |
| **Wait for marketaux Pro** | $99/mo + per-call fees | depends on call volume | Selective body fetch on classified-relevant URLs |

Notes:
- **Mercury Parser** (Postlight) is a Readability-style HTML→article-text
  extractor. Runs on the URLs we already have. **Doesn't bypass
  paywalls** — but a portion of WSJ/FT/Bloomberg articles are
  accidentally non-paywalled (corrections, op-eds, press releases),
  recoverable for free.
- **marketaux** is the existing news provider already wired in
  `app/integrations/marketaux.py`. Their Pro tier (or per-call paid
  endpoints) can fetch full text on demand for arbitrary URLs.

## Recommendation

**HOLD the subscription decision for 30 days.** Two cheaper experiments
should run first:

1. **Mercury extractor on existing T1 URLs** (~1 day, $0 marginal). Run
   article-content extraction on the 391 T1 articles/month we already
   index. Find out empirically what fraction are reachable without
   subscription. If ≥30% extracts cleanly, the gap shrinks materially.

2. **Measure LA-cited-evidence-id distribution** on the last 30 days
   of analyses to see whether news ledger tokens (E0xx) are currently
   under-cited relative to their proportional weight. If the LA isn't
   actually citing news even at the headline level, more body text
   doesn't help — investigate the briefing prompt first.

After both experiments, re-cost B3.c against a real measured value
ceiling rather than a hypothetical. The $50–150/mo decision is reversible
either way — it's not blocking anything else in the roadmap.

## If forced to decide now

If the immediate decision were forced: **subscribe Bloomberg.com only**
(usually $35/mo for individual plan, lowest of the three) for a **3-month
trial**, then evaluate. Bloomberg's forward-looking earnings coverage
is the deepest of the three for fundamental analysis, and trial
cancellation is straightforward. Skip WSJ + FT until the Bloomberg trial
shows measurable LA citation lift.

## Decision matrix summary

| State | When to subscribe |
|---|---|
| LA is missing forward signals visible to humans on T1 sites | YES — subscribe |
| LA cites news rarely / cites only headlines today | NO — fix briefing first |
| Mercury experiment recovers >30% of T1 body text for free | NO — defer |
| 30-day audit shows LA could've called >2 specific actionable signals it missed | YES — subscribe |
