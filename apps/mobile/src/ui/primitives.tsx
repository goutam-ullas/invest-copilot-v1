/**
 * Dawo RN primitives kit — token-driven building blocks.
 * Mirrors the web design-system v2 (Card / Txt / Pill / Section / tone tints).
 * Every color/space/radius comes from @dawo/tokens via useTheme().
 *
 * NOTE: these live OUTSIDE ./index (the barrel) so leaf components (BottomSheet,
 * SearchBar, …) can import them from "./primitives" without a require cycle back
 * through the barrel, which re-exports those same leaves.
 */
import React from "react";
import {
  View,
  Text,
  Pressable,
  Platform,
  StyleSheet,
  type ViewStyle,
  type TextStyle,
  type StyleProp,
} from "react-native";
import { SafeAreaView, type Edge } from "react-native-safe-area-context";
import { fontSize, radius, space, type ThemeTokens } from "@dawo/tokens";
import { useTheme } from "../theme/ThemeProvider";
import { useComposerBottomInset } from "./ComposerInset";

type Tone = "good" | "warn" | "bad" | "info" | "accent" | "muted";

/** Platform serif for warm, Claude-style display type (greeting + wordmark).
 *  Georgia ships on iOS; "serif" maps to Noto Serif on Android. No font load,
 *  no flash, no dependency. */
export const SERIF_FONT = Platform.select({ ios: "Georgia", android: "serif", default: "serif" });

function toneText(t: ThemeTokens, tone?: Tone): string {
  switch (tone) {
    case "good": return t.toneGood;
    case "warn": return t.toneWarn;
    case "bad": return t.toneBad;
    case "info": return t.toneInfo;
    case "accent": return t.accentText;
    case "muted": return t.muted;
    default: return t.text;
  }
}

/* ── Txt — type scale + tone ───────────────────────────────────────── */
type TxtVariant = keyof typeof fontSize;
export function Txt({
  children,
  variant = "body",
  tone,
  weight,
  serif,
  style,
  numberOfLines,
}: {
  children: React.ReactNode;
  variant?: TxtVariant;
  tone?: Tone;
  weight?: TextStyle["fontWeight"];
  /** Render in the platform serif (greeting / wordmark display type). */
  serif?: boolean;
  style?: StyleProp<TextStyle>;
  numberOfLines?: number;
}) {
  const t = useTheme();
  return (
    <Text
      numberOfLines={numberOfLines}
      style={[
        { fontSize: fontSize[variant], color: toneText(t, tone), lineHeight: fontSize[variant] * 1.35 },
        weight ? { fontWeight: weight } : null,
        serif ? { fontFamily: SERIF_FONT } : null,
        style,
      ]}
    >
      {children}
    </Text>
  );
}

/* ── Divider — hairline rule for flat, whitespace-separated sections ── */
export function Divider({ style }: { style?: StyleProp<ViewStyle> }) {
  const t = useTheme();
  return (
    <View
      style={[
        { height: StyleSheet.hairlineWidth, backgroundColor: t.borderSoft },
        style,
      ]}
    />
  );
}

/* ── Card — elevated surface ───────────────────────────────────────── */
export function Card({
  children,
  style,
  elevated = true,
  padded = true,
}: {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  elevated?: boolean;
  padded?: boolean;
}) {
  const t = useTheme();
  return (
    <View
      style={[
        {
          backgroundColor: t.card,
          // Soft outline + elevation = cards that float (Claude-style), not boxed.
          borderColor: t.borderSoft,
          borderWidth: StyleSheet.hairlineWidth,
          borderRadius: radius.lg,
          padding: padded ? space.lg : 0,
        },
        elevated ? t.elev1 : null,
        style,
      ]}
    >
      {children}
    </View>
  );
}

/* ── Pill — semantic tint badge ────────────────────────────────────── */
const PILL_BG: Record<Tone, keyof ThemeTokens> = {
  good: "toneGoodBg", warn: "toneWarnBg", bad: "toneBadBg",
  info: "toneInfoBg", accent: "accentBg", muted: "bgInset",
};
const PILL_BORDER: Record<Tone, keyof ThemeTokens> = {
  good: "toneGoodBorder", warn: "toneWarnBorder", bad: "toneBadBorder",
  info: "toneInfoBorder", accent: "accentBorder", muted: "border",
};
export function Pill({ children, tone = "muted" }: { children: React.ReactNode; tone?: Tone }) {
  const t = useTheme();
  return (
    <View
      style={{
        alignSelf: "flex-start",
        backgroundColor: t[PILL_BG[tone]] as string,
        borderColor: t[PILL_BORDER[tone]] as string,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.pill,
        paddingHorizontal: 10,
        paddingVertical: 3,
      }}
    >
      <Text style={{ fontSize: fontSize.caption, fontWeight: "700", color: toneText(t, tone) }}>
        {children}
      </Text>
    </View>
  );
}

/* ── Button ────────────────────────────────────────────────────────── */
export function Button({
  title,
  onPress,
  variant = "primary",
  disabled,
}: {
  title: string;
  onPress?: () => void;
  variant?: "primary" | "secondary";
  disabled?: boolean;
}) {
  const t = useTheme();
  const primary = variant === "primary";
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      style={({ pressed }) => ({
        backgroundColor: primary ? t.accent : t.card2,
        borderColor: primary ? t.accent : t.border,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.md,
        paddingVertical: 12,
        paddingHorizontal: 16,
        opacity: disabled ? 0.5 : pressed ? 0.85 : 1,
        alignItems: "center",
      })}
    >
      <Text style={{ color: primary ? "#fff" : t.text, fontWeight: "700", fontSize: fontSize.label }}>
        {title}
      </Text>
    </Pressable>
  );
}

/* ── Section — labeled group ───────────────────────────────────────── */
export function Section({
  title,
  children,
  style,
}: {
  title?: string;
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
}) {
  return (
    <View style={[{ gap: space.sm, marginBottom: space.xl }, style]}>
      {title ? <Txt variant="caption" tone="muted" weight="700" style={{ textTransform: "uppercase", letterSpacing: 0.6 }}>{title}</Txt> : null}
      {children}
    </View>
  );
}

/* ── Screen — safe-area page wrapper on the themed bg ──────────────── */
export function Screen({
  children,
  edges = ["top"],
  style,
}: {
  children: React.ReactNode;
  edges?: readonly Edge[];
  style?: StyleProp<ViewStyle>;
}) {
  const t = useTheme();
  const composerBottomInset = useComposerBottomInset();
  return (
    <SafeAreaView
      edges={edges}
      style={[
        { flex: 1, backgroundColor: t.bg },
        style,
        composerBottomInset > 0 ? { paddingBottom: composerBottomInset } : null,
      ]}
    >
      {children}
    </SafeAreaView>
  );
}

export { useTheme };
