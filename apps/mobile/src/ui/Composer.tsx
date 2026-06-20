/**
 * Composer — the prominent, rounded chat input shared by the conversation home
 * and the /chat screen. Claude-style: one elevated rounded surface, a generous
 * multiline field, and a filled-accent circular send button. Token-driven; no
 * hardcoded colors so light + dark stay symmetric.
 */
import React, { useState } from "react";
import {
  View,
  TextInput,
  Pressable,
  ScrollView,
  StyleSheet,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { fontSize, radius, space } from "@dawo/tokens";
import { Txt, useTheme } from "./primitives";

export function Composer({
  value,
  onChangeText,
  onSubmit,
  placeholder = "Ask Dawo anything…",
  sending = false,
  autoFocus = false,
  minHeight = 56,
  chips,
  onChipPress,
  style,
}: {
  value: string;
  onChangeText: (s: string) => void;
  onSubmit: (text: string) => void;
  placeholder?: string;
  sending?: boolean;
  autoFocus?: boolean;
  minHeight?: number;
  /** Optional quick-action chips rendered under the input (home/empty state). */
  chips?: string[];
  onChipPress?: (chip: string) => void;
  style?: StyleProp<ViewStyle>;
}) {
  const t = useTheme();
  const [focused, setFocused] = useState(false);
  const canSend = value.trim().length > 0 && !sending;

  return (
    <View style={style}>
      <View
        style={[
          {
            flexDirection: "row",
            alignItems: "flex-end",
            gap: space.sm,
            backgroundColor: t.inputBg,
            borderColor: focused ? t.accentBorder : t.border,
            borderWidth: StyleSheet.hairlineWidth,
            borderRadius: radius.lg + 6,
            paddingLeft: 18,
            paddingRight: 8,
            paddingTop: 8,
            paddingBottom: 8,
            minHeight,
          },
          t.elev1,
          focused ? { borderColor: t.accentText } : null,
        ]}
      >
        <TextInput
          value={value}
          onChangeText={onChangeText}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          placeholder={placeholder}
          placeholderTextColor={t.muted}
          multiline
          autoFocus={autoFocus}
          style={{
            flex: 1,
            maxHeight: 140,
            fontSize: fontSize.body,
            color: t.text,
            paddingTop: 9,
            paddingBottom: 9,
            lineHeight: fontSize.body * 1.35,
          }}
        />
        <Pressable
          onPress={() => canSend && onSubmit(value)}
          disabled={!canSend}
          accessibilityRole="button"
          accessibilityLabel="Send"
          hitSlop={6}
          style={{
            width: 38,
            height: 38,
            borderRadius: 19,
            alignItems: "center",
            justifyContent: "center",
            backgroundColor: canSend ? t.accent : t.card2,
          }}
        >
          <Ionicons
            name="arrow-up"
            size={20}
            color={canSend ? "#fff" : t.muted}
          />
        </Pressable>
      </View>

      {chips && chips.length > 0 ? (
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ gap: space.sm, paddingTop: space.md, paddingRight: space.md }}
        >
          {chips.map((c) => (
            <Pressable
              key={c}
              onPress={() => (onChipPress ? onChipPress(c) : onSubmit(c))}
              style={({ pressed }) => ({
                backgroundColor: t.card,
                borderColor: t.border,
                borderWidth: StyleSheet.hairlineWidth,
                borderRadius: radius.pill,
                paddingHorizontal: 14,
                paddingVertical: 9,
                opacity: pressed ? 0.6 : 1,
              })}
            >
              <Txt variant="small" weight="600">{c}</Txt>
            </Pressable>
          ))}
        </ScrollView>
      ) : null}
    </View>
  );
}
