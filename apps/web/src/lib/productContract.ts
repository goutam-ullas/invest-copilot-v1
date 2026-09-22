export const PRODUCT_CONTRACT = {
  headline: "Before you sell or hold concentrated stock.",
  audience: "Know your true exposure, tax cost, and decision trigger.",
  promise:
    "Dawo starts with the portfolio you actually have: holdings, funds, grants and tax lots. It shows what you really own, what a change would cost, and what would make the decision worth revisiting.",
  shortDescription:
    "A research workbench for concentrated taxable portfolios: what you actually own, what a move would cost in tax, what the price assumes, and what would make you revisit the call. Research, not advice.",
  manifestDescription:
    "See what you actually own, what a move would cost in tax, what the price assumes, and what would make you revisit the decision.",
  researchOnly:
    "Dawo computes, sources and compares. It does not tell you what to buy, sell or hold, and it does not execute anything.",
  proofPrinciples: [
    {
      title: "Every input is dated",
      body: "Reported figures come from filings, calls, press releases, market feeds or broker data with the source and as-of date preserved.",
    },
    {
      title: "Every model output is labeled",
      body: "Price-needs, scenarios, stress tests and tax-cost maps are Dawo computations, shown separately from reported prints.",
    },
    {
      title: "Every live claim can be checked later",
      body: "The read ledger records what the price needed from a driver and scores it only when the next company print arrives.",
    },
  ],
  backtestBoundary:
    "Historical proof is labeled point-in-time only when every source was available by the anchor date. Anything else is a retrospective replay, not validation.",
} as const;

export const SITE_TITLE = "Dawo - Concentrated stock decisions with sourced research";
