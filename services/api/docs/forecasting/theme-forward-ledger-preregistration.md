# Theme-Selection Forward Ledger — Pre-Registration

**Status:** PRE-REGISTERED, FORWARD-ONLY. Research-not-advice. Nothing here trades, sizes, or moves money.
**Committed:** 2026-07-28 (the clock starts at the sealed anchor date; see the sealed artifact).
**Code:** `app/research/theme_forward_ledger.py` (the `PRE_REGISTRATION` dict is the machine-readable twin of
this doc and travels *inside* every sealed row).
**Sealed artifact:** `docs/forecasting/artifacts/theme_forward_ledger_v1_<anchor>.json` +
prod table `theme_forward_ledger` (Neon).
**Parent memo:** `docs/forecasting/multibagger-llm-analyst-and-theme-pod.md`.
**Track:** deliberately SEPARATE from the market-neutral fund (`claude/zen-haslett-8db032`) and any sealed
fund book. This ledger measures ONE thing: whether the LLM theme surface has real *selection* skill.

---

## 0. Why this document exists (and is written *before* any return is observable)

Two findings from the parent research session make this the **only honest way** to ever validate the
LLM theme / "picks & shovels" surface:

1. **The deterministic multibagger screen is a documented NULL.** Under clean hygiene, the small+growth+quality
   convexity lift collapses (top-5% 5y mean *below* base; 0% 10x hits). Fundamentals can't see the exogenous
   wave + re-rating that make multibaggers.

2. **The LLM knowledge-cutoff trap was MEASURED, not assumed** (`cutoff_leakage_diagnostic.py`): on a frontier
   model, PIT ("act as if it's 2015, don't use future knowledge") prompting is **cosmetic** — the model recites
   the actual future winners (NVDA/TSLA/CRWD…) *while setting* `used_only_pit_info: true`. PIT∩Oracle overlap
   was 0.43–0.54 on Sonnet. **⇒ Any historical LLM pick-backtest is INADMISSIBLE.**

The problem **cleaves** and only the honest half is measured here:

| Half | Task | Status |
|---|---|---|
| **Comprehension** | theme → value chain → non-obvious 2nd-order names, sized | present-tense, cutoff-safe, validatable **today** (`theme_exposure_scorer.py`) — already shown to work |
| **Selection / timing** | *which* exposed name outperforms / 10x's | cutoff-contaminated **and** slow (3–7y) → **forward-only is the sole arbiter** — this ledger |

**The pre-registration is the point.** Because the metric, benchmark, horizons, and kill criterion are fixed
here *before* any forward return exists, they cannot be moved later to manufacture a positive result. This is
the discipline that caught the deterministic mirage.

---

## 1. What is sealed (per theme, at the anchor date)

For each of the **10 fixed durable themes** (AI compute, GLP-1, grid electrification, reshoring, cybersecurity,
nuclear/SMR, defense, commercial space, water, aging demographics), the LLM scorer (cheap Haiku, cached) emits
a value-chain map. Each named ticker is **symbol-resolved** (the memo's ~18% name↔ticker fix: EATON→ETN,
TSMC→TSM, WESCO→WCC) against `sharadar_tickers`, then **mechanism-verified** by a second cheap Haiku
fact-check (present-tense, cutoff-safe) that DROPS names whose stated mechanism is factually wrong for that
company (e.g. **EME=EMCOR construction, NOT optical transceivers**; **ARE=Alexandria life-science REIT, NOT
semiconductor-fab real estate**). Every dropped name — unresolved, wrong-mechanism, or no-price — is **logged**
(no silent survivorship).

From the survivors we seal, with **entry prices from `sharadar_sep.closeadj` (survivorship-free)**:

- **(A) `llm_selected`** — the surface's actual pick: `(pure_play ∪ second_order) − already_crowded`. The
  crowded names are **DOWN-RANKED (subtracted)** even when the model *also* listed them as pure-plays (so the
  two obvious GLP-1 drug makers, or the mega-cap utilities in "grid", do **not** sneak into the selection).
  Equal-weight.
- **`second_order`** — the distinctive non-obvious "toll-booth" names (made crowded-disjoint).
- **`crowded`** — the consensus names the surface down-ranked (the secondary contrast).
- **`control_universe`** — the **INDEPENDENT** control pool: currently-listed US-equity **peers in the SELECTED
  names' industries** (from `sharadar_tickers.industry`), above a Nano/Micro hygiene floor
  (`scalemarketcap ≥ "3"`). This is defined by industry membership, **not** by the LLM naming the names, so it is
  a clean "random same-industry name" and **never degenerates** (230–1,413 names/theme in the sealed run).
