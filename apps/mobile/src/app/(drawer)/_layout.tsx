/**
 * Drawer navigation (Claude-style).
 *
 * The app opens on the conversation home (the `index` route — greeting +
 * composer). The burger opens a clean slide-in menu: the Dawo wordmark, New
 * chat, recent conversations, then the surfaces (Portfolio · Research paths ·
 * Research · Today · Settings), with the account pinned at the bottom. The top
 * bar carries the section title (center) + the notification bell + the ✦
 * shortcut to /chat on the right.
 */
import { Drawer } from "expo-router/drawer";
import { View, Pressable, Text, ScrollView } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { SafeAreaView } from "react-native-safe-area-context";
import { useRouter } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { getNotifications, listChatSessions } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { useTheme } from "../../theme/ThemeProvider";
import { Txt, Divider } from "../../ui";
import { useAuth } from "../../auth/AuthProvider";

// SDK 56's expo-router forbids importing @react-navigation/drawer directly, so the
// menu is rendered from the props the Drawer passes (navigation + state) — no RN-nav
// import. NAV_ITEMS mirrors the Drawer.Screen routes below. Monochrome Ionicons outlines.
const NAV_ITEMS: { name: string; label: string; icon: keyof typeof Ionicons.glyphMap; href?: string }[] = [
  { name: "portfolio", label: "Portfolio", icon: "briefcase-outline" },
  { name: "plan", label: "Research paths", icon: "map-outline", href: "/allocate" },
  { name: "opportunities", label: "Research", icon: "search-outline" },
  { name: "today", label: "Today", icon: "today-outline" },
  { name: "settings", label: "Settings", icon: "settings-outline" },
];

function HeaderActions() {
  const t = useTheme();
  const router = useRouter();
  const notifQ = useQuery({ queryKey: ["notifications", "badge"], queryFn: () => getNotifications(20) });
  const unread = notifQ.data?.unread_count ?? 0;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 2, paddingRight: 6 }}>
      <Pressable
        onPress={() => router.push("/notifications")}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel={unread > 0 ? `Updates, ${unread} unread` : "Updates"}
        style={{ padding: 6, position: "relative" }}
      >
        <Ionicons name="notifications-outline" size={22} color={t.text} />
        {unread > 0 ? (
          <View
            style={{
              position: "absolute", top: 0, right: 0, minWidth: 15, height: 15, borderRadius: 8,
              backgroundColor: t.toneBad, alignItems: "center", justifyContent: "center", paddingHorizontal: 3,
            }}
          >
            <Text style={{ color: "#fff", fontSize: 9, fontWeight: "700" }}>{unread > 9 ? "9+" : unread}</Text>
          </View>
        ) : null}
      </Pressable>
    </View>
  );
}

