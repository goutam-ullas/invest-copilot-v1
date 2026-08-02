# From a disciplined process to an elite Sharpe — what actually has to change

*Strategy memo · 2026-07-31 · companion to `adversarial-review-quant-stack-v1.md`*

> **STATUS 2026-07-31: the inputs to §1's table are now MEASURED, and two were wrong.**
>
> | | assumed here | **measured** |
> |---|---|---|
> | s̄ (admitted pods, ex-duplicate) | 0.35 | **0.40** |
> | ρ (mean pairwise, unconditional) | 0.12 | **0.0095** |
>
> ρ is an order of magnitude lower than assumed, so the formula's ceiling is ~4.1, not 1.01.
> **But the formula does not describe this book.** Realized equal-capital Sharpe is **0.684**
> against a predicted ~1.6, because pod vols span **5.0% (QV) to 30.9% (merger_arb)** and
> equal-*capital* is nowhere near equal-*risk*. Allocation alone already moves **0.684 → 1.661**
> (floored mean-variance) — more than this memo credited it.
>
> Two further corrections that change the argument's motivation, not its direction:
> * ρ = 0.0095 is **selection-biased** — pods were admitted *on* a corr < 0.30 gate, so it cannot be
>   read as an unbiased estimate of the next pod's correlation.
> * §2's premise that the equity leg is probably factor replication is **refuted** (see
>   `restatement-v2-2026-07-31.md`): QV carries real FF5+MOM alpha. That makes the
>   transfer-coefficient work **more** valuable, not less — there is genuine signal to transfer.
> * `merger_arb` shows mkt beta **0.438** and HML **0.585** — materially less orthogonal than its
>   unconditional correlation implied, which is direct evidence for §4's tail-dependence argument.

