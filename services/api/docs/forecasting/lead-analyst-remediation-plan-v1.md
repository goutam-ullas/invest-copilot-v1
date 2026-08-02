# Lead Analyst remediation plan v1

Addresses the 15-item fallacy catalog in `lead-analyst-stack-review-v1.md`
(branch `claude/la-stack-review`, `f16069b5`). Status audited 2026-07-30.

> **CURRENT NEXT STEPS ARE AT THE END OF THIS FILE** — see
> *"2026-08-02 — journal, and the next steps rewritten from the current state"*.
> The phase plan below is the original design and its **ordering and Phase 3
> recommendation are superseded** by that section. Index of everything settled,
> open, killed and superseded across this workstream:
> [`HANDOVER-2026-08-01.md`](HANDOVER-2026-08-01.md).

**Closed: F2, F8, F9, F10, F11, F12, F13, F15. Partial: F5 (step (a) done — the
divergence is now measurable; step (b) deliberately not taken), F14.
Open: F1, F3, F4, F6, F7.**

> **STATUS LINE CORRECTED 2026-08-02.** It read "Open: … F9, F10, F11, F12, F13"
> and was audited **2026-07-30** — the same day Phases 1 and 2 were implemented.
> The commits (`d155fd4d`, `6a623a79`, `00bd8a79`, `1e4392be`, `9e550d49`,
> `9c875313`) landed after the audit and the line was never refreshed, so the
> 2026-08-02 next-steps section below inherited it and listed six closed items as
> "the highest-value *build* work here". Verified rather than assumed: 43 tests in
> `tests/test_la_artifact_honesty.py` + `tests/test_la_gate_enforcement.py` pass,
> and unwiring F12's external check fails
> `test_the_check_is_wired_into_the_reconciler_not_just_defined` — the suite
> distinguishes "defined" from "enforced".

The first two closed items (F2, F8) were both *measurement* fixes — the calibration
loop now resolves (1,659 verdicts, 247 accuracy rows) and the reverse-DCF no longer
inflates the implied bar on user-facing rows. That was the right order: you cannot
fix a verdict you cannot score.

The six that followed (F9, F10, F11, F12, F13, F15) are the **artifact-honesty and
gate-enforcement** work, all landed 2026-07-30. What remains open is independence
(F1, F3, F4 — now better served by the accruing `blind_reconcile:v2` arm than by the
two-pass rebuild) and the product decisions (F6, F7).

---

## Organising principle

The ten open items are not one problem. They fail in four different ways and want
four different fixes, and the ordering below is a dependency order, not a priority
list.

| class | items | fix mechanism | LLM spend |
|---|---|---|---|
| **A. The artifact misstates its own precision** | F9, F10, F13 | local deterministic edits | none |
| **B. The pipeline does not enforce its own gates** | F5, F11, F12 | plumbing + enforcement | none |
| **C. The verdict is not independent** | F1, F3, F4 | architectural (two-pass) | yes |
| **D. Two engines, neither fresh** | F6, F7 | a product decision, then a run | yes |

Class A is free and directly user-visible. Class B makes Class C measurable —
without it, an independence fix cannot be told apart from an enforcement gap.
Class C is the item originally flagged and the only one that changes what the
product *is*. Class D is a decision that is currently being made by default.

**Sequencing constraint that dominates everything:** F1's fix cannot be validated
until the consensus-independence telemetry (R6) is clean. Its first read was
inconclusive because of a 0.35×spot target clamp and garbage street PTs (SPCX
+707%). So Phase 3 has a hard prerequisite in Phase 0.

> **CORRECTED 2026-07-31 — this prerequisite was overweighted.** The clamp landed and
> R6 was re-read on clean data. De-contaminating moved Spearman ρ from **0.49 to
> 0.470** — a 0.02 move on the headline number. The clamp fix was still worth doing
> (three symbols were publishing a clamp constant as if it were a valuation, a real
> product defect), but as a *measurement* prerequisite it was immaterial, and a whole
> phase was sequenced behind it.
>
> The real gate is **sample freshness**, which this section did not name. At the
> clean read, 33 of the freshest-row-per-symbol set were `lead_analyst` rows dated
> **2026-06-01 → 07-01** — four to eight weeks old, not one stale batch. ρ measured on
> that cross-section describes what the pipeline concluded a month ago.
>
> **Phase 3's gate is therefore: re-read R6 after the `ru:v2` coverage refresh.**
> That is Phase 4 work (F6), which makes the plan's phase ordering partly wrong too —
> a coverage refresh is not merely a product fix, it is the instrument Phase 3 depends
> on. Credit: raised by the fund/portfolio review session.

---

## Phase 0 — land what is already in flight (no new work)

1. Merge the two spawned sessions: ADR revenue gap (`task_6f7276f1`) and the
   `is_demo` flag (`task_bd40385a`).
2. Land `task_4141d479` — the 0.35×spot target clamp. **This is the R6 blocker.**
   Until it lands, any independence measurement is contaminated and any Phase 3
   result is uninterpretable.
3. Review + merge `claude/model-upgrade-claude5`. Note it changes LA behaviour on
   the next deploy (`LEAD_ANALYST_MODEL` is unset on Fly, so the code default
   applies). Do NOT repoint `arm_registry` — that forks the accruing arms.
4. Fix the dev `.env`, which pins three model vars to the 404'd
   `claude-sonnet-4-20250514`.

**Gate:** clamp landed and verified before Phase 3 starts.

---

## Phase 1 — artifact honesty (zero LLM spend, ~1 session)

