"use client";

/**
 * The Portfolio tab's reason for existing: which of these holdings have you
 * actually decided about? One row per holding: weight and P&L, then what the
 * read supplies (newest print and a single-driver model stress) and the view you
 * recorded, or none. The readout above it is the north star as a sentence.
 * Nothing here is a verdict; the view column is yours.
 */
import React, { useEffect, useState } from "react";
import { getConvictionCoverage } from "@/lib/client";
import type { ConvictionCoverage, EnrichedHolding } from "@/lib/types";

const fmtPct = (v: number | null | undefined, digits = 1) =>
  v == null || Number.isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
const fmtW = (v: number | null | undefined) => (v == null ? "—" : `${v.toFixed(1)}%`);
const fmtPnl = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(0)}%`);
const fmtDate = (d?: string | null) => {
  if (!d) return "—";
  try { return new Date(d + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" }); } catch { return d; }
};

function forensicEvidence(detail?: string | null): { label: string; explanation: string } {
  if (detail === "manipulation_flag") {
    return {
      label: "Accounting evidence",
      explanation: "Review the receivables, margins, accruals, and sales-growth inputs before relying on reported earnings quality.",
    };
  }
  if (detail === "quality_flag") {
    return {
      label: "Quality evidence",
      explanation: "Review profitability, leverage, liquidity, and operating-efficiency inputs before relying on financial quality.",
    };
  }
  if (detail === "accruals_flag") {
    return {
      label: "Cash-conversion evidence",
      explanation: "Review cash conversion and working-capital drivers before relying on reported earnings quality.",
    };
  }
  return {
    label: "Evidence flag",
    explanation: detail || "One of the financial-quality inputs needs a closer look.",
  };
}

function fallbackCoverageFromHoldings(holdings?: EnrichedHolding[] | null): ConvictionCoverage | null {
  const rows = (holdings || []).filter((h) => h?.symbol);
  if (!rows.length) return null;
  const total = rows.reduce((s, h) => s + Number(h.mkt_value || 0), 0);
  return {
    ok: true,
    coverage: {
      n_holdings: rows.length,
      n_with_view: 0,
      money_pct: 0,
      n_with_read: rows.filter((h) => h.covered || h.coverage_tier).length,
    },
    holdings: rows.map((h) => ({
      symbol: h.symbol,
      qty: h.qty,
      mkt_value: h.mkt_value,
      weight_pct: h.current_weight ?? (total > 0 && h.mkt_value != null ? (Number(h.mkt_value) / total) * 100 : null),
      unrealized_pnl_pct: h.unrealized_pnl_pct,
      structure: h.covered || h.coverage_tier ? { status: h.coverage_tier || "active" } : null,
      last_print: null,
      read: null,
      view: null,
      rests_on: null,
    })),
  };
}

export function CoverageTable({
  onOpen,
  initial,
  fallbackHoldings,
  isDemo = false,
}: {
  onOpen?: (symbol: string) => void;
  initial?: ConvictionCoverage | null;
  fallbackHoldings?: EnrichedHolding[] | null;
  isDemo?: boolean;
}) {
  const [data, setData] = useState<ConvictionCoverage | null>(initial ?? null);
  const [error, setError] = useState<string | null>(null);
  const [activeView, setActiveView] = useState<{
    symbol: string;
    stance: string;
    createdAt?: string | null;
    revisit?: string | null;
    isDemo: boolean;
  } | null>(null);
  const fallback = fallbackCoverageFromHoldings(fallbackHoldings);
  const sourceHoldingBySymbol = new Map(
    (fallbackHoldings || []).map((holding) => [(holding.symbol || "").toUpperCase(), holding]),
  );
  useEffect(() => {
    if (initial) return;
    let alive = true;
    getConvictionCoverage().then((r) => { if (alive) setData(r); }).catch((e) => { if (alive) setError(e?.message || "could not load"); });
    return () => { alive = false; };
  }, [initial]);
  const usingFallback = !data && !!fallback;
  const view = data || fallback;
  if (error && !fallback) return <p className="portfolioMuted" style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Coverage could not be loaded: {error}.</p>;
  if (!view) return <p style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Loading your holdings…</p>;
  const rows = view.holdings || [];
  const cov = view.coverage;
  if (rows.length === 0) return <p style={{ fontSize: "0.85rem", color: "var(--muted)" }}>No holdings yet. Connect a broker or import a CSV and each name gets a read.</p>;
  const muted: React.CSSProperties = { color: "var(--text-2, var(--muted))", fontSize: "0.85rem" };
  return (
    <div>
      {(error && fallback) || usingFallback ? (
        <p className="portfolioMuted" style={{ fontSize: "0.85rem", color: "var(--muted)", margin: "0 0 8px" }}>
          Showing holdings immediately; saved views and priced reads fill in as soon as they are available.
        </p>
      ) : null}
      {cov && (
        <p style={{ fontSize: "0.95rem", color: "var(--text-2, var(--text))", margin: "0 0 10px", lineHeight: 1.5 }}>
          {usingFallback ? (
            <>Checking recorded views and priced reads for <b>{cov.n_holdings}</b> holdings.</>
          ) : (
            <>
              {isDemo ? (
                <>
                  <b>{cov.n_with_view} of {cov.n_holdings}</b> holdings, <b>{cov.money_pct.toFixed(0)}%</b> of the money, have sample views pre-recorded for this demo.
                </>
              ) : (
                <>
                  <b>{cov.n_with_view} of {cov.n_holdings}</b> holdings, <b>{cov.money_pct.toFixed(0)}%</b> of the money, have a view you recorded.
                </>
              )}
              {cov.n_with_read < cov.n_holdings ? <span style={muted}> {cov.n_holdings - cov.n_with_read} {cov.n_holdings - cov.n_with_read === 1 ? "name has" : "names have"} no read yet.</span> : null}
            </>
          )}
        </p>
      )}
      <div className="coverageTableFrame" style={{ overflowX: "auto" }}>
        <table className="landingStressTable" style={{ width: "100%", fontSize: "0.84rem" }} aria-label="holdings and recorded views">
          <thead>
            <tr>
              <th>Holding</th><th>Rests on · single-driver stress</th><th>Against the stress</th><th style={{ textAlign: "right" }}>Your bar</th><th>Your view</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((h) => {
              const sourceHolding = sourceHoldingBySymbol.get((h.symbol || "").toUpperCase());
              const evidenceFlag = sourceHolding?.forensic_flag
                ? forensicEvidence(sourceHolding.forensic_detail)
                : null;
              const readConsistent = h.read_consistent !== false && (!h.read_consistency || h.read_consistency.status === "pass");
              const needs = readConsistent ? h.read?.common_growth_delta : null;
              const v = h.view;
              const r = readConsistent ? h.rests_on : null;
              const outsideUsefulRange = r?.bar != null && Math.abs(r.bar) > 1;
              const tone = (st?: string | null) => st === "cleared" || st === "above" ? "var(--tone-good)" : st === "below" ? "var(--tone-bad)" : "var(--muted)";
              const level = (x: number | null | undefined) => (x == null ? "—" : `${x > 0 ? "+" : ""}${(x * 100).toFixed(0)}%`);
              const printText = (x: number | null | undefined) => x == null ? (h.last_print ? "needs mapping" : "pending") : level(x);
              const line2: React.CSSProperties = { ...muted, display: "block", marginTop: 3, fontSize: "var(--fs-app-small, 0.85rem)" };
              const viewCompact = v?.stance
                ? isDemo
                  ? `Sample ${v.stance.toUpperCase()}`
                  : `${v.stance.toUpperCase()}${v.created_at ? ` · ${fmtDate(v.created_at)}` : ""}`
                : usingFallback
                  ? "Open read"
                  : isDemo
                    ? "Sample pending"
                    : "No view";
              const openView = (event: React.MouseEvent<HTMLButtonElement>) => {
                event.stopPropagation();
                if (v?.stance) {
                  setActiveView({
                    symbol: h.symbol,
                    stance: v.stance,
                    createdAt: v.created_at,
                    revisit: v.revisit,
                    isDemo,
                  });
                  return;
                }
                onOpen?.(h.symbol);
              };
              return (
                <tr key={h.symbol} onClick={() => onOpen?.(h.symbol)} style={{ cursor: onOpen ? "pointer" : undefined, verticalAlign: "top" }}
                    title={onOpen ? `Open the read on ${h.symbol}` : undefined}>
                  <td style={{ fontWeight: 600, whiteSpace: "nowrap" }}>
                    {h.symbol}
                    {h.structure ? null : <span style={{ ...muted, fontWeight: 400 }}> · no read yet</span>}
                    <span className="rd-num" style={{ ...line2, fontWeight: 400 }}>
                      {fmtW(h.weight_pct)}
                      {h.unrealized_pnl_pct != null ? <> · <span style={{ color: h.unrealized_pnl_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>{fmtPnl(h.unrealized_pnl_pct)}</span></> : null}
                    </span>
                    {evidenceFlag ? (
                      <span className="coverageEvidenceFlag" title={evidenceFlag.explanation}>
                        {evidenceFlag.label}
                      </span>
                    ) : null}
                  </td>
                  <td style={{ minWidth: 220 }} title={needs != null ? `single-driver model stress ${fmtPct(needs)} a year versus its trend; at trend ${h.read?.trend_price?.toFixed(0) ?? "—"} versus spot ${h.read?.spot?.toFixed(0) ?? "—"}` : undefined}>
                    {!readConsistent ? (
                      <>
                        <span style={{ color: "var(--text)" }}>Read snapshot refreshing</span>
                        <span className="rd-num" style={line2}>
                          latest active read v{h.analysis_version ?? h.structure?.version ?? "—"}; portfolio row waits for the same version
                        </span>
                      </>
                    ) : r ? (
                      <>
                        <span style={{ color: "var(--text)" }}>{r.label}</span>
                        <span className="rd-num" style={line2}>
                          {r.bar != null
                            ? <><b style={{ color: outsideUsefulRange ? "var(--tone-warn)" : "var(--accent-text, var(--accent))" }}>{outsideUsefulRange ? "outside model range" : `stress ${level(r.bar)}`}</b> · trend {level(r.trend)} · print {printText(r.last_print)}</>
                            : <>can&apos;t reach it alone · trend {level(r.trend)} · print {printText(r.last_print)}</>}
                        </span>
                        {r.last_print == null && h.last_print ? (
                          <span style={{ ...line2, color: "var(--muted)" }}>
                            latest sourced print {fmtDate(h.last_print)}; value mapping pending
                          </span>
                        ) : null}
                      </>
                    ) : <span style={muted}>—</span>}
                  </td>
                  <td>{r && r.bar != null ? <b style={{ color: tone(r.state) }}>{r.state}</b> : <span style={muted}>—</span>}</td>
                  <td className="rd-num" style={{ textAlign: "right", color: "var(--tone-info, #a78bfa)", whiteSpace: "nowrap" }}>
                    {r?.your_bar != null ? <>{level(r.your_bar)}{r.your_state ? <span style={{ ...muted, marginLeft: 4 }}>{r.your_state}</span> : null}</> : <span style={muted}>—</span>}
                  </td>
                  <td className="coverageViewCell">
                    <span className="coverageViewDesktopText">
                      {v?.stance
                        ? isDemo
                          ? <><b>Sample view: <span style={{ textTransform: "uppercase" }}>{v.stance}</span></b>{v.revisit ? <span style={line2}>sample watch: {v.revisit}</span> : null}</>
                          : <><b style={{ textTransform: "uppercase" }}>{v.stance}</b> <span style={muted}>{fmtDate(v.created_at)}</span>{v.revisit ? <span style={line2}>revisit: {v.revisit}</span> : null}</>
                        : usingFallback
                          ? <span style={{ ...muted, color: "var(--accent-text, var(--accent))" }}>open read →</span>
                          : <span style={{ ...muted, color: "var(--accent-text, var(--accent))" }}>{isDemo ? "sample view pending →" : "no view recorded →"}</span>}
                    </span>
                    <button
                      type="button"
                      className={`coverageViewMobileButton ${v?.stance ? "" : "coverageViewMobileButtonEmpty"}`}
                      onClick={openView}
                      aria-label={v?.stance ? `Show full view for ${h.symbol}` : `Open ${h.symbol} read`}
                    >
                      <span className="coverageViewMobileLabel">{viewCompact}</span>
                      <span aria-hidden="true">→</span>
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {activeView ? (
        <div className="coverageViewSheetBackdrop" role="presentation" onClick={() => setActiveView(null)}>
          <section
            className="coverageViewSheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="coverage-view-sheet-title"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="coverageViewSheetHandle" aria-hidden="true" />
            <div className="coverageViewSheetTop">
              <div>
                <div className="coverageViewSheetEyebrow">Your view</div>
                <h3 id="coverage-view-sheet-title" className="coverageViewSheetTitle">{activeView.symbol}</h3>
              </div>
              <button type="button" className="coverageViewSheetClose" onClick={() => setActiveView(null)} aria-label="Close view detail">x</button>
            </div>
            <div className="coverageViewSheetBody">
              <div className="coverageViewSheetStance">
                {activeView.isDemo ? "Sample view: " : ""}{activeView.stance.toUpperCase()}
                {!activeView.isDemo && activeView.createdAt ? <span>{fmtDate(activeView.createdAt)}</span> : null}
              </div>
              {activeView.revisit ? (
                <p>{activeView.isDemo ? "Sample watch" : "Revisit"}: {activeView.revisit}</p>
              ) : (
                <p>No watch condition has been recorded yet.</p>
              )}
            </div>
          </section>
        </div>
      ) : null}
      {(view.shared_dependencies?.length ?? 0) > 0 && (
        <p data-testid="shared-dependencies" style={{ fontSize: "0.86rem", color: "var(--text-2, var(--text))", margin: "10px 0 0", lineHeight: 1.5 }}>
          <b>Shared dependency:</b>{" "}
          {view.shared_dependencies!.slice(0, 3).map((d, i) => (
            <span key={d.counterparty}>{i > 0 ? "; " : ""}{d.symbols.join(", ")} share customer-demand evidence from <b>{d.counterparty}</b> ({d.weight_pct.toFixed(0)}% of the book)</span>
          ))}.
        </p>
      )}
      <p style={{ ...muted, marginTop: 8 }}>Rests on: the driver that moves the model most. The stress level solves that driver alone with every other input at trend; it is a diagnostic, not a forecast or requirement. Against the stress shows where the latest print landed. Your bar is the rate you typed on the name&apos;s page; Dawo checks the next print against it.</p>
    </div>
  );
}
