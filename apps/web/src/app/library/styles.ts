import type React from "react";

/**
 * Shared presentation for the research library.
 *
 * Tokens only — never literal colours — so both themes resolve from the app's
 * design system rather than from anything hardcoded here.
 */
export const L: Record<string, React.CSSProperties> = {
  page: { background: "var(--bg)", color: "var(--text)", minHeight: "100vh", padding: "48px 20px 96px" },
  wrap: { maxWidth: 780, margin: "0 auto" },
  eyebrow: {
    fontSize: "var(--fs-label)", letterSpacing: ".08em", textTransform: "uppercase",
    color: "var(--accent)", margin: "0 0 12px", fontWeight: 600,
  },
  h1: { fontSize: "var(--fs-display)", lineHeight: 1.12, margin: "0 0 16px", letterSpacing: "-0.02em" },
  stand: { fontSize: "var(--fs-subtitle)", lineHeight: 1.6, color: "var(--text-2)", margin: "0 0 32px", maxWidth: "62ch" },
  h2: { fontSize: "var(--fs-title)", margin: "40px 0 10px", letterSpacing: "-0.01em" },
  p: { fontSize: "var(--fs-body)", lineHeight: 1.68, color: "var(--text-2)", margin: "0 0 16px", maxWidth: "64ch" },
  card: {
    background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
    padding: 22, marginBottom: 14, boxShadow: "var(--elev-1)",
  },
  cardTitle: { fontSize: "var(--fs-subtitle)", margin: "0 0 6px", letterSpacing: "-0.01em" },
  cardBody: { fontSize: "var(--fs-small)", lineHeight: 1.6, color: "var(--text-2)", margin: 0, maxWidth: "64ch" },
  verdict: {
    fontSize: "var(--fs-caption)", textTransform: "uppercase", letterSpacing: ".07em",
    color: "var(--tone-bad)", border: "1px solid var(--tone-bad)", background: "var(--tone-bad-bg)",
    borderRadius: 4, padding: "3px 8px", whiteSpace: "nowrap", fontWeight: 600,
  },
  rowHead: { display: "flex", gap: 12, alignItems: "baseline", flexWrap: "wrap", marginBottom: 6 },
  tableWrap: { overflowX: "auto", border: "1px solid var(--border)", borderRadius: 8, marginBottom: 18 },
  table: { width: "100%", borderCollapse: "collapse", fontSize: "var(--fs-small)", minWidth: 460 },
  th: {
    textAlign: "left", padding: "10px 14px", background: "var(--card2)", color: "var(--muted)",
    fontSize: "var(--fs-caption)", textTransform: "uppercase", letterSpacing: ".06em",
    borderBottom: "1px solid var(--border)", whiteSpace: "nowrap", fontWeight: 600,
  },
  td: { padding: "10px 14px", borderBottom: "1px solid var(--border-soft)" },
  num: { textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" },
  notice: {
    background: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn)", borderRadius: 12,
    padding: "16px 20px", marginBottom: 20, fontSize: "var(--fs-small)",
    lineHeight: 1.6, color: "var(--text-2)",
  },
  navGrid: { display: "grid", gap: 14, marginTop: 8 },
  navCard: {
    display: "block", textDecoration: "none", background: "var(--card)",
    border: "1px solid var(--border)", borderRadius: 12, padding: 22, boxShadow: "var(--elev-1)",
  },
  navTitle: { fontSize: "var(--fs-subtitle)", margin: "0 0 6px", color: "var(--text)", letterSpacing: "-0.01em" },
  navBody: { fontSize: "var(--fs-small)", lineHeight: 1.6, color: "var(--text-2)", margin: 0 },
  back: { fontSize: "var(--fs-small)", color: "var(--accent)", textDecoration: "none", display: "inline-block", marginBottom: 22 },
  footer: {
    fontSize: "var(--fs-caption)", color: "var(--muted)", lineHeight: 1.6,
    borderTop: "1px solid var(--border-soft)", paddingTop: 18, marginTop: 44,
  },
};

export const LIBRARY_DISCLOSURE =
  "This library is published for general information. It is identical for every reader, is not tailored to anyone's circumstances, and is not a recommendation to buy, sell or hold any investment. Past results do not predict future ones.";
