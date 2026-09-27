"use client";

/**
 * The policy statement, as a document rather than a form receipt.
 *
 * This is the artifact that gets compared to what an adviser hands over, and
 * that comparison is the whole commercial argument: a set of screens gets
 * measured against free tools, a written policy you can keep gets measured
 * against the thing you were about to pay 1% a year for.
 *
 * Everything here is in the user's own voice — I will hold, I decided, I will
 * act — because they wrote it. A statement written *by* an adviser *for* a
 * client is advice; one a person writes for themselves, with the arithmetic
 * checked, is a record. Rendering it in Dawo's voice would quietly convert the
 * second into the first, which is both the wrong product and the wrong side of
 * the advice perimeter.
 *
 * Rendered natively rather than from the server's markdown so it can be styled
 * as a document; the markdown endpoint backs the download, which is the form
 * that survives leaving Dawo.
 */

import React from "react";
import { exportPolicyStatement, type IpsVersion } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { ASSET_LABELS as SHARED_LABELS, Card, Caveat, money, pct } from "./shared";
import type { DecisionRecordSummary } from "@/lib/decisionWatch";

const CADENCE_WORDS: Record<string, string> = {
  quarterly: "every quarter",
  semiannual: "twice a year",
  annual: "once a year",
  on_drift_only: "only when it drifts past the band below",
};

const LABELS: Record<string, string> = {
  global_equity: "Global equity",
  us_equity: "US large cap",
  us_small_cap: "US small cap",
  em_equity: "Emerging market equity",
  exus_equity: "Developed ex-US equity",
  nominal_bonds: "Government bonds",
  inflation_linked: "Inflation-linked bonds",
  gold: "Gold",
  commodities: "Broad commodities",
  managed_futures: "Managed futures",
  cash: "Cash",
  ...SHARED_LABELS,
};

const label = (key: string) =>
  LABELS[key] ?? key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

const asDate = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });

