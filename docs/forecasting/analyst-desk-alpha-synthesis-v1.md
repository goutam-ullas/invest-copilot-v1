# What Generates Alpha at Real Analyst Desks — and How to Replicate the Process with LLMs

*2026-07-18. Synthesis of a multi-agent research sweep (fundamental/discretionary desks, quant/alt-data shops,
buy-side process, and the academic skill-vs-luck literature) into (1) a structured account of institutional
alpha and (2) a design for replicating the analyst PROCESS with LLMs. Written to respect this program's
hard-won constraints: the deterministic spine is frozen (`spine-spec-v1.md`) and a single LLM judgment does NOT
beat factors (`alpha-proposal-v1.md`, n=238 clean null). Companion to `llm-alpha-architecture-design.md`.*

---

## STATUS / BOTTOM LINE (2026-07-19)

Institutional-alpha research → LLM process-replication design → tested the cheapest/highest-EV features.
**Every feature tested at power is null; the 1B null is now earned, not a strawman artifact.**

| Test | What it is | Result |
|---|---|---|
| **F1** expectations-realism | LLM "are expectations realistic?" (mega pool, then easy-games pool) | Null both pools (orth-IC +0.003 / +0.015) |
| **F1′** variant-expectations | The FAITHFUL 1B test — shows the priced bar, structured KPI+EV, convexity-aware scoring | **Null-to-negative** (IC +0.022; EV L/S quintile return −2.8%, t=−0.79); underpowered |
| **F2** long-term reversal | De Bondt-Thaler time-horizon backbone, deterministic, survivorship-free | Falsified (wrong sign — panel shows continuation) |
| **F3** tax-loss / January | Forced-seller backbone, deterministic, full + small-cap | Real seasonal signature but underpowered (t≈1.2), low-capacity |

Key process win: the F1 critique (Part 3.2) found F1 had HIDDEN the priced bar → tested absolute quality, not
variant perception; fixing that (plus a units bug that had fed a broken ~0% bar) did NOT rescue 1B. So the null
is earned. **Conclusion: the deployable edge is the frozen spine (QV + trending-gated momentum); the LLM's
durable role is PRODUCT DEPTH, not a return signal.** Open items, not yet done: (a) the correct instrument for
the underpowered-but-live 1B thesis is the FORWARD LEDGER (persist F1′'s variant signal, score live at 365d as
2025-07+ anchors mature over 2026-27) — NOT more backtest bites; (b) untested design features F4 (mgmt-quality)
+ F5 (change-extraction) + the 1D conviction/asymmetry-sizing dimension (IC tests are convexity-blind), all with
a now-low prior; (c) the free, alpha-independent `variant_perception` product upgrade (name belief / why-wrong /
edge-type / catalyst). Modules: `easy_games_universe.py`, `structural_signals.py`, `variant_expectations.py`.
Total LLM spend across the whole alpha stream ≈ $20-25. Detail in Parts 1-3 below.

---

## PART 1 — WHAT ACTUALLY GENERATES ALPHA (structured findings, cited)

The organizing frame is Mauboussin's **BAIT** ("Who Is on the Other Side?", 2019): every trade has a
counterparty, and durable edge comes from exploiting one of four inefficiencies — **B**ehavioral,
**A**nalytical, **I**nformational, **T**echnical. Persistent desks stack these; the average manager has none and
pays fees on top. The four map cleanly onto the three edges below plus the process/organizational layer.

### 1A. INFORMATION EDGE — a legally-assembled "mosaic" more complete than consensus

| Lever | Data sources / vendors | Method | Hard evidence |
|---|---|---|---|
| Expert networks | GLG (~$800M rev, 1M+ experts), AlphaSights (~$500M), Guidepoint, Third Bridge, **Tegus** (searchable library of 100k+ transcripts, 25–35k companies; AlphaSense bought it for **$930M**, Jun-2024) | Calls with ex-execs/distributors ($500–2,000/hr); Tegus compresses weeks of primary work into hours | Funds run 20–100+ sessions/mo; subs $15–50k/yr (Tegus all-access) |
| Scuttlebutt / channel checks | Customers, suppliers, ex-employees, competitors | Phil Fisher's original method (*Common Stocks and Uncommon Profits*, 1958); store visits, franchisee surveys | The direct ancestor of modern "channel checks" |
| Alternative data | Card panels (Bloomberg Second Measure, Yodlee, Facteus, M Science), foot-traffic (Placer.ai, SafeGraph), satellite (RS Metrics, Orbital Insight), app data (Sensor Tower, data.ai) | Revenue **nowcasting** ahead of the print | **Peer-reviewed:** parking-lot imagery (4.8M images, 44 retailers, 2011–17) → **4–5% abnormal return** around earnings (UC Berkeley Haas). Tiger Global counted Walmart lot cars (2014). Card data = the most durable category. |

