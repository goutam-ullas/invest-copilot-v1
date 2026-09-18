/**
 * One holding rendered through the portfolio-read lens.
 * Tapping opens the Holding Detail + Actions modal. Mirrors the web's PortfolioSummaryCard row:
 * symbol + model-gap pill, sector · weight · confidence, market value + P&L + price gap.
 */
import { View, Pressable, StyleSheet } from "react-native";
import { useRouter } from "expo-router";
import type { EnrichedHolding } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Txt, Pill, useTheme } from "../ui";
import { viewTone, money, pctValue, pctRatio, pnlTone } from "../lib/verdict";

export function HoldingRow({ h }: { h: EnrichedHolding }) {
  const t = useTheme();
  const router = useRouter();
  const view = viewTone(h.analyst_view_raw ?? h.analyst_action);
  const covered = h.covered !== false && h.analyst_view_raw != null;

  return (
    <Pressable
      onPress={() => router.push(`/holding/${h.symbol}`)}
      style={({ pressed }) => ({
        backgroundColor: t.card,
        borderColor: t.border,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.lg,
        padding: space.md,
        marginBottom: space.sm,
        opacity: pressed ? 0.85 : 1,
        gap: 6,
      })}
    >
      {/* Row 1 — symbol + model-gap read */}
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flexShrink: 1 }}>
          <Txt variant="label" weight="800">{h.symbol}</Txt>
          {h.forensic_flag ? <Pill tone="bad">⚑ flag</Pill> : null}
        </View>
        {covered ? (
          <Pill tone={view.tone}>{view.label}</Pill>
        ) : (
          <Txt variant="caption" tone="muted">Uncovered</Txt>
        )}
      </View>

      {/* Row 2 — sector · weight · confidence */}
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        {h.sector ? <Txt variant="caption" tone="muted" numberOfLines={1}>{h.sector}</Txt> : null}
        {typeof h.current_weight === "number" ? (
          <Txt variant="caption" tone="muted">· {h.current_weight.toFixed(1)}% wt</Txt>
        ) : null}
        {typeof h.conviction === "number" ? (
          <Txt variant="caption" tone="muted">· confidence {h.conviction}</Txt>
        ) : null}
      </View>

      {/* Row 3 — value + P&L + upside */}
      <View style={{ flexDirection: "row", alignItems: "flex-end", justifyContent: "space-between" }}>
        <View>
          <Txt variant="caption" tone="muted">Value</Txt>
          <Txt weight="700">{money(h.mkt_value)}</Txt>
        </View>
        <View style={{ alignItems: "center" }}>
          <Txt variant="caption" tone="muted">P&amp;L</Txt>
          <Txt weight="700" tone={pnlTone(h.unrealized_pnl_pct)}>
            {pctValue(h.unrealized_pnl_pct)}
          </Txt>
        </View>
        <View style={{ alignItems: "flex-end" }}>
          <Txt variant="caption" tone="muted">Price gap</Txt>
          <Txt weight="700" tone={pnlTone(h.upside_pct)}>
            {pctRatio(h.upside_pct)}
          </Txt>
        </View>
      </View>
    </Pressable>
  );
}