> **DONE 2026-07-30** — `d155fd4d` (F13, F10), `6a623a79` (F9, F15), `9e550d49`
> (F9 completeness, F10 record). Covered by `tests/test_la_artifact_honesty.py`.
> The specifications below are kept as the record of what was asked for; they are
> no longer a to-do list.

Cheapest real trust wins in the stack. All three are deterministic and testable.

**F13 — guidance category error.** `lead_analyst.py:1580` labels a
consensus-beat-rate block "MANAGEMENT GUIDANCE TRACK RECORD" and instructs the
model to discount guidance by it. Chronic sandbaggers score as maximally credible.
Relabel to what it measures ("consensus beat rate") and adjust the prompt line.
*Verify:* a fixture where a company beats every quarter must no longer read as
"credible guidance"; assert the prompt string does not claim management provenance.

**F10 — view/target incoherence.** NEUTRAL rows carry +98%/+46% upside to their own
target. `_pick_canonical` sorts an inverted triad instead of rejecting it, and the
divergence check "never flips the view — only surfaces the tension". Reject
inverted triads, and when `expected_price` is null do not publish a `target_base`
that contradicts the label.
*Verify:* seed low>base>high → refused, not silently sorted; seed NEUTRAL with
+98% upside → the row does not publish.

**F9 — undated targets.** Nothing defines the horizon of `target_base`, yet the
blend mixes a 5y DCF, NTM multiples and a 12m sell-side PT into one number quoted
to cents, and `time_to_catalyst_days` (~50d) sits beside it. Attach an explicit
horizon to every published target and refuse to blend legs whose horizons differ
without recording the mix.
*Verify:* every persisted target carries a horizon; a blend of mismatched-horizon
legs records its composition rather than hiding it.

**Also here:** F15 doc drift — freshness is 30 days in config, 7 in CLAUDE.md, and
`reasoning_artifact` applies no SQL filter at all. Pick one number and make the
other two follow it.

---

## Phase 2 — enforce the gates that already exist (zero LLM spend, ~1 session)

> **DONE 2026-07-30 except F5 step (b)** — `00bd8a79` (F12, F11), `1e4392be` (the
> F11 authorship map ran backwards), `9c875313` (F5 step (a)). Covered by
> `tests/test_la_gate_enforcement.py` and
> `tests/test_scorecard_divergence_persisted.py`. F5 step (b) — making the
> scorecard vote binding — is deliberately still open and waits on divergence-rate
> volume.

These are not new gates. They are gates the code already describes and does not
apply — which is the failure mode this whole session kept finding in my own work.

**F12 — the reconciler's missing external check.** Targets are validated against the
agent's *own echoed* per-scenario prices, never against the recorded
`run_scenario_valuation` outputs (written to `run_overrides` at
`analyst_tools.py:6170`, never read). A self-consistent fabrication passes today.
Read the recorded tool outputs and reconcile against those.
*Verify:* a run whose echoed prices differ from the recorded outputs must fail
reconciliation. This is the single highest-value item in Phase 2.

**F5 — scorecard is advisory.** No `_scorecard_called` check exists; skipping it has
no consequence. Persistence is now fixed (`diverges_from_derived` lands), so the
divergence is finally measurable. Two steps, in order: (a) measure the divergence
rate on real runs for a period; (b) only then decide whether to make it binding.
Do not skip to (b) — the vote gate may well be worse than the derivation.

**F11 — post-hoc machine authorship.** Caveats, falsifiers and narrative drivers are
synthesized on agent under-delivery, and thesis/variant/why_now are regenerated
wholesale after finalize. Mark machine-authored fields as such in the artifact and
surface it. If prose is generated rather than reasoned, the artifact should say so
rather than wear the voice of deliberate analysis.
*Verify:* a run with an under-delivering agent produces an artifact whose
machine-authored fields are flagged.

---

## Phase 3 — independence (the item originally flagged)

**Prerequisite (RESTATED 2026-07-31): the `ru:v2` coverage refresh, then an R6
re-read on fresh rows.** The original prerequisite — "the clamp must land" — is done
and turned out to move ρ by 0.02. Sample staleness, not clamp contamination, is what
makes the current reading uninterpretable.

**F1 — consensus anchoring, structural at the number level.** Consensus enters
concentrically: calibrator → DCF base growth → 3 of 5 blend legs (`consensus_pt`
deliberately raised 0.15→0.30, `analyst_tools.py:4589-4606`) → the scenario ladder
maps bear/base/bull onto the Street's own PT low/mean/high → prompt reminders →
a delta gate that taxes divergence and charges nothing for agreement. Prod: median
|target−PT|/PT 10.4%. Differentiation lives in prose, not price.

Prompt-level "ignore the anchor" is *proven useless* — that is what the
cutoff-leakage work established. So the fix is architectural:

**R7 blind-then-reconcile, two-pass.** Form assumptions with consensus and spot
price withheld → reprice deterministically → then reveal consensus and require a
falsifiable reconciliation. This is the same shape as the af signal that actually
worked (independent LLM assumptions repriced through a deterministic kernel,
orth-IC 0.106 vs QV) — the one architecture in this codebase with measured LLM
alpha.

*Validation, pre-registered before the run:* the primary readout is the R6
independence gate on clean data — ρ between our implied value gaps and the
Street's, plus median |target−PT|/PT. Two-pass must move ρ materially or it has
failed. Second arm accrues to the forward ledger as a NEW arm id (never an edit).