- **(B) `random_control`** — **K = 30** within-theme random baskets, each the same size as `llm_selected`,
  drawn from `control_universe` with a **fixed, recorded seed** (`MASTER_SEED ^ hash(theme)`), so the draws are
  reproducible and tamper-evident. The control return = mean over the 30 baskets. (Falls back to the LLM-named
  exposed set only if a theme's peer pool is too thin — recorded as `draw_pool_kind`.)
- **Benchmarks** `SPY` (cap-weight) + `RSP` (equal-weight S&P), snapshotted at entry.
- **Falsifiers**, the LLM rationales, grounding stats, and a **`seal_digest`** — a sha256 over the canonical
  basket + entry-price + seed content. Any faithful re-derivation with the same seed reproduces the digest.

**Why baskets, not single names:** the deterministic null's killer was the *median* pick imploding; a basket
diversifies idiosyncratic implosions while keeping right-tail exposure. **Why a within-theme random control:**
it isolates *selection* skill from "the theme just went up" — the whole question.

---

## 2. The pre-committed metrics (fixed; do not edit after the anchor)

**PRIMARY — selection edge.** Per theme, at each matured horizon:

```
selection_edge  =  return(llm_selected basket)  −  mean over K of return(within-theme random basket)
```

where the random baskets are drawn from the **independent industry-peer `control_universe`**. Aggregate = the
mean of per-theme edges.
- **POSITIVE** ⇒ the LLM's selection beat a coin-flip among *same-industry peers* → real selection skill.
- **≈ ZERO** ⇒ the model only *comprehended* the theme (it went up); it added **no selection edge**. Still a
  useful discovery surface, **not** a picker.

**SECONDARY — the down-rank hypothesis (a leading indicator).**

```
second_minus_crowded  =  return(second_order basket)  −  return(crowded basket)
```

The explicit "non-obvious toll-booth beats the consensus mega-cap the surface down-ranked" test.

**Benchmark context.** Basket returns are also reported vs `SPY` and `RSP` — for market-relative context, not
as the primary bar (the primary bar is the *within-theme* control, which nets out theme beta).

**Return convention (survivorship-free).** Equal-weight; per name `p_h / p_0 − 1`, where `p_0` = latest adj
close ≤ anchor and `p_h` = latest adj close ≤ anchor+h. A name that **delists** before the horizon keeps its
last available adjusted close as terminal value (≈ deal price for buyouts, ≈ near-zero for failures) — the
honest paper outcome. A name with no post-entry price is dropped-with-log (unmatured/unpriceable), never
silently treated as flat.

**Horizons (calendar days):** `18mo = 548`, `3y = 1096`, `5y = 1826`.

---

## 3. Timeline, leading indicators, and the KILL CRITERION

**At 18 months** (the first honest *leading* read — not conclusive, but directional):
1. Is the PRIMARY `selection_edge` trending positive across themes?
2. Is the SECONDARY `second_minus_crowded` positive?
3. Is each theme's filing mention-fraction still rising (the deterministic detector confirms the wave is real)?
4. Are the pre-registered **falsifiers** firing or quiet?

**KILL CRITERION (set in advance, so it can't be rationalized away):**
> If at **18 months** the PRIMARY selection edge is **NOT positive** across themes **AND** the SECONDARY
> (`second_order − crowded`) is **NOT positive**, **STOP.** The value is purely the comprehension/discovery
> surface — a real but modest product win — **not** selection alpha. Do not keep waiting for 5y to rescue it.

**Verdict at 3–5 years:** the `llm_selected` / `second_order` basket must beat the within-theme random basket
on a survivorship-free, risk-adjusted basis (net of hygiene floors) for the selection skill to be **REAL**.
Merely matching "own the theme" = no selection edge.

---

## 4. Hard rules (non-negotiable)

- **NEVER trades or sizes a position.** This is a paper measurement record; a human forms any conviction.
- **Comprehension success is NEVER sold as selection evidence.** The scorer finding real, non-obvious names
  (validatable today) says nothing about *which* name outperforms (this ledger, forward-only). Kept separate.
- **Leak-proof by construction.** At anchor = today, the forward return is unrealized, so no model of any
  training cutoff can leak it. That is *why* forward-only is admissible where historical backtests are not.
- **Survivorship-free + logged drops.** `sharadar_sep.closeadj`; every dropped name recorded.
- **Cutoff guardrail stays armed.** Before **any** *historical* LLM evaluation is ever proposed, re-run
  `cutoff_leakage_diagnostic.py`; if PIT∩Oracle overlap is high, the evaluation leaks → reject it. **Only this
  forward ledger counts.**

---

## 5. The honest deliverable, stated plainly

The deliverable of *this* task is **not a performance number** — it is that **the clock is running and the
rules are sealed**. The first directional read is ~2028 (18mo); the verdict is ~2029–2031 (3–5y). Anyone can
re-run `python -m app.research.theme_forward_ledger score` at any time; until a horizon matures it will
correctly report `pending`. That "pending" is the point: it is the one thing about LLM multibagger *selection*
that can be claimed honestly today.

---

## 6. Seal status (2026-07-28) — what is sealed, and one known-weakness

**Sealed:** 10 themes, anchor 2026-07-28, in the Neon `theme_forward_ledger` table + the git artifact
`docs/forecasting/artifacts/theme_forward_ledger_v1_2026-07-28.json`. Every row's `seal_digest` reproduces on
re-derivation (verified). `score` reports all 30 horizon-checks `pending` (18mo → 2028-01-27; 3y → 2029-07-28;
5y → 2031-07-28). The clock is running.

**Known weakness — the materiality gate ran on Haiku.** The default gate (Haiku) lets some thematically-weak
names survive (the memo's documented ~20–30% mechanism-error rate — e.g. PVH/XRAY under Defense, EME/INGR/IP
under Nuclear, some mega-cap tech under Aging). The **stronger Sonnet materiality gate is built and wired**
(`THEME_LEDGER_MECH_MODEL=claude-sonnet-4-6`) but was **not run** — Anthropic API credits were exhausted at
seal time. This is honestly non-fatal to the experiment: (a) human-in-the-loop review is mandatory anyway
(per the memo); (b) the pre-registered *within-theme* control is robust to residual off-theme names — a weak
name in `llm_selected` only biases the test **against** finding false selection skill (conservative). When
credits are restored, a premium re-seal is one command: `THEME_LEDGER_MECH_MODEL=claude-sonnet-4-6
python -m app.research.theme_forward_ledger snapshot` (bump to `:v2` if the baskets change materially, so the
v1 clock is not disturbed). All dropped/kept names are logged in every row (`dropped`, `mechanism_checks`).
