export const DEMO_HANDOFF_KEY = "dawo_demo_handoff_v1";
export const DEMO_DECISION_CONTEXT_KEY = "dawo_demo_decision_context_v1";

export type DemoDecisionContext = {
  candidateId?: string | null;
  symbol?: string | null;
  question?: string | null;
  action?: "increase" | "hold" | "reduce" | "reshape" | null;
  currentWeight?: number | null;
  targetWeight?: number | null;
};

export type DemoHandoff = {
  source: string;
  surface: string;
  createdAt: string;
  decision?: DemoDecisionContext | null;
};

export function rememberDemoDecisionContext(context: DemoDecisionContext): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(DEMO_DECISION_CONTEXT_KEY, JSON.stringify(normalizeDecision(context)));
  } catch {}
}

export function captureDemoHandoff(source: string, decision?: DemoDecisionContext | null): DemoHandoff | null {
  if (typeof window === "undefined") return null;
  const handoff: DemoHandoff = {
    source,
    surface: window.location.hash.replace(/^#/, "") || "portfolio",
    createdAt: new Date().toISOString(),
    decision: normalizeDecision(decision ?? readDecisionContext(window.localStorage)),
  };
  try {
    window.localStorage.setItem(DEMO_HANDOFF_KEY, JSON.stringify(handoff));
    return handoff;
  } catch {
    return null;
  }
}

export function readDemoHandoff(storage?: Pick<Storage, "getItem">): DemoHandoff | null {
  if (!storage && typeof window === "undefined") return null;
  try {
    const raw = (storage || window.localStorage).getItem(DEMO_HANDOFF_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<DemoHandoff>;
    if (!parsed.createdAt || !parsed.source) return null;
    const age = Date.now() - new Date(parsed.createdAt).getTime();
    if (!Number.isFinite(age) || age > 7 * 24 * 60 * 60 * 1000) return null;
    return {
      source: String(parsed.source),
      surface: String(parsed.surface || "portfolio"),
      createdAt: String(parsed.createdAt),
      decision: normalizeDecision(parsed.decision),
    };
  } catch {
    return null;
  }
}

export function clearDemoHandoff(storage?: Pick<Storage, "removeItem">): void {
  if (!storage && typeof window === "undefined") return;
  try {
    const target = storage || window.localStorage;
    target.removeItem(DEMO_HANDOFF_KEY);
    target.removeItem(DEMO_DECISION_CONTEXT_KEY);
  } catch {}
}

function readDecisionContext(storage: Pick<Storage, "getItem">): DemoDecisionContext | null {
  try {
    const raw = storage.getItem(DEMO_DECISION_CONTEXT_KEY);
    return raw ? normalizeDecision(JSON.parse(raw)) : null;
  } catch {
    return null;
  }
}

function normalizeDecision(value: Partial<DemoDecisionContext> | null | undefined): DemoDecisionContext | null {
  if (!value || typeof value !== "object") return null;
  const symbol = typeof value.symbol === "string" ? value.symbol.trim().toUpperCase().slice(0, 16) : null;
  const question = typeof value.question === "string" ? value.question.trim().slice(0, 500) : null;
  const candidateId = typeof value.candidateId === "string" ? value.candidateId.trim().slice(0, 120) : null;
  const action = ["increase", "hold", "reduce", "reshape"].includes(String(value.action))
    ? value.action as DemoDecisionContext["action"]
    : null;
  const currentWeight = finiteWeight(value.currentWeight);
  const targetWeight = finiteWeight(value.targetWeight);
  if (!symbol && !question && !candidateId) return null;
  return { candidateId, symbol, question, action, currentWeight, targetWeight };
}

function finiteWeight(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1 ? value : null;
}
