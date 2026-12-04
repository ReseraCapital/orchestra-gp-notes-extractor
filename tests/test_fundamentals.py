"""Deterministic tests for the fundamentals grid (no network).

The model half of `gp_notes/extraction/fundamentals.py` is exercised by running the pipeline;
what is tested here is everything that decides whether a model-supplied figure
is ALLOWED into the column, and every number the column computes itself:

  - verbatim verification against the row's own TABLE_DATA
  - the currency-symbol case the shared tokenizer cannot see
  - the net-debt label guard and its sign convention
  - margin / growth / leverage derivation

Usage:
    pytest tests/test_fundamentals.py   (or: python -m tests.test_fundamentals)
"""

import sys


from gp_notes.extraction.fundamentals import (  # noqa: E402
    _label_ok,
    _resolve_labeled,
    _resolve_ownership,
    holding_ownership,
    _resolve_net_debt,
    _verified_number,
    build_grid,
    source_keys,
    verified_periods,
)


def _check(cond: bool, label: str, failures: list) -> None:
    print(f"  {'PASS' if cond else 'FAIL'}  {label}")
    if not cond:
        failures.append(label)


# A trimmed ABRY-shaped row: fiscal-year financial summary + a valuation
# bridge that writes net debt as a deduction.
TABLE = """### Acme — Financial Summary

| | 2023 | 2024 | 2025 |
|---|---|---|---|
| Revenue | $248,443,000 | $276,848,000 | $273,389,000 |
| Adj. EBITDA | $29,024,000 | $48,530,000 | $56,928,000 |
| Net Debt / LTM EBITDA | 11.5x | 7.3x | 6.3x |

### Acme — Valuation Detail
| Enterprise Value | $903,000,000 |
| Less: Net Debt | ($339,820,000) |
"""

PERIODS = [
    {"label": "FY2025", "slot": "current", "basis": "FY", "period_end": "2025-12-31",
     "is_estimate": False,
     "revenue": "273389000", "ebitda": "56928000", "net_debt": "339820000",
     "net_debt_label": "Less: Net Debt", "net_leverage": "6.3x"},
    {"label": "FY2024", "slot": "prior_year", "basis": "FY", "period_end": "2024-12-31",
     "is_estimate": False,
     "revenue": "276848000", "ebitda": "48530000", "net_debt": None,
     "net_debt_label": None, "net_leverage": "7.3x"},
    {"label": "FY2023", "slot": "other", "basis": "FY", "period_end": "2023-12-31",
     "is_estimate": False,
     "revenue": "248443000", "ebitda": "29024000", "net_debt": None,
     "net_debt_label": None, "net_leverage": "11.5x"},
]


def test_verbatim_guard(failures: list) -> None:
    print("\nVerbatim verification against the source table:")
    keys = source_keys(TABLE)
    _check(_verified_number("273389000", keys) == 273389000.0,
           "a figure printed in the table verifies", failures)
    _check(_verified_number("999999999", keys) is None,
           "a figure absent from the table is dropped", failures)
    _check(_verified_number(None, keys) is None, "null is dropped", failures)
    _check(_verified_number("n/a", keys) is None, "non-numeric is dropped", failures)


def test_currency_symbols(failures: list) -> None:
    print("\nCurrency symbol between '(' and the digits:")
    # The shared tokenizer only tolerates "$", so these would otherwise scan as
    # no number at all and every non-USD figure would be dropped as unverified.
    for text, val, label in [
        ("| Less: Net Debt | (€244,009,000) |", 244009000.0, "euro"),
        ("| Less: Net Debt | (£1,500,000) |", 1500000.0, "sterling"),
        ("| Less: Net Debt | (SEK 244,009,000) |", 244009000.0, "alpha code"),
        ("| Less: Net Debt | ($339,820,000) |", 339820000.0, "dollar (unchanged)"),
    ]:
        _check(_verified_number(str(int(val)), source_keys(text)) == val,
               f"{label} figure verifies", failures)


def test_net_debt_guard(failures: list) -> None:
    print("\nNet-debt label guard and sign convention:")
    cases = [
        ("339820000", "Less: Net Debt", "| Less: Net Debt | ($339,820,000) |",
         339820000.0, "'Less:' bridge deduction stores a positive magnitude"),
        ("-2272177000", "Less: Net Debt", "| Less: Net Debt | ($2,272,177,000) |",
         2272177000.0, "a parenthesised deduction is not a negative"),
        ("305000000", "Total Net Debt", "| Total Net Debt | $305,000,000 |",
         305000000.0, "a plain net-debt label keeps its sign"),
        ("-50000000", "Net Cash", "| Net Cash | ($50,000,000) |",
         -50000000.0, "net cash is stored as negative net debt"),
        ("61731000", "Total Value", "| Total Value | $61,731,000 |",
         None, "a verbatim figure off an unrelated line is rejected"),
        ("305000000", None, "| Total Net Debt | $305,000,000 |",
         None, "an unlabelled figure is rejected"),
        ("999", "Net Debt", "| Net Debt | $305,000,000 |",
         None, "a labelled figure absent from the table is still rejected"),
    ]
    for raw, label, src, expected, desc in cases:
        _check(_resolve_net_debt(raw, label, source_keys(src)) == expected, desc, failures)


