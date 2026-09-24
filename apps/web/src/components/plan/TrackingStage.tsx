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

import React, { useEffect, useState } from "react";
import { getIps, type TransitionPlan } from "@/lib/client";
import {
  SAVED_REVISIT_TRIGGER_EVENT,
  classifySavedRevisitTriggers,
  readSavedRevisitTriggers,
  type ClassifiedRevisitTrigger,
} from "@/lib/manualConcentration";
import { Card, Caveat, SectionHeading, money, pct } from "./shared";
import { SLEEVE_COLOURS } from "./FrontierStage";

const SLEEVE_ORDER = [
  "global_equity", "nominal_bonds", "inflation_linked_bonds",
  "gold", "broad_commodities", "cash",
] as const;

const SLEEVE_LABELS: Record<string, string> = {
  global_equity: "Global equity",
  nominal_bonds: "Nominal bonds",
  inflation_linked_bonds: "Inflation-linked",
  gold: "Gold",
  broad_commodities: "Commodities",
  cash: "Cash",
};

export function TrackingStage({ plan, currency, refreshKey = 0 }: { plan: TransitionPlan; currency: string; refreshKey?: number }) {
  const target = plan.target?.weights ?? {};
  const position = plan.position;
  // The band the person set in the policy (register item 36): the trigger
  // quotes it rather than a number written into the copy.
  const [band, setBand] = useState<number | null>(null);
  const [nameLimit, setNameLimit] = useState<number | null>(null);
  const [policyRationale, setPolicyRationale] = useState<string | null>(null);
  const [policyDate, setPolicyDate] = useState<string | null>(null);
  const [authoredRevisit, setAuthoredRevisit] = useState<string[]>([]);
  const [quickTriggers, setQuickTriggers] = useState<ClassifiedRevisitTrigger[]>([]);
  useEffect(() => {
    let alive = true;
    getIps(plan.id).then((r: any) => {
      if (!alive) return;
      if (!r?.current) {
        setBand(null);
        setNameLimit(null);
        setPolicyRationale(null);
        setPolicyDate(null);
        setAuthoredRevisit([]);
        return;
      }
      setBand(r.current.drift_band_pct != null ? Number(r.current.drift_band_pct) : null);
      setNameLimit(r.current.single_name_limit_pct != null ? Number(r.current.single_name_limit_pct) : null);
      setPolicyRationale(r.current.rationale ?? null);
      setPolicyDate(r.current.created_at ?? null);
      setAuthoredRevisit(Array.isArray(r.current.revisit) ? r.current.revisit.filter(Boolean) : []);
    }).catch(() => undefined);
    return () => { alive = false; };
  }, [plan.id, refreshKey]);

  useEffect(() => {
    const load = () => {
      try {
        setQuickTriggers(classifySavedRevisitTriggers(readSavedRevisitTriggers(window.localStorage)));
      } catch {
        setQuickTriggers([]);
      }
    };
    load();
    window.addEventListener(SAVED_REVISIT_TRIGGER_EVENT, load);
    return () => window.removeEventListener(SAVED_REVISIT_TRIGGER_EVENT, load);
  }, []);

  const bandWords = band == null ? "the band you set" : `${band % 1 === 0 ? band.toFixed(0) : band.toFixed(1)} points`;
  const unpriced = position?.unpriced ?? [];
  const targetHeadline = plan.target?.risk_point?.trim() || "Target mix";
  const targetEquityShare = plan.target?.equity_share ?? target.global_equity ?? null;
  const recordedRationale = policyRationale || plan.rationale || "No decision reason recorded yet.";
  const recordedDate = policyDate ?? plan.updated_at;

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        lede="Written down now, while none of it is happening — the only time it can be written honestly. These are the conditions that will bring you back to this plan."
      />

      <Card>
        <div style={{ padding: 16, display: "grid", gap: 18 }}>
          <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            What you decided, and why
          </div>
          <blockquote
            style={{
              margin: 0,
              fontSize: "0.95rem",
              lineHeight: 1.65,
              color: "var(--text)",
              borderLeft: "3px solid var(--accent)",
              paddingLeft: 18,
              maxWidth: "62ch",
            }}
          >
            {recordedRationale}
          </blockquote>
          <div style={{ display: "grid", gap: 10, maxWidth: 460 }}>
            <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
              <span style={{ fontSize: "1.05rem", fontWeight: 650, fontVariantNumeric: "tabular-nums" }}>
                {targetHeadline}
              </span>
              {targetEquityShare != null && (
                <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
                  {pct(targetEquityShare, 0)} global equity
                </span>
              )}
            </div>
            <div
              style={{ display: "flex", height: 9, borderRadius: 5, overflow: "hidden", background: "var(--card2)" }}
              aria-hidden
            >
              {SLEEVE_ORDER.filter((k) => (target[k] ?? 0) > 0.0001).map((key) => (
                <div key={key} style={{ width: `${(target[key] ?? 0) * 100}%`, background: SLEEVE_COLOURS[key] }} />
              ))}
            </div>
            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: "0.74rem", color: "var(--text-2)" }}>
              {SLEEVE_ORDER.filter((k) => (target[k] ?? 0) > 0.0001).map((key) => (
                <span key={key} style={{ fontVariantNumeric: "tabular-nums" }}>
                  {SLEEVE_LABELS[key]} {pct(target[key] ?? 0, 0)}
                </span>
              ))}
            </div>
          </div>
          <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
            Recorded {new Date(recordedDate).toLocaleDateString()} against the{" "}
            {position?.holding_count ?? "—"} priced holdings then, {money(position?.total_value ?? null, currency)}
            {unpriced.length > 0
              ? `; ${unpriced.map((u) => u.symbol).join(", ")} had no price and ${unpriced.length === 1 ? "is" : "are"} not counted, so the header's total can differ`
              : "; the header values the same holdings at today's prices, so its total can differ"}.
          </div>
        </div>
      </Card>

      <div>
        <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 12 }}>
          Watch list
        </div>
        <div style={{ display: "grid", gap: 12 }}>
          {quickTriggers.length > 0 && (
            <Card>
              <div style={{ padding: "16px 20px", display: "grid", gap: 10 }}>
                <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
                  Saved from quick check
                </div>
                <div style={{ display: "grid", gap: 10 }}>
                  {quickTriggers.slice(0, 3).map((trigger) => (
                    <div key={trigger.id} style={{ display: "grid", gap: 4, paddingBottom: 10, borderBottom: "1px solid var(--border-soft, var(--border))" }}>
                      <div style={{ fontSize: "0.82rem", fontWeight: 650, color: "var(--text)" }}>
                        {trigger.symbol}: {trigger.label} · {trigger.stateLabel} · {trigger.timingLabel}
                      </div>
                      <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.55 }}>
                        {trigger.note} At save time, all-in exposure was {pct(trigger.exposurePct / 100, 1)} against a {pct(trigger.targetWeightPct / 100, 0)} target.
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          )}
          {authoredRevisit.length > 0 && (
            <Card>
              <div style={{ padding: "16px 20px", display: "grid", gap: 10 }}>
                <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
                  Written into this plan
                </div>
                <div style={{ display: "grid", gap: 8 }}>
                  {authoredRevisit.map((line, index) => (
                    <div key={`${index}-${line}`} style={{ display: "grid", gap: 4, paddingBottom: 8, borderBottom: "1px solid var(--border-soft, var(--border))" }}>
                      <div style={{ fontSize: "0.82rem", fontWeight: 650, color: "var(--text)" }}>
                        Revisit when
                      </div>
                      <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.65, maxWidth: "66ch" }}>
                        {line}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          )}
          <Trigger
            title="Drift back past your target"
            body={
              `If the mix moves more than ${bandWords} away from what you chose, the plan you ` +
              `wrote is no longer the plan you are holding. That usually happens by the ` +
              `position growing, not by you doing anything.`
            }
          />
          {nameLimit != null && (
            <Trigger
              title={`A name back above your ${nameLimit}% limit`}
              body={
                `You wrote that no single company should be more than ${nameLimit}% of the portfolio, ` +
                `counting grants and what your funds hold. A name crossing that line, by growing or by ` +
                `vesting, is the policy asking to be re-read, not a sale.`
              }
            />
          )}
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
        <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>{title}</div>
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.65, maxWidth: "66ch" }}>{body}</div>
      </div>
    </Card>
  );
}
