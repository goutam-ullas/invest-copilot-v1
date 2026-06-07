/**
 * Portfolio risk analytics (mobile) — verdict-first: a plain concentration
 * verdict up top, then VaR/CVaR, diversification, and the most-correlated pair.
 * Reads portfolioRiskAnalytics(). Phase: mobile parity v2.
 */
import { View } from "react-native";
import type { PortfolioRiskAnalyticsResponse } from "@dawo/core";
import { Card, Txt, Pill } from "../ui";

function concentrationVerdict(hhi: number | null): { tone: "good" | "warn" | "bad"; label: string } {
  if (hhi == null) return { tone: "warn", label: "—" };
  if (hhi >= 0.25) return { tone: "bad", label: "Concentrated" };
  if (hhi >= 0.15) return { tone: "warn", label: "Moderately concentrated" };
  return { tone: "good", label: "Diversified" };
}

const pct = (v: number | null) => (typeof v === "number" ? `${Math.abs(v * 100).toFixed(1)}%` : "—");

export function RiskCard({ data }: { data: PortfolioRiskAnalyticsResponse }) {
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
  return (
    <Card>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
        <Txt weight="700">Concentration</Txt>
        <Pill tone={conc.tone}>{conc.label}</Pill>
      </View>
      <View style={{ flexDirection: "row", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
        <Metric label="1-day VaR (95%)" value={pct(data.portfolio_var_95)} />
        <Metric label="CVaR (95%)" value={pct(data.portfolio_cvar_95)} />
        <Metric
          label="Diversification"
          value={typeof data.diversification_ratio === "number" ? data.diversification_ratio.toFixed(2) : "—"}
        />
      </View>
      {pair ? (
        <Txt variant="caption" tone="muted" style={{ marginTop: 10 }}>
          Most correlated: {pair.pair[0]}–{pair.pair[1]} ({pair.correlation.toFixed(2)})
        </Txt>
      ) : null}
      <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
        Based on {data.symbols_analyzed} holdings · {data.days_used}d history
      </Txt>
    </Card>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ minWidth: 96 }}>
      <Txt variant="caption" tone="muted" numberOfLines={1}>{label}</Txt>
      <Txt variant="label" weight="800">{value}</Txt>
    </View>
  );
}
