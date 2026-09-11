"use client";

import { Fragment, useEffect, useRef, useState, type RefObject } from "react";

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

// One-shot tick animation on first viewport entry. After the initial animation
// completes, the hook becomes a pass-through (returns targetValue directly).
// Subsequent ticker cycling snaps to the new value during the fade.
function useTickOnFirstView(
  targetValue: number,
  observeRef: RefObject<HTMLElement | null>,
  durationMs = 900,
): number {
  const reduced = useReducedMotion();
  const [current, setCurrent] = useState(reduced ? targetValue : 0);
  const hasAnimated = useRef(reduced);

  // Pass-through after first animation completes (handles ticker cycling).
  useEffect(() => {
    if (hasAnimated.current) setCurrent(targetValue);
  }, [targetValue]);

  useEffect(() => {
    if (reduced) {
      hasAnimated.current = true;
      setCurrent(targetValue);
      return;
    }
    if (hasAnimated.current || !observeRef.current) return;

    const el = observeRef.current;
    const observer = new IntersectionObserver((entries) => {
      const entry = entries[0];
      if (!entry?.isIntersecting || hasAnimated.current) return;
      hasAnimated.current = true;
      observer.disconnect();

      const start = performance.now();
      const startVal = 0;
      const endVal = targetValue;
      const tick = (now: number) => {
        const elapsed = now - start;
        const t = Math.min(elapsed / durationMs, 1);
        const eased = 1 - (1 - t) * (1 - t); // easeOutQuad
        setCurrent(startVal + (endVal - startVal) * eased);
        if (t < 1) requestAnimationFrame(tick);
        else setCurrent(endVal);
      };
      requestAnimationFrame(tick);
    }, { threshold: 0.3 });

    observer.observe(el);
    return () => observer.disconnect();
  }, [reduced, targetValue, observeRef, durationMs]);

  return current;
}

function parsePrice(s: string): { value: number; decimals: number } {
  const cleaned = s.replace(/[^0-9.-]/g, "");
  const value = parseFloat(cleaned) || 0;
  const dotIdx = cleaned.indexOf(".");
  const decimals = dotIdx === -1 ? 0 : cleaned.length - dotIdx - 1;
  return { value, decimals };
}

