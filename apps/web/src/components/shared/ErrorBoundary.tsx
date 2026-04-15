"use client";

import { Component, type ReactNode } from "react";
import * as Sentry from "@sentry/nextjs";

type Props = {
  children: ReactNode;
  /** Optional custom fallback UI */
  fallback?: (error: Error, reset: () => void) => ReactNode;
  /** Optional label for Sentry tagging */
  label?: string;
};

type State = {
  error: Error | null;
};

/**
 * Component-level error boundary. Catches render errors in children and shows
 * a localized fallback, so a single component crash doesn't bring down the
 * whole route (the Next.js /error.tsx page).
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    try {
      Sentry.captureException(error, {
        tags: { errorBoundary: this.props.label ?? "component" },
        extra: { componentStack: info.componentStack },
      });
    } catch {
      // Don't let Sentry failure bubble up
    }
    // Also surface in console for local debugging
    // eslint-disable-next-line no-console
    console.error(`[ErrorBoundary${this.props.label ? `:${this.props.label}` : ""}]`, error, info);
  }

  reset = () => {
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (error) {
      if (this.props.fallback) return this.props.fallback(error, this.reset);
      return (
        <div
          style={{
            padding: "28px 20px",
            textAlign: "center",
            color: "var(--muted, #8899a6)",
            background: "var(--card, #12121e)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 12,
            margin: "12px 0",
          }}
        >
          <div style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text, #e4e4e7)", marginBottom: 6 }}>
            Couldn&apos;t load this view
          </div>
          <div style={{ fontSize: "0.8rem", marginBottom: 12, maxWidth: 360, marginLeft: "auto", marginRight: "auto", lineHeight: 1.5 }}>
            Something went wrong rendering the research data. The error has been reported.
          </div>
          <button
            onClick={this.reset}
            style={{
              padding: "6px 16px",
              background: "var(--accent, #1A8FD4)",
              color: "#fff",
              border: "none",
              borderRadius: 6,
              cursor: "pointer",
              fontSize: "0.8rem",
              fontWeight: 500,
            }}
          >
            Try again
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
