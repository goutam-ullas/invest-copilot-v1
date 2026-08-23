"use client";

/**
 * The backtesting workbench.
 *
 * The interface is built around one deliberate friction: you register the
 * hypothesis, see the bar it will have to clear, and only then run it. Every
 * other backtester lets you tweak and re-run freely, which is precisely how a
 * fitted curve comes to feel like a discovery. Here the cost of searching is
 * shown while you still have the option not to pay it.
 *
 * The interface computes and reports. It never ranks allocations, proposes one,
 * optimises toward a "best" portfolio, or pre-fills a default — doing any of
 * those would turn a tool the user drives into a recommendation, and substance
 * rather than labelling governs that.
 */

import React, { useCallback, useEffect, useState } from "react";

type Instrument = { symbol: string; display_name?: string; asset_class?: string; currency?: string };
type Half = {
  observations: number;
  start?: string;
  end?: string;
  cagr?: number;
  annualised_volatility?: number;
  max_drawdown?: number;
  sharpe_excess_zero?: number;
};
type Gate = {
  variant_index: number;
  nominal_p: number;
  adjusted_threshold: number;
  passed: boolean;
  exhausted: boolean;
  explanation: string;
  expected_false_positives: number;
  chance_of_any_false_positive: number;
};
type Sealed = {
  study_hash: string;
  variant_index: number;
  adjusted_threshold: number;
  exhausted: boolean;
  explanation: string;
};
type RunResult = {
  ok: boolean;
  in_sample: Half;
  out_of_sample: Half;
  gate: Gate;
  caveats: string[];
  family_history?: { variant_index: number; passed: boolean | null; nominal_p: number | null }[];
};

const pct = (v?: number) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);
const num = (v?: number) => (v == null ? "—" : v.toFixed(2));

/** Anonymous, per-browser. No account, no PII — it only groups a search. */
function useSessionKey(): string {
  const [key, setKey] = useState("");
  useEffect(() => {
    const existing = window.localStorage.getItem("dawo_workbench_session");
    if (existing) {
      setKey(existing);
      return;
    }
    const fresh = `wb-${crypto.randomUUID()}`;
    window.localStorage.setItem("dawo_workbench_session", fresh);
    setKey(fresh);
  }, []);
  return key;
}

