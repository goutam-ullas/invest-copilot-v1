/**
 * Mobile implementation of @dawo/core's PlatformAdapter.
 *
 * This is the React-Native side of the single seam: it backs the shared API
 * client with native storage instead of the web's localStorage/window/document.
 * Call `installMobileAdapter()` once at app startup (app/_layout.tsx).
 *
 * Requires (run after `npm install`):
 *   npx expo install @react-native-async-storage/async-storage \
 *     expo-secure-store expo-file-system expo-linking expo-constants
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as SecureStore from "expo-secure-store";
// SDK 53+ moved the string-file helpers to the /legacy entry point.
import * as FileSystem from "expo-file-system/legacy";
import Constants from "expo-constants";
import { configureCore, type KVStore, type PlatformAdapter } from "@dawo/core";

const BACKEND_URL =
  (Constants.expoConfig?.extra?.backendUrl as string | undefined) ??
  "https://api-morning-silence-6501.fly.dev";

const asyncKV: KVStore = {
  get: (k) => AsyncStorage.getItem(k),
  set: (k, v) => AsyncStorage.setItem(k, v),
  remove: (k) => AsyncStorage.removeItem(k),
};

// SecureStore keys must be alphanumeric/._- ; the app uses such keys already.
const secureKV: KVStore = {
  get: (k) => SecureStore.getItemAsync(k),
  set: (k, v) => SecureStore.setItemAsync(k, v),
  remove: (k) => SecureStore.deleteItemAsync(k),
};

let onAuthExpiredHandler: () => void = () => {};
export function setAuthExpiredHandler(fn: () => void): void {
  onAuthExpiredHandler = fn;
}

/** Resolves the Bearer token: SecureStore demo token first, else Supabase session.
 *  P2 injects the Supabase client via setSupabaseSessionGetter(). */
let getSupabaseToken: () => Promise<string | null> = async () => null;
export function setSupabaseSessionGetter(fn: () => Promise<string | null>): void {
  getSupabaseToken = fn;
}

export function buildMobileAdapter(): PlatformAdapter {
  return {
    kv: asyncKV,
    secure: secureKV,
    async getAuthToken() {
      const demo = await SecureStore.getItemAsync("dawo_demo_token");
      if (demo) return demo;
      return getSupabaseToken();
    },
    getBaseUrl: () => BACKEND_URL,
    getStreamUrl: () => BACKEND_URL,
    isLocalhost: () => false,
    onAuthExpired: () => onAuthExpiredHandler(),
    telemetry: () => {
      /* P8: wire @sentry/react-native + posthog-react-native */
    },
    async saveFile(filename, contents) {
      const uri = FileSystem.cacheDirectory + filename;
      await FileSystem.writeAsStringAsync(uri, contents);
      // P4: hand off to expo-sharing for the CSV-export flow.
    },
  };
}

export function installMobileAdapter(): void {
  configureCore(buildMobileAdapter());
}
