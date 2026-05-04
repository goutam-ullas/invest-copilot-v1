"use client";

/**
 * Regulatory disclaimer banner. Must appear on every screen that shows
 * investment analysis, verdicts, or portfolio recommendations.
 *
 * Compact variant: single-line footer for cards/panels.
 * Full variant: visible banner at top of strategy/holdings screens.
 */

type Props = {
  variant?: "full" | "compact";
};

export function Disclaimer({ variant = "compact" }: Props) {
  if (variant === "full") {
    return (
      <div className="disclaimerBanner">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ flexShrink: 0, marginTop: 1 }}>
          <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
        </svg>
        <span>
          For informational purposes only. Not investment advice. Consult a qualified financial advisor before making investment decisions.
        </span>
      </div>
    );
  }

  return (
    <p className="disclaimerCompact">
      AI-generated analysis for informational purposes only. Not investment advice.
      Verify in SEC filings before trading.
    </p>
  );
}
