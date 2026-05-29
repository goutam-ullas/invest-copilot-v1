"use client";
import { useState, useCallback, useEffect } from "react";
import { createPortfolioAccount, getTaxProfile, type AccountType } from "@/lib/client";

/* ── Name → account type inference ─────────────────────────────────────── */
const NAME_TYPE_MAP: [RegExp, AccountType][] = [
  [/\broth\b/i, "roth_ira"],
  [/\b401\s*\(?k\)?\b/i, "401k"],
  [/\b403\s*\(?b\)?\b/i, "403b"],
  [/\bhsa\b/i, "hsa"],
  [/\b529\b/i, "529"],
  [/\btrad(itional)?\s*ira\b/i, "traditional_ira"],
  [/\bira\b/i, "traditional_ira"],
  [/\blisa\b/i, "lisa"],
  [/\bisa\b/i, "isa"],
  [/\bsipp\b/i, "sipp"],
  [/\bgia\b/i, "gia"],
  [/\bpea\b/i, "pea"],
  [/\btrust\b/i, "trust"],
  [/\bjoint\b/i, "joint"],
  [/\bcustodial\b|\bugma\b|\butma\b/i, "custodial"],
];

function inferAccountType(name: string): AccountType | null {
  for (const [re, type] of NAME_TYPE_MAP) {
    if (re.test(name)) return type;
  }
  return null;
}

/* ── Tax classification descriptions ───────────────────────────────────── */
const TAX_DESCRIPTIONS: Record<string, { color: string; label: string; desc: string }> = {
  tax_free:           { color: "var(--tone-good)", label: "Tax-free",           desc: "No tax on gains or qualified withdrawals" },
  tax_deferred:       { color: "var(--tone-warn)", label: "Tax-deferred",      desc: "Tax paid on withdrawal, not on gains" },
  taxable:            { color: "var(--muted)",    label: "Taxable",            desc: "Capital gains tax applies to realized gains" },
  foreign_retirement: { color: "#f97316", label: "Foreign retirement", desc: "May not receive local tax relief" },
  tax_advantaged:     { color: "#3b82f6", label: "Tax-advantaged",     desc: "Partial tax benefits apply" },
};

/* Simple client-side classification lookup (mirrors backend logic) */
const TAX_FREE_TYPES = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
const TAX_DEFERRED_TYPES = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);

function getLocalTaxClass(accountType: AccountType): string {
  if (TAX_FREE_TYPES.has(accountType)) return "tax_free";
  if (TAX_DEFERRED_TYPES.has(accountType)) return "tax_deferred";
  return "taxable";
}

const ACCOUNT_TYPE_GROUPS: Record<string, { value: AccountType; label: string }[]> = {
  "US Accounts": [
    { value: "taxable", label: "Taxable Brokerage" },
    { value: "traditional_ira", label: "Traditional IRA" },
    { value: "roth_ira", label: "Roth IRA" },
    { value: "401k", label: "401(k)" },
    { value: "403b", label: "403(b)" },
    { value: "hsa", label: "HSA" },
    { value: "529", label: "529 Plan" },
  ],
  "UK Accounts": [
    { value: "isa", label: "ISA" },
    { value: "sipp", label: "SIPP" },
    { value: "lisa", label: "Lifetime ISA" },
    { value: "gia", label: "General Investment Account" },
  ],
  "EU Accounts": [
    { value: "pea", label: "PEA" },
  ],
  "Other": [
    { value: "joint", label: "Joint Account" },
    { value: "trust", label: "Trust" },
    { value: "custodial", label: "Custodial (UGMA/UTMA)" },
    { value: "tax_deferred_intl", label: "Tax-Deferred (International)" },
    { value: "tax_free_intl", label: "Tax-Free (International)" },
    { value: "other", label: "Other" },
  ],
};

interface Props {
  onCreated: (accountId: string) => void;
  onClose: () => void;
}

