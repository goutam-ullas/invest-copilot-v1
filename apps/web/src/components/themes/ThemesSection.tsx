"use client";

/**
 * ThemesSection — the comprehension DISCOVERY surface (research-not-advice).
 *
 * Browse durable secular themes; drill into a theme's value chain: the exposed
 * pure-plays, the NON-OBVIOUS second-order "picks & shovels", the crowded/priced-in
 * DOWN-rank, the mechanism for each, and the falsifiers. Every name has passed a
 * verification gate (symbol-resolution + mechanism fact-check); unverified picks are
 * never surfaced. The surface presents a LIST TO EXAMINE — never a recommendation to
 * buy. Baskets, not single names. Clicking a company opens its Brief, where the user
 * authors a conviction (the capture loop). See
 * services/api/docs/forecasting/multibagger-llm-analyst-and-theme-pod.md.
 */

import { useEffect, useMemo, useState } from "react";
import { getThemes, getThemeDetail } from "@/lib/client";
import type {
  ThemeCatalogItem,
  ThemeCompany,
  ThemeDetail,
} from "@/lib/types";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
};

const HOP_LABEL: Record<string, string> = {
  supplier: "Suppliers",
  enabler: "Enablers",
  infrastructure: "Infrastructure",
  landlord: "Landlords / real estate",
  adjacent_demand: "Adjacent demand",
};

function fmtMktCap(m?: number | null): string {
  if (m == null) return "—";
  if (m >= 1_000_000) return `$${(m / 1_000_000).toFixed(m >= 3_000_000 ? 1 : 2)}T`;
  if (m >= 1_000) return `$${(m / 1_000).toFixed(0)}B`;
  return `$${m}M`;
}

