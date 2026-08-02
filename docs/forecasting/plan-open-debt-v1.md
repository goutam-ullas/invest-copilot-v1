# Plan: the four open debts

*2026-08-02 · written after Phase 4 closed · scoped against the code and prod, not from memory*

## Ordering principle: what is LOSSY vs what is STATIC

Two of these four lose information every day they go unfixed; two do not.

* **Lossy** — forward tracks accrue daily. A day that passes unmarked is a permanent hole in a sealed
  track, and holes cannot be backfilled honestly because the mark is supposed to be a
  contemporaneous observation. Items **4 and 2** are of this kind and are entangled: the marking
  machine is the only live daily path, and it marks books whose price feeds have stopped.
* **Static** — a wrong pod result and an undisclosed contamination flag are equally wrong tomorrow.
  Items **1 and 3** are of this kind. They are not less important; they are less urgent.

So: **4+2 first, together, today.** Then 3 (a publishing-honesty defect, the class this programme has
already been bitten by twice). Then 1.

---

## Item 4 + 2 — the daily marking path (do together)

### What is actually true

`fly machine 7810652a036698` (`equity-tracks-daily`) exists, has `"schedule": "daily"`, `restart:no`,
and ran once at creation (2026-08-02 15:21 UTC, `exit_code=0`).

**But exit 0 proves nothing.** Today's 52 marks were written at 12:09 UTC — by an earlier manual run,
not by the machine. The machine ran three hours later and wrote nothing. That is indistinguishable
from three different states:

1. correctly idempotent (marks already existed for that date), **or**
2. it silently no-opped on an error swallowed by a broad `except`, **or**
3. it never reached the marking code at all.

This is the same defect class as `llm_usage` reading $0 for `python -m` scripts: **an instrument that
cannot tell "ran and had nothing to do" from "did not run" is not an instrument.**

Separately, five books cannot be marked at all because their price feeds stopped:

| symbol | last price | staleness |
|---|---|---|
| DBA, EEM, EFA, UUP, VNQ | 2026-07-22 | 11d |
| DBMF, MTUM | 2026-05-22 | 72d |
| TAIL | **never ingested** | — |

**Root cause is not a broken job.** `job_price_history_refresh` exists in the scheduler and the prod
scheduler is deliberately OFF (`ENABLE_SCHEDULER=False`). Nothing refreshes these by design. The
marking machine is the only daily process that runs in prod, so the price refresh must be part of it
or it will never happen.

### Steps

1. **Make the run self-evidencing.** Add a `job_run_log` write at the START and END of
   `run_equity_tracks_daily.py` recording: run id, start ts, end ts, books attempted, books marked,
   books refused + reason, exit status. Written even on the no-op path. This is what makes every
   later verification possible; do it first.
2. **Verify the guard fires.** Sabotage-test it: force an exception mid-run and confirm the log row
   records the failure rather than vanishing. A run-log that only writes on success reproduces the
   exact bug being fixed.
3. **Fold the price refresh in.** Have the daily script refresh the price feeds for every symbol its
   books depend on BEFORE marking, so the dependency cannot silently rot again. Refuse-and-log per
   symbol; never let one dead feed abort the run.
4. **Diagnose the three feed classes separately** — they are probably not one bug. 11-day staleness
   (DBA/EEM/EFA/UUP/VNQ) looks like a stopped source; 72-day (DBMF/MTUM) predates it; TAIL has never
   been ingested and may not be available from the current vendor at all.
5. **Decide TAIL explicitly.** If it cannot be sourced, the book that needs it must be either
   re-specified or marked permanently unmarkable ON THE RECORD. It must not sit silently unmarked.
6. **Confirm the second fire.** The daily schedule has not yet had 24h to fire twice. Check for a
   second `started` event tomorrow AND a corresponding run-log row. Both, not either.

### Done when

A run-log row exists for a fire the machine performed unattended, showing books marked > 0, and no
book is silently absent.

---

## Item 3 — contaminated anchors are disclosed in code, not on the surface

`CONTAMINATED_MULTISTRAT_ANCHORS` lives in `app/evals/combined_book.py:313` and is enforced in
`tests/test_de_admitted_enforcement.py`. Five (book, anchor) pairs are known contaminated.

**The gap:** `GET /track-record/forward-ledger` and the Track-Along surface
(`TrackAlongDashboard.tsx`, `TrackAlongVerifiability.tsx`) render the ledger with no contamination
flag. A viewer sees those anchors as clean.

This matters more than its size suggests. Track-Along's entire pitch is **verifiability** — it sells
the audit trail, not the performance. A silently-omitted known defect is precisely the failure the
product claims to be immune to, and it is the same class as the two publishing defects already caught
in this programme (market beta published as alpha; a de-admitted pod at ~5% of gross).

### Steps

1. Export the contamination set through the route rather than duplicating the list in the frontend —
   one predicate, one source of truth, the same discipline `drop_de_admitted` already uses.
2. Render an explicit per-anchor marker on the Track-Along surface with the reason, not a footnote.
3. Test that an anchor in the set CANNOT render as clean — sabotage-verified, i.e. add a fake
   contaminated anchor in a fixture and assert the surface marks it.

### Done when

A contaminated anchor is visibly marked wherever it is shown, and a test fails if it is not.

---

## Item 1 — `ftd_pod` intensity is dimensionally wrong

`app/evals/ftd_pod.py:141`:

```python
out[sym] = (sum(qs) / len(qs)) / adv_usd     # FTD SHARES ÷ DOLLAR volume
```

`qs` is FTD quantity in **shares**; `adv_usd` is **dollar** volume. The in-line comment argues this is
acceptable because intensity is a rank signal and a monotone transform is harmless.

**The comment is wrong, and this is the whole bug.** Since `dollar_volume = share_volume × price`:

```
intensity_computed = (FTD shares / share_volume) / price = intensity_true / price
```

Dividing by price is monotone *within* a symbol but **not across symbols**, and the signal is ranked
cross-sectionally. So the pod systematically assigns low intensity to high-priced stocks (→ LONG leg)
and high intensity to low-priced stocks (→ SHORT leg). It is contaminated with a price factor, and
"short low-priced stocks" is a known, separately-compensated exposure. **The pod may be measuring
that rather than failure-to-deliver pressure.**

### Steps

1. Fix `_load` to carry share ADV (`AVG(volume)`) alongside dollar ADV (`AVG(close*volume)`). Keep the
   dollar figure for the `MIN_ADV_USD` liquidity floor — that one is correctly in dollars.
2. Compute intensity as `FTD shares / share ADV` — a dimensionless turnover fraction.
3. **Measure the delta, and report it whichever way it goes.** Re-run the pod both ways and record
   the change in Sharpe, IC, and leg composition.
4. **Test the confound directly:** correlate old-intensity rank with price rank. If that correlation
   is high, the old pod was substantially a price factor and any prior result citing it must be
   re-labelled — not quietly superseded.

### Done when

Intensity is dimensionless, the old-vs-new delta is recorded, and the price-confound correlation is
measured and published.

---

## What this plan does NOT do

No new mechanisms, no new pods, no re-cut of Phase 4. These are four known defects; the work is to
close them and say what changed. If item 1 materially moves the `ftd_pod` result, that is a finding to
record, **not** a lead to chase.
