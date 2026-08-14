# Result — multistrat_mvf_mo paired backtest (v1): supportive, forward ledger arbitrates

**Run 2026-08-06** under `prereg-macro-overlay-v1.md` (declared first; risk
metrics only, Sharpe descriptive, no admission claim from this backtest).
Harness: local mirror of the floored-MV + vol-target allocator over the
once-loaded prod pod series (142 book months, 2013-01→2026-07 — GFC not
covered, declared); overlay mechanisms reconstructed from RAW archival series
with published_at lags (pressure = the ewi_hedge construction; crisis = STDC
contracting proxy on archival unemployment/GDP — current-vintage diagnostic
caveat, same status as the ewi_hedge backtest; sustained-inflation = trailing
12 published CPI-yoy > 3%).

## The declared reads (paired deltas, overlay − base)

| Metric | Base (mvf_vt replica) | Overlay (mvf_mo) | Δ |
|---|---|---|---|
| Ann vol | 6.62% | **5.08%** | **−1.54pp (−23%)** |
| Max drawdown | −23.0% | **−17.6%** | **+5.4pp** |
| 2022 bear window | −2.83% | −2.18% | **+0.65pp** |
| COVID window | +6.76% | +5.33% | −1.43pp (lower leverage into a window the book won anyway via the tail sleeve) |
| Calm-period ann return | −0.88% | −0.52% | **+0.36pp (drag IMPROVED)** |
| Sharpe (descriptive) | −0.067 | −0.038 | — (the local mirror's absolute levels understate the real book, as in the LOO measurement; the PAIRED deltas are the read, as declared) |

**Against the declared expectation ("modest risk reduction, small drag"):** the
risk reduction exceeded expectation on all three declared dimensions and the
drag was negative (an improvement). Mechanism attribution is coherent: M2/M3
carry the 2022 improvement (the credit-boom-bust window where the fragility
pressure and sustained-inflation flags were both on), M1's de-risk cost some
COVID upside — the same exogenous-shock blindness declared ex ante for the
EWI family.

## Standing

**Master-plan remediation, 2026-08-05:** the track now consumes only
`governance_status='accepted'` cycle-state rows. Existing cycle-state rows are
unaccepted, so the live forward path is neutral until a frozen full-engine
review and owner acceptance exist. The historical comparison remains a
current-vintage diagnostic and cannot provide admission evidence.

The track is **registered (`book:v1-mo`, family_size 4, adjusted α 0.0125),
wired into the monthly cadence, and unsealed** — the first seal occurs at the
next cadence run, strictly after this declaration chain was committed. The
forward ledger arbitrates against `multistrat_mvf_vt` at the corrected alpha;
kill criteria as declared (forward maxDD/vol worse than mvf_vt over 24 matured
anchors with no offsetting crisis protection → retire).

## Honest limits

2013+ window excludes the GFC (the overlay's strongest expected case per the
pod stress records); crisis/pressure reconstructions are current-vintage
diagnostics, not PIT claims; the local allocator mirror simplifies the live
persist path (paired-delta validity only); COVID give-back is structural to
credit-based fragility states. The forward record — not this table — decides.
