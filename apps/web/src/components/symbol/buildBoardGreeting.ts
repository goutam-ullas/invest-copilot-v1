/**
 * buildBoardGreeting — the templated, network-free analyst opener the chat rail
 * posts when a symbol board opens. Returns structured fields so the chat can
 * render it as a Today-style card: a verdict dot + label (the call + conviction)
 * leads, a one-line headline carries the symbol + next catalyst, and the
 * deep-dive (what the Street's missing, the bear/bull case, falsifiers, the
 * model) is offered as tap-able chips — never a wall of text.
 *
 * Pure — reads only the already-loaded verdict fields. No LLM call.
 */

import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import type { GreetingChip } from "@/lib/chat-types";

export type BoardGreeting = {
  /** Headline prose (markdown), e.g. "**NVDA** — next catalyst ~88 days out". */
  headline: string;
  /** POSITIVE | NEGATIVE | NEUTRAL | "" — drives the verdict dot + label tone. */
  view: string;
  /** "high" | "medium" | "low" | null — muted sub on the label row. */
  conviction: string | null;
  /** Deep-dive chips — the unified set (greeting + former symbol EmptyState). */
  chips: GreetingChip[];
};

export function buildBoardGreeting(
  symbol: string,
  research: any,
  _context?: ResearchContext | null,
): BoardGreeting | null {
  if (!research) return null;
  const view = String(research.analyst_view || research.view || "").toUpperCase();
  const ck = research.checklist_json || {};
  const convNum = research.conviction;
  const variant = ck.variant_perception || research.variant_perception || "";
  const ttc = ck.time_to_catalyst_days;

  const conviction =
    typeof convNum === "number"
      ? convNum >= 70 ? "high" : convNum >= 45 ? "medium" : "low"
      : null;

  // The verdict + conviction live in the card's label row; the headline carries
  // the symbol + next catalyst (no "I'm constructive" — the label says that).
  const catalystClause =
    typeof ttc === "number" && ttc > 0 ? ` — next catalyst ~${ttc} days out` : "";
  const headline = `**${symbol}**${catalystClause}`;

  // Unified chip set — merges what used to be split between this greeting (pill
  // chips) and the symbol EmptyState (the redundant first screen's icon cards),
  // de-duplicated (e.g. "what would change the view" appeared in both). Rendered
  // as icon + subtitle cards by the chat rail.
  const isBear = view === "NEGATIVE";
  const oppositeCase: GreetingChip = isBear
    ? {
        icon: "M13 10V3L4 14h7v7l9-11h-7z",
        label: "Make the bull case",
        subtitle: "The strongest path higher",
        message: `Make the bull case for ${symbol} — what's the most credible path higher, and what has to go right?`,
      }
    : {
        icon: "M13 10V3L4 14h7v7l9-11h-7z",
        label: "Make the bear case",
        subtitle: "Stress the other side",
        message: `Make the bear case for ${symbol} — what's the most credible path lower, and what would have to break?`,
      };

  const chips: GreetingChip[] = [
    {
      icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z",
      label: `Deep dive on ${symbol}`,
      subtitle: "Valuation, bear case, thesis risk",
      message: `Deep dive on ${symbol}. Is the valuation justified, what's the bear case, and what would break the thesis?`,
    },
    ...(variant
      ? [{
          icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z",
          label: "What's the Street missing?",
          subtitle: "The variant view",
          message: `What's the Street missing on ${symbol}? Walk me through the variant perception and why consensus is wrong.`,
        } as GreetingChip]
      : []),
    oppositeCase,
    {
      icon: "M8 7h12m0 0l-4-4m4 4l-4 4M16 17H4m0 0l4 4m-4-4l4-4",
      label: "Compare to peers",
      subtitle: "Who's the best bet?",
      message: `Compare ${symbol} to its 2-3 closest peers across quality, valuation, and momentum. Which is the best risk-adjusted bet?`,
    },
    {
      icon: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z",
      label: "Check the books",
      subtitle: "Any accounting red flags?",
      message: `Run forensic checks on ${symbol}. Flag any concerning scores or quality-of-earnings issues.`,
    },
    {
      icon: "M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z",
      label: "What would flip your view?",
      subtitle: "Signals to watch",
      message: `For ${symbol}, what would need to change in the data for the view to flip? Be specific about which signals to watch.`,
    },
    {
      icon: "M4 6h16M4 12h8m-8 6h16",
      label: "Test a scenario & reprice",
      subtitle: "Model a what-if",
      message: `Test a scenario on ${symbol} and reprice it — let me set the key assumptions and see the new fair value.`,
    },
  ];

  return { headline, view, conviction, chips };
}
