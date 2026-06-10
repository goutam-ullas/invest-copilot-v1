import { useState } from "react";
import { View, Pressable, StyleSheet } from "react-native";
import type { PortfolioRiskAnalyticsResponse, EnrichedHolding } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Card, Txt, Pill, useTheme } from "../ui";

function concentrationVerdict(hhi: number | null): { tone: "good" | "warn" | "bad"; label: string } {
  if (hhi == null) return { tone: "warn", label: "—" };
  if (hhi >= 0.25) return { tone: "bad", label: "Concentrated" };
  if (hhi >= 0.15) return { tone: "warn", label: "Moderately concentrated" };
  return { tone: "good", label: "Diversified" };
}

const pct = (v: number | null) => (typeof v === "number" ? `${Math.abs(v * 100).toFixed(1)}%` : "—");

export function RiskCard({
  data,
  holdings,
}: {
  data: PortfolioRiskAnalyticsResponse;
  holdings?: EnrichedHolding[];
}) {
  const t = useTheme();
  const [expanded, setExpanded] = useState(false);

  if (!data.available) {
    return (
      <Card>
        <Txt tone="muted" variant="small">
          {data.reason || "Risk analytics need at least a couple of holdings with price history."}
        </Txt>
      </Card>
    );
  }

  const conc = concentrationVerdict(data.concentration_hhi);
  const pair = data.max_correlated_pair;

  const topHoldings = (holdings ?? [])
    .filter(h => typeof h.current_weight === "number")
    .sort((a, b) => (b.current_weight ?? 0) - (a.current_weight ?? 0))
    .slice(0, 5);

  const corrPairs = getTopCorrelatedPairs(data.correlation_matrix, 3);
  const leastCorrPairs = getLeastCorrelatedPairs(data.correlation_matrix, 2);

  return (
    <Card>
      {/* Concentration header */}
      <Pressable
        onPress={() => setExpanded(e => !e)}
        style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}
      >
        <Txt weight="700">Concentration</Txt>
        <Pill tone={conc.tone}>{conc.label}</Pill>
      </Pressable>

      {/* Concentration bar — top 5 holdings */}
      {topHoldings.length > 0 ? (
        <View style={{ marginBottom: 12 }}>
          <View style={{
            flexDirection: "row", height: 20, borderRadius: radius.sm,
            overflow: "hidden", backgroundColor: t.bgInset,
          }}>
            {topHoldings.map((h, i) => (
              <View
                key={h.symbol}
                style={{
                  width: `${h.current_weight ?? 0}%`,
                  backgroundColor: BAR_COLORS[i % BAR_COLORS.length],
                  justifyContent: "center",
                  alignItems: "center",
                }}
              >
                {(h.current_weight ?? 0) > 8 ? (
                  <Txt variant="caption" weight="700" style={{ color: "#fff", fontSize: 9 }}>
                    {h.symbol}
                  </Txt>
                ) : null}
              </View>
            ))}
          </View>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 4 }}>
            {topHoldings.map((h, i) => (
              <View key={h.symbol} style={{ flexDirection: "row", alignItems: "center", gap: 3 }}>
                <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: BAR_COLORS[i % BAR_COLORS.length] }} />
                <Txt variant="caption" tone="muted">{h.symbol} {(h.current_weight ?? 0).toFixed(1)}%</Txt>
              </View>
            ))}
          </View>
        </View>
      ) : null}

      {/* Risk metrics grid */}
      <View style={{ flexDirection: "row", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
        <Metric label="1-day VaR (95%)" value={pct(data.portfolio_var_95)} tone={tonify(data.portfolio_var_95, 0.03)} />
        <Metric label="CVaR (95%)" value={pct(data.portfolio_cvar_95)} tone={tonify(data.portfolio_cvar_95, 0.05)} />
        <Metric
          label="Diversification"
          value={typeof data.diversification_ratio === "number" ? data.diversification_ratio.toFixed(2) : "—"}
        />
      </View>

      {/* Correlation section */}
      {expanded ? (
        <View style={{ marginTop: 12 }}>
          {corrPairs.length > 0 ? (
            <>
              <Txt variant="caption" weight="700" style={{ marginBottom: 6 }}>Most correlated</Txt>
              {corrPairs.map((p, i) => (
                <CorrelationRow key={i} a={p.a} b={p.b} corr={p.corr} theme={t} />
              ))}
            </>
          ) : null}
          {leastCorrPairs.length > 0 ? (
            <>
              <Txt variant="caption" weight="700" style={{ marginTop: 8, marginBottom: 6 }}>Best diversifiers</Txt>
              {leastCorrPairs.map((p, i) => (
                <CorrelationRow key={i} a={p.a} b={p.b} corr={p.corr} theme={t} />
              ))}
            </>
          ) : null}
        </View>
      ) : pair ? (
        <Txt variant="caption" tone="muted" style={{ marginTop: 10 }}>
          Most correlated: {pair.pair[0]}–{pair.pair[1]} ({pair.correlation.toFixed(2)}) · Tap to expand
        </Txt>
      ) : null}

      <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
        Based on {data.symbols_analyzed} holdings · {data.days_used}d history
      </Txt>
    </Card>
  );
}