def test_grid(failures: list) -> None:
    print("\nGrid construction and derived rows:")
    grid = build_grid({"periods": PERIODS}, TABLE, "2025-12-31")
    rows = {
        line.split("|")[1].strip(): [c.strip() for c in line.split("|")[2:-1]]
        for line in grid.split("\n") if line.startswith("|") and "---" not in line
    }
    _check(rows["Metric"][0] == "FY2025", "first column is the as-of period", failures)
    _check(rows["Metric"][1] == "FY2024",
           "columns are named by canonical token alone", failures)
    _check(rows["Revenue"][0] == "273,389,000", "revenue rendered with separators", failures)
    # The GP printed 20.8% / 17.5% / 11.7% — deriving must reproduce them.
    _check(rows["EBITDA Margin"] == ["20.8%", "17.5%", "11.7%"],
           "derived margin matches the GP's own printed margins", failures)
    _check(rows["Net Leverage"] == ["6.3x", "7.3x", "11.5x"],
           "printed leverage is used verbatim", failures)
    _check(rows["Revenue Growth"][0] == "-1.2%", "revenue growth is year-over-year", failures)
    _check(rows["EBITDA Growth"][0] == "17.3%", "EBITDA growth is year-over-year", failures)
    _check(rows["Revenue Growth"][1] == "11.4%",
           "growth is filled for every column with a year-earlier comparable", failures)
    _check(rows["Revenue Growth"][2] == "—",
           "...and blank for the oldest column, which has nothing behind it", failures)

    print("\nEvery holding gets the same rows:")
    sparse = build_grid(
        {"periods": [{"label": "FY2025", "slot": "current", "basis": "FY",
                      "period_end": "2025-12-31", "revenue": "273389000",
                      "ebitda": None, "net_debt": None, "net_debt_label": None,
                      "net_leverage": None}]},
        TABLE, "2025-12-31")
    metrics = [l.split("|")[1].strip() for l in sparse.split("\n")
               if l.startswith("|") and "---" not in l]
    _check(metrics == ["Metric", "Currency", "Fund Ownership %", "Revenue", "EBITDA",
                       "EBITDA Margin", "Net Debt", "Net Leverage", "EV", "EV/EBITDA",
                       "Revenue Growth", "EBITDA Growth"],
           "a sparse holding still carries the full fixed row set", failures)

    print("\nLeverage derived when the report doesn't print it:")
    derived = build_grid(
        {"periods": [{"label": "FY2025", "slot": "current", "basis": "FY",
                      "period_end": "2025-12-31", "revenue": "273389000",
                      "ebitda": "56928000", "net_debt": "339820000",
                      "net_debt_label": "Less: Net Debt", "net_leverage": None}]},
        TABLE, "2025-12-31")
    lev = [l for l in derived.split("\n") if l.startswith("| Net Leverage")][0]
    _check("6.0x" in lev, "leverage falls back to net debt / EBITDA", failures)

    print("\nNo fundamentals disclosed:")
    _check(build_grid({"periods": []}, TABLE, "2025-12-31") == "",
           "no periods yields an empty cell, not an empty grid", failures)
    _check(build_grid(
        {"periods": [{"label": "FY2025", "slot": "current", "basis": "FY",
                      "period_end": "2025-12-31", "revenue": "999999999",
                      "ebitda": None, "net_debt": None, "net_debt_label": None,
                      "net_leverage": None}]}, TABLE, "2025-12-31") == "",
        "a grid whose every figure failed verification is suppressed", failures)


# A part-year column printed beside full fiscal years. Dividing 7 months of
# revenue by 12 months of it reads as a collapse — this pairing must be
# rejected outright rather than reported.
PARTIAL_TABLE = """### Arena Energy — Historical Financial Performance
| YEAR | REVENUE | EBITDA |
| 2024 | $549,200,000 | $267,400,000 |
| 2025 7M | $295,200,000 | $137,400,000 |
"""

PARTIAL_PERIODS = [
    {"label": "2025 7M", "slot": "current", "basis": "YTD", "period_end": "2025-07-31",
     "months": 7,
     "revenue": "295200000", "ebitda": "137400000", "net_debt": None,
     "net_debt_label": None, "net_leverage": None},
    {"label": "FY2024", "slot": "prior_year", "basis": "FY", "period_end": "2024-12-31",
     "is_estimate": False,
     "revenue": "549200000", "ebitda": "267400000", "net_debt": None,
     "net_debt_label": None, "net_leverage": None},
]


