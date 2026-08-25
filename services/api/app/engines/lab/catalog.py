"""What the lab can price, and how far back each thing goes.

The catalog is deliberately explicit rather than discovered. Every asset
names the instrument standing in for it and carries the caveat that
instrument brings, because "commodities" is not a thing you can hold —
a particular swap-based UCITS ETF is, and its tracking behaviour is part
of the answer.

The spans are the important column. They differ by an order of magnitude:
a decade for the broad sleeves, a bit over a year for managed futures. A
lab that hid that would happily compute a Sharpe ratio from fourteen
monthly observations and print it to two decimals.
"""

from __future__ import annotations

CATALOG: list[dict] = [
    {
        "asset_id": "global_equity",
        "label": "Global equity",
        "family": "Equity",
        "description": "All-country, all-cap developed and emerging equity.",
        "instrument": "SPDR ACWI IMI (accumulating)",
        "file": "global-equity-spdr-acwi-imi-acc-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "us_equity",
        "label": "US large cap",
        "family": "Equity",
        "description": "The S&P 500.",
        "instrument": "iShares Core S&P 500 UCITS",
        "file": "sxr8-ishares-core-sp-500-ucits-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "us_small_cap",
        "label": "US small cap",
        "family": "Equity",
        "description": "The Russell 2000.",
        "instrument": "SPDR Russell 2000 UCITS",
        "file": "zprr-spdr-russell-2000-us-small-cap-ucits-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "em_equity",
        "label": "Emerging market equity",
        "family": "Equity",
        "description": "Emerging markets, all-cap.",
        "instrument": "iShares Core MSCI EM IMI UCITS",
        "file": "is3n-ishares-core-msci-em-imi-ucits-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "exus_equity",
        "label": "Developed ex-US equity",
        "family": "Equity",
        "description": "Developed markets outside the United States.",
        "instrument": "Xtrackers MSCI World ex-USA UCITS",
        "file": "exus-xtrackers-msci-world-ex-usa-ucits-adjusted_last.csv",
        "currency": "EUR",
        "caveat": (
            "This fund launched recently, so its history is short. Adding it "
            "shortens the window every other holding is measured over."
        ),
    },
    {
        "asset_id": "nominal_bonds",
        "label": "Government bonds",
        "family": "Bonds",
        "description": "Euro-area core government bonds.",
        "instrument": "iShares Core EUR Govt Bond UCITS",
        "file": "nominal-government-bonds-ishares-core-eur-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "inflation_linked",
        "label": "Inflation-linked bonds",
        "family": "Bonds",
        "description": "Euro-area index-linked government bonds.",
        "instrument": "iShares EUR Inflation Linked Govt Bond UCITS",
        "file": "inflation-bonds-ishares-eur-linked-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "gold",
        "label": "Gold",
        "family": "Real assets",
        "description": "Physically-backed gold.",
        "instrument": "iShares Physical Gold ETC",
        "file": "gold-ishares-physical-gold-etc-adjusted_last.csv",
        "currency": "EUR",
        "caveat": None,
    },
    {
        "asset_id": "commodities",
        "label": "Broad commodities",
        "family": "Real assets",
        "description": "A diversified commodity index.",
        "instrument": "iShares Diversified Commodity Swap UCITS",
        "file": "commodities-ishares-diversified-swap-de-adjusted_last.csv",
        "currency": "EUR",
        "caveat": (
            "Swap-based. The return comes from futures roll as much as spot, "
            "and it carries counterparty exposure the label does not mention."
        ),
    },
    {
        "asset_id": "managed_futures",
        "label": "Managed futures",
        "family": "Alternatives",
        "description": "A trend-following managed futures fund.",
        "instrument": "iMGP DBi Managed Futures (EUR)",
        "file": "managed-futures-imgp-r-eur-adjusted_last.csv",
        "currency": "EUR",
        "caveat": (
            "Barely over a year of history. That is far too short to say "
            "anything about long-run return, and it has not lived through a "
            "single equity bear market — which is the only period anyone holds "
            "this for. Adding it collapses the window for the whole mix."
        ),
    },
    {
        "asset_id": "cash",
        "label": "Cash",
        "family": "Cash",
        "description": "Euro overnight deposit rate.",
        "instrument": "Xtrackers EUR Overnight Rate Swap UCITS",
        "file": "cash-xtrackers-eur-overnight-1c-adjusted_last.csv",
        "currency": "EUR",
        "is_cash": True,
        "caveat": None,
    },
]

BY_ID = {entry["asset_id"]: entry for entry in CATALOG}

FAMILY_ORDER = ("Equity", "Bonds", "Real assets", "Alternatives", "Cash")

# Asset classes people will ask for that this lab cannot price, and why. Named
# so a missing thing reads as a stated absence rather than an oversight.
NOT_PRICED = {
    "quality_value": (
        "Quality-value is measured in the research as an *overlay on equity* — a "
        "dose of the equity sleeve, not a sleeve of its own — so it has no "
        "standalone return series to sit beside these. It is available as a dial "
        "on the global equity sleeve instead, which is how it was measured."
    ),
    "private_equity": "No return series, and reported marks are not returns.",
    "real_estate": "No series in the warehouse that is not already inside global equity.",
    "crypto": "Not in the research universe.",
}