const BAR_COLORS = ["#1A8FD4", "#34C759", "#FF9500", "#AF52DE", "#FF3B30"];

function tonify(v: number | null | undefined, threshold: number): "bad" | undefined {
  return typeof v === "number" && Math.abs(v) >= threshold ? "bad" : undefined;
}

function Metric({ label, value, tone }: { label: string; value: string; tone?: "bad" }) {
  return (
    <View style={{ minWidth: 96 }}>
      <Txt variant="caption" tone="muted" numberOfLines={1}>{label}</Txt>
      <Txt variant="label" weight="800" tone={tone}>{value}</Txt>
    </View>
  );
}

function CorrelationRow({ a, b, corr, theme }: { a: string; b: string; corr: number; theme: ReturnType<typeof useTheme> }) {
  const widthPct = `${Math.min(100, Math.abs(corr) * 100)}%` as const;
  const color = corr >= 0.7 ? theme.toneBad : corr <= 0 ? theme.toneGood : theme.toneWarn;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: 4 }}>
      <Txt variant="caption" style={{ width: 90 }}>{a}–{b}</Txt>
      <View style={{ flex: 1, height: 6, borderRadius: 3, backgroundColor: theme.bgInset }}>
        <View style={{ width: widthPct as `${number}%`, height: 6, borderRadius: 3, backgroundColor: color }} />
      </View>
      <Txt variant="caption" weight="700" style={{ width: 36, textAlign: "right" }}>{corr.toFixed(2)}</Txt>
    </View>
  );
}

type CorrPair = { a: string; b: string; corr: number };

function getTopCorrelatedPairs(
  matrix: Record<string, Record<string, number | null>> | null,
  n: number,
): CorrPair[] {
  if (!matrix) return [];
  const pairs: CorrPair[] = [];
  const syms = Object.keys(matrix);
  for (let i = 0; i < syms.length; i++) {
    for (let j = i + 1; j < syms.length; j++) {
      const corr = matrix[syms[i]]?.[syms[j]];
      if (typeof corr === "number") pairs.push({ a: syms[i], b: syms[j], corr });
    }
  }
  return pairs.sort((a, b) => b.corr - a.corr).slice(0, n);
}

function getLeastCorrelatedPairs(
  matrix: Record<string, Record<string, number | null>> | null,
  n: number,
): CorrPair[] {
  if (!matrix) return [];
  const pairs: CorrPair[] = [];
  const syms = Object.keys(matrix);
  for (let i = 0; i < syms.length; i++) {
    for (let j = i + 1; j < syms.length; j++) {
      const corr = matrix[syms[i]]?.[syms[j]];
      if (typeof corr === "number") pairs.push({ a: syms[i], b: syms[j], corr });
    }
  }
  return pairs.sort((a, b) => a.corr - b.corr).slice(0, n);
}
