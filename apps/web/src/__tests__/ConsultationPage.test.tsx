/**
 * The six designed states of the consultation render, and each says what it is.
 */
import React from "react";
import { afterEach, describe, it, expect, vi } from "vitest";

vi.mock("@/lib/client", () => ({
  getDriverConsultation: vi.fn(),
  getPublicRead: vi.fn(),
  repriceDrivers: vi.fn(),
  recordExaminedConviction: vi.fn(),
  getDriverFrontier: vi.fn().mockResolvedValue({ ok: false }),
  getDriverHistory: vi.fn().mockResolvedValue({ ok: false }),
  getWatchSeries: vi.fn(),
  recordWatchPrint: vi.fn(),
  recordVendorClaim: vi.fn(),
}));
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
// The auth provider builds a Supabase client on import; the page only reads
// the demo flag from it.
let authDemo = false;
vi.mock("@/providers/AuthProvider", () => ({ useAuth: () => ({ isDemoSession: authDemo }) }));
import { ConsultationPage } from "@/components/symbol/consult/ConsultationPage";
import type { DriverConsultation } from "@/lib/types";

afterEach(() => {
  authDemo = false;
  sessionStorage.clear();
  vi.clearAllMocks();
});

const row = (label: string, over: Record<string, unknown> = {}) => ({
  label, unit: "pct", kind: "growth", segment: "total", history_source: "xbrl",
  reported: { value: 0.12, basis: "annual observation", n_observations: 5 },
  trend: { path: [0.12, 0.1, 0.08], basis: "fading" },
  consensus: { path: [null, null, null], basis: "-" },
  price_implied: { value: 0.15, basis: "solved alone", price_at: 100 },
  evidence_implied: { lean: null, basis: "-" }, user: { value: null, basis: "-" },
  ...over,
}) as any;

const base: DriverConsultation = {
  ok: true, symbol: "ACME",
  structure: { archetype: "general_total", status: "draft", version: 2, segments: [{ id: "total", label: "Total", weight: 1, growth_expr: "revenue_growth" }],
               margin_expr: "operating_margin", identity: { ok: true, years_checked: 3, max_error: 0.0 } },
  price: { spot: 100, model_baseline: 90, at_trend: 95, wacc: 0.09, needs_common_growth_delta: { value: 0.03, basis: "the same +3.0%" } },
  drivers: { revenue_growth: row("Revenue growth"), operating_margin: row("Operating margin", { unit: "ratio", kind: "rate", reported: { value: 0.2, n_observations: 8 }, trend: { path: [0.2, 0.2, 0.2] }, price_implied: { value: null, basis: "no value between +0% and +100% makes the model price reach today's price" } }) },
  sensitivities: [{ driver_id: "revenue_growth", shock_size: 0.05, shock_basis: "1 sd of 8 observations", span_pct: 0.3 },
                  { driver_id: "operating_margin", shock_size: 0.02, shock_basis: "archetype default", span_pct: 0.05 }],
  variant_perception: { revenue_growth: { price_implied: 0.15, trend: 0.12, delta: 0.03 } },
  fragile: [{ driver_id: "revenue_growth", label: "Revenue growth", trend: 0.12, price_implied: 0.15, delta: 0.03, span_pct: 0.3, reported: 0.12, n_observations: 5 }],
  coverage: { n_drivers: 2, n_meeting: 1 }, case: null, occasion: null, capture: null, record: [],
};

