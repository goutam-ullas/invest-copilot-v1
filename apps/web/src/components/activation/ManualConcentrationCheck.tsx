"use client";

import React from "react";
import { Icon } from "@/components/ui/Icon";
import {
  MANUAL_CHECK_COMPLETED_EVENT,
  MANUAL_CHECK_STORAGE_KEY,
  SAVED_REVISIT_TRIGGER_EVENT,
  calculateManualConcentrationCheck,
  readSavedRevisitTriggers,
  triggerLabel,
  writeSavedRevisitTriggers,
  type ManualCheckMode,
  type ManualConcentrationInput,
  type SavedRevisitTrigger,
  type TriggerKind,
} from "@/lib/manualConcentration";
import { trackEvent } from "@/providers/PostHogProvider";

type FormState = {
  mode: ManualCheckMode;
  symbol: string;
  portfolioValue: string;
  directPositionValue: string;
  unvestedGrantValue: string;
  fundLookthroughValue: string;
  costBasis: string;
  shortTermValue: string;
  targetWeightPct: string;
  estimatedTaxRatePct: string;
  triggerKind: TriggerKind;
  triggerDate: string;
  triggerNote: string;
};

const DEFAULT_FORM: FormState = {
  mode: "rsu",
  symbol: "ACME",
  portfolioValue: "420000",
  directPositionValue: "92000",
  unvestedGrantValue: "69000",
  fundLookthroughValue: "13000",
  costBasis: "57500",
  shortTermValue: "18000",
  targetWeightPct: "15",
  estimatedTaxRatePct: "24",
  triggerKind: "vest_date",
  triggerDate: "",
  triggerNote: "Next vest; decide whether new shares are held or sold on vest.",
};

const TRIGGER_KINDS: TriggerKind[] = [
  "vest_date",
  "long_term_date",
  "driver_print",
  "policy_band",
  "year_end",
  "life_change",
];

function asNumber(value: string): number {
  const parsed = Number(String(value).replace(/[$,%\s,]/g, ""));
  return Number.isFinite(parsed) ? parsed : 0;
}

function money(value: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: value >= 1000 ? 0 : 2,
  }).format(value);
}

function pct(value: number): string {
  return `${value.toFixed(value >= 10 ? 1 : 2)}%`;
}

function formToInput(form: FormState): ManualConcentrationInput {
  return {
    mode: form.mode,
    symbol: form.symbol,
    portfolioValue: asNumber(form.portfolioValue),
    directPositionValue: asNumber(form.directPositionValue),
    unvestedGrantValue: asNumber(form.unvestedGrantValue),
    fundLookthroughValue: asNumber(form.fundLookthroughValue),
    costBasis: asNumber(form.costBasis),
    shortTermValue: asNumber(form.shortTermValue),
    targetWeightPct: asNumber(form.targetWeightPct),
    estimatedTaxRatePct: asNumber(form.estimatedTaxRatePct),
  };
}

function resultCopy(status: ReturnType<typeof calculateManualConcentrationCheck>["status"], symbol: string) {
  if (status === "inside_band") {
    return {
      title: `${symbol} is inside the target you wrote.`,
      body: "The useful next step is saving the rule and the date that should bring it back.",
      tone: "good" as const,
    };
  }
  if (status === "watch_grants") {
    return {
      title: "The excess is mostly not sellable today.",
      body: "Treat the grant calendar as the clock. A vest date can change the decision faster than a price move.",
      tone: "warn" as const,
    };
  }
  if (status === "tax_timing") {
    return {
      title: "The tax timing may be the decision.",
      body: "Enough of the position is short-term that a lot-level map is worth opening before you choose a path.",
      tone: "warn" as const,
    };
  }
  return {
    title: "This is large enough for the cost map.",
    body: "The question is no longer just hold or sell. It is target weight, tax drag, and what you are willing to keep watching.",
    tone: "accent" as const,
  };
}

type ManualConcentrationCheckProps = {
  variant?: "landing" | "app";
  onOpenTaxCostMap?: () => void;
  onUseData?: () => void;
};

