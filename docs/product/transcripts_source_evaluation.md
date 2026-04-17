# Earnings Call Transcripts — Source Evaluation

**Date:** 2026-04-17
**Author:** Claude (with web research)
**Status:** Decision pending — recommendation at bottom

## Why we need this

The Lead Analyst assumption pipeline is substantially backward-looking (see Item 1A Risk Factors PR for the companion half of the fix). Earnings-call transcripts — specifically the prepared-remarks forward guidance and the Q&A section where analysts press management on secular theses — are the single richest forward-looking text signal we're missing today.

Today we have **zero transcript infrastructure**: no provider endpoint configured, no ingestion engine, no table. Adding it lands (a) forward guidance quantification (revenue/margin/capex direction as quarterly deltas), (b) management narrative on secular shifts (AI spend, autonomy, regulatory), (c) confidence/hedging signals (how many "I don't knows" per call), and (d) topic-diff across calls (what's new this quarter vs last).

## Use case sizing

- **Coverage:** 97 eligible symbols (US equities).
- **Volume:** ~4 calls/symbol/year = ~32 calls/month steady-state, with seasonal bursts around earnings windows.
- **Haiku extraction cost:** ~$0.01/transcript × 32/mo = **~$0.30/mo in LLM costs** for the extraction engine itself.
- **Latency tolerance:** 24–48 hours after the call is acceptable. We don't need real-time — event-driven reanalysis already re-runs Lead Analyst on earnings and will pick up the transcript on the next pass.
- **History:** last 4 quarters (1 year) is enough to support "raised_topics" diffs and hedging-trend analysis. Deep history is nice-to-have but not required.
- **Quality bar:** speaker-tagged is strongly preferred (so Q&A analyst vs. management is machine-separable). Raw full-text with basic HTML structure is acceptable fallback.

## Options surveyed

| # | Source | Monthly cost | Coverage | Rate limit | Speaker tags | Notes |
|---|---|---|---|---|---|---|
| 1 | **API Ninjas** Developer | **$39** | 8,000+ companies (global, US-biased), history from 2005 | 100k calls/mo, no rate limiting | Yes (Q&A separated) | Cheapest viable, REST API, explicit "commercial use" + "data caching" in ToS |
| 2 | **Alpha Vantage Premium** (cheapest tier) | $49.99 | US broad coverage, fetches via Alpha Intelligence™ endpoints | 75 req/min | Partial | We already use Alpha Vantage as fallback — no new provider integration needed |
| 3 | **FMP Ultimate** | $149 (step up from $22 Starter) = **+$127 delta** | 8,000+ US companies + international ADRs, 5-year history minimum | 3,000 calls/min | Yes | Best ecosystem fit (already using FMP Starter); Ultimate also unlocks global coverage + 13F + 1-min intraday + ETF holdings |
| 4 | **Finnhub** transcripts | Opaque pricing, estimated ~$80–120/mo (no public tier for transcripts in search) | Global | Unknown | Yes | Already using Finnhub free as fallback; would need a new paid subscription |
| 5 | **Seeking Alpha Premium** | $20/mo | US | — | Yes | **Web-only, no API.** Scraping is against ToS. ✗ Not viable for production. |
| 6 | **AlphaSense / Tegus / FactSet** | Enterprise (est. $10k+/yr) | Global, all asset classes | — | Yes, with search | Overkill for our scale; revisit at enterprise tier |
| 7 | **Direct IR-page scraping** | $0 + engineering time | Variable per issuer | N/A | No (PDF/HTML only) | 97 different IR pages × 4 quarters = 388 scrapers/year to maintain. High operational tax. ✗ |

## Cost-to-value tests

- **At $40/mo (API Ninjas):** cheap enough that the forward-signal lift only needs to be modestly positive to justify. Easy yes.
- **At $150/mo (FMP Ultimate):** needs a clearer alpha case. Buys the whole ecosystem upgrade (13F, 1-min intraday, ETF holdings) — if those are roadmap items, the marginal cost of transcripts is effectively zero once we bundle. If we just need transcripts, overpriced for the use case.
- **At $500+/mo (enterprise):** not justified until we have 500+ paying users and an explicit institutional-grade roadmap.

## Recommendation

**Start with API Ninjas Developer at $39/mo.**

Why:
- Cheapest viable option. Value threshold is low enough that this is a ~3-month trial with minimal downside.
- Commercial use + data caching in ToS — we can store transcripts in our own DB for later LLM re-extraction (important; we may iterate the extraction prompt and don't want to re-pay per call).
- 100k calls/mo is ~3,000× our required volume — headroom for backfill history on day one.
- Clean REST API, JSON output with speaker tags.
- No vendor lock-in — if quality disappoints, migrating to FMP Ultimate is a provider-swap, not a rewrite.

**Escalate to FMP Ultimate ($149/mo) when at least 2 of these are true:**
1. We want 13F institutional flow data (Ultimate unlocks it).
2. We want 1-min intraday pricing (currently 15-min via Polygon).
3. We want ETF holdings for deeper X-Ray.
4. API Ninjas quality disappoints (garbled speaker tags, missing symbols, stale data).

The escalation is meaningful — Ultimate bundles 4 datasets for an effective ~$30/dataset — but only if we actually want those datasets. If transcripts are the sole motivator, API Ninjas wins on economics.

**Decision needed from user:**
- [ ] Approve API Ninjas Developer at $39/mo → proceed with PR #4 implementation
- [ ] Upgrade to FMP Ultimate at $149/mo → proceed with PR #4 against FMP endpoint
- [ ] Defer — revisit transcripts after observing the Item 1A pipeline's impact for 4+ weeks

## Implementation scope (PR #4) — once source is approved

~1 week end-to-end, same flag-gating pattern as the Item 1A pipeline.

1. **Provider module** `services/api/app/providers/{api_ninjas|fmp}.py` — `get_earnings_transcripts(symbol, n_quarters=4)` with rate limiting + retry + on-disk cache keyed by `(symbol, quarter)` since transcripts don't change post-release.
2. **Migration** `v20260_0103_earnings_transcript_signals.py` — new table:
   ```
   earnings_transcript_signals (
     symbol, quarter, call_date,
     forward_guidance: JSON  # revenue_guide_direction, margin_guide, capex_guide
     qna_concerns: JSON[]    # analyst concerns + response quality
     secular_narrative: JSON[]  # management's forward themes with quotes
     confidence_signals: JSON  # hedging language count, "I don't know" count
     raised_topics: JSON[]   # new vs prior-call topic diff
     model_version: 'transcript_v1'
   )
   ```
3. **NLP engine** `transcript_extraction.py` — Haiku prompt pulls the 5 structured fields. Mirrors `risk_factors_engine.py` structure.
4. **Researcher integration** — add latest `forward_guidance` + `secular_narrative` to `assumptions_researcher._gather_context`. Feed into prompt with rules:
   - `guidance_direction=lowered` → mechanical −100 bps off base growth (extends the existing filing_sentiment rule).
   - `secular_narrative` items tagged as headwind → apply same risk-factor severity rules.
5. **Adversarial integration** — pass `raised_topics` to the bear challenger as "topics analysts are pressing management on" — valuable signal for what the market is worried about.
6. **Scheduler job** `job_transcripts_refresh` — hooked into the earnings calendar, fires 24h after reported earnings (one symbol at a time).
7. **Flag gate:** `TRANSCRIPTS_ENABLED=1`. Default off until the source is paid for.
8. **Tests** — 12+ unit tests covering the 5 output fields, string-encoded JSON tolerance, flag-off no-op, scheduler wiring.

## Sources

- [API Ninjas Pricing](https://api-ninjas.com/pricing) — $39/mo Developer tier
- [API Ninjas Earnings Call Transcript API](https://api-ninjas.com/api/earningscalltranscript) — coverage + endpoint docs
- [FMP Pricing Plans (via FindMyMoat 2026 review)](https://www.findmymoat.com/tools/financial-modeling-prep-fmp) — Ultimate $149/mo confirmed
- [FMP Earnings Transcripts Dataset](https://site.financialmodelingprep.com/datasets/earnings-call-transcripts) — feature description
- [Alpha Vantage Premium](https://www.alphavantage.co/premium/) — tier pricing
- [Seeking Alpha Transcripts](https://seekingalpha.com/earnings/earnings-call-transcripts) — web-only, no API
- [Koyfin — Top Earnings Call Transcript Platforms 2026](https://www.koyfin.com/blog/top-earnings-call-transcripts-platforms/) — comparative landscape