**F3 — no symmetric anti-over-bullish gate.** The bear fix overshot to
43.6/51.3/5.1; NEGATIVE is nearly extinct. The anti-NEUTRAL machinery is
one-directional by design (optionality dimension bull-framed at
`analyst_tools.py:6651-6656`, soft-POSITIVE at 3/6 votes, "a CAVEAT, not a veto").
Do this *with* F1, not before: if consensus anchoring is the cause and consensus is
buy-skewed, an independence fix may correct the distribution on its own, and a
symmetric gate bolted on first would mask whether it did.

**F4 — calibrator-fighting** is bounded and partially mitigated by the researcher
packet. Leave it; revisit only if F1's fix does not move it.

---

## Phase 4 — resolve the two-engine split (a decision, then a run)

**F7 — XE and LA disagree on the same symbol and the user sees whichever wins
`read_pref`.** AAPL currently: LA says NEUTRAL/$278/"modestly below Street", XE says
NEUTRAL-52/"fair value ~26% BELOW price". Same label, different stories, different
math. Worse, `hard_anchor_verdict` copies XE's *P(beat sector)* into the
*absolute-view* columns, and `track_record_engine` then scores it against absolute
±5% thresholds — a semantic overwrite that silently corrupts the track record.

The semantic overwrite is a **bug and should be fixed regardless** of the routing
decision. The routing itself is a genuine product choice:

- serve LA (rich: macro, news, policy, demand, supply chain — 25 tools) at higher
  cost per symbol, or
- serve XE (8 evidence blocks, no macro/news/policy) at near-zero marginal cost.

Today `XE_READ_PREFER_ENGINE=1` means **the thin path wins by default**, which is a
decision no one made explicitly.

**F6 — coverage.** One fresh row in seven days. `ru:v2` (122 names, representative,
sha `20375c1a…`) is built and ready; a full refresh is ~$12.20, showcase-only ~$0.90.
Whatever is decided in F7, the refresh should follow it, not precede it — refreshing
the thin path entrenches it.

---

## Phase 5 — re-baseline after the model upgrade

Claude 5 changes every verdict. Anything measured on `opus-4-8` is a different
system. So: land Phases 1–2 first (they are model-independent), then upgrade, then
re-run the R6 independence read and the verdict-distribution check so the new
baseline is measured rather than assumed. The accruing arms stay on `opus-4-8`
until new arm ids are registered.

---

## What this plan deliberately does not do

- **No new engines.** 251 exist; three are fully dark (`theme_engine`,
  `macro_regime_tilt`, `shared_management_analyst`). Wiring an existing validated
  engine into the LA beats building anything new, but it is still behind fixing the
  artifact that already ships.
- **No more DCF knobs for the KO/CSCO/TXN residual** (F2 gap B). The branch analysis
  concluded further knobs would erase real "expensive" signal. Let the forward
  ledger adjudicate.
- **No prompt-level anchoring fixes.** Measured as cosmetic.
- **No repointing of accruing arms.** Forks them and orphans the evidence.

## Honest expectations

Phases 1 and 2 are cheap, certain, and improve the artifact users read — but they
will not change a single verdict's direction. Phase 3 is the only work here that
could change what the product concludes, it is the most likely to fail, and its
result will not be economically validated until the forward ledger matures
(~2027-07). The correct success criterion for Phase 3 in the near term is the
process readout (independence ρ), not performance.

---

# Journal — 2026-07-31: the refresh landed, and it moved the problem

The `ru:v2` coverage refresh completed (90/103 coverable, error=0, ~$12). It was
run to clear F6 and to un-stale the R6 read. It did both, and in doing so it
relocated the engine problem — enough that the plan's Phase 3 is no longer the
right next build.

## What the fresh data says

**Degenerate-guard rate: 6/90 = 6.7%** (`base_pinned_to_low` ×4, `collapsed_band`
×2 — AAL, ARM, INTC, KR, SYY, TSLA). BELOW the 9.2% first estimated on stale rows.
An intermediate "~15%, 1.6× higher" reading was extrapolated from a single 20-name
chunk and was noise; recorded because acting on it would have delayed a fix that
should ship.

**Suppression is directionally safe.** Every suppressed row sits at EXACTLY −65.0%
— the 0.35×spot clamp floor. So suppression removes the *most* bearish rows, and
any surviving-sample bearishness is UNDERSTATED, not inflated. This was tested
rather than assumed, because the same composition trap had already caught the
pooled ρ below.

**R6, split by engine — the split was load-bearing:**

| engine | n | ρ | median abs diff | direction disagree | our gap vs street |
|---|---|---|---|---|---|
| `expectations_engine` | 82 | 0.180 | 48.1% | 72.0% | −25.8% vs +24.6% |
| `lead_analyst` | 21 | 0.348 | **9.7%** | **9.5%** | +22.8% vs +69.2% |
| pooled | 103 | 0.259 | 39.0% | 59.2% | −15.9% vs +33.7% |

Pooled ρ fell 0.470 → 0.259, which reads as a large independence gain. It is not:
the sample inverted from 33 LA / 14 XE to 21 LA / 82 XE, so pooled ρ moved because
the MIX moved. Reporting the pooled number alone would have been wrong in the
direction that flatters us.

## Two conclusions, pointing opposite ways

**F1 stands against the Lead Analyst, on fresh evidence.** 9.7% median divergence
and 9.5% direction disagreement — the LA agrees with the Street's direction ~90% of
the time and sits inside 10% of its number. The refresh did not dissolve the
anchoring charge; it sharpened it.

**XE's "independence" is a structural mispricing, not judgment.** −27.7% mean /
−35.7% median gap, 86% of names below spot — but the SPREAD is the tell (sd 31.9%):

