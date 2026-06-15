import React, { useRef } from "react";
import { View, TextInput, Pressable, StyleSheet } from "react-native";
import { fontSize, radius, space } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { Txt } from "./primitives";

type SearchBarProps = {
  value: string;
  onChangeText: (text: string) => void;
  placeholder?: string;
  onSubmit?: () => void;
  autoFocus?: boolean;
  rightAction?: React.ReactNode;
};

export function SearchBar({
  value,
  onChangeText,
  placeholder = "Search...",
  onSubmit,
  autoFocus,
  rightAction,
}: SearchBarProps) {
  const t = useTheme();
  const inputRef = useRef<TextInput>(null);

  return (
    <View style={[styles.container, { backgroundColor: t.inputBg, borderColor: t.border }]}>
      <Txt variant="body" tone="muted" style={styles.icon}>
        {"🔍"}
      </Txt>
      <TextInput
        ref={inputRef}
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor={t.muted}
        onSubmitEditing={onSubmit}
        autoFocus={autoFocus}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        style={[styles.input, { color: t.text, fontSize: fontSize.body }]}
      />
      {value.length > 0 ? (
        <Pressable onPress={() => { onChangeText(""); inputRef.current?.focus(); }} hitSlop={8} style={styles.clear}>
          <Txt variant="body" tone="muted">{"✕"}</Txt>
        </Pressable>
      ) : null}
      {rightAction}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: StyleSheet.hairlineWidth,
    borderRadius: radius.md,
    paddingHorizontal: space.md,
    height: 44,
    gap: space.sm,
  },
  icon: { width: 20 },
  input: { flex: 1, height: "100%", padding: 0 },
  clear: { padding: 4 },
});
