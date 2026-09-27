/**
 * How a symbol came to be opened.
 *
 * This used to live inside the opportunity card, which meant every surface
 * that opened a research view imported from the ideas feed — including the
 * ones with nothing to do with it. When the feed was cut, the type that
 * happened to be sitting next to it had to move somewhere it belongs.
 *
 * The `source` values describe arriving at a symbol you already have a reason
 * to look at. "opportunity" is retained only so historical records
 * deserialise; nothing in the product produces it any more.
 */

export type ResearchContext = {
  source: "opportunity" | "holding" | "search" | "copilot" | "onboarding" | "theme" | "idea_candidate";
  channel?: string;
  channel_reason?: string;
  portfolio_tags?: string[];
  opportunity_score?: number;
  portfolio_fit_score?: number;
  why_now?: string;
  // Holding context
  qty?: number;
  avg_cost?: number;
  mkt_value?: number;
  unrealized_pnl?: number;
  weight_pct?: number;
  decision?: {
    candidate_id: string;
    title: string;
    question: string;
    symbols: string[];
    current_weight: number | null;
    target_weight: number | null;
    stage: "lab" | "target" | "path" | "tracking";
  };
};