| sector | n | mean gap | | sector | n | mean gap |
|---|---|---|---|---|---|---|
| Industrials | 14 | −46.3% | | Energy | 7 | **+5.4%** |
| Healthcare | 11 | −43.8% | | Basic Materials | 6 | **+27.9%** |
| Technology | 19 | −38.4% | | | | |

The most bearish names are quality compounders and premium-multiple growth (LLY,
SHOP, CAT, PANW, EW all −59% to −61%); the only names above spot are commodity
cyclicals (CDE +100%, AA +99%, LEU +70%, RGLD +43%). That is the reverse-DCF
premium-attribution signature: the kernel can place a valuation premium only in
revenue `g0`, so a premium multiple reads as an implausible growth requirement.
Fixes #1+#2 are LIVE and it persists.

The recorded KO/CSCO/TXN residual was accepted as "partly legitimate richness" on a
~14-name sample. At −46% mean on Industrials across the cross-section, that reading
no longer holds. It is a whole-population effect.

## What this changes in the plan

**The computation layer must be fixed before the judgment layer.** R7 is "LLM forms
assumptions → reprice deterministically". Repricing through a kernel that marks
quality compounders down 40–60% inherits that error wholesale, and any measurement
of LLM judgment would be taken through a broken lens. Building R7 first would burn
the spend and produce an uninterpretable result.

So Phase 3 is RE-ORDERED:
1. **3a (new, zero spend, deterministic): quantify and fix the premium-attribution
   defect.** Regress the gap on multiple / quality / growth to confirm the `g0`
   mechanism rather than several causes; test whether the exit-multiple and buyback
   channels are sufficient at cross-section scale, not on 14 names.
2. **3b: R7 blind-then-reconcile**, on a kernel whose errors are understood.

F7 (the XE-vs-LA read-path choice) is explicitly DEFERRED — it is a productisation
question, and the instruction is to build the right engine first and decide what to
productise later. Noting only that it stays open, and that neither engine is
currently a second opinion: one is anchored, the other is biased.

## Process notes worth keeping

- A "sweep" over a hand-written 1-element list left the most expensive script
  unmetered; an exclusion filter reading fewer key aliases than its extractor
  rejected HEALTHY rows; a coverage gate quoted a sector clause it never applied.
  All three read like coverage and were not.
- I nearly reported an engine-bias finding off **n=10**: an 8-hour query window had
  silently aged past the run (rows written 20:00–00:00, queried at 07:58), and I
  had reproduced the very alias bug just fixed elsewhere. **A filter that silently
  returns fewer rows looks exactly like a real finding.**

---

# 3a conclusion — the level bias is CONFIGURED, and its fit is unreproducible

3a asked whether the XE mispricing is one mechanism or several, so that R7 would
not be built on a kernel whose errors were unknown. Answer: **three**, and the
largest is not a modelling defect at all.

## What was measured (all deterministic, zero LLM spend)

**1. `g0` premium-attribution — CONFIRMED, explains part of the SPREAD.**
Monotone dose-response in valuation multiple:

| fwd P/E | 9.3–21.7 | 21.9–26.8 | 27.1–30.1 | 31.5–45.1 | 45.2–225 | 261–465 |
|---|---|---|---|---|---|---|
| mean gap | −15.1% | −16.4% | −32.9% | −35.8% | −40.5% | −44.8% |

EV/EBITDA r=−0.289, ROE −0.229, P/E −0.223; revenue growth +0.096 and EBITDA
margin +0.02 are ~nil. **A multiple story, not a growth story** — consistent with a
premium having nowhere to go but `g0`.

**2. Exit-multiple shortfall — REAL but NOT the lever. Hypothesis refuted.**
Every sector's engine exit multiple sits below traded (Industrials/Financials/
Comm-Svcs +78%, Tech +70% … Utilities +5%). But lifting it halfway moved the
published level by only **1.2pp mean** against a 25–40pp defect, and CAT moved the
WRONG way (−60.4% → −64.7%) — a lever that can invert is not tunable.

Two reasons, both found afterwards: mature names blend 50/50 Gordon/exit, so a half
lift moves ~25% of terminal; and the binding scale is applied DOWNSTREAM of
`_sector_exit_multiple`, which is what I lifted. A kernel tornado (fixed drivers,
perturbed ctx) shows the kernel IS sensitive — `exit_mult +50%` → **+22.2% of
spot**, `wacc −200bps` → +33.5%, `g_term +200bps` → +25.0%. Kernel sensitive,
published output damped ~7×. That gap was the clue.

**3. THE DOMINANT MECHANISM — a hand-tuned prod env var with no provenance.**
`XE_FV_EXIT_MULT_SCALE_BY_SECTOR` scales tv_exit per sector inside
`run_dcf_distribution` (spine-only; the LA path is deliberately untouched). Prod:

| Health Care | Comm Svcs | Industrials | Energy | Financials | InfoTech | Staples | Cons Disc | Utilities | Materials |
|---|---|---|---|---|---|---|---|---|---|
| **0.35** | 0.60 | 0.65 | 0.70 | 0.75 | 0.78 | 0.85 | 0.90 | 0.95 | **1.00** |

plus a global `XE_FV_EXIT_MULT_SCALE=0.7`. Healthcare's effective terminal multiple
is ~15 × 0.35 ≈ **5.2×**. The ordering tracks the unexplained sector residual:
hardest-scaled sectors are the most bearish, and the two at ~1.0 (Materials,
Utilities) are bullish. **This is 3a's third mechanism.**

## Why it cannot be evaluated as it stands

- The fitted values appear **NOWHERE in the repo** — not code, not docs, not an
  artifact. One commit added the *reader*; nothing records what produced the
  *numbers*. The commit credits "the 3-way tuner"; no such tuner exists.
