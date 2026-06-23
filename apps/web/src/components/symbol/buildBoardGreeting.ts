/**
 * buildBoardGreeting — the templated, network-free analyst opener the chat rail
 * posts when a symbol board opens. Keeps it to ONE short headline (the call +
 * conviction + next catalyst) and offers the deep-dive as tap-able chips —
 * never a wall of text. The thing the Street is missing, the bear/bull case,
 * the falsifiers and the model are all one chip away, not dumped up front.
 *
 * Pure — reads only the already-loaded verdict fields. No LLM call.
 */

import type { ResearchContext } from "@/components/opportunities/OpportunityCard";

export function buildBoardGreeting(
  symbol: string,
  research: any,
  _context?: ResearchContext | null,
): { text: string; chips: string[] } | null {
  if (!research) return null;
  const view = String(research.analyst_view || research.view || "").toUpperCase();
  const ck = research.checklist_json || {};
  const conviction = research.conviction;
  const variant = ck.variant_perception || research.variant_perception || "";
  const ttc = ck.time_to_catalyst_days;

  const verdictPhrase =
    view === "POSITIVE" ? "I'm constructive"
    : view === "NEGATIVE" ? "I'm cautious"
    : view ? "I land balanced"
    : "Here's my read";
  const convPhrase =
    typeof conviction === "number"
      ? ` — ${conviction >= 70 ? "high" : conviction >= 45 ? "medium" : "low"} conviction`
      : "";
  const catalystClause =
    typeof ttc === "number" && ttc > 0 ? `, next catalyst ~${ttc} days out` : "";

  // One headline. Everything else is a chip.
  const text = `${verdictPhrase} on **${symbol}**${convPhrase}${catalystClause}.`;

  const oppositeCase = view === "NEGATIVE" ? "Make the bull case" : "Make the bear case";
  const chips = [
    ...(variant ? ["What's the Street missing?"] : []),
    oppositeCase,
    "What would flip your view?",
    "Test a scenario & reprice",
  ];

  return { text, chips };
}
