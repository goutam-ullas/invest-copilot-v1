/**
 * Portfolio APIs use two explicit weight units:
 *
 * - enriched holdings and X-ray fields are percentage points (`0.97` means 0.97%).
 * - transition, tax-map, and plan weights are fractions (`0.0097` means 0.97%).
 *
 * Never infer the unit from the value. A sub-1% holding is valid percentage-
 * point data and must not be mistaken for a fraction.
 */

function finiteNumber(value: unknown): number | null {
  if (value == null || value === "" || typeof value === "boolean") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function percentagePoints(value: unknown): number | null {
  return finiteNumber(value);
}

export function fractionToPercentagePoints(value: unknown): number | null {
  const fraction = finiteNumber(value);
  return fraction == null ? null : fraction * 100;
}

export function percentagePointsToFraction(value: unknown): number | null {
  const points = finiteNumber(value);
  return points == null ? null : points / 100;
}