- The fit ran **2026-07-06 to correct a +50pp BULLISH bias**. The cross-section now
  reads **−27.7%**. A ~78pp swing. Whatever the fit was, it does not hold — and it
  cannot be re-run to check.

Fair to the original work: the engineering is careful (clamp [0.2,1.5], default 1.0
byte-identical, spine-only scoping, 21 tests), and its diagnosis is not obviously
wrong — a multiple BELOW today's traded level can still bake in expansion once
applied to grown-out year-N EBITDA. What is missing is not rigour in the code. It
is the derivation of ten constants that set every published valuation.

## 3a's recommendation — do NOT change the kernel

The kernel's parameters are sensitive and roughly sane; the level bias is
configuration. So:

**3a-i. Re-derive the ten scales against the current cross-section, and COMMIT the
fit** — script, target and resulting values in the repo, not in `fly secrets`. A
calibration constant with no reproducible derivation is how this drifted.

**3a-ii. Two decisions that precede the arithmetic, both judgment not technique:**
  * *What is the target?* "Unbias fair value against spot" makes the engine agree
    with the market on average. That is a defensible calibration, but it sits oddly
    with wanting a second opinion, and it is what took +50pp → −28pp. The choice
    should be explicit rather than inherited.
  * *Is a per-sector constant the right instrument at all?* Ten hand-fitted numbers
    with no provenance is the failure mode, not just the symptom.

**3b (R7) stays blocked** until the level bias is understood — not because the
kernel is broken, but because repricing LLM assumptions through a −28pp
configured offset would measure the offset, not the judgment.

## CORRECTION to the 3a conclusion (2026-07-31, same day)

**The section above calls the per-sector config "THE DOMINANT MECHANISM". That is
wrong, and the test that disproves it takes four minutes: force every scale to 1.0
and see what is left.**

| | median gap |
|---|---|
| prod (scales 0.35–1.00 + global 0.7) | −35.7% (n=84) |
| all scales forced to 1.0 | **−24.0%** (n=30) |

The config carries roughly **12pp of a ~36pp bias — about a third.** Two-thirds
originates in the model. It is a meaningful contributor, not the cause.

**How the error was made:** the evidence was real — the scale ordering does track
the sector residual, and the constants do lack provenance — but I inferred
"explains the sector ORDERING" → "dominates the LEVEL". Different claims. The
ordering finding stands; the level claim does not. Same shape as every other
mistake in this session: verifying the thing found rather than the thing asserted.

**Second finding from the same run — sector heterogeneity is NOT purely configured.**
Unscaled: Industrials −43.1%, Consumer Defensive −29.9%, Technology −24.2%,
Healthcare −17.3%, Energy −0.6%. Real sector variation exists in the model itself.

**And a mechanism for why the old fit went stale.** Industrials is already the most
bearish sector unscaled, and prod scales it a further 0.65. The scales were fitted
when the engine was **+50pp BULLISH** — whichever sectors were most bullish then
took the heaviest suppression. As the underlying model drifted bearish, that
suppression stopped correcting and started compounding. A constant fitted to a
transient state, with no mechanism tying it to anything durable, is the failure —
not the arithmetic that produced it.

**Revised priority.** Re-deriving the scales is a ~12pp cleanup, worth doing and
still the right way to do it (fit committed, rank-independence guard), but it is
NOT the main event. The ~24pp model-side bias is, and the tornado points at the
levers with the right magnitude: `wacc −200bps` → +33.5%, `g_term +200bps` →
+25.0%, versus the exit multiple which moved the published level ~1pp.

**Caveats on the correction itself:** n=30 vs n=84 are different samples, and
`run_llm=False` exercises deterministic seats only, which may run more bearish than
the full path. The one-third/two-thirds split is approximate; the direction is not.

---

## 2026-07-31 — exit-mult provenance recorded; arms repointed to Opus 5 (arms:v2)

**Provenance note committed** (`444431f5`). The ten per-sector exit-multiple scales
now carry their own defect record in `_exit_mult_scale_for_sector`, enforced by
`tests/test_exit_mult_scale_provenance.py`: the values and their effect, the
**measured** ~12pp-of-~36pp contribution (about a third — "dominant" was my first
reading and it was wrong), why the fit went stale (fitted to correct a **+50pp
bullish** bias, so the then-most-bullish sectors took the heaviest suppression;
Industrials is now the most bearish sector even unscaled at −43.1% and is scaled a
further 0.65 — suppression stopped correcting and began compounding), and that the
level is **disputed rather than known-wrong** (CAPE at the 99th percentile of 155
years). Values deliberately unchanged.

**Arms repointed** (`b62d2908`). `claude-opus-4-8` → `claude-opus-5` as **new ids**
(`holistic:v2`, `structured:v2`, `blind_reconcile:v2`); v1 retired, not deleted.
Prompt/pack/elicitation identical, so v1→v2 is the model and nothing else. Done
before the first forward cell accrued — the only cheap moment.

Five defects surfaced, four **silent**: id-keyed sampler branches that skipped P3 as
"unmeasured" and scored zero sensitivity comparisons; id-keyed lookup tables whose
guard returned `[]` (indistinguishable from unparseable replies) with no request
sent; `llm_arms()` about to sample six arms; opus-5 unpriced so the spend gate quoted
$0.00; and `reasoning_model_for` labelling every arm with one global constant, which
would have published **false model provenance** on the Track-Along surface.

### Correction to this plan's own next-steps

