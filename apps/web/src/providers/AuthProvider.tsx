"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { getUserPlan, getMe, updatePreferences, portfolioPositions, clearDemoAuth } from "@/lib/client";
import { identifyUser, resetPostHog, trackEvent } from "@/providers/PostHogProvider";

type AuthState = {
  ready: boolean;
  email: string | null;
  planTier: string;
  displayCurrency: string;
  locale: string;
  countryCode: string;
  isDemoSession: boolean;
  onboardingDone: boolean | null;
  startDemoSession: () => Promise<boolean>;
  endDemoSession: () => void;
};

const AuthContext = createContext<AuthState>({
  ready: false,
  email: null,
  planTier: "starter",
  displayCurrency: "USD",
  locale: "en-US",
  countryCode: "US",
  isDemoSession: false,
  onboardingDone: null,
  startDemoSession: async () => false,
  endDemoSession: () => {},
});

export function useAuth() {
  return useContext(AuthContext);
}

function _detectDefaults(): { country_code: string; display_currency: string; locale: string } {
  const locale = typeof navigator !== "undefined" ? navigator.language || "en-US" : "en-US";
  let country = "US";
  try { country = new Intl.Locale(locale).region || "US"; } catch { /* keep the safe default */ }
  const currencyByCountry: Record<string, string> = {
    US: "USD", GB: "GBP", DE: "EUR", FR: "EUR", NL: "EUR", IE: "EUR",
    AT: "EUR", BE: "EUR", ES: "EUR", IT: "EUR", PT: "EUR", FI: "EUR",
    LU: "EUR", CH: "CHF", CA: "CAD", AU: "AUD", NZ: "NZD", JP: "JPY",
    SG: "SGD", HK: "HKD", IN: "INR", SE: "SEK", DK: "DKK", NO: "NOK",
  };
  const supported = new Set([
    "US", "GB", "DE", "FR", "NL", "IE", "AT", "BE", "ES", "IT", "PT",
    "FI", "LU", "CH", "CA", "AU", "NZ", "JP", "SG", "HK", "IN", "SE",
    "DK", "NO", "PL", "CZ", "GR", "HU", "RO", "AE", "ZA", "BR", "MX",
  ]);
  const countryCode = supported.has(country) ? country : "US";
  return { country_code: countryCode, display_currency: currencyByCountry[countryCode] || "USD", locale };
}

