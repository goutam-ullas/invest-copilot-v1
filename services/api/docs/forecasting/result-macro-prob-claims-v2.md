# Result — macro-prob-claims-v2 (M1): gauge blend passes held-out TIME, fails held-out COUNTRIES → claims ship CLIMATOLOGY-ONLY

**Run 2026-08-09** under `prereg-macro-prob-claims-v2.md` (declared first,
commit `f5e6ebb3`). Eval: `app/evals/macro_prob_claims_v2.py` (5 tests green
incl. planted-gauge recovery and a no-leakage expanding-history test). Data:
local scratch mirrors only (JST 18×150y, WEO vintages, BIS credit spine).
Seed 20260810, deterministic. Artifact:
`artifacts/macro-prob-claims-v2-final.json`.

## The declared read

6,618 JST cells (country × anchor × horizon; wars excluded). λ selected on
TRAIN (half-A countries × ≤1965) = **0.5 at every horizon** — the credit
gauge helps in-sample. One-shot verify (Brier skill vs climatology,
year-block bootstrap, Bonferroni α = 0.0167, PASS requires BOTH axes):

| h | V1 (held-out TIME, train countries) | V2 (held-out COUNTRIES) | Verdict |
|---|---|---|---|
| 1y | **+0.0027, p=0.0003** ✓ | +0.0001, p=0.45 ✗ | FAIL → climatology-only |
| 2y | **+0.0044, p=0.0010** ✓ | +0.0014, p=0.22 ✗ | FAIL → climatology-only |
| 3y | **+0.0047, p=0.0030** ✓ | +0.0031, p=0.12 ✗ | FAIL → climatology-only |

V3 (modern PIT panel, WEO outcomes × BIS credit, 2008–2022, SECONDARY):
skill ≈ −0.001 to −0.002, n.s. — no support at 15 anchors.

## Reading (equal prominence to what passed and what failed)

- **The credit gauge's information is real but does not transfer across
  countries.** All three horizons cleared the deflated bar on held-out
  time within the training countries — and collapsed on the held-out
  half. This is precisely consistent with the Phase-2 classification of
  the credit EWI (AUC 0.62, cluster-CI excluding 0.5, covariate-grade,
  heterogeneous across countries): a two-axis gate exists to stop exactly
  this pattern from graduating, and it did.
- **Climatology is well-calibrated and is the shippable claim.** ECE on
  the verify partitions: 0.06–0.10 (JST), with base rates rising 0.15 →
  0.37 from h=1 to h=3. The v2 family therefore ships as calibrated
  contraction probabilities per economy — the honest form the feasibility
  study said was achievable — with the gauge blend recorded as a
  casualty, not silently absorbed.

## The forward writer (built, gated OFF, prod sealing post-merge)

`app/engines/macro_prob_claims_v2.py` (new file, additive):
`model_version='macro_prob_claims:v2-contraction'`, **λ frozen at 0**
(the FAIL consequence, cited in code), center = pooled expanding
climatology from the WEO realized panel (per-region history only at ≥20
obs — never yet in the modern era), clip [0.02, 0.98], write-once
content-hashed rows into the existing `macro_prob_claims` table (v1
untouched), plus a maturity-gated resolver storing binary Brier
(documented column reuse). Env gate `MACRO_PROB_CLAIMS_V2_ENABLED`
default **0**; no scheduler wiring. Readout floor: ≥40 resolved claims
per horizon (~2029 for h=1). 2 writer tests green (write-once,
seal→resolve roundtrip, disabled-by-default).

## Standing

M1 exists in its declared humble form. Any richer conditioning (regional
gauge families, duration hazards, curve-based rules for the 4 economies
with yield data) is a NEW prereg and must beat these climatology claims on
the same two-axis protocol.
