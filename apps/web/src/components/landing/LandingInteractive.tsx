"use client";

import { Fragment, useEffect, useState } from "react";

function useReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(mq.matches);
    const handler = (e: MediaQueryListEvent) => setReduced(e.matches);
    mq.addEventListener("change", handler);
    return () => mq.removeEventListener("change", handler);
  }, []);
  return reduced;
}

// ─── Demo stock cycling ────────────────────────────────────────────────────

type DemoStock = {
  name: string; ticker: string; price: string;
  verdict: string; verdictColor: "good" | "warn" | "bad"; conviction: number; convictionLabel: string;
  thesis: string;
  signals: { label: string; value: string; positive: boolean | null }[];
  forensics: { label: string; value: string; pass: boolean }[];
  metrics: { label: string; value: string }[];
  targets: { bear: string; base: string; bull: string };
};

const VERDICT_COLORS: Record<string, { bg: string; border: string; text: string }> = {
  good: { bg: "rgba(52,199,89,0.12)", border: "1px solid rgba(52,199,89,0.3)", text: "var(--tone-good)" },
  warn: { bg: "rgba(255,204,0,0.12)", border: "1px solid rgba(255,204,0,0.3)", text: "var(--tone-warn)" },
  bad: { bg: "rgba(255,69,58,0.12)", border: "1px solid rgba(255,69,58,0.3)", text: "var(--tone-bad)" },
};

