import * as Sentry from "@sentry/nextjs";
import { sentryBeforeSend } from "@/lib/sentryFilter";
import { hasAnalyticsConsent } from "@/providers/ConsentProvider";

const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN;

// Pre-beta legal review B3 — gate browser Sentry init behind consent so
// non-essential trackers don't fire in the EU/UK without opt-in.
// Server-side Sentry stays unconditional (operations data, not user PII).
if (dsn && hasAnalyticsConsent()) {
  Sentry.init({
    dsn,
    tracesSampleRate: 0.1,
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: 1.0,
    environment: process.env.NODE_ENV,
    sendDefaultPii: false,
    beforeSend: (event) => sentryBeforeSend(event as any) as any,
  });
}
