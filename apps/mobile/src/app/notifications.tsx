/**
 * Updates — the notification surface (engagement bell target).
 *
 * Lists user_notifications newest-first: material events on held/watched names
 * (when EVENT_NOTIFY_ENABLED flips on) plus analysis-ready/failed notices.
 * Tapping a row marks it read and opens the symbol deep-dive; ✕ dismisses it.
 * Reached via the bell in the Today header (router.push("/notifications")).
 */
import { ScrollView, RefreshControl, View, Pressable } from "react-native";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import {
  getNotifications, markNotificationRead, dismissNotification,
  type NotificationItem, type NotificationsResponse,
} from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Card, Txt, SkeletonCard, EmptyState, useTheme } from "../ui";
import type { ThemeTokens } from "@dawo/tokens";

function relTime(iso?: string | null): string {
  if (!iso) return "";
  const norm = /Z$|[+]\d\d:?\d\d$|[-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z";
  const then = new Date(norm).getTime();
  if (Number.isNaN(then)) return "";
  const m = Math.floor((Date.now() - then) / 60000);
  if (m < 1) return "now";
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h`;
  return `${Math.floor(h / 24)}d`;
}

function titleFor(n: NotificationItem, sym: string): string {
  if (n.kind === "material_event") return n.payload?.headline || `Update on ${sym}`;
  if (n.kind === "analyst_run_complete") return `${sym} research is ready`;
  if (n.kind === "analyst_run_failed") return `${sym} analysis didn't finish`;
  return n.payload?.headline || n.payload?.body || "Update";
}
function bodyFor(n: NotificationItem, sym: string): string {
  if (n.kind === "material_event") return n.payload?.body || "";
  if (n.kind === "analyst_run_complete") return "Dawo finished re-checking this name.";
  if (n.kind === "analyst_run_failed") return "Tap to try again.";
  return n.payload?.body || "";
}

export default function NotificationsScreen() {
  const t = useTheme();
  const router = useRouter();
  const qc = useQueryClient();

  const q = useQuery({ queryKey: ["notifications", "list"], queryFn: () => getNotifications(50) });
  const items = q.data?.items ?? [];

  const onOpen = (n: NotificationItem) => {
    if (!n.opened_at) markNotificationRead(n.id).catch(() => {});
    qc.invalidateQueries({ queryKey: ["notifications"] });
    const sym = (n.payload?.symbol || "").toString().toUpperCase();
    if (sym) router.push(`/symbol/${sym}`);
  };

  const onDismiss = (n: NotificationItem) => {
    dismissNotification(n.id).catch(() => {});
    qc.setQueryData<NotificationsResponse>(["notifications", "list"], (old) =>
      old
        ? {
            ...old,
            items: old.items.filter((x) => x.id !== n.id),
            unread_count: Math.max(0, (old.unread_count || 0) - (n.opened_at ? 0 : 1)),
          }
        : old,
    );
    qc.invalidateQueries({ queryKey: ["notifications", "badge"] });
  };

  return (
    <Screen edges={[]}>
      <ScrollView
        contentContainerStyle={{ padding: space.lg, gap: space.sm, paddingBottom: space.xxl }}
        refreshControl={<RefreshControl refreshing={q.isFetching} onRefresh={() => q.refetch()} tintColor={t.accent} />}
      >
        <Pressable onPress={() => router.push("/settings")} style={{ alignSelf: "flex-end", paddingVertical: 2 }}>
          <Txt variant="caption" tone="accent">⚙ Notification settings</Txt>
        </Pressable>

        {q.isLoading ? (
          <SkeletonCard lines={4} />
        ) : items.length === 0 ? (
          <EmptyState
            icon="🔔"
            title="No updates yet"
            subtitle="When something material happens to a holding or a name you're watching, it'll show up here."
          />
        ) : (
          items.map((n) => (
            <NotifRow key={n.id} t={t} n={n} onOpen={() => onOpen(n)} onDismiss={() => onDismiss(n)} />
          ))
        )}
      </ScrollView>
    </Screen>
  );
}

function NotifRow({
  t, n, onOpen, onDismiss,
}: { t: ThemeTokens; n: NotificationItem; onOpen: () => void; onDismiss: () => void }) {
  const sym = (n.payload?.symbol || "").toString().toUpperCase();
  const title = titleFor(n, sym);
  const body = bodyFor(n, sym);
  const unread = !n.opened_at;

  return (
    <Pressable onPress={onOpen}>
      <Card>
        <View style={{ flexDirection: "row", gap: 10, alignItems: "flex-start" }}>
          <View
            style={{
              width: 8, height: 8, borderRadius: 4, marginTop: 5,
              backgroundColor: unread ? t.accent : "transparent",
            }}
          />
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: "row", justifyContent: "space-between", gap: 8 }}>
              <Txt variant="small" weight="700" style={{ flex: 1 }}>{title}</Txt>
              <Txt variant="caption" tone="muted">{relTime(n.created_at)}</Txt>
            </View>
            {body ? <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>{body}</Txt> : null}
            {sym ? <Txt variant="caption" tone="accent" weight="700" style={{ marginTop: 4 }}>View {sym} →</Txt> : null}
          </View>
          <Pressable onPress={onDismiss} hitSlop={10}>
            <Txt variant="caption" tone="muted">✕</Txt>
          </Pressable>
        </View>
      </Card>
    </Pressable>
  );
}
