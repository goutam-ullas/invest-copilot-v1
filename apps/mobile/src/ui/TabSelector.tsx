import React, { useRef } from "react";
import { ScrollView, Pressable, StyleSheet } from "react-native";
import { fontSize, radius, space } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt } from "./primitives";

type Tab<T extends string = string> = { key: T; label: string };

type TabSelectorProps<T extends string = string> = {
  tabs: Tab<T>[];
  selected: T;
  onSelect: (key: T) => void;
};

export function TabSelector<T extends string = string>({
  tabs,
  selected,
  onSelect,
}: TabSelectorProps<T>) {
  const t = useTheme();
  const scrollRef = useRef<ScrollView>(null);

  return (
    <ScrollView
      ref={scrollRef}
      horizontal
      showsHorizontalScrollIndicator={false}
      contentContainerStyle={styles.container}
    >
      {tabs.map((tab) => {
        const active = tab.key === selected;
        return (
          <Pressable
            key={tab.key}
            onPress={() => onSelect(tab.key)}
            style={[
              styles.tab,
              {
                backgroundColor: active ? t.accent : t.bgInset,
                borderColor: active ? t.accent : t.border,
              },
            ]}
          >
            <Txt
              variant="label"
              weight="700"
              style={{ color: active ? "#fff" : t.muted }}
            >
              {tab.label}
            </Txt>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: "row",
    gap: space.sm,
    paddingVertical: space.xs,
  },
  tab: {
    paddingHorizontal: space.lg,
    paddingVertical: 8,
    borderRadius: radius.pill,
    borderWidth: StyleSheet.hairlineWidth,
  },
});
