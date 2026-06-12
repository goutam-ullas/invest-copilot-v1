"use client";

import { IpoResearchCard } from "@/components/opportunities/IpoResearchCard";
import type { IpoResearch } from "@/lib/types";

/**
 * IPO deep-dive body. A freshly-listed IPO has no analyst consensus, insider
 * (Form 4) activity, multi-year forensics, or full technicals yet — so the
 * standard equity tabs (Scenarios/Valuation/Quality/Catalysts) render mostly
 * empty. Mirroring the ETF branch in SymbolPage, render the IPO-specific
 * research instead — pricing view, first-trade range, lockup schedule, peer
 * IPOs, S-1 divergences — plus an honest "limited history" note about what
 * unlocks as the listing matures.
 */
export function IpoSymbolBody({
  research,
  onAskDawo,
}: {
  research: IpoResearch;
  onAskDawo?: (q: string) => void;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, paddingTop: 4 }}>
      {/* Already inside the symbol research view, so "open research" is a no-op. */}
      <IpoResearchCard research={research} onAskDawo={onAskDawo} onOpenResearch={() => {}} />

      <div
        style={{
          background: "var(--card)",
          border: "1px solid var(--border)",
          borderRadius: 10,
          padding: "12px 14px",
          fontSize: "0.78rem",
          lineHeight: 1.6,
          color: "var(--text-2)",
        }}
      >
        <div style={{ fontWeight: 700, color: "var(--text)", marginBottom: 4 }}>
          IPO — limited history
        </div>
        Dawo&apos;s view here is <strong>model-derived from the S-1</strong>, not Wall
        Street consensus. A freshly-listed company doesn&apos;t yet carry the signals a
        seasoned name does — these unlock over time:
        <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
          <li><strong>Analyst consensus &amp; price targets</strong> — coverage typically initiates ~30–90 days after listing.</li>
          <li><strong>Insider (Form&nbsp;4) activity</strong> — the ~180-day lockup blocks insider trades.</li>
          <li><strong>Multi-year forensics</strong> (Beneish / Piotroski) — only the S-1 exists today; quality is read from the prospectus.</li>
          <li><strong>Full technicals &amp; 52-week range</strong> — build up as trading history accrues.</li>
        </ul>
      </div>
    </div>
  );
}
