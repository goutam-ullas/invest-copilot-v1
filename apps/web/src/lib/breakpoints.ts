/**
 * Breakpoint constants — single source of truth.
 *
 * Path B2 (2026-05-17). Previously the codebase used five inconsistent
 * breakpoints (375 / 480 / 600 / 640 / 700 / 768) across CSS @media
 * rules + JS `useIsMobile()`. A card at 480–639px got mobile state in
 * JS but desktop CSS, leading to subtle layout drift.
 *
 * Convention going forward:
 *
 *   Tailwind triad (640 / 768 / 1024) for the bulk of layout work
 *   + an ultra-narrow tier (380) for one-handed phone reach.
 *
 *   - SM   (640) : phone vs everything else. Default for `useIsMobile()`.
 *   - MD   (768) : tablet portrait. Where bottom nav still shows.
 *   - LG   (1024): desktop. Three-column layout activates.
 *   - XS   (380) : ultra-narrow phone (iPhone SE-ish). Reserved for
 *                  TopNav button shrinking + similar dense-chrome cases.
 *                  Do NOT use this tier for content layout.
 *
 * Legacy breakpoints (480, 600, 700) are deprecated. Don't add new
 * media queries at those widths; migrate existing rules to the
 * standard tiers when convenient.
 */

export const BP = {
  /** Ultra-narrow phones (iPhone SE 1st gen, fold-portrait). */
  XS: 380,
  /** Phone — Tailwind `sm`. Default mobile threshold for `useIsMobile()`. */
  SM: 640,
  /** Tablet portrait — Tailwind `md`. Where bottom nav still shows. */
  MD: 768,
  /** Desktop — Tailwind `lg`. Three-column layout activates above this. */
  LG: 1024,
  /** Scrollytelling threshold. Below this the symbol-brief ScrollStage
   *  degrades from sticky-figure + scrolling-prose to a stacked
   *  figure-then-prose column (a sticky side panel needs the width). */
  STAGE: 960,
} as const;

/** CSS media-query strings (matched by `(max-width: N - 1px)` for the
 *  desktop-first style the codebase uses). Use in template literals or
 *  pass directly to `window.matchMedia()`. */
export const MQ = {
  /** Matches when viewport ≤ 379px (XS phones only). */
  xsDown: `(max-width: ${BP.XS - 1}px)`,
  /** Matches when viewport ≤ 639px (any phone). */
  smDown: `(max-width: ${BP.SM - 1}px)`,
  /** Matches when viewport ≤ 767px (phone + small tablet). */
  mdDown: `(max-width: ${BP.MD - 1}px)`,
  /** Matches when viewport ≤ 1023px (everything-but-desktop). */
  lgDown: `(max-width: ${BP.LG - 1}px)`,
  /** Matches when viewport ≥ 640px (anything-but-phone). */
  smUp: `(min-width: ${BP.SM}px)`,
  /** Matches when viewport ≥ 768px (tablet+). */
  mdUp: `(min-width: ${BP.MD}px)`,
  /** Matches when viewport ≥ 1024px (desktop+). */
  lgUp: `(min-width: ${BP.LG}px)`,
} as const;

/** Legacy alias kept so existing callers don't break.
 *  Prefer `BP.SM` in new code. */
export const BREAKPOINT_MOBILE = BP.SM;
