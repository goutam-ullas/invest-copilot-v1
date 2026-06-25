"use client";

/**
 * PolicyStanceCard — recency-weighted hawkish/dovish gauge per region
 * from BIS-classified central-bank speeches (Phase 4 of the news/macro
 * plan). Leading signal: tone shifts typically precede rate-path
 * repricing by 1-3 weeks.
 *
 * Compact card with a row per region (US/EU/GB/JP/CN) showing:
 *   - Region flag + central bank label (Fed/ECB/BoE/BoJ/PBoC)
 *   - Hawkish/dovish bar (centered at 0) with score
 *   - Speech count over the lookback window
 *   - Most-recent speech headline as one-line tooltip
 *
 * Empty state: hides entirely when no classified statements yet.
 */

import React, { useEffect, useState } from "react";
import { fetchPolicyStance } from "@/lib/client";
import type { PolicyStanceSnapshot, PolicyStanceRow } from "@/lib/types";
import { CardHeader } from "./_internal/CardHeader";
import { formatAsof } from "./_internal/formatAsof";
import { FONT, SPACE, RADIUS, BORDER, TONE } from "./_tokens";
import { useIsMobile } from "@/lib/useIsMobile";

type RegionKey = "US" | "EU" | "GB" | "JP" | "CN";

const REGION_ORDER: RegionKey[] = ["US", "EU", "GB", "JP", "CN"];
const REGION_FLAG: Record<RegionKey, string> = {
  US: "🇺🇸",
  EU: "🇪🇺",
  GB: "🇬🇧",
  JP: "🇯🇵",
  CN: "🇨🇳",
};
const CB_LABEL: Record<RegionKey, string> = {
  US: "Fed",
  EU: "ECB",
  GB: "BoE",
  JP: "BoJ",
  CN: "PBoC",
};

function stanceLabel(score: number | null): { label: string; fg: string } {
  if (score == null) return { label: "no data", fg: "var(--muted)" };
  if (score >= 0.25) return { label: "hawkish", fg: TONE.bear };
  if (score <= -0.25) return { label: "dovish", fg: TONE.bull };
  return { label: "neutral", fg: "var(--muted)" };
}

function StanceBar({ score }: { score: number | null }) {
  // Center bar showing position on the -1..+1 hawkish/dovish axis.
  const s = score == null ? 0 : Math.max(-1, Math.min(1, score));
  // 0..100 percent from -1..+1.
  const pos = (s + 1) * 50;
  const isHawkish = s > 0;
  return (
    <div
      style={{
        position: "relative",
        height: 16,
        background: "var(--bg-inset)",
        borderRadius: 8,
        overflow: "hidden",
      }}
      title={score == null ? "No data" : `Score: ${score.toFixed(2)}`}
    >
      {/* Center marker */}
      <div
        style={{
          position: "absolute",
          left: "50%",
          top: 0,
          bottom: 0,
          width: 1,
          background: "var(--bg-inset)",
        }}
      />
      {score != null && (
        <div
          style={{
            position: "absolute",
            left: isHawkish ? "50%" : `${pos}%`,
            width: isHawkish ? `${pos - 50}%` : `${50 - pos}%`,
            top: 2,
            bottom: 2,
            background: isHawkish
              ? "rgba(248,113,113,0.55)"
              : "rgba(74,222,128,0.55)",
            borderRadius: RADIUS.badge,
          }}
        />
      )}
    </div>
  );
}

export function PolicyStanceCard() {
  const [snapshot, setSnapshot] = useState<PolicyStanceSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const isMobile = useIsMobile();

  useEffect(() => {
    let cancelled = false;
    fetchPolicyStance(undefined, 30, 40)
      .then((s) => {
        if (cancelled) return;
        setSnapshot(s);
      })
      .catch(() => {
        if (cancelled) return;
        setSnapshot(null);
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading || !snapshot || Object.keys(snapshot.aggregate_by_region).length === 0) {
    return null; // hide quietly while warming up
  }

  // Build a region → most-recent-row lookup for the headline tooltip.
  const latestByRegion: Partial<Record<RegionKey, PolicyStanceRow>> = {};
  for (const r of snapshot.rows || []) {
    const reg = r.region as RegionKey;
    if (!REGION_ORDER.includes(reg)) continue;
    if (!latestByRegion[reg]) latestByRegion[reg] = r;
  }

  // Skip the card entirely if every region's aggregate has zero speeches.
  const hasAny = REGION_ORDER.some(
    (reg) => (snapshot.aggregate_by_region[reg]?.n_statements || 0) > 0,
  );
  if (!hasAny) return null;

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: BORDER.card,
        borderRadius: RADIUS.card,
        padding: SPACE.cardPad,
        display: "flex",
        flexDirection: "column",
        gap: 12,
        // Shrink below content min-width inside MacroResearchPanel's
        // mobile "1fr" grid so the sibling matrix can't push this card
        // (and the page) past a 375px viewport.
        minWidth: 0,
      }}
    >
      <CardHeader
        title="Central-bank policy stance · 30d"
        jargonTerm="policy_stance"
        right={formatAsof(snapshot.asof) || undefined}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {REGION_ORDER.map((reg) => {
          const a = snapshot.aggregate_by_region[reg];
          const score = a?.score ?? null;
          const n = a?.n_statements ?? 0;
          const tone = stanceLabel(score);
          const latest = latestByRegion[reg];
          return (
            <div
              key={reg}
              style={{
                display: "grid",
                gridTemplateColumns: isMobile ? "1fr" : "100px 1fr 130px",
                alignItems: "center",
                gap: isMobile ? 6 : 12,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                  fontSize: FONT.base,
                  color: "var(--text)",
                  fontWeight: 500,
                }}
                title={latest?.title || `${CB_LABEL[reg]} — no statements in last 30d`}
              >
                <span style={{ fontSize: "1rem" }}>{REGION_FLAG[reg]}</span>
                <span>{CB_LABEL[reg]}</span>
              </div>
              <StanceBar score={score} />
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "flex-end",
                  gap: 8,
                  fontSize: FONT.sm,
                }}
              >
                <span
                  className="rd-num"
                  style={{
                    fontWeight: 700,
                    color: tone.fg,
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {score == null ? "—" : score.toFixed(2)}
                </span>
                <span style={{ color: "var(--muted)", fontSize: FONT.xs }}>
                  {tone.label}
                </span>
                <span className="rd-num" style={{ color: "var(--muted)", fontSize: FONT.xs }}>
                  · {n} speech{n === 1 ? "" : "es"}
                </span>
              </div>
            </div>
          );
        })}
      </div>
      <div
        style={{
          fontSize: FONT.xs,
          color: "var(--muted)",
          lineHeight: 1.5,
        }}
      >
        Hawkish (red) = rate hikes, restrictive policy; dovish (green) = rate cuts, accommodation.
        Leading signal: tone shifts typically precede rate-path repricing by 1-3 weeks.
      </div>
    </div>
  );
}