export function ThemesSection({ onOpenResearch }: Props) {
  const [catalog, setCatalog] = useState<ThemeCatalogItem[]>([]);
  const [disclaimer, setDisclaimer] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [slug, setSlug] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getThemes()
      .then((r) => {
        if (cancelled) return;
        setCatalog((r?.themes || []) as ThemeCatalogItem[]);
        setDisclaimer(r?.disclaimer || "");
      })
      .catch(() => { if (!cancelled) setCatalog([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (slug) {
    return <ThemeDetailView slug={slug} onBack={() => setSlug(null)} onOpenResearch={onOpenResearch} />;
  }

  return (
    <div style={{ marginTop: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 6 }}>
        <h2 className="rd-display" style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", margin: 0 }}>
          Themes <span className="rd-num" style={{ color: "var(--muted)", fontWeight: 500 }}>({catalog.length})</span>
        </h2>
      </div>
      <p style={{ fontSize: "0.8rem", color: "var(--text-2, var(--muted))", margin: "6px 0 4px", lineHeight: 1.5, maxWidth: 620 }}>
        Start from a secular wave, then map who captures it — including the non-obvious
        &ldquo;picks &amp; shovels&rdquo; the crowd overlooks. {disclaimer || "Research, not advice — companies to examine, not recommendations to buy."}
      </p>
      {loading && catalog.length === 0 ? (
        <div style={{ padding: "24px 4px", color: "var(--muted)", fontSize: "0.85rem" }}>Loading themes…</div>
      ) : catalog.length === 0 ? (
        <div style={{ padding: "32px 4px", color: "var(--muted)", fontSize: "0.86rem" }}>
          No themes available yet.
        </div>
      ) : (
        <div className="researchCardGrid" style={{ marginTop: 12 }}>
          {catalog.map((t) => (
            <button
              key={t.slug}
              onClick={() => setSlug(t.slug)}
              style={{
                textAlign: "left", cursor: "pointer",
                background: "var(--card, #12121e)", border: "1px solid var(--border)",
                borderRadius: 14, padding: "16px 18px", display: "flex", flexDirection: "column", gap: 8,
                transition: "border-color 0.12s, transform 0.12s",
              }}
              onMouseEnter={(e) => (e.currentTarget.style.borderColor = "var(--accent, #1A8FD4)")}
              onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <span className="rd-display" style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.98rem" }}>{t.theme}</span>
                <span aria-hidden style={{ color: "var(--muted)", fontSize: "1.1rem" }}>→</span>
              </div>
              <span style={{ fontSize: "0.8rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 }}>{t.description}</span>
              {t.cached && (
                <span style={{
                  alignSelf: "flex-start", fontSize: "0.66rem", fontWeight: 600, letterSpacing: "0.03em",
                  color: "var(--tone-good, #34d399)", background: "var(--tone-good-bg, rgba(52,211,153,0.1))",
                  border: "1px solid var(--tone-good-border, rgba(52,211,153,0.25))", borderRadius: 6, padding: "2px 7px",
                }}>ANALYZED</span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Detail view ──────────────────────────────────────────────────────────────
function ThemeDetailView({ slug, onBack, onOpenResearch }: {
  slug: string;
  onBack: () => void;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
}) {
  const [detail, setDetail] = useState<ThemeDetail | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setDetail(null);
    getThemeDetail(slug)
      .then((r) => { if (!cancelled) setDetail(r); })
      .catch(() => { if (!cancelled) setDetail(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug]);

  const crowdedSet = useMemo(
    () => new Set((detail?.already_crowded || []).map((c) => (c.ticker || "").toUpperCase())),
    [detail],
  );

  const surfacedPure = (detail?.pure_play || []).filter((x) => x.surfaced);
  const surfacedSecond = (detail?.second_order || []).filter((x) => x.surfaced);

  // group second-order by value-chain hop for the value-chain map
  const byHop = useMemo(() => {
    const g: Record<string, ThemeCompany[]> = {};
    for (const x of surfacedSecond) {
      const k = (x.hop || "adjacent_demand").toLowerCase();
      (g[k] ||= []).push(x);
    }
    return g;
  }, [surfacedSecond]);

  return (
    <div style={{ marginTop: 12 }}>
      <button onClick={onBack} style={{
        background: "none", border: "none", color: "var(--muted)", cursor: "pointer",
        fontSize: "0.8rem", padding: 0, marginBottom: 12,
      }}>← All themes</button>

      {loading && !detail ? (
        <div style={{ padding: "24px 4px", color: "var(--muted)", fontSize: "0.85rem" }}>Analyzing theme…</div>
      ) : !detail || !detail.ok ? (
        <div style={{ padding: "32px 4px", color: "var(--muted)", fontSize: "0.86rem" }}>
          This theme hasn&apos;t been analyzed yet. Check back shortly.
        </div>
      ) : (
        <>
          <h1 className="rd-display" style={{ fontSize: "1.35rem", fontWeight: 700, color: "var(--text)", margin: "0 0 6px" }}>{detail.theme}</h1>
          {detail.one_line_thesis && (
            <p style={{ fontSize: "0.9rem", color: "var(--text-2, var(--muted))", lineHeight: 1.55, margin: "0 0 12px", maxWidth: 720 }}>
              {detail.one_line_thesis}
            </p>
          )}

          {/* research-not-advice banner */}
          <div style={{
            padding: "8px 12px", borderRadius: 8, marginBottom: 16, fontSize: "0.76rem", lineHeight: 1.5,
            background: "var(--card2, var(--card))", border: "1px solid var(--border-soft, var(--border))", color: "var(--muted)",
          }}>
            {detail.disclaimer || "Research, not advice — companies to examine, not recommendations to buy."}
          </div>

          {/* Direct exposure (pure-plays) */}
          <SectionHead
            title="Direct exposure"
            sub="Companies whose economics are levered to the theme — with an honest revenue-exposure estimate."
          />
          <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 20 }}>
            {surfacedPure.map((c) => (
              <ThemeCompanyRow key={(c.resolved_ticker || c.input_ticker || "") + "p"} c={c}
                crowded={crowdedSet.has((c.resolved_ticker || "").toUpperCase())}
                slug={slug} theme={detail.theme} onOpenResearch={onOpenResearch} />
            ))}
            {surfacedPure.length === 0 && <Empty />}
          </div>

          {/* Second-order — the value-add */}
          <SectionHead
            title="Picks &amp; shovels — the non-obvious names"
            sub="Suppliers, enablers, infrastructure and landlords one hop up or down the value chain that the crowded trade misses."
          />
          {Object.keys(byHop).length === 0 ? (
            <div style={{ marginBottom: 20 }}><Empty /></div>
          ) : (
            Object.entries(byHop).map(([hop, list]) => (
              <div key={hop} style={{ marginBottom: 16 }}>
                <div className="rd-sechead" style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.06em",
                  textTransform: "uppercase", color: "var(--muted)", margin: "0 0 6px" }}>
                  {HOP_LABEL[hop] || hop}
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {list.map((c) => (
                    <ThemeCompanyRow key={(c.resolved_ticker || c.input_ticker || "") + "s"} c={c} secondOrder
                      crowded={crowdedSet.has((c.resolved_ticker || "").toUpperCase())}
                      slug={slug} theme={detail.theme} onOpenResearch={onOpenResearch} />
                  ))}
                </div>
              </div>
            ))
          )}

          {/* Starter gate nudge */}
          {detail.gated && (
            <div style={{
              margin: "4px 0 20px", padding: "9px 13px", borderRadius: 8,
              background: "var(--accent-bg)", border: "1px solid var(--accent-border)",
              fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.5,
              display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap",
            }}>
              <span>
                You&apos;re seeing {surfacedSecond.length} of {detail.second_order_total ?? "the"} second-order names.
                Pro unlocks the full picks-&amp;-shovels basket.
              </span>
              <a href="#settings/billing" style={{ fontWeight: 600, color: "var(--accent-text, var(--accent))", whiteSpace: "nowrap" }}>See Pro →</a>
            </div>
          )}

          {/* Crowded down-rank */}
          {(detail.already_crowded || []).length > 0 && (
            <div style={{ marginBottom: 20 }}>
              <SectionHead title="Consensus / crowded — down-ranked"
                sub="The obvious trades everyone already owns. The edge is in the non-obvious names above, not here." />
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {(detail.already_crowded || []).map((c) => (
                  <button key={c.ticker} onClick={() => onOpenResearch(c.ticker, { source: "theme", channel: slug })}
                    title={c.name || c.ticker}
                    style={{
                      fontSize: "0.74rem", fontWeight: 600, padding: "4px 10px", borderRadius: 999, cursor: "pointer",
                      color: "var(--muted)", background: "transparent",
                      border: "1px solid var(--border)", textDecoration: "line-through", textDecorationColor: "var(--border-strong, var(--border))",
                    }}>
                    {c.ticker}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Falsifiers */}
          {(detail.falsifiers || []).length > 0 && (
            <div style={{ marginBottom: 20 }}>
              <SectionHead title="What would make this theme wrong"
                sub="Disconfirming evidence to watch for — look for what breaks the thesis, not just what confirms it." />
              <ul style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 6 }}>
                {(detail.falsifiers || []).map((f, i) => (
                  <li key={i} style={{ fontSize: "0.82rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 }}>{f}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Verification-gate transparency */}
          {detail.verification && (
            <div style={{
              marginTop: 8, padding: "8px 12px", borderRadius: 8, fontSize: "0.72rem", lineHeight: 1.5,
              color: "var(--muted)", background: "var(--card2, var(--card))", border: "1px solid var(--border-soft, var(--border))",
            }}>
              Verification gate: {detail.verification.checked} names checked ·{" "}
              {detail.verification.surfaced} surfaced ·{" "}
              {detail.verification.dropped_unresolved} dropped (unresolved) ·{" "}
              {detail.verification.mechanism_wrong} filtered (mechanism didn&apos;t match the company).
              Only names that resolve to a real ticker and pass a mechanism fact-check are shown.
            </div>
          )}
        </>
      )}
    </div>
  );
}

function SectionHead({ title, sub }: { title: string; sub: string }) {
  return (
    <div style={{ marginBottom: 8 }}>
      <h3 className="rd-display" style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)", margin: 0 }}
        dangerouslySetInnerHTML={{ __html: title }} />
      <p style={{ fontSize: "0.76rem", color: "var(--muted)", margin: "2px 0 0", lineHeight: 1.5, maxWidth: 640 }}>{sub}</p>
    </div>
  );
}

function Empty() {
  return <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "6px 0" }}>None surfaced for this theme.</div>;
}

function ThemeCompanyRow({ c, secondOrder, crowded, slug, theme, onOpenResearch }: {
  c: ThemeCompany;
  secondOrder?: boolean;
  crowded?: boolean;
  slug: string;
  theme?: string;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
}) {
  const ticker = c.resolved_ticker || c.input_ticker || "";
  const mech = c.mechanism || c.causal_chain || "";
  const uncertain = (c.mechanism_verdict || "").toUpperCase() === "UNSURE";
  const open = () => onOpenResearch(ticker, {
    source: "theme", channel: slug, channel_reason: mech,
    why_now: theme ? `Exposed to: ${theme}` : undefined,
  });
  return (
    <div
      role="button" tabIndex={0}
      onClick={open}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } }}
      style={{
        background: "var(--card, #12121e)", border: "1px solid var(--border)", borderRadius: 12,
        padding: "12px 14px", cursor: "pointer", transition: "border-color 0.12s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "var(--accent, #1A8FD4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span className="rd-display" style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.95rem" }}>{ticker}</span>
        {c.name && <span style={{ fontSize: "0.8rem", color: "var(--text-2, var(--muted))" }}>{c.name}</span>}
        {c.ticker_corrected && (
          <span title={`resolved from “${c.input_ticker}”`} style={{ fontSize: "0.64rem", color: "var(--muted)", border: "1px solid var(--border)", borderRadius: 5, padding: "1px 5px" }}>
            ↦ resolved
          </span>
        )}
        <span style={{ flex: 1 }} />
        {/* sizing */}
        {secondOrder ? (
          c.hop && <Tag>{HOP_LABEL[(c.hop || "").toLowerCase()] || c.hop}</Tag>
        ) : (
          <>
            {c.revenue_exposure_pct != null && <Tag tone="accent">{c.revenue_exposure_pct}% of revenue</Tag>}
            {c.purity_band && <Tag>{c.purity_band}</Tag>}
          </>
        )}
        {crowded && <Tag tone="warn">Crowded</Tag>}
        {uncertain && <Tag tone="warn">Verify exposure</Tag>}
      </div>
      {mech && (
        <p style={{ fontSize: "0.8rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5, margin: "8px 0 0" }}>{mech}</p>
      )}
      {c.why_non_obvious && (
        <p style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.5, margin: "6px 0 0", fontStyle: "italic" }}>
          Why overlooked: {c.why_non_obvious}
        </p>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 8 }}>
        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>{fmtMktCap(c.marketcap_m)}{c.sector ? ` · ${c.sector}` : ""}</span>
        <span style={{ flex: 1 }} />
        <span style={{ fontSize: "0.76rem", fontWeight: 600, color: "var(--accent-text, var(--accent, #1A8FD4))" }}>Examine →</span>
      </div>
    </div>
  );
}

function Tag({ children, tone }: { children: React.ReactNode; tone?: "accent" | "warn" }) {
  const map: Record<string, React.CSSProperties> = {
    accent: { color: "var(--accent-text, var(--accent))", background: "var(--accent-bg)", border: "1px solid var(--accent-border)" },
    warn: { color: "var(--tone-warn, #f59e0b)", background: "var(--tone-warn-bg, rgba(245,158,11,0.1))", border: "1px solid var(--tone-warn-border, rgba(245,158,11,0.25))" },
    default: { color: "var(--muted)", background: "transparent", border: "1px solid var(--border)" },
  };
  return (
    <span style={{ fontSize: "0.66rem", fontWeight: 600, letterSpacing: "0.02em", borderRadius: 6, padding: "2px 7px",
      whiteSpace: "nowrap", ...(map[tone || "default"]) }}>
      {children}
    </span>
  );
}
