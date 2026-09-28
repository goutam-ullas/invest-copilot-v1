import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

vi.mock("@/lib/client", () => ({ getPortfolioMoves: vi.fn() }));

import { WhatMovedYou } from "@/components/portfolio/WhatMovedYou";
import { getPortfolioMoves } from "@/lib/client";

const move = (date: string, changePoints: number) => ({
  date,
  change: changePoints / 100,
  change_points: changePoints,
  coverage: 1,
  explained_enough: true,
  residual_points: 0,
  top_contributors: [
    { symbol: "NVDA", weight: 0.25, return: changePoints / 25, contribution_points: changePoints },
  ],
  breadth: { moved_with: 1, of: 1, broad: true },
  benchmark: {
    symbol: "SPY",
    change: 0,
    available: true,
    excess_points: changePoints,
    market_driven: false,
  },
});

const response = (moves: ReturnType<typeof move>[]) => ({
  ok: true,
  window: "ytd",
  symbols_priced: 1,
  symbols_held: 1,
  moves,
  threshold_pct: 1.5,
  basis: "Exact arithmetic on closing prices.",
});

describe("WhatMovedYou", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows the newest significant day first within the selected chart period", async () => {
    vi.mocked(getPortfolioMoves).mockResolvedValue(response([
      move("2026-03-31", -8.2),
      move("2026-09-22", 2.1),
    ]));

    render(<WhatMovedYou window="ytd" />);

    expect(await screen.findByText("What moved the portfolio")).toBeTruthy();
    expect(getPortfolioMoves).toHaveBeenCalledWith("ytd");
    expect(screen.getByText("YTD · newest first · moves over 1.5%")).toBeTruthy();

    const rows = screen.getAllByTestId("portfolio-move");
    expect(within(rows[0]).getByText(/Sep 22/)).toBeTruthy();
    expect(within(rows[1]).getByText(/Mar 31/)).toBeTruthy();
  });

  it("explains when the selected period has no qualifying move", async () => {
    vi.mocked(getPortfolioMoves).mockResolvedValue(response([]));

    render(<WhatMovedYou window="month" />);

    expect(await screen.findByText("No portfolio move exceeded 1.5% in 1M.")).toBeTruthy();
    expect(getPortfolioMoves).toHaveBeenCalledWith("month");
  });
});
