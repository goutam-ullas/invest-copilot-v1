import { useState, useMemo } from "react";
import { View, Pressable, useWindowDimensions, StyleSheet } from "react-native";
import { useQuery } from "@tanstack/react-query";
import Svg, { Path, Circle, Line as SvgLine, Text as SvgText, G } from "react-native-svg";
import { portfolioXray, portfolioFactorExposure } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Card, Txt, SegmentedControl, useTheme } from "../ui";
import { SkeletonCard } from "../ui/Skeleton";

const CHART_TABS = ["Sectors", "Cap", "Asset", "Factor"] as const;
type ChartTab = (typeof CHART_TABS)[number];

const PALETTE = [
  "#1A8FD4", "#34C759", "#FF9500", "#AF52DE",
  "#FF3B30", "#5AC8FA", "#FF2D55", "#FFD60A",
  "#30D158", "#64D2FF", "#BF5AF2",
];

type Slice = { label: string; value: number; color: string };

export function AllocationCharts({ accountId }: { accountId?: string | null }) {
  const t = useTheme();
  const [tab, setTab] = useState<ChartTab>("Sectors");

  const xrayQ = useQuery({
    queryKey: ["portfolio", "xray", accountId ?? "all"],
    queryFn: () => portfolioXray(accountId ?? undefined),
  });

  const factorQ = useQuery({
    queryKey: ["portfolio", "factor-exposure", accountId ?? "all"],
    queryFn: () => portfolioFactorExposure(accountId),
    enabled: tab === "Factor",
  });

  const xray = xrayQ.data?.xray;

  if (xrayQ.isLoading) return <Card><SkeletonCard lines={4} /></Card>;
  if (!xray) return null;

  return (
    <Card>
      <SegmentedControl
        segments={CHART_TABS.map(k => ({ key: k, label: k }))}
        selected={tab}
        onSelect={setTab as (k: string) => void}
      />

      <View style={{ marginTop: space.md }}>
        {tab === "Sectors" ? (
          <DonutChart
            slices={(xray.sector_weights ?? []).map((s, i) => ({
              label: s.sector, value: s.weight, color: PALETTE[i % PALETTE.length],
            }))}
            emptyLabel="No sector data"
          />
        ) : tab === "Cap" ? (
          <DonutChart
            slices={capSlices(xray.market_cap_distribution)}
            emptyLabel="No cap data"
          />
        ) : tab === "Asset" ? (
          <DonutChart
            slices={(xray.asset_class_weights ?? []).map((a, i) => ({
              label: a.asset_class, value: a.weight_pct, color: PALETTE[i % PALETTE.length],
            }))}
            emptyLabel="No asset class data"
          />
        ) : (
          <FactorRadar
            tilts={factorQ.data?.tilts_json ?? null}
            loading={factorQ.isLoading}
          />
        )}
      </View>
    </Card>
  );
}

function capSlices(d: { mega: number; large: number; mid: number; small: number } | undefined): Slice[] {
  if (!d) return [];
  return [
    { label: "Mega", value: d.mega, color: PALETTE[0] },
    { label: "Large", value: d.large, color: PALETTE[1] },
    { label: "Mid", value: d.mid, color: PALETTE[2] },
    { label: "Small", value: d.small, color: PALETTE[3] },
  ].filter(s => s.value > 0);
}