"Start arm accrual to the forward ledger" was written as if it were a run. **It is a
build.** `arm_id` appears in no ledger module — `signal_forward_ledger` keys on
`model_version`. The convention the code now assumes is `model_version =
"arm:<arm_id>"`, which `forward_ledger.registered_arm_model()` parses.

### Open, unchanged

* `scales_off` as a ledger arm. Ordering verified: the scale is applied in
  `build_distribution` at step 1, but the seats at step 4 are **price-blind**, so one
  seat run can serve both variants — **zero additional LLM spend**. Needs a variant
  parameter threaded through `run_symbol`, not a config flip.
* The product question: whether publishing a known −24% level bias is acceptable
  while the ledger arbitrates.

---

# 2026-08-02 — journal, and the next steps rewritten from the current state

## What happened since 2026-07-31

**Kernel Phase 0 built; A+B enabled in prod.** `XE_INVERSION_MARGIN_START_LATEST=1`
and `XE_NWC_OPERATING_ONLY=1`. Aggregate implied-vs-consensus gap median
**+3.85 → +2.62pp**, `>20pp` 6 → 5, within-5pp 41 → 43 (n 86 → 88), guards 0/0.
Fix B resolved its defect signature outright (clamp-pinning **24.2% → 6.1%**). Both
baselines frozen and committed, so the change stays checkable.

**Fix C (the reinvestment identity) was arbitrated against outcomes, failed, was
repaired, and is still OFF.** v1 destroyed invertibility on **238 of 736** panel
cells (−32%, uniform across nine anchors; ADI/ELV/MDT lost all nine) because the
Gordon terminal capitalised a *transitional* year-5 growth charge into perpetuity
and the cap §2.4 of the constraints programme mandated was never implemented.
Repaired in `df7566d6` (terminal charged `g_term/ROIC`, reinvestment capped at 80%
of NOPAT): ru:v2 n **88 → 90**, retained 87/88. **Validated on ru:v2, not on the
9-anchor panel** — ADI and ELV are not in ru:v2 at all.

**The first LLM-arm anchor accrued and sealed.** 136/141 cells, three arms,
`verified=True`, **$5.08**. Monthly accrual is now a durable scheduled task, first
fire **2026-09-01**, ~12 cohorts before the 2027-07 kill date.

**Two "promising leads" were killed** — the fade parameter `lam` (median |σ·J| 10.4
vs g0 131.5; freezing it moves the gap **0.00pp**) and TTM margins (+0.34pp, and
**PANW moves the wrong way**). Six causes now measured against the tail, none
explanatory.

**The implied bar's +0.16 was audited and is a STYLE EXPOSURE.** Raw +0.172 →
**+0.079** against QV+momentum (CI90 [−0.008, +0.154]) → +0.039 with size/sector,
against a **measured null of +0.056 on these cells**. ρ −0.53 to QV, +0.30 to
momentum; the only negative anchor is 2022. A survivorship-free anchor-time
universe attenuates it **2.7× at matched size**.

## The three facts that should drive everything below

1. **The kernel's `value_gap` has no measurable skill in either direction.** C2
   −0.018, CI90 [−0.080, +0.048], 4/9 anchors positive, inside the null band. Its
   raw −0.079 dissolves under residualisation, so even the apparent *anti*-skill
   was a style artifact.
2. **The instrument that would arbitrate kernel changes has no power.** Effective
   n = **9** anchor cohorts, and neither arm of the primary signal predicts. Two
   pre-registered studies both returned "inconclusive on outcomes" for this reason.
3. **The economic-constraints programme's rigorous version is not achievable.** TAM
   is not obtainable non-circularly; unit economics are not obtainable at any sane
   price; the share constraint's denominator is blocked on an **empty `fx_rates`
   table (0 rows)**; and the growth↔margin coupling is **measurably false**
   (corr 0.0013, n=41,103).

Together these say: *we cannot currently tell whether a kernel change is an
improvement.* Everything below follows from that, not from the original ambition.

## Next steps

### STOP (explicit, so momentum does not carry them)

* **Stop hunting a seventh cause of the implied-growth tail.** Six measured, none
  explanatory; expected value of a seventh is poor. Carry it as the declared
  `bar_quality` covariate until outcomes arbitrate.
* **Do not build the economic-constraints programme as briefed.** Two of three legs
  are unobtainable or false. The one survivor (C1, a survivorship-free margin
  *containment* band) is buildable — and should still **not** be built now, because
  its only honest acceptance criterion is outcome skill and the panel that would
  measure it has none. Revisit if and when an arbiter with power exists.
* **Do not enable fix C**, repaired or not, before the panel re-test.
* **Do not build fix A2 (TTM `margin_start`).** 0.34pp, adverse sign on the target names.
* **Do not build R7 (blind-then-reconcile) as specified.** Its plan was "LLM forms
  assumptions → reprice deterministically through the kernel". That kernel carries a
  ~−24pp model-side level bias and produces an output with **no measured skill**, so
  the readout would measure the kernel. Cheaper and already running: `blind_reconcile:v2`
  is one of the three accruing ledger arms and tests the same judgment claim against
  **outcomes** rather than against a broken lens. Let it read out first.

### DO — zero LLM spend, finite, each independently falsifiable

1. ~~**Re-test the repaired fix C on the 9-anchor panel.**~~ **DONE 2026-08-02**
   (`533f27c2`, [`fixc-repair-panel-retest-results.md`](fixc-repair-panel-retest-results.md)).
   Success criterion met: invertibility loss **−31.3% → −2.0%**, ADI 9/9→1, ELV and
   MDT →0, `capped_at_bound` 0/0. OFF arm reproduces the prior run bit-for-bit.
   Skill INCONCLUSIVE — the raw Δ (+0.041, CI90 excluding 0) passes every clause of
   the pre-declared rule but loses **71%** of itself under QV+momentum
   residualisation and both arms then sit at zero. **Flag stays OFF.**
