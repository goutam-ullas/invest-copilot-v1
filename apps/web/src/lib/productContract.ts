export const PRODUCT_CONTRACT = {
  headline: "The decision system for your investments.",
  audience: "Know which positions deserve a decision, compare what each path costs, and return when the facts change.",
  promise:
    "Dawo connects portfolio health, company evidence, tax lots, and your own decisions in one record, from what you own to what to watch next.",
  shortDescription:
    "The decision system for your investments: know which positions deserve a decision, compare the paths, and return when the facts change. Research, not advice.",
  manifestDescription:
    "Find the positions that deserve a decision, compare what each path costs, and revisit them when the facts change.",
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
      body: "The read ledger records what the price needed from a driver, what the next company print showed, and whether the stock moved as if that pressure point mattered.",
    },
  ],
  backtestBoundary:
    "Historical proof is labeled point-in-time only when every source was available by the anchor date. Anything else is a retrospective replay, not validation.",
} as const;

export const SITE_TITLE = "Dawo - The decision system for your investments";
