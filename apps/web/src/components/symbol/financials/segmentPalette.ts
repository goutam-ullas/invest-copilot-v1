/**
 * Shared color palette for segment charts. Single source of truth so
 * SegmentRevenueDonut, SegmentMixTrend, and SegmentRevenueTrend all
 * render the same color for the same segment name — important when
 * the three live stacked on the same Financials tab.
 *
 * Color assignment is by alphabetically-sorted segment name (not
 * order-of-appearance), so colors stay stable across periods even
 * when a segment appears/disappears in the latest array.
 */

export const SEGMENT_PALETTE = [
  "#1A8FD4",
  "#4ade80",
  "#a78bfa",
  "#fbbf24",
  "#22d3ee",
  "#fb7185",
  "#84cc16",
  "#f472b6",
] as const;

export function colorForSegment(name: string, allSegments: readonly string[]): string {
  const sorted = [...allSegments].sort();
  const idx = sorted.indexOf(name);
  return SEGMENT_PALETTE[(idx >= 0 ? idx : 0) % SEGMENT_PALETTE.length];
}
