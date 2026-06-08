/**
 * Phase D2 (2026-05-15) — guided-tour scripts.
 *
 * Pure data: three short paths (research / chat / analysis), each
 * with 1-2 "stops". Every stop renders as a small modal that
 * appears AFTER the user enters that feature (e.g. after AAPL
 * research opens, the first research-path stop fires).
 *
 * Each stop offers user actions in the `ctas` array. Possible
 * `nextAction` values:
 *   - "next"  → advance to the next stop in the same path
 *   - "done"  → exit the tour entirely
 *   - a path key ("research"|"chat"|"analysis") → bridge into that
 *     path's tour (the "guided journey" — D4 cross-path pattern)
 */

export type TourPath = "research" | "chat" | "analysis";
export type TourNextAction = "next" | "done" | TourPath;

export type TourCta = {
  label: string;
  nextAction: TourNextAction;
  /** Marks the primary CTA (filled button vs outlined). Exactly one
   *  per stop is recommended; UI tolerates 0 or >1 gracefully. */
  primary?: boolean;
};

export type TourBullet = {
  icon?: React.ReactNode;
  text: string;
};

export type TourStop = {
  /** Internal stop key — used in PostHog events for funnel measurement. */
  key: string;
  /** Modal title — short, action-oriented. */
  title: string;
  /** Opening paragraph (1-2 sentences). */
  lead?: string;
  /** Optional bulleted list of capabilities / things to notice. */
  bullets?: TourBullet[];
  /** Optional closing sentence after the bullets. */
  closing?: string;
  /** 1-3 CTA buttons. First with `primary: true` is the highlighted action. */
  ctas: TourCta[];
};

// Note: SVG icons rendered as plain strings would clutter the data;
// the modal component renders a small bullet dot for each item.
// Higher fidelity icons can be added later if desired without
// changing the data shape.

export const TOUR_SCRIPTS: Record<TourPath, TourStop[]> = {
  research: [
    {
      key: "research_intro",
      title: "AAPL Deep Research",
      lead:
        "Dawo just ran its 13-tool analyst pipeline on AAPL — what you're seeing is the full report.",
      bullets: [
        {
          text:
            "Verdict + targets at the top: Dawo's view (POSITIVE / NEUTRAL / NEGATIVE) with bull / base / bear price targets.",
        },
        {
          text:
            "Multi-method valuation in the Valuation tab: DCF + forward P/E + segment SOTP + peer comp, blended by scenario probability.",
        },
        {
          text:
            "Risks & Opportunities tab: SEC Item 1A risk extraction + forensic flags + key opportunities the LA scored.",
        },
        {
          text:
            "Catalysts tab: upcoming earnings + guidance track record (beat/miss history) + transcript signals.",
        },
      ],
      ctas: [
        { label: "Show me what to try next", nextAction: "next", primary: true },
        { label: "I've seen enough", nextAction: "done" },
      ],
    },
    {
      key: "research_followup",
      title: "What works well from here",
      lead:
        "Got questions about this stock? Open Ask the Analyst and try a question — it has the full research context.",
      bullets: [
        { text: '"Why is the bear case at $X?"' },
        { text: '"Compare this to MSFT on quality."' },
        { text: '"What\'s the forensic concern?"' },
      ],
      closing:
        "Dawo answers grounded in what you just saw — not generic AI prose.",
      ctas: [
        { label: "Open Ask the Analyst", nextAction: "chat", primary: true },
        { label: "Done — let me explore", nextAction: "done" },
      ],
    },
  ],

  chat: [
    {
      key: "chat_intro",
      title: "The Analyst's running the analysis",
      lead:
        "Real analysis on your actual holdings — not generic AI. While Dawo answers, you can:",
      bullets: [
        {
          text:
            "Click any symbol in the response → opens deep research on that stock.",
        },
        {
          text:
            'Click the action chips below the response → "Stress test", "Find risks", "Compare peers" — Dawo runs the tool on your portfolio.',
        },
        {
          text:
            "Follow up in plain English — Dawo remembers context across the conversation.",
        },
      ],
      ctas: [
        { label: "See the risk surface next", nextAction: "analysis", primary: true },
        { label: "Done — let me explore", nextAction: "done" },
      ],
    },
  ],

  analysis: [
    {
      key: "analysis_intro",
      title: "Portfolio Analysis",
      lead: "Three lenses on the demo portfolio, all live:",
      bullets: [
        {
          text:
            "Snapshot — YTD, Beta, HHI concentration, Sharpe (the headlines, hover any ⓘ for definitions).",
        },
        {
          text:
            "Statistical Risk — VaR/CVaR, Diversification Ratio, plus a 3-lens synthesis (Stress test + Monte Carlo + Historical replay).",
        },
        {
          text:
            "Forensic Alerts — per-holding Beneish / Piotroski / Altman scores flagged for review.",
        },
      ],
      closing:
        "Most of what you see here is institutional-grade — the kind of surface portfolio managers run on their own books.",
      ctas: [
        { label: "Open deep research on a holding", nextAction: "research", primary: true },
        { label: "Done — let me explore", nextAction: "done" },
      ],
    },
  ],
};

/** Number of stops in a given path — handy for "Step N of M" UI. */
export function getPathLength(path: TourPath): number {
  return TOUR_SCRIPTS[path].length;
}
