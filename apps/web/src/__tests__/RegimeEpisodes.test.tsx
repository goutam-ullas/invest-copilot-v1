import React from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { episodesForRegime } from "@/lib/regimeEpisodes";
import { RegimeHeaderStrip } from "@/components/macro/RegimeHeaderStrip";

describe("regime episode mapping", () => {
  it("maps the current cycle label to inspectable historical periods", () => {
    const episodes = episodesForRegime("late_cycle");
    expect(episodes.map((episode) => episode.window)).toContain("2006-2007");
    expect(episodes[0].why).toMatch(/policy|leadership|credit/i);
  });

  it("renders episodes as analogues rather than forecasts", () => {
    render(
      <RegimeHeaderStrip
        regime={{
          regime: "late_cycle",
          recession_prob: 34.2,
          expansion_score: null,
          rate_trend: null,
          active_signals: [],
        }}
        indicators={[]}
        asof={{ panel_date: "2026-09-22", regime_date: null }}
      />,
    );

    expect(screen.getByText("Periods to inspect:")).toBeTruthy();
    expect(screen.getByText(/2006-2007/)).toBeTruthy();
    expect(screen.getByText(/analogues, not forecasts/)).toBeTruthy();
  });
});
