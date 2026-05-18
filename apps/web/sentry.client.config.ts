import * as Sentry from "@sentry/nextjs";
import { sentryBeforeSend } from "@/lib/sentryFilter";
import { hasAnalyticsConsent } from "@/providers/ConsentProvider";

const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN;

// 2026-05-18 — split Sentry init into two consent tiers so we get
// operational error visibility from EVERY user (including beta testers
// who haven't tapped through the analytics consent flow) while keeping
// analytics-flavoured features (perf traces, session replays) behind
// the explicit consent gate. Error reporting is legitimate-interest
// operations data, not analytics — already disclosed on /privacy.
if (dsn) {
  const consented = hasAnalyticsConsent();
  Sentry.init({
    dsn,
    environment: process.env.NODE_ENV,
    // Error capture: always on. Errors are operations data.
    // Performance / replay: only with explicit consent.
    tracesSampleRate: consented ? 0.1 : 0,
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: consented ? 1.0 : 0,
    sendDefaultPii: false,
    beforeSend: (event) => sentryBeforeSend(event as any) as any,
  });
}
