import { describe, expect, it } from "vitest";
import {
  buildDecisionWatchNotifications,
  decisionRecordSummary,
  inferConditionPurpose,
} from "@/lib/decisionWatch";

const decision: any = {
  id: "policy-7",
  plan_id: 7,
  decision_kind: "portfolio_policy",
  symbol: "META",
  state: "open",
  target: { position_targets: { META: 0.15 } },
  revisit_conditions: ["Reconsider if my income changes."],
  evidence: {
    decision_record: {
      statement: "I will hold META at no more than 15.0% of this portfolio.",
      estimated_tax_cost: 4200,
      alternatives_considered: [{ id: "hold", label: "Hold", selected: false }],
    },
    watch_conditions: [
      {
        id: "position:META",
        kind: "position_max",
        purpose: "trim",
        label: "META position size",
        condition: "META exceeds 15%.",
        symbol: "META",
        threshold: 0.15,
        baseline: 0.14,
      },
      {
        id: "driver:META:ad_growth",
        kind: "driver_bar",
        purpose: "increase",
        label: "Ad growth versus the price-needed bar",
        condition: "Ad growth crosses the price-needed bar.",
        symbol: "META",
        driver_id: "ad_growth",
        driver_label: "Ad growth",
        saved_bar: 0.20,
        saved_print: 0.14,
        saved_state: "below",
      },
      {
        id: "tax:META:lot-1",
        kind: "tax_date",
        purpose: "reconsider",
        label: "META lower-tax date",
        condition: "The lot reaches its lower-tax date.",
        symbol: "META",
        due_on: "2026-09-20",
      },
      {
        id: "review:7:quarterly",
        kind: "review_date",
        purpose: "reconsider",
        label: "Scheduled decision review",
        condition: "Review the saved decision every quarter.",
        due_on: "2026-09-25",
      },
    ],
  },
};

describe("decision Watch conditions", () => {
  it("reads the durable record summary", () => {
    expect(decisionRecordSummary(decision)?.statement).toBe("I will hold META at no more than 15.0% of this portfolio.");
    expect(decisionRecordSummary(decision)?.estimated_tax_cost).toBe(4200);
  });

  it("alerts when exposure crosses the recorded maximum", () => {
    const coverage: any = { holdings: [{ symbol: "META", weight_pct: 17 }] };
    const notification = buildDecisionWatchNotifications(decision, coverage, new Date("2026-09-27T12:00:00Z"))[0];
    expect(notification.status).toBe("attention");
    expect(notification.whatChanged).toContain("17.0%");
    expect(notification.whyItMatters).toContain("more single-name risk");
    expect(notification.action).toContain("Reopen the decision now");
  });

  it("recognizes a new print that clears the saved price-needed bar", () => {
    const coverage: any = {
      holdings: [{
        symbol: "META",
        weight_pct: 14,
        rests_on: { driver_id: "ad_growth", label: "Ad growth", bar: 0.19, last_print: 0.22 },
      }],
    };
    const notification = buildDecisionWatchNotifications(decision, coverage, new Date("2026-09-27T12:00:00Z"))[1];
    expect(notification.status).toBe("changed");
    expect(notification.title).toContain("cleared");
    expect(notification.whyItMatters).toContain("previously missed");
    expect(notification.action).toContain("not an automatic increase");
  });

  it("brings the record back when a lower-tax date arrives", () => {
    const notification = buildDecisionWatchNotifications(decision, null, new Date("2026-09-27T12:00:00Z"))[2];
    expect(notification.status).toBe("attention");
    expect(notification.title).toContain("lower-tax date");
    expect(notification.action).toContain("Reprice the route now");
  });

  it("brings the record back when its scheduled review arrives", () => {
    const notification = buildDecisionWatchNotifications(decision, null, new Date("2026-09-27T12:00:00Z"))[3];
    expect(notification.status).toBe("attention");
    expect(notification.title).toContain("scheduled decision review is due");
    expect(notification.action).toContain("Reopen the saved reason");
  });

  it("categorizes authored conditions by the decision they could justify", () => {
    expect(inferConditionPurpose("Reported growth clears the required bar.")).toBe("increase");
    expect(inferConditionPurpose("Gross margin falls below 70%." )).toBe("trim");
    expect(inferConditionPurpose("My time horizon changes.")).toBe("reconsider");
  });
});
