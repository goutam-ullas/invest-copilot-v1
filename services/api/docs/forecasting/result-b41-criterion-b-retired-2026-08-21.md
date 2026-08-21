# Result — criterion (b) is retired: the statistic is not distinguishable from chance

**2026-08-21 · pinned universe `ru:v2/xe_coverable`, n=85, 9 sectors · permutation test,
2000 shuffles, seed 17 · deterministic, zero LLM spend.**

Closes the question raised in `result-b41-criterion-b-premise-in-doubt-2026-08-21.md`.

## The omission that ran through every earlier reading

Between-sector share was compared across series and across configurations without ever
calibrating it against its own null. **With k sectors and n names, a purely random variable
already has an expected between-share of roughly (k−1)/(n−1)** — here 8/84 = **0.095**.

Permutation null, shuffling sector labels 2000 times: **median 0.090, p95 0.181.** The analytic
approximation is confirmed.

## Result

| series | between-share | perm p | verdict |
|---|---:|---:|---|
| **implied bar** | **0.141** | **0.161** | **NOT distinguishable from chance** |
| log P/S | 0.206 | 0.021 | real structure |
| log EV/EBITDA | 0.233 | 0.0065 | real structure |

**The implied bar's between-sector variance — the entire object of criterion (b) — is not
statistically distinguishable from zero sector structure at this sample size.** Its 0.141 sits
inside the permutation null, below the p95 of 0.181.

The multiples it inverts against *do* carry real sector structure. The bar does not
demonstrably inherit it.

## What that does to criterion (b)

Criterion (b) requires between-sector variance to **fall**. **A statistic that cannot be
distinguished from its own null cannot be required to fall.** Any movement in it is
movement within noise, and a channel scored on it is scored on noise.

That retroactively explains all four channel results at once:

| channel | Δbetween | now readable as |
|---|---:|---|
| #2b | +0.60 | inside the null |
| #3 | +0.43 | inside the null |
| fix C | +7.82 | large, but on a statistic whose null spans 0.09→0.18 of total |
| fix D | −4.05 | inside the null |

They were not four failures of design. They were **four measurements of a quantity that carries
no reliable signal at n=85 with 9 sectors.** The within-sector floor did real work — Fix D's
23% within-sector collapse is a genuine, large effect — but the between-sector gate never had
the power to adjudicate anything.

**Criterion (b) is retired.** It should not be used to accept or reject a kernel channel.

## The residual test, reported with its ambiguity

The discriminating test proposed yesterday — regress the bar on the multiple, decompose the
residual — does not resolve cleanly, and that is worth recording rather than tidying:

| residual after | β | between-share | perm p | |
|---|---:|---:|---:|---|
| P/S | +0.077 | 0.116 | 0.314 | no residual structure |
| EV/EBITDA | +0.128 | 0.201 | 0.020 | residual structure remains |

The two multiples disagree. Removing a strongly sector-structured predictor at a small β can
*raise* the residual's between-share when the predictor's sector pattern partially offsets the
bar's, which is what the EV/EBITDA arm shows. With the raw bar itself indistinguishable from
chance, neither arm can be leaned on. **The residual test is inconclusive at this power**, and
is not the replacement criterion.

## What is NOT affected

The underlying defect stands on evidence that does not come from this statistic:

- the kernel can place a valuation premium only in revenue `g0` — a structural property of the
  code, read directly, not inferred from a variance decomposition;
- the af signal's edge aligns with the kernel's own sector partition rather than economic
  sector — measured as an orthogonal IC with a random control and anchor-block bootstrap
  CIs, on a different cohort, by a different instrument, and independently reproduced by a
  second session.

Neither depends on criterion (b), and neither is weakened by retiring it.

## What a replacement would need

Not another statistic on 85 names and 9 sectors. The permutation p95 of 0.181 against an
observed 0.141 shows the design cannot resolve the effects being asked of it. A usable
criterion needs either:

1. **far more names per sector** — the between-sector null tightens with n, so the honest move
   is to compute the achievable power *before* declaring a new bar, which is this program's own
   standing rule and was not applied to criterion (b); or
2. **a per-name observable rather than a cross-sectional variance** — e.g. for each name, how
   much of its premium the kernel places in `g0` versus elsewhere. That is measurable per name,
   has n=85 rather than k=9 effective units, and speaks to the defect directly rather than
   through a sector aggregate.

Option 2 is the better shape and does not need a larger universe.

## Recommendation

Do not write a fifth channel. Do not re-score the four existing ones. Declare a per-name
attribution observable, compute its achievable power first, and only then set a bar.
