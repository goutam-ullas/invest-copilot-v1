"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { getUserPlan, getMe, updatePreferences } from "@/lib/client";
import { identifyUser, resetPostHog } from "@/providers/PostHogProvider";

type AuthState = {
  ready: boolean;
  email: string | null;
  planTier: string;
  displayCurrency: string;
  locale: string;
  countryCode: string;
};

const AuthContext = createContext<AuthState>({
  ready: false,
  email: null,
  planTier: "starter",
  displayCurrency: "USD",
  locale: "en-US",
  countryCode: "US",
});

export function useAuth() {
  return useContext(AuthContext);
}

/** Detect locale defaults from browser language. */
function _detectDefaults(): { country_code: string; display_currency: string; locale: string } {
  const lang = typeof navigator !== "undefined" ? navigator.language : "en-US";
  // en-GB → GB/GBP, de-DE → DE/EUR, fr-FR → FR/EUR, etc.
  const region = lang.split("-")[1]?.toUpperCase();
  if (region === "GB") return { country_code: "GB", display_currency: "GBP", locale: lang };
  const euCountries = new Set(["DE", "FR", "NL", "IE", "AT", "BE", "ES", "IT", "PT", "FI", "LU"]);
  if (region && euCountries.has(region)) return { country_code: region, display_currency: "EUR", locale: lang };
  return { country_code: "US", display_currency: "USD", locale: "en-US" };
}

export function AuthProvider({ children, skipRedirect = false }: { children: ReactNode; skipRedirect?: boolean }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const [planTier, setPlanTier] = useState("starter");
  const [displayCurrency, setDisplayCurrency] = useState("USD");
  const [locale, setLocale] = useState("en-US");
  const [countryCode, setCountryCode] = useState("US");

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
        const userEmail = session.user?.email ?? null;
        setEmail(userEmail);
        setReady(true);
        if (session.user?.id && userEmail) identifyUser(session.user.id, userEmail);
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
        resetPostHog();
        maybeRedirect();
        return;
      }
      const userEmail = session.user?.email ?? null;
      setEmail(userEmail);
      if (session.user?.id && userEmail) identifyUser(session.user.id, userEmail);
    });

    return () => {
      mounted = false;
      window.clearTimeout(timeoutId);
      sub.subscription.unsubscribe();
    };
  }, [router]);

  // Load plan tier + locale prefs once authenticated
  useEffect(() => {
    if (!ready || !email) return;
    getUserPlan()
      .then((res: any) => {
        if (res?.tier) setPlanTier(res.tier);
      })
      .catch(() => {});

    getMe()
      .then((res) => {
        const cc = res.country_code || "US";
        const dc = res.display_currency || "USD";
        const loc = res.locale || "en-US";
        setCountryCode(cc);
        setDisplayCurrency(dc);
        setLocale(loc);

        // Auto-detect on first login if all defaults (never been set)
        if (cc === "US" && dc === "USD" && loc === "en-US") {
          const detected = _detectDefaults();
          if (detected.country_code !== "US") {
            setCountryCode(detected.country_code);
            setDisplayCurrency(detected.display_currency);
            setLocale(detected.locale);
            updatePreferences(detected).catch(() => {});
          }
        }
      })
      .catch(() => {});
  }, [ready, email]);

  return (
    <AuthContext.Provider value={{ ready, email, planTier, displayCurrency, locale, countryCode }}>
      {children}
    </AuthContext.Provider>
  );
}