export function DemoCycler({ stocks }: { stocks: DemoStock[] }) {
  const [demoIdx, setDemoIdx] = useState(0);
  const [demoFade, setDemoFade] = useState(true);
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    if (reducedMotion) return;          // no auto-cycling when reduced motion
    const timer = setInterval(() => {
      setDemoFade(false);
      setTimeout(() => {
        setDemoIdx((i) => (i + 1) % stocks.length);
        setDemoFade(true);
      }, 400);
    }, 5000);
    return () => clearInterval(timer);
  }, [stocks.length, reducedMotion]);

  const demoStock = stocks[demoIdx];
  const vc = VERDICT_COLORS[demoStock.verdictColor] || VERDICT_COLORS.good;
  const convColor = demoStock.conviction >= 65 ? "var(--tone-good)" : demoStock.conviction >= 45 ? "var(--tone-warn)" : "var(--tone-bad)";

  return (
    <>
      {/* Stock ticker pills */}
      <div className="landingDemoPills">
        {stocks.map((s, i) => (
          <button
            key={s.ticker}
            className={`landingDemoPill${i === demoIdx ? " landingDemoPillActive" : ""}`}
            onClick={() => { if (reducedMotion) { setDemoIdx(i); } else { setDemoFade(false); setTimeout(() => { setDemoIdx(i); setDemoFade(true); }, 200); } }}
          >
            {s.ticker}
          </button>
        ))}
      </div>

      <div className="landingDemoCard" style={{ opacity: reducedMotion ? 1 : (demoFade ? 1 : 0), transition: reducedMotion ? "none" : "opacity 0.4s ease" }}>
        {/* Header */}
        <div className="landingDemoHeader">
          <div>
            <div style={{ fontSize: "1.15rem", fontWeight: 700, color: "var(--text)" }}>{demoStock.name}</div>
            <div className="landingDemoTicker">{demoStock.ticker}</div>
          </div>
          <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 12 }}>
            <div className="landingDemoPrice">{demoStock.price}</div>
            <span className="landingDemoVerdictBadge" style={{ background: vc.bg, border: vc.border, color: vc.text }}>
              {demoStock.verdict}
            </span>
          </div>
        </div>

        {/* Conviction bar */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 16 }}>
          <span style={{ fontSize: "0.72rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>Conviction</span>
          <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
            <div style={{ width: `${demoStock.conviction}%`, background: convColor, height: "100%", borderRadius: 6, transition: reducedMotion ? "none" : "width 0.6s ease, background 0.4s ease" }} />
          </div>
          <div style={{ fontSize: "1.1rem", fontWeight: 700, color: convColor, minWidth: 36, textAlign: "right" }}>{demoStock.conviction}</div>
          <div style={{ fontSize: "0.72rem", color: convColor, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase", minWidth: 40 }}>{demoStock.convictionLabel}</div>
        </div>

        {/* Thesis */}
        <p style={{ fontSize: "0.88rem", lineHeight: 1.65, color: "var(--muted)", margin: "0 0 16px", borderLeft: "2px solid var(--accent)", paddingLeft: 12 }}>
          {demoStock.thesis}
        </p>

        {/* Signal rows */}
        <div style={{ marginBottom: 16 }}>
          {demoStock.signals.map((s) => (
            <div key={s.label} className="landingDemoSignalRow">
              <span style={{ color: "var(--muted)" }}>{s.label}</span>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span style={{ color: "var(--text)", fontWeight: 500 }}>{s.value}</span>
                <div
                  className="landingDemoSignalDot"
                  style={{ background: s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--tone-warn)" }}
                />
              </div>
            </div>
          ))}
        </div>

        {/* Forensic badges */}
        <div style={{ display: "flex", gap: 8, marginBottom: 16, flexWrap: "wrap" }}>
          {demoStock.forensics.map((f) => (
            <span key={f.label} className="landingDemoForensicBadge">
              <span style={{ color: f.pass ? "var(--tone-good)" : "var(--tone-warn)", marginRight: 6 }}>{f.pass ? "\u2713" : "\u26A0"}</span> {f.label}: {f.value}
            </span>
          ))}
        </div>

        {/* Metric cells */}
        <div className="landingDemoMetricGrid" style={{ marginBottom: 16 }}>
          {demoStock.metrics.map((m) => (
            <div key={m.label} className="landingDemoMetricCell">
              <div className="landingDemoMetricLabel">{m.label}</div>
              <div className="landingDemoMetricValue">{m.value}</div>
            </div>
          ))}
        </div>

        {/* Price targets */}
        <div className="landingDemoPriceTargets">
          <div className="landingDemoPtItem">
            <div className="landingDemoPtLabel">Bear</div>
            <div className="landingDemoPtValue" style={{ color: "var(--tone-bad)" }}>{demoStock.targets.bear}</div>
          </div>
          <div style={{ width: 1, height: 28, background: "var(--border-soft)" }} />
          <div className="landingDemoPtItem">
            <div className="landingDemoPtLabel">Base</div>
            <div className="landingDemoPtValue" style={{ color: "var(--accent)" }}>{demoStock.targets.base}</div>
          </div>
          <div style={{ width: 1, height: 28, background: "var(--border-soft)" }} />
          <div className="landingDemoPtItem">
            <div className="landingDemoPtLabel">Bull</div>
            <div className="landingDemoPtValue" style={{ color: "var(--tone-good)" }}>{demoStock.targets.bull}</div>
          </div>
        </div>
      </div>
    </>
  );
}

// ─── FAQ Accordion ─────────────────────────────────────────────────────────

export function FaqAccordion({ faqs }: { faqs: { q: string; a: string }[] }) {
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  return (
    <div className="landingFaqList">
      {faqs.map((faq, i) => (
        <button
          key={i}
          className={`landingFaqItem ${openFaq === i ? "landingFaqOpen" : ""}`}
          onClick={() => setOpenFaq(openFaq === i ? null : i)}
        >
          <div className="landingFaqQ">
            <span>{faq.q}</span>
            <span className="landingFaqChevron">{openFaq === i ? "\u2212" : "+"}</span>
          </div>
          {openFaq === i && (
            <div className="landingFaqA">{faq.a}</div>
          )}
        </button>
      ))}
    </div>
  );
}

// ─── Pricing Interactive (toggle + currency) ───────────────────────────────

type LocalePricing = { symbol: string; rate: number; code: string };
type PlanData = {
  id: string; name: string; monthlyPrice: number; annualPrice: number;
  annualMonthly?: number; badge: string | null; desc: string; cta: string;
  ctaHref: string; featured: boolean; comingSoon: boolean;
  features: { text: string; included: boolean; group?: string }[];
};

const _LOCALE_PRICING: Record<string, LocalePricing> = {
  GB: { symbol: "\u00a3", rate: 0.79, code: "GBP" },
  DE: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  FR: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  NL: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  AT: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  BE: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  IE: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  IT: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  ES: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  PT: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
};

const _LOCALE_PRICING_BY_CODE: Record<string, LocalePricing> = {
  EUR: { symbol: "\u20ac", rate: 0.92, code: "EUR" },
  GBP: { symbol: "\u00a3", rate: 0.79, code: "GBP" },
};

const _TZ_COUNTRY: Record<string, string> = {
  "Europe/Amsterdam": "NL", "Europe/Berlin": "DE", "Europe/Paris": "FR",
  "Europe/Brussels": "BE", "Europe/Vienna": "AT", "Europe/Dublin": "IE",
  "Europe/Rome": "IT", "Europe/Madrid": "ES", "Europe/Lisbon": "PT",
  "Europe/London": "GB", "Europe/Zurich": "DE", "Europe/Luxembourg": "BE",
  "Europe/Helsinki": "DE", "Europe/Stockholm": "DE", "Europe/Copenhagen": "DE",
  "Europe/Oslo": "DE", "Europe/Warsaw": "DE", "Europe/Prague": "DE",
};

function _detectLocalePricing(): LocalePricing | null {
  if (typeof navigator === "undefined") return null;
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const tzCountry = _TZ_COUNTRY[tz];
    if (tzCountry && _LOCALE_PRICING[tzCountry]) return _LOCALE_PRICING[tzCountry];
  } catch {}
  const lang = navigator.language || "";
  const cc = lang.split("-")[1]?.toUpperCase();
  if (cc && _LOCALE_PRICING[cc]) return _LOCALE_PRICING[cc];
  const langUpper = lang.split("-")[0]?.toUpperCase();
  const byLang: Record<string, string> = { DE: "DE", FR: "FR", NL: "NL", IT: "IT", ES: "ES", PT: "PT" };
  if (langUpper && byLang[langUpper]) return _LOCALE_PRICING[byLang[langUpper]];
  return null;
}

export function PricingSection({ plans }: { plans: PlanData[] }) {
  const [annual, setAnnual] = useState(true);
  const [localePricing, setLocalePricing] = useState<LocalePricing | null>(null);
  const [currencyOverride, setCurrencyOverride] = useState<string | null>(null);

  useEffect(() => { setLocalePricing(_detectLocalePricing()); }, []);

  const effectivePricing = currencyOverride === "USD" ? null
    : currencyOverride ? (_LOCALE_PRICING_BY_CODE[currencyOverride] ?? localePricing)
    : localePricing;

  return (
    <>
      {/* Billing toggle */}
      <div className="landingToggleRow">
        <span style={{ opacity: annual ? 0.55 : 1 }}>Monthly</span>
        <button
          className={`pricingToggle ${annual ? "pricingToggleOn" : ""}`}
          onClick={() => setAnnual(!annual)}
          aria-label="Toggle annual billing"
        >
          <span className={`pricingToggleThumb ${annual ? "pricingToggleThumbOn" : ""}`} />
        </button>
        <span style={{ opacity: annual ? 1 : 0.55 }}>
          Annual <span style={{ fontSize: "0.75rem", color: "var(--tone-good)", fontWeight: 600, marginLeft: 4 }}>Save up to 35%</span>
        </span>
      </div>

      {/* Plan cards */}
      <div className="landingPricingGrid">
        {plans.map((plan) => {
          const lp = effectivePricing;
          const sym = lp ? lp.symbol : "$";
          const conv = (usd: number) => lp ? Math.round(usd * lp.rate) : usd;
          const displayPrice = annual && plan.annualMonthly ? conv(plan.annualMonthly) : conv(plan.monthlyPrice);

          return (
            <div key={plan.id} className={`pricingCard ${plan.featured ? "pricingCardFeatured" : ""}`}>
              {plan.badge && <div className="pricingFeaturedBadge">{plan.badge}</div>}
              <div className={`pricingPlanName ${plan.featured ? "pricingPlanNameFeatured" : ""}`}>{plan.name}</div>
              <p className="pricingDesc">{plan.desc}</p>
              <div className="pricingPrice">
                {plan.monthlyPrice > 0 ? (
                  <>
                    {annual && plan.annualMonthly && (
                      <span className="pricingStrikethrough">
                        {sym}{conv(plan.monthlyPrice)}
                      </span>
                    )}
                    <span className="pricingCurrency">{sym}</span>
                    <span className="pricingAmount">{displayPrice}</span>
                    <span className="pricingPeriod">/mo</span>
                  </>
                ) : (
                  <>
                    <span className="pricingCurrency">{sym}</span>
                    <span className="pricingAmount">0</span>
                    <span className="pricingPeriod">/mo</span>
                  </>
                )}
              </div>
              <div className="pricingPriceAnnual">
                {plan.monthlyPrice > 0 && annual && plan.annualPrice ? (
                  <>Billed {sym}{conv(plan.annualPrice)}/yr · Save {Math.round((1 - plan.annualPrice / (plan.monthlyPrice * 12)) * 100)}%</>
                ) : plan.monthlyPrice > 0 && !annual && plan.annualMonthly ? (
                  <span style={{ color: "var(--muted)", opacity: 0.7 }}>or {sym}{conv(plan.annualMonthly)}/mo billed annually</span>
                ) : (
                  <span>&nbsp;</span>
                )}
              </div>
              <a href={plan.ctaHref} className={`pricingCta ${plan.featured ? "pricingCtaFeatured" : "pricingCtaSecondary"}`} style={plan.comingSoon ? { opacity: 0.7 } : undefined}>
                {plan.cta}
              </a>
              <div className="pricingDivider" />
              <ul className="pricingFeatureList">
                {plan.features.map((f, i) => (
                  <Fragment key={i}>
                    {f.group && (
                      <li className={`pricingFeatureGroup ${!f.included ? "dim" : ""}`}>{f.group}</li>
                    )}
                    <li className={`pricingFeatureItem ${f.included ? "" : "dim"}`}>
                      {f.included ? (
                        <span className={`pricingCheck ${plan.featured ? "pricingCheckFeatured" : ""}`}>&#10003;</span>
                      ) : (
                        <span className="pricingDash">&ndash;</span>
                      )}
                      {f.text}
                    </li>
                  </Fragment>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
      <div style={{ textAlign: "center", marginTop: 16, fontSize: "0.8rem", color: "var(--muted)", opacity: 0.7, display: "flex", alignItems: "center", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
        <span>{effectivePricing ? `Approximate ${effectivePricing.code} prices.` : "Prices in USD."} Billed in USD via Stripe.</span>
        <span style={{ display: "inline-flex", gap: 2, background: "rgba(255,255,255,0.04)", borderRadius: 6, padding: 2 }}>
          {["USD", "EUR", "GBP"].map(c => {
            const isActive = effectivePricing ? effectivePricing.code === c : c === "USD";
            return (
              <button
                key={c}
                onClick={() => setCurrencyOverride(c)}
                style={{
                  padding: "3px 10px", borderRadius: 4, border: "none",
                  background: isActive ? "rgba(51,136,204,0.2)" : "transparent",
                  color: isActive ? "var(--accent)" : "var(--muted)",
                  fontSize: "0.75rem", fontWeight: isActive ? 600 : 400,
                  cursor: "pointer", transition: "all 0.15s",
                }}
              >
                {c}
              </button>
            );
          })}
        </span>
      </div>
    </>
  );
}

// ─── Hash scroll on mount ──────────────────────────────────────────────────

export function HashScroller() {
  useEffect(() => {
    const hash = window.location.hash.replace("#", "");
    if (hash) {
      const el = document.getElementById(hash);
      if (el) setTimeout(() => el.scrollIntoView({ behavior: "smooth" }), 100);
    }
  }, []);
  return null;
}