2. ~~**Fix `assumption_formation.build_pit_kernel`**~~ **DONE 2026-08-02**
   (`ce07452a`). `margin_start` delegates to `xe._margin_now`; `s2c`/`maint_pct`
   passed through; five tests pin it, including that `_margin_now` actually switches
   in both flag states.
3. **Re-derive and COMMIT the ten `XE_FV_EXIT_MULT_SCALE_BY_SECTOR` constants, or
   delete them.** They carry ~12pp of a ~36pp level bias, were fitted 2026-07-06 to
   correct a **+50pp bullish** bias that has since become −28pp, and their derivation
   exists nowhere in the repo. Either outcome is acceptable; leaving ten
   underived constants setting every published valuation is not.
4. ~~**Commit or delete `implied_frontier.py`.**~~ **DONE 2026-08-02** — COMMITTED
   (`ce8019fe`, [`implied-frontier-measurement-2026-08-02.md`](implied-frontier-measurement-2026-08-02.md)).
   Median CAGR span **16.9pp** over 74 of 122 ru:v2 names (80% of the invertible
   set), so the tie-break the point solve hides is load-bearing. The measurement
   found a real defect first — 7 names returned a one-point "range" — now guarded by
   `_MIN_POINTS=3`. **Not wired into any read path**; publishing a range instead of a
   number remains a product decision, and it belongs with the DECIDE item below.
5. **Build `scales_off` as a ledger arm.** Zero additional LLM spend (the seats are
   price-blind, so one run serves both variants); needs a variant parameter threaded
   through `run_symbol`. This turns the level-bias question into something outcomes
   can answer instead of something we argue about.
6. ~~**Phases 1 and 2 of this plan (F13, F10, F9, F12, F5, F11)**~~ **ALREADY DONE —
   this item should never have been written.** All six landed **2026-07-30**, two
   days before this section was drafted: `d155fd4d` (F13, F10), `6a623a79` (F9,
   F15), `00bd8a79` (F12, F11), `1e4392be` (F11 fix — the authorship map ran
   backwards), `9e550d49` (F9 completeness, F10 record), `9c875313` (F5 step (a):
   the scorecard persisted next to the derived view so divergence is measurable).
   43 tests cover them and pass.

   F12 in particular — named here as "the single highest-value item in Phase 2" —
   has been enforced since `00bd8a79`: `_echo_vs_recorded_errors` compares the
   agent's echoed scenario prices against the recorded `run_scenario_valuation`
   output at 2% tolerance, wired in last and unconditionally, with a test that
   fails if it is defined but not called.

   **How the error was made:** this section inherited the file's status line, which
   was audited 2026-07-30 and never refreshed after that same day's commits. The
   lesson is the one this document keeps recording — verify the thing asserted, not
   the thing remembered. Checking cost one grep.

   **Genuinely still open from Phase 2: F5 step (b) only** — whether to make the
   scorecard vote BINDING. Step (a) deliberately precedes it: measure the
   divergence rate on real runs first, because the vote gate may well be worse than
   the derivation. That is a measurement waiting on volume, not a build.

### DECIDE — a product call the evidence now supports

**Stop surfacing the implied bar and the value gap as a valuation read.** Not a
research finding to sit on: on 736 cells the bar is mostly a style score
(ρ −0.53 QV / +0.30 momentum) whose apparent predictive sign is the *opposite* of
"high implied growth ⇒ expensive ⇒ avoid", and the gap itself is noise. Serving it
as a second opinion publishes a factor loading as a valuation judgment. This is
narrower than F7 (which engine wins `read_pref`) and does not wait on it.

### WAIT — and this is the point

The primary comparison resolves at **365d**. The arms accrue **monthly and
automatically**; the first outcome-bearing read is 2027-08 at the earliest, with the
pre-registered kill at 2027-07 (18 months). Between now and then the correct posture
is: keep the cadence firing, keep the seals intact, do not re-run a sealed anchor
date under `scope='full'`, and check `consensus_vintage_pinned` before pooling cells
from different anchors. Nothing in the DO list is urgent enough to justify breaking
that.

**Honest expectation, restated.** This plan's original Phase 3 was the only work
that could change what the product concludes, and it is now recommended against on
its own evidence. What is left is (a) making the artifact honest, (b) making the
instruments measurable, and (c) waiting for outcomes. That is a smaller programme
than the one this document opened with. It is the part that is arbitrable.

---

# 2026-08-02 (later) — journal: steps 1, 2 and 4 closed

**Step 2** (`ce07452a`) — `build_pit_kernel` now builds the same kernel production
runs. It read `ebitda_margin_avg` directly (ignoring fix A) and omitted
`s2c`/`maint_pct` (making the fix-C branch unreachable), so anything measured
through it returned a confident false null.

**Step 1** (`533f27c2`) — the repaired fix C re-tested on the 9-anchor panel.
Invertibility loss **−31.3% → −2.0%**; ADI 9/9 lost → 1, ELV and MDT → 0;
`capped_at_bound` 0/0. The OFF arm reproduces the 2026-08-01 run **bit-for-bit**
(736/736, max |Δ| 0.00e+00), so the only thing in motion is fix C's implementation.