**The MNPI line** — the defense is the **mosaic theory** (Reg FD adopting release + C&DI 101.03 bless it
explicitly): combining individually-immaterial public pieces into a material conclusion is legal; possessing
material *non-public* information is not. It is real and enforced — SAC Capital (**$1.8B** criminal plea, 2013 →
became Point72), Galleon/Rajaratnam (11 yrs), Primary Global Research expert-network scandal (2011,
Dell/NVIDIA). *Us v. Newman* (2014) then *Salman v. US* (2016) drew the tippee-liability line.

> **The decay law (critical).** McLean & Pontiff: across 97 published predictors, out-of-sample returns fell
> **26%**, and **58% after publication**. Alt-data alpha has a **half-life** — the first fund with a card panel
> had an edge; once broadly licensed it prices in. Mauboussin: the informational edge is *shrinking* because
> information "has become much easier and more affordable to obtain." **Implication for Dawo: we cannot win the
> information-edge arms race** (the data is expensive, licensed to the pros, and decays). Our leverage is the
> analytical + behavioral/structural edges, applied at breadth.

### 1B. ANALYTICAL EDGE — the same public facts, a better-reasoned view

The core concept is **variant perception** (coined by Michael Steinhardt): a well-founded view that differs from
consensus, where you can state *precisely where, why, and by how much* you disagree and *why the crowd is wrong*.
"The only analytic tool that mattered was an intellectually advantaged disparate view." (This is the exact term
Dawo's Lead Analyst already emits as `variant_perception`.)

- **Reverse-DCF / price-implied expectations (PIE)** — Rappaport & Mauboussin, *Expectations Investing*: don't
  forecast a target price; **solve for the growth/margins/ROIC the *current price* already embeds**, then judge
  whether reality beats or misses those bars. Converts vague "cheap/expensive" into a testable bet.
  **→ Dawo already has this deterministically: `expectations_inversion:v1` is live in prod.**
- **Deep modeling** — segment / sum-of-parts, unit economics (CAC/LTV, contribution margin), cohort analysis,
  driven down to the **1–2 KPIs / the "key debate"** that actually move the stock (Mauboussin, *Measuring the
  Moat*: focus only on the few variables that matter).
- **Expected-value framing** — scenario/probability trees with probability-weighted payoffs, not point
  estimates. *Pitch the Perfect Investment* (Sonkin & Johnson) formalizes the pitch as: (a) a value–price gap,
  (b) a specific reason the mispricing exists, (c) a catalyst that closes it.
- **Second-order thinking** (Howard Marks): "and then what?" — being right is worthless unless your view differs
  from the consensus *already in the price*.

### 1C. BEHAVIORAL / TIME-HORIZON / STRUCTURAL EDGE — the most durable, least-crowded

This is the category the academic evidence says **persists**, precisely because it lives in less-competed pools.

- **Time arbitrage** — stocks held by long-horizon funds beat those held by short-horizon funds by **2.7–3.5%/yr**
  over the next 5 years (Cremers–Pareek, via Mauboussin). Average holding period collapsed from ~9 yrs (1970s) to
  ~6 months. The inefficiency lives "beyond 12 months" (Bill Miller, Einhorn, Klarman, Ackman). Underreaction
  (short horizon, PEAD/momentum) flips to overreaction/mean-reversion at 3–5 yr (De Bondt–Thaler: losers beat
  winners by **~24.6%**). **Extending the horizon mechanically captures the reversal the short-horizon crowd
  creates.**
- **Forced sellers** — price-insensitive structural selling: index reconstitution (Russell additions +10.9%
  cumulative into rebalance), December tax-loss selling (~half the size effect is a January phenomenon),
  fallen-angel bonds (IG→HY forced dump overshoots ~8%, then recovers), spin-offs (Greenblatt: beat peers +S&P
  by **~10%/yr for 3 yrs** as index holders "sell in droves"). **CAVEAT: the classic S&P 500 index-inclusion
  effect has *vanished* post-2010** (Greenwood–Sammon) — the liquid, well-known versions are arbitraged away.
- **Complexity / neglect premium** — the **neglected-firm effect** (Arbel–Strebel): fewer analysts → higher
  returns; under-followed small caps, conglomerate SOTP discounts, messy accounting, litigation overhangs are
  the "easy games." *Looking for Easy Games* (Mauboussin): edge only exists where a differentially-skilled player
  faces weaker competition. **Size is the enemy** — Buffett: "I could make you 50% a year on $1 million" because
  small capital can fish in capacity-constrained niches the pros can't touch.

> **This reconciles with our own backtest.** Our factor spine is *strongest in mid/small-cap* (QV Sharpe
> ~1.2–1.3 in the sub-$2B pool, ~0.4 in mega-caps — `spine-spec-v1.md`). The academic literature says that is
> exactly where alpha persists (neglect premium, capacity-constrained, weaker competition). **The deterministic
> spine is already fishing the right pond.** The question for the LLM layer is whether it can add an *orthogonal*
> analytical/behavioral edge on top — especially in the mega-cap pool where the factor edge is weakest.

### 1D. WHAT SEPARATES PERSISTENT DESKS (skill vs luck — the sobering reality check)

The base rate is brutal and every design must respect it:

- **SPIVA (YE-2024):** active US large-cap funds underperforming the S&P 500 — **65% at 1yr, 76% at 5yr, 84% at
  10yr, ~90%+ at 20yr.** Over 15 yrs, *no* US equity category had a majority of active managers beat the bench.
- **Persistence is worse than a coin:** of top-half large-cap funds in 2021, only **4.5%** stayed top-half every
  year through 2025 (chance = 6.25%). Top-quartile persistence decays to **0%** within ~2 years.
- **Paradox of skill** (Mauboussin): as the field professionalized, the *stdev of manager alpha shrank* — luck
  dominates the outcome spread, so stock-picking got harder. The remaining active players are the *smartest* ones
  (weak managers left for passive), so the "easy games" are drying up in the liquid, covered part of the market.
- **The few who persist share:** high **active share** (Petajisto: top stock-pickers +1.26%/yr net; closet
  indexers lose — with a live AQR small-cap-tilt critique); explicit counterparty reasoning ("who is the
  patsy?"); **process over outcome** (Annie Duke — grade the decision, not the result); **pre-mortems** (+~30%
  at surfacing hidden risk); **base-rate/outside-view** discipline; **half-Kelly conviction sizing**; and
  **asymmetry-seeking concentration** — Bessembinder: **4% of US stocks (2.4% globally)** create *all* net wealth
  above T-bills; 57.7% of firms destroy wealth. You must own the rare extreme winners because the median stock is
  a loser (Baillie Gifford sponsored this research and built its philosophy on it).

### 1E. HOW THE TIGER-CUB DESKS ACTUALLY RUN (the process, concretely)

The lineage (Robertson → Viking/Halvorsen, Lone Pine/Mandel, Maverick/Ainslie, Tiger Global, Coatue, Lone
Pine…) shares one operating system:

- **Depth as edge** — sector-specialist analysts covering *very few names* (Maverick: 3–4 names/analyst, six
  sector "pods", a **weekly stock committee** ranking every holding); deep primary diligence (field visits,
  channel checks, talking to a company's *rivals and suppliers*).
- **Variant-perception discipline** — analyst builds a differentiated model → pitches it under **adversarial
  challenge** → sizes to conviction → holds "until the world catches up" (Robertson) with an explicit thesis to
  revisit. The one-sentence thesis → *what the market has wrong* → model → valuation → catalyst+timing → **three
  falsifiable risks**.
- **Management quality** as a recurring named edge (Ainslie's primary edge; Halvorsen: "good management teams are
  extremely underappreciated in their ability to take market share").
- **Asymmetry + sizing-to-conviction** as the bridge — concentrate into the rare winners, size the highest-
  confidence ideas, cut shorts fast.

**This is structurally Dawo's Answer → Capture → Revisit → Compound loop, performed by a professional team.**

---

## PART 2 — REPLICATING THE ANALYST PROCESS WITH LLMs (the design)

### 2.0 The reframe that the whole design turns on

The falsified thing (`alpha-proposal-v1.md`, n=238) was a **single LLM judgment** ("are the market's
expectations for this cheap stock realistic?") as a standalone return signal — orthogonal-to-QV IC ≈ 0. **Real
desks don't get alpha from one judgment either.** They get it from a **multi-stage PROCESS** that sources
differentiated inputs, forms an *explicit variant perception vs price-implied expectations*, pressure-tests it
adversarially, sizes to asymmetry, and **fishes in less-efficient pools**. So the design principle is:

> **Replicate the analyst WORKFLOW as a pipeline of narrow, individually-validated, factor-orthogonal features —
> not one oracle call.** The LLM is a **feature factory and a process orchestrator**, never a return predictor
> (prediction = memorization; Sarkar & Vafa show LLMs recall post-cutoff facts even when told not to). Each
> stage emits a PIT, deterministically-scored, leakage-firewalled feature; a deterministic blender combines them;
> the forward ledger is the only arbiter of live edge.

### 2.1 The nine-stage buy-side pipeline → LLM/deterministic division of labor

| # | Analyst-desk stage | LLM role | Deterministic role | Repo substrate |
|---|---|---|---|---|
| 1 | **Idea generation / where to fish** | — | Screen for the *less-efficient pool*: under-covered (low analyst count), mid/small-cap, high-complexity (SOTP, spin-off, forced-seller calendar). This is Mauboussin's "easy games" as a universe filter. | `screen_results`, `sell_side_ratings` (coverage count), index/Russell calendars |
| 2 | **Triage** | Cheap pass: is there a *knowable* variant view here, or is it efficient? | Gate on coverage/complexity score | `research_planner` |
| 3 | **Deep diligence (read everything)** | **Highest-leverage LLM use.** Read *all* 10-Ks/Qs/8-Ks/transcripts for many thin-coverage names — the thing a human team can't do at breadth. Extract structured facts, not opinions. | Persist structured extractions PIT | `risk_factors_engine`, `opportunities_engine`, `transcript_extraction`, `segment_engine` |
| 4 | **Thesis + variant perception** | Articulate *where the view differs from price-implied expectations and why* — grounded, comparative, **price-blind** | Compute the market-implied bar to differ *against* | **`expectations_inversion:v1` (live)** — the reverse-DCF backbone |
| 5 | **Valuation / EV framing** | Author scenario narratives + probabilities | Reverse-DCF, scenario tree, probability-weighted EV, blended valuation | `forward_model`, `lead_analyst` scenario tools |
| 6 | **Pre-mortem / devil's advocate** | **Adversarial challenge** — the bear/bull champions already in the LA; formalize as a refutation vote | Kill features that fail adversarial majority | `lead_analyst` adversarial_challenge + bull_champion |
| 7 | **Conviction / sizing** | — | **Half-Kelly** conviction weight from the validated feature ensemble + asymmetry (Bessembinder skew) | new: conviction blender |
| 8 | **Monitoring / revisit** | Change-detection: guidance inflection, competitive commentary, thesis-break events | Event-driven re-score; revisit-condition firing | `job_event_driven_reanalysis`, thesis versions |
| 9 | **Sell discipline** | — | Rule: thesis-break or expectations-caught-up → exit signal | thesis manager |

The three LLM roles collapse to what the deterministic program already proved the LLM is *good for*
(`llm-alpha-architecture-design.md` §1): **(a) reading at breadth** (stage 3 — many thin-coverage names), **(b)
comparative/relative judgment** (stage 4 — price-blind, de-anchored), **(c) change-synthesis** (stage 8). It is
*not* good for absolute valuation of well-known names (V4 = 2/3 memorization).

### 2.2 The candidate alpha features (each a separate pre-registered hypothesis)

Every one is a NEW hypothesis, judged **vs-Street on cutoff-matched cells** (product gate) AND **vs-factors /
FF5+MOM alpha** (alpha gate), with anchor-block CIs and an MDE gate — never raw IC (IC = factor beta, not alpha).

1. **F1 — Expectations-realism-at-breadth, in the RIGHT pool.** The n=238 null was measured *within the cheap
   QV cohort* (already-efficient value names). Re-aim it at **under-covered, mid-cap, complex names** (stage-1
   pool) where the neglect premium says edge persists — the pool the factor spine *and* the academics agree is
   less efficient. Hypothesis: realism-vs-price-implied has non-zero orthogonal IC where coverage is thin.
2. **F2 — Time-horizon-arbitrage feature.** LLM identifies names where the market is punishing *near-term* noise
   (a guidance miss, one bad quarter) but the multi-year thesis is intact — the explicit time-arb setup. Scored
   deterministically against the 2.7–3.5%/yr long-horizon premium and De Bondt–Thaler reversal.
3. **F3 — Forced-seller / structural-event feature.** Deterministic calendar (Russell/tax-loss/spin-off/fallen-
   angel) + LLM to read *whether the forced-selling overhang is thesis-neutral* (mechanical) vs a real
   fundamental problem. This is a mostly-deterministic edge the academics rate highly and that is *not* in our
   spine.
4. **F4 — Management-quality / execution feature.** The named recurring edge at Viking/Maverick. LLM reads
   transcripts/filings for execution track-record signals (promise-vs-deliver from `earnings_actuals`);
   deterministically scored as a slow-moving quality overlay.
5. **F5 — Change / guidance-inflection extractor** (stage 8) — expectations-CHANGE, the durable within-sector
   thread the deterministic work kept pointing at (`drifting-swimming-hopcroft` H6).

### 2.3 The three non-negotiable firewalls (why most impressive LLM backtests are fake)

1. **Memorization / lookahead firewall** — PIT inputs (≤ anchor) + **cutoff-matched model** (the cutoff ladder
   in `llm-alpha-architecture-design.md` §2). A 2024-cutoff model on 2025 anchors. NAMED/full-context is
   primary (a cutoff-clean model *should* know the company is legitimate); anonymization is a **contamination
   diagnostic only** (named~blind correlation — we saw 0.84, clean).
2. **IC-is-not-alpha firewall** — score vs-Street and vs-factors on the *same cells*, never raw IC. Momentum IC
   0.045 = zero alpha.
3. **Anchors-bind-power firewall** — maximize valid time anchors (not names); every prior MDE was 2.6–4.3× too
   optimistic. Judge with anchor-block bootstrap CIs; gate on MDE.

### 2.4 What this is NOT (discipline, per the founder's directive)

- **Not** an information-edge play (we can't out-buy the pros on alt-data, and it decays).
- **Not** a single "is this a good stock" LLM judgment (falsified at power).
- **Not** an execution/trading system (product vision explicitly refuses this).
- **Not** absolute valuation of mega-cap household names (memorization).
- **It is:** an LLM-orchestrated replication of the analyst *process* that manufactures several orthogonal,
  individually-forward-validated, factor-and-Street-beating features, aimed at the **less-efficient pools** where
  the academic evidence says alpha actually persists — sitting *on top of* the frozen deterministic spine, and
  proven only by the forward ledger.

### 2.4b F1 RESULT (2026-07-18, `easy_games_universe.py`) — pool reframe did NOT rescue it

Executed steps 1–2 below. Built the deterministic easy-games universe filter (PIT size band $1–15B,
optional coverage/complexity sharpeners) and re-ran the *identical* expectations-realism judge (GPT-4o
cutoff-clean, docs evidence = Item 1A + MD&A + guidance, same 3 late-2025 anchors) with **only the pool
swapped** from mega-cap-cheap to under-covered mid-cap. Feasibility probe confirmed the pool is well-powered
(198 usable names/anchor).

**Result (n=186 judgments, 206 calls):** orthogonal-to-QV IC = **+0.0151** (mega null was +0.0026) — a ~6×
larger point estimate, in the *predicted* direction (neglect-premium theory says edge is larger in the less-
efficient pool). BUT with SE ≈ 1/√185 ≈ 0.074 → **t ≈ 0.2, statistically indistinguishable from zero** (naive
95% CI ≈ [−0.13, +0.16]); 3 anchors bind power regardless of name count. Contamination-clean (corr named~blind
= 0.87). **VERDICT: the pool reframe lifted the point estimate exactly as theory predicts, but expectations-
realism as a STANDALONE judgment does not produce a significant or deployable signal even in the easy-games
pool.** Even if the +0.015 were real, an IC that small adds ~nothing over the QV spine (Sharpe ~0.4–1.2) — it
does not clear the "beat the spine baseline" bar. **F1 is CLOSED (null in both pools.)** This does not touch
F2–F5 (different features); it retires the single expectations-realism judgment specifically.

**Fork (recommend to founder, do NOT auto-build):** the academically-strongest, mostly-deterministic, spine-
orthogonal untested feature is **F3 (forced-seller / structural events)** — index/Russell/tax-loss/spin-off/
fallen-angel calendars, with the LLM only judging whether the forced-selling overhang is thesis-neutral vs a
real fundamental problem. Next cheapest is **F2 (time-horizon arbitrage)**. Each is a NEW pre-registered
hypothesis.

### 2.4c F2 + F3 DETERMINISTIC BACKBONES (2026-07-19, `structural_signals.py`) — zero-LLM, at power

Per program rule (prove the deterministic structure before any LLM spend). Both tested as orthogonal-to-(QV +
12-1 momentum) overlays on the survivorship-free 1998+ panel (~5,600–5,760 names/anchor), winsorized L/S,
anchor-block CI.

**F2 — long-term reversal (De Bondt-Thaler; time-horizon backbone) = FALSIFIED (wrong sign).** Signal
= −(trailing-36mo return). 44 semiannual anchors 2003-2024. Orthogonal-to-QV+mom IC @365d = **−0.0595**, CI
[−0.078, −0.042] (significant but NEGATIVE) → past WINNERS keep winning: the panel shows long-term
**CONTINUATION, not reversal**. The continuation residual is statistically real but its orthogonal winsor L/S
Sharpe is only ~0.06 — economically trivial, and it is just intermediate-horizon momentum (Novy-Marx), not a
novel orthogonal edge. **F2 closed.**

**F3 — tax-loss / January reversal (forced-seller) = suggestive but underpowered (full panel).** Signal
= −(trailing-11mo return) at a Dec-1 anchor, 26 annual anchors 1999-2024. @60d (the Jan window): orthogonal-to-
QV+mom IC **+0.0147** (CI [−0.005, +0.033], straddles 0) but winsor L/S **Sharpe 0.59** (a decile-spread win the
IC underweights — the QMOM pattern). SEASONALLY COHERENT: decays to −0.26 Sharpe by 120d — the transient Dec→Jan
bounce signature. But at n=26 annual anchors the per-trade Sharpe ≈0.24 → t≈1.2, NOT significant. **Small-cap
refinement ($100M-$2B, where tax-loss selling dominates) did NOT rescue it:** orth IC +0.0164 (CI [−0.003,
+0.038], still straddles 0), L/S Sharpe 0.55, same 120d decay — same magnitude, same non-significance. **F3
closed: a real directional+seasonal signature but underpowered (t≈1.2) in BOTH panels + a once-a-year low-
capacity trade → does not clear the bar.**

**FORK VERDICT (F1+F2+F3 all closed):** three of the design's five candidate features — expectations-realism
(both pools), long-term reversal, tax-loss/January (full + small-cap) — tested at power, NONE clears the "beat
the spine" bar. This is the SAME wall the within-sector deterministic program hit: public standalone signals,
whether deterministic or LLM-judged, land ~0.01–0.06 IC / below MDE. F4 (mgmt-quality) + F5 (change-extraction)
remain untested but are LLM-feature plays with a now-low prior. The accumulated evidence strongly favors the
program conclusion: **the deployable edge is the frozen spine (QV + trending-gated momentum); the LLM's durable
role is PRODUCT DEPTH (the trusted second opinion / captured conviction / revisit loop — the wedge), not a
return-beating alpha signal.** Any F4/F5 attempt = a new pre-registered hypothesis entered with eyes open to
that prior.

### 2.5 Sequenced next step (backtest-first, per program discipline)

1. **Build stage-1 (the "easy-games" universe filter)** deterministically — coverage count + size + complexity
   → the less-efficient pool. Free, cutoff-safe. This *reframes every LLM test* onto the right names.
2. **Re-run F1 (expectations-realism) in that pool** with the cutoff ladder — the cheapest test of whether the
   n=238 null was a *pool* artifact (measured in efficient value names) rather than a true null.
3. If F1 shows orthogonal edge in the inefficient pool → **stand up F2–F5 as separate pre-registered
   hypotheses**, each backtested leakage-free, then forward-ledgered.
4. If F1 is still null in the *right* pool → the honest conclusion strengthens: the deployable edge is the
   deterministic spine, and the LLM's role is **product depth** (the trusted second opinion, the captured
   conviction, the revisit loop — the actual wedge), not a return-beating alpha signal.

Either outcome is a real answer. The forward ledger arbitrates public claims; the backtest arbitrates whether a
shape is worth forward-testing at all.

---

## PART 3 — TRANSFORMATION LEDGER + CRITIQUE (2026-07-19)

### 3.1 Part-1 → design transformation ledger (what's actually tested vs designed)

Honest audit: we turned Part 1 into a DESIGN and tested only THREE decomposed single-signal features. Most of
the design is untested; one part is structurally un-backtestable.

| Part-1 learning | Operationalized? | Tested? | Result |
|---|---|---|---|
| 1A Information edge (expert nets, alt-data, mosaic) | No — *by design* (can't out-buy pros; decays) | — | Correctly excluded |
| 1B Reverse-DCF / price-implied expectations | Yes (`expectations_inversion:v1` live) + F1 | ✅ | Null (both pools) — **but see 3.2, the test was flawed** |
| 1B Variant perception as STRUCTURED output (belief→why-wrong→edge-type→catalyst) | No | ❌ | Untested |
| 1B KPI isolation / EV-framing / second-order | No | ❌ | Untested |
| 1C Time-horizon arbitrage | Yes → F2 | ✅ | Falsified (continuation) |
| 1C Forced sellers | Yes → F3 | ✅ | Underpowered, closed |
| 1C Neglect premium / easy games | Yes → F1a filter | Partial | Built, used in F1 |
| 1D Process-over-outcome / pre-reg / forward ledger | Yes — *our methodology* | ✅ meta | Working |
| 1D Conviction sizing (half-Kelly) + **asymmetry / Bessembinder skew** | No | ❌ | Untested — real gap; IC tests are BLIND to convexity |
| 1E Management quality | No → F4 | ❌ | Untested |
| 1E Read-everything-at-breadth (depth-as-edge) | Used inside F1 | Partial | Not tested as its own edge |
| 1E Integrated pitch→challenge→size→hold pipeline | Mapped §2.1, not built | ❌ | Untested |

**Classification:** (a) TESTED → F1, F2, F3 (all null/closed). (b) TESTABLE-UNTESTED → F4, F5, structured
variant-perception, KPI/EV, conviction/asymmetry sizing. (c) FORWARD-ONLY (can't backtest cleanly — a single
integrated LLM buy/sell on a named company is maximally memorization-prone = the V4 failure) → the integrated
pipeline judgment. Our firewalls FORCE decomposition; the decomposable parts tested so far are null, but **most
of the analytical edge (1B) was never faithfully tested — see 3.2.**

### 3.2 CRITIQUE — F1 was NOT a faithful test of 1B (do not accept the null yet)

Before treating 1B (analytical edge / variant perception) as null, interrogate the operationalization. F1
(`alpha_phase_a.judge`) asked GPT-4o for a single `realism_score ∈ [-1,1]` = "reasons to OUTPERFORM vs a
NEUTRAL baseline," from truncated Item 1A + MD&A + guidance, **with price and implied expectations deliberately
hidden**, scored by orthogonal-to-QV IC vs 180d return. Flaws, most-fatal first:

- **FLAW 1 (fatal) — we withheld the bar, so we did NOT test variant perception at all.** 1B's core (Steinhardt;
  Rappaport-Mauboussin PIE) is a RELATIVE judgment: where does your view differ from *what the market has
  priced*? The PIE method is explicitly TWO skills — (1) read the implied bar, (2) judge if the company clears
  it. We hid the bar (to dodge price-memorization) and asked for skill (2) against a NEUTRAL baseline → an
  ABSOLUTE quality judgment, not a variant one. The entire "variant" — the edge — was removed by construction.
  **Fix (memorization-safe): feed the DETERMINISTIC PIT implied expectations from `expectations_inversion` (an
  implied 5y CAGR / margin, not a memorized price) and ask "the market is pricing X; is that too high/low given
  the evidence?"** That is the actual 1B task and it is cutoff-clean.
- **FLAW 2 — a scalar collapsed the structured thesis.** 1B/Pitch = consensus belief → why wrong → KPI →
  catalyst → EV. We compressed all of it to one number with no reasoning scaffold. The structure IS the edge.
- **FLAW 3 — no KPI isolation.** Mauboussin (*Measuring the Moat*): be right on the 1-2 variables that drive the
  stock. We fed generic filings and asked a generic beat/miss → the model averages over everything and dilutes.
- **FLAW 4 — EV/convexity never captured; the SCORING metric is wrong for 1B.** 1B: frequency ≠ expected value;
  edge lives in asymmetry. `realism_score` is directional; IC/rank-correlation is BLIND to convexity. A name can
  miss often yet carry huge convex upside (good EV) — invisible to an IC test. This is the same blind spot as
  the untested 1D/Bessembinder skew dimension.
- **FLAW 5 — horizon mismatch.** Scored vs 180d, but expectations-revision / variant-perception theses resolve
  over the time-to-catalyst (often 1-3yr; 1C time-arb). 180d measures noise, not thesis resolution.
- **FLAW 6 — orthogonalization may strip real edge.** A legitimate "priced-wrong" call co-moves with value;
  forcing orthogonality to QV removes the part of the analytical edge that expresses through cheapness.
- **FLAW 7 — thin evidence.** Item 1A + MD&A + guidance truncated to ~3800 chars ≠ the segment/unit-economics/
  competitive-structure depth 1B actually uses; truncation may cut the material passage.
- **FLAW 8 — single-shot, no adversarial pass.** 1E's ritual is pitch → adversarial challenge → revise. The F1
  judge emitted one score with no bear/bull pressure test, using none of the LA's adversarial machinery.

**Conclusion: F1 tested "can an LLM grade absolute business quality from thin filings on a 180d horizon with a
convexity-blind metric" — NOT "can an LLM identify where the market's PRICED expectations are wrong." The 1B
null is not earned.** The faithful test (call it **F1′ — the variant-expectations test**) fixes ≥ FLAWS 1-5:
show the deterministic PIT implied bar, require a structured belief→KPI→catalyst→EV output, score on a
catalyst-length horizon with a convexity-aware metric (e.g. long-short decile *return*/skew, not IC). This is a
materially different and more faithful test, and it is the pre-registered next step for 1B.

### 3.3 F1′ RESULT (2026-07-19, `variant_expectations.py`) — faithful 1B is null-to-negative (underpowered)

Built `variant_expectations.py` fixing FLAWS 1-5: shows the DETERMINISTIC PIT implied bar (implied 5y CAGR /
terminal margin / durability from `expectations_inversion` — de-anchored numbers, cutoff-clean), requires a
structured `{key_kpis, divergence, magnitude, confidence}` output, signal = divergence×magnitude×confidence
(EV), scored by winsorized L/S quintile RETURN + top-quintile skew (convexity-aware, not IC). Two debugging
finds: (a) a UNITS bug — `implied_5y_cagr`/`terminal_margin` are FRACTIONS (0.049=4.9%); pre-fix the model saw
a broken ~0% bar and rubber-stamped "beat" everything; fixed (×100), and the bar has healthy cross-sectional
spread (CAGR −5%..+37%, mean 12%). (b) a hard DATA constraint — the Item 1A/MD&A evidence backfill only reaches
back to 2025-07 (738 syms; ~10-20 before), so the full 365d-horizon fix collides with the evidence window; best
achievable = 6 monthly anchors 2025-07..2025-12 at 210d (still 2× F1's anchors + longer than 180d).

**Result (n=314, 6 anchors, 210d, easy_games):** IC signal +0.0237, orthogonal-to-QV +0.0221 — same tiny ~0
zone as F1/F2/F3. **EV-signal L/S quintile RETURN = −2.8% (t=−0.79)** — the confident "beat-the-bar" calls
UNDERPERFORMED (not significant). The positive-IC / negative-tail-return split = the signal is NON-MONOTONIC in
the extremes (the strongest "beat" calls held real losers) → no tradable convex edge. Contamination corr(named,
blind) fell to 0.36 (vs 0.84-0.87 in F1) but IC_named +0.038 ≈ IC_blind +0.033 → identity changes the judgment
without adding predictive power.

**VERDICT: the 1B null is now EARNED.** F1's flaws were real (units bug, absolute-not-variant, convexity-blind)
and fixing them did NOT rescue 1B — the faithful variant-expectations test is null-to-negative. Caveat, stated
honestly: still underpowered (6 anchors, 210d, t not significant; the ideal 1-3yr catalyst horizon remains out
of reach until the evidence backfill deepens AND the 2025-07+ anchors' 365d returns realize over 2026-2027).
The correct instrument for an underpowered-but-live thesis is the program's designated arbiter — the FORWARD
LEDGER (persist the variant signal, score live at 365d) — NOT more backtest bites (p-hacking risk). Across F1,
F1′, F2, F3 the analytical + behavioral/structural edges do not beat the spine even when tested faithfully.

> ═══ SUPERSEDED (2026-07-21) — the F1′ "earned null" above was a DATA ARTIFACT ═══
> The 3.3 verdict was reached on STARVED data (thin/recent company-self-reported filings only, 210d, ZERO
> independent data). The founder's read — "check if we're data-bottlenecked before falling back to the forward
> ledger" — was correct. CYCLE 2 (see `~/.claude/plans/drifting-swimming-hopcroft.md`, "CYCLE 2" + "PHASE B
> VERDICT") un-starved the test: deep EDGAR filing backfill (2024 narrative coverage 48→450 syms, ≥90% gate
> met) + a PIT independent-data mosaic (`services/api/app/evals/evidence_pack.py`: Layer A tilt + street
> ratings/revisions, both made historical this cycle). Re-run well-fed at 365d (`variant_expectations.py`
> `use_pack=True`): the sign FLIPPED positive + convex, and the **orthogonal-to-QV IC = +0.082, ROBUST at power**
> (n=559, 19 monthly anchors), contamination-CLEAN (blind ≥ named = not memorization) — competitive with the
> best deterministic factors (quality +0.086). VERDICT NOW: 1B is a validated FEATURE-grade signal (not a
> confirmed standalone strategy — L/S t=1.64), single-regime (2024-25 only) so its durability is forward-only.
> It plugs into Phase C's sector desk as a within-sector LLM feature. The "across F1/F1′/F2/F3 nothing beats the
> spine" line above is OBSOLETE for 1B specifically.
