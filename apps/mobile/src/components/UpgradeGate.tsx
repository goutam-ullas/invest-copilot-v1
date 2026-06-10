import { View, Pressable, Linking, StyleSheet } from "react-native";
import { radius, space } from "@dawo/tokens";
import { Card, Txt, useTheme } from "../ui";

export function UpgradeGate({
  feature,
  children,
}: {
  feature: string;
  children?: React.ReactNode;
}) {
  const t = useTheme();
  return (
    <View style={{ position: "relative" }}>
      {children ? (
        <View style={{ opacity: 0.3, pointerEvents: "none" }}>{children}</View>
      ) : null}
      <View style={[
        StyleSheet.absoluteFill,
        {
          justifyContent: "center", alignItems: "center",
          backgroundColor: t.scrim,
          borderRadius: radius.lg,
        },
      ]}>
        <View style={{
          backgroundColor: t.card, borderRadius: radius.lg,
          padding: space.lg, alignItems: "center", maxWidth: 260,
          borderColor: t.accentBorder, borderWidth: 1,
        }}>
          <Txt variant="label" weight="800" style={{ marginBottom: 4 }}>Pro feature</Txt>
          <Txt variant="caption" tone="muted" style={{ textAlign: "center", marginBottom: 12 }}>
            {feature} is available on the Pro plan.
          </Txt>
          <Pressable
            onPress={() => Linking.openURL("https://dawo.ai/#upgrade")}
            style={{
              backgroundColor: t.accent, borderRadius: radius.md,
              paddingHorizontal: 20, paddingVertical: 10,
            }}
          >
            <Txt weight="700" style={{ color: "#fff" }}>Upgrade</Txt>
          </Pressable>
        </View>
      </View>
    </View>
  );
}

export function TrialBanner({ daysLeft }: { daysLeft: number }) {
  const t = useTheme();
  if (daysLeft <= 0) return null;
  return (
    <Pressable
      onPress={() => Linking.openURL("https://dawo.ai/#upgrade")}
      style={{
        backgroundColor: t.toneWarnBg,
        borderColor: t.toneWarnBorder,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.md,
        paddingHorizontal: 14, paddingVertical: 8,
        flexDirection: "row", justifyContent: "space-between", alignItems: "center",
      }}
    >
      <Txt variant="small" weight="700" tone="warn">
        {daysLeft} day{daysLeft !== 1 ? "s" : ""} left on Pro trial
      </Txt>
      <Txt variant="caption" tone="accent" weight="700">Upgrade</Txt>
    </Pressable>
  );
}