def test_period_comparability(failures: list) -> None:
    print("\nGrowth only between like-for-like periods:")
    vals = verified_periods({"periods": PARTIAL_PERIODS}, PARTIAL_TABLE)
    _check(vals[0]["revenue_growth"] is None,
           "a part-year current vs a full prior year reports no revenue growth", failures)
    _check(vals[0]["ebitda_growth"] is None,
           "...and no EBITDA growth", failures)
    _check(vals[1]["slot"] == "other",
           "the mismatched period is demoted out of the Prior Year slot", failures)
    _check(vals[1]["revenue_growth"] is None,
           "the mismatched period carries no growth of its own either", failures)
    grid = build_grid({"periods": PARTIAL_PERIODS}, PARTIAL_TABLE, "2025-09-30")
    _check(grid.split("\n")[0].split("|")[2].strip() == "7M2025",
           "the part-year column is named 7M2025, not by the model's prose", failures)
    _check(grid.count("$") == 0 and "295,200,000" in grid,
           "the raw figures are still reported", failures)

    print("\n  same basis, one year apart:")
    ok = verified_periods({"periods": [
        dict(PARTIAL_PERIODS[0], basis="YTD"),
        dict(PARTIAL_PERIODS[1], label="2024 7M", basis="YTD",
             period_end="2024-07-31", months=7, slot="other"),
    ]}, PARTIAL_TABLE)
    _check(ok[0]["revenue_growth"] is not None,
           "a matching part-year comparable DOES yield growth", failures)
    _check(ok[1]["slot"] == "prior_year",
           "...and is promoted into the Prior Year slot even if the model didn't tag it",
           failures)

    print("\n  two years apart, same basis:")
    far = verified_periods({"periods": [
        PARTIAL_PERIODS[0],
        dict(PARTIAL_PERIODS[1], basis="YTD", period_end="2023-07-31", months=7),
    ]}, PARTIAL_TABLE)
    _check(far[0]["revenue_growth"] is None,
           "a two-year gap is not a year-over-year comparable", failures)


HISTORY_TABLE = """### Acme — Historical Financial Performance
| Period | Revenue | EBITDA |
| FY2023 | $248,443,000 | $29,024,000 |
| FY2024 | $276,848,000 | $48,530,000 |
| 6M 2025 | $130,000,000 | $24,000,000 |
| 6M 2024 | $121,000,000 | $20,000,000 |
"""


def _hist(label, basis, end, rev, ebitda, slot="other", months=None):
    return {"label": label, "slot": slot, "basis": basis, "period_end": end,
            "months": months, "is_estimate": False,
            "revenue": rev, "ebitda": ebitda, "net_debt": None,
            "net_debt_label": None, "net_leverage": None}


def test_full_history(failures: list) -> None:
    print("\nFull history, mixed period bases:")
    # Deliberately shuffled, and the newest column is a six-month stub sitting
    # beside full fiscal years — the shape the user's reports actually take.
    vals = verified_periods({"periods": [
        _hist("FY2024", "FY", "2024-12-31", "276848000", "48530000"),
        _hist("6M 2025", "YTD", "2025-06-30", "130000000", "24000000", slot="current", months=6),
        _hist("FY2023", "FY", "2023-12-31", "248443000", "29024000"),
        _hist("6M 2024", "YTD", "2024-06-30", "121000000", "20000000", months=6),
    ]}, HISTORY_TABLE)

    _check([v["period"] for v in vals] == ["6M2025", "FY2024", "6M2024", "FY2023"],
           "current column first, then newest to oldest", failures)
    _check(vals[0]["slot"] == "current" and vals[2]["slot"] == "prior_year",
           "the prior-year tag lands on the matching 6M column, not the nearer FY", failures)
    _check(abs(vals[0]["revenue_growth"] - 7.4380) < 0.01,
           "the stub column grows against the stub a year earlier", failures)
    _check(abs(vals[1]["revenue_growth"] - 11.4302) < 0.01,
           "the FY column grows against the FY a year earlier", failures)
    _check(vals[2]["revenue_growth"] is None and vals[3]["revenue_growth"] is None,
           "the oldest column of each basis has nothing to grow against", failures)

    grid = build_grid({"periods": [
        _hist("6M 2025", "YTD", "2025-06-30", "130000000", "24000000", slot="current", months=6),
        _hist("FY2024", "FY", "2024-12-31", "276848000", "48530000"),
        _hist("6M 2024", "YTD", "2024-06-30", "121000000", "20000000", months=6),
        _hist("FY2023", "FY", "2023-12-31", "248443000", "29024000"),
    ]}, HISTORY_TABLE, "2025-06-30")
    header = grid.split("\n")[0]
    _check("| 6M2025 | FY2024 | 6M2024 | FY2023 |" in header,
           "each column is named by its own canonical token", failures)
    _check(header.count("|") == 6, "every disclosed period becomes a column", failures)


# A report that was NOT expanded upstream: the figures are printed in millions.
# Read as dollars they land beside another holding's full dollars and the
# column stops being comparable — the failure the period-consistency QA caught.
MILLIONS_TABLE = """### PayFacto — Financial Summary ($ in millions)
| | FY2023 | FY2024 |
|---|---|---|
| Revenue | 56.6 | 94.2 |
| Adj. EBITDA | 0.8 | 6.6 |
"""


