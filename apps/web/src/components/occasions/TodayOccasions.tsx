"use client";

/**
 * The lead block on Today: at most three occasions, or nothing.
 *
 * "Nothing needs you today" is a first-class state, not an empty one. The
 * advisor who does not call is doing their job, and a surface that must always
 * find something to say is how a watch surface becomes a ticker.
 *
 * The cap is enforced server-side; this renders whatever it is given and does
 * not paginate, because a "show more" would quietly undo the cap.
 */

import { useCallback, useEffect, useState } from "react";
import { getOccasions, type Occasion, type TriageCheck } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import { OccasionCard } from "./OccasionCard";

export type TodayOccasionsProps = {
  onOpen?: (symbol: string, section?: string) => void;
  onAsk?: (symbol: string, prompt: string) => void;
  /** Per-symbol question, generated from the case layer's named drivers. */
  questionFor?: (symbol: string) => string | null;
  /** Per-symbol "what the price now assumes" line. */
  priceLineFor?: (symbol: string) => string | null;
};

export function TodayOccasions({
  onOpen, onAsk, questionFor, priceLineFor,
}: TodayOccasionsProps) {
  const [items, setItems] = useState<Occasion[] | null>(null);
  // The audit. An all-clear that examined nothing is not an all-clear, and to
  // a reader the two are the same sentence unless we print what was checked.
  const [checked, setChecked] = useState<TriageCheck[]>([]);
  const [examinedNothing, setExaminedNothing] = useState(false);

  useEffect(() => {
    let live = true;
    getOccasions().then((r) => {
      if (!live) return;
      const list = r?.occasions ?? [];
      setItems(list);
      setChecked(r?.checked ?? []);
      setExaminedNothing(!!r?.nothing_examined);
      // Surfacing is a signal in its own right: it is the denominator of
      // return-on-trigger, and without it an unopened card is indistinguishable
      // from a card that was never shown.
      list.forEach((o) =>
        trackEvent("occasion_surfaced", {
          symbol: o.symbol, kind: o.kind, exposure_pct: o.exposure_pct ?? null,
        }),
      );
    });
    return () => { live = false; };
  }, []);

  const onResolved = useCallback((id: number | string) => {
    setItems((prev) => (prev ?? []).filter((o) => o.id !== id));
  }, []);

  if (items === null) return null;

  if (items.length === 0) {
    const ran = checked.filter((c) => c.ran);
    return (
      <section
        style={{
          border: "1px solid var(--border)", background: "var(--card)",
          borderRadius: 12, padding: "20px 22px", marginBottom: 16,
        }}
        aria-label={examinedNothing ? "Nothing was checked" : "Nothing needs you today"}
      >
        <div style={{
          fontSize: 10.5, letterSpacing: "0.09em", textTransform: "uppercase",
          color: "var(--muted)", fontWeight: 700, marginBottom: 8,
        }}>
          Today
        </div>
        {examinedNothing ? (
          <>
            {/* NOT an all-clear. A screen that says nothing needs you because
                it looked at nothing has told a lie with a reassuring face, and
                the reader cannot tell the two apart. */}
            <p style={{ fontSize: 16, color: "var(--text)", margin: "0 0 4px" }}>
              We couldn&apos;t check your holdings just now.
            </p>
            <p style={{ fontSize: 13.5, color: "var(--muted)", margin: 0, lineHeight: 1.55 }}>
              This is not an all-clear — it means the checks did not run. Try
              again shortly.
            </p>
          </>
        ) : (
          <>
            <p style={{ fontSize: 16, color: "var(--text)", margin: "0 0 4px" }}>
              Nothing needs you today.
            </p>
            <p style={{ fontSize: 13.5, color: "var(--muted)", margin: 0, lineHeight: 1.55 }}>
              Checked:{" "}
              {ran.length
                ? ran.map((c) => c.detail || c.name.replace(/_/g, " ")).join(" · ")
                : "nothing"}
              .
            </p>
          </>
        )}
      </section>
    );
  }

  return (
    <section aria-label="Today" style={{ marginBottom: 16 }}>
      <div style={{
        fontSize: 10.5, letterSpacing: "0.09em", textTransform: "uppercase",
        color: "var(--muted)", fontWeight: 700, marginBottom: 10,
      }}>
        Today · {items.length === 1 ? "one thing" : `${items.length} things`} on your money
      </div>
      {items.map((o) => (
        <OccasionCard
          key={o.id}
          occasion={o}
          question={questionFor?.(o.symbol) ?? null}
          priceLine={priceLineFor?.(o.symbol) ?? null}
          onOpen={onOpen}
          onAsk={onAsk}
          onResolved={onResolved}
        />
      ))}
    </section>
  );
}

export default TodayOccasions;
