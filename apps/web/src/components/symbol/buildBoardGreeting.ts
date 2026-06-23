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

export type BoardGreeting = {
  /** Headline prose (markdown), e.g. "**NVDA** — next catalyst ~88 days out". */
  headline: string;
  /** POSITIVE | NEGATIVE | NEUTRAL | "" — drives the verdict dot + label tone. */
  view: string;
  /** "high" | "medium" | "low" | null — muted sub on the label row. */
  conviction: string | null;
  /** Deep-dive chips. */
  chips: string[];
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

  const oppositeCase = view === "NEGATIVE" ? "Make the bull case" : "Make the bear case";
  const chips = [
    ...(variant ? ["What's the Street missing?"] : []),
    oppositeCase,
    "What would flip your view?",
    "Test a scenario & reprice",
  ];

  return { headline, view, conviction, chips };
}
