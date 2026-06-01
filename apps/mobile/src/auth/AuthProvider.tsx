/**
 * P2 auth context. Owns the Supabase session, feeds the access token to
 * @dawo/core's adapter (so every API call is authenticated), and exposes
 * sign-in / sign-up / sign-out for the login screen.
 *
 * Wiring:
 *  - setSupabaseSessionGetter() routes the adapter's getAuthToken() to the
 *    live session (refreshed by supabase-js in the background).
 *  - setAuthExpiredHandler() clears local state if the backend 401s.
 *  - onAuthStateChange keeps `session` in sync (login, logout, token refresh).
 */
import React, {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { Session } from "@supabase/supabase-js";
import { supabase, supabaseConfigured } from "../lib/supabase";
import {
  setSupabaseSessionGetter,
  setAuthExpiredHandler,
} from "../platform/adapter";

type AuthResult = { ok: boolean; error?: string };

type AuthContextValue = {
  session: Session | null;
  loading: boolean;
  configured: boolean;
  signIn: (email: string, password: string) => Promise<AuthResult>;
  signUp: (email: string, password: string) => Promise<AuthResult>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

// Route the adapter's Bearer token to the freshest Supabase access token.
setSupabaseSessionGetter(async () => {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let mounted = true;

    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      setSession(data.session);
      setLoading(false);
    });

    const { data: sub } = supabase.auth.onAuthStateChange((_event, s) => {
      setSession(s);
    });

    // If the backend reports the token expired, drop the local session so the
    // app falls back to the login screen.
    setAuthExpiredHandler(() => {
      supabase.auth.signOut().catch(() => {});
      setSession(null);
    });

    return () => {
      mounted = false;
      sub.subscription.unsubscribe();
    };
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      loading,
      configured: supabaseConfigured,
      async signIn(email, password) {
        const { error } = await supabase.auth.signInWithPassword({
          email: email.trim(),
          password,
        });
        return error ? { ok: false, error: error.message } : { ok: true };
      },
      async signUp(email, password) {
        const { error } = await supabase.auth.signUp({
          email: email.trim(),
          password,
        });
        return error ? { ok: false, error: error.message } : { ok: true };
      },
      async signOut() {
        await supabase.auth.signOut();
        setSession(null);
      },
    }),
    [session, loading]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within <AuthProvider>");
  return ctx;
}