// props typed loosely — the Drawer passes { navigation, state, descriptors }.
function DrawerContent(props: any) {
  const t = useTheme();
  const router = useRouter();
  const { session } = useAuth();
  const email = session?.user?.email ?? "";
  const routeNames: string[] = props?.state?.routeNames ?? [];
  const activeName: string | undefined = routeNames[props?.state?.index ?? -1];

  const sessionsQ = useQuery({ queryKey: ["chat", "sessions"], queryFn: () => listChatSessions() });
  const recents = (sessionsQ.data?.sessions ?? []).slice(0, 4);

  const goHome = () => props.navigation.navigate("index");
  const openSession = (id: string) => { props.navigation.closeDrawer?.(); router.push(`/chat?session=${id}`); };

  return (
    <SafeAreaView edges={["top", "bottom"]} style={{ flex: 1, backgroundColor: t.card }}>
      {/* Wordmark — taps to the conversation home */}
      <Pressable
        onPress={goHome}
        accessibilityRole="button"
        accessibilityLabel="Dawo home"
        style={{ paddingHorizontal: 16, paddingTop: 14, paddingBottom: 16 }}
      >
        <View style={{ flexDirection: "row", alignItems: "center", gap: 7 }}>
          <Ionicons name="sparkles" size={18} color={t.accentText} />
          <Txt variant="title" weight="700" serif>Dawo</Txt>
        </View>
        <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>Investment research that shows its work</Txt>
      </Pressable>

      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingHorizontal: 8 }}>
        {/* New chat */}
        <Pressable
          onPress={goHome}
          accessibilityRole="button"
          accessibilityLabel="New conversation"
          style={{
            flexDirection: "row", alignItems: "center", gap: 12,
            paddingVertical: 12, paddingHorizontal: 12, borderRadius: radius.md,
          }}
        >
          <Ionicons name="create-outline" size={20} color={t.text} />
          <Txt variant="label" weight="600">New chat</Txt>
        </Pressable>

        {/* Recents */}
        {recents.length > 0 ? (
          <View style={{ marginTop: space.sm, marginBottom: space.xs }}>
            <Txt variant="caption" tone="muted" weight="700" style={{ paddingHorizontal: 12, paddingBottom: 4, textTransform: "uppercase", letterSpacing: 0.6 }}>
              Recents
            </Txt>
            {recents.map((s) => (
              <Pressable
                key={s.id}
                onPress={() => openSession(s.id)}
                style={{ paddingVertical: 9, paddingHorizontal: 12, borderRadius: radius.md }}
              >
                <Txt variant="small" numberOfLines={1}>{s.title || "Conversation"}</Txt>
              </Pressable>
            ))}
            <Pressable
              onPress={() => { props.navigation.closeDrawer?.(); router.push("/chat"); }}
              style={{ paddingVertical: 7, paddingHorizontal: 12 }}
            >
              <Txt variant="caption" tone="accent" weight="600">See all →</Txt>
            </Pressable>
          </View>
        ) : null}

        <Divider style={{ marginVertical: space.sm, marginHorizontal: 12 }} />

        {/* Surfaces */}
        {NAV_ITEMS.map((it) => {
          const active = it.name === activeName;
          return (
            <Pressable
              key={it.name}
              onPress={() => {
                props.navigation.closeDrawer?.();
                if (it.href) router.push(it.href as any);
                else props.navigation.navigate(it.name);
              }}
              accessibilityRole="button"
              accessibilityState={{ selected: active }}
              style={{
                flexDirection: "row", alignItems: "center", gap: 12,
                paddingVertical: 12, paddingHorizontal: 12, borderRadius: radius.md,
                backgroundColor: active ? t.accentBg : "transparent",
              }}
            >
              <Ionicons name={it.icon} size={20} color={active ? t.accentText : t.text} />
              <Txt variant="label" weight={active ? "800" : "500"} tone={active ? "accent" : undefined}>{it.label}</Txt>
            </Pressable>
          );
        })}
      </ScrollView>

      {/* Account — pinned at the bottom (Claude-style) */}
      <Pressable
        onPress={() => props.navigation.navigate("settings")}
        accessibilityRole="button"
        accessibilityLabel="Account settings"
        style={{
          flexDirection: "row", alignItems: "center", gap: 10,
          marginHorizontal: 8, marginTop: 4, paddingVertical: 12, paddingHorizontal: 12,
          borderTopColor: t.borderSoft, borderTopWidth: 1,
        }}
      >
        <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: t.accentBg, alignItems: "center", justifyContent: "center" }}>
          <Txt variant="small" weight="800" tone="accent">{(email[0] || "D").toUpperCase()}</Txt>
        </View>
        <View style={{ flex: 1 }}>
          <Txt variant="small" weight="600" numberOfLines={1}>{email || "Account"}</Txt>
          <Txt variant="caption" tone="muted">Settings</Txt>
        </View>
        <Ionicons name="chevron-forward" size={16} color={t.muted} />
      </Pressable>
    </SafeAreaView>
  );
}

export default function DrawerLayout() {
  const t = useTheme();
  return (
    <Drawer
      drawerContent={(props) => <DrawerContent {...props} />}
      screenOptions={{
        headerStyle: { backgroundColor: t.bg },
        headerTitleStyle: { color: t.text, fontWeight: "800" },
        headerTintColor: t.text,
        headerShadowVisible: false,
        headerRight: () => <HeaderActions />,
        drawerStyle: { backgroundColor: t.card, width: 288 },
        drawerActiveTintColor: t.accentText,
        drawerInactiveTintColor: t.text,
        drawerActiveBackgroundColor: t.accentBg,
        drawerLabelStyle: { marginLeft: -8, fontSize: 15 },
      }}
    >
      {/* drawer items are rendered by the custom DrawerContent above; these just set the header title */}
      <Drawer.Screen name="index" options={{ title: "" }} />
      <Drawer.Screen name="today" options={{ title: "Today" }} />
      <Drawer.Screen name="portfolio" options={{ title: "Portfolio" }} />
      <Drawer.Screen name="opportunities" options={{ title: "Research" }} />
      <Drawer.Screen name="saved" options={{ title: "Saved" }} />
      <Drawer.Screen name="ipos" options={{ title: "IPOs" }} />
      <Drawer.Screen name="sectors" options={{ title: "Sectors" }} />
      <Drawer.Screen name="market" options={{ title: "Market backdrop" }} />
      <Drawer.Screen name="settings" options={{ title: "Settings" }} />
    </Drawer>
  );
}
