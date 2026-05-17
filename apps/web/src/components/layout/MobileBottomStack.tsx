/**
 * MobileBottomStack — coordinated positioning for the mobile bottom strip.
 *
 * Path B1 (2026-05-17). The mobile UI audit at
 * `.claude/plans/list-uncommitted-changes-elegant-hammock.md` found 13
 * `position: fixed` elements in `globals.css` competing for the same
 * thumb-zone real estate at the bottom of the viewport. Result: FAB,
 * feedback button, tab bar, demo intercept, and toasts all stacked on
 * top of each other at different hand-tuned offsets.
 *
 * Single source of truth = CSS custom properties on `:root` in
 * `apps/web/src/app/globals.css`. The React side here mirrors the
 * tokens in TypeScript for callers that need to read positions from
 * JS (rare — most consumers should reach for the CSS var).
 *
 * Tiers (bottom-up):
 *
 *   ┌──────────────────────────────┐  toast (e.g. DemoFeedbackIntercept)
 *   │                              │
 *   ├──────────────────────────────┤  fab (chat FAB, feedback button)
 *   │                              │
 *   ├──────────────────────────────┤  tab bar (.mobileBottomBar / .mobileTabBar)
 *   │                              │
 *   ├── safe-area-inset-bottom ────┤
 *
 * Content-scroll areas reserve `--mbs-content-pad-bottom` of padding-
 * bottom so list tails don't hide behind the FAB row.
 *
 * USAGE (preferred — CSS var):
 *
 *   .myFloatingThing {
 *     position: fixed;
 *     bottom: var(--mbs-fab-bottom);     // or --mbs-toast-bottom
 *     z-index: var(--mbs-z-fab);
 *   }
 *
 * USAGE (rare — TS constants for inline styles when the component
 * has no className):
 *
 *   import { MBS } from "@/components/layout/MobileBottomStack";
 *
 *   <div style={{ position: "fixed", bottom: MBS.toastBottomVar }} />
 *
 * NEW FLOATING WIDGETS: pick a tier here. Do NOT introduce a new
 * hardcoded `bottom: 80px` (or similar) — extend the token system
 * instead. If your widget genuinely needs a tier between FAB and
 * toast (e.g. a secondary FAB), add it to globals.css `:root` and
 * mirror it here.
 */

export const MBS = {
  // CSS var references — preferred over hardcoded fallbacks. Use the
  // `*Var` form in inline `style={{}}` props (passed as a string).
  tabBarBottomVar: "var(--mbs-tab-bar-bottom)",
  fabBottomVar: "var(--mbs-fab-bottom)",
  toastBottomVar: "var(--mbs-toast-bottom)",
  contentPadBottomVar: "var(--mbs-content-pad-bottom)",

  // z-index tier references. Numeric fallbacks match the values
  // declared in globals.css:root.
  zTabBar: "var(--mbs-z-tab-bar)",
  zFab: "var(--mbs-z-fab)",
  zToast: "var(--mbs-z-toast)",

  // Tier heights — useful when you need to lay out around the stack.
  // Keep these in sync with :root in globals.css.
  tabBarHeightVar: "var(--mbs-tab-bar-h)",
  fabHeightVar: "var(--mbs-fab-h)",
} as const;