function DonutChart({ slices, emptyLabel }: { slices: Slice[]; emptyLabel: string }) {
  const t = useTheme();
  const { width } = useWindowDimensions();
  const [selected, setSelected] = useState<number | null>(null);

  const chartSize = Math.min(width - 80, 200);
  const cx = chartSize / 2;
  const cy = chartSize / 2;
  const outerR = chartSize / 2 - 4;
  const innerR = outerR * 0.55;

  const total = slices.reduce((s, v) => s + v.value, 0);
  if (total === 0 || slices.length === 0) {
    return (
      <View style={{ alignItems: "center", paddingVertical: 20 }}>
        <Txt variant="caption" tone="muted">{emptyLabel}</Txt>
      </View>
    );
  }

  const paths = useMemo(() => {
    let startAngle = -Math.PI / 2;
    return slices.map((s, i) => {
      const frac = s.value / total;
      const angle = frac * Math.PI * 2;
      const endAngle = startAngle + angle;
      const largeArc = angle > Math.PI ? 1 : 0;

      const x1 = cx + outerR * Math.cos(startAngle);
      const y1 = cy + outerR * Math.sin(startAngle);
      const x2 = cx + outerR * Math.cos(endAngle);
      const y2 = cy + outerR * Math.sin(endAngle);
      const ix1 = cx + innerR * Math.cos(endAngle);
      const iy1 = cy + innerR * Math.sin(endAngle);
      const ix2 = cx + innerR * Math.cos(startAngle);
      const iy2 = cy + innerR * Math.sin(startAngle);

      const d = [
        `M ${x1} ${y1}`,
        `A ${outerR} ${outerR} 0 ${largeArc} 1 ${x2} ${y2}`,
        `L ${ix1} ${iy1}`,
        `A ${innerR} ${innerR} 0 ${largeArc} 0 ${ix2} ${iy2}`,
        "Z",
      ].join(" ");

      startAngle = endAngle;
      return { d, color: s.color, index: i };
    });
  }, [slices, total, cx, cy, outerR, innerR]);

  const activeSlice = selected != null ? slices[selected] : null;

  return (
    <View style={{ alignItems: "center" }}>
      <View style={{ position: "relative" }}>
        <Svg width={chartSize} height={chartSize}>
          {paths.map(p => (
            <Path
              key={p.index}
              d={p.d}
              fill={p.color}
              opacity={selected != null && selected !== p.index ? 0.4 : 1}
              onPress={() => setSelected(selected === p.index ? null : p.index)}
            />
          ))}
        </Svg>
        <View style={{
          position: "absolute", top: 0, left: 0, right: 0, bottom: 0,
          justifyContent: "center", alignItems: "center",
          pointerEvents: "none",
        }}>
          {activeSlice ? (
            <>
              <Txt variant="caption" weight="700" numberOfLines={1}>{activeSlice.label}</Txt>
              <Txt variant="label" weight="800">{(activeSlice.value).toFixed(1)}%</Txt>
            </>
          ) : (
            <Txt variant="caption" tone="muted">Tap a slice</Txt>
          )}
        </View>
      </View>

      {/* Legend */}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: space.sm, justifyContent: "center" }}>
        {slices.slice(0, 8).map((s, i) => (
          <Pressable
            key={i}
            onPress={() => setSelected(selected === i ? null : i)}
            style={{ flexDirection: "row", alignItems: "center", gap: 4 }}
          >
            <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: s.color }} />
            <Txt variant="caption" tone="muted" numberOfLines={1}>{s.label}</Txt>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

function FactorRadar({
  tilts,
  loading,
}: {
  tilts: Record<string, number | null> | null;
  loading: boolean;
}) {
  const t = useTheme();
  const { width } = useWindowDimensions();

  if (loading) return <SkeletonCard lines={4} />;

  const factors = [
    { key: "value", label: "Value" },
    { key: "growth", label: "Growth" },
    { key: "momentum", label: "Mom" },
    { key: "quality", label: "Quality" },
    { key: "size", label: "Size" },
    { key: "volatility", label: "Vol" },
  ];

  const values = factors.map(f => {
    const raw = tilts?.[f.key] ?? 0;
    return Math.max(0, Math.min(1, (raw + 1) / 2));
  });

  const chartSize = Math.min(width - 80, 200);
  const cx = chartSize / 2;
  const cy = chartSize / 2;
  const maxR = chartSize / 2 - 24;
  const n = factors.length;

  const points = values.map((v, i) => {
    const angle = (i / n) * Math.PI * 2 - Math.PI / 2;
    return {
      x: cx + maxR * v * Math.cos(angle),
      y: cy + maxR * v * Math.sin(angle),
    };
  });

  const polygon = points.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ") + " Z";

  return (
    <View style={{ alignItems: "center" }}>
      <Svg width={chartSize} height={chartSize}>
        {/* Grid rings */}
        {[0.25, 0.5, 0.75, 1].map(r => (
          <Circle key={r} cx={cx} cy={cy} r={maxR * r} fill="none" stroke={t.border} strokeWidth={0.5} />
        ))}
        {/* Grid lines */}
        {factors.map((_, i) => {
          const angle = (i / n) * Math.PI * 2 - Math.PI / 2;
          return (
            <SvgLine
              key={i}
              x1={cx} y1={cy}
              x2={cx + maxR * Math.cos(angle)}
              y2={cy + maxR * Math.sin(angle)}
              stroke={t.border} strokeWidth={0.5}
            />
          );
        })}
        {/* Data polygon */}
        <Path d={polygon} fill={t.accent + "33"} stroke={t.accent} strokeWidth={2} />
        {/* Data dots */}
        {points.map((p, i) => (
          <Circle key={i} cx={p.x} cy={p.y} r={3} fill={t.accent} />
        ))}
        {/* Labels */}
        {factors.map((f, i) => {
          const angle = (i / n) * Math.PI * 2 - Math.PI / 2;
          const lx = cx + (maxR + 16) * Math.cos(angle);
          const ly = cy + (maxR + 16) * Math.sin(angle);
          return (
            <SvgText
              key={i}
              x={lx} y={ly + 4}
              fill={t.muted}
              fontSize={10}
              textAnchor="middle"
            >
              {f.label}
            </SvgText>
          );
        })}
      </Svg>
    </View>
  );
}