The uncomfortable part is worth carrying forward. **Read literally, the
pre-declared rule now says ENABLE** — primary Δ +0.041, CI90 [+0.016, +0.068], every
clause satisfied. It should not be acted on, because a study that was pre-registered
and published *after* this one's pre-registration, on the same 736 cells, showed the
primary signal is largely a style score. Residualised on QV+momentum the Δ falls
**71% to +0.012** with a CI straddling zero, and both arms sit at zero skill — which
fires this study's own second inconclusive route verbatim.

That is a general lesson about pre-registration, not a one-off: **a pre-declared rule
is only as good as the statistic it names.** When a later measurement shows the
statistic is contaminated, the rule inherits the contamination. The defence against
motivated reasoning here is that the residualised rung was not chosen after seeing
the result — it is another committed document's primary rung, on the same cells,
about the same signal. The placebo (deterministic null, identical in both arms)
returns exactly 0.0 at every rung, so the machinery is not manufacturing the Δ.

**Step 4** (`ce8019fe`) — `implied_frontier.py` measured and committed. Median CAGR
span **16.9pp** across 74 names: the published "the market implies X% growth" is one
draw from a ~17pp-wide set, and the point solve does not sit at the middle of it
(flat-margin point vs published number: median 2.6pp apart, max 21.4pp). The
measurement found a defect before the commit — 7 names, NVDA among them, returned a
single grid point rendered as "21.1%–21.1% depending on the terminal margin" — now
guarded.

**It does not rescue the tail**, and that is the useful negative: PANW still demands
29.2% revenue CAGR against 14.7% consensus even granted +20pp of terminal-margin
expansion. A second, independent instrument agreeing that these prices embed
expectations no assumption set justifies.

## Still open, unchanged

Steps **3** (the ten exit-multiple constants), **5** (`scales_off` as a ledger arm)
and **6** (Phases 1–2, F13/F10/F9/F12/F5/F11). Step 3 is the one that is *not*
technique: the plan says re-derive or delete, while the provenance note committed in
`444431f5` argues against re-deriving from a single snapshot on the grounds that a
constant fitted to a transient state is what failed the first time. Those two
positions need reconciling by a decision, not by more measurement.

---

# 2026-08-02 (later still) — step 5 built, step 6 was already done

**Step 5 — `scales_off` (`01a129a0`, `bf172c60`).** The exit-multiple level-bias
question now has an arbiter instead of an argument: `run_scales_off_variant`
re-prices a published run with the per-sector scale disabled, **reusing its seats**,
and `persist_variant_ledger` writes it to `forecast_ledger` under
`expectations_engine:scales_off_v1`. Both seats resolve against the same realised
prices.

Two design decisions worth keeping:

* **A parameter, not an env flip** — the plan insisted on this and it is right. A
  flip is process-wide: it cannot produce both variants in one run, it moves the
  live product read as a side effect, and no stored row could say which setting
  produced it. The override rides on `prior["params"]["terminal"]`, so the
  aggregator's deepcopy carries it into the posterior pass for free.
* **NOT a registry arm**, which is what the plan's wording implied. Two reasons,
  and the second is decisive. First, `registration_sha()` hashes `ARMS`, and the
  registry's own rule is that adding an arm needs a new registration id — with 136
  cells already sealed under `arms:v2`. Second, and **measured**: the per-sector
  scale is applied only inside `run_dcf_distribution`; `exit_multiple_ctx_params`
  calls the shared `_sector_exit_multiple`, which the scale never touches. The
  inversion kernel, and therefore **every arm cell**, is untouched by these
  constants. A `scales_off` field on an arm cell would have recorded something that
  cannot vary — a vacuous check, the failure shape this repo has now hit twice.

Zero LLM spend is enforced rather than claimed: `run_symbol` accepts an injected
`seats` vector and a test fails if the variant pass calls the seat runner at all.

**Wired into `run_symbol_batch`** (`23282f4c`) behind `XE_SCALES_OFF_VARIANT_ENABLED`,
default OFF and unset on Fly. Leaving it uncalled would have reproduced the exact
failure this workstream opened with — a pre-registered comparison accruing nothing
because no writer ran. Enabling it is now one env var. It runs after the published
write, in its own savepoint, with its failures counted separately, so the
experiment cannot fail the row a user reads.

**Step 6 — already done, and the plan said otherwise.** See the corrected DO item.
All six of Phases 1–2 landed 2026-07-30, two days before the section that called
them "the highest-value build work here" was written. The bad status line was
audited the same morning those commits landed and never refreshed. One grep would
have caught it — which is exactly what the rest of this document keeps saying.

## What is actually left

| item | why |
|---|---|
| **F5 step (b)** | make the scorecard vote binding — a decision waiting on divergence-rate volume, deliberately sequenced after step (a) because the vote gate may be worse than the derivation |
| **F1, F3, F4** (independence) | superseded in practice: `blind_reconcile:v2` is accruing against outcomes, which is a better test than the two-pass rebuild |
| **F6, F7** | a product decision (which engine the user reads) plus a coverage run |
| **Step 3** — the ten exit-multiple constants | not technique. Now partly overtaken: `scales_off` turns it into a question outcomes can answer, which is the resolution the provenance note was reaching for |
| ~~The DECIDE item~~ | **DONE 2026-08-02** (`16ae6248`). `ReverseDcfCard` no longer colours the implied bar good/warn/bad, no longer subtitles it "High expectations", no longer paints the axis green→amber→red, and no longer colours the consensus gap by sign under a variable named `overvalued`. The numbers stay; the verdict does not. `tone` was removed from `StatTile` rather than left unused. **Not visually verified** — the preview server resolves `.claude/launch.json` from the session cwd and serves the main checkout, not this worktree |
| **Outcomes** | 2027-08 at the earliest. Everything above is small next to waiting |
