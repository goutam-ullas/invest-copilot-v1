"use client";

/**
 * Cookie / analytics consent — pre-beta legal review B3.
 *
 * GDPR (EU) and PECR (UK) require explicit opt-in for non-essential
 * trackers (PostHog, Sentry). Outside the EU/UK we default to
 * "granted" (opt-out model) since US/Canada don't require pre-consent.
 *
 * Persistence: localStorage `dawo_consent_v1` = "granted" | "denied"
 *              + a region marker so re-asking is rare.
 *
 * Other code paths (PostHogProvider, Sentry init) read `hasAnalyticsConsent()`
 * before firing.
 */

import { createContext, useContext, useEffect, useState } from "react";

type ConsentState = "unknown" | "granted" | "denied";

const STORAGE_KEY = "dawo_consent_v1";

// Best-effort EU/UK detection: timezone is fast, no network call,
// not perfectly accurate but good enough for the consent gate.
// Fall back to showing the banner on any timezone we can't classify.
const EU_UK_TIMEZONES = /^(Europe\/|Atlantic\/(Madeira|Azores|Canary)|GB)/;
function isEuUkProbable(): boolean {
  if (typeof Intl === "undefined") return true;
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    return EU_UK_TIMEZONES.test(tz);
  } catch {
    return true;
  }
}

const ConsentContext = createContext<{
  state: ConsentState;
  grant: () => void;
  deny: () => void;
}>({
  state: "unknown",
  grant: () => {},
  deny: () => {},
});

export function useConsent() {
  return useContext(ConsentContext);
}

export function hasAnalyticsConsent(): boolean {
  if (typeof window === "undefined") return false;
  const v = localStorage.getItem(STORAGE_KEY);
  if (v === "granted") return true;
  if (v === "denied") return false;
  // Outside EU/UK we default to granted (opt-out regions).
  return !isEuUkProbable();
}

export function ConsentProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<ConsentState>("unknown");

  useEffect(() => {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "granted") setState("granted");
    else if (stored === "denied") setState("denied");
    else if (!isEuUkProbable()) {
      // Auto-grant in opt-out regions; no banner shown.
      localStorage.setItem(STORAGE_KEY, "granted");
      setState("granted");
    } else {
      setState("unknown"); // banner will render
    }
  }, []);

  const grant = () => {
    localStorage.setItem(STORAGE_KEY, "granted");
    setState("granted");
    // Notify already-mounted PostHog/Sentry providers so they can init now.
    window.dispatchEvent(new Event("dawo-consent-changed"));
  };
  const deny = () => {
    localStorage.setItem(STORAGE_KEY, "denied");
    setState("denied");
    window.dispatchEvent(new Event("dawo-consent-changed"));
  };

  return (
    <ConsentContext.Provider value={{ state, grant, deny }}>
      {children}
      {state === "unknown" && <ConsentBanner onGrant={grant} onDeny={deny} />}
    </ConsentContext.Provider>
  );
}

function ConsentBanner({ onGrant, onDeny }: { onGrant: () => void; onDeny: () => void }) {
  return (
    <div className="consentBanner" role="dialog" aria-label="Cookie preferences">
      <div className="consentBannerInner">
        <div className="consentBannerText">
          <strong>Cookies & analytics.</strong>{" "}
          We use essential cookies to keep you signed in. With your permission, we
          also use PostHog (product analytics) and Sentry (error monitoring) to
          improve the product. Both scrub personally identifying fields before
          transmission.{" "}
          <a href="/privacy#cookies" className="consentBannerLink">Learn more</a>.
        </div>
        <div className="consentBannerActions">
          <button className="consentBannerBtnSecondary" onClick={onDeny}>
            Essential only
          </button>
          <button className="consentBannerBtnPrimary" onClick={onGrant}>
            Accept all
          </button>
        </div>
      </div>
    </div>
  );
}