function fmtPrice(value: number, decimals: number): string {
  return "$" + value.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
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

// Theme-aware tone tokens (light + dark safe) — was raw rgba that broke in light mode.
const VERDICT_COLORS: Record<string, { bg: string; border: string; text: string }> = {
  good: { bg: "var(--tone-good-bg)", border: "1px solid var(--tone-good-border)", text: "var(--tone-good)" },
  warn: { bg: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn-border)", text: "var(--tone-warn)" },
  bad: { bg: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad-border)", text: "var(--tone-bad)" },
};

export function DemoCycler({ stocks }: { stocks: DemoStock[] }) {
  const [demoIdx, setDemoIdx] = useState(0);
  const [demoFade, setDemoFade] = useState(true);
  const reducedMotion = useReducedMotion();
  const cardRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (reducedMotion) return;          // no auto-cycling when reduced motion
    const timer = setInterval(() => {
      setDemoFade(false);
      setTimeout(() => {
        setDemoIdx((i) => (i + 1) % stocks.length);
        setDemoFade(true);
      }, 400);
    }, 7000);
    return () => clearInterval(timer);
  }, [stocks.length, reducedMotion]);

  const demoStock = stocks[demoIdx];
  const vc = VERDICT_COLORS[demoStock.verdictColor] || VERDICT_COLORS.good;
  const convColor = demoStock.conviction >= 65 ? "var(--tone-good)" : demoStock.conviction >= 45 ? "var(--tone-warn)" : "var(--tone-bad)";

  // Phase 7.54 — one-shot tick animation on first viewport entry. Each animated
  // value snaps to the new ticker's value during the fade transition once the
  // initial animation completes.
  const priceParsed = parsePrice(demoStock.price);
  const animPrice = useTickOnFirstView(priceParsed.value, cardRef);
  const animConviction = useTickOnFirstView(demoStock.conviction, cardRef);
  const bearParsed = parsePrice(demoStock.targets.bear);
  const baseParsed = parsePrice(demoStock.targets.base);
  const bullParsed = parsePrice(demoStock.targets.bull);
  const animBear = useTickOnFirstView(bearParsed.value, cardRef);
  const animBase = useTickOnFirstView(baseParsed.value, cardRef);
  const animBull = useTickOnFirstView(bullParsed.value, cardRef);

  // Phase 7.49-followup — render the demo card FIRST and the ticker
  // pills BELOW it. This keeps the card's top edge aligned with the
  // adjacent column's first tile when the section is laid out as a
  // 2-column grid; the pills act as a switcher footer rather than a
  // header label.
  const pills = (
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
  );

  return (
    <>
      <div ref={cardRef} className="landingDemoCard" style={{ opacity: reducedMotion ? 1 : (demoFade ? 1 : 0), transition: reducedMotion ? "none" : "opacity 0.4s ease" }}>
        {/* Header */}
        <div className="landingDemoHeader">
          <div>
            <div className="rd-display" style={{ fontSize: "1.15rem", fontWeight: 700, color: "var(--text)" }}>{demoStock.name}</div>
            <div className="landingDemoTicker">{demoStock.ticker}</div>
          </div>
          <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 12 }}>
            <div className="landingDemoPrice rd-num">{fmtPrice(animPrice, priceParsed.decimals)}</div>
            <span className="landingDemoVerdictBadge" style={{ background: vc.bg, border: vc.border, color: vc.text }}>
              {demoStock.verdict}
            </span>
          </div>
        </div>

        {/* Conviction bar */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 16 }}>
          <span className="rd-sechead" style={{ fontSize: "0.72rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>Conviction</span>
          <div style={{ flex: 1, background: "var(--border)", borderRadius: 6, height: 8, overflow: "hidden" }}>
            <div style={{ width: `${animConviction}%`, background: convColor, height: "100%", borderRadius: 6, transition: reducedMotion ? "none" : "width 0.6s ease, background 0.4s ease" }} />
          </div>
          <div className="rd-num" style={{ fontSize: "1.1rem", fontWeight: 700, color: convColor, minWidth: 36, textAlign: "right" }}>{Math.round(animConviction)}</div>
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
              <div className="landingDemoMetricValue rd-num">{m.value}</div>
            </div>
          ))}
        </div>

        {/* Price targets */}
        <div className="landingDemoPriceTargets">
          <div className="landingDemoPtItem">
            <div className="landingDemoPtLabel">Bear</div>
            <div className="landingDemoPtValue rd-num" style={{ color: "var(--tone-bad)" }}>{fmtPrice(animBear, bearParsed.decimals)}</div>
          </div>
          <div style={{ width: 1, height: 28, background: "var(--border-soft)" }} />
          <div className="landingDemoPtItem">
            <div className="landingDemoPtLabel">Base</div>
            <div className="landingDemoPtValue rd-num" style={{ color: "var(--accent)" }}>{fmtPrice(animBase, baseParsed.decimals)}</div>
          </div>
          <div style={{ width: 1, height: 28, background: "var(--border-soft)" }} />
          <div className="landingDemoPtItem">
            <div className="landingDemoPtLabel">Bull</div>
            <div className="landingDemoPtValue rd-num" style={{ color: "var(--tone-good)" }}>{fmtPrice(animBull, bullParsed.decimals)}</div>
          </div>
        </div>
      </div>

      {/* Phase 7.49-followup — pills moved below the card so the LHS
          card body and the RHS first-tile row start at the same y. */}
      {pills}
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
          {/* Always in the DOM (SSR-visible to crawlers / answer engines);
              toggled via `hidden`, not conditional mount. */}
          <div className="landingFaqA" hidden={openFaq !== i}>{faq.a}</div>
        </button>
      ))}
    </div>
  );
}

// ─── Pricing Interactive (toggle + currency) ───────────────────────────────

type PlanData = {
  id: string; name: string; monthlyPrice: number; annualPrice: number;
  annualMonthly?: number; badge: string | null; desc: string; cta: string;
  ctaHref: string; featured: boolean; comingSoon: boolean;
  features: { text: string; included: boolean; group?: string }[];
};

// USD-only pricing — keep it simple for launch