def test_unit_scale(failures: list) -> None:
    print("\nShorthand tables are scaled to full dollars:")
    periods = [
        {"label": "FY2024", "slot": "current", "basis": "FY", "period_end": "2024-12-31",
         "is_estimate": False, "units": "millions", "revenue": "94.2", "ebitda": "6.6",
         "net_debt": None, "net_debt_label": None, "net_leverage": None},
        {"label": "FY2023", "slot": "prior_year", "basis": "FY", "period_end": "2023-12-31",
         "is_estimate": False, "units": "millions", "revenue": "56.6", "ebitda": "0.8",
         "net_debt": None, "net_debt_label": None, "net_leverage": None},
    ]
    vals = verified_periods({"periods": periods}, MILLIONS_TABLE)
    _check(vals[0]["revenue"] == 94_200_000.0, "a millions figure becomes full dollars", failures)
    _check(vals[1]["ebitda"] == 800_000.0, "...including sub-1.0 figures", failures)
    _check(abs(vals[0]["ebitda_margin"] - 7.0064) < 0.01,
           "margin is unaffected by scaling (a ratio of two scaled figures)", failures)
    _check(abs(vals[0]["revenue_growth"] - 66.4311) < 0.01,
           "growth is unaffected by scaling", failures)

    print("\n  a table already in full dollars is never re-scaled:")
    full = verified_periods({"periods": [dict(periods[0], units="millions",
                                              revenue="94200000", ebitda="6600000")]},
                            "| Revenue | 94,200,000 |\n| Adj. EBITDA | 6,600,000 |")
    _check(full[0]["revenue"] == 94_200_000.0,
           "a nine-digit figure survives a wrong 'millions' reading", failures)

    print("\n  one full-dollar figure proves the whole table is full dollars:")
    # $200,000 of EBITDA beside $300m of revenue: scaling per cell would turn
    # the small one into $200bn. The largest magnitude in the grid arbitrates.
    mixed = verified_periods({"periods": [
        {"label": "FY2020", "slot": "current", "basis": "FY", "period_end": "2020-12-31",
         "is_estimate": False, "units": "millions", "revenue": "300300000", "ebitda": "200000",
         "net_debt": None, "net_debt_label": None, "net_leverage": None},
    ]}, "| Revenue | 300,300,000 |\n| EBITDA | 200,000 |")
    _check(mixed[0]["ebitda"] == 200_000.0,
           "a small full-dollar figure is not scaled by its large neighbour's table",
           failures)
    _check(mixed[0]["revenue"] == 300_300_000.0, "...and the large one is untouched", failures)

    print("\n  net debt is arbitrated separately from the operating figures:")
    # One TABLE_DATA blob concatenates a millions operating summary with a
    # full-dollar valuation bridge. A large net debt must not suppress scaling
    # of the revenue/EBITDA it has nothing to do with.
    split = verified_periods({"periods": [
        {"label": "FY2023", "slot": "current", "basis": "FY", "period_end": "2023-12-31",
         "is_estimate": False, "units": "millions", "revenue": "30.8", "ebitda": "9.9",
         "net_debt": "45000000", "net_debt_label": "Less: Net Debt",
         "net_leverage": None},
    ]}, "| Revenue | 30.8 |\n| EBITDA | 9.9 |\n| Less: Net Debt | ($45,000,000) |")
    _check(split[0]["revenue"] == 30_800_000.0,
           "operating figures still scale beside a full-dollar net debt", failures)
    _check(split[0]["net_debt"] == 45_000_000.0, "...and the net debt is left alone", failures)

    print("\n  the table caption outranks the model:")
    cap = verified_periods({"periods": [dict(periods[0], units="actual",
                                             revenue="40894", ebitda="14074")]},
                           "### Financial Summary ($ in thousands)\n| Revenue | 40,894 |\n| EBITDA | 14,074 |")
    _check(cap[0]["revenue"] == 40_894_000.0,
           "a 'thousands' caption scales even when the model said actual", failures)


def test_currency(failures: list) -> None:
    print("\nCurrency is stated once per column, not per figure:")
    euro = """### AA Ireland — Financial Summary
| Revenue | €111,620,000 | €86,027,000 |
| Adj. EBITDA | €43,058,000 | €33,123,000 |
"""
    periods = [
        {"label": "FY2025", "slot": "current", "basis": "FY", "period_end": "2025-12-31",
         "revenue": "111620000", "ebitda": "43058000", "net_debt": None,
         "net_debt_label": None, "net_leverage": None},
        {"label": "FY2024", "slot": "other", "basis": "FY", "period_end": "2024-12-31",
         "revenue": "86027000", "ebitda": "33123000", "net_debt": None,
         "net_debt_label": None, "net_leverage": None},
    ]
    vals = verified_periods({"periods": periods}, euro)
    _check(vals[0]["currency"] == "EUR",
           "a euro table is read as EUR from its symbol", failures)
    _check(vals[0]["revenue"] == 111_620_000.0,
           "...and the figures stay bare numbers, not symbol-prefixed strings", failures)

    told = verified_periods({"periods": [dict(periods[0], currency="GBP")]}, euro)
    _check(told[0]["currency"] == "GBP", "an explicit ISO code wins over the symbol", failures)

    usd = verified_periods({"periods": [dict(periods[0])]},
                           "| Revenue | $111,620,000 |")
    _check(usd[0]["currency"] == "USD", "a bare dollar table is USD", failures)

    grid = build_grid({"periods": periods}, euro, "2025-12-31")
    _check(grid.split("\n")[2].startswith("| Currency | EUR |"),
           "Currency is the first metric row, in the same place for every holding",
           failures)


