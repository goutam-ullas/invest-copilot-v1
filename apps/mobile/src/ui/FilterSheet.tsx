import React, { forwardRef, useCallback, useMemo, useState } from "react";
import { View, Pressable, ScrollView, StyleSheet } from "react-native";
import GorhomBottomSheet, { BottomSheetBackdrop, BottomSheetScrollView } from "@gorhom/bottom-sheet";
import { radius, space } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt, Button } from "./primitives";

type FilterGroup = {
  key: string;
  label: string;
  options: { key: string; label: string }[];
  multi?: boolean;
};

type FilterValues = Record<string, string[]>;

type FilterSheetProps = {
  groups: FilterGroup[];
  values: FilterValues;
  onApply: (values: FilterValues) => void;
  onReset: () => void;
  onClose?: () => void;
};

export const FilterSheet = forwardRef<GorhomBottomSheet, FilterSheetProps>(
  function FilterSheet({ groups, values, onApply, onReset, onClose }, ref) {
    const t = useTheme();
    const [draft, setDraft] = useState<FilterValues>(values);
    const snaps = useMemo(() => ["70%", "90%"], []);

    const toggle = (groupKey: string, optionKey: string, multi: boolean) => {
      setDraft((prev) => {
        const current = prev[groupKey] ?? [];
        if (multi) {
          const next = current.includes(optionKey)
            ? current.filter((k) => k !== optionKey)
            : [...current, optionKey];
          return { ...prev, [groupKey]: next };
        }
        return { ...prev, [groupKey]: [optionKey] };
      });
    };

    const renderBackdrop = useCallback(
      (props: any) => (
        <BottomSheetBackdrop {...props} disappearsOnIndex={-1} appearsOnIndex={0} opacity={0.5} />
      ),
      [],
    );

    const activeCount = Object.values(draft).reduce((n, v) => n + v.length, 0);

    return (
      <GorhomBottomSheet
        ref={ref}
        index={-1}
        snapPoints={snaps}
        enablePanDownToClose
        onClose={onClose}
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={{ backgroundColor: t.muted }}
        backgroundStyle={{
          backgroundColor: t.card,
          borderTopLeftRadius: radius.lg,
          borderTopRightRadius: radius.lg,
        }}
      >
        <View style={[styles.header, { borderBottomColor: t.border }]}>
          <Txt variant="subtitle" weight="700">Filters</Txt>
          {activeCount > 0 ? (
            <Pressable onPress={() => { setDraft({}); onReset(); }}>
              <Txt variant="label" tone="accent" weight="600">Reset</Txt>
            </Pressable>
          ) : null}
        </View>
        <BottomSheetScrollView contentContainerStyle={styles.body}>
          {groups.map((group) => (
            <View key={group.key} style={styles.group}>
              <Txt variant="caption" tone="muted" weight="700" style={{ textTransform: "uppercase", letterSpacing: 0.6 }}>
                {group.label}
              </Txt>
              <View style={styles.options}>
                {group.options.map((opt) => {
                  const selected = (draft[group.key] ?? []).includes(opt.key);
                  return (
                    <Pressable
                      key={opt.key}
                      onPress={() => toggle(group.key, opt.key, group.multi ?? false)}
                      style={[
                        styles.chip,
                        {
                          backgroundColor: selected ? t.accentBg : t.bgInset,
                          borderColor: selected ? t.accentBorder : t.border,
                        },
                      ]}
                    >
                      <Txt variant="label" weight={selected ? "700" : "500"} tone={selected ? "accent" : "muted"}>
                        {opt.label}
                      </Txt>
                    </Pressable>
                  );
                })}
              </View>
            </View>
          ))}
        </BottomSheetScrollView>
        <View style={[styles.footer, { borderTopColor: t.border }]}>
          <Button title={`Apply${activeCount > 0 ? ` (${activeCount})` : ""}`} onPress={() => onApply(draft)} />
        </View>
      </GorhomBottomSheet>
    );
  },
);

const styles = StyleSheet.create({
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingHorizontal: space.lg,
    paddingBottom: space.md,
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  body: {
    paddingHorizontal: space.lg,
    paddingTop: space.lg,
    paddingBottom: space.xxl,
    gap: space.xl,
  },
  group: { gap: space.sm },
  options: { flexDirection: "row", flexWrap: "wrap", gap: space.sm },
  chip: {
    paddingHorizontal: space.md,
    paddingVertical: 7,
    borderRadius: radius.pill,
    borderWidth: StyleSheet.hairlineWidth,
  },
  footer: {
    paddingHorizontal: space.lg,
    paddingVertical: space.md,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
});
