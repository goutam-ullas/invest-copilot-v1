import React from "react";
import { View, Pressable, StyleSheet } from "react-native";
import { fontSize, radius, space } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt } from "./primitives";

type Segment<T extends string = string> = { key: T; label: string };

type SegmentedControlProps<T extends string = string> = {
  segments: Segment<T>[];
  selected: T;
  onSelect: (key: T) => void;
};

export function SegmentedControl<T extends string = string>({
  segments,
  selected,
  onSelect,
}: SegmentedControlProps<T>) {
  const t = useTheme();
  return (
    <View style={[styles.container, { backgroundColor: t.bgInset, borderColor: t.border }]}>
      {segments.map((seg) => {
        const active = seg.key === selected;
        return (
          <Pressable
            key={seg.key}
            onPress={() => onSelect(seg.key)}
            style={[
              styles.segment,
              active && { backgroundColor: t.card, borderColor: t.border, ...t.elev1 },
            ]}
          >
            <Txt
              variant="label"
              weight={active ? "700" : "500"}
              tone={active ? undefined : "muted"}
            >
              {seg.label}
            </Txt>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: "row",
    borderRadius: radius.md,
    borderWidth: StyleSheet.hairlineWidth,
    padding: 3,
    gap: 2,
  },
  segment: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: 8,
    borderRadius: radius.sm,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "transparent",
  },
});
