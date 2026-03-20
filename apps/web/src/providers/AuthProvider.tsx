"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { getUserPlan } from "@/lib/client";

type AuthState = {
  ready: boolean;
  email: string | null;
  planTier: string;
};

const AuthContext = createContext<AuthState>({ ready: false, email: null, planTier: "starter" });

export function useAuth() {
  return useContext(AuthContext);
}

export function AuthProvider({ children, skipRedirect = false }: { children: ReactNode; skipRedirect?: boolean }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const [planTier, setPlanTier] = useState("starter");

  useEffect(() => {
    let mounted = true;
    let bootstrapDone = false;

    const maybeRedirect = () => {
      if (!skipRedirect) router.replace("/login");
    };

    const timeoutId = window.setTimeout(() => {
      if (!mounted || bootstrapDone) return;
      bootstrapDone = true;
      setEmail(null);
      setReady(true);
      maybeRedirect();
    }, 7000);

    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!mounted || bootstrapDone) return;
        bootstrapDone = true;
        window.clearTimeout(timeoutId);
        const session = data.session;
        if (!session) {
          setEmail(null);
          setReady(true);
          maybeRedirect();
          return;
        }
        setEmail(session.user?.email ?? null);
        setReady(true);
      })
      .catch(() => {
        if (!mounted || bootstrapDone) return;
        bootstrapDone = true;
        window.clearTimeout(timeoutId);
        setEmail(null);
        setReady(true);
        maybeRedirect();
      });

    const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
      if (!mounted) return;
      window.clearTimeout(timeoutId);
      bootstrapDone = true;
      setReady(true);
      if (!session) {
        setEmail(null);
        maybeRedirect();
        return;
      }
      setEmail(session.user?.email ?? null);
    });

    return () => {
      mounted = false;
      window.clearTimeout(timeoutId);
      sub.subscription.unsubscribe();
    };
  }, [router]);

  // Load plan tier once authenticated
  useEffect(() => {
    if (!ready || !email) return;
    getUserPlan()
      .then((res: any) => {
        if (res?.tier) setPlanTier(res.tier);
      })
      .catch(() => {});
  }, [ready, email]);

  return (
    <AuthContext.Provider value={{ ready, email, planTier }}>
      {children}
    </AuthContext.Provider>
  );
}
