/**
 * One saved (watchlist) symbol through the model-gap read, with a remove
 * affordance. Tap opens the symbol deep-dive. Mirrors the web Opportunities
 * "Saved" segment. Phase: mobile parity v2.
 */
import { useState } from "react";
import { View, Pressable, StyleSheet } from "react-native";
import { useRouter } from "expo-router";
import { watchlistRemove, type WatchlistItem } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Txt, Pill, useTheme } from "../ui";
import { viewTone, money, pctValue, pnlTone } from "../lib/verdict";

export function WatchlistRow({ item, onRemoved }: { item: WatchlistItem; onRemoved: () => void }) {
  const t = useTheme();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const view = viewTone(item.analyst_view);

  async function remove() {
    setBusy(true);
    try {
      await watchlistRemove(item.symbol, item.region);
      onRemoved();
    } catch {
      /* keep the row; user can retry */
    } finally {
      setBusy(false);
    }
  }

  return (
    <Pressable
      onPress={() => router.push(`/symbol/${item.symbol}`)}
      style={({ pressed }) => ({
        backgroundColor: t.card,
        borderColor: t.border,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.lg,
        padding: space.md,
        marginBottom: space.sm,
        opacity: pressed ? 0.85 : 1,
        gap: 6,
      })}
    >
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flexShrink: 1 }}>
          <Txt variant="label" weight="800">{item.symbol}</Txt>
          {item.analyst_view ? <Pill tone={view.tone}>{view.label}</Pill> : null}
        </View>
        <Pressable onPress={remove} disabled={busy} hitSlop={8}>
          <Txt variant="caption" tone="muted" weight="700">{busy ? "…" : "Remove"}</Txt>
        </Pressable>
      </View>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        {typeof item.price === "number" ? <Txt variant="caption" tone="muted">{money(item.price)}</Txt> : null}
        {typeof item.day_change_pct === "number" ? (
          <Txt variant="caption" tone={pnlTone(item.day_change_pct)}>{pctValue(item.day_change_pct)}</Txt>
        ) : null}
        {typeof item.conviction === "number" ? <Txt variant="caption" tone="muted">· confidence {item.conviction}</Txt> : null}
      </View>
      {item.notes ? <Txt variant="caption" tone="muted" numberOfLines={2}>{item.notes}</Txt> : null}
    </Pressable>
  );
}
