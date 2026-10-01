"use client";

/**
 * NotificationBell — the persistent in-app home for user notifications
 * (2026-06-14, trust-based engagement).
 *
 * Until now `user_notifications` was populated (analysis-ready, and now
 * guard-railed `material_event` heads-ups from engagement_notifier) but
 * had no dropdown surface — only a transient toast. This bell renders
 * both kinds: a user who navigated away sees "what changed in your
 * world" when they come back.
 *
 * Framing is deliberately neutral — no verdict colour, no prices, no
 * urgency. The unread dot is the only accent. Clicking an item opens the
 * symbol deep-dive (mirrors RunningAnalysesBadge's hash navigation).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  listNotifications,
  markNotificationRead,
  dismissNotification,
  type UserNotification,
} from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import { useRedesign } from "@/lib/useRedesign";
import { Icon } from "@/components/ui/Icon";

const POLL_MS = 45_000;

// Event-type → plain-English label for the secondary "what changed" line.
// Mirrors engagement_notifier._EVENT_NOUN (backend) so the dropped `events`
// array surfaces as legible detail without re-deriving copy. Neutral, no
// prices/direction/advice.
const EVENT_LABEL: Record<string, string> = {
  earnings: "Earnings",
  new_filing: "New filing",
  rating_change: "Rating change",
  estimate_revision: "Estimate revision",
  price_move: "Big move",
  news_event: "In the news",
};

function relTime(iso: string | null): string {
  if (!iso) return "";
  const t = new Date(iso.includes("Z") || iso.includes("+") ? iso : iso + "Z").getTime();
  if (!Number.isFinite(t)) return "";
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

function titleFor(n: UserNotification): string {
  const sym = (n.payload?.symbol || "").toString().toUpperCase();
  if (n.kind === "material_event") return n.payload?.headline || `Update on ${sym}`;
  if (n.kind === "analyst_run_complete") return `${sym} research is ready`;
  if (n.kind === "analyst_run_failed") return `${sym} analysis didn't finish`;
  if (n.kind === "decision_due") return n.payload?.headline || "A decision is ready for review";
  return n.payload?.headline || sym || "Notification";
}

function bodyFor(n: UserNotification): string {
  if (n.kind === "material_event") return n.payload?.body || "";
  if (n.kind === "analyst_run_complete") return "Dawo finished re-checking this name.";
  if (n.kind === "decision_due") return n.payload?.body || "Review the saved decision against the latest evidence.";
  return n.payload?.reason || "";
}

// Compact "what changed" secondary line — surfaces the richer payload the
// backend already ships (`events` + `thesis_status`) so a row isn't just a
// flat headline/body. Returns "" when it would only restate the body (the
// headline already names the lead event, so we only render this when there's
// genuinely *more* than one signal, or a thesis-status cue). Neutral framing.
function whatChangedFor(n: UserNotification): string {
  if (n.kind !== "material_event") return "";
  const events: string[] = Array.isArray(n.payload?.events) ? n.payload.events : [];
  const labels = events.map((e) => EVENT_LABEL[e]).filter(Boolean);
  // The headline already leads with the first event; only add detail when a
  // second signal exists (so we don't bloat the row by echoing the headline).
  const extra = labels.slice(1);
  const status = (n.payload?.thesis_status || "").toString();
  const statusCue =
    status === "threatened"
      ? "Thesis flagged at risk"
      : status === "watch"
        ? "Thesis on watch"
        : "";
  const parts: string[] = [];
  if (extra.length > 0) parts.push(`Also: ${extra.join(", ")}`);
  if (statusCue) parts.push(statusCue);
  return parts.join(" · ");
}

// The visible call-to-action label. Held-name material events are a *re-decide*
// moment → wedge-framed "Review & make your call" (author a view; research, not
// advice). Otherwise fall back to the backend `action_hint`, then a neutral
// default. The chevron is appended by the row, so this returns label text only.
function actionLabelFor(n: UserNotification): string {
  const sym = (n.payload?.symbol || "").toString().toUpperCase();
  if (n.kind === "material_event" && sym && !n.payload?.no_action_needed) {
    return "Review & make your call";
  }
  if (n.kind === "analyst_run_complete") return "View research";
  if (n.kind === "analyst_run_failed") return sym ? "Open " + sym : "Open Updates";
  if (n.kind === "decision_due") return "Open decision monitor";
  const hint = (n.payload?.action_hint || "").toString().trim();
  if (hint) return hint;
  return sym ? "Review research" : "Open Updates";
}

// Route to the dedicated Updates ("Today") surface — the graceful fallback when
// a notification carries no symbol, so a click is never a dead no-op.
function navigateToUpdates() {
  if (typeof window === "undefined") return;
  tagNotificationEntry();
  const target = "updates";
  if (window.location.hash === `#${target}`) {
    window.location.hash = "";
    requestAnimationFrame(() => {
      window.location.hash = target;
    });
  } else {
    window.location.hash = target;
  }
}

// Land the user *in the decision*, not on a generic Brief: navigate to the
// symbol, then dispatch `dawo-conviction-focus` after a short defer so the
// freshly-mounted YourConvictions listener (YourConvictions.tsx:182) catches it
// and the capture surfaces (the Revisit step of the conviction loop). Reuses the
// exact pattern shipped in FindingCard.tsx:145-156. For a material event on a
// held name (`focusCapture`) we surface the capture; for an analysis-ready ping
// we just open the Brief.
function navigateIntoDecision(symbol: string, focusCapture: boolean) {
  if (typeof window === "undefined" || !symbol) return;
  navigateToSymbol(symbol);
  if (focusCapture) {
    window.setTimeout(() => {
      window.dispatchEvent(
        new CustomEvent("dawo-conviction-focus", { detail: { symbol } }),
      );
    }, 350);
  }
}

// Tag the URL with ?src=notification so a bell tap is attributed as PUSH
// re-engagement. The bell navigates in-session via the hash, so useEntrySource
// (which only runs on app load) won't re-read it — we therefore also persist the
// entry source + fire app_return directly here. The URL tag is kept for
// consistency (and so a copied/shared link carries the attribution).
function tagNotificationEntry() {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem("dawo_entry_source", "notification");
  } catch {
    /* ignore */
  }
  trackEvent("app_return", { source: "notification" });
  try {
    // Briefly stamp ?src=notification onto the URL (so the tap is legible as a
    // push entry / a shared link carries it), then strip it on the next tick so
    // it doesn't linger and get misread as a push entry on a later reload.
    const url = new URL(window.location.href);
    url.searchParams.set("src", "notification");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    setTimeout(() => {
      try {
        const u = new URL(window.location.href);
        if (u.searchParams.has("src")) {
          u.searchParams.delete("src");
          window.history.replaceState(
            null,
            "",
            u.pathname + (u.searchParams.toString() ? `?${u.searchParams}` : "") + u.hash,
          );
        }
      } catch {
        /* ignore */
      }
    }, 0);
  } catch {
    /* ignore */
  }
}

