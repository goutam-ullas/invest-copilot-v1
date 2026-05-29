"use client";

/* ── Account summary card strip ───────────────────────────────────── */

const TAX_FREE_TYPES = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
const TAX_DEFERRED_TYPES = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);

const TYPE_LABELS: Record<string, string> = {
  taxable: "Taxable", traditional_ira: "Trad. IRA", roth_ira: "Roth IRA",
  "401k": "401(k)", "403b": "403(b)", hsa: "HSA", "529": "529",
  trust: "Trust", joint: "Joint", custodial: "Custodial",
  isa: "ISA", sipp: "SIPP", lisa: "Lifetime ISA", gia: "GIA", pea: "PEA",
  tax_deferred_intl: "Tax-Deferred", tax_free_intl: "Tax-Free",
  other: "Other",
};

const CLASSIFICATION_LABELS: Record<string, { color: string; label: string; tip: string }> = {
  tax_free:           { color: "var(--tone-good)", label: "Tax-free",           tip: "No tax on qualified gains or withdrawals (e.g., Roth IRA, ISA)" },
  tax_deferred:       { color: "var(--tone-warn)", label: "Tax-deferred",      tip: "Gains grow tax-deferred; taxed as income on withdrawal (e.g., 401k, Trad. IRA)" },
  taxable:            { color: "var(--muted)",    label: "Taxable",            tip: "Gains are taxed in the year realized at your capital gains rate" },
  foreign_retirement: { color: "#f97316", label: "Foreign retirement", tip: "Retirement account in a foreign jurisdiction; tax treaty rules may apply" },
  tax_advantaged:     { color: "#3b82f6", label: "Tax-advantaged",     tip: "Receives favorable tax treatment (e.g., HSA, 529)" },
};

function getTaxBadge(accountType: string, taxClassification?: string) {
  if (taxClassification && CLASSIFICATION_LABELS[taxClassification]) {
    return CLASSIFICATION_LABELS[taxClassification];
  }
  // Fallback: derive from type
  if (TAX_FREE_TYPES.has(accountType)) return CLASSIFICATION_LABELS.tax_free;
  if (TAX_DEFERRED_TYPES.has(accountType)) return CLASSIFICATION_LABELS.tax_deferred;
  return CLASSIFICATION_LABELS.taxable;
}

export type AccountSummary = {
  account_id: string;
  client_name?: string;
  account_type?: string;
  tax_classification?: string;
  total_value?: number;
  holdings_count?: number;
  day_change_pct?: number;
};

type Props = {
  accounts: AccountSummary[];
  selectedAccount: string | null;
  onSelect: (accountId: string | null) => void;
  onAdd?: () => void;
  isPro: boolean;
  aggregateValue?: number;
  aggregateHoldings?: number;
};

export default function AccountCards({
  accounts,
  selectedAccount,
  onSelect,
  onAdd,
  isPro,
  aggregateValue,
  aggregateHoldings,
}: Props) {
  const showAll = accounts.length > 1;

  return (
    <div style={{
      display: "flex", gap: 8, overflowX: "auto", padding: "4px 0 8px",
      scrollbarWidth: "thin",
    }}>
      {/* All Accounts card */}
      {showAll && (
        <button
          onClick={() => onSelect(null)}
          style={{
            ...cardStyle,
            ...(selectedAccount === null ? selectedCardStyle : {}),
          }}
        >
          <span style={cardNameStyle}>All Accounts</span>
          <span style={cardValueStyle}>
            {aggregateValue != null ? `$${aggregateValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : ""}
          </span>
          <span style={cardMetaStyle}>
            {aggregateHoldings != null ? `${aggregateHoldings} holdings` : ""}
          </span>
        </button>
      )}

      {/* Individual account cards */}
      {accounts.map(a => {
        const acctType = a.account_type || "taxable";
        const badge = getTaxBadge(acctType, a.tax_classification);
        const isSelected = selectedAccount === a.account_id;
        const name = a.client_name || (a.account_id === "primary" ? "Primary" : a.account_id);

        return (
          <button
            key={a.account_id}
            onClick={() => onSelect(a.account_id)}
            style={{
              ...cardStyle,
              ...(isSelected ? selectedCardStyle : {}),
            }}
          >
            <span style={cardNameStyle}>{name}</span>
            <span style={cardValueStyle}>
              {a.total_value != null ? `$${a.total_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : ""}
            </span>
            <div style={{ display: "flex", alignItems: "center", gap: 4 }} title={badge.tip}>
              <span style={{
                width: 6, height: 6, borderRadius: "50%",
                background: badge.color, flexShrink: 0,
              }} />
              <span style={{ fontSize: "0.65rem", color: badge.color, fontWeight: 500 }}>
                {TYPE_LABELS[acctType] || acctType}
              </span>
            </div>
            {a.holdings_count != null && (
              <span style={cardMetaStyle}>{a.holdings_count} holdings</span>
            )}
          </button>
        );
      })}

      {/* Add Account button */}
      {isPro && onAdd && (
        <button
          onClick={onAdd}
          style={{
            ...cardStyle,
            borderStyle: "dashed",
            opacity: 0.6,
            display: "flex", alignItems: "center", justifyContent: "center",
            minHeight: 72,
          }}
        >
          <span style={{ fontSize: "0.85rem", color: "var(--accent, #1A8FD4)" }}>+ Add</span>
        </button>
      )}
      {!isPro && accounts.length <= 1 && (
        <button
          onClick={onAdd}
          style={{
            ...cardStyle,
            borderStyle: "dashed",
            opacity: 0.5,
            display: "flex", alignItems: "center", justifyContent: "center",
            minHeight: 72,
          }}
          title="Upgrade to Pro to add multiple accounts"
        >
          <span style={{ fontSize: "0.7rem", color: "var(--muted, #888)" }}>
            Upgrade for multi-account
          </span>
        </button>
      )}
    </div>
  );
}

/* ── Inline styles ─────────────────────────────────────────────── */

const cardStyle: React.CSSProperties = {
  flex: "0 0 auto",
  minWidth: 130,
  maxWidth: 170,
  padding: "10px 12px",
  borderRadius: 10,
  border: "1px solid var(--border-soft, #333)",
  background: "var(--card-bg, #1a1a2e)",
  cursor: "pointer",
  display: "flex",
  flexDirection: "column",
  gap: 3,
  textAlign: "left",
  transition: "border-color 0.15s, background 0.15s",
};

const selectedCardStyle: React.CSSProperties = {
  borderColor: "var(--accent, #1A8FD4)",
  background: "rgba(51,136,204,0.06)",
};

const cardNameStyle: React.CSSProperties = {
  fontSize: "0.78rem",
  fontWeight: 600,
  color: "var(--text-primary, #e0e0e0)",
  whiteSpace: "nowrap",
  overflow: "hidden",
  textOverflow: "ellipsis",
};

const cardValueStyle: React.CSSProperties = {
  fontSize: "0.9rem",
  fontWeight: 700,
  color: "var(--text-primary, #e0e0e0)",
};

const cardMetaStyle: React.CSSProperties = {
  fontSize: "0.65rem",
  color: "var(--muted, #888)",
};