export function AuthProvider({ children, skipRedirect = false }: { children: ReactNode; skipRedirect?: boolean }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const [planTier, setPlanTier] = useState("starter");
  const [displayCurrency, setDisplayCurrency] = useState("USD");
  const [locale, setLocale] = useState("en-US");
  const [countryCode, setCountryCode] = useState("US");
  const [isDemoSession, setIsDemoSession] = useState(false);
  const [onboardingDone, setOnboardingDone] = useState<boolean | null>(null);

  const startDemoSession = async (): Promise<boolean> => {
    // Phase Q-PostHog (2026-05-15) — capture demo-entry as the most-
    // valuable top-of-funnel event. Fires BEFORE the API call so we
    // see both successful and failed demo-session creates.
    trackEvent("demo_started", {
      from_page: typeof window !== "undefined" ? window.location.pathname : null,
      demo_hash: typeof window !== "undefined" ? window.location.hash.replace(/^#/, "") || null : null,
      demo_intent: typeof window !== "undefined"
        ? new URLSearchParams(window.location.search).get("intent") || window.location.hash.replace(/^#/, "") || null
        : null,
      had_prior_real_session: !!email && !isDemoSession,
    });
    try {
      const res = await fetch("/api/auth/demo-session", { method: "POST" });
      if (!res.ok) {
        trackEvent("demo_failed", { status: res.status });
        return false;
      }
      const data = await res.json();
      if (data.access_token) {
        // Clear stale chat state from any previous demo session.
        // Phase 7.28 — gate the wipe: only nuke the dawo_chat_* cache
        // when the current state is NOT an authenticated real user.
        // Without this, a real user accidentally hitting "try demo"
        // would lose their chat-history localStorage cache. The backend
        // copy survives (switchSession's fetch-on-switch restores it)
        // but the eviction forces a backend roundtrip on every session
        // click for the rest of the session — user-visible lag.
        const hadRealSession =
          !!email && !isDemoSession; // email set + not already demo
        try {
          if (!hadRealSession) {
            Object.keys(localStorage)
              .filter((k) => k.startsWith("dawo_chat_"))
              .forEach((k) => localStorage.removeItem(k));
          }
          sessionStorage.removeItem("dawo_demo_welcomed");
        } catch {}
        // Store demo token for API calls
        localStorage.setItem("dawo_demo_token", data.access_token);
        localStorage.setItem("dawo_demo_user_id", data.user_id);
        sessionStorage.setItem("dawo_demo_active", "1");
        // Phase Q-PostHog — track demo start time so endDemoSession
        // can emit duration_ms. Local-storage so it survives refresh.
        try {
          localStorage.setItem("dawo_demo_started_at", String(Date.now()));
        } catch {}
        setIsDemoSession(true);
        setEmail("contact@example.com");
        setPlanTier("starter");
        setReady(true);
        trackEvent("demo_session_active", { user_id: data.user_id });
        return true;
      }
      return false;
    } catch (e) {
      trackEvent("demo_failed", { error: String(e).slice(0, 100) });
      return false;
    }
  };

  const endDemoSession = () => {
    // Phase Q-PostHog (2026-05-15) — emit demo_ended with duration so
    // we can measure how long users stay in demo and where they drop off.
    let durationMs: number | null = null;
    try {
      const startedAt = localStorage.getItem("dawo_demo_started_at");
      if (startedAt) {
        durationMs = Date.now() - parseInt(startedAt, 10);
        localStorage.removeItem("dawo_demo_started_at");
      }
    } catch {}
    trackEvent("demo_ended", {
      duration_ms: durationMs,
      duration_sec: durationMs ? Math.round(durationMs / 1000) : null,
    });
    clearDemoAuth();
    // Clear chat state from demo
    try {
      Object.keys(localStorage)
        .filter((k) => k.startsWith("dawo_chat_"))
        .forEach((k) => localStorage.removeItem(k));
    } catch {}
    try {
      if (typeof window !== "undefined") {
        window.history.replaceState(null, "", "/");
        window.dispatchEvent(new Event("dawo-demo-ended"));
      }
    } catch {}
    setIsDemoSession(false);
    setEmail(null);
    setReady(true);
  };

  // Check for existing demo session on mount — only restore if actively in demo (same tab)
  useEffect(() => {
    // A demo that WAS active but whose token went stale (expired/malformed)
    // must end as a public-home state, not re-mint via /demo. Otherwise the
    // Exit-demo path can race stale-session healing and land the user back in
    // the demo they just left.
    const healStaleDemo = () => {
      if (skipRedirect) return;
      clearDemoAuth();
      setIsDemoSession(false);
      setEmail(null);
      setReady(true);
      if (typeof window !== "undefined" && window.location.pathname !== "/") {
        window.location.replace("/");
      }
    };
    // sessionStorage flag ensures fresh visits always land on landing page
    if (!sessionStorage.getItem("dawo_demo_active")) {
      // Clean up any stale demo tokens from previous visits
      localStorage.removeItem("dawo_demo_token");
      localStorage.removeItem("dawo_demo_user_id");
      return;
    }
    const demoToken = localStorage.getItem("dawo_demo_token");
    if (!demoToken) {
      clearDemoAuth();
      return;
    }
    if (demoToken) {
      try {
        const payload = JSON.parse(atob(demoToken.split(".")[1]));
        if (payload.exp && payload.exp * 1000 < Date.now()) {
          healStaleDemo();  // expired token while demo active → re-mint
          return;
        }
      } catch {
        healStaleDemo();    // malformed token while demo active → re-mint
        return;
      }
      setIsDemoSession(true);
      setEmail("contact@example.com");
      setReady(true);
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    let bootstrapDone = false;

    const maybeRedirect = () => {
      if (!skipRedirect) router.replace("/login");
    };

    const timeoutId = window.setTimeout(() => {
      if (!mounted || bootstrapDone) return;
      bootstrapDone = true;
      // Don't blank state or redirect if demo session is active
      if (sessionStorage.getItem("dawo_demo_active")) { setReady(true); return; }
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
          // Don't blank state if demo session is active
          if (sessionStorage.getItem("dawo_demo_active")) { setReady(true); return; }
          setEmail(null);
          setReady(true);
          maybeRedirect();
          return;
        }
        const userEmail = session.user?.email ?? null;
        setEmail(userEmail);
        setReady(true);
        // Clear demo session if user has a real auth session. clearDemoAuth
        // also resets the client's cached bearer token so the next request
        // resolves the real session (not a stale demo token).
        if (userEmail) {
          clearDemoAuth();
          setIsDemoSession(false);
        }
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
        // Don't blank state or redirect if demo session is active
        if (sessionStorage.getItem("dawo_demo_active")) return;
        // Phase Q-PostHog (2026-05-15) — capture logout BEFORE reset
        // so the event lands on the authenticated distinct_id (after
        // reset it would attach to a fresh anonymous id).
        if (_event === "SIGNED_OUT") trackEvent("logout");
        setEmail(null);
        resetPostHog();
        maybeRedirect();
        return;
      }
      const userEmail = session.user?.email ?? null;
      setEmail(userEmail);
      // A real session just arrived (e.g. demo→signup in the SAME tab, which
      // only fires onAuthStateChange, not the getSession bootstrap). Purge any
      // demo identity + reset the cached token so portfolio/api calls stop
      // authenticating as the seeded demo user. Without this the demo token
      // lingered and the portfolio page kept showing the demo portfolio.
      if (userEmail) {
        clearDemoAuth();
        setIsDemoSession(false);
      }
      if (session.user?.id && userEmail) identifyUser(session.user.id, userEmail);
      // Phase Q-PostHog (2026-05-15) — capture login event on every
      // SIGNED_IN. Supabase fires this for both initial signup AND
      // subsequent logins; signup-specific instrumentation lives at
      // the signUp call site (login page). The provider field tells us
      // which auth method completed — email/password, google, github.
      if (_event === "SIGNED_IN") {
        trackEvent("login_success", {
          provider: session.user?.app_metadata?.provider ?? "email",
          user_id: session.user?.id ?? null,
        });
      }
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
      .then(async (res) => {
        if (!res) { setOnboardingDone(true); return; }
        const cc = res.country_code || "US";
        const dc = res.display_currency || "USD";
        const loc = res.locale || "en-US";
        setCountryCode(cc);
        setDisplayCurrency(dc);
        setLocale(loc);

        // Sync onboarding_done — check multiple sources:
        // 1. Backend flag (most authoritative)
        // 2. localStorage (may have been set before backend persistence)
        // 3. Existing portfolio data (user clearly completed onboarding if they have positions)
        let obDone = !!res.onboarding_done;
        if (!obDone && res.user_id) {
          try { obDone = localStorage.getItem(`onboarding_done_${res.user_id}`) === "1"; } catch {}
        }
        if (!obDone) {
          // Final fallback: if user has portfolio positions, they've onboarded
          try {
            const pos = await portfolioPositions();
            if (pos?.positions && pos.positions.length > 0) obDone = true;
          } catch {}
        }
        setOnboardingDone(obDone);
        if (obDone && res.user_id) {
          try { localStorage.setItem(`onboarding_done_${res.user_id}`, "1"); } catch {}
          // Sync to backend if not already set there
          if (!res.onboarding_done) {
            updatePreferences({ onboarding_done: true }).catch(() => {});
          }
        }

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
      .catch(() => {
        // If getMe fails, fall back to localStorage check
        try {
          const uid = localStorage.getItem("dawo_demo_user_id");
          // Can't reliably check localStorage without user_id — assume done to avoid redirect loop
          setOnboardingDone(true);
        } catch {
          setOnboardingDone(true);
        }
      });
  }, [ready, email]);

  return (
    <AuthContext.Provider value={{ ready, email, planTier, displayCurrency, locale, countryCode, isDemoSession, onboardingDone, startDemoSession, endDemoSession }}>
      {children}
    </AuthContext.Provider>
  );
}