export default function Workbench() {
  const sessionKey = useSessionKey();
  const [universe, setUniverse] = useState<Instrument[] | null>(null);
  const [weights, setWeights] = useState<Record<string, string>>({});
  const [criterion, setCriterion] = useState("");
  const [sealed, setSealed] = useState<Sealed | null>(null);
  const [result, setResult] = useState<RunResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch("/api/public/workbench/universe")
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => setUniverse(body?.instruments ?? []))
      .catch(() => setUniverse([]));
  }, []);

  const parsedWeights = Object.fromEntries(
    Object.entries(weights)
      .map(([symbol, value]) => [symbol, parseFloat(value)])
      .filter(([, value]) => Number.isFinite(value) && (value as number) > 0),
  ) as Record<string, number>;

  const total = Object.values(parsedWeights).reduce((a, b) => a + b, 0);
  const balanced = Math.abs(total - 1) < 0.01;

  // Any edit invalidates the seal: a registered hypothesis is a specific one.
  const editWeight = (symbol: string, value: string) => {
    setWeights((w) => ({ ...w, [symbol]: value }));
    setSealed(null);
    setResult(null);
  };

  const register = useCallback(async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = await fetch("/api/public/workbench/preregister", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_key: sessionKey,
          weights: parsedWeights,
          rebalance_every_days: 252,
          success_criterion: criterion,
        }),
      });
      const body = await response.json();
      if (response.ok) setSealed(body);
      else setError("That hypothesis could not be registered. Check the allocation and try again.");
    } catch {
      setError("Could not reach the workbench.");
    } finally {
      setBusy(false);
    }
  }, [sessionKey, parsedWeights, criterion]);

  const run = useCallback(async () => {
    if (!sealed) return;
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/public/workbench/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_key: sessionKey, study_hash: sealed.study_hash }),
      });
      const body = await response.json();
      if (response.ok) setResult(body);
      else if (body.error === "instrument_not_admitted") setError(body.hint ?? "Instrument not available.");
      else setError(describeError(body.error));
    } catch {
      setError("Could not reach the workbench.");
    } finally {
      setBusy(false);
    }
  }, [sessionKey, sealed]);

  return (
    <main style={S.page}>
      <div style={S.wrap}>
        <header style={{ marginBottom: 28 }}>
          <p style={S.eyebrow}>Workbench</p>
          <h1 style={S.h1}>Test an allocation without fooling yourself</h1>
          <p style={S.stand}>
            Most backtesters let you tweak and re-run until something looks good. Run twenty
            variants against a 5% bar and one clears it by construction — that is what a 5% bar
            means. Here you fix the hypothesis first, the out-of-sample half is held back, and the
            bar tightens every time you try another version of the same idea.
          </p>
        </header>

        {universe?.length === 0 && (
          <div style={S.notice}>
            <strong>No instruments are admitted yet.</strong>
            <p style={{ margin: "8px 0 0" }}>
              The workbench prices accumulating share classes only — our price history is
              close-only, so a distributing fund&rsquo;s income would be dropped rather than
              estimated. Each instrument is admitted only after its share class has been verified
              against the fund&rsquo;s own documentation, and none has been yet.
            </p>
          </div>
        )}

        <section style={S.card}>
          <h2 style={S.h2}>1. Set the allocation</h2>
          <p style={S.hint}>Weights must sum to 1. Long only.</p>
          {(universe ?? []).map((instrument) => (
            <div key={instrument.symbol} style={S.row}>
              <div>
                <strong>{instrument.symbol}</strong>
                <span style={S.rowMeta}>{instrument.display_name}</span>
              </div>
              <input
                type="number"
                min="0"
                max="1"
                step="0.05"
                placeholder="0.00"
                aria-label={`Weight for ${instrument.symbol}`}
                value={weights[instrument.symbol] ?? ""}
                onChange={(e) => editWeight(instrument.symbol, e.target.value)}
                style={S.input}
              />
            </div>
          ))}
          {(universe?.length ?? 0) > 0 && (
            <p style={{ ...S.hint, marginTop: 12, color: balanced ? "var(--tone-good)" : "var(--muted)" }}>
              Total: {total.toFixed(2)} {balanced ? "✓" : "— must be 1.00"}
            </p>
          )}
        </section>

        <section style={S.card}>
          <h2 style={S.h2}>2. State what would count as success</h2>
          <p style={S.hint}>
            Written down before you see the result, so it cannot be decided afterwards. This is the
            single most effective thing you can do to avoid fooling yourself.
          </p>
          <input
            type="text"
            value={criterion}
            placeholder="e.g. beats holding cash out of sample, with a shallower drawdown"
            aria-label="Success criterion"
            onChange={(e) => {
              setCriterion(e.target.value);
              setSealed(null);
            }}
            style={{ ...S.input, width: "100%" }}
          />
          <button
            type="button"
            onClick={register}
            disabled={!balanced || criterion.trim().length < 3 || busy || !sessionKey}
            style={{
              ...S.primary,
              marginTop: 14,
              opacity: !balanced || criterion.trim().length < 3 || busy ? 0.5 : 1,
            }}
          >
            {busy && !sealed ? "Registering…" : "Register this hypothesis"}
          </button>
        </section>

        {sealed && (
          <section style={sealed.exhausted ? S.exhausted : S.sealedBox}>
            <h2 style={{ ...S.h2, marginTop: 0 }}>
              {sealed.exhausted ? "This idea has been searched out" : "Registered — here is your bar"}
            </h2>
            <p style={S.sealedBody}>{sealed.explanation}</p>
            {!sealed.exhausted && (
              <button type="button" onClick={run} disabled={busy} style={{ ...S.primary, opacity: busy ? 0.5 : 1 }}>
                {busy ? "Running…" : "Run the backtest"}
              </button>
            )}
          </section>
        )}

        {error && <div style={S.error} role="alert">{error}</div>}

        {result?.ok && <ResultView result={result} />}

        <footer style={S.footer}>
          <p>
            This is a calculator you drive, not a recommendation. It reports what an allocation
            you specified would have done; it does not suggest one, rank them, or say what you
            should hold. Past results do not predict future ones.
          </p>
        </footer>
      </div>
    </main>
  );
}

