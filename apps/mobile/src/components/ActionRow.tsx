/**
 * ActionRow — per-holding recommended action (trim/add/swap/hold) + the weight
 * transition behind it. Presentational; reads EnrichedHolding fields the
 * Portfolio enrichment already provides (zero new backend). Reusable in a
 * future Portfolio ActionsPanel. Phase: mobile parity v1.
 */
import { View } from "react-native";
import type { EnrichedHolding } from "@dawo/core";
import { Card, Txt, Pill } from "../ui";

type PillTone = "good" | "warn" | "bad" | "info" | "muted";

const ACTION: Record<string, { tone: PillTone; label: string }> = {
  trim: { tone: "warn", label: "Consider trimming" },
  reduce: { tone: "warn", label: "Consider trimming" },
  add: { tone: "good", label: "Room to add" },
  buy: { tone: "good", label: "Buy candidate" },
  swap: { tone: "warn", label: "Swap candidate" },
  hold: { tone: "info", label: "Hold" },
};

export function ActionRow({ h }: { h: EnrichedHolding }) {
  const action = (h.analyst_action || "").toLowerCase();
  const meta = ACTION[action];
  const cur = typeof h.current_weight === "number" ? h.current_weight : null;
  const tgt = typeof h.analyst_target_weight === "number" ? h.analyst_target_weight : null;
  const delta = typeof h.delta_weight === "number"
    ? h.delta_weight
    : (cur != null && tgt != null ? tgt - cur : null);

  if (!meta && cur == null) return null;

  return (
    <Card>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: cur != null ? 8 : 0 }}>
        <Txt variant="caption" tone="muted" weight="700" style={{ textTransform: "uppercase", letterSpacing: 0.6 }}>
          Suggested action
        </Txt>
        {meta ? <Pill tone={meta.tone}>{meta.label}</Pill> : <Pill tone="muted">No change</Pill>}
      </View>
      {cur != null && (
        <View style={{ flexDirection: "row", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <Txt weight="700">{cur.toFixed(1)}%</Txt>
          {tgt != null ? <Txt tone="muted">→ {tgt.toFixed(1)}% target</Txt> : null}
          {delta != null && Math.abs(delta) >= 0.05 ? (
            <Txt variant="caption" tone={delta > 0 ? "good" : "warn"}>
              ({delta > 0 ? "+" : ""}{delta.toFixed(1)}pp)
            </Txt>
          ) : null}
        </View>
      )}
      {typeof h.analyst_confidence === "number" ? (
        <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>Confidence {Math.round(h.analyst_confidence)}%</Txt>
      ) : null}
    </Card>
  );
}
