# Pricing Rationale — Sprint 2
_Author: Business role. Date: 2026-03-15. Updated: 2026-03-15 (pricing revision)._

---

## Investor: $15/month (was $29)

### Why $15?

**The Netflix parity argument works literally at $15.**
- Netflix Standard: $15.49/month
- Invest Copilot Investor: $15/month
- Headline copy: "Institutional-grade equity research for less than your Netflix subscription" is *factually true*.

At $29, the Netflix comparison required hedging ("almost as cheap as"). At $15, it's clean.

**Acquisition-first pricing strategy.**
The Investor tier is the primary acquisition vehicle. Lower price → lower friction for trial → more users → more data for eval improvement → better product → stronger retention at higher tiers.

Expected unit economics:
- CAC target: ≤$30 (2 months of revenue)
- LTV at 12-month retention: $180 (Investor), $948 (Pro)
- Blended at 70/30 mix: $180 × 0.7 + $948 × 0.3 = $411 LTV
- LTV/CAC > 10x at target retention — healthy

**Trial converts better at lower price.**
14-day free trial + no credit card required. The $15 price removes the "is it worth it?" hesitation at trial-to-paid conversion.

**Upsell path to Pro is still 5x.**
Investor → Pro is $15 → $79 (5.3x). The gap is large enough to justify a meaningful pro tier upgrade pitch: forward model, debate agent, attribution, short book.

---

## Pro: $79/month (unchanged)

### Why $79?

**Bloomberg Terminal comparison anchors the value.**
Bloomberg Terminal: $2,083/month ($25,000/year). Invest Copilot Pro: $79/month.
"Same data quality, 1/30th the cost" is the anchor. Even without the anchor, $79 feels modest vs $25k.

**CapIQ / FactSet comparable.**
CapIQ Professional: $15,000+/year. Invest Copilot Pro: $948/year.
For a serious individual investor or freelance analyst, $79/month is a rounding error vs the incumbents.

**$79 is the "serious investor" signal price.**
Below $50 feels like a toy. Above $100 requires employer reimbursement thinking. $79 is the sweet spot: serious but personal-budget-friendly.

**Pro → Fund Manager upsell is 3.8x.**
$79 → $299 is a meaningful step up, justified by team + client-facing features (not just more signals).

---

## Fund Manager: $299/month (new, waitlist only for now)

### Why $299?

**Replaces 1 Bloomberg Terminal seat with 5 seats.**
Bloomberg: $2,083/month for 1 seat. Invest Copilot Fund Manager: $299/month for 5 seats ($60/seat).
Instant, provable ROI for any manager currently paying for Bloomberg.

**Unit economics for the manager.**
AUM of $10M with 0.75% management fee = $75,000 gross annual revenue. At $299/month ($3,588/year), Invest Copilot Fund Manager is 4.8% of gross revenue. That's a rational business expense, not a discretionary purchase.

At $50M AUM, it's <1% of gross revenue — trivially justified.

**Design partner price: $199/month (founding pricing).**
First 25 design partners get $199/month locked for life. This creates urgency ("founding pricing ends when we GA") and rewards early adopters.

**Competitive position.**
| Tool | Monthly cost | Seats | Target user |
|---|---|---|---|
| Bloomberg Terminal | $2,083/seat | 1 | All professionals |
| FactSet | ~$1,250/seat | 1 | Analysts, PMs |
| Koyfin Pro | $59/seat | 1 | Individual investors |
| Invest Copilot Fund Mgr | $299 | 5 | Boutique RIA / emerging fund |

We're 10x cheaper than FactSet per seat and add AI synthesis that none of the incumbents offer.

---

## Annual Discount: 20% (~2 free months)

### Why 20%?

**2 months free is the clearest way to frame it.**
"Pay for 10 months, get 12" is more compelling than "save 16.7%". The 20% discount rounds to exactly 2 free months.

Monthly → Annual conversion reduces churn dramatically. Annual users have 3-4x the LTV of monthly users.