export function PricingSection({ plans }: { plans: PlanData[] }) {
  const [annual, setAnnual] = useState(true);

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
          const displayPrice = annual && plan.annualMonthly ? plan.annualMonthly : plan.monthlyPrice;

          return (
            <div key={plan.id} className={`pricingCard ${plan.featured ? "pricingCardFeatured" : ""}`}>
              <div className={`pricingPlanName ${plan.featured ? "pricingPlanNameFeatured" : ""}`}>
                {plan.badge && <div className="pricingFeaturedBadge">{plan.badge}</div>}
                {plan.name}
              </div>
              <p className="pricingDesc">{plan.desc}</p>
              <div className="pricingPriceWrap">
                {plan.comingSoon ? (
                  <div className="pricingPrice">
                    <span className="pricingCurrency">&nbsp;</span>
                    <span className="pricingAmount">&nbsp;</span>
                  </div>
                ) : (
                  <div className="pricingPrice">
                    {plan.monthlyPrice > 0 ? (
                      <>
                        {annual && plan.annualMonthly && (
                          <span className="pricingStrikethrough">
                            ${plan.monthlyPrice}
                          </span>
                        )}
                        <span className="pricingCurrency">$</span>
                        <span className="pricingAmount">{displayPrice}</span>
                        <span className="pricingPeriod">/mo</span>
                      </>
                    ) : (
                      <>
                        <span className="pricingCurrency">$</span>
                        <span className="pricingAmount">0</span>
                        <span className="pricingPeriod">/mo</span>
                      </>
                    )}
                  </div>
                )}
                <div className="pricingPriceAnnual">
                  {!plan.comingSoon && plan.monthlyPrice > 0 && annual && plan.annualPrice ? (
                    <>Billed ${plan.annualPrice}/yr · Save {Math.round((1 - plan.annualPrice / (plan.monthlyPrice * 12)) * 100)}%</>
                  ) : !plan.comingSoon && plan.monthlyPrice > 0 && !annual && plan.annualMonthly ? (
                    <span style={{ color: "var(--muted)", opacity: 0.7 }}>or ${plan.annualMonthly}/mo billed annually</span>
                  ) : (
                    <span>&nbsp;</span>
                  )}
                </div>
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
      <div style={{ textAlign: "center", marginTop: 16, fontSize: "0.8rem", color: "var(--muted)", opacity: 0.7 }}>
        Prices in USD. Billed via Stripe.
      </div>
    </>
  );
}

// ─── Mobile menu toggle ──────────────────────────────────────────────────

