export const PRODUCT_CONTRACT = {
  headline: "Investment research that shows its work.",
  audience: "For concentrated portfolios where every move has tax consequences.",
  promise:
    "Dawo turns your portfolio and any ticker into a sourced decision read: true exposure, market-implied growth, the evidence behind each driver, and a tax-aware cost map for moves you choose to test.",
  shortDescription:
    "Investment research that shows its work for concentrated, taxable portfolios: what you actually own, what the price assumes, the evidence behind each driver, and what a move would cost in tax. Research, not advice.",
  manifestDescription:
    "See what you actually own, what the price assumes, the evidence behind each driver, and what a move would cost in tax — every number traced to a dated source.",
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

export const SITE_TITLE = "Dawo - Investment research that shows its work";