function ResultView({ result }: { result: RunResult }) {
  const { gate, in_sample: ins, out_of_sample: out } = result;
  return (
    <section style={S.card} aria-label="Result">
      <div style={gate.passed ? S.verdictPass : S.verdictFail}>
        <strong>
          {gate.passed
            ? "Cleared its out-of-sample bar"
            : "Did not clear its out-of-sample bar"}
        </strong>
        <p style={{ margin: "6px 0 0", fontSize: "var(--fs-small)" }}>
          p = {gate.nominal_p.toFixed(4)} against a required p &lt; {gate.adjusted_threshold.toFixed(4)}
        </p>
      </div>

      <p style={S.hint}>{gate.explanation}</p>
      {gate.variant_index > 1 && (
        <p style={S.hint}>
          Across {gate.variant_index} tests, {gate.expected_false_positives.toFixed(1)} would look
          significant on an uncorrected bar even if nothing were there — a{" "}
          {(gate.chance_of_any_false_positive * 100).toFixed(0)}% chance that at least one does.
        </p>
      )}

      <div style={S.tableWrap}>
        <table style={S.table}>
          <thead>
            <tr>
              <th style={S.th}>Half</th>
              <th style={{ ...S.th, textAlign: "right" }}>Return p.a.</th>
              <th style={{ ...S.th, textAlign: "right" }}>Volatility</th>
              <th style={{ ...S.th, textAlign: "right" }}>Max drawdown</th>
              <th style={{ ...S.th, textAlign: "right" }}>Return / vol</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td style={S.td}>
                In sample <span style={S.rowMeta}>descriptive only</span>
              </td>
              <td style={{ ...S.td, ...S.numCell }}>{pct(ins.cagr)}</td>
              <td style={{ ...S.td, ...S.numCell }}>{pct(ins.annualised_volatility)}</td>
              <td style={{ ...S.td, ...S.numCell }}>{pct(ins.max_drawdown)}</td>
              <td style={{ ...S.td, ...S.numCell }}>{num(ins.sharpe_excess_zero)}</td>
            </tr>
            <tr>
              <td style={S.td}>
                <strong>Out of sample</strong> <span style={S.rowMeta}>the graded half</span>
              </td>
              <td style={{ ...S.td, ...S.numCell }}>{pct(out.cagr)}</td>
              <td style={{ ...S.td, ...S.numCell }}>{pct(out.annualised_volatility)}</td>
              <td style={{ ...S.td, ...S.numCell }}>{pct(out.max_drawdown)}</td>
              <td style={{ ...S.td, ...S.numCell }}>{num(out.sharpe_excess_zero)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p style={S.hint}>
        In-sample figures are shown because hiding them would be odd, not because they are
        evidence. Only the later half — never touched while the allocation was chosen — carries the
        gate.
      </p>

      <p style={S.caveats}>
        Not included: {result.caveats.map((c) => c.replace(/_/g, " ")).join("; ")}.
      </p>
    </section>
  );
}

function describeError(code?: string): string {
  switch (code) {
    case "insufficient_common_history":
      return "There is not enough overlapping history for these instruments to split and test.";
    case "weights_must_sum_to_one":
      return "The weights need to sum to 1.";
    default:
      return "That run could not be completed.";
  }
}

const S: Record<string, React.CSSProperties> = {
  page: { background: "var(--bg)", color: "var(--text)", minHeight: "100vh", padding: "48px 20px 96px" },
  wrap: { maxWidth: 800, margin: "0 auto" },
  eyebrow: {
    fontSize: "var(--fs-label)", letterSpacing: ".08em", textTransform: "uppercase",
    color: "var(--accent)", margin: "0 0 12px", fontWeight: 600,
  },
  h1: { fontSize: "var(--fs-display)", lineHeight: 1.12, margin: "0 0 16px", letterSpacing: "-0.02em" },
  stand: { fontSize: "var(--fs-subtitle)", lineHeight: 1.6, color: "var(--text-2)", margin: 0, maxWidth: "62ch" },
  card: {
    background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
    padding: 24, marginBottom: 16, boxShadow: "var(--elev-1)",
  },
  h2: { fontSize: "var(--fs-title)", margin: "0 0 6px", letterSpacing: "-0.01em" },
  hint: { fontSize: "var(--fs-small)", color: "var(--muted)", margin: "0 0 14px", lineHeight: 1.55, maxWidth: "64ch" },
  row: {
    display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12,
    padding: "10px 0", borderBottom: "1px solid var(--border-soft)",
  },
  rowMeta: { color: "var(--muted)", fontSize: "var(--fs-caption)", marginLeft: 8 },
  input: {
    background: "var(--input-bg)", border: "1px solid var(--border)", borderRadius: 8,
    padding: "10px 12px", color: "var(--text)", fontSize: "var(--fs-body)", maxWidth: 160,
  },
  primary: {
    background: "var(--accent)", color: "var(--text-inv)", border: "none", borderRadius: 8,
    padding: "12px 22px", fontSize: "var(--fs-body)", fontWeight: 600, cursor: "pointer",
  },
  sealedBox: {
    background: "var(--accent-bg)", border: "1px solid var(--accent-border)",
    borderRadius: 12, padding: 24, marginBottom: 16,
  },
  exhausted: {
    background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad)",
    borderRadius: 12, padding: 24, marginBottom: 16,
  },
  sealedBody: { fontSize: "var(--fs-small)", lineHeight: 1.6, color: "var(--text-2)", margin: "0 0 16px", maxWidth: "64ch" },
  notice: {
    background: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn)", borderRadius: 12,
    padding: "16px 20px", marginBottom: 20, fontSize: "var(--fs-small)", lineHeight: 1.55, color: "var(--text-2)",
  },
  error: {
    background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad)", borderRadius: 12,
    padding: "16px 20px", marginBottom: 16, fontSize: "var(--fs-small)", lineHeight: 1.55,
  },
  verdictPass: {
    background: "var(--tone-good-bg)", border: "1px solid var(--tone-good)",
    borderRadius: 8, padding: "14px 18px", marginBottom: 16, color: "var(--text)",
  },
  verdictFail: {
    background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad)",
    borderRadius: 8, padding: "14px 18px", marginBottom: 16, color: "var(--text)",
  },
  tableWrap: { overflowX: "auto", border: "1px solid var(--border)", borderRadius: 8, marginBottom: 14 },
  table: { width: "100%", borderCollapse: "collapse", fontSize: "var(--fs-small)", minWidth: 560 },
  th: {
    textAlign: "left", padding: "10px 14px", background: "var(--card2)", color: "var(--muted)",
    fontSize: "var(--fs-caption)", textTransform: "uppercase", letterSpacing: ".06em",
    borderBottom: "1px solid var(--border)", whiteSpace: "nowrap", fontWeight: 600,
  },
  td: { padding: "10px 14px", borderBottom: "1px solid var(--border-soft)" },
  numCell: { textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" },
  caveats: { fontSize: "var(--fs-caption)", color: "var(--muted)", lineHeight: 1.55, margin: 0 },
  footer: {
    fontSize: "var(--fs-caption)", color: "var(--muted)", lineHeight: 1.6,
    borderTop: "1px solid var(--border-soft)", paddingTop: 18, marginTop: 30,
  },
};
