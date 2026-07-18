# Alpha Proposal v1 — The Expectations-Realism Engine (2026-07-18)

The find-alpha stream, on top of the FROZEN deterministic spine (`spine-spec-v1.md`). Goal: a signal that beats
the spine on RISK-ADJUSTED terms with genuine ALPHA — orthogonal to the purchasable factors AND the market,
non-memorized, PIT. Grounded in a substrate map (expectations engine, LLM extractors, memorization firewall) —
most of the machinery already exists.

---

## 1. The thesis (where alpha comes from)

Every stock is priced to **implied expectations** (near-term growth g0, durability/fade, steady-state margin) —
these are extractable DETERMINISTICALLY by back-solving the DCF from spot (`expectations_inversion:v1`, live). But
the deterministic expectations-gap COLLAPSES TO VALUE (proven, `expectations_spine.py`): "cheap" = "low implied
expectations." Value is smart-beta (spine).

**The alpha is the SECOND question the numbers can't answer: are those implied expectations REALISTIC?** Two names
equally cheap (same implied growth) split into:
- **Mispricing** — realistic expectations EXCEED the implied -> the market under-expects -> LONG.
- **Value trap** — implied expectations are STILL TOO HIGH given deteriorating reality -> SHORT.

Mechanical value CANNOT separate these (it traps in GFC / late-cycle — we saw this: value IC +0.002 in the GFC).
The separating information is QUALITATIVE and FORWARD: guidance trajectory + management credibility, competitive /
demand inflections, capital-allocation and disruption signals — the narrative BEFORE it hits the numeric factors.
That axis is exactly what an LLM reading filings/transcripts can judge, and exactly what value/quality/momentum miss.

=> **Signal = within an equally-cheap cohort, the LLM-judged "realistic vs implied expectations" gap.** Conditional
on cheapness -> orthogonal to value. Judgment (realism), not prediction (price) -> non-memorization-prone. Targets
MEGA-CAPS (where reverse-DCF is cleanest, deterministic factors are WEAKEST per C1 ~0.63, and filings/transcripts
are richest) — the deployable, high-capacity space.

---

## 2. Architecture (3 layers; LLM = JUDGMENT, never a return predictor)

**L1 IMPLIED (deterministic, BUILT):** `expectations_inversion.invert_expectations(as_of=anchor)` -> implied g0 /
fade / margin / 5y CAGR / growth_durability_pct per name. PIT on fundamentals (`company_facts` filed<=anchor).
Design AROUND the consensus-snapshot leak (fundamentals-only inversion, or the anchored `consensus_snapshot(as_of)`).