export function ManualConcentrationCheck({
  variant = "landing",
  onOpenTaxCostMap,
  onUseData,
}: ManualConcentrationCheckProps) {
  const [form, setForm] = React.useState<FormState>(DEFAULT_FORM);
  const [hydrated, setHydrated] = React.useState(false);
  const [savedTriggers, setSavedTriggers] = React.useState<SavedRevisitTrigger[]>([]);
  const [saveStatus, setSaveStatus] = React.useState("");

  React.useEffect(() => {
    try {
      const raw = window.localStorage.getItem(MANUAL_CHECK_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        setForm((prev) => ({ ...prev, ...parsed }));
      }
      setSavedTriggers(readSavedRevisitTriggers(window.localStorage));
    } catch {
      /* local storage is a convenience, not a dependency */
    } finally {
      setHydrated(true);
    }

    try {
      trackEvent("manual_concentration_check_viewed", { surface: variant });
    } catch {
      /* analytics must never block the form */
    }
  }, [variant]);

  React.useEffect(() => {
    if (!hydrated) return;
    try {
      window.localStorage.setItem(MANUAL_CHECK_STORAGE_KEY, JSON.stringify(form));
    } catch {
      /* ignore blocked storage */
    }
  }, [form, hydrated]);

  const input = React.useMemo(() => formToInput(form), [form]);
  const result = React.useMemo(() => calculateManualConcentrationCheck(input), [input]);
  const copy = resultCopy(result.status, result.symbol);
  const canSaveTrigger = result.allInValue > 0 && result.symbol.trim().length > 0;

  const update = (key: keyof FormState, value: string) => {
    setSaveStatus("");
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const setMode = (mode: ManualCheckMode) => {
    setSaveStatus("");
    setForm((prev) => ({
      ...prev,
      mode,
      unvestedGrantValue: mode === "rsu" ? prev.unvestedGrantValue : "0",
      triggerKind: mode === "rsu" ? "vest_date" : "long_term_date",
      triggerNote: mode === "rsu"
        ? "Next vest; decide whether new shares are held or sold on vest."
        : "Lot date; compare selling before and after long-term treatment.",
    }));
  };

  const markCompleted = () => {
    try {
      window.sessionStorage.setItem("dawo_manual_check_result", JSON.stringify({ input, result }));
      window.dispatchEvent(new Event(MANUAL_CHECK_COMPLETED_EVENT));
      trackEvent("manual_concentration_check_sample_opened", {
        surface: variant,
        mode: form.mode,
        symbol: result.symbol,
        exposure_pct: result.exposurePct,
        target_weight_pct: result.targetWeightPct,
        status: result.status,
      });
    } catch {
      /* navigation should continue */
    }
  };

  const openAppTaxCostMap = () => {
    markCompleted();
    onOpenTaxCostMap?.();
  };

  const openAppDataImport = () => {
    markCompleted();
    onUseData?.();
  };

  const saveTrigger = () => {
    if (!canSaveTrigger) return;
    const trigger: SavedRevisitTrigger = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      symbol: result.symbol,
      kind: form.triggerKind,
      label: triggerLabel(form.triggerKind),
      date: form.triggerDate.trim() || null,
      note: form.triggerNote.trim() || `${triggerLabel(form.triggerKind)} for ${result.symbol}`,
      exposurePct: result.exposurePct,
      targetWeightPct: result.targetWeightPct,
      createdAt: new Date().toISOString(),
      source: "manual_check",
    };
    const next = [trigger, ...savedTriggers.filter((item) => item.id !== trigger.id)].slice(0, 6);
    setSavedTriggers(next);
    setSaveStatus("Saved to revisit triggers");
    try {
      writeSavedRevisitTriggers(window.localStorage, next);
      window.dispatchEvent(new Event(SAVED_REVISIT_TRIGGER_EVENT));
      window.dispatchEvent(new Event(MANUAL_CHECK_COMPLETED_EVENT));
      trackEvent("manual_revisit_trigger_saved", {
        surface: variant,
        mode: form.mode,
        symbol: result.symbol,
        trigger_kind: form.triggerKind,
        exposure_pct: result.exposurePct,
        target_weight_pct: result.targetWeightPct,
        has_date: Boolean(trigger.date),
      });
    } catch {
      /* keep the visible saved state even if persistence is blocked */
    }
  };

  const triggerEditor = (
    <>
      <div className="manualCheckTriggerControls" data-private>
        <label className="manualCheckField">
          <span>Trigger</span>
          <select value={form.triggerKind} onChange={(event) => update("triggerKind", event.target.value as TriggerKind)}>
            {TRIGGER_KINDS.map((kind) => (
              <option key={kind} value={kind}>{triggerLabel(kind)}</option>
            ))}
          </select>
        </label>
        <Field label="Date or deadline" type="date" value={form.triggerDate} onChange={(value) => update("triggerDate", value)} />
        <label className="manualCheckField manualCheckNote">
          <span>Condition</span>
          <input value={form.triggerNote} onChange={(event) => update("triggerNote", event.target.value)} />
        </label>
        <button type="button" className="manualCheckSave" onClick={saveTrigger} disabled={!canSaveTrigger}>
          <Icon name="bell" size={16} />
          Save trigger
        </button>
      </div>
      {(saveStatus || savedTriggers.length > 0) && (
        <div className="manualCheckSaved" aria-live="polite">
          {saveStatus && <strong>{saveStatus}</strong>}
          {savedTriggers.slice(0, 3).map((trigger) => (
            <span key={trigger.id}>
              {trigger.symbol}: {trigger.label}
              {trigger.date ? ` on ${trigger.date}` : ""}
            </span>
          ))}
        </div>
      )}
    </>
  );

  return (
    <section id="manual-check" className={`manualCheck manualCheck-${variant}`} aria-label="manual concentration check">
      <div className="manualCheckHeader">
        <div>
          <div className="landingProofLabel">Manual quick check</div>
          <h3>See the full position before you choose a path.</h3>
          <p>
            Start with rough values. Change the target and Dawo immediately shows the exposure,
            amount above target, and estimated tax drag.
          </p>
        </div>
        <div className="manualCheckMode" role="radiogroup" aria-label="position type">
          <button
            type="button"
            className={form.mode === "rsu" ? "is-active" : ""}
            aria-pressed={form.mode === "rsu"}
            onClick={() => setMode("rsu")}
          >
            RSU / employer stock
          </button>
          <button
            type="button"
            className={form.mode === "taxable" ? "is-active" : ""}
            aria-pressed={form.mode === "taxable"}
            onClick={() => setMode("taxable")}
          >
            Taxable stock
          </button>
        </div>
      </div>

      <div className="manualCheckBody">
        <div className="manualCheckForm" data-private>
          <Field label="Ticker or company" value={form.symbol} onChange={(value) => update("symbol", value.toUpperCase())} />
          <Field label="Total portfolio value" value={form.portfolioValue} onChange={(value) => update("portfolioValue", value)} inputMode="decimal" />
          <Field
            label={form.mode === "rsu" ? "Vested shares value" : "Position value"}
            value={form.directPositionValue}
            onChange={(value) => update("directPositionValue", value)}
            inputMode="decimal"
          />
          {form.mode === "rsu" && (
            <Field label="Unvested grants" value={form.unvestedGrantValue} onChange={(value) => update("unvestedGrantValue", value)} inputMode="decimal" />
          )}
          <label className="manualCheckField manualCheckRange">
            <span>Target max weight</span>
            <input
              type="range"
              min="5"
              max="50"
              step="1"
              value={Math.max(5, Math.min(50, asNumber(form.targetWeightPct)))}
              onChange={(event) => update("targetWeightPct", event.target.value)}
            />
            <strong className="rd-num">{asNumber(form.targetWeightPct).toFixed(0)}%</strong>
          </label>
          {variant === "landing" ? (
            <details className="manualCheckAdvanced">
              <summary>Refine fund and tax assumptions</summary>
              <div className="manualCheckAdvancedGrid">
                <Field label="Through funds" value={form.fundLookthroughValue} onChange={(value) => update("fundLookthroughValue", value)} inputMode="decimal" />
                <Field label="Cost basis" value={form.costBasis} onChange={(value) => update("costBasis", value)} inputMode="decimal" />
                <Field label="Short-term lot value" value={form.shortTermValue} onChange={(value) => update("shortTermValue", value)} inputMode="decimal" />
                <Field label="Estimated tax rate %" value={form.estimatedTaxRatePct} onChange={(value) => update("estimatedTaxRatePct", value)} inputMode="decimal" />
              </div>
            </details>
          ) : (
            <>
              <Field label="Through funds" value={form.fundLookthroughValue} onChange={(value) => update("fundLookthroughValue", value)} inputMode="decimal" />
              <Field label="Cost basis" value={form.costBasis} onChange={(value) => update("costBasis", value)} inputMode="decimal" />
              <Field label="Short-term lot value" value={form.shortTermValue} onChange={(value) => update("shortTermValue", value)} inputMode="decimal" />
              <Field label="Estimated tax rate %" value={form.estimatedTaxRatePct} onChange={(value) => update("estimatedTaxRatePct", value)} inputMode="decimal" />
            </>
          )}
        </div>

        <div className="manualCheckResultPanel">
          <div className="manualCheckResultGrid">
            <ResultCell label="All-in exposure" value={pct(result.exposurePct)} sub={`${money(result.allInValue)} of ${money(input.portfolioValue)}`} tone={result.status === "inside_band" ? "good" : "warn"} />
            <ResultCell label="Above target" value={money(result.amountAboveTarget)} sub={`${pct(result.targetWeightPct)} target`} tone={result.amountAboveTarget > 0 ? "warn" : "good"} />
            <ResultCell label="Est. tax to trim" value={money(result.estimatedTax)} sub={`${money(result.estimatedRealizedGain)} est. gain`} tone={result.estimatedTax > 0 ? "warn" : undefined} />
            <ResultCell label="Net moved" value={money(result.netMovedAfterTax)} sub={`${money(result.sellableNow)} before tax`} />
          </div>

          <div className={`manualCheckCallout manualCheckCallout-${copy.tone}`}>
            <strong>{copy.title}</strong>
            <span>{copy.body}</span>
          </div>

          <div className="manualCheckActions">
            {variant === "app" ? (
              <>
                {onOpenTaxCostMap ? (
                  <button type="button" className="manualCheckPrimary" onClick={openAppTaxCostMap}>
                    <Icon name="goal" size={16} />
                    Open tax-cost map
                  </button>
                ) : (
                  <a href="/demo#tax-cost-map" className="manualCheckPrimary" onClick={markCompleted}>
                    <Icon name="goal" size={16} />
                    Open tax-cost sample
                  </a>
                )}
                <button type="button" className="manualCheckSecondary" onClick={openAppDataImport}>
                  <Icon name="import" size={16} />
                  Import my data
                </button>
              </>
            ) : (
              <>
                <a href="/demo#tax-cost-map" className="manualCheckPrimary" onClick={markCompleted}>
                  <Icon name="goal" size={16} />
                  Explore full sample
                </a>
                <a href="/signup" className="manualCheckSecondary" onClick={markCompleted}>
                  <Icon name="import" size={16} />
                  Start with my portfolio
                </a>
              </>
            )}
          </div>
        </div>
      </div>

      {variant === "landing" ? (
        <details className="manualCheckTrigger manualCheckTriggerDisclosure">
          <summary>Add what should bring this decision back</summary>
          <p>Save the event, date, or reported driver that should make this position worth reviewing again.</p>
          {triggerEditor}
        </details>
      ) : (
        <div className="manualCheckTrigger">
          <div>
            <div className="landingProofLabel">Revisit trigger</div>
            <p>Save the event that should bring this decision back later.</p>
          </div>
          {triggerEditor}
        </div>
      )}
    </section>
  );
}

function Field({
  label,
  value,
  onChange,
  inputMode,
  type = "text",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  inputMode?: React.HTMLAttributes<HTMLInputElement>["inputMode"];
  type?: React.HTMLInputTypeAttribute;
}) {
  return (
    <label className="manualCheckField">
      <span>{label}</span>
      <input type={type} inputMode={inputMode} value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function ResultCell({ label, value, sub, tone }: { label: string; value: string; sub: string; tone?: "good" | "warn" }) {
  return (
    <div className={`manualCheckResultCell ${tone ? `manualCheckResultCell-${tone}` : ""}`}>
      <span>{label}</span>
      <strong className="rd-num">{value}</strong>
      <em>{sub}</em>
    </div>
  );
}
