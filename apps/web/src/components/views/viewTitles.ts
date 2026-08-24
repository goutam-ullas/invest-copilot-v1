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
  plan: "Transition",
  updates: "Today",
  portfolio: "Portfolio",
  positions: "Positions",
  ideas: "Ideas",
  themes: "Themes",
  trackAlong: "Track-Along",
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