> ## STATUS 2026-08-02: **§2 IS FALSIFIED. The transfer-coefficient lever was built, measured, and killed.**
>
> §2 below calls TC "the largest free multiplier in the stack" and "the single highest-return work
> available," worth 1.4–1.8× on IR. **That claim is now tested and false on this book.** Both of its
> cited endpoints were also wrong, in the same direction.
>
> | | §2 assumed | **measured** |
> |---|---|---|
> | TC, tercile sort | 0.45–0.60 | **0.361** (L/S) / **0.324** (long-only) |
> | TC, MVO vs a risk model | 0.80–0.90 | **0.664** (θ=1) |
> | IR multiplier delivered | 1.4–1.8× | **none** |
>
> Four independent measurements, 256–259 months each, all agreeing:
>
> | test | TC lift | Sharpe |
> |---|---|---|
> | L/S, MVO on raw z | 2.14× | 0.170 → 0.143 (paired t = −0.20) |
> | long-only active, MVO on raw z | 2.49× | 0.620 → 0.472 (P(better) = 0.215) |
> | long-only active, MVO on **calibrated** alpha | — | 0.606 → 0.531 |
> | L/S, MVO on calibrated alpha | — | 0.145 → 0.004 |
>
> **The optimiser is the problem, not the alpha.** Every MVO arm blows the drawdown gate whatever
> alpha it is fed (−23.2%, −22.5%, −31.6% vs the baseline's −8.3%), while the one arm *without* an
> optimiser improved on every dimension. §2's diagnosis of the tercile sort was mechanically correct —
> it does discard magnitude, TC really is ~0.36 — but the inference that recovering that magnitude
> raises IR does not hold, because **the score is not proportional to expected return.** The decile
> profile is non-monotone at the top (D7 +0.29% > D8 +0.23% > D9 +0.14%), 88% of the whole spread sits
> in D0, and D2–D4 are statistical zeros. Weighting proportionally to score therefore funds noise and
> overweights the weakest part of the long side. Maximising TC *misallocates by construction*.
>
> A follow-up (2E) calibrated score → E[r] walk-forward and re-ran all four arms under a
> pre-registered kill criterion. **Also KILL** — no arm cleared the bar. The fitted map is nearly flat
> above bin 0 (+0.10% to +0.45%), so essentially all exploitable content is "avoid the bottom decile",
> which a long-only tercile book already does by never buying it. **The signal's real content is a
> SHORT-side effect and the short side is unborrowable**, closing the loop with the L/S book dying at
> t = 0.09 once borrow was priced.
>
> **Consequences.** MVO (`app/evals/mvo.py`) is NOT adopted and has no production importer. The risk
> model (`app/evals/risk_model.py`) stands on its own — it is the first covariance estimate in the
> stack and supplies factor exposures, marginal risk and tail attribution. §5's roadmap row *"Mean-
> variance optimizer with t-cost penalty — TC 0.5 → 0.85, ~1.5× IR on every equity book"* should be
> read as **withdrawn**. **The next lever is SIGNAL, not construction.**
>
> Full record: `result-construction-lever-v1.md`, `result-score-calibration-v1.md`,
> `prereg-score-calibration-v1.md`.
>
> One live lead, deliberately NOT acted on: calibrated alpha with **proportional** weighting (no
> optimiser) posted the best point estimates of the phase — Sharpe 0.723 vs the production 0.606,
> better drawdown, t 3.34, DSR 0.997 — but its paired bootstrap was 0.772 against a pre-declared 0.90.
> A near-miss is a miss. It needs its own forward pre-registration.

**Premise.** Assume F1–F12 are fixed: honest frictions, no outcome winsorization, exit-side survivorship, a real
block bootstrap, factor attribution, one pre-registered allocator. The measurement is now trustworthy. The
question is what has to change *architecturally* to get from the resulting number (my estimate: net portfolio
Sharpe ~0.8–1.0) to the 2.5–3.0 range the platforms run at.

**The short answer.** The current architecture cannot get there — not "with difficulty," *arithmetically*. The
program has been solving the wrong variable for about a year. Below is the arithmetic, the four levers that do
move it, and the five system components that don't exist yet.

---

## §1 — The arithmetic the playbook is running on is off by one variable

The governing identity, for `N` books at equal risk weight, average standalone Sharpe `s̄`, average pairwise
correlation `ρ`:

```
S_portfolio = s̄ · √( N / (1 + (N-1)·ρ) )        ceiling (N→∞) = s̄ / √ρ
```

The playbook (`world-class-pod-playbook-and-10x-plan-v1.md` §1.2) reads this as *"even mediocre pods (Sharpe
~0.5–0.8 each) combine into portfolio Sharpe ~2.5–3 at ~50 books and ρ≈0.1"* and concludes that **breadth** is the
lever. Plug the numbers:

| s̄ | ρ | N=10 | N=20 | N=50 | ceiling (N→∞) |
|---|---|---|---|---|---|
| **0.35** *(current honest est.)* | 0.12 | 0.77 | 0.86 | 0.94 | **1.01** |
| 0.50 | 0.10 | 1.15 | 1.31 | 1.45 | 1.58 |
| **0.80** | 0.10 | **1.84** | **2.10** | 2.33 | **2.53** |
| 0.80 | 0.05 | 2.19 | 2.57 | 2.98 | 3.58 |
| 1.00 | 0.10 | 2.29 | 2.63 | 2.91 | 3.16 |

Two readings, and the second is the whole memo:

1. **At s̄ = 0.35, the ceiling is 1.01.** Not at N=50 — at N=∞. Going from 10 pods to 50 pods buys you
   **0.77 → 0.94**. Forty new decorrelated books, forty new data sources, several years of work, **+0.17 Sharpe.**
   The current program's stated Phase-1/Phase-2 roadmap is this row.

2. **Doubling s̄ at constant N=10 buys 0.77 → 1.84.** Zero new pods. Same books, better construction and a
   different *kind* of book.

