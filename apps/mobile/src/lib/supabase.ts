/**
 * Supabase client for the mobile app (P2 auth).
 *
 * Mirrors apps/web/src/lib/supabase.ts but persists the session in
 * AsyncStorage (the web uses localStorage) and disables URL-based session
 * detection (there is no browser URL on native). The access token from the
 * resulting session is fed to @dawo/core's adapter via
 * setSupabaseSessionGetter() in AuthProvider, so every API call carries the
 * Bearer token transparently.
 *
 * The URL + anon (publishable) key are public client values — the same pair
 * ships in the web bundle. They come from EXPO_PUBLIC_* env (apps/mobile/.env),
 * inlined by Expo at build time, with an expo-constants `extra` fallback.
 */
import "react-native-url-polyfill/auto";
import AsyncStorage from "@react-native-async-storage/async-storage";
import Constants from "expo-constants";
import { createClient } from "@supabase/supabase-js";

const extra = (Constants.expoConfig?.extra ?? {}) as Record<string, string>;

const SUPABASE_URL =
  process.env.EXPO_PUBLIC_SUPABASE_URL ?? extra.supabaseUrl ?? "";
const SUPABASE_ANON_KEY =
  process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY ?? extra.supabaseAnonKey ?? "";

export const supabaseConfigured =
  SUPABASE_URL.length > 0 && SUPABASE_ANON_KEY.length > 0;

if (!supabaseConfigured) {
  // Don't throw — the app still renders (unauthenticated). Surfaces as the
  // "not signed in" state. Configure apps/mobile/.env to enable auth.
  // eslint-disable-next-line no-console
  console.warn(
    "[supabase] EXPO_PUBLIC_SUPABASE_URL / ANON_KEY missing — auth disabled. " +
      "Copy apps/mobile/.env.example to .env."
  );
}

export const supabase = createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
  auth: {
    storage: AsyncStorage,
    autoRefreshToken: true,
    persistSession: true,
    detectSessionInUrl: false,
  },
});
