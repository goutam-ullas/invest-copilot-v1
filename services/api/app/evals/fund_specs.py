# app/evals/fund_specs.py
"""Fund registry — differentiated STYLE/RISK products built from the ONE validated engine.

A "fund" is a declarative spec, NOT a re-optimization. Funds differ by a transparent STYLE MANDATE (which of the
engine's inefficiency SEATS / factors it harvests — like a growth ETF picks growth factors), plus construction
shape and risk knobs. They do NOT differ by fitted seat weights — equal-weight 1/N beat fitting out-of-sample
(DeMiguel); re-weighting seats to chase a backtest is Goodhart. Within each fund's declared seat subset the
seats are combined EQUAL-WEIGHT.

Each fund is a distinct RISK/STYLE package of the same engine, tracked on its OWN forward ledger; NONE claims
alpha until its sealed record matures. In-sample backtests report STYLE/RISK character (vol, beta, drawdown,
factor loadings, correlation) — legitimate — never alpha.

Seats (exposed per-row by forward_ledger.ensemble_scores as g["_seat_*"]):
  qv      — value+quality (mispriced backward fundamentals; the defensive anchor)
  momentum     — 12-1 momentum (price underreaction)
  fwd     — forward-analytical (LLM differentiated growth/margin vs the priced bar: af ⊕ logit)
  unc     — uncertainty/dispersion (bull/bear divergence ⊕ tornado)
  street  — sell-side revision momentum (slow analyst-revision diffusion)

extra_cols — raw ledger columns z-scored and added equal-weight alongside the seats (e.g. "macro_regime_tilt" = the macro
cross-sector shock-hedge tilt; a defensive overlay).
"""
from __future__ import annotations

from dataclasses import dataclass, field

SEATS = ("qv", "momentum", "fwd", "unc", "street")


@dataclass(frozen=True)
class FundSpec:
    name: str                       # human name
    label: str                      # stored book_type label in paper_book_positions (free-text)
    shape: str                      # construction shape passed to book_construction.book_weights: "ls" | "long_only"
    seats: tuple                    # subset of SEATS, combined equal-weight
    extra_cols: tuple = ()          # extra raw ledger columns z-scored + added equal-weight (e.g. ("macro_regime_tilt",))
    name_cap: float = 0.05
    sector_cap: float = 0.25
    turnover_budget: float = 0.35
    capacity_frac: float = 0.5
    thesis: str = ""                # one-line mandate description (for the record/UI)


# NAME-CAP / BREADTH NOTE: a long-only name_cap only BINDS when there are >= 1/name_cap positive-weight names.
# At the current ~48-name book (~24 positive after the long-only floor), defensive's 0.03 cap is infeasible, so
# book_construction's water-fill correctly falls back to ~equal-weight (the MOST-diversified book — exactly the
# defensive intent). The 0.03 cap binds literally once breadth grows to ~150 (see the deferred snapshot-breadth
# expansion). Growth's 0.08 (needs ~13 names) and balanced/neutral's 0.05 (~20) bind at today's breadth.

# The 4-fund lineup — ALL reconstruct from the EXISTING mid-cap ensemble components (zero new LLM spend).
FUNDS: list[FundSpec] = [
    FundSpec(
        name="Market-Neutral", label="neutral_ls", shape="ls", seats=SEATS,
        thesis="Full 5-seat ensemble, sector+dollar-neutral long/short — ~0 market beta, a diversifier."),
    FundSpec(
        name="Balanced Core", label="balanced_lo", shape="long_only", seats=SEATS,
        thesis="Full 5-seat ensemble, long-only tilt — market beta plus the whole engine's read."),
    FundSpec(
        name="High-Growth", label="growth_lo", shape="long_only", seats=("momentum", "fwd"), name_cap=0.08,
        thesis="Momentum + forward-analytical seats, long-only, looser caps — a deliberate growth/momentum "
               "style mandate (not an alpha claim)."),
    FundSpec(
        name="Defensive", label="defensive_lo", shape="long_only", seats=("qv",), extra_cols=("macro_regime_tilt",),
        name_cap=0.03,
        thesis="Quality-value core + the macro shock-hedge overlay, long-only, tight caps — lower vol, "
               "drawdown-managed."),
]

FUNDS_BY_LABEL = {f.label: f for f in FUNDS}


def get_fund(label: str) -> FundSpec | None:
    return FUNDS_BY_LABEL.get(label)
