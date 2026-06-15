import React from "react";
import { View, StyleSheet } from "react-native";
import { space } from "@dawo/tokens";
import { Txt, Button } from "./primitives";

type EmptyStateProps = {
  icon?: string;
  title: string;
  subtitle?: string;
  actionLabel?: string;
  onAction?: () => void;
};

export function EmptyState({ icon, title, subtitle, actionLabel, onAction }: EmptyStateProps) {
  return (
    <View style={styles.container}>
      {icon ? <Txt variant="display" style={styles.icon}>{icon}</Txt> : null}
      <Txt variant="subtitle" weight="700" style={styles.center}>{title}</Txt>
      {subtitle ? (
        <Txt variant="body" tone="muted" style={styles.center}>{subtitle}</Txt>
      ) : null}
      {actionLabel && onAction ? (
        <Button title={actionLabel} onPress={onAction} />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: space.xxl * 2,
    paddingHorizontal: space.xl,
    gap: space.md,
  },
  icon: { fontSize: 48 },
  center: { textAlign: "center" },
});
