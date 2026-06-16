/**
 * Drawer navigation (ChatGPT/Claude-style).
 *
 * Top-left burger opens a slide-in menu (Today · Portfolio · Opportunities ·
 * Settings). The top bar carries the section title (center) and, on the right,
 * the notification bell + the Analyst (✦) shortcut which opens the chat
 * (a top-level modal at /chat). Replaces the old bottom-tab navigator.
 */
import { Drawer } from "expo-router/drawer";
import { View, Pressable, Text, Image } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { SafeAreaView } from "react-native-safe-area-context";
import { useRouter } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { getNotifications } from "@dawo/core";
import { radius } from "@dawo/tokens";
import { useTheme } from "../../theme/ThemeProvider";
import { Txt } from "../../ui";

// SDK 56's expo-router forbids importing @react-navigation/drawer directly, so the
// menu is rendered from the props the Drawer passes (navigation + state) — no RN-nav
// import. NAV_ITEMS mirrors the Drawer.Screen routes below. Monochrome Ionicons outlines.
const NAV_ITEMS: { name: string; label: string; icon: keyof typeof Ionicons.glyphMap }[] = [
  { name: "today", label: "Today", icon: "today-outline" },
  { name: "index", label: "Portfolio", icon: "briefcase-outline" },
  { name: "opportunities", label: "Opportunities", icon: "bulb-outline" },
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
      <Pressable
        onPress={() => router.push("/chat")}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel="Ask the Analyst"
        style={{ padding: 6 }}
      >
        <Ionicons name="sparkles-outline" size={22} color={t.text} />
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
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <Image source={require("../../../assets/images/logo-mark.png")} style={{ width: 34, height: 34 }} resizeMode="contain" />
          <Txt variant="title" weight="800">Dawo</Txt>
        </View>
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
              <Ionicons name={it.icon} size={20} color={active ? t.accentText : t.text} />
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
      {/* drawer items are rendered by the custom DrawerContent above; these just set the header title */}
      <Drawer.Screen name="today" options={{ title: "Today" }} />
      <Drawer.Screen name="index" options={{ title: "Portfolio" }} />
      <Drawer.Screen name="opportunities" options={{ title: "Opportunities" }} />
      <Drawer.Screen name="settings" options={{ title: "Settings" }} />
    </Drawer>
  );
}