describe("ConsultationPage states", () => {
  it("turns a failed read into a recoverable state without exposing a fetch error", async () => {
    const client = await import("@/lib/client");
    vi.mocked(client.getPublicRead).mockRejectedValue(new TypeError("Failed to fetch"));
    vi.mocked(client.getDriverConsultation).mockRejectedValue(new TypeError("Failed to fetch"));
    render(<ConsultationPage symbol="META" />);
    expect(await screen.findByText("This read is temporarily unavailable")).toBeTruthy();
    expect(screen.queryByText(/Failed to fetch/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retry read" }));
    await waitFor(() => expect(client.getDriverConsultation).toHaveBeenCalledTimes(2));
  });

  it("no occasion: block 1 says so plainly", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.getByText(/Nothing pressing on this name/)).toBeTruthy();
    expect(screen.getByText(/every priced growth driver has to run/)).toBeTruthy();
  });
  it("opens with an executive read before the table", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.getByTestId("executive-read")).toBeTruthy();
    expect(screen.getByTestId("decision-paths")).toBeTruthy();
    expect(screen.getByText("What matters first")).toBeTruthy();
    expect(screen.getByText("Decision paths")).toBeTruthy();
    expect(screen.getByText("Read quality")).toBeTruthy();
    expect(screen.getAllByText("Evidence").length).toBeGreaterThan(0);
    expect(screen.getByText(/ACME's price needs Revenue growth/)).toBeTruthy();
    expect(screen.getByText(/That gap is the assumption the position must earn/)).toBeTruthy();
    expect(screen.getByLabelText("Rate this insight")).toBeTruthy();
    expect(screen.getByText(/ACME is not currently held here/)).toBeTruthy();
    expect(screen.getByText("Watch it")).toBeTruthy();
    expect(screen.getByText("Set the trigger")).toBeTruthy();
  });
  it("demo reads do not contradict the portfolio while position context is loading", () => {
    authDemo = true;
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.queryByText(/ACME is not currently held here/)).toBeNull();
    expect(screen.getByText(/ACME position context is still loading for the demo portfolio/)).toBeTruthy();
    expect(screen.getByText("Watch it")).toBeTruthy();
  });
  it("held names show portfolio consequence before the table", () => {
    const onDecisionAction = vi.fn();
    render(<ConsultationPage
      symbol="ACME"
      initial={base}
      holding={{ symbol: "ACME", qty: 10, weight_pct: 17.5, unrealized_pnl_pct: 31.2 } as any}
      onDecisionAction={onDecisionAction}
    />);
    expect(screen.getByText(/ACME is 17.5% of portfolio/)).toBeTruthy();
    expect(screen.getByText("Hold it")).toBeTruthy();
    expect(screen.getByText(/current 17.5% exposure/)).toBeTruthy();
    expect(screen.getByText(/tax lots, concentration and replacement exposure/)).toBeTruthy();
    fireEvent.click(screen.getByText("Trim it"));
    expect(onDecisionAction).toHaveBeenCalledWith(expect.objectContaining({
      symbol: "ACME",
      action: "trim",
      held: true,
      currentWeight: 0.175,
      driverId: "revenue_growth",
    }));
  });
  it("turns an active portfolio decision into a six-part sourced evidence brief", () => {
    const decisionRead: DriverConsultation = {
      ...base,
      audit: { flags: [], n_high: 0, n_medium: 0, audited_at: "2026-09-27T19:24:02Z", gate: { status: "pass", checked_at: "2026-09-27T19:24:02Z" } },
      drivers: {
        ...base.drivers,
        revenue_growth: row("Revenue growth", {
          reported: { value: 0.14, period_end: "2026-06-30", source: "press_release", n_observations: 8 },
          trend: { path: [0.14, 0.1, 0.08], basis: "fading" },
          price_implied: { value: 0.33, basis: "solved alone", price_at: 100 },
        }),
      },
    };
    render(<ConsultationPage
      symbol="ACME"
      initial={decisionRead}
      decision={{
        candidate_id: "position_meta",
        title: "Right-size ACME",
        question: "Should ACME remain this large?",
        symbols: ["ACME"],
        current_weight: 0.26,
        target_weight: 0.15,
        stage: "target",
      }}
    />);

    expect(screen.getByText("Does the evidence justify owning this much?")).toBeTruthy();
    expect(screen.getByText("What current price requires")).toBeTruthy();
    expect(screen.getByText("Revenue growth at +33.0%")).toBeTruthy();
    expect(screen.getByText("Trend +14.0% · Last print +14.0%")).toBeTruthy();
    expect(screen.getByText("What the latest reported result delivered")).toBeTruthy();
    expect(screen.getByText("Did the evidence clear the bar?")).toBeTruthy();
    expect(screen.getByText(/missed the price's bar by 19\.0 points/)).toBeTruthy();
    expect(screen.getByText("What could invalidate this conclusion")).toBeTruthy();
    expect(screen.getByText("How the evidence affects proposed size")).toBeTruthy();
    expect(screen.getByText(/does not currently support adding to an already 26\.0% position/)).toBeTruthy();
    expect(screen.getByText(/investor-authored 15\.0% target reduces concentration/)).toBeTruthy();
    expect(screen.getByText("Current position 26.0% · Proposed target 15.0%")).toBeTruthy();
    expect(screen.getByText("When new evidence is expected")).toBeTruthy();
    expect(screen.getAllByText(/Source: Company press release · Period: Jun 30, 2026 · Checked:/).length).toBeGreaterThan(0);
    expect(screen.getByText(/next report date is not published in this feed/i)).toBeTruthy();
    expect(screen.queryByTestId("executive-read")).toBeNull();
  });
  it("labels a multi-name decision weight as exposure rather than the opened symbol's weight", () => {
    render(<ConsultationPage
      symbol="TSM"
      initial={base}
      decision={{
        candidate_id: "theme_high_growth",
        title: "High Growth · 42%",
        question: "Does the cluster still deserve this much capital?",
        symbols: ["TSM", "MSFT", "NVDA", "AVGO"],
        current_weight: 0.423,
        target_weight: null,
        stage: "lab",
      }}
    />);

    expect(screen.getByText(/High Growth · 42% covers 42\.3% of the portfolio across 4 names/)).toBeTruthy();
    expect(screen.getByText(/This TSM read tests whether TSM is earning its place inside that exposure/)).toBeTruthy();
    expect(screen.getByText("Decision exposure 42.3% · 4 names")).toBeTruthy();
    expect(screen.queryByText(/TSM is currently 42\.3% of the portfolio/)).toBeNull();
  });
  it("unreviewed structure is labelled", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.getByText(/Unreviewed structure/)).toBeTruthy();
  });
  it("no structure yet (fallback) is labelled", () => {
    render(<ConsultationPage symbol="ACME" initial={{ ...base, structure: { ...base.structure!, status: "fallback" } }} />);
    expect(screen.getByText(/No authored structure yet/)).toBeTruthy();
  });
  it("a driver that cannot reach the price alone says so, and no claims reads without a promise", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.getAllByText(/can't reach it alone/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/out of range/)).toBeNull();
    expect(screen.getAllByText(/^no claims$/).length).toBeGreaterThan(0);
  });
  it("inversion with no solution is a sentence, not a blank", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.getByText("can't reach it alone")).toBeTruthy();
  });
  it("an unobserved driver is marked unpriceable and cannot be edited", () => {
    const c = { ...base, drivers: { ...base.drivers, units: row("Units", { reported: { value: null, n_observations: 0 }, trend: { path: [null], basis: "unobserved", unpriceable: true }, price_implied: { value: null, basis: "unpriceable until observed" } }) } };
    render(<ConsultationPage symbol="ACME" initial={c} />);
    expect(screen.getByText("unpriceable until observed")).toBeTruthy();
    expect(screen.queryByLabelText("your Units")).toBeNull();
    expect(screen.getByLabelText("your Revenue growth")).toBeTruthy();
  });
  it("no position: the page stands, the consequence collapses", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    expect(screen.queryByText(/Position:/)).toBeNull();
    expect(screen.getByText(/Your record on ACME/)).toBeTruthy();
    expect(screen.getByText(/No captured view on this name yet/)).toBeTruthy();
  });
  it("evidence is a lean word with its counts, and the claims behind a fragile driver are listed", () => {
    const withEvidence: DriverConsultation = {
      ...base,
      drivers: { ...base.drivers!, revenue_growth: row("Revenue growth", { evidence_implied: { lean: "lower", basis: "2 claims against, 1 for", for: 1, against: 2, n: 3 } }) },
      evidence: { revenue_growth: { lean: "lower", basis: "2 claims against, 1 for", for: 1, against: 2, unclear: 0,
                                    claims: [{ claim_id: "c1", polarity: "lower", tier: "B", source: "risk_factors", text: "Rivals cut price", confidence: 0.8 },
                                             { claim_id: "c2", polarity: "higher", tier: "A", source: "opportunities", text: "New market opens", confidence: 0.9 },
                                             { claim_id: "x", polarity: "lower", tier: "A", source: "cross_entity", text: "A large customer shifts spend", confidence: 0.8 },
                                             { claim_id: "g", polarity: "higher", tier: "B", source: "transcript", text: "revenue direction: raised", broadcast: true }] } },
    };
    render(<ConsultationPage symbol="ACME" initial={withEvidence} />);
    expect(screen.getByText(/↓ lower/)).toBeTruthy();
    expect(screen.getByText("1 for, 2 against")).toBeTruthy();
    expect(screen.getByText(/Rivals cut price/)).toBeTruthy();
    expect(screen.getByText(/Ecosystem signal: A large customer shifts spend/)).toBeTruthy();
    expect(screen.getByText(/counterparty\/ecosystem/)).toBeTruthy();
    expect(screen.getByText(/The filings and calls lean/)).toBeTruthy();
    expect(screen.queryByText(/revenue direction: raised/)).toBeNull();      // a broadcast guidance is not "the claim behind" one driver
  });
  it("the executive summary preserves tagged evidence even while more claims are pending", () => {
    render(<ConsultationPage symbol="ACME" initial={{
      ...base,
      drivers: { ...base.drivers!, revenue_growth: row("Revenue growth", { evidence_implied: { lean: "higher", for: 3, against: 1, pending: 2 } }) },
    }} />);
    expect(screen.getByText(/Tagged evidence leans higher \(3 for, 1 against\); more claims are still being tagged/)).toBeTruthy();
  });
  it("the executive watch line renders driver ids as labels", () => {
    render(<ConsultationPage symbol="ACME" initial={{
      ...base,
      case: { version: 2, watch: [{ driver_id: "revenue_growth", observable: "revenue_growth in the next release", why: "revenue_growth decides the read" }] },
    }} />);
    expect(screen.getAllByText(/Next check: Revenue growth in the next release/).length).toBeGreaterThan(0);
    expect(screen.getByTestId("executive-read").textContent).not.toContain("revenue_growth");
  });
  it("case v2 renders the mechanism under its fragile driver, the two weightings, and what to watch", () => {
    const withCase: DriverConsultation = {
      ...base,
      case: { version: 2, story: "The argument turns on seats.",
              fragile: [{ driver_id: "revenue_growth", mechanism: "Seats must keep compounding while a rival bundles them.", what_the_claims_say: "The filing names the bundle." }],
              bear_weighting: "A bear leans on revenue_growth and the bundle.", bear_drivers: ["revenue_growth"],
              bull_weighting: "A bull leans on margin holding.", bull_drivers: ["operating_margin"],
              watch: [{ driver_id: "revenue_growth", observable: "the seat count in the next release", why: "it settles the bundle question" }],
              variant_perception: "The price believes seats compound faster than the trend shows.", stale: true },
    };
    render(<ConsultationPage symbol="ACME" initial={withCase} />);
    expect(screen.getByText(/Seats must keep compounding/)).toBeTruthy();
    expect(screen.getByTestId("case-weighting-columns")).toBeTruthy();
    expect(screen.getByText("Bear case")).toBeTruthy();
    expect(screen.getByText("Bull case")).toBeTruthy();
    expect(screen.getByText(/A bear leans on revenue growth and the bundle/)).toBeTruthy();   // ids read as labels
    expect(screen.getAllByText(/the seat count in the next release/).length).toBeGreaterThan(0);
    expect(screen.getByText(/What the price believes\./)).toBeTruthy();
    expect(screen.queryByText(/Case v1/)).toBeNull();
    expect(screen.queryByText(/earlier read/)).toBeNull();
  });
  it("case v1 is labelled as such and shows no v2 fields", () => {
    render(<ConsultationPage symbol="ACME" initial={{ ...base, case: { story: "v1 story", bear_mechanism: "old bear" } }} />);
    expect(screen.getByText(/Case v1/)).toBeTruthy();
    expect(screen.getByText("Bear case")).toBeTruthy();
  });
  it("an extreme trend read hides the level and says why", () => {
    render(<ConsultationPage symbol="ACME" initial={{ ...base, price: { ...base.price!, at_trend: 4540, extreme: { ratio: 19.7, note: "the trend read is 19.7x today's price, outside the range the model can defend; read the common delta and the per-driver needs, not the level" } } }} />);
    expect(screen.getByText(/outside the model's range/)).toBeTruthy();
    expect(screen.getAllByText(/19.7x today's price/).length).toBeGreaterThan(0);
    expect(screen.getByText(/cannot isolate a defensible single-driver requirement/)).toBeTruthy();
    expect(screen.getByText(/stress tests, not as forecasts or requirements/)).toBeTruthy();
    expect(screen.queryByText(/\$4,540/)).toBeNull();
  });
  it("a name that cannot be priced says why and still shows the model card", () => {
    render(<ConsultationPage symbol="TSM" initial={{ ok: false, symbol: "TSM", reason: "no DCF inputs for this name", structure: { archetype: "general_total", status: "fallback", version: 1 } }} />);
    expect(screen.getByText(/cannot be priced yet: no DCF inputs/)).toBeTruthy();
    expect(screen.getByText(/Show your work/)).toBeTruthy();
  });
});

describe("the You box", () => {
  it("keeps what you type and only normalises when you leave it", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const { DriverTable } = await import("@/components/symbol/consult/blocks");
    const values: Record<string, number> = {};
    const onUserValue = (id: string, v: number | null) => { if (v == null) delete values[id]; else values[id] = v; };
    const c = {
      symbol: "ACME", price: { spot: 100, at_trend: 110 }, structure: { version: 1, status: "active" },
      drivers: { rev: { label: "Revenue growth", unit: "pct", kind: "growth", reported: { value: 0.1, n_observations: 4 },
                        trend: { path: [0.1, 0.1] }, price_implied: { value: 0.12 }, evidence_implied: null, sensitivity: { span_pct: 0.1 } } },
    } as unknown as import("@/lib/types").DriverConsultation;
    const Harness = () => {
      const [uv, setUv] = React.useState<Record<string, number>>({});
      return <DriverTable c={c} userValues={uv} editable onUserValue={(id, v) => { onUserValue(id, v); setUv({ ...values }); }} />;
    };
    render(<Harness />);
    const box = screen.getByLabelText("your Revenue growth") as HTMLInputElement;
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "1" } });
    fireEvent.change(box, { target: { value: "12" } });
    expect(box.value).toBe("12");                                  // not "1.0" then "1.02"
    expect(values.rev).toBeCloseTo(0.12);
    fireEvent.change(box, { target: { value: "-" } });
    expect(box.value).toBe("-");                                   // a leading minus does not empty the box
    expect(values.rev).toBeUndefined();
    fireEvent.change(box, { target: { value: "-5" } });
    expect(values.rev).toBeCloseTo(-0.05);
    fireEvent.blur(box);
    expect(box.value).toBe("-5.0%");                               // normalised on leaving, in the placeholder's format
    fireEvent.focus(box);
    expect(box.value).toBe("-5.0");                                // bare again while editing
  });

  it("offers the reprice right under the table once a value is set, and clears", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const { DriverTable } = await import("@/components/symbol/consult/blocks");
    const c = {
      symbol: "ACME", price: { spot: 100, at_trend: 110 }, structure: { version: 1, status: "active" },
      drivers: { rev: { label: "Revenue growth", unit: "pct", kind: "growth", reported: { value: 0.1, n_observations: 4 },
                        trend: { path: [0.1, 0.1] }, price_implied: { value: 0.12 }, evidence_implied: null, sensitivity: { span_pct: 0.1 } } },
    } as unknown as import("@/lib/types").DriverConsultation;
    const calls: string[] = [];
    const Harness = () => {
      const [uv, setUv] = React.useState<Record<string, number>>({});
      return <DriverTable c={c} userValues={uv} editable
                          onUserValue={(id, v) => setUv((p) => { const n = { ...p }; if (v == null) delete n[id]; else n[id] = v; return n; })}
                          reprice={null} repricing={false} onReprice={() => calls.push("reprice")} onReset={() => { calls.push("reset"); setUv({}); }} />;
    };
    render(<Harness />);
    expect(screen.queryByText(/Reprice with your/)).toBeNull();
    expect(screen.getByText(/Type your own rate/)).toBeTruthy();
    const box = screen.getByLabelText("your Revenue growth") as HTMLInputElement;
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "15" } });
    fireEvent.click(screen.getByText(/Reprice with your value/));
    expect(calls).toEqual(["reprice"]);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(calls).toEqual(["reprice", "reprice"]);
    fireEvent.click(screen.getByText("Clear"));
    expect(calls[2]).toBe("reset");
    expect(screen.queryByText(/Reprice with your/)).toBeNull();
  });
});

