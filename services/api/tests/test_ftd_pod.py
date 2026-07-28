"""FTD short-interest pod — pure helpers (no DB). PIT lag, L/S direction, tradability guard. See app/evals/ftd_pod.py."""
from app.evals import ftd_pod as fp


def test_ym_minus_wraps_years():
    assert fp._ym_minus("2020-03", 2) == "2020-01"
    assert fp._ym_minus("2020-01", 1) == "2019-12"
    assert fp._ym_minus("2020-02", 14) == "2018-12"


def test_intensity_is_pit_lagged():
    # FTD present right up to the anchor month; intensity must use only months >= LAG_MONTHS before the anchor.
    # newest usable month for anchor 2020-06 with LAG_MONTHS=2 is 2020-04; window = 2020-04/03/02.
    ftd = {"AAA": {f"2020-{m:02d}": 1000.0 for m in range(1, 7)}}     # incl. 2020-05, 2020-06 (must be ignored)
    adv = {"AAA": {f"2020-{m:02d}": 2_000_000.0 for m in range(1, 7)}}
    out = fp._intensity_at("2020-06", ftd, adv)
    assert "AAA" in out
    # if it had (illegally) used the same-month FTD it would still be 1000/2e6 here; make the lagged months
    # DIFFERENT to prove PIT: zero out the recent (illegal) months, keep the legal window nonzero
    ftd2 = {"AAA": {"2020-02": 900.0, "2020-03": 900.0, "2020-04": 900.0, "2020-05": 9e9, "2020-06": 9e9}}
    out2 = fp._intensity_at("2020-06", ftd2, adv)
    assert abs(out2["AAA"] - 900.0 / 2_000_000.0) < 1e-12       # the 9e9 recent months are NOT used


def test_intensity_needs_full_window_and_liquidity():
    ftd = {"THIN": {"2020-04": 1000.0}}                          # only 1 month -> < LOOKBACK_MONTHS
    adv = {"THIN": {"2020-04": 2_000_000.0}}
    assert "THIN" not in fp._intensity_at("2020-06", ftd, adv)
    illiquid = {"ILQ": {f"2020-0{m}": 1000.0 for m in (2, 3, 4)}}
    adv2 = {"ILQ": {f"2020-0{m}": 100.0 for m in (2, 3, 4)}}     # ADV below the floor
    assert "ILQ" not in fp._intensity_at("2020-06", illiquid, adv2)


def test_ls_shorts_high_intensity_longs_low():
    intensity = {f"S{i}": i / 100.0 for i in range(1, 10)}       # S9 highest intensity
    w = fp._ls_weights(intensity)
    assert w.get("S9", 0) < 0 and w.get("S1", 0) > 0            # high FTD -> short, low -> long
    assert abs(sum(w.values())) < 1e-9                          # dollar-neutral
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9    # gross 1


def test_tradability_guard_drops_extreme_tail():
    intensity = {"MEME": 5.0, "A": 0.01, "B": 0.02, "C": 0.03, "D": 0.04, "E": 0.05, "F": 0.06}
    w_all = fp._ls_weights(intensity, exclude_extreme=False)
    w_trad = fp._ls_weights(intensity, exclude_extreme=True)
    assert "MEME" in w_all and w_all["MEME"] < 0                # untradable meme is shorted in the raw book
    assert "MEME" not in w_trad                                 # ...and excluded from the tradable book
