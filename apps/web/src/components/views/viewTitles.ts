import type { ViewId } from "@/components/views/ViewSelector";

/**
 * Canonical, Title-Case labels for every working-surface view — the single
 * source of truth shared by the left rail (AppRail), the dropdown selectors
 * (TopNav / ViewSelector), and the right-panel ViewHeader. Keeping these in
 * one place kills the drift that left the panel showing the internal id
 * "SECTORS" while the nav said "Markets".
 *
 * `board` is dynamic (the symbol being researched) so it isn't in the map —
 * use `viewTitle()` to resolve it.
 */
export const VIEW_TITLES: Record<Exclude<ViewId, "board">, string> = {
  // "Plan", not "Strategy" (2026-08-26). The tab was showing "Strategy" on the
  // rail and "Plan" inside the page, which had to be resolved one way; this is
  // the way. What the tab contains is Build → Your policy → Getting there →
  // What to watch, which is a plan. "Strategy" is the abstract noun for the
  // activity; "Plan" is the concrete noun for the thing you leave with, it is
  // plainer English, and it is the word the customer already has in mind when
  // they say they will not pay 1% for one. The route id stays `plan`, which it
  // always was.
  plan: "Plan",
  updates: "Daily brief",
  portfolio: "Portfolio",
  positions: "Positions",
  // Renamed from "Ideas" 2026-08-26. This surface answers a name, a theme or a
  // listing the user ARRIVED with; "Ideas" promised the opposite — that we
  // generate them — to a customer whose stated problem is too many names
  // arriving unasked. "Research" covers stocks, themes and IPOs alike, says
  // what you are doing rather than what we are pushing, and is not jargon.
  ideas: "Research",
  themes: "Themes",
  ipo: "IPOs",
  sectors: "Sectors",
  markets: "Markets",
  saved: "Saved",
  deploy: "Deploy",
};

/** Resolve a view's display title (board → the symbol, else the canonical label). */
export function viewTitle(view: ViewId, boardSymbol?: string | null): string {
  if (view === "board") return boardSymbol || "Research";
  return VIEW_TITLES[view] ?? view;
}