describe("what changed in the filings", () => {
  it("lists each material 8-K with its headline and where its claims land", async () => {
    const { FilingsBlock } = await import("@/components/symbol/consult/blocks");
    const c = {
      symbol: "NVDA", drivers: {}, events: [
        { filed: "2026-09-03", items: "8.01", url: "https://sec/x", headline: "NVIDIA agrees to acquire Hugging Face for approximately $11.9 billion", accession: "a1", n_claims: 2,
          claims: [{ title: "Purchase price", kind: "commitment", driver_id: null, polarity: null },
                   { title: "Retention program", kind: "commitment", driver_id: "opex_ratio", driver_label: "GAAP operating expenses to revenue", polarity: "higher" }] },
        { filed: "2026-05-08", items: "5.02", url: null, headline: null, accession: "a0", n_claims: 0, claims: [] },
      ],
    } as unknown as import("@/lib/types").DriverConsultation;
    render(<FilingsBlock c={c} />);
    expect(screen.getByText(/What changed in the filings/)).toBeTruthy();
    expect(screen.getByText(/acquire Hugging Face/)).toBeTruthy();
    expect(screen.getByText(/GAAP operating expenses to revenue: Retention program/)).toBeTruthy();
    expect(screen.getByText(/Not tied to a driver: Purchase price/)).toBeTruthy();
    expect(screen.queryByText(/5\.02/)).toBeNull();                                        // a filing with no headline is not listed
  });
});

