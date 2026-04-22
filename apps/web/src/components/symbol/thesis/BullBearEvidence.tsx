"use client";

/**
 * BullBearEvidence — parallel two-column bull / bear cases.
 *
 * Sources per case, in preference order:
 *   1. ck.bull_champion.items[] / ck.adversarial_challenge.items[]
 *      (enriched with peer_analog + source_line filing quote)
 *   2. narrative.bull_cases[] / narrative.bear_cases[] (plain
 *      {title, body} structures)
 *
 * Each bullet shows title + body, plus inline pills for peer_analog
 * and a clickable filing-quote pill that opens EvidenceDrawer in PR3.
 * For PR2 the pill just shows a tooltip with the source_line.
 */

import React from "react";

export type BullBearCase = {
  title?: string | null;
  body?: string | null;
  peer_analog?: string | null;
  source_line?: string | null;
  /** Phase 7.24/Bug 8 follow-up — direct EDGAR link built from the
   *  filing's accession_no in the backend. When present, the "filing
   *  excerpt" pill becomes a clickable <a> that opens in a new tab;
   *  otherwise it stays as a tooltip-only span. */
  source_url?: string | null;
  /** Phase 7.24/Bug 8 follow-up — Item 1A / Item 7 category tag
   *  (technology_risk, regulatory_tailwind, …). Rendered as a small
   *  prefix on the filing-excerpt pill so readers see WHAT kind of
   *  disclosure they're looking at without opening EDGAR. */
  category?: string | null;
};

export type BullBearEvidenceProps = {
  bullCases?: BullBearCase[];
  bearCases?: BullBearCase[];
  primaryRisk?: string | null;
  keyDisagreements?: string[];
};

export function BullBearEvidence(props: BullBearEvidenceProps) {
  const bull = props.bullCases || [];
  const bear = props.bearCases || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 14,
        }}
      >
        <CaseColumn side="bull" cases={bull} />
        <CaseColumn side="bear" cases={bear} />
      </div>

      {props.primaryRisk && (
        <div
          style={{
            padding: "12px 14px",
            background: "rgba(248, 113, 113, 0.08)",
            border: "1px solid rgba(248, 113, 113, 0.25)",
            borderRadius: 8,
          }}
        >
          <div
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--tone-bad, #f87171)",
              fontWeight: 700,
              marginBottom: 4,
            }}
          >
            Primary risk
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>
            {props.primaryRisk}
          </div>
        </div>
      )}

      {props.keyDisagreements && props.keyDisagreements.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
          <span
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              fontWeight: 700,
              marginRight: 4,
            }}
          >
            Key disagreements
          </span>
          {props.keyDisagreements.slice(0, 6).map((kd, i) => (
            <span
              key={i}
              style={{
                fontSize: "0.7rem",
                padding: "3px 8px",
                background: "var(--card2, #1a1c20)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 999,
                color: "var(--text)",
              }}
            >
              {kd}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function CaseColumn({
  side,
  cases,
}: {
  side: "bull" | "bear";
  cases: BullBearCase[];
}) {
  const color = side === "bull" ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)";
  const label = side === "bull" ? "Bull cases" : "Bear cases";

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
      }}
    >
      <div
        style={{
          fontSize: "0.6rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          color,
          fontWeight: 700,
          marginBottom: 10,
        }}
      >
        {label}
      </div>
      {cases.length === 0 ? (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            fontStyle: "italic",
          }}
        >
          No {side} cases articulated.
        </div>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 12 }}>
          {cases.map((c, i) => (
            <li key={i}>
              <CaseBullet bullet={c} sideColor={color} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CaseBullet({
  bullet,
  sideColor,
}: {
  bullet: BullBearCase;
  sideColor: string;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {bullet.title && (
        <div
          style={{
            fontSize: "0.82rem",
            fontWeight: 700,
            color: "var(--text)",
            lineHeight: 1.35,
          }}
        >
          {bullet.title}
        </div>
      )}
      {bullet.body && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            lineHeight: 1.5,
          }}
        >
          {bullet.body}
        </div>
      )}
      {(bullet.peer_analog || bullet.source_line) && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 2 }}>
          {bullet.peer_analog && (
            <span
              title={bullet.peer_analog}
              style={{
                fontSize: "0.66rem",
                padding: "2px 8px",
                background: `color-mix(in srgb, ${sideColor} 12%, transparent)`,
                color: sideColor,
                borderRadius: 999,
                fontWeight: 600,
                border: `1px solid color-mix(in srgb, ${sideColor} 30%, transparent)`,
              }}
            >
              ≈ {truncate(bullet.peer_analog, 60)}
            </span>
          )}
          {bullet.source_line && (() => {
            // Phase 7.24/Bug 8 follow-up — when we have a real EDGAR URL,
            // render the pill as a clickable link (opens in new tab); else
            // fall back to the tooltip-only span. Category tag goes into
            // the visible label so readers see WHICH disclosure section.
            const label = bullet.category
              ? bullet.category.replace(/_/g, " ")
              : "filing excerpt";
            const tooltip = `${bullet.source_line}${bullet.source_url ? " · click to open on SEC.gov" : ""}`;
            const style: React.CSSProperties = {
              fontSize: "0.66rem",
              padding: "2px 8px",
              background: "var(--card2, #1a1c20)",
              color: "var(--muted)",
              borderRadius: 999,
              border: "1px dashed var(--border, rgba(255,255,255,0.12))",
              fontWeight: 600,
              textDecoration: "none",
              whiteSpace: "nowrap",
              textTransform: "capitalize",
            };
            if (bullet.source_url) {
              return (
                <a
                  href={bullet.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={tooltip}
                  style={{ ...style, cursor: "pointer" }}
                >
                  {label} ↗
                </a>
              );
            }
            return (
              <span title={tooltip} style={{ ...style, cursor: "help" }}>
                {label}
              </span>
            );
          })()}
        </div>
      )}
    </div>
  );
}

function truncate(s: string, n: number): string {
  if (s.length <= n) return s;
  return s.slice(0, n - 1).trimEnd() + "…";
}
