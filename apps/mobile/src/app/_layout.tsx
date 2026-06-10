import "react-native-gesture-handler";
import { useEffect } from "react";
import { View, ActivityIndicator } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import {
  Stack,
  useRouter,
  useSegments,
  ThemeProvider as NavThemeProvider,
  DefaultTheme as NavLight,
  DarkTheme as NavDark,
} from "expo-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { ThemeProvider, useTheme } from "../theme/ThemeProvider";
import { installMobileAdapter } from "../platform/adapter";
import { AuthProvider, useAuth } from "../auth/AuthProvider";
import { ToastProvider } from "../ui/Toast";

// Configure @dawo/core with the mobile PlatformAdapter once, at module load.
installMobileAdapter();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: false },
  },
});

function RootStack() {
  const t = useTheme();
  const { session, loading } = useAuth();
  const segments = useSegments();
  const router = useRouter();

  // Auth gate: redirect to /login when signed out, back to tabs when signed in.
  useEffect(() => {
    if (loading) return;
    const onLogin = segments[0] === "login";
    if (!session && !onLogin) router.replace("/login");
    else if (session && onLogin) router.replace("/");
  }, [session, loading, segments, router]);

  if (loading) {
    return (
      <View
        style={{
          flex: 1,
          alignItems: "center",
          justifyContent: "center",
          backgroundColor: t.bg,
        }}
      >
        <ActivityIndicator color={t.accent} />
      </View>
    );
  }

  // Sync React Navigation's theme to our resolved app theme so the native
  // chrome (header + bottom tab bar blur, navigator container, safe-area fills)
  // follows our light/dark mode instead of the device appearance. Without this,
  // forcing the app to light on a dark device leaves the header/tab bar black.
  const navBase = t.name === "dark" ? NavDark : NavLight;
  const navTheme = {
    ...navBase,
    dark: t.name === "dark",
    colors: {
      ...navBase.colors,
      background: t.bg,
      card: t.card,
      text: t.text,
      border: t.border,
      primary: t.accent,
      notification: t.accent,
    },
  };

  return (
    <NavThemeProvider value={navTheme}>
      <StatusBar style={t.name === "dark" ? "light" : "dark"} />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: t.bg },
          headerTitleStyle: { color: t.text },
          headerTintColor: t.accentText,
          contentStyle: { backgroundColor: t.bg },
        }}
      >
        <Stack.Screen name="login" options={{ headerShown: false }} />
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen name="symbol/[ticker]" options={{ title: "" }} />
        <Stack.Screen name="holding/[symbol]" options={{ presentation: "modal", title: "" }} />
      </Stack>
    </NavThemeProvider>
  );
}

export default function RootLayout() {
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <QueryClientProvider client={queryClient}>
        <SafeAreaProvider>
          <ThemeProvider>
            <ToastProvider>
              <AuthProvider>
                <RootStack />
              </AuthProvider>
            </ToastProvider>
          </ThemeProvider>
        </SafeAreaProvider>
      </QueryClientProvider>
    </GestureHandlerRootView>
  );
}