describe("what will tell us", () => {
  it("shows a named watch with each condition's status and last print", async () => {
    const { WatchPanel } = await import("@/components/symbol/consult/blocks");
    const c = {
      symbol: "NVDA", drivers: { dc: { label: "Data Center revenue", reported: { n_observations: 8 } } },
      watches: [{ id: 1, driver_id: "dc", label: "Data-center overcapacity", summary: "1 of 2 answerable conditions have fired; 1 have no print yet.", fired: 1, answered: 2, total: 3,
        conditions: [
          { id: "a", kind: "claims", note: "Capex guidance turns down at two or more customers (tier 1)", fired: true, status: "fired", detail: "2 of 3 counterparties read 'down': GOOGL, MSFT", last_print: { period: "2026-07-29" } },
          { id: "b", kind: "series", note: "Computer and electronics new orders down year on year (tier 2)", fired: false, status: "holding", detail: "+4.1% year on year", last_print: { period: "2026-07", value: 25100 }, source_url: "https://fred.stlouisfed.org/series/A34SNO" },
          { id: "c", kind: "series", note: "GPU rental rates down more than 30% year on year (tier 3)", fired: null, status: "unsourced" },
        ] }],
    } as unknown as import("@/lib/types").DriverConsultation;
    render(<WatchPanel c={c} capture={{ revisit_driver_id: "dc", revisit_relative_to_bar: true } as any} />);
    expect(screen.getByText("Your decision trigger")).toBeTruthy();
    expect(screen.getByText(/against what the price needs on the day it prints/)).toBeTruthy();
    expect(screen.getByText("Research monitors")).toBeTruthy();
    expect(screen.getByText(/do not replace or restate your decision trigger/)).toBeTruthy();
    expect(screen.getByText("Data-center overcapacity")).toBeTruthy();
    expect(screen.getByText(/2 of 3 counterparties read 'down'/)).toBeTruthy();
    expect(screen.getByText(/last print 2026-07 \(25100\)/)).toBeTruthy();
    expect(screen.getByText(/unsourced/)).toBeTruthy();
    expect(screen.getByText("source ↗").getAttribute("href")).toContain("A34SNO");
  });

  it("does not present a materially stale saved threshold as a current holding condition", async () => {
    const { WatchPanel } = await import("@/components/symbol/consult/blocks");
    const c = {
      symbol: "META",
      drivers: {
        apps: {
          label: "Family of Apps revenue",
          price_implied: { value: 0.328 },
          reported: { n_observations: 8 },
        },
      },
      watches: [{
        id: 1,
        driver_id: "apps",
        label: "Next growth print",
        conditions: [{
          id: "stale",
          kind: "series",
          note: "Next print clears the read's bar",
          fired: false,
          detail: "holding: 14.0%; fires >= 78.9%",
        }],
      }],
    } as unknown as import("@/lib/types").DriverConsultation;

    render(<WatchPanel c={c} />);
    expect(screen.getByText(/refresh needed/)).toBeTruthy();
    expect(screen.getByText(/current read uses \+32\.8%/)).toBeTruthy();
  });

  it("does not turn a single tagged claim into a directional evidence lean", async () => {
    const { DriverTable, FragileAssumptions } = await import("@/components/symbol/consult/blocks");
    const sparse = {
      ...base,
      drivers: { ...base.drivers!, revenue_growth: row("Revenue growth", { evidence_implied: { lean: "higher", for: 1, against: 0 } }) },
      evidence: { revenue_growth: { lean: "higher", for: 1, against: 0, claims: [{ claim_id: "one", polarity: "higher", text: "One claim" }] } },
    };
    const { rerender } = render(<DriverTable c={sparse as any} userValues={{}} onUserValue={() => undefined} editable />);
    expect(screen.getByText("not enough evidence to lean")).toBeTruthy();
    rerender(<FragileAssumptions c={sparse as any} />);
    expect(screen.queryByText(/filings and calls lean higher/)).toBeNull();
  });
});