**s̄ is the binding constraint; ρ is second; N is a distant third past about 20.** The playbook's "mediocre pods
combine into 2.5–3" is arithmetically false at s̄=0.5 — it needs s̄≈0.85. That matters because it implies something
about the platforms that the memo doesn't say: **a Millennium pod is not mediocre.** A PM running standalone
Sharpe 0.5 gets de-risked at −5% and terminated at −7.5%. The 15–20% annual PM turnover *is* the selection
mechanism. Platform pods run standalone Sharpe ~1.0–1.5 because the ones that don't are gone within four quarters.

So the target is: **s̄ ≈ 0.8, ρ ≈ 0.08–0.10, N ≈ 20–25.** That's 2.1–2.4 net, and it is reachable. What follows is
how to move each term.

---

## §2 — Lever 1: transfer coefficient. The largest free multiplier in the stack.

The full Fundamental Law (Clarke–de Silva–Thorley) is not `IR = IC·√BR`. It is:

```
IR = IC · √BR · TC
```

`TC` — the transfer coefficient — is the correlation between the *alpha you forecast* and the *positions you
actually hold*. It is the tax that portfolio construction charges on the signal. Nobody's TC is 1.0; the question
is whether yours is 0.5 or 0.85, because that is a **1.7× multiplier on every equity book you own.**

Yours is low, and the mechanism is concrete. `book_construction.book_weights` is: winsorize the score cross-section
→ apply a liquidity tilt → water-fill into name and sector caps. And in the QV net series itself
(`qv_pod.rebuild_series:189-191`) the book is a **tercile sort**:

```python
k = max(1, int(len(arr) * TERCILE))
longs, shorts = arr[-k:], arr[:k]
sec_ls.append(sum(x[1] for x in longs) / k - sum(x[1] for x in shorts) / k)
```

A name at z = +3.0 and a name at z = +0.9 get **identical weight**. Every name in the middle tercile gets zero
regardless of how informative its score is. The sort discards the magnitude and the ranking *within* each leg —
which is most of the information in a continuous score. Then there is no covariance matrix anywhere in the
repo (`grep -rn "covarianc\|ledoit\|optimiz"` returns comments only; `combined_book:410` explicitly says
covariance-aware Markowitz was *avoided* to dodge "PIT covariance-inversion blow-ups"), so positions carry
whatever unintended factor and idiosyncratic risk the sort happens to produce.

Equal-weight tercile spreads typically run TC ≈ 0.45–0.60. A mean-variance optimization against a real risk model,
with the same alpha, runs 0.80–0.90.

**That is 1.4–1.8× on IR, with no new signal, no new data, and no new pod.** It is the single highest-return work
available and it is roughly three to four weeks:

- **Covariance estimation** — Ledoit–Wolf shrinkage on the daily return panel you already hold, or a statistical
  factor model (PCA, 10–20 components) + GICS industry dummies + idiosyncratic variance. Free. Both are ~200 lines.
- **Optimizer** — maximize `wᵀα − λ·wᵀΣw − κ·Σ|w−w_prev|` subject to dollar-neutrality, name caps, sector caps,
  and a turnover budget. The t-cost term in the objective is what makes the optimizer *cheaper* than the heuristic,
  not more expensive: it trades only where expected alpha exceeds the cost of getting there.
- Keep the existing caps as constraints. You lose nothing you currently have.

The same covariance matrix then discharges F10 (tail-conditional risk) and F11 (book-level factor attribution) for
free. **One component, three findings closed.**

---

## §3 — Lever 2: the third quadrant. Where high Sharpe at small AUM actually comes from.

The playbook's 2×2 is Medallion (huge breadth, tiny IC, latency-gated) versus AQR (modest IC, asset-class span,
low turnover) — and correctly concludes you are an AQR shop. But it is a 2×2 over the *wrong axes*, and it is
missing the quadrant that small high-Sharpe funds actually occupy:

| | Medallion | AQR | **Capacity-constrained / structural** |
|---|---|---|---|
| Per-strategy Sharpe | 0.3–0.5 (× enormous breadth) | 0.4–0.7 | **1.5–3.0** |
| Breadth source | speed | asset-class span | idiosyncratic events |
| Capacity | ~$10B | $10B+ | **$5–100M** |
| Requires | latency infra | patient capital | **filing-parsing + operational care** |
| Why platforms don't take it | — | — | **position sizes too small to move a $60B book** |