**L2 REALISM JUDGE (LLM; extractors BUILT, needs anchored reads + a judge prompt):** feed the LLM the QUALITATIVE
evidence dated <= anchor — transcript `forward_guidance` direction + multi-quarter `guidance_trajectory`,
`guidance_consistency.credibility_score` (deterministic mgmt track-record), `filing_sentiment.guidance_direction` /
tone deltas, `opportunities.consensus_priced_in` / `disruption_winner`, `risk.disruption_flag`, `secular_narrative`.
The LLM outputs a signed, bounded **realism score** ("are forward expectations more likely to be BEATEN or MISSED
vs a neutral baseline, given this evidence?") — WITHOUT ever seeing price, the implied numbers, the ticker, or the
fiscal period (memorization firewall). Structured/scored output (reuse the extractor schema pattern).

**L3 COMBINER + ORTHOGONALIZER (deterministic):** gap = realism_score judged against the implied richness (high
implied + low realism = short value-trap; low implied + high realism = long mispricing). Sector-neutralize;
**residualize against the QV spine + market beta** (so what remains is the orthogonal component). Rank -> L/S overlay.

---

## 3. The leakage firewall — two concerns, both about the FUTURE (revised 2026-07-18)

Two DISTINCT leakage concerns, neither of which requires anonymization:
- **(1) No post-anchor INPUTS:** feed only qualitative text dated <= anchor (anchored `<= anchor` reads), no price /
  implied numbers.
- **(2) No post-anchor TRAINING knowledge:** use a CUTOFF-MATCHED model on anchors strictly AFTER its training cutoff
  (GPT-4o ~Oct-2023 -> use 2024-2025 anchors, with a buffer). Then the model cannot know the future.

**If (1)+(2) hold, KNOWING THE COMPANY IS NOT LEAKAGE** — the model's knowledge of the business/competitors/history is
all pre-cutoff = pre-anchor = the legitimate context a real analyst at the anchor would have. So the PRIMARY run is
**NAMED + FULL CONTEXT** (cleaner AND stronger; it's the deployable config). Anonymization removes legitimate context
and is NOT the primary firewall.

- **Anonymization -> demoted to a DIAGNOSTIC arm (contamination check), not the signal.** It was a proxy firewall for
  PRE-cutoff anchors (where the model DOES know the future) — imperfect + context-destroying. Its one job now: on a
  supposedly cutoff-clean anchor, if NAMED predicts realized outcomes much better than ANONYMIZED, the cutoff is not
  actually clean (the model is smuggling post-cutoff knowledge via the name). On a truly clean anchor, named beats
  anon only via LEGITIMATE pre-cutoff context, not outcome-recall.
- **Validate real skill:** (a) `ff_alpha` — alpha must survive netting FF5+MOM (else repackaged value/quality).
  (b) ORTHOGONALITY — near-zero correlation to the QV spine + market. (c) NAMED-vs-ANON diagnostic — flags cutoff
  contamination (the ~0.238 named-vs-clean collapse is the reference for a leaky setup).
- **KEY INSIGHT:** the genuinely NEW information is the window BETWEEN the model cutoff and the anchor — recent
  filings/guidance the model could NOT have memorized (post-cutoff) but a PIT analyst WOULD know. Frame the judge as
  "given what you know about this company [pre-cutoff] + this FRESH evidence [cutoff->anchor], are forward
  expectations realistic?" Model's own knowledge = base; fresh extracted evidence = the edge/signal.
- **HARD CEILING (unchanged):** a DEEP-history cutoff-clean LLM backtest is IMPOSSIBLE (no model has a pre-2010
  cutoff). => LLM alpha is validated on the SMALL post-cutoff window + the FORWARD LEDGER (truly un-trainable), NOT
  25y history. The deep spine is the validated FLOOR; the LLM layer is a FORWARD-validated bet on top. Cutoffs are
  FUZZY -> use a buffer (2025 anchors), keep the anon diagnostic, and treat the forward ledger as the final arbiter.

---

## 4. Validation plan (sequenced, cost-aware, pre-registered kill criteria)

**Phase A0 [cheapest warm-up, nearly deterministic]:** guidance-credibility-weighted signal =
`guidance_consistency.credibility_score` x guidance direction, WITHIN the cheap cohort. Mostly deterministic (only
guidance direction is LLM-extracted). Tests the mechanism (does credible guidance-raising separate mispricing from
trap?) at low cost. Needs anchored reads + a modest historical guidance-direction backfill.

**Phase A [the real gate — cutoff-clean firewall pilot]:** the full L2 realism judge, ANONYMIZED, cutoff-matched
(GPT-4o on 2024-2026 anchors), on the MEGA-CAP cheap cohort (~top-500 by cap, the value-trap-prone half). Score:
orthogonal IC within the cohort + `ff_alpha` + anon-vs-named gap. **KILL:** if the anonymized cutoff-clean realism
judgment shows NO orthogonal alpha (IC~0) OR it's just memorization (large anon gap) OR it dies under FF5+MOM ->
the LLM-alpha thesis is FALSIFIED; the spine stands alone as smart-beta. Bounded LLM spend (hundreds of names x a
few anchors).

**Phase B [if A passes — the honest OOS arbiter]:** run the signal LIVE monthly, log to `forecast_ledger`, resolve
over weeks/months via `forecast_resolver`. Build anchored reads for all extractors + a modest cutoff-clean backfill
to add post-cutoff anchors. The FORWARD LEDGER (not any backtest) is the arbiter for deployment / public claims.

**Phase C [if forward-validated]:** productionize as a MEGA-CAP realism overlay on the frozen spine (the combined
book = spine market-neutral premium + orthogonal realism alpha). Feeds the product's "trusted second opinion" (the
value-trap-vs-mispricing call IS the "what do I believe about this held name" judgment).

---

## 5. What exists vs what to build

BUILT: `expectations_inversion` (implied), all L2 extractors (guidance/credibility/sentiment/risk/opportunity),
the anonymization arm, cutoff-matched OpenRouter (`_call_openrouter`), `forecast_ledger`+resolver, `ff_alpha`,
`forecast_significance` (sn_ic/MDE/anchor-block). TO BUILD (modest): anchored (`<=anchor`) reads for the extractors;
the L2 realism-judge prompt (blind, structured); the L3 combiner+orthogonalizer; the Phase-A firewall harness
(reuse v4_comparative_ranking + expectations_inversion + ff_alpha). Main NEW cost = the cutoff-clean LLM pilot spend
(bounded) + optional historical extraction backfill in Phase B.

---

## 6. Alternatives considered (recommend the above)

- **Guidance-credibility revision (A0)** — cheaper, weaker; use as the warm-up, not the headline.
- **Narrative/demand-inflection (the LLM H3)** — the deterministic H3 was capped ~0.01; the LLM version is untested
  but lower-prior. Fold in as an L2 evidence input, not a standalone bet.
- **Cross-entity / value-chain reasoning** — high-ceiling but hard to PIT + backtest; defer.
The expectations-realism gap is the recommendation: strongest orthogonality story, connects to the LIVE engine, and
attacks the exact failure of mechanical value (the trap) where the alpha is.

---

## 7. Honest framing

This is the FRONTIER and a genuinely uncertain bet — memorization is a real ceiling and the validation is FORWARD,
not backward. But it is the ONLY structurally-sound path to alpha-over-Street given everything proven this program:
deterministic factors are modest smart-beta; the untapped edge is qualitative judgment on the value-trap-vs-
mispricing question, in the mega-cap space, orthogonal to the factor zoo. First gate = the cheap, pre-registered,
cutoff-clean Phase-A firewall pilot: it either shows an orthogonal realism edge or it kills the thesis honestly.


---

PHASE-A PILOT RESULT #1 (2026-07-18, alpha_phase_a.run, ~$6, named cutoff-clean GPT-4o, TRANSCRIPT-ONLY evidence):
INCONCLUSIVE, LEANING NEGATIVE, UNDERPOWERED. n=51 judgments / 2 anchors (2024-12, 2025-06; 2024-06 dropped =
thin transcript coverage). IC realism vs realized -0.118; IC realism ORTHOGONAL-to-QV -0.096; corr(realism,QV)
-0.04 (orthogonal to value = good, but negatively predictive).
READ: NOT the hypothesized positive alpha, but NOT a clean kill either -- n=51 is noise-band, and TRANSCRIPT-ONLY
evidence likely measures PRICED-IN MANAGEMENT OPTIMISM (the bullish guidance spin the market already saw), not
REALISM. The negative sign is consistent with "sell the news": given only the bullish transcript, the LLM echoes
management. To judge REALISM the evidence pack MUST include the SKEPTICAL side -- risk factors (Item 1A), guidance
CREDIBILITY track-record (guidance_consistency), competitive/disruption flags -- which the transcript-only pilot
omitted (coverage was thin). DIAGNOSIS: the cheap gate de-risked correctly -> (a) covered cohort thinner than
hoped, (b) thesis untestable on transcript-only. NEXT DECISION: (A) invest in the fuller test = Haiku backfill of
risk+credibility+opportunity evidence over a broader cohort on the 2025 sweet-spot anchors + more names (~$30-50)
for a POWERED, skeptic-informed realism test; (B) treat the weak negative as a soft kill (spine stands alone);
(C) pivot (test the contrarian/priced-in read, or a different evidence design). Recommend (A) with a pre-registered
power target (n>=200) before concluding -- the pilot tested a strawman (optimism echo), not the thesis (realism).


---

PHASE-A PILOT RESULT #2 — POWERED, SKEPTIC-INFORMED (2026-07-18, ~$7). PRE-REGISTERED KILL FIRED = clean NULL.
n=238 judgments / 258 calls / 3 late-2025 anchors (2025-09, 2025-12, 2026-01; docs cohort ~120/anchor). Named
cutoff-clean GPT-4o, BALANCED raw evidence (Item 1A risk factors + MD&A + guidance -> fixes the transcript-only
strawman).
  IC realism vs realized +0.013 ; IC realism ORTHOGONAL-to-QV +0.0026 (~ZERO) ; corr(realism,QV) +0.04 (orthogonal
  to value = good, but no predictive power). CONTAMINATION DIAG (n=20): corr(named,blind)=0.84 (agree -> no ticker
  outcome-recall) ; IC_named -0.08 / IC_blind +0.06 (noise). -> a CLEAN null, not a leakage artefact.
VERDICT: at POWER (n=238), skeptic-informed, cutoff-clean, contamination-clean, the LLM realism judgment
orthogonalized to QV has ~ZERO predictive power on forward returns. THE EXPECTATIONS-REALISM LLM ALPHA THESIS, AS
OPERATIONALIZED, IS FALSIFIED. Per the pre-registered gate -> the spine stands alone as smart-beta; do NOT proceed
to the forward ledger on a null gate.
HONEST SCOPE: this falsifies THIS design (GPT-4o realism-score from filing evidence, orthogonal-to-QV, late-2025,
180d). It does not logically rule out ALL LLM-alpha designs -- but it WAS the pre-registered gate, and honest
science reports the null rather than fishing across variants (Goodhart). Any further LLM-alpha work must be a
DELIBERATE new pre-registered hypothesis, not a p-hack. CAVEAT: recent window is short (3 anchors) + QV itself is
negative here (-0.04) = a hard recent regime; but the ORTHOGONAL realism IC is ~0 regardless of QV's sign.
TOTAL alpha-stream LLM spend to a definitive kill: ~$13-15.
=> CONCLUSION OF THE PROGRAM: the deployable edge is the DETERMINISTIC SPINE (QV + trending-gated momentum) --
a real, market-neutral, diversifying, capacity-limited SMART-BETA engine (beats the S&P risk-adjusted, negatively
correlated). The LLM-JUDGMENT ALPHA path, tested rigorously at power, does NOT add. Both results are honest and
load-bearing.