describe("recording inputs at the review seat", () => {
  it("lists only the manual series, refuses a print without a source, and records one with it", async () => {
    const client = await import("@/lib/client");
    (client.getWatchSeries as any).mockResolvedValue({ ok: true, series: [
      { series_id: "gpu_rental_h100_hourly", label: "GPU rental rate", fetch: "manual", last_print: null },
      { series_id: "fred_a34sno", label: "FRED one", fetch: "fred" },
    ] });
    (client.recordWatchPrint as any).mockResolvedValue({ ok: true });
    const { fireEvent, waitFor } = await import("@testing-library/react");
    const { RecordInputs } = await import("@/components/symbol/consult/blocks");
    render(<RecordInputs symbol="NVDA" />);
    await waitFor(() => expect(screen.getByLabelText("watch series").querySelectorAll("option").length).toBe(2));
    const button = screen.getByText("Record print") as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText("watch series"), { target: { value: "gpu_rental_h100_hourly" } });
    fireEvent.change(screen.getByLabelText("print period"), { target: { value: "2026-09" } });
    fireEvent.change(screen.getByLabelText("print value"), { target: { value: "2.1" } });
    expect(button.disabled).toBe(true);                                             // no source yet
    fireEvent.change(screen.getByLabelText("print source"), { target: { value: "https://index/x" } });
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    await waitFor(() => expect(client.recordWatchPrint).toHaveBeenCalledWith("gpu_rental_h100_hourly", "2026-09", 2.1, "https://index/x"));
    expect(screen.getByText("Record vendor claim")).toBeTruthy();
  });
});

