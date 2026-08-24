"use client";

/**
 * Stage six: what would change your mind.
 *
 * The plan is worth something only if it survives contact with the next
 * twelve months. What makes that likely is not a reminder — it is having
 * written down, in advance and while calm, the specific thing that would
 * make the decision wrong. So the screen shows the reason back to the
 * person first, then the conditions that would call it into question.
 */

import React from "react";
import type { TransitionPlan } from "@/lib/client";
import { ASSET_LABELS, Card, Caveat, SectionHeading, WeightBar, money, pct } from "./shared";

export function TrackingStage({ plan, currency }: { plan: TransitionPlan; currency: string }) {
  const target = plan.target?.weights ?? {};
  const position = plan.position;

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage six"
        title="What would change your mind"
        lede="Written down now, while none of it is happening. That is the only time it can be written honestly."
      />

      <Card>
        <div style={{ padding: 22, display: "grid", gap: 18 }}>
          <div style={{ fontSize: 11, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            What you decided, and why
          </div>
          <blockquote
            style={{
              margin: 0,
              fontSize: 17,
              lineHeight: 1.65,
              color: "var(--text)",
              borderLeft: "3px solid var(--accent)",
              paddingLeft: 18,
              maxWidth: "62ch",
            }}
          >
            {plan.rationale || "No reason recorded."}
          </blockquote>
          <div style={{ display: "grid", gap: 8, maxWidth: 420 }}>
            <WeightBar weights={target} />
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: 12.5, color: "var(--text-2)" }}>
              {(["equity", "bond_long", "bill"] as const)
                .map((key) => [key, target[key] ?? 0] as const)
                .filter(([, w]) => w > 0)
                .map(([key, weight]) => (
                  <span key={key} style={{ fontVariantNumeric: "tabular-nums" }}>
                    {ASSET_LABELS[key] ?? key} {pct(weight, 0)}
                  </span>
                ))}
            </div>
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            Recorded {new Date(plan.updated_at).toLocaleDateString()} against a portfolio of{" "}
            {money(position?.total_value ?? null, currency)}.
          </div>
        </div>
      </Card>

      <div>
        <div style={{ fontSize: 11, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 12 }}>
          What to watch
        </div>
        <div style={{ display: "grid", gap: 12 }}>
          <Trigger
            title="Drift back past your target"
            body={
              `If the mix moves more than ten points away from what you chose, the plan you ` +
              `wrote is no longer the plan you are holding. That usually happens by the ` +
              `position growing, not by you doing anything.`
            }
          />
          <Trigger
            title="A vest date"
            body={
              `New shares land at their full value and reset the concentration you just ` +
              `spent a year reducing. The vest calendar is this plan's real clock.`
            }
          />
          <Trigger
            title="A lot crossing into long-term treatment"
            body={
              `The same sale costs a different amount either side of that date. It is the ` +
              `one place where a few weeks of waiting changes the arithmetic materially.`
            }
          />
          <Trigger
            title="The reason above stops being true"
            body={
              `You changed employer, the salary stopped depending on the same company, the ` +
              `time horizon moved. The mix should follow the reason rather than outliving it.`
            }
          />
        </div>
      </div>

      <Caveat>
        None of these is a signal to trade. They are the conditions under which it is worth
        re-opening this plan and reading back what you wrote, which is a different thing.
      </Caveat>
    </div>
  );
}

function Trigger({ title, body }: { title: string; body: string }) {
  return (
    <Card>
      <div style={{ padding: "16px 20px", display: "grid", gap: 6 }}>
        <div style={{ fontSize: 13.5, fontWeight: 600, color: "var(--text)" }}>{title}</div>
        <div style={{ fontSize: 13, color: "var(--text-2)", lineHeight: 1.65, maxWidth: "66ch" }}>{body}</div>
      </div>
    </Card>
  );
}
