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
  // "Decisions", not "Strategy" or "Plan" (2026-09-26). The surface contains
  // Exposure → Target → Route → Save & watch, but the user is not here to make
  // a static plan; they are here to decide what is intentional, what should
  // change, and what would bring them back. The route id stays `plan`, which it
  // always was.
  plan: "Decisions",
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
  saved: "Monitor",
  deploy: "Deploy",
};

/** Resolve a view's display title (board → the symbol, else the canonical label). */
export function viewTitle(view: ViewId, boardSymbol?: string | null): string {
  if (view === "board") return boardSymbol || "Research";
  return VIEW_TITLES[view] ?? view;
}
