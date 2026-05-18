"use client";

import { useCallback, useEffect, useState } from "react";
import {
  listActionItems,
  syncActionItems,
  completeAction,
  skipAction,
} from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import type { ActionItem } from "@/lib/types";

// ── Helpers ──────────────────────────────────────────────────────────────────

function urgencyDot(u: string) {
  const color =
    u === "act_now" ? "var(--tone-bad)" :
    u === "monitor" ? "var(--tone-warn)" :
    "var(--muted)";
  return <span style={{ display: "inline-block", width: 8, height: 8, borderRadius: "50%", background: color, flexShrink: 0 }} />;
}

function urgencyLabel(u: string) {
  if (u === "act_now") return "Act now";
  if (u === "monitor") return "Monitor";
  return "When convenient";
}

function statusBadge(status: string) {
  const styles: Record<string, { bg: string; color: string; label: string }> = {
    completed: { bg: "rgba(74,222,128,0.12)", color: "var(--tone-good)", label: "Done" },
    auto_detected: { bg: "rgba(74,222,128,0.12)", color: "var(--tone-good)", label: "Auto-detected" },
    skipped: { bg: "rgba(107,114,128,0.15)", color: "var(--muted)", label: "Skipped" },
    expired: { bg: "rgba(107,114,128,0.15)", color: "var(--muted)", label: "Expired" },
    pending: { bg: "rgba(251,191,36,0.12)", color: "var(--tone-warn)", label: "Pending" },
  };
  const s = styles[status] || styles.pending;
  return (
    <span style={{ display: "inline-flex", padding: "2px 8px", borderRadius: 6, background: s.bg, color: s.color, fontSize: "0.68rem", fontWeight: 600, letterSpacing: "0.04em" }}>
      {s.label}
    </span>
  );
}

function daysAgo(dateStr: string | null): string {
  if (!dateStr) return "";
  const d = new Date(dateStr);
  const days = Math.floor((Date.now() - d.getTime()) / 86400000);
  if (days === 0) return "Today";
  if (days === 1) return "1d ago";
  return `${days}d ago`;
}

// ── Inline Confirm Form ─────────────────────────────────────────────────────

