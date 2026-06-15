import React from "react";
import { View, useWindowDimensions, StyleSheet, type ViewStyle, type StyleProp } from "react-native";
import { space } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Card, Txt } from "./primitives";

type ChartFrameProps = {
  children: React.ReactNode;
  title?: string;
  subtitle?: string;
  height?: number;
  style?: StyleProp<ViewStyle>;
};

export function ChartFrame({ children, title, subtitle, height = 200, style }: ChartFrameProps) {
  const t = useTheme();
  const { width: screenWidth } = useWindowDimensions();
  const chartWidth = screenWidth - space.lg * 4;

  return (
    <Card style={[{ overflow: "hidden" }, style]}>
      {title || subtitle ? (
        <View style={styles.header}>
          {title ? <Txt variant="label" weight="700">{title}</Txt> : null}
          {subtitle ? <Txt variant="caption" tone="muted">{subtitle}</Txt> : null}
        </View>
      ) : null}
      <View style={[styles.chartArea, { height, width: chartWidth }]}>
        {children}
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  header: { gap: 2, marginBottom: space.sm },
  chartArea: { alignSelf: "center" },
});