export function MobileMenuToggle() {
  const [open, setOpen] = useState(false);

  return (
    <>
      <button
        className="landingMobileMenuBtn"
        onClick={() => setOpen(!open)}
        aria-label="Toggle menu"
      >
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          {open ? (
            <><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></>
          ) : (
            <><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></>
          )}
        </svg>
      </button>
      {open && (
        <div className="landingMobileMenu" onClick={() => setOpen(false)}>
          <a href="/methodology">Methodology</a>
          <a href="/blog">Blog</a>
          <a href="#faq">FAQ</a>
          <a href="/login">Sign in</a>
          <a href="/contact">Get in touch</a>
          <a href="/demo" className="landingNavCta" style={{ marginTop: 8, textAlign: "center" }}>See it live</a>
        </div>
      )}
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


/* ── The hero's live driver table ──────────────────────────────────────
   One name, three drivers, the You column editable. Typing a rate reprices
   on an illustrative sensitivity (so much value per point on each driver)
   so a visitor sees the shape of the product before any signup: the price
   needs a number, the evidence leans a way, and the read is theirs to make.
   The figures are the demo's and say so beneath. */
/** The driver ids in the live NVDA structure, so a typed rate lands in the
 *  same row of the real table. */
const HERO_DRIVER_IDS: Record<string, string> = {
  "Data Center revenue": "data_center_revenue_growth",
  "Gaming revenue": "gaming_revenue_growth",
  "GAAP gross margin": "gaap_gross_margin",
};
const HERO_ROWS = [
  { driver: "Data Center revenue", printed: "+117%", trend: 40, needs: "+24%", lean: "higher", claimsFor: 14, claimsAgainst: 9, unit: "%", perPoint: 0.019 },
  { driver: "Gaming revenue", printed: "+41%", trend: 40, needs: "can't reach it alone", lean: "higher", claimsFor: 2, claimsAgainst: 0, unit: "%", perPoint: 0.0035 },
  { driver: "GAAP gross margin", printed: "75.0%", trend: 75, needs: "can't reach it alone", lean: "lower", claimsFor: 1, claimsAgainst: 4, unit: "%", perPoint: 0.024 },
];
const HERO_AT_TREND = 344;
const HERO_TODAY = 230;

export function HeroDriverPlay() {
  const [you, setYou] = useState<Record<string, string>>({});
  const parsed = HERO_ROWS.map((r) => {
    const raw = (you[r.driver] ?? "").replace("%", "").trim();
    const v = raw === "" ? null : Number(raw);
    return { r, v: v !== null && Number.isFinite(v) ? v : null };
  });
  const touched = parsed.some((x) => x.v !== null);
  const value = Math.round(HERO_AT_TREND * (1 + parsed.reduce((acc, { r, v }) => acc + (v === null ? 0 : r.perPoint * (v - r.trend)), 0)));
  const vsToday = Math.round(((value - HERO_TODAY) / HERO_TODAY) * 100);
  // Carry the typed rates into the demo's You column (fractions, keyed by the
  // live driver ids); the consultation page reads the key once on arrival.
  const carry = () => {
    try {
      const values: Record<string, number> = {};
      for (const { r, v } of parsed) if (v !== null) values[HERO_DRIVER_IDS[r.driver]] = v / 100;
      sessionStorage.setItem("dawo_demo_you", JSON.stringify({ symbol: "NVDA", values }));
    } catch { /* ignore */ }
  };
  return (
    <div className="landingProofCard">
      <div className="landingProofLabel">NVDA · what does the price need to be true?</div>
      <p className="landingProofLead">
        For today&apos;s price to be right, every growth driver has to run <b>−6.1%</b> a year against its own trend.
      </p>
      <table className="landingStressTable" aria-label="driver table">
        <thead>
          <tr><th>Driver</th><th className="num">Last printed</th><th className="num">Trend</th><th className="num">Price needs</th><th>Evidence</th><th>You</th></tr>
        </thead>
        <tbody>
          {HERO_ROWS.map((r) => (
            <tr key={r.driver}>
              <td style={{ fontWeight: 500 }}>{r.driver}</td>
              <td className="rd-num">{r.printed}</td>
              <td className="rd-num">{r.trend === 75 ? "75.0%" : `+${r.trend}%`}</td>
              <td className="rd-num" style={{ color: r.needs.startsWith("+") ? "var(--accent-text)" : "var(--muted)", fontWeight: r.needs.startsWith("+") ? 600 : 400 }}>{r.needs}</td>
              <td>
                {/* The evidence is a count of claims for and against, so it is drawn as
                    one: a two-segment bar on a shared scale, the lean in colour, the
                    counts in words beside it. */}
                <span className="landingEv" style={{ color: r.lean === "higher" ? "var(--tone-good)" : "var(--tone-bad)" }}>
                  <span className="landingEvBar" aria-hidden>
                    <i className="landingEvFor" style={{ flex: r.claimsFor }} />
                    <i className="landingEvAgainst" style={{ flex: r.claimsAgainst }} />
                  </span>
                  <span className="landingEvText">
                    {r.lean === "higher" ? "↑ higher" : "↓ lower"} · <span className="rd-num">{r.claimsFor}</span> for{r.claimsAgainst ? <>, <span className="rd-num">{r.claimsAgainst}</span> against</> : null}
                  </span>
                </span>
              </td>
              <td>
                <input
                  aria-label={`your rate for ${r.driver}`}
                  className="rd-num landingHeroYou"
                  inputMode="decimal"
                  placeholder={r.trend === 75 ? "75.0%" : `+${r.trend}%`}
                  value={you[r.driver] ?? ""}
                  onChange={(e) => setYou((s) => ({ ...s, [r.driver]: e.target.value }))}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="landingProofNote" aria-live="polite">
        {touched ? (
          <>
            At your rates the model prices <b className="rd-num" style={{ color: "var(--text)" }}>${value}</b>, {vsToday >= 0 ? "above" : "below"} today&apos;s ${HERO_TODAY} by {Math.abs(vsToday)}%. The rest stayed at trend. Whether that is a hold is yours to say — <a href="/demo" onClick={carry} style={{ color: "var(--accent-text)" }}>record it in the demo</a>.
          </>
        ) : (
          <>Type your own rate for any driver and the model reprices on it; the rest stay at trend. At trend it prices ${HERO_AT_TREND} against today&apos;s ${HERO_TODAY}.</>
        )}
      </p>
    </div>
  );
}