**Annual pricing ladder:**
- Investor: $15/mo → $12/mo annual ($144/year, saves $36)
- Pro: $79/mo → $63/mo annual ($756/year, saves $192)
- Fund Manager: $299/mo → $239/mo annual ($2,868/year, saves $720)

The annual Pro discount ($192 saved) is meaningful for the individual — equivalent to getting 2.4 months free, which feels like a gift rather than a minor discount.

---

## What the Pricing Architecture Accomplishes

1. **Removes price as an objection for acquisition** — $19 still reads as accessible; under $20 threshold
2. **Creates a clear upgrade narrative** — Starter → Investor → Pro → Fund Manager each has a distinct user type and use case, not just "more features"
3. **Enables a premium fund manager tier** — $299 positions the product as professional-grade, not a retail toy
4. **Annual plan de-risks churn** — locking in 12-month commitments at ~21% discount improves unit economics substantially

---

## Pricing Revision — 2026-03-15

### Changes from initial Sprint 2 pricing

| Plan | Before | After | Reason |
|---|---|---|---|
| Investor monthly | $15/mo | **$19/mo** | Netflix anchor retired (wrong category); Seeking Alpha ($20/mo) is the right benchmark |
| Investor annual | $12/mo ($144/yr) | **$15/mo ($180/yr)** | Proportional to monthly change |
| Pro monthly | $79/mo | **$49/mo** | 5.3x upgrade gap → 2.6x; closes the dead zone between tiers |
| Pro annual | $63/mo ($756/yr) | **$35/mo ($420/yr)** | Proportional; $420/yr is a compelling annual commitment |

### Why the Netflix comparison was retired

The Netflix comparison ("less than $15.49/month Netflix Standard") was compelling as a marketing hook but anchored the product in the **entertainment subscriptions** mental category. Serious investors — the actual buyers — see $15 and think "consumer app," not "research platform."

At $19, the headline stands on its own: "Institutional-grade equity research for $19/month." No external comparison is needed — the Bloomberg anchor row, feature table, and competitor comparison on the pricing page do the work. The price is simply stated as a fact.

### Why Pro dropped to $49

The $15→$79 Investor→Pro gap (5.3x) was the single largest structural problem. Healthy SaaS upgrade ratios are 2–3x. At 5.3x, Investor users who exhaust the tier's value hit a price cliff with no natural upgrade path. Most churn instead of upgrading.

At $49, the gap is $19→$49 = **2.6x**:
- Within the healthy range
- Above the "toy" psychological threshold ($39+ reads as serious)
- Below Koyfin Pro ($59/mo), winning on price and features
- Bloomberg comparison strengthens: Pro at $49 vs $2,083 = **42x cheaper** (was 26x)

### Revised unit economics

| Plan | Monthly | Annual | LTV at 12mo monthly | LTV at 12mo annual |
|---|---|---|---|---|
| Investor | $19 | $180/yr | $228 | $180 |
| Pro | $49 | $420/yr | $588 | $420 |
| Fund Manager | $299 | $2,880/yr | $3,588 | $2,880 |

Blended at 70/30 Investor/Pro mix (monthly): $228 × 0.7 + $588 × 0.3 = $159.6 + $176.4 = **$336 LTV**
LTV/CAC target (CAC ≤ $30): **11.2x** — healthy

## Strategy Lab Pricing Decision — 2026-08-03

The historical pricing experiments above are retained for context. The current canonical tier map is [`product_tiers.md`](product_tiers.md): Starter plus Pro, with the professional Fund Manager path separately defined.

Strategy Lab does not create a new tier at launch. It is a gated Pro capability whose first pricing test is whether a better portfolio decision and recurring forward review improve activation and retention at the existing subscription. Do not price it from backtest sophistication, number of simulations, or a promise of outperformance. Consider a higher-priced strategy or team tier only after private-beta evidence shows repeated use, stable compute economics, clear collaboration demand, and completed compliance review.
