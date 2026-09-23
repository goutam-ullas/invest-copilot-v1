export type RegimeEpisode = {
  label: string;
  window: string;
  why: string;
};

const EPISODES: Record<string, RegimeEpisode[]> = {
  expansion: [
    {
      label: "Productivity boom",
      window: "1995-1999",
      why: "Strong growth, falling inflation pressure, and equity multiple expansion.",
    },
    {
      label: "Steady expansion",
      window: "2013-2017",
      why: "Moderate growth with contained inflation and easy financial conditions.",
    },
    {
      label: "Reopening surge",
      window: "2021",
      why: "Fast earnings recovery with demand normalization still in progress.",
    },
  ],
  late_cycle: [
    {
      label: "Tech tightening handoff",
      window: "1999-2000",
      why: "High equity confidence met tighter policy and narrowing leadership.",
    },
    {
      label: "Credit peak",
      window: "2006-2007",
      why: "Growth looked resilient while credit and housing stress built underneath.",
    },
    {
      label: "Inflation handoff",
      window: "2021-2022",
      why: "Demand strength collided with inflation and a policy-rate reset.",
    },
  ],
  recession: [
    {
      label: "GFC contraction",
      window: "2008-2009",
      why: "Credit stress, earnings contraction, and forced deleveraging.",
    },
    {
      label: "Covid shock",
      window: "2020",
      why: "A sudden activity stop with unusually fast policy response.",
    },
    {
      label: "Earnings recession",
      window: "2001",
      why: "Equity valuation reset and profit contraction after a narrow boom.",
    },
  ],
  recovery: [
    {
      label: "Post-GFC repair",
      window: "2009-2010",
      why: "Markets recovered before the economy felt normal.",
    },
    {
      label: "Post-dotcom recovery",
      window: "2003",
      why: "Policy easing and earnings stabilization after a large drawdown.",
    },
    {
      label: "Reopening recovery",
      window: "2020-2021",
      why: "Activity recovered quickly while factor leadership kept rotating.",
    },
  ],
};

export function episodesForRegime(regime?: string | null): RegimeEpisode[] {
  const key = String(regime ?? "").trim().toLowerCase();
  return EPISODES[key] ?? [];
}