export function PolicyDocument({
  planId,
  current,
  history,
}: {
  planId: number;
  current: IpsVersion;
  history: IpsVersion[];
}) {
  const [busy, setBusy] = React.useState(false);
  const weights: [string, number][] = Object.entries(
    (current.target?.weights ?? {}) as Record<string, number>
  ).sort((a, b) => b[1] - a[1]);
  const record = (current.evidence?.decision_record ?? {}) as DecisionRecordSummary;
  const evidenceUsed = Array.isArray(record.evidence_used) ? record.evidence_used : [];
  const alternatives = Array.isArray(record.alternatives_considered) ? record.alternatives_considered : [];
  const currency = String(current.evidence?.live_decision_impact?.currency ?? "USD");

  return (
    <Card padding="0">
      <div style={{ padding: "26px 28px", display: "grid", gap: SPACE.xl }}>

        {/* Cover */}
        <header style={{ display: "grid", gap: SPACE.sm, borderBottom: "1px solid var(--border)", paddingBottom: SPACE.xl }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: SPACE.md, flexWrap: "wrap" }}>
            <div style={{ display: "grid", gap: 4 }}>
              <h2 style={{ ...TYPE.sectionTitle, margin: 0, letterSpacing: "-0.015em" }}>
                Investment Decision Record
              </h2>
              <div style={{ ...TYPE.caption, ...TYPE.numeric }}>
                Version {current.version} · written {asDate(current.created_at)}
                {history.length > 0 && (
                  <> · supersedes {history.length} earlier{" "}
                    {history.length === 1 ? "version" : "versions"}, kept below</>
                )}
              </div>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await exportPolicyStatement(planId, current.version);
                  trackEvent("decision_record_exported", { plan_id: planId, version: current.version });
                }
                finally { setBusy(false); }
              }}
              style={{
                appearance: "none", background: "transparent", color: "var(--accent)",
                border: "1px solid var(--accent-border, var(--border))", borderRadius: 8,
                padding: "6px 12px", fontSize: "0.78rem", fontWeight: 600,
                cursor: busy ? "wait" : "pointer", whiteSpace: "nowrap",
              }}
            >
              {busy ? "Preparing…" : "Download"}
            </button>
          </div>
          <p style={{ ...TYPE.caption, margin: 0, maxWidth: "60ch", lineHeight: 1.6 }}>
            This is my decision record. Dawo supplied the evidence and checked
            the arithmetic; the decisions here are mine.
          </p>
        </header>

        {record.statement && (
          <Section title="Decision">
            <blockquote
              style={{
                margin: 0, fontSize: "1rem", color: "var(--text)", fontWeight: 680,
                borderLeft: "3px solid var(--accent)", paddingLeft: 14, maxWidth: "62ch",
                lineHeight: 1.6,
              }}
            >
              {record.statement}
            </blockquote>
            <div style={{ ...TYPE.caption, color: "var(--text-2)" }}>
              Estimated tax cost: <strong>{record.estimated_tax_cost != null ? money(record.estimated_tax_cost, currency) : "not available from complete lots"}</strong>
            </div>
          </Section>
        )}

        <Section title="What I will hold">
          {weights.length > 0 ? (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem", maxWidth: 420 }}>
              <tbody>
                {weights.map(([key, value]) => (
                  <tr key={key} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                    <td style={{ padding: "7px 0", color: "var(--text-2)" }}>{label(key)}</td>
                    <td style={{ padding: "7px 0", textAlign: "right", ...TYPE.numeric, fontWeight: 600 }}>
                      {pct(value, 1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>No mix recorded.</Empty>
          )}
        </Section>

        <Section title="Why this, and not something else">
          <blockquote
            style={{
              margin: 0, ...TYPE.body, color: "var(--text)",
              borderLeft: "3px solid var(--accent)", paddingLeft: 14, maxWidth: "62ch",
              lineHeight: 1.65,
            }}
          >
            {current.rationale?.trim() || <Empty>Not recorded.</Empty>}
          </blockquote>
        </Section>

        {evidenceUsed.length > 0 && (
          <Section title="Evidence used">
            <div style={{ display: "grid", gap: 10, maxWidth: "66ch" }}>
              {evidenceUsed.map((item, index) => (
                <div key={`${item.label}-${index}`} style={{ display: "grid", gap: 3, paddingBottom: 9, borderBottom: "1px solid var(--border-soft)" }}>
                  <strong style={{ ...TYPE.body, fontSize: "0.82rem" }}>{item.label}</strong>
                  <span style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.55 }}>{item.detail}</span>
                  {item.source && <span style={{ ...TYPE.caption, color: "var(--muted)", fontSize: "0.68rem" }}>Source: {item.source}</span>}
                </div>
              ))}
            </div>
          </Section>
        )}

        {alternatives.length > 0 && (
          <Section title="Alternatives considered">
            <div style={{ display: "grid", gap: 9, maxWidth: "66ch" }}>
              {alternatives.map((alternative) => (
                <div key={alternative.id} style={{ display: "grid", gap: 3, padding: "9px 10px", border: `1px solid ${alternative.selected ? "var(--accent-border, var(--accent))" : "var(--border-soft)"}`, borderRadius: 8 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
                    <strong style={{ ...TYPE.body, fontSize: "0.82rem" }}>{alternative.label}</strong>
                    <span style={{ ...TYPE.caption, color: alternative.selected ? "var(--accent-text)" : "var(--muted)", fontWeight: 700 }}>
                      {alternative.selected ? "Chosen" : alternative.estimated_tax != null ? `${money(alternative.estimated_tax, currency)} tax` : "Considered"}
                    </span>
                  </div>
                  {alternative.consequence && <span style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>{alternative.consequence}</span>}
                </div>
              ))}
            </div>
          </Section>
        )}

        <Section title="When I will rebalance">
          <p style={{ ...TYPE.body, margin: 0, maxWidth: "62ch", lineHeight: 1.65 }}>
            I will look at this{" "}
            <strong>{CADENCE_WORDS[current.review_cadence] ?? "on no fixed schedule"}</strong>.
            {current.drift_band_pct != null && (
              <>
                {" "}I will act when any holding drifts more than{" "}
                <strong>{current.drift_band_pct} percentage points</strong> from the
                weight above. Inside that band I will leave it alone — that is what
                the band is for.
              </>
            )}
          </p>
        </Section>

        <Section title="What would change my mind">
          {current.revisit.length > 0 ? (
            <>
              <p style={{ ...TYPE.caption, margin: `0 0 ${SPACE.sm}px`, maxWidth: "60ch" }}>
                Written while none of it was happening, which is the only time it
                can be written honestly.
              </p>
              <ul style={{ ...TYPE.body, margin: 0, paddingLeft: 18, lineHeight: 1.7, maxWidth: "62ch" }}>
                {current.revisit.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </>
          ) : (
            <Empty>Nothing recorded. This is the section worth going back to fill in.</Empty>
          )}
        </Section>

        {record.personal_note && (
          <Section title="Personal note">
            <p style={{ ...TYPE.body, margin: 0, maxWidth: "62ch", lineHeight: 1.65 }}>{record.personal_note}</p>
          </Section>
        )}

        {history.length > 0 && (
          <Section title="What this replaced">
            <p style={{ ...TYPE.caption, margin: `0 0 ${SPACE.md}px`, maxWidth: "60ch", lineHeight: 1.6 }}>
              Kept rather than overwritten. A decision that changed twice in a year
              says something about the year, and about me, that the current
              version alone cannot.
            </p>
            <div style={{ display: "grid", gap: SPACE.md }}>
              {history.map((version) => (
                <div key={version.id} style={{ display: "grid", gap: 3 }}>
                  <div style={{ ...TYPE.caption, ...TYPE.numeric }}>
                    Version {version.version} — written {asDate(version.created_at)}
                    {version.superseded_at && <> · replaced {asDate(version.superseded_at)}</>}
                  </div>
                  {version.rationale && (
                    <div style={{ ...TYPE.caption, color: "var(--text-2)", fontStyle: "italic", maxWidth: "62ch" }}>
                      “{version.rationale}”
                    </div>
                  )}
                </div>
              ))}
            </div>
          </Section>
        )}

        <Caveat>
          Not advice, and not a recommendation. Dawo has no discretion over this
          portfolio and executes nothing.
        </Caveat>
      </div>
    </Card>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section style={{ display: "grid", gap: SPACE.sm }}>
      <h3 style={{ ...TYPE.microLabel, margin: 0 }}>{title}</h3>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <span style={{ ...TYPE.caption, fontStyle: "italic" }}>{children}</span>;
}