function navigateToSymbol(symbol: string) {
  if (typeof window === "undefined" || !symbol) return;
  tagNotificationEntry();
  const target = `symbol/${symbol}`;
  if (window.location.hash === `#${target}`) {
    window.location.hash = "";
    requestAnimationFrame(() => {
      window.location.hash = target;
    });
  } else {
    window.location.hash = target;
  }
}

export function NotificationBell({ railMenu = false }: { railMenu?: boolean } = {}) {
  const [items, setItems] = useState<UserNotification[]>([]);
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);
  const mounted = useRef(true);
  const rd = useRedesign();

  const refresh = useCallback(async () => {
    const res = await listNotifications({ limit: 20 });
    if (!mounted.current) return;
    setItems(res.items);
    setUnread(res.unread_count);
  }, []);

  useEffect(() => {
    mounted.current = true;
    refresh();
    const id = setInterval(refresh, POLL_MS);
    return () => {
      mounted.current = false;
      clearInterval(id);
    };
  }, [refresh]);

  // Outside-click close
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onClick);
    return () => window.removeEventListener("mousedown", onClick);
  }, [open]);

  const onToggle = () => {
    setOpen((v) => {
      if (!v) refresh();
      return !v;
    });
  };

  const onItemClick = async (n: UserNotification) => {
    setOpen(false);
    if (!n.opened_at) {
      setItems((prev) => prev.map((x) => (x.id === n.id ? { ...x, opened_at: "now" } : x)));
      setUnread((u) => Math.max(0, u - 1));
      markNotificationRead(n.id);
    }
    if (n.kind === "decision_due") {
      tagNotificationEntry();
      window.location.hash = "decisions/monitor";
      return;
    }
    const sym = (n.payload?.symbol || "").toString().toUpperCase();
    if (sym) {
      // Land in the decision: held-name material events surface the capture
      // (Revisit); analysis-ready pings just open the Brief.
      const focusCapture =
        n.kind === "material_event" && !n.payload?.no_action_needed;
      navigateIntoDecision(sym, focusCapture);
    } else {
      // No symbol → never a dead click. Route to the Updates surface so the
      // user still lands somewhere they can act.
      navigateToUpdates();
    }
  };

  const onDismiss = async (e: React.MouseEvent, n: UserNotification) => {
    e.stopPropagation();
    setItems((prev) => prev.filter((x) => x.id !== n.id));
    if (!n.opened_at) setUnread((u) => Math.max(0, u - 1));
    dismissNotification(n.id);
  };

  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button
        type="button"
        onClick={onToggle}
        aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
        title="Notifications"
        data-tooltip="Notifications"
        className={railMenu ? `navRailBtn${open ? " navRailBtnActive" : ""}` : undefined}
        style={railMenu ? undefined : {
          position: "relative",
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          width: 32,
          height: 32,
          borderRadius: 8,
          border: "1px solid var(--border)",
          background: "transparent",
          color: "var(--text-2)",
          cursor: "pointer",
        }}
      >
        <Icon name="bell" size={railMenu ? 19 : 16} />
        {unread > 0 && (
          <span
            aria-hidden
            style={{
              position: "absolute",
              top: -3,
              right: -3,
              minWidth: 15,
              height: 15,
              padding: "0 3px",
              borderRadius: 999,
              background: "var(--accent)",
              color: "#fff",
              fontSize: "0.6rem",
              fontWeight: 700,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              lineHeight: 1,
            }}
          >
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>

      {open && (
        <div
          style={{
            ...(railMenu
              ? { position: "fixed" as const, left: 64, bottom: 12 }
              : { position: "absolute" as const, top: "calc(100% + 6px)", right: 0 }),
            zIndex: 60,
            width: 320,
            maxWidth: "90vw",
            background: "var(--surface, var(--card))",
            border: "1px solid var(--border)",
            borderRadius: 10,
            boxShadow: "var(--elev-3, 0 10px 32px rgba(0,0,0,0.32))",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              padding: "8px 12px",
              fontSize: "0.66rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              fontWeight: 700,
              borderBottom: "1px solid var(--border)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <span>Notifications</span>
            <a
              href="/settings?section=notifications"
              title="Notification settings"
              aria-label="Notification settings"
              style={{ color: "var(--muted)", display: "inline-flex", textDecoration: "none" }}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </svg>
            </a>
          </div>

          {items.length === 0 ? (
            <div style={{ padding: "18px 14px", fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
              You're all caught up. Dawo will let you know when something material happens to a name you hold or watch.
              <div style={{ marginTop: 10 }}>
                <a href="/settings?section=notifications" style={{ color: "var(--accent)", textDecoration: "none", fontSize: "0.74rem" }}>
                  Manage notifications →
                </a>
              </div>
            </div>
          ) : (
            <div style={{ maxHeight: 380, overflowY: "auto" }}>
              {items.map((n) => {
                const isUnread = !n.opened_at;
                const body = bodyFor(n);
                const whatChanged = whatChangedFor(n);
                const actionLabel = actionLabelFor(n);
                return (
                  <div
                    key={n.id}
                    role="button"
                    tabIndex={0}
                    onClick={() => onItemClick(n)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") onItemClick(n);
                    }}
                    style={{
                      display: "flex",
                      gap: 9,
                      padding: "10px 12px",
                      borderBottom: "1px solid var(--border-soft, var(--border))",
                      cursor: "pointer",
                      background: isUnread ? "var(--bg-inset, var(--card2))" : "transparent",
                    }}
                    onMouseEnter={(e) => {
                      (e.currentTarget as HTMLElement).style.background = "var(--card2, var(--bg-inset))";
                    }}
                    onMouseLeave={(e) => {
                      (e.currentTarget as HTMLElement).style.background = isUnread
                        ? "var(--bg-inset, var(--card2))"
                        : "transparent";
                    }}
                  >
                    <span
                      aria-hidden
                      style={{
                        marginTop: 6,
                        width: 7,
                        height: 7,
                        borderRadius: "50%",
                        flexShrink: 0,
                        background: isUnread ? "var(--accent)" : "transparent",
                      }}
                    />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 6 }}>
                        <span style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>
                          {titleFor(n)}
                        </span>
                        <span style={{ fontSize: "0.64rem", color: "var(--muted)", whiteSpace: "nowrap" }}>
                          {relTime(n.created_at)}
                        </span>
                      </div>
                      {body && (
                        <div style={{ fontSize: "0.74rem", color: "var(--text-2)", lineHeight: 1.45, marginTop: 2 }}>
                          {body}
                        </div>
                      )}
                      {/* "What changed" — the richer payload (extra events +
                          thesis status) the renderer used to throw away. Only
                          shown when it adds detail beyond the headline. */}
                      {whatChanged && (
                        <div
                          style={{
                            fontSize: "0.66rem",
                            color: "var(--muted)",
                            marginTop: 3,
                            lineHeight: 1.4,
                          }}
                        >
                          {whatChanged}
                        </div>
                      )}
                      {n.payload?.no_action_needed && (
                        <div style={{ fontSize: "0.66rem", color: "var(--muted)", marginTop: 3 }}>
                          No action needed — just a heads-up.
                        </div>
                      )}
                      {/* Visible affordance — makes the row obviously
                          actionable (rd-gated; flag-off keeps the row's prior
                          inert-looking-but-clickable behaviour). Held-name
                          material events read "Review & make your call →"
                          (re-decide / author a view); others use the backend
                          action_hint. Research, not advice. */}
                      {rd && (
                        <div
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 4,
                            marginTop: 6,
                            fontSize: "0.7rem",
                            fontWeight: 600,
                            color: "var(--accent)",
                          }}
                        >
                          <span>{actionLabel}</span>
                          <svg
                            width="11"
                            height="11"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2.4"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden
                          >
                            <path d="M9 18l6-6-6-6" />
                          </svg>
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={(e) => onDismiss(e, n)}
                      aria-label="Dismiss notification"
                      title="Dismiss"
                      style={{
                        background: "transparent",
                        border: "none",
                        color: "var(--muted)",
                        cursor: "pointer",
                        fontSize: "0.8rem",
                        padding: "0 2px",
                        alignSelf: "flex-start",
                        lineHeight: 1,
                      }}
                    >
                      ✕
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
