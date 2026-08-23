/**
 * The research library's content.
 *
 * Deliberately static, with no API behind it and no user-conditioned query
 * anywhere. That is a regulatory choice before it is an engineering one: the
 * library only stays on the publisher side of the line while it is *identical
 * for every reader*, and the cheapest way to guarantee that is to make
 * personalising it impossible rather than merely prohibited. If a future
 * version starts selecting sections per visitor, that property is gone and the
 * whole posture needs re-examining.
 *
 * Provenance: every figure here is drawn from the fund research programme's own
 * master-plan documents, which are versioned in `docs/fund/`.
 */

/**
 * Derived summary statistics from the strategic frontier work.
 *
 * Gated OFF by default. The underlying series (JST Macrohistory, the AQR data
 * library, Ken French) are licensed for non-commercial research, and the
 * programme's own notes record "separate internal-research and possible
 * product-use license dispositions" as unresolved. Publishing statistics we
 * derived is a weaker claim on those sources than redistributing them, but it
 * is not obviously zero, and this is not a question to settle by assumption.
 * Turn on only after the licence disposition is done.
 */
export const SHOW_DERIVED_FRONTIER_FIGURES =
  process.env.NEXT_PUBLIC_LIBRARY_SHOW_FRONTIER === "1";

export type FrontierPoint = {
  point: string;
  ret: string;
  vol: string;
  drawdown: string;
};

export const FRONTIER: FrontierPoint[] = [
  { point: "R04", ret: "3.2%", vol: "3.2%", drawdown: "−5.3%" },
  { point: "R06", ret: "4.5%", vol: "4.8%", drawdown: "−8.0%" },
  { point: "R08", ret: "6.3%", vol: "6.4%", drawdown: "−9.8%" },
  { point: "R10", ret: "7.8%", vol: "7.9%", drawdown: "−12.8%" },
  { point: "R12", ret: "9.0%", vol: "9.2%", drawdown: "−15.2%" },
  { point: "R14", ret: "10.1%", vol: "10.2%", drawdown: "−16.4%" },
  { point: "R16", ret: "10.9%", vol: "11.2%", drawdown: "−18.1%" },
];

export type Rejection = {
  candidate: string;
  verdict: string;
  detail: string;
};

/**
 * Everything the programme tested and rejected.
 *
 * These are our own dispositions rather than anyone else's data, which is why
 * this page can be published without a licence question hanging over it. It is
 * also the part nobody else prints: a record of ideas that looked good and were
 * not, kept because it is expensive to produce and commercially unflattering.
 */
export const REJECTIONS: Rejection[] = [
  {
    candidate: "Century walk-forward optimiser",
    verdict: "Retired",
    detail:
      "Failed to establish a reliable advantage over a plain static ladder. No successor optimiser programme follows.",
  },
  {
    candidate: "12-month volatility scaling",
    verdict: "Passed 0 of 7",
    detail:
      "Cleared none of the seven risk points it was tested at. Closed with an explicit no-parameter-rescue rule.",
  },
  {
    candidate: "Simple volatility risk control",
    verdict: "Passed 0 of 7",
    detail:
      "Small expected-shortfall gains never produced the required drawdown improvement, and the return drag remained.",
  },
  {
    candidate: "Sector and thematic allocation",
    verdict: "Passed 0 of 6",
    detail:
      "Static sector trajectory cleared none of its six gates. No static sector or theme allocation is used.",
  },
  {
    candidate: "World quality/value ETF pair",
    verdict: "Rejected",
    detail:
      "The estimated benefit was small, unreliable, and did not justify the added complexity.",
  },
  {
    candidate: "Custom US top-50 quality/value portfolio",
    verdict: "Rejected",
    detail:
      "Materially underperformed the simpler benchmark with a much deeper active drawdown.",
  },
  {
    candidate: "Growth, inflation and real-yield forecast models",
    verdict: "Terminated",
    detail:
      "Failed the pre-registered forecast-skill gate and were reclassified as climatology only — no better than the long-run average.",
  },
  {
    candidate: "Date-conditioned adaptive allocation",
    verdict: "Retired",
    detail:
      "Beat climatology slightly across 146 eligible quarters, but its paired statistic reached 0.806 against a required 3.468. The edge was too small to admit.",
  },
  {
    candidate: "Transition-aware tactical overlay",
    verdict: "Retired",
    detail:
      "Missed its frozen minimum improvement despite adequate statistical power to detect one.",
  },
  {
    candidate: "Daily and weekly trend overlay",
    verdict: "Retired",
    detail:
      "The strongest variant failed the first chronological half, passed one stress family of several, and reached an adjusted significance of p = 1.",
  },
  {
    candidate: "End-of-day leveraged ensemble",
    verdict: "Retired",
    detail:
      "The unlevered version failed both its excess-return and Sharpe gates, so the leveraged stages were cancelled rather than attempted.",
  },
  {
    candidate: "REIT, investment-grade and high-yield credit sleeves",
    verdict: "Rejected at dose",
    detail:
      "All three proxies failed at a fixed 5% replacement allocation. This rejects the tested expressions, not every possible one.",
  },
];

export type Principle = {
  title: string;
  body: string;
};

export const METHOD: Principle[] = [
  {
    title: "Register the hypothesis before touching the data",
    body:
      "What counts as success — the gate, the horizon, the statistic — is fixed in writing before any result is visible. A test whose bar is set afterwards is not a test.",
  },
  {
    title: "Compute achievable power first, then set the bar",
    body:
      "Some questions cannot be answered by the amount of history that exists. Working out what is detectable before choosing a threshold stops us from setting bars that decades of data could never clear, and from believing results that clear bars set too low.",
  },
  {
    title: "One attempt, and no rescues",
    body:
      "A candidate gets a single pre-registered run. If it fails, it is retired — no parameter tuning, no shifted horizon, no quietly better variant. Most published strategy research is the survivor of an unreported search; this is the rule that prevents that.",
  },
  {
    title: "Adversarial review by someone who did not do the work",
    body:
      "Every material result is challenged by a separate process that receives a frozen evidence bundle and is asked to refute it. The author may answer questions but cannot direct the outcome.",
  },
  {
    title: "Preserve the failures",
    body:
      "Negative results are kept and published rather than quietly dropped. A research record that contains only successes is not a record.",
  },
  {
    title: "Say what is not known",
    body:
      "Where evidence is missing or a rate is unverified, the honest output is a refusal rather than an estimate. A confident wrong number is indistinguishable from a right one to the person reading it.",
  },
];
