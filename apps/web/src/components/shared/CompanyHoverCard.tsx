"use client";

/**
 * CompanyHoverCard — a hover/tap explainer that introduces a company.
 *
 * Wraps a trigger (typically a ticker symbol) and, on hover (desktop) or tap
 * (mobile), shows a small popover with a plain-English business description
 * plus sector / industry / market-cap chips. Built on the same interaction
 * pattern as the Jargon glossary tooltip (delayed close + invisible bridge so
 * the popover doesn't flicker shut when the cursor crosses the gap).
 *
 * The company description is lazy-fetched from /engines/company-profile on
 * first open and cached module-wide, so repeated hovers cost nothing. While the
 * description loads — or if it's unavailable — the card falls back to whatever
 * metadata the caller already has (name / sector / industry / market cap).
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import { getCompanyProfile } from "@/lib/client";
import type { CompanyProfile } from "@/lib/types";

type Fallback = {
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  market_cap?: number | null;
};

// Module-level caches so we fetch each symbol at most once per session.
// Exported so other surfaces (e.g. the symbol page's CompanyDescription
// section) share the SAME fetch + cache as the hover card — one network call
// per symbol, not one per consumer.
export const _cache = new Map<string, CompanyProfile | null>();
const _inflight = new Map<string, Promise<CompanyProfile | null>>();

export function loadProfile(symbol: string): Promise<CompanyProfile | null> {
  const key = symbol.toUpperCase();
  if (_cache.has(key)) return Promise.resolve(_cache.get(key)!);
  if (_inflight.has(key)) return _inflight.get(key)!;
  const p = getCompanyProfile(key)
    .then((res) => {
      _cache.set(key, res);
      return res;
    })
    .catch(() => {
      _cache.set(key, null);
      return null;
    })
    .finally(() => {
      _inflight.delete(key);
    });
  _inflight.set(key, p);
  return p;
}

export function fmtMarketCap(v?: number | null): string | null {
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return null;
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}

type Props = {
  symbol: string;
  fallback?: Fallback;
  children: React.ReactNode;
};

export function CompanyHoverCard({ symbol, fallback, children }: Props) {
  const [open, setOpen] = useState(false);
  const [profile, setProfile] = useState<CompanyProfile | null>(
    _cache.get(symbol.toUpperCase()) ?? null,
  );
  const [loading, setLoading] = useState(false);
  const [isMobile, setIsMobile] = useState(false);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    try {
      const mq = window.matchMedia("(max-width: 640px)");
      const update = () => setIsMobile(mq.matches);
      update();
      mq.addEventListener?.("change", update);
      return () => mq.removeEventListener?.("change", update);
    } catch {
      return undefined;
    }
  }, []);

  const ensureLoaded = useCallback(() => {
    const key = symbol.toUpperCase();
    if (_cache.has(key)) {
      setProfile(_cache.get(key)!);
      return;
    }
    setLoading(true);
    loadProfile(key)
      .then((res) => setProfile(res))
      .finally(() => setLoading(false));
  }, [symbol]);

  const show = useCallback(() => {
    if (closeTimer.current) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
    setOpen(true);
    ensureLoaded();
  }, [ensureLoaded]);

  const scheduleClose = useCallback(() => {
    if (closeTimer.current) clearTimeout(closeTimer.current);
    closeTimer.current = setTimeout(() => setOpen(false), 160);
  }, []);

  // Tap-outside dismissal on mobile.
  useEffect(() => {
    if (!open || !isMobile) return;
    const onDocClick = () => setOpen(false);
    document.addEventListener("click", onDocClick);
    return () => document.removeEventListener("click", onDocClick);
  }, [open, isMobile]);

  const name = profile?.name || fallback?.name || symbol.toUpperCase();
  const description = profile?.description || null;
  const sector = profile?.sector || fallback?.sector || null;
  const industry = profile?.industry || fallback?.industry || null;
  const marketCap = fmtMarketCap(profile?.market_cap ?? fallback?.market_cap);
  const chips = [sector, industry, marketCap].filter(Boolean) as string[];

  return (
    <span
      style={{ position: "relative", display: "inline-flex" }}
      onMouseEnter={() => { if (!isMobile) show(); }}
      onMouseLeave={() => { if (!isMobile) scheduleClose(); }}
    >
      <span
        role="button"
        tabIndex={0}
        aria-label={`About ${name}`}
        onClick={(e) => {
          if (isMobile) {
            // On touch, the symbol toggles the explainer instead of
            // navigating — the card has a dedicated "Research →" affordance.
            e.stopPropagation();
            e.preventDefault();
            open ? setOpen(false) : show();
          }
        }}
        onFocus={() => show()}
        onBlur={() => scheduleClose()}
        style={{ display: "inline-flex", cursor: "pointer" }}
      >
        {children}
      </span>

      {open && (
        <span
          role="tooltip"
          onMouseEnter={show}
          onMouseLeave={scheduleClose}
          onClick={(e) => e.stopPropagation()}
          style={{
            position: "absolute",
            top: "calc(100% + 8px)",
            left: 0,
            zIndex: 200,
            width: 300,
            maxWidth: "calc(100vw - 32px)",
            padding: "12px 14px",
            background: "var(--surface, var(--card2))",
            border: "1px solid var(--border)",
            borderRadius: 8,
            boxShadow: "0 10px 30px var(--scrim, rgba(0,0,0,0.45))",
            fontWeight: 400,
            textAlign: "left",
            cursor: "default",
            whiteSpace: "normal",
          }}
        >
          {/* Invisible bridge so the cursor can cross the gap without closing. */}
          <span
            aria-hidden
            style={{ position: "absolute", top: -8, left: 0, right: 0, height: 8 }}
          />
          <div style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)", marginBottom: 4 }}>
            {name}
          </div>
          {description ? (
            <div
              style={{
                fontSize: "0.76rem",
                lineHeight: 1.5,
                color: "var(--text-2, var(--muted))",
                display: "-webkit-box",
                WebkitLineClamp: 5,
                WebkitBoxOrient: "vertical",
                overflow: "hidden",
              }}
            >
              {description}
            </div>
          ) : (
            <div style={{ fontSize: "0.76rem", lineHeight: 1.5, color: "var(--muted)" }}>
              {loading ? "Loading company overview…" : "No company overview available yet."}
            </div>
          )}
          {chips.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 10 }}>
              {chips.map((c) => (
                <span
                  key={c}
                  style={{
                    fontSize: "0.66rem",
                    fontWeight: 600,
                    color: "var(--muted)",
                    background: "var(--bg-inset)",
                    border: "1px solid var(--border-soft, var(--border))",
                    borderRadius: 5,
                    padding: "2px 7px",
                  }}
                >
                  {c}
                </span>
              ))}
            </div>
          )}
        </span>
      )}
    </span>
  );
}

export default CompanyHoverCard;
