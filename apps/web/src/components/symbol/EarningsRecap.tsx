"use client";

/**
 * EarningsRecap — earnings-season mode: the most recent earnings print paired
 * with Dawo's PRE-earnings call ("how did it do, and was Dawo right going in?").
 * Self-fetches GET /engines/earnings/recap/{symbol}; renders nothing until there
 * is a recent report (≈ one quarter). Pairs with the conviction timeline.
 */
import { useEffect, useState } from "react";
import { getEarningsRecap, type EarningsRecap as Recap } from "@/lib/client";
import { Section } from "./system/Section";
import { TYPE, SPACE, tone, type Tone } from "./system/tokens";

function dirTone(dir: string | null): Tone {
  if (dir === "beat") return "good";
  if (dir === "miss") return "bad";
  return "caution";
}
const DIR_LABEL: Record<string, string> = { beat: "Beat", miss: "Missed", in_line: "In line" };

function viewTone(view: string | null): Tone {
  const v = (view || "").toUpperCase();
  if (v === "POSITIVE") return "good";
  if (v === "NEGATIVE") return "bad";
  return "caution";
}

function fmtDate(d: string): string {
  try {
    const dt = new Date(d.includes("T") ? d : d + "T00:00:00Z");
    if (Number.isNaN(dt.getTime())) return d;
    return dt.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  } catch { return d; }
}

export function EarningsRecap({ symbol }: { symbol: string }) {
  const [recap, setRecap] = useState<Recap | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    getEarningsRecap(symbol)
      .then((res) => { if (alive) setRecap(res?.recap || null); })
      .catch(() => { if (alive) setRecap(null); })
      .finally(() => { if (alive) setLoaded(true); });
    return () => { alive = false; };
  }, [symbol]);

  if (!loaded || !recap) return null;

  const dt = dirTone(recap.surprise_dir);
  const dirLabel = DIR_LABEL[recap.surprise_dir || ""] || (recap.surprise_dir || "Reported");
  const sp = recap.surprise_pct;

  return (
    <Section
      title="Last earnings — and Dawo's call going in"
      subtitle="How the most recent print landed, what Dawo's view was beforehand, and whether it shifted."
      collapsible
    >
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
        {/* The print */}
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span style={{ ...TYPE.bodyStrong, color: tone(dt) }}>{dirLabel}</span>
          {typeof sp === "number" && Number.isFinite(sp) && (
            <span style={{ ...TYPE.body, ...TYPE.numeric, color: tone(dt) }}>
              {sp >= 0 ? "+" : ""}{sp.toFixed(1)}% vs estimate
            </span>
          )}
          {typeof recap.actual_eps === "number" && (
            <span style={{ ...TYPE.caption, ...TYPE.numeric, color: "var(--muted)" }}>
              EPS {recap.actual_eps.toFixed(2)}{typeof recap.estimated_eps === "number" ? ` vs ${recap.estimated_eps.toFixed(2)} est` : ""}
            </span>
          )}
          <span style={{ ...TYPE.caption, color: "var(--muted)", marginLeft: "auto" }}>{fmtDate(recap.reported_at)}</span>
        </div>

        {/* Dawo's pre-earnings call + whether it moved */}
        {recap.pre_view && (
          <div style={{ ...TYPE.body, color: "var(--text-2)" }}>
            Going in, Dawo was{" "}
            <span style={{ color: tone(viewTone(recap.pre_view)), fontWeight: 600 }}>{recap.pre_view}</span>
            {typeof recap.pre_conviction === "number" ? ` (${recap.pre_conviction} conviction)` : ""}
            {recap.view_changed && recap.now_view ? (
              <> — now <span style={{ color: tone(viewTone(recap.now_view)), fontWeight: 600 }}>{recap.now_view}</span>
                {typeof recap.now_conviction === "number" ? ` (${recap.now_conviction})` : ""} after the print.</>
            ) : (
              <> — the view held after the print.</>
            )}
          </div>
        )}

        {/* Guidance credibility */}
        {recap.guidance_band && recap.guidance_band !== "INSUFFICIENT" && (
          <div style={{ ...TYPE.caption, color: "var(--muted)" }}>
            Guidance track record:{" "}
            <span style={{ color: recap.guidance_band === "HIGH" ? tone("good") : recap.guidance_band === "LOW" ? tone("bad") : tone("caution") }}>
              {recap.guidance_band.toLowerCase()}
            </span>
            {recap.guidance_streak ? ` · ${recap.guidance_streak}` : ""}
          </div>
        )}
      </div>
    </Section>
  );
}
