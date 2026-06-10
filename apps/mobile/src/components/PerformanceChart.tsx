import { useState, useMemo } from "react";
import { View, Pressable, StyleSheet, ActivityIndicator } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { CartesianChart, Line, useChartPressState, type ChartPressState } from "victory-native";
import { Circle } from "@shopify/react-native-skia";
import { portfolioPerformance } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Card, Txt, useTheme, TabSelector } from "../ui";
import { pctValue } from "../lib/verdict";

const WINDOWS = [
  { key: "month", label: "1M" },
  { key: "3m", label: "3M" },
  { key: "ytd", label: "YTD" },
  { key: "year", label: "1Y" },
  { key: "3y", label: "3Y" },
  { key: "5y", label: "5Y" },
  { key: "all", label: "All" },
];

type ChartPoint = { idx: number; nav: number; bench: number };

type PressInit = { x: number; y: { nav: number; bench: number } };

function ActiveDot({ state, theme }: { state: ChartPressState<PressInit>; theme: ReturnType<typeof useTheme> }) {
  return (
    <Circle cx={state.x.position} cy={state.y.nav.position} r={4} color={theme.accent} />
  );
}

export function PerformanceChart({ accountId }: { accountId?: string | null }) {
  const t = useTheme();
  const [window, setWindow] = useState("year");
  const [showBench, setShowBench] = useState(true);

  const q = useQuery({
    queryKey: ["portfolio", "performance", window, accountId ?? "all"],
    queryFn: () => portfolioPerformance(window, accountId, null, ["SPY"]),
  });

  const { state: pressState, isActive } = useChartPressState({
    x: 0,
    y: { nav: 0, bench: 0 },
  });

  const { chartData, dates, hasBench } = useMemo(() => {
    if (!q.data) return { chartData: [] as ChartPoint[], dates: [] as string[], hasBench: false };
    const navs = q.data.portfolio_nav ?? [];
    const benchReturns = q.data.benchmarks?.SPY ?? [];
    const ds = q.data.dates ?? [];
    const base = navs[0] ?? 1;
    const hb = benchReturns.length > 0;
    const points: ChartPoint[] = navs.map((v, i) => ({
      idx: i,
      nav: ((v / base) - 1) * 100,
      bench: benchReturns[i] != null ? benchReturns[i] * 100 : 0,
    }));
    return { chartData: points, dates: ds, hasBench: hb };
  }, [q.data]);

  const metrics = q.data?.metrics;
  const totalReturn = metrics?.total_return;
  const up = typeof totalReturn === "number" ? totalReturn >= 0 : undefined;

  const activeIdx = isActive ? Math.round(pressState.matchedIndex.value) : -1;
  const activeDate = activeIdx >= 0 && activeIdx < dates.length ? dates[activeIdx] : null;
  const activeNav = activeIdx >= 0 && activeIdx < chartData.length ? chartData[activeIdx]?.nav : null;

  return (
    <Card>
      {/* Header: return summary */}
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 8 }}>
        <View>
          <Txt variant="caption" tone="muted">
            {isActive && activeDate ? formatShortDate(activeDate) : "Portfolio return"}
          </Txt>
          <Txt variant="title" weight="800" tone={up === undefined ? undefined : up ? "good" : "bad"}>
            {isActive && typeof activeNav === "number"
              ? pctValue(activeNav, 1)
              : pctValue(typeof totalReturn === "number" ? totalReturn * 100 : null, 1)}
          </Txt>
        </View>
        <View style={{ alignItems: "flex-end" }}>
          <Txt variant="caption" tone="muted">Window</Txt>
          <Txt variant="label" weight="700" tone="accent">
            {WINDOWS.find(w => w.key === window)?.label ?? window}
          </Txt>
        </View>
      </View>

      {/* Chart */}
      {q.isLoading ? (
        <View style={{ height: 180, alignItems: "center", justifyContent: "center" }}>
          <ActivityIndicator color={t.accent} />
        </View>
      ) : chartData.length < 2 ? (
        <View style={{ height: 100, alignItems: "center", justifyContent: "center" }}>
          <Txt variant="caption" tone="muted">Not enough performance data</Txt>
        </View>
      ) : (
        <View style={{ height: 180 }}>
          <CartesianChart
            data={chartData}
            xKey="idx"
            yKeys={showBench && hasBench ? ["nav", "bench"] : ["nav"]}
            chartPressState={pressState}
            padding={{ left: 0, right: 0, top: 10, bottom: 0 }}
          >
            {({ points }) => (
              <>
                <Line
                  points={points.nav}
                  color={t.accent}
                  strokeWidth={2}
                  curveType="natural"
                  connectMissingData
                />
                {showBench && points.bench ? (
                  <Line
                    points={points.bench}
                    color={t.muted}
                    strokeWidth={1.5}
                    curveType="natural"
                    connectMissingData
                    strokeCap="round"
                  />
                ) : null}
                <ActiveDot state={pressState} theme={t} />
              </>
            )}
          </CartesianChart>
        </View>
      )}

      {/* Benchmark toggle */}
      {hasBench ? (
        <Pressable
          onPress={() => setShowBench(b => !b)}
          style={{ flexDirection: "row", alignItems: "center", gap: 6, marginTop: 8, marginBottom: 4 }}
        >
          <View style={{
            width: 10, height: 10, borderRadius: 5,
            backgroundColor: showBench ? t.muted : "transparent",
            borderWidth: 1, borderColor: t.muted,
          }} />
          <Txt variant="caption" tone="muted">SPY benchmark</Txt>
        </Pressable>
      ) : null}

      {/* Window selector */}
      <TabSelector
        tabs={WINDOWS.map(w => ({ key: w.key, label: w.label }))}
        selected={window}
        onSelect={setWindow}
      />

      {/* Metrics strip */}
      {metrics ? (
        <View style={{ flexDirection: "row", gap: space.sm, marginTop: space.sm, flexWrap: "wrap" }}>
          <MetricChip label="Sharpe" value={fmtNum(metrics.sharpe_ratio, 2)} />
          <MetricChip label="Vol" value={fmtPctAbs(metrics.volatility)} />
          <MetricChip label="Max DD" value={fmtPctAbs(metrics.max_drawdown)} />
          <MetricChip label="Beta" value={fmtNum(metrics.beta, 2)} />
        </View>
      ) : null}
    </Card>
  );
}

function MetricChip({ label, value }: { label: string; value: string }) {
  const t = useTheme();
  return (
    <View style={{
      backgroundColor: t.surface,
      borderRadius: radius.md,
      paddingHorizontal: 10,
      paddingVertical: 4,
      borderWidth: StyleSheet.hairlineWidth,
      borderColor: t.border,
    }}>
      <Txt variant="caption" tone="muted">{label}</Txt>
      <Txt variant="caption" weight="700">{value}</Txt>
    </View>
  );
}

function fmtNum(v: number | null | undefined, d: number): string {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  return v.toFixed(d);
}

function fmtPctAbs(v: number | null | undefined): string {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  return `${(Math.abs(v) * 100).toFixed(1)}%`;
}

function formatShortDate(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}