This is not exotic. It is where a large fraction of sub-$200M funds with genuine Sharpe 2+ live, and the return
driver is *structural or operational*, not predictive:

- **Odd-lot tender offers** — round-up provisions, near-deterministic, capacity measured in round lots.
- **Small-cap merger arb (<$500M deals)** — same deal-completion premium as your `merger_pod`, but the deals
  Millennium's arb desk cannot size into. Better spreads, less competition, same EDGAR source.
- **Rights offerings, subscription rights, over-subscription privileges** — mechanical, mispriced by retail.
- **SPAC trust arbitrage** — bounded downside at trust value, optionality above.
- **Closed-end fund discount / forced-liquidation events** — discount mean-reversion around known catalysts.
- **Index add/delete on small-cap and thematic indices** — the effect is arbitraged away in the S&P 500 and alive
  in the tail.
- **Borrow-fee harvesting** — the flip side of F4: the cost that kills your short book is someone's revenue.
- **Post-emergence equities / liquidation claim residuals** — filing-driven, no competitor bothers.
- **Share-class and dual-listing spreads** — mechanical, small.

Four properties make this the right quadrant for you specifically: the data is **free and filing-based** (you have
an EDGAR parser and `merger_pod` is already 60% of this infrastructure); it needs **no latency**; the returns are
genuinely **idiosyncratic** (a deal breaking is uncorrelated with anything — the lowest ρ available anywhere); and
platforms are **structurally excluded** because a $2M position cannot matter to them.

The arithmetic: add **four** strategies at standalone s = 2.0 to your existing ten at 0.35 —

```
s̄ = (10 × 0.35 + 4 × 2.0) / 14 = 11.5 / 14 = 0.82
```

**Four strategies do the entire doubling.** Combined with Lever 1 on the equity leg, this is the whole path from
0.8 to ~2.1, and neither lever requires buying data.

The honest caveats, stated up front: these strategies are **operationally intensive** (corporate-action handling,
tender mechanics, prorations — the work is in the plumbing, not the signal); they carry **left-tail deal-break
risk** that clusters in selloffs, which is exactly what §4's stop exists for; several are **not backtestable from
price data alone** and need a hand-built PIT event database; and **capacity is genuinely small** — see §6 for what
that means for the business.

---

## §4 — Lever 3: ρ is a tail problem, and the stop is the only real answer

Unconditional pairwise ρ across the current book is ~0.1, and the reported decorrelation ratio of 0.39 looks
excellent. Both are measured on the statistic that structurally cannot see the exposure: `merger_arb`
(GFC −1.09), `fx_carry` ("risk-ON, crisis-fragile"), `credit_carry` (short credit spread by construction), and
`qv_factor` (value is crash-beta) all converge in the left tail. Their unconditional ρ is low *because* their
dependence is concentrated where it matters.

Adding capacity-constrained event strategies (§3) makes this **worse in the tail** — deal breaks cluster in
selloffs — even as they improve unconditional ρ. So §3 and §4 are not independent; §4 is the precondition for §3.

The platforms do not solve tail-ρ with a better correlation estimate. They solve it with **mechanical drawdown
stops**, which is the only mechanism that actually truncates the joint tail: a book that is cut to 30% at −8% and
to zero at −20% cannot participate in the fifth month of a correlated crisis. That is why 5–10× gross leverage is
survivable for Millennium and would not be for you.

You have already built it — `_dd_scaler`, `drawdown_stop_weights` (`combined_book:438-484`). It sits on a
**parallel, non-sealed track**. Move it into the sealed book. It is the single most portable piece of the
platforms' edge, it costs nothing, and it is the thing that makes the §1 arithmetic *true* rather than merely
computed.

Two additions it needs:

- **Pod retirement.** Pods currently get admitted and never fired (`options_flow` was de-admitted by hand, once,
  for a lookahead bug — not for decay). Millennium's 15–20% annual PM turnover is a *feature*: it is how s̄ stays
  at 1.0. You need a pre-committed retirement rule — trailing Sharpe below X for Y quarters → capital to zero —
  applied mechanically. Without it, s̄ ratchets *down* as pods decay, which silently undoes everything else here.
- **Tail-conditional ρ in admission**, plus a fixed historical stress panel (1998 / 2000-02 / 2008 / 2011 /
  2015-08 / 2018-02 / 2020-03 / 2022) reported as P&L per pod. Most of these numbers already exist in your comments;
  they need to be a gate.

---

## §5 — The five system components that don't exist

Levers 1–3 are strategy. These are the machinery without which none of them compound.

**(A) A risk model.** Covered in §2. Prerequisite for the optimizer, for factor attribution, for tail-conditional
correlation, and for sizing. Nothing else on this list can be built before it. *~2 weeks.*

**(B) A portfolio optimizer.** Covered in §2. This is where the transfer coefficient comes from. *~2 weeks.*

**(C) A fast allocation clock. This is the deepest architectural gap.**

Millennium reallocates capital on **30/90-day** rolling risk-adjusted P&L. Your forward ledger resolves at
**90d/365d**, and `_pit_meanvar` estimates edge over a **36-month trailing window with an 18-month minimum**
(`combined_book:344-345`). **You cannot run a capital-allocation loop on a one-year clock.** By the time a pod's
decay is visible, it has been miss-allocated for four quarters.

The fix is to stop conflating two instruments that have been merged since the beginning:

| | **The seal** | **The mark** |
|---|---|---|
| Purpose | credibility / public record | control / capital allocation |
| Clock | 90–365 days | daily |
| Property required | write-once, leak-proof, pre-registered | fast, unbiased, revisable |
| Consumer | an LP, an auditor, the product | the allocator and the stop |

The sealed anchor is the right instrument for the *record* and the wrong instrument for the *loop*. You need a
**daily-marked paper P&L per pod** — the sealed weights, marked to close every day, no re-optimization, no
revision of history. That is the series the stop reads, the allocator reads, and the decay monitor reads. It
takes nothing new: you already persist every pod's weights in `paper_book_positions` and you already hold daily
closes. It is a nightly job that marks positions and appends one row per pod per day. *~1 week, and it is the
highest-leverage week on this list, because it is what turns a research program into a system.*

**(D) A pod factory, not 22 hand-written pods.**

`wc -l *_pod.py` → **6,631 lines across 22 modules**, each carrying its own copy of
`r - COST_BPS/10000 * turn`, its own `net_return_series`, its own backtest loop, its own regime split. A pod
currently costs one to two weeks of bespoke code.

**That is the real constraint on N — not idea supply.** At two weeks per pod you will not reach N=25 in this
decade; at two days you will reach it this year. And every duplicated backtest loop is 22 places for the next
F2-class defect to hide — which is exactly how outcome-winsorization ended up in three independent files.

