"use client";

/**
 * VerificationCard — A3 (holistic-agentic build, 2026-06-29).
 *
 * Surfaces the adversarial self-check the Lead Analyst already runs on every
 * verdict (bear `adversarial_challenge` + bull `bull_champion`), so the rigor
 * is visible in chat instead of hidden in the pipeline — the trust analog of a
 * coding agent running tests in front of you.
 *
 * HONEST FRAMING: there is no "survived" boolean. We show the pressure Dawo
 * applied on both sides and WHERE conviction landed — never a fabricated
 * pass/fail. Renders only when `result.verification.challenged` is present
 * (backend gated by VERIFICATION_CARD_ENABLED).
 */

type Rebuttal = {
  assumption_targeted?: string | null;
  rebuttal?: string | null;
  reinforcement?: string | null;
  severity?: string | null;
};

type SidePayload = {
  strongest_bear_case?: string | null;
  thesis_challenge?: string | null;
  strongest_bull_case?: string | null;
  thesis_reinforcement?: string | null;
  rebuttals?: Rebuttal[];
  reinforcements?: Rebuttal[];
} | null;

export type Verification = {
  challenged?: boolean;
  view?: string | null;
  conviction_landed?: number | null;
  bear?: SidePayload;
  bull?: SidePayload;
};

const SEV_COLOR: Record<string, string> = {
  high: "var(--tone-bad)",
  medium: "var(--tone-warn)",
  low: "var(--muted)",
};

function PointRow({ point, kind }: { point: Rebuttal; kind: "bear" | "bull" }) {
  const text = kind === "bear" ? point.rebuttal : point.reinforcement;
  if (!text) return null;
  const sev = String(point.severity || "").toLowerCase();
  return (
    <li style={{ display: "flex", gap: 6, marginBottom: 4, lineHeight: 1.35 }}>
      <span
        aria-hidden
        style={{
          flex: "0 0 auto",
          width: 6,
          height: 6,
          borderRadius: "50%",
          marginTop: 6,
          background: SEV_COLOR[sev] || "var(--muted)",
        }}
      />
      <span style={{ color: "var(--text-2)", fontSize: "0.82rem" }}>
        {point.assumption_targeted ? (
          <strong style={{ color: "var(--text)" }}>{point.assumption_targeted}: </strong>
        ) : null}
        {text}
      </span>
    </li>
  );
}

function Side({
  payload,
  kind,
}: {
  payload: SidePayload;
  kind: "bear" | "bull";
}) {
  if (!payload) return null;
  const headline = kind === "bear" ? payload.strongest_bear_case : payload.strongest_bull_case;
  const summary = kind === "bear" ? payload.thesis_challenge : payload.thesis_reinforcement;
  const points = (kind === "bear" ? payload.rebuttals : payload.reinforcements) || [];
  const label = kind === "bear" ? "Strongest bear case" : "Strongest bull case";
  const accent = kind === "bear" ? "var(--tone-bad)" : "var(--tone-good)";

  return (
    <div style={{ flex: "1 1 0", minWidth: 0 }}>
      <div
        style={{
          fontSize: "0.68rem",
          textTransform: "uppercase",
          letterSpacing: "0.04em",
          color: accent,
          marginBottom: 4,
          fontWeight: 600,
        }}
      >
        {label}
      </div>
      {headline ? (
        <div style={{ color: "var(--text)", fontSize: "0.86rem", marginBottom: summary ? 2 : 6 }}>
          {headline}
        </div>
      ) : null}
      {summary ? (
        <div style={{ color: "var(--muted)", fontSize: "0.78rem", marginBottom: 6 }}>{summary}</div>
      ) : null}
      {points.length > 0 ? (
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {points.map((p, i) => (
            <PointRow key={i} point={p} kind={kind} />
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function VerificationCard({ verification }: { verification: Verification }) {
  if (!verification || !verification.challenged) return null;
  const { view, conviction_landed, bear, bull } = verification;
  const hasBear = !!bear && (bear.strongest_bear_case || (bear.rebuttals && bear.rebuttals.length));
  const hasBull = !!bull && (bull.strongest_bull_case || (bull.reinforcements && bull.reinforcements.length));
  if (!hasBear && !hasBull) return null;

  return (
    <div
      style={{
        marginTop: 8,
        border: "1px solid var(--border)",
        background: "var(--card2, var(--card))",
        borderRadius: 10,
        padding: "10px 12px",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          marginBottom: 10,
          flexWrap: "wrap",
        }}
      >
        <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
          Dawo stress-tested this view
        </span>
        {view != null && conviction_landed != null ? (
          <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
            challenged on both sides → landed at{" "}
            <strong style={{ color: "var(--text-2)" }}>{view}</strong> · conviction{" "}
            <strong style={{ color: "var(--text-2)" }}>{Math.round(Number(conviction_landed))}/100</strong>
          </span>
        ) : null}
      </div>

      <div style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>
        {hasBear ? <Side payload={bear} kind="bear" /> : null}
        {hasBull ? <Side payload={bull} kind="bull" /> : null}
      </div>

      <div style={{ marginTop: 10, fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.4 }}>
        This shows the bear/bull pressure Dawo applied and where conviction landed — not a
        guarantee. The view holds the conviction shown <em>after</em> these challenges.
      </div>
    </div>
  );
}

export default VerificationCard;
