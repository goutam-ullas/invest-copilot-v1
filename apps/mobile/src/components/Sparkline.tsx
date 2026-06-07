/**
 * Dependency-free price sparkline. Renders the series as normalized columns
 * (an area-style chart) using plain Views — no react-native-svg / skia, so it
 * hot-reloads through Metro with no native rebuild. Colored by overall trend.
 */
import { View } from "react-native";
import { useTheme } from "../ui";

const MAX_COLUMNS = 60;
const MIN_BAR_FRACTION = 0.04; // keep the trough visible

export function Sparkline({
  data,
  height = 120,
  trendUp,
}: {
  data: number[];
  height?: number;
  /** Override trend color; defaults to last >= first. */
  trendUp?: boolean;
}) {
  const t = useTheme();
  const clean = data.filter((v) => typeof v === "number" && isFinite(v));
  if (clean.length < 2) {
    return <View style={{ height, justifyContent: "center" }} />;
  }

  // Downsample to at most MAX_COLUMNS points (even stride).
  const stride = Math.ceil(clean.length / MAX_COLUMNS);
  const pts: number[] = [];
  for (let i = 0; i < clean.length; i += stride) pts.push(clean[i]);
  if (pts[pts.length - 1] !== clean[clean.length - 1]) pts.push(clean[clean.length - 1]);

  const min = Math.min(...pts);
  const max = Math.max(...pts);
  const span = max - min || 1;

  const up = trendUp ?? clean[clean.length - 1] >= clean[0];
  const color = up ? t.toneGood : t.toneBad;
  const fill = up ? t.toneGoodBg : t.toneBadBg;

  return (
    <View style={{ height, flexDirection: "row", alignItems: "flex-end", gap: 1 }}>
      {pts.map((v, i) => {
        const norm = (v - min) / span; // 0..1
        const h = Math.max(MIN_BAR_FRACTION, norm) * height;
        const isLast = i === pts.length - 1;
        return (
          <View
            key={i}
            style={{
              flex: 1,
              height: h,
              backgroundColor: isLast ? color : fill,
              borderTopWidth: isLast ? 0 : 1.5,
              borderTopColor: color,
              borderRadius: 1,
            }}
          />
        );
      })}
    </View>
  );
}