function ConfirmForm({
  item,
  onConfirm,
  onCancel,
}: {
  item: ActionItem;
  onConfirm: (data: { symbol: string; action: string; qty: number; price: number; trade_date: string }) => void;
  onCancel: () => void;
}) {
  const [qty, setQty] = useState("");
  const [price, setPrice] = useState(item.price_at_creation?.toString() || "");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const actionType = item.action_type === "trim" || item.action_type === "sell" ? "sell" : "buy";

  return (
    <div style={{ padding: "12px 0", borderTop: "1px solid var(--border)" }}>
      <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 10 }}>
        Record {actionType === "sell" ? "sale" : "purchase"}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 10 }}>
        <div>
          <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 3 }}>Shares</label>
          <input
            type="number"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
            placeholder="0"
            style={{ width: "100%", padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--bg)", color: "var(--text)", fontSize: "0.84rem" }}
          />
        </div>
        <div>
          <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 3 }}>Price</label>
          <input
            type="number"
            value={price}
            onChange={(e) => setPrice(e.target.value)}
            placeholder="0.00"
            step="0.01"
            style={{ width: "100%", padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--bg)", color: "var(--text)", fontSize: "0.84rem" }}
          />
        </div>
        <div>
          <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 3 }}>Date</label>
          <input
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            style={{ width: "100%", padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--bg)", color: "var(--text)", fontSize: "0.84rem" }}
          />
        </div>
      </div>
      <div style={{ display: "flex", gap: 8 }}>
        <button
          onClick={() => {
            if (!qty || !price) return;
            onConfirm({
              symbol: item.symbol || "",
              action: actionType,
              qty: parseFloat(qty),
              price: parseFloat(price),
              trade_date: date,
            });
          }}
          disabled={!qty || !price}
          style={{
            padding: "6px 16px", borderRadius: 8, border: "none",
            background: qty && price ? "var(--accent)" : "rgba(107,114,128,0.3)",
            color: "#fff", fontSize: "0.82rem", fontWeight: 600, cursor: qty && price ? "pointer" : "default",
          }}
        >
          Confirm
        </button>
        <button
          onClick={onCancel}
          style={{ padding: "6px 16px", borderRadius: 8, border: "1px solid var(--border)", background: "none", color: "var(--muted)", fontSize: "0.82rem", cursor: "pointer" }}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

// ── Skip Dropdown ────────────────────────────────────────────────────────────

function SkipDropdown({ onSkip }: { onSkip: (reason: string) => void }) {
  const reasons = ["Already did it elsewhere", "Don't agree", "Will do later"];
  return (
    <div style={{ padding: "8px 0", borderTop: "1px solid var(--border)", display: "flex", gap: 6, flexWrap: "wrap" }}>
      {reasons.map((r) => (
        <button
          key={r}
          onClick={() => onSkip(r)}
          style={{ padding: "4px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "none", color: "var(--muted)", fontSize: "0.76rem", cursor: "pointer" }}
        >
          {r}
        </button>
      ))}
    </div>
  );
}

// ── Main Component ───────────────────────────────────────────────────────────

// Path C extension (2026-05-18) — the action-queue / post-execution
// logging flow is the system-suggestion-to-user-trade trail the
// regulatory review flagged. Render only for Advisor-tier users; silent
// absence for everyone else. The tier check lives in a thin wrapper so
// the inner component is mounted unconditionally per the rules-of-hooks
// only when the user IS Advisor.
export default function ActionQueueCard() {
  const { planTier } = useAuth();
  if (planTier !== "advisor") return null;
  return <ActionQueueCardInner />;
}

function ActionQueueCardInner() {
  const [items, setItems] = useState<ActionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [skippingId, setSkippingId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await listActionItems();
      if (res?.ok) setItems(res.items || []);
    } catch {
      // silent
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handleSync = useCallback(async () => {
    setSyncing(true);
    try {
      await syncActionItems();
      await refresh();
    } catch {
      // silent
    } finally {
      setSyncing(false);
    }
  }, [refresh]);

  const handleComplete = useCallback(async (actionId: string, lotData?: any) => {
    try {
      await completeAction(actionId, lotData);
      setConfirmingId(null);
      await refresh();
    } catch {
      // silent
    }
  }, [refresh]);

  const handleSkip = useCallback(async (actionId: string, reason: string) => {
    try {
      await skipAction(actionId, reason);
      setSkippingId(null);
      await refresh();
    } catch {
      // silent
    }
  }, [refresh]);

  const pending = items.filter((i) => i.status === "pending");
  const completed = items.filter((i) => i.status === "completed" || i.status === "auto_detected");

  if (loading) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)", fontSize: "0.9rem" }}>
        Loading actions...
      </div>
    );
  }

  return (
    <div style={{ padding: "0 4px", overflowY: "auto", maxHeight: "calc(100vh - 120px)" }}>
      {/* Sync button */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "12px 16px" }}>
        <span style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" }}>
          {pending.length} pending
        </span>
        <button
          onClick={handleSync}
          disabled={syncing}
          style={{ padding: "4px 12px", borderRadius: 6, border: "1px solid var(--border)", background: "none", color: "var(--accent)", fontSize: "0.76rem", fontWeight: 600, cursor: "pointer", opacity: syncing ? 0.5 : 1 }}
        >
          {syncing ? "Syncing..." : "Refresh from review"}
        </button>
      </div>

      {/* Empty state */}
      {pending.length === 0 && completed.length === 0 && (
        <div style={{
          padding: "40px 20px", textAlign: "center",
          background: "rgba(74,222,128,0.06)", border: "1px solid rgba(74,222,128,0.15)",
          borderRadius: 14, margin: "0 12px 14px",
        }}>
          <div style={{ fontSize: "1.4rem", marginBottom: 8 }}>&#10003;</div>
          <div style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--tone-good)", marginBottom: 4 }}>All clear</div>
          <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>Nothing to do right now. Check back after your next review.</div>
        </div>
      )}

      {/* Pending actions */}
      {pending.map((item) => (
        <div
          key={item.action_id}
          style={{
            background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14,
            padding: "14px 18px", margin: "0 12px 10px",
          }}
        >
          <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
            {urgencyDot(item.urgency)}
            <div style={{ flex: 1 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                {item.symbol && (
                  <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--accent)", marginRight: 8 }}>
                    {item.symbol}
                  </span>
                )}
                <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{urgencyLabel(item.urgency)}</span>
              </div>
              <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.5, marginBottom: 10 }}>
                {item.description}
              </div>
              {/* Action buttons */}
              {confirmingId !== item.action_id && skippingId !== item.action_id && (
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    onClick={() => {
                      if (item.symbol && (item.action_type === "trim" || item.action_type === "sell" || item.action_type === "add_position")) {
                        setConfirmingId(item.action_id);
                      } else {
                        handleComplete(item.action_id);
                      }
                    }}
                    style={{
                      padding: "5px 14px", borderRadius: 8, border: "none",
                      background: "var(--accent)", color: "#fff",
                      fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
                    }}
                  >
                    Done
                  </button>
                  <button
                    onClick={() => setSkippingId(item.action_id)}
                    style={{
                      padding: "5px 14px", borderRadius: 8,
                      border: "1px solid var(--border)", background: "none",
                      color: "var(--muted)", fontSize: "0.78rem", cursor: "pointer",
                    }}
                  >
                    Skip
                  </button>
                </div>
              )}
              {/* Inline confirm form */}
              {confirmingId === item.action_id && (
                <ConfirmForm
                  item={item}
                  onConfirm={(data) => handleComplete(item.action_id, data)}
                  onCancel={() => setConfirmingId(null)}
                />
              )}
              {/* Skip reason dropdown */}
              {skippingId === item.action_id && (
                <SkipDropdown onSkip={(reason) => handleSkip(item.action_id, reason)} />
              )}
            </div>
          </div>
          <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 6, textAlign: "right" }}>
            {daysAgo(item.created_at)}
          </div>
        </div>
      ))}

      {/* Completed section */}
      {completed.length > 0 && (
        <>
          <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", padding: "16px 16px 8px" }}>
            Recently completed
          </div>
          {completed.slice(0, 5).map((item) => (
            <div
              key={item.action_id}
              style={{
                background: "var(--card)", border: "1px solid var(--border)", borderRadius: 10,
                padding: "10px 18px", margin: "0 12px 6px", opacity: 0.7,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <span style={{ color: "var(--tone-good)", fontSize: "0.82rem" }}>&#10003;</span>
                  {item.symbol && <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>{item.symbol}</span>}
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", textDecoration: "line-through" }}>{item.description.slice(0, 40)}</span>
                </div>
                {statusBadge(item.status)}
              </div>
            </div>
          ))}
        </>
      )}

      {/* Disclosure */}
      <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.4)", padding: "16px 16px", lineHeight: 1.5 }}>
        Actions are suggestions, not instructions. Always do your own research before trading.
      </div>
    </div>
  );
}
