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
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import AsyncStorage from "@react-native-async-storage/async-storage";

import { ThemeProvider, useTheme } from "../theme/ThemeProvider";
import { installMobileAdapter } from "../platform/adapter";
import { AuthProvider, useAuth } from "../auth/AuthProvider";
import { ToastProvider } from "../ui/Toast";
import { ComposerInsetProvider } from "../ui/ComposerInset";
import { GlobalChatComposer } from "../ui/GlobalChatComposer";

installMobileAdapter();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: false, gcTime: 24 * 60 * 60_000 },
  },
});

const asyncStoragePersister = createAsyncStoragePersister({
  storage: AsyncStorage,
  key: "dawo-query-cache",
  throttleTime: 2000,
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
  const routeRoot = segments[0];
  const showGlobalComposer = !!session && routeRoot !== "login" && routeRoot !== "chat";

  return (
    <NavThemeProvider value={navTheme}>
      <View style={{ flex: 1 }}>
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
          <Stack.Screen name="(drawer)" options={{ headerShown: false }} />
          <Stack.Screen name="chat" options={{ presentation: "modal", headerShown: false }} />
          <Stack.Screen name="symbol/[ticker]" options={{ title: "" }} />
          <Stack.Screen name="holding/[symbol]" options={{ presentation: "modal", title: "" }} />
          <Stack.Screen name="notifications" options={{ title: "Updates" }} />
          <Stack.Screen name="allocate" options={{ title: "Put cash to work" }} />
          <Stack.Screen name="goals" options={{ title: "Goals" }} />
        </Stack>
        <GlobalChatComposer visible={showGlobalComposer} />
      </View>
    </NavThemeProvider>
  );
}

export default function RootLayout() {
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <PersistQueryClientProvider
        client={queryClient}
        persistOptions={{ persister: asyncStoragePersister, maxAge: 24 * 60 * 60_000 }}
      >
        <SafeAreaProvider>
          <ThemeProvider>
            <ToastProvider>
              <AuthProvider>
                <ComposerInsetProvider>
                  <RootStack />
                </ComposerInsetProvider>
              </AuthProvider>
            </ToastProvider>
          </ThemeProvider>
        </SafeAreaProvider>
      </PersistQueryClientProvider>
    </GestureHandlerRootView>
  );
}