describe("arriving from the landing page's hero table", () => {
  it("seeds the You column from the carried rates, reprices on them once, and clears the key", async () => {
    const client = await import("@/lib/client");
    (client.repriceDrivers as any).mockResolvedValue({ ok: true, price: 120 });
    const { waitFor } = await import("@testing-library/react");
    sessionStorage.setItem("dawo_demo_you", JSON.stringify({ symbol: "ACME", values: { revenue_growth: 0.24 } }));
    render(<ConsultationPage symbol="ACME" initial={base} />);
    await waitFor(() => expect(client.repriceDrivers).toHaveBeenCalledWith("ACME", { revenue_growth: 0.24 }, "us"));
    expect((client.repriceDrivers as any).mock.calls.length).toBe(1);
    expect(sessionStorage.getItem("dawo_demo_you")).toBeNull();
  });

  it("ignores rates carried for a different name", async () => {
    const client = await import("@/lib/client");
    (client.repriceDrivers as any).mockClear();
    sessionStorage.setItem("dawo_demo_you", JSON.stringify({ symbol: "NVDA", values: { revenue_growth: 0.24 } }));
    render(<ConsultationPage symbol="ACME" initial={base} />);
    await new Promise((r) => setTimeout(r, 30));
    expect((client.repriceDrivers as any).mock.calls.length).toBe(0);
    expect(screen.queryByTestId("demo-strip")).toBeNull();                          // not a demo session
  });

  it("every read ends with the way to use it from an assistant", () => {
    render(<ConsultationPage symbol="ACME" initial={base} />);
    const exit = screen.getByTestId("connector-exit");
    expect(exit.querySelector("a")?.getAttribute("href")).toBe("/connect");
    expect(exit.textContent).toContain("Claude or ChatGPT");
  });

  it("in a demo session, says whose portfolio this is and links to it", () => {
    authDemo = true;
    try {
      render(<ConsultationPage symbol="ACME" initial={base} holding={{ qty: 10, avg_cost: 90, mkt_value: 1000, weight_pct: 29.4 } as any} />);
      const strip = screen.getByTestId("demo-strip");
      expect(strip.textContent).toContain("position, 29% of it");
      expect(strip.querySelector("a")?.getAttribute("href")).toBe("/#portfolio");
    } finally { authDemo = false; }
  });

  it("with expectations, the sentence is the front door and the driver table is its line-by-line numbers; the default revisit is relative to the bar", async () => {
    const client = await import("@/lib/client");
    (client.recordExaminedConviction as any).mockResolvedValue({ ok: true });
    const withX: any = { ...base, expectations: {
      sentence: { text: "For today's price to be right, Revenue growth has to grow about +12% next year, easing toward the long run after that, with every other line on its own trend.",
                  parts: { driver_id: "revenue_growth", label: "Revenue growth", unit: "pct", bar: 0.12, trend: 0.10, last_print: 0.12 } },
      ruler: [{ driver_id: "revenue_growth", label: "Revenue growth", unit: "pct", last_print: { value: 0.12, period_end: "2026-03-31", n: 8 }, trend: 0.10, street: null, price_needs: 0.12, alone_unreachable: false, unpriceable: false, scale: { min: -0.2, max: 0.6 } }],
      path: { driver_id: "revenue_growth", label: "Revenue growth", unit: "pct", years: [1, 2], price_needs: [0.12, 0.1], trend: [0.1, 0.09], last_print: { value: 0.12, period_end: "2026-03-31" } },
      against: { driver_id: "revenue_growth", label: "Revenue growth", bar: 0.12, unit: "pct", lines: [{ yardstick: "The last print", state: "at", detail: "x", source: "filing" }] } } };
    render(<ConsultationPage symbol="ACME" initial={withX} />);
    expect(screen.getByTestId("expectations-sentence").textContent).toContain("has to grow about +12% next year");
    expect(screen.getByTestId("driver-table-inline")).toBeTruthy();                    // one table: the driver table is the block's line-by-line numbers
    expect(screen.queryByTestId("the-numbers")).toBeNull();                            // the folded copy is gone
    expect(screen.queryByTestId("ruler")).toBeNull();                                  // and so is the ruler table it replaced
    expect((screen.getByRole("radio", { name: /against what the price needs that day/ }) as HTMLInputElement).checked).toBe(true);
    fireEvent.change(screen.getByLabelText("stance"), { target: { value: "hold" } });
    fireEvent.change(screen.getByLabelText("because"), { target: { value: "the bar is below the print" } });
    fireEvent.click(screen.getByText("Keep this view"));
    await waitFor(() => expect(client.recordExaminedConviction).toHaveBeenCalled());
    const body = (client.recordExaminedConviction as any).mock.calls[0][0];
    expect(body.revisit_driver_id).toBe("revenue_growth");
    expect(body.revisit_relative_to_bar).toBe(true);
    expect(body.revisit_condition).toContain("against what the price needs that day");
  });
});