Refactor to one harness: a pod becomes a **declarative spec** — data adapter, signal function, universe, horizon,
rebalance cadence, cost profile — and the harness owns construction, costs, the net series, the stats, the
bootstrap, and the seal. You already have the pattern (`fund_specs.py`: *"A 'fund' is a declarative spec, NOT a
re-optimization"*). Apply it one level down. *~3 weeks, and it pays back on pod #4.*

**(E) Real money, small.**

At some point paper stops being informative. Paper cannot tell you whether the borrow was available, whether the
odd-lot tender was oversubscribed, what the actual fill was on the third-most-illiquid name, or whether your
broker rejects the order type. **$25–50k of real fills produces more information about implementability than
another year of paper**, and it is precisely the capacity-constrained strategies in §3 where paper-vs-real
divergence is largest and most decisive. It also converts the sealed record from "a simulation we ran" to "a
track record," which is the product.

---

## §6 — The honest ceiling, and the tension nobody can engineer away

With §2 (TC), §3 (four event strategies), §4 (stops + retirement), and §5A–D built:

- **s̄ ≈ 0.8**, **ρ ≈ 0.08–0.10**, **N ≈ 20–25** → **net Sharpe ~2.1–2.4**, before leverage.
- Vol-targeting to 10% at the retail-realistic 2× cap converts that to ~20% annual return at ~10% vol. Sharpe is
  unchanged by leverage; only the return scales.
- That is **genuinely elite-adjacent** — Millennium-per-pod discipline at a fraction of the institution — and it
  is reachable in roughly six to nine months of the work above without buying a single new dataset.

What is still out of reach, permanently: market making and internalization (`Citadel Securities`-class, an
infrastructure business); sub-millisecond latency; 5–10× gross on prime-broker financing; $1.6M/yr alt-data;
300 parallel research teams. So *Millennium-the-institution* stays out of reach. **Millennium-per-pod does not.**

**And here is the tension that is a business decision rather than a research one:**

> The §3 strategies that get you to Sharpe 2.4 **die above roughly $100–200M AUM.** The §2 factor book that
> scales to $2B **caps around Sharpe 1.0–1.3.** You can have one or the other. You cannot have both.

Nothing in the research program resolves this. It is a choice about what the fund is *for*. And it interacts
directly with the strategic conclusion you already reached — that the defensible asset is the **verifiable
record**, not the AUM:

**A sealed, leak-proof, publicly-verifiable Sharpe-2.4-at-$50M record is a strictly better product than a
Sharpe-1.2-at-$2B fund**, because the record is the thing nobody else has and the AUM is the thing everybody
else has more of. If the record is the asset, the capacity constraint is not a cost — it is the reason the
strategy is still there to be harvested.

---

## §7 — Sequence

Ordered by dependency and by return per week. Everything before the line is a prerequisite for something after it.

| # | Work | Time | Unlocks |
|---|---|---|---|
| 1 | Daily-marked paper P&L per pod (§5C) | 1 wk | The loop. Stops, allocator, decay monitor all read this. |
| 2 | Covariance / risk model (§5A) | 2 wks | Optimizer, factor attribution (F11), tail-ρ (F10), sizing. |
| 3 | Mean-variance optimizer with t-cost penalty (§5B, §2) | 2 wks | **TC 0.5 → 0.85. ~1.5× IR on every equity book.** |
| 4 | Drawdown stops + pod retirement into the *sealed* book (§4) | 1 wk | Makes the §1 diversification arithmetic true. Guards §3's tail. |
| — | *— above this line: no new alpha, ~1.5–2× portfolio Sharpe —* | | |
| 5 | Pod-factory refactor: 22 modules → 1 harness + 22 specs (§5D) | 3 wks | Pod cost 2 wks → 2 days. This is what makes N reachable. |
| 6 | First capacity-constrained event strategy end-to-end (§3) | 4 wks | Proves the third quadrant. Start with small-cap merger arb — the EDGAR parser exists. |
| 7 | Event strategies 2–4 (§3) | 6 wks | **s̄ 0.35 → ~0.8. This is the doubling.** |
| 8 | $25–50k live, on the event book first (§5E) | ongoing | Converts the record from simulation to track record. |

Items 1–4 are about six weeks, add no new alpha, and should roughly double the portfolio Sharpe on their own. Do
them before building pod #23.

---

## §8 — The one thing to take away

The program has spent a year optimizing **N** — the term with the smallest derivative — while **s̄** sat at 0.35
and the transfer coefficient sat unmeasured. Elite Sharpe is not a signal you find; it is the product of
*construction quality* (TC), *strategy type* (the capacity-constrained quadrant platforms cannot enter), and a
*fast mechanical loop* (daily marks → allocate → stop → retire). Of those three, you have built none, and all
three are reachable in under a year without buying data. The forty-pod roadmap, by contrast, is worth **+0.17**.
