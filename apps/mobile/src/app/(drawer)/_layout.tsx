/**
 * Drawer navigation (ChatGPT/Claude-style).
 *
 * Top-left burger opens a slide-in menu (Today · Portfolio · Opportunities ·
 * Settings). The top bar carries the section title (center) and, on the right,
 * the notification bell + the Analyst (✦) shortcut which opens the chat
 * (a top-level modal at /chat). Replaces the old bottom-tab navigator.
 */
import { Drawer } from "expo-router/drawer";
import { View, Pressable, Text } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useRouter } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { getNotifications } from "@dawo/core";
import { radius } from "@dawo/tokens";
import { useTheme } from "../../theme/ThemeProvider";
import { Txt } from "../../ui";

// SDK 56's expo-router forbids importing @react-navigation/drawer directly, so the
// menu is rendered from the props the Drawer passes (navigation + state) — no RN-nav
// import. NAV_ITEMS mirrors the Drawer.Screen routes below.
const NAV_ITEMS = [
  { name: "today", label: "Today", glyph: "☀" },
  { name: "index", label: "Portfolio", glyph: "◧" },
  { name: "opportunities", label: "Opportunities", glyph: "◎" },
  { name: "settings", label: "Settings", glyph: "⚙" },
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
        <Text style={{ fontSize: 18 }}>🔔</Text>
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
      <Pressable
        onPress={() => router.push("/chat")}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel="Ask the Analyst"
        style={{ padding: 6 }}
      >
        <Text style={{ fontSize: 19, color: t.accentText, fontWeight: "800" }}>✦</Text>
      </Pressable>
    </View>
  );
}

// props typed loosely — the Drawer passes { navigation, state, descriptors }.
function DrawerContent(props: any) {
  const t = useTheme();
  const routeNames: string[] = props?.state?.routeNames ?? [];
  const activeName: string | undefined = routeNames[props?.state?.index ?? -1];
  return (
    <SafeAreaView edges={["top", "bottom"]} style={{ flex: 1, backgroundColor: t.card }}>
      <View style={{ paddingHorizontal: 16, paddingTop: 16, paddingBottom: 18 }}>
        <Txt variant="title" weight="800">Dawo</Txt>
        <Txt variant="caption" tone="muted">Research, not advice</Txt>
      </View>
      <View style={{ paddingHorizontal: 8, gap: 2 }}>
        {NAV_ITEMS.map((it) => {
          const active = it.name === activeName;
          return (
            <Pressable
              key={it.name}
              onPress={() => props.navigation.navigate(it.name)}
              accessibilityRole="button"
              accessibilityState={{ selected: active }}
              style={{
                flexDirection: "row", alignItems: "center", gap: 12,
                paddingVertical: 12, paddingHorizontal: 12, borderRadius: radius.md,
                backgroundColor: active ? t.accentBg : "transparent",
              }}
            >
              <Text style={{ fontSize: 16, color: active ? t.accentText : t.text }}>{it.glyph}</Text>
              <Txt variant="label" weight={active ? "800" : "500"} tone={active ? "accent" : undefined}>{it.label}</Txt>
            </Pressable>
          );
        })}
      </View>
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
        drawerStyle: { backgroundColor: t.card, width: 280 },
        drawerActiveTintColor: t.accentText,
        drawerInactiveTintColor: t.text,
        drawerActiveBackgroundColor: t.accentBg,
        drawerLabelStyle: { marginLeft: -8, fontSize: 15 },
      }}
    >
      <Drawer.Screen
        name="today"
        options={{ title: "Today", drawerLabel: "Today", drawerIcon: ({ color }) => <Text style={{ fontSize: 16, color }}>☀</Text> }}
      />
      <Drawer.Screen
        name="index"
        options={{ title: "Portfolio", drawerLabel: "Portfolio", drawerIcon: ({ color }) => <Text style={{ fontSize: 16, color }}>◧</Text> }}
      />
      <Drawer.Screen
        name="opportunities"
        options={{ title: "Opportunities", drawerLabel: "Opportunities", drawerIcon: ({ color }) => <Text style={{ fontSize: 16, color }}>◎</Text> }}
      />
      <Drawer.Screen
        name="settings"
        options={{ title: "Settings", drawerLabel: "Settings", drawerIcon: ({ color }) => <Text style={{ fontSize: 16, color }}>⚙</Text> }}
      />
    </Drawer>
  );
}