# Enterprise value and its multiple share their tables with three lookalikes:
# equity value, the fund's own "Total Value" position, and the return multiple
# on invested capital. All three are the right order of magnitude and would
# verify verbatim, so only the source label separates them.
EV_TABLE = """### Illumifin — Financial Summary
| | 2025 |
| Revenue | $273,389,000 |
| Adj. EBITDA | $56,928,000 |

### Illumifin — Valuation Detail
| Enterprise Value | $903,000,000 |
| Less: Net Debt | ($339,820,000) |
| Equity Value at 12/31/25 | $563,180,000 |
| Total Value | $203,274,000 |
| Valuation Multiple | 12.0x |
| Implied Multiple | 15.9x LTM Adjusted EBITDA |
| TEV / EBITDA (LTM) | 11.7x |
| Revenue Multiple | 2.6x LTM Net Revenue |
"""


def _ev_period(**kw):
    base = dict(label="FY2025", slot="current", basis="FY", period_end="2025-12-31",
                revenue="273389000", ebitda="56928000", net_debt=None,
                net_debt_label=None, net_leverage=None, ev=None, ev_label=None,
                ev_ebitda=None, ev_ebitda_label=None)
    base.update(kw)
    return base


def test_ev(failures: list) -> None:
    print("\nEnterprise value:")
    keys = source_keys(EV_TABLE)
    _check(_resolve_labeled("ev", "903000000", "Enterprise Value", keys) == 903_000_000.0,
           "an 'Enterprise Value' label is accepted", failures)
    _check(_resolve_labeled("ev", "903000000", "Total Enterprise Value (TEV)", keys)
           == 903_000_000.0, "so is 'TEV'", failures)
    for label, why in [
        ("Equity Value at 12/31/25", "equity value is not enterprise value"),
        ("Total Value", "the fund's Total Value position is not enterprise value"),
        ("Fund VI Total Value", "a fund-level total is not enterprise value"),
        ("Unrealized Value", "unrealized value is not enterprise value"),
        (None, "an unlabelled figure is rejected"),
    ]:
        _check(_resolve_labeled("ev", "203274000", label, keys) is None, why, failures)

    print("\nEV/EBITDA:")
    _check(_resolve_labeled("ev_ebitda", "15.9x",
                            "Implied Multiple: 15.9x LTM Adjusted EBITDA", keys) == 15.9,
           "an 'Implied Multiple' of EBITDA is accepted", failures)
    _check(_resolve_labeled("ev_ebitda", "15.9x", "EV/EBITDA", keys) == 15.9,
           "so is a plain 'EV/EBITDA' heading", failures)
    for raw, label, why in [
        ("12.0x", "Valuation Multiple", "a return multiple on invested capital is rejected"),
        ("12.0x", "Gross MOIC", "so is Gross MOIC"),
        ("2.6x", "Implied Multiple: 2.6x LTM Net Revenue", "a revenue multiple is rejected"),
        ("2.6x", "Implied Multiple: 1.3x Tangible Book Value", "so is a book-value multiple"),
        ("15.9x", None, "an unlabelled multiple is rejected"),
    ]:
        _check(_resolve_labeled("ev_ebitda", raw, label, keys) is None, why, failures)

    print("\n  imputed from EV and EBITDA when not printed:")
    vals = verified_periods({"periods": [_ev_period(
        ev="903000000", ev_label="Enterprise Value")]}, EV_TABLE)
    _check(abs(vals[0]["ev_ebitda"] - 15.8618) < 0.001,
           "EV/EBITDA is computed as EV / EBITDA", failures)
    _check(vals[0]["ev_ebitda_derived"] is True, "...and flagged as derived", failures)

    print("\n  a printed multiple is preferred over the imputed one:")
    vals = verified_periods({"periods": [_ev_period(
        ev="903000000", ev_label="Enterprise Value", ev_ebitda="15.9x",
        ev_ebitda_label="Implied Multiple: 15.9x LTM Adjusted EBITDA")]}, EV_TABLE)
    _check(vals[0]["ev_ebitda"] == 15.9 and vals[0]["ev_ebitda_derived"] is False,
           "the GP's own multiple wins", failures)

    print("\n  negative EBITDA yields no multiple rather than a negative one:")
    neg = verified_periods({"periods": [_ev_period(
        ebitda="-2600000", ev="903000000", ev_label="Enterprise Value")]},
        EV_TABLE + "\n| Adj. EBITDA | ($2,600,000) |")
    _check(neg[0]["ev_ebitda"] is None, "no multiple off a negative EBITDA", failures)

    print("\n  a multiple is only imputed off a twelve-month EBITDA:")
    # Recovery Point: $220m EV against one quarter's $4.9m EBITDA reads 45x;
    # against the LTM figure it is ~12x. A stub column gets no imputed multiple.
    stub = verified_periods({"periods": [_ev_period(
        label="3M2026", basis="YTD", period_end="2026-03-31", months=3,
        revenue="273389000", ebitda="56928000",
        ev="903000000", ev_label="Enterprise Value")]}, EV_TABLE)
    _check(stub[0]["ev_ebitda"] is None,
           "a 3-month column gets no imputed EV/EBITDA", failures)
    _check(stub[0]["ev"] == 903_000_000.0, "...but EV itself is still reported", failures)

    qtr = verified_periods({"periods": [_ev_period(
        label="QTR2026Q1", basis="QTR", period_end="2026-03-31",
        ev="903000000", ev_label="Enterprise Value")]}, EV_TABLE)
    _check(qtr[0]["ev_ebitda"] is None, "nor does a standalone quarter", failures)

    printed = verified_periods({"periods": [_ev_period(
        label="3M2026", basis="YTD", period_end="2026-03-31", months=3,
        ev_ebitda="11.7x", ev_ebitda_label="TEV / EBITDA (LTM)")]}, EV_TABLE)
    _check(printed[0]["ev_ebitda"] == 11.7,
           "a multiple the GP printed on a stub column is still kept", failures)

    print("\n  EV is imputed back from a printed multiple:")
    # Many reports print "Implied Multiple ... EBITDA" and never state
    # enterprise value outright, so the two fields fill each other in.
    back = verified_periods({"periods": [_ev_period(
        label="LTM2023Q2", basis="LTM", period_end="2023-06-30",
        ev_ebitda="15.9x",
        ev_ebitda_label="Implied Multiple: 15.9x LTM Adjusted EBITDA")]}, EV_TABLE)
    _check(back[0]["ev"] == 15.9 * 56_928_000.0,
           "EV is computed as the multiple x EBITDA", failures)
    _check(back[0]["ev_derived"] is True and back[0]["ev_ebitda_derived"] is False,
           "EV is flagged derived, the multiple is not", failures)

    print("\n  but not off a multiple quoted on a different EBITDA:")
    for label, why in [
        ("Implied Multiple: 13.4x NTM December 2026 Adjusted EBITDA",
         "a forward (NTM) multiple does not yield EV"),
        ("Implied Multiple: 19.3x November LTM 2025 RR Adj. EBITDA",
         "nor does a run-rate multiple"),
        ("Implied Multiple: 7.8x LTM Nov. 2025 Norm. Adj. EBITDA",
         "nor a normalized-EBITDA multiple"),
    ]:
        alt = verified_periods({"periods": [_ev_period(
            label="LTM2023Q2", basis="LTM", period_end="2023-06-30",
            ev_ebitda="15.9x", ev_ebitda_label=label)]}, EV_TABLE)
        _check(alt[0]["ev"] is None, why, failures)
        _check(alt[0]["ev_ebitda"] == 15.9, "...though the multiple itself is kept", failures)

    print("\n  and not off a stub column, nor from a multiple we derived:")
    stub_back = verified_periods({"periods": [_ev_period(
        label="3M2026", basis="YTD", period_end="2026-03-31", months=3,
        ev_ebitda="15.9x", ev_ebitda_label="EV/EBITDA")]}, EV_TABLE)
    _check(stub_back[0]["ev"] is None,
           "a 3-month EBITDA is not a valid base for imputing EV", failures)

    round_trip = verified_periods({"periods": [_ev_period(
        ev="903000000", ev_label="Enterprise Value")]}, EV_TABLE)
    _check(round_trip[0]["ev"] == 903_000_000.0 and round_trip[0]["ev_derived"] is False,
           "a reported EV is never overwritten by a round trip through its own multiple",
           failures)

    print("\n  the third leg: EBITDA from EV and the printed multiple:")
    # Any two of {EV, EBITDA, EV/EBITDA} must give the third.
    tri = verified_periods({"periods": [_ev_period(
        ebitda=None, ev="903000000", ev_label="Enterprise Value",
        ev_ebitda="15.9x",
        ev_ebitda_label="Implied Multiple: 15.9x LTM Adjusted EBITDA")]}, EV_TABLE)
    _check(tri[0]["ebitda"] is not None
           and abs(tri[0]["ebitda"] - 903_000_000 / 15.9) < 1,
           "EBITDA is computed as EV / multiple", failures)
    _check(tri[0]["ebitda_derived"] is True, "...and flagged as derived", failures)
    _check(tri[0]["ebitda_margin"] is not None,
           "...and feeds the margin, so the row is not half-blank", failures)

    print("\n  with the same guards as the other two legs:")
    stub3 = verified_periods({"periods": [_ev_period(
        label="3M2026", basis="YTD", period_end="2026-03-31", months=3, ebitda=None,
        ev="903000000", ev_label="Enterprise Value", ev_ebitda="15.9x",
        ev_ebitda_label="Implied Multiple: 15.9x LTM Adjusted EBITDA")]}, EV_TABLE)
    _check(stub3[0]["ebitda"] is None,
           "a part-year column yields no implied EBITDA", failures)
    alt3 = verified_periods({"periods": [_ev_period(
        ebitda=None, ev="903000000", ev_label="Enterprise Value", ev_ebitda="15.9x",
        ev_ebitda_label="Implied Multiple: 13.4x NTM December 2026 Adjusted EBITDA")]}, EV_TABLE)
    _check(alt3[0]["ebitda"] is None,
           "a forward-base multiple yields no implied EBITDA", failures)

    print("\n  a reported EBITDA is never overwritten:")
    rep = verified_periods({"periods": [_ev_period(
        ev="903000000", ev_label="Enterprise Value", ev_ebitda="15.9x",
        ev_ebitda_label="Implied Multiple: 15.9x LTM Adjusted EBITDA")]}, EV_TABLE)
    _check(rep[0]["ebitda"] == 56_928_000.0 and rep[0]["ebitda_derived"] is False,
           "the table's own EBITDA wins over the implied one", failures)

    print("\n  EV is scaled independently of the operating figures:")
    # "$104.3 million" inline beside full-dollar revenue: EV has its own scale
    # group, so a large revenue cannot veto the EV expansion.
    inline = verified_periods({"periods": [_ev_period(
        units="millions", ev="104.3", ev_label="Enterprise Value")]},
        "| Revenue | 273,389,000 |\n| Enterprise Value | $104.3 million |")
    _check(inline[0]["ev"] == 104_300_000.0,
           "a millions-scale EV expands beside full-dollar revenue", failures)
    _check(inline[0]["revenue"] == 273_389_000.0, "...and revenue is untouched", failures)