export default function AccountCreateModal({ onCreated, onClose }: Props) {
  const [name, setName] = useState("");
  const [accountType, setAccountType] = useState<AccountType>("taxable");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inferred, setInferred] = useState(false);

  // Infer account type from name as user types
  useEffect(() => {
    const detected = inferAccountType(name);
    if (detected) {
      setAccountType(detected);
      setInferred(true);
    } else {
      setInferred(false);
    }
  }, [name]);

  const taxClass = getLocalTaxClass(accountType);
  const taxInfo = TAX_DESCRIPTIONS[taxClass];

  const handleCreate = useCallback(async () => {
    if (!name.trim()) {
      setError("Account name is required");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await createPortfolioAccount(name.trim(), accountType);
      if (result?.ok && result.account_id) {
        onCreated(result.account_id);
      } else {
        setError("Failed to create account");
      }
    } catch (e: any) {
      if (e?.message?.includes("upgrade_required") || e?.status === 403) {
        setError("Upgrade to Pro to add multiple accounts");
      } else {
        setError(e?.message || "Failed to create account");
      }
    } finally {
      setBusy(false);
    }
  }, [name, accountType, onCreated]);

  return (
    <div
      style={{
        position: "fixed", inset: 0, zIndex: 9999,
        display: "flex", alignItems: "center", justifyContent: "center",
        background: "rgba(0,0,0,0.6)", backdropFilter: "blur(4px)",
      }}
      onClick={onClose}
    >
      <div
        style={{
          background: "var(--card-bg, #1a1a2e)",
          border: "1px solid var(--border-soft, #333)",
          borderRadius: 12, padding: 24, width: 400, maxWidth: "90vw",
        }}
        onClick={e => e.stopPropagation()}
      >
        <h3 style={{ margin: "0 0 16px", fontSize: "1.1rem", color: "var(--text-primary, #e0e0e0)" }}>
          Add Account
        </h3>

        <label style={{ display: "block", marginBottom: 12, fontSize: "0.85rem", color: "var(--muted, #888)" }}>
          Account Name
          <input
            type="text"
            value={name}
            onChange={e => setName(e.target.value)}
            placeholder="e.g. Roth IRA, ISA, Joint Account"
            autoFocus
            style={{
              display: "block", width: "100%", marginTop: 4, padding: "8px 10px",
              background: "var(--input-bg, #0d0d1a)", border: "1px solid var(--border-soft, #333)",
              borderRadius: 6, color: "var(--text-primary, #e0e0e0)", fontSize: "0.9rem",
            }}
          />
        </label>

        <label style={{ display: "block", marginBottom: 16, fontSize: "0.85rem", color: "var(--muted, #888)" }}>
          Account Type
          <select
            value={accountType}
            onChange={e => setAccountType(e.target.value as AccountType)}
            style={{
              display: "block", width: "100%", marginTop: 4, padding: "8px 10px",
              background: "var(--input-bg, #0d0d1a)", border: "1px solid var(--border-soft, #333)",
              borderRadius: 6, color: "var(--text-primary, #e0e0e0)", fontSize: "0.9rem",
            }}
          >
            {Object.entries(ACCOUNT_TYPE_GROUPS).map(([group, types]) => (
              <optgroup key={group} label={group}>
                {types.map(t => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </optgroup>
            ))}
          </select>
          {inferred && (
            <span style={{ fontSize: "0.75rem", color: "var(--accent, #1A8FD4)", marginTop: 2 }}>
              Detected from name
            </span>
          )}
          {taxInfo && (
            <div style={{
              display: "flex", alignItems: "center", gap: 6, marginTop: 6,
              fontSize: "0.8rem", color: taxInfo.color,
            }}>
              <span style={{
                width: 8, height: 8, borderRadius: "50%",
                background: taxInfo.color, flexShrink: 0,
              }} />
              <span style={{ fontWeight: 500 }}>{taxInfo.label}</span>
              <span style={{ color: "var(--muted, #888)", fontWeight: 400 }}>&mdash; {taxInfo.desc}</span>
            </div>
          )}
        </label>

        {error && (
          <p style={{ color: "var(--tone-bad, #f87171)", fontSize: "0.84rem", margin: "0 0 12px" }}>
            {error}
          </p>
        )}

        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button
            onClick={onClose}
            style={{
              padding: "8px 16px", borderRadius: 6, border: "1px solid var(--border-soft, #333)",
              background: "transparent", color: "var(--muted, #888)", cursor: "pointer", fontSize: "0.85rem",
            }}
          >
            Cancel
          </button>
          <button
            onClick={handleCreate}
            disabled={busy || !name.trim()}
            style={{
              padding: "8px 16px", borderRadius: 6, border: "none",
              background: "#1578B5", color: "#fff", cursor: busy ? "wait" : "pointer",
              fontSize: "0.85rem", opacity: busy || !name.trim() ? 0.5 : 1,
            }}
          >
            {busy ? "Creating…" : "Create Account"}
          </button>
        </div>
      </div>
    </div>
  );
}