# Every one of these labels is modelled on real GP letters. A GP
# letter is dense with percentages and only a minority of them are the fund's
# stake, so the evidence label does nearly all the work here.
OWN_TABLE = """### Portfolio Detail
| Company | % Ownership | Fund % Ownership | Berkshire % Ownership |
| Acme | 40.0% | 32.0% | 41.0% |
| Note: warrants for 2.9% of the fully diluted equity |
| The new investors collectively hold a 52.9% stake |
| Fund VII holds a 45.5% ownership interest, with Partner Fund VI holding the remaining 54.5% |
| A 12.0% paid-in-kind dividend accrues |
| Ownership %/ Number of ADSs | 1250000 |
"""


def test_ownership(failures: list) -> None:
    print("\nFund ownership %:")
    keys = source_keys(OWN_TABLE)
    for raw, label, want, why in [
        ("40.0%", "% Ownership", 40.0, "a plain '% Ownership' column is taken"),
        ("32.0%", "Fully Diluted Fund % Ownership", 32.0, "so is a fund-scoped column"),
        ("45.5%", "Fund VII holds a 45.5% ownership interest", 45.5,
         "and a prose sentence naming this fund"),
        ("2.9%", "Warrants for 2.9% of the fully diluted equity", None,
         "a warrant is a right to acquire, not a holding"),
        ("52.9%", "The new investors collectively hold a 52.9% stake", None,
         "another party's stake is rejected"),
        ("54.5%", "with Partner Fund VI holding the remaining 54.5%", None,
         "so is another fund's residual"),
        ("3.4%", "selling 3.4% equity stake in total", None, "a disposal is not a position"),
        ("65.0%", "following achieving a target of 65.0% ownership", None,
         "a target is not the current stake"),
        ("12.0%", "a 12.0% paid-in-kind dividend", None, "a PIK rate is not ownership"),
        ("25.1%", "Gross IRR", None, "an IRR is not ownership"),
        ("40.0%", None, None, "an unlabelled figure is rejected"),
    ]:
        _check(_resolve_ownership(raw, label, keys) == want, why, failures)

    print("\n  labels a live eval proved were being rejected wrongly:")
    # Every string here is modelled on real GP-letter labels. The first guard
    # rejected all of them: "Percent Interest" / "FDE" / "Shareholding" were
    # simply unlisted phrasings, while "Exit" and "option" fired the disposal
    # and right-to-acquire rules even though the first two are COLUMN HEADERS
    # ("Ownership Current/Exit") and the third describes an option that was
    # EXERCISED, so the equity is held.
    for label in [
        "The Fund's Percent Interest",
        "Example Partners FDE",
        "Latest Shareholding",
        "Ownership Current/Exit",
        "At Exit / Current Fully Diluted Fund % Ownership",
        "In December 2021, FP exercised an option to increase its stake to 69%"
        " on a fully diluted basis",
    ]:
        _check(_label_ok("ownership_pct", label), f"accepted: {label[:52]}", failures)

    print("\n  ...without reopening what the widening could have let through:")
    for label in [
        "options to acquire 5% of the equity",
        "fully exited the position at 10% ownership",
        "Warrants for 2.9% of the fully diluted equity",
    ]:
        _check(not _label_ok("ownership_pct", label),
               f"still rejected: {label[:52]}", failures)

    print("\n  range sanity:")
    _check(_resolve_ownership("1250000", "Ownership %/ Number of ADSs",
                              source_keys(OWN_TABLE)) is None,
           "a share count in an ownership column is rejected", failures)
    _check(_resolve_ownership("-5", "% Ownership", source_keys("| % Ownership | -5 |")) is None,
           "a negative percentage is rejected", failures)
    _check(_resolve_ownership("100", "% Ownership", source_keys("| % Ownership | 100 |")) == 100.0,
           "a wholly-owned 100% stake is kept", failures)

    print("\n  commentary is a valid source for ownership:")
    comm = "Fund IX holds an 81.4% ownership interest in Michigan Park."
    tbl = "| Project | Michigan Park |"
    parsed = {"periods": [], "ownership_pct": "81.4%",
              "ownership_label": "Fund IX holds an 81.4% ownership interest"}
    _check(holding_ownership(parsed, tbl, comm) == 81.4,
           "a figure stated only in prose verifies against the commentary", failures)
    _check(holding_ownership(parsed, tbl) is None,
           "...and does NOT verify when commentary is withheld", failures)

    print("\n  ...and for the financial figures too:")
    prose = ("FY2025 revenue grew to $1.2B, with adjusted EBITDA of $88.1M; "
             "net debt of $305 million at year end.")
    fin = {"periods": [{"label": "FY2025", "slot": "current", "basis": "FY",
                        "period_end": "2025-12-31", "units": "actual",
                        "revenue": "1200000000", "ebitda": "88100000",
                        "net_debt": "305000000", "net_debt_label": "net debt of $305 million"}],
           "ownership_pct": None}
    got = verified_periods(fin, "", prose)
    _check(bool(got) and got[0]["revenue"] == 1_200_000_000,
           "a billion-scale prose figure ($1.2B) verifies", failures)
    _check(bool(got) and got[0]["ebitda"] == 88_100_000 and got[0]["net_debt"] == 305_000_000,
           "million-scale prose figures ($88.1M, $305 million) verify", failures)
    _check(verified_periods(fin, "", "") == [],
           "...and none of them verify when commentary is withheld", failures)
    _check("3000000" not in source_keys("5 kids at 3 m"),
           "a bare one-letter unit (\"3 m\") is not read as a magnitude", failures)

    print("\n  ownership survives a row with no financial period at all:")
    # The failure this design was changed to fix: a holdings schedule states the
    # fund's stake and nothing else, so there is no period to canonicalise and
    # the whole column used to be dropped, taking ownership with it.
    _check(build_grid(parsed, tbl, "2026-06-30", comm) == "",
           "no financials still means no grid", failures)
    _check(holding_ownership(parsed, tbl, comm) == 81.4,
           "...but the ownership scalar is reported regardless", failures)

    print("\n  in a grid, it sits on the as-of column only:")
    full = dict(parsed, periods=[
        {"label": "FY2025", "slot": "current", "basis": "FY", "period_end": "2025-12-31",
         "revenue": "273389000", "ebitda": None, "net_debt": None, "net_debt_label": None,
         "net_leverage": None, "ev": None, "ev_label": None, "ev_ebitda": None,
         "ev_ebitda_label": None},
        {"label": "FY2024", "slot": "other", "basis": "FY", "period_end": "2024-12-31",
         "revenue": "276848000", "ebitda": None, "net_debt": None, "net_debt_label": None,
         "net_leverage": None, "ev": None, "ev_label": None, "ev_ebitda": None,
         "ev_ebitda_label": None}])
    vals = verified_periods(full, TABLE + "\n" + tbl, comm)
    _check(vals[0]["ownership_pct"] == 81.4 and vals[1]["ownership_pct"] is None,
           "the as-of column carries it and history does not", failures)
    grid = build_grid(full, TABLE + "\n" + tbl, "2025-12-31", comm)
    _check(grid.split("\n")[3].startswith("| Fund Ownership % | 81.4% | — |"),
           "it renders as its own fixed row under Currency", failures)


def main() -> None:
    failures: list = []
    print("#" * 70)
    print("# Fundamentals grid tests (no network)")
    print("#" * 70)
    test_verbatim_guard(failures)
    test_currency_symbols(failures)
    test_net_debt_guard(failures)
    test_grid(failures)
    test_period_comparability(failures)
    test_full_history(failures)
    test_unit_scale(failures)
    test_currency(failures)
    test_ev(failures)
    test_ownership(failures)

    print("\n" + "=" * 70)
    if failures:
        print(f"FAILED: {len(failures)} check(s) failed: {failures}")
        sys.exit(1)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
