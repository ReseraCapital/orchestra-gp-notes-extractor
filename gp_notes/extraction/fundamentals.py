"""Normalized portfolio-company fundamentals, derived from TABLE_DATA and COMMENTARY.

Runs AFTER consolidation, so every row's TABLE_DATA is final (the table
extractor's output has already replaced the commentary side's — see
`merge_table_into_commentary`). For each holding it emits a FUNDAMENTALS
column: one markdown grid with the SAME metric rows for every holding, so
the column is comparable across the whole book.

    | Metric          | Current (LTM 2026-06-30) | Prior Year (LTM 2025-06-30) |
    | Revenue         | 412,300,000              | 358,900,000                 |
    | EBITDA          | 88,100,000               | 71,400,000                  |
    | EBITDA Margin   | 21.4%                    | 19.9%                       |
    | Net Debt        | 305,000,000              | 298,000,000                 |
    | Net Leverage    | 3.5x                     | 4.2x                        |
    | Revenue Growth  | 14.9%                    | —                           |
    | EBITDA Growth   | 23.4%                    | —                           |

Division of labour — this is what keeps the column trustworthy:

  * The MODEL only lifts RAW disclosed figures (revenue, EBITDA, net debt,
    and net leverage when the GP prints it). Every one of those must appear
    verbatim in the source — TABLE_DATA or COMMENTARY — or it is dropped
    (verbatim-value checks from `extraction/invariants.py`).
  * PYTHON derives every ratio (margin, growth, leverage-from-net-debt). The
    model is never asked to do arithmetic, so a derived cell is either right
    or absent.

Both sources are read. Many letters state a company's revenue or EBITDA only
in prose ("2025 revenue of $412.3 million"), so commentary is a source for
every field, not just ownership. The table wins when both state the same
figure for the same period. A prose figure still has to verify verbatim, and
still has to name its period — run-rates, ARR, bookings, targets and funding
round valuations are not operating fundamentals. `REVENUE_GROWTH` /
`EARNINGS_GROWTH` remain the narrative-sourced growth fields and are left
untouched by this module.
"""

import json
import os
import re
from datetime import date
from typing import Optional

import anthropic
import pandas as pd

from gp_notes.config import CLAUDE_MODEL
from gp_notes.llm.batch import submit_and_poll
from gp_notes.extraction.invariants import (
    _numeric_key,
    _numeric_keys_in_text,
    _value_appears,
    parse_number,
)
from gp_notes.llm.utils import cached_content_blocks, prewarm_prompt_cache, response_text, thinking_kwargs
from gp_notes.extraction.unit_scale import detect_multiplier


# Claude Sonnet 5.5 — newer and cheaper than the sonnet-4-6 this used to pin
# ($2/$10 per MTok vs $3/$15). Safe here because this module sends only
# model/max_tokens/messages: Sonnet 5.5 rejects non-default `temperature`,
# `thinking: {type:"disabled"}` and forced `tool_choice`, none of which this
# request body carries. The pipeline overrides it with the run's extraction
# model; this is the standalone/backfill default.
FUNDAMENTALS_MODEL = CLAUDE_MODEL

# Cap the table markdown we send per row. A Schedule-of-Investments row can
# carry several concatenated tables; beyond this the fundamentals almost
# always sit in the first blocks anyway.
MAX_TABLE_CHARS = 12_000

# Commentary is sent for `ownership_pct` alone. GPs state the fund's stake in
# prose and nowhere else for ~35% of the holdings that disclose it at all, so
# the field would be badly under-covered without it. Capped tighter than the
# table data because it is only ever read for one field.
MAX_COMMENTARY_CHARS = 6_000

# Raw fields the MODEL extracts. Order matters only for the prompt.
_RAW_FIELDS = ("revenue", "ebitda", "net_debt", "net_leverage", "ev", "ev_ebitda",
               "ownership_pct")

# Money fields — rendered with thousands separators. `net_debt` and `ev` carry
# an extra label guard (`_LABEL_RULES`); revenue and EBITDA are plain.
_MONEY_FIELDS = ("revenue", "ebitda", "net_debt", "ev")

# Period columns kept per grid. Reports disclose anything from a single LTM
# column to a decade of fiscal years plus interim quarters, and the whole
# disclosed history is wanted — this is a runaway guard, not a target.
MAX_PERIODS = 12


FUNDAMENTALS_PROMPT = """\
You are extracting operating fundamentals for ONE portfolio company from a
private equity GP investor report.

## What to extract

ONLY these raw figures, and ONLY when they appear in the source below.

Figures may come from the TABLE DATA or the COMMENTARY section. GPs often
state a company's revenue, EBITDA or leverage only in prose ("LTM revenue of
$412.3 million", "net leverage of 4.2x at quarter end"), so read both. When
both state the same figure for the same period, take the table's.

A figure from COMMENTARY counts only when the sentence makes its period clear
— a fiscal year, a quarter, LTM/trailing, or "for the quarter/year" with the
report date as its end — and it is a reported, company-level operating
figure. These are NOT revenue or EBITDA, wherever they appear: run-rate or
annualized figures, ARR/MRR, bookings, backlog, GMV, contract values, targets
or "on track to" figures, projections, and anything the company is "scaling
toward". A funding round's pre/post-money valuation is equity value, NOT `ev`.
For a commentary figure, every `*_label` field is the VERBATIM sentence
fragment it was read from.

- revenue      : total revenue / net sales / net revenue for the period
- ebitda       : EBITDA (adjusted EBITDA, LTM EBITDA, pro forma EBITDA all count)
- net_debt     : net debt / total net debt (total debt LESS cash). If only
                 "Total Debt" is shown with no cash figure, use it and it will
                 be treated as net debt. Return the DIGITS as printed; a
                 valuation bridge writes this as a deduction ("Less: Net Debt
                 ($339,820,000)") and the parentheses there mean "subtract",
                 not "negative" — the sign is resolved downstream from the
                 label, so just report the figure and its label faithfully.
- net_debt_label : the row or column heading the net_debt figure was read from,
                 copied VERBATIM (e.g. "Less: Net Debt", "Total Net Debt",
                 "Net Debt (Cash)"). Required whenever net_debt is non-null —
                 a net_debt without its label is discarded.
- net_leverage : the leverage multiple AS PRINTED (e.g. "3.5x", "Net Debt /
                 EBITDA 4.2x"). Leave null if the report does not print it —
                 it will be computed from net_debt and ebitda instead.
- ev           : enterprise value / total enterprise value / TEV — the value of
                 the whole business, debt included.
                 This is NOT equity value, NOT "Total Value", NOT fair value,
                 NOT unrealized value, and NOT anything prefixed with a fund
                 name ("Fund VI Total Value"). Those are the fund's investment
                 position, a different quantity that sits in the same tables;
                 returning one as ev is the most common way to get this wrong.
- ev_label     : the row or column heading ev was read from, VERBATIM
                 (e.g. "Enterprise Value", "Total Enterprise Value", "TEV").
                 Required whenever ev is non-null — an ev without its label is
                 discarded.
- ev_ebitda    : the EV/EBITDA multiple AS PRINTED — "EV/EBITDA 12.5x",
                 "TEV/EBITDA", or an "Implied Multiple" row whose own text
                 names EBITDA ("13.8x LTM May 2023 Adjusted EBITDA").
                 Leave null if the report does not print one — it will be
                 computed from ev and ebitda instead.
                 CRITICAL: only a multiple OF EBITDA counts. An "Implied
                 Multiple" of something else ("2.6x LTM Net Revenue", "1.3x
                 Tangible Book Value") is NOT this field. Neither is a return
                 multiple on the fund's money — "Valuation Multiple", "Gross
                 MOIC", "MOI", "Gross Multiple" — which measures investment
                 performance, not valuation, and is typically much larger.
- ev_ebitda_label : the heading ev_ebitda came from, VERBATIM, INCLUDING the
                 text naming the EBITDA base (e.g. "Implied Multiple: 13.8x LTM
                 May 2023 Adjusted EBITDA"). Required whenever ev_ebitda is
                 non-null.
- ownership_pct : (reported ONCE for the company, NOT per period — see the
                 output format below) the percentage of THIS COMPANY that THIS
                 FUND owns — the
                 fund's equity stake ("40%" when the fund owns 40% of the
                 company). For a real-estate or infrastructure holding, the
                 fund's ownership interest in the property or joint venture
                 counts and should be reported the same way.
                 May be taken from the TABLE DATA (a "% Ownership", "Fully
                 Diluted Ownership", "Equity Ownership" or "Fund X's %
                 Ownership" column) OR from the COMMENTARY ("Fund IX holds an
                 81.4% ownership interest in Michigan Park").
- ownership_label : the column heading or the VERBATIM sentence fragment the
                 ownership figure was read from. Required whenever
                 ownership_pct is non-null — without it the figure is
                 discarded. Quote enough words to show WHOSE stake it is and
                 that it is currently held.

  Report ownership even when the report gives NO financial figures at all —
  a holdings schedule that states only the fund's stake still yields it.

  DO report an unqualified ownership row. In a table about THIS company, a
  bare "Ownership", "% Owned", "Ownership %", "Percent Interest", "FDE" or
  "Shareholding" line IS the fund's stake — these single-company blocks do not
  normally name the holder, because the whole table is the fund's own position.
  Examples that must all be reported, not skipped:
      | Ownership | 31.2% |
      | % Owned | 2.72% |
      Partnered: 2025 | Ownership: 3% | Cost: $2,000,000
  The rules below exist to stop you reporting SOMEONE ELSE'S percentage or a
  percentage that is not ownership at all. They are not a reason to skip a
  plainly-labelled ownership figure: when the label says ownership and no other
  party is named, report it.

  ownership_pct rules — each of these is a real mistake to avoid:
  1. THIS fund's stake, not another party's. "The new investors collectively
     hold a 52.9% stake" and "with Partner Fund VI holding the remaining 54.5%"
     are OTHER parties. When several vehicles are named with different
     percentages, report the one belonging to the fund named in the Company
     block below, and null if you cannot tell which is this fund's.
  2. The FUND's stake, not the whole firm's. Where a table prints both
     ("Fund % Ownership" and "Berkshire % Ownership"), take the fund column.
  3. A stake currently HELD, not one transacted. "selling 3.4% equity stake"
     and "sold 1.9% equity stake" describe a disposal — that is a change in
     the position, not the position.
  4. Not a right to acquire. "Warrants for 2.9% of the fully diluted equity"
     and options exercisable into equity are not owned equity.
  5. Not a target or a future state. "a target of 65.0% ownership" and
     "will own 30% upon closing" are not the current stake.
  6. Not every percentage near a company is ownership. A "12.0% paid-in-kind
     dividend", a coupon, an interest rate, an IRR, a margin and a revenue
     growth rate are NOT ownership. If the figure does not explicitly describe
     a holding of equity or of an ownership/JV interest, return null.
  7. A plain count is not a percentage. A column headed "Ownership %/ Number
     of ADSs" may hold a share count; report it only if it is clearly a
     percentage.

## What NOT to do (critical)

- Do NOT compute anything. No margins, no growth rates, no ratios, no sums.
  Those are derived downstream. Return only figures the source PRINTS.
- Do NOT infer, estimate, or carry a figure over from another period.
- Do NOT use fund-level or portfolio-level figures (fund NAV, total fund
  commitments, aggregate portfolio revenue). This is COMPANY-level only.
- Do NOT use investment-performance figures (cost, fair value, invested
  capital, realized proceeds, MOIC, IRR, commitment). Those are returns, not
  operating fundamentals. If the table has ONLY those columns, return no
  periods at all.
- If a figure is absent, return null. A null is always better than a guess.

## Periods

Report EVERY distinct period the source discloses these figures for — the full
history, newest first, up to {max_periods}. Do not report only the most recent
column: if the table shows five fiscal years and two interim stub periods,
return all seven. Periods differ from report to report (a three-month stub, a
six-month stub, a year-to-date column, a trailing twelve months, a fiscal
year) and they may be mixed in one table — report each as it is printed and
never convert one basis into another.

Tag each with a `slot`:

- "current"     : the period as of the report date named in the Company
                  block below — the newest column. Exactly one period may
                  use this slot.
- "prior_year"  : the SAME period one year earlier (the year-over-year
                  comparable). At most one.
- "other"       : every other disclosed period.

Give each period a short human `label` naming its basis and end date, e.g.
"LTM 2026-06-30", "FY2025", "Q2 2026", "Budget FY2026", "At Entry".

Also tag each period so its comparability can be checked downstream:

- `basis`      : one of "LTM" (trailing twelve months), "FY" (a full fiscal
                 year), "YTD" (a part-year running from the fiscal year start —
                 "3M 2025", "6M 2025", "9M 2025", "Q1 YTD"), "QTR" (a single
                 standalone quarter), or "OTHER" (at-entry, underwriting,
                 budget, anything else). Report the basis the table PRINTS —
                 do NOT call a 3-, 6- or 9-month column a full year, and do
                 not call a year-to-date column a trailing twelve months.
                 Periods are only ever compared against the same basis, so
                 mislabelling one silently destroys a growth rate.
- `period_end` : the date the period ENDS, YYYY-MM-DD. For "FY2025" on a
                 December year-end that is "2025-12-31"; for "9M 2025" ending
                 September it is "2025-09-30". REQUIRED — a period without an
                 end date is discarded.
- `months`     : for basis "YTD" only, how many months the column covers as an
                 integer (3 for "3M"/"Q1 YTD", 6 for "6M"/"H1", 9 for "9M"/
                 "CYTD 3Q"). Omit for every other basis.
- `is_estimate`: true when the column is a projection rather than reported
                 actuals — "2025E", "FY2026 Estimated", "Budget", "Plan",
                 "Forecast". false otherwise.
- `currency`   : the ISO 4217 code the figures are reported in — "USD", "EUR",
                 "GBP", "CAD", "BRL", … Read it from the symbol or caption:
                 "€" is EUR, "£" is GBP, "R$" is BRL, "C$"/"CAD$" is CAD,
                 "A$" is AUD. A bare "$" is USD unless the table says
                 otherwise. Report it per period, since a report can state one
                 table in local currency and another in USD.

## Scale

Return every figure EXACTLY as the table PRINTS it — same digits, no scaling,
no rounding, no arithmetic. Plain digits, no currency symbol, no commas, no
"M"/"K" suffix. A parenthesised (negative) figure returns with a leading minus.
If the table prints "94.2", return "94.2"; if it prints "$94,200,000", return
"94200000". Never convert one into the other.

The ONE exception is a magnitude word or suffix on the figure itself:
"$104.3 million", "$330.8 million", "$40M" or "$1.2B" states its own scale
unambiguously, so expand that to "104300000" / "330800000" / "40000000" /
"1200000000". This is the usual form in commentary. A scale that comes from a CAPTION above the table
("$ in millions") is different — leave those digits alone and report it in
`units` below.

Then state the scale SEPARATELY, per period, in `units`:

- "actual"    : the figures are full dollar amounts ("$94,200,000")
- "thousands" : the table is captioned "$ in thousands", "(000s)", "$000s"
- "millions"  : the table is captioned "$ in millions", "($mm)", "In Millions"

Read `units` off the table's own caption, header, title, or footnote. Most
tables here have already been expanded to full values upstream, so "actual"
is the common answer — but some have NOT, and reporting a figure printed in
millions as though it were dollars understates it a million-fold. When the
table gives no scale caption at all and the figures are plainly full dollar
amounts, answer "actual". A figure taken from commentary has already been
expanded from its own magnitude word, so its period is always "actual".

## Output Format

Return ONE JSON object. `ownership_pct` and `ownership_label` sit alongside
`periods`, NOT inside it — the fund's stake is one as-of fact about the
company, not a figure that varies period by period:

{{"periods": [
  {{"label": "LTM 2026-06-30", "slot": "current", "basis": "LTM",
    "period_end": "2026-06-30", "units": "actual", "is_estimate": false,
    "currency": "USD", "revenue": "412300000",
    "ebitda": "88100000", "net_debt": "305000000",
    "net_debt_label": "Less: Net Debt", "net_leverage": "3.5x",
    "ev": "903000000", "ev_label": "Enterprise Value",
    "ev_ebitda": "10.2x",
    "ev_ebitda_label": "Implied Multiple: 10.2x LTM Adjusted EBITDA"}},
  {{"label": "LTM 2025-06-30", "slot": "prior_year", "basis": "LTM",
    "period_end": "2025-06-30", "units": "actual", "is_estimate": false,
    "currency": "USD", "revenue": "358900000",
    "ebitda": "71400000", "net_debt": null, "net_debt_label": null,
    "net_leverage": null, "ev": null, "ev_label": null,
    "ev_ebitda": null, "ev_ebitda_label": null}}
],
 "ownership_pct": "40%",
 "ownership_label": "Fully Diluted Fund % Ownership"
}}

If there are no company operating fundamentals, still return any ownership you
found: {{"periods": [], "ownership_pct": "40%", "ownership_label": "..."}}.
If there is nothing at all, return exactly:
{{"periods": [], "ownership_pct": null, "ownership_label": null}}

Output discipline: return ONLY the JSON object. No preamble, no code fences.
Your response must start with `{{` and end with `}}`.

## Company

Company: {holding_name}
Fund: {fund_name}          <- "this fund" in the ownership rules above
Report date: {valuation_date}

## Table data

{table_data}

## Commentary

{commentary}

## Before you answer — one check

The instructions above are mostly about periods and financial figures, and
`ownership_pct` is easy to overlook as a result. Scan the two sections above
once more for ANY line labelled Ownership, Ownership %, % Owned, Percent
Interest, Ownership Interest, FDE, Fully Diluted, or Shareholding.

If one exists and no party other than this fund is named on it, that is
`ownership_pct` — report it. Returning null when such a line is present is a
mistake, and it is the single most common one on this task.
"""

# Static half is identical for every row in a run, so it is cached; only the
# company block + table markdown vary.
_FUND_SPLIT = FUNDAMENTALS_PROMPT.split("## Company")
assert len(_FUND_SPLIT) == 2, "FUNDAMENTALS_PROMPT must contain exactly one '## Company'"
_PROMPT_STATIC_TMPL = _FUND_SPLIT[0]
_PROMPT_TAIL_TMPL = "## Company" + _FUND_SPLIT[1]


# ─── Rendering helpers ───────────────────────────────────────────────────────

_DASH = "—"


def _fmt_money(n: float | None) -> str:
    if n is None:
        return _DASH
    return f"{n:,.0f}"


def _fmt_pct(n: float | None) -> str:
    if n is None:
        return _DASH
    return f"{n:.1f}%"


def _fmt_mult(n: float | None) -> str:
    if n is None:
        return _DASH
    return f"{n:.1f}x"


def _pct_change(cur: float | None, prior: float | None) -> float | None:
    """Year-over-year % change. None unless both sides are present and the
    base is a positive magnitude (growth off a negative or zero EBITDA is not
    a meaningful number and would print a nonsense sign)."""
    if cur is None or prior is None or prior <= 0:
        return None
    return (cur / prior - 1.0) * 100.0


_UNIT_MULT = {"actual": 1, "thousands": 1_000, "millions": 1_000_000}

# Currency lives once per column rather than as a symbol on every figure: a
# symbol in each cell would make the numbers unparseable downstream, and the
# code is a property of the table, not of an individual value. A report can
# still state one table in local currency and another in USD, so it is
# resolved (and shown) per period rather than once per grid.
_CURRENCY_SYMBOLS = ((("€",), "EUR"), (("£",), "GBP"), (("R$",), "BRL"),
                     (("C$", "CAD$"), "CAD"), (("A$",), "AUD"), (("¥",), "JPY"),
                     (("CHF",), "CHF"), (("SEK",), "SEK"), (("NOK",), "NOK"))
_ISO_RE = re.compile(r"^[A-Z]{3}$")


def _currency(period: dict, table_data: str) -> str:
    """ISO code for one period's figures; falls back to the symbols printed in
    the table, and finally to USD when nothing marks it otherwise."""
    code = str(period.get("currency") or "").strip().upper()
    if _ISO_RE.match(code):
        return code
    for symbols, iso in _CURRENCY_SYMBOLS:
        if any(sym in table_data for sym in symbols):
            return iso
    return "USD"

# No GP prints a seven-digit number under an "in millions" caption, so any
# figure at or above this is proof the table is already in full dollars.
_SHORTHAND_CEILING = 1_000_000


# Revenue and EBITDA are read off the operating summary; net debt and
# enterprise value come from valuation/debt schedules elsewhere in the same
# concatenated TABLE_DATA, and those tables can be printed at different
# scales. Each group is therefore arbitrated on its own magnitudes. Revenue
# and EBITDA stay paired because they always share one table, which lets the
# larger of the two vouch for the smaller.
_SCALE_GROUPS = (("revenue", "ebitda"), ("net_debt",), ("ev",))


def _candidate_multiplier(periods: list[dict], table_data: str) -> int:
    """The scale the report CLAIMS, before any magnitude sanity check.

    Order of authority: the printed caption (`detect_multiplier`, pure regex
    over the markdown), then the model's `units` reading for when the caption
    was stripped upstream by the table extractor.
    """
    mult = detect_multiplier(table_data)
    if mult > 1:
        return mult
    seen = [_UNIT_MULT.get(str(p.get("units") or "").strip().lower(), 1) for p in periods]
    non_trivial = [m for m in seen if m > 1]
    return max(non_trivial) if non_trivial else 1


def _apply_scale(values: list[dict], mult: int) -> int:
    """Expand shorthand figures to full dollars, in place. Returns the
    multiplier actually applied (1 when nothing needed scaling).

    The table extractor usually expands a "$ in millions" table upstream, but
    not always — and a figure read as 94.2 when the report meant $94,200,000
    lands in the same column as another holding's full dollars, which is
    exactly what makes the column incomparable.

    Scale is a property of a TABLE, never of a single cell: deciding per cell
    would multiply a legitimately small full-dollar figure ($200,000 of EBITDA
    beside $300m of revenue) by a million. So within each group the largest
    magnitude arbitrates — one full-dollar figure proves that table is already
    in full dollars, whatever the caption or the model claims.
    """
    if mult <= 1:
        return 1
    applied = 1
    for group in _SCALE_GROUPS:
        biggest = max((abs(v[f]) for v in values for f in group
                       if v.get(f) is not None), default=0.0)
        if biggest == 0.0 or biggest >= _SHORTHAND_CEILING:
            continue  # nothing there, or already full dollars
        for v in values:
            for f in group:
                if v.get(f) is not None:
                    v[f] = v[f] * mult
        applied = mult
    return applied


# Every column is named by a canonical token, never by the model's prose label
# — those come back as "3Q25 TTM", "CYTD 3Q24", "Q1 YTD 2026-03-31" and
# "LTM Close" for what are only four distinct period shapes, which makes the
# column unreadable and unsortable. The grammar is:
#
#   FY<year>              a full fiscal year            FY2021
#   <n>M<year>            an n-month year-to-date stub  3M2021, 6M2021, 9M2025
#   LTM<year>Q<q>         trailing twelve months to q   LTM2022Q3
#   QTR<year>Q<q>         one standalone quarter        QTR2025Q1
#
# A projection carries a trailing "E" (FY2026E) so it can never collide with,
# or be mistaken for, the reported actual of the same period.
_ESTIMATE_RE = re.compile(
    r"(?i)\b(est|estimate[ds]?|estimated|budget|plan|planned|forecast|"
    r"projected|proj)\b|\d{4}\s*E\b")

# Token → the year embedded in it, so a year-earlier comparable can be named.
_TOKEN_YEAR_RE = re.compile(r"^(FY|LTM|QTR|\d{1,2}M)(\d{4})(Q[1-4])?(E?)$")


def _quarter_of(d: "date") -> int:
    return (d.month - 1) // 3 + 1


def canonical_period(p: dict) -> "str | None":
    """Canonical column token for one period, or None when it has no place on
    a calendar timeline.

    Returning None drops the column. That is deliberate: an "At Entry" or
    "LTM Close" underwriting baseline and a stray "Year-end Net Debt" cannot be
    named in this grammar, and admitting them would reintroduce the free-text
    headers this replaces.
    """
    end = _period_end(p)
    if end is None:
        return None
    basis = str(p.get("basis") or "").strip().upper()
    suffix = "E" if _is_estimate(p) else ""

    if basis == "FY":
        return f"FY{end.year}{suffix}"
    if basis == "LTM":
        return f"LTM{end.year}Q{_quarter_of(end)}{suffix}"
    if basis == "QTR":
        return f"QTR{end.year}Q{_quarter_of(end)}{suffix}"
    if basis == "YTD":
        months = p.get("months")
        try:
            months = int(months)
        except (TypeError, ValueError):
            months = end.month          # calendar-year fallback
        if not 1 <= months <= 12:
            return None
        return f"{months}M{end.year}{suffix}"
    return None                          # OTHER — not a calendar period


# A printed multiple is not always quoted on the EBITDA in its own column.
# "13.4x NTM December 2026 Adjusted EBITDA" is a forward multiple, and
# "19.3x November LTM 2025 RR Adj. EBITDA" is on run-rate EBITDA — both bases
# differ from the reported trailing figure, so multiplying them by it would
# produce a wrong enterprise value. Dividing is unaffected: that direction
# uses EV and EBITDA, both verified, and never touches the multiple.
_ALT_EBITDA_BASE = re.compile(
    r"(?i)\bNTM\b|next\s+twelve|forward|\bRR\b|run[\s-]?rate|normaliz|\bnorm\.|"
    r"budget|project|\b\d{4}\s*E\b")


def _multiple_is_on_own_ebitda(label: str) -> bool:
    """True when a printed multiple looks quoted on the period's own reported
    EBITDA — i.e. plain ("TEV / EBITDA Current") or explicitly trailing."""
    return not _ALT_EBITDA_BASE.search(str(label or ""))


def _is_twelve_month(p: dict) -> bool:
    """True when the period covers a full twelve months.

    Only a twelve-month EBITDA is a valid denominator for an enterprise-value
    multiple. A fiscal year and a trailing-twelve-months column qualify; a
    quarter or a part-year stub does not (a "12M" year-to-date column is a
    full year by another name, so it does).
    """
    basis = str(p.get("basis") or "").strip().upper()
    if basis in ("FY", "LTM"):
        return True
    if basis == "YTD":
        try:
            return int(p.get("months")) == 12
        except (TypeError, ValueError):
            return False
    return False


def _is_estimate(p: dict) -> bool:
    flag = p.get("is_estimate")
    if isinstance(flag, bool):
        return flag
    return bool(_ESTIMATE_RE.search(str(p.get("label") or "")))


def _prior_token(token: str) -> "str | None":
    """The token one year earlier — `FY2025` -> `FY2024`, `LTM2026Q2` ->
    `LTM2025Q2`. None for a projection, which has no reported comparable."""
    m = _TOKEN_YEAR_RE.match(token or "")
    if not m or m.group(4):
        return None
    head, year, q, _ = m.groups()
    return f"{head}{int(year) - 1}{q or ''}"


def _period_end(p: dict) -> "date | None":
    try:
        return date.fromisoformat(str(p.get("period_end") or "").strip()[:10])
    except ValueError:
        return None


def _is_prior_year_of(prior: dict, current: dict) -> bool:
    """True when `prior` is a like-for-like year-earlier comparable of `current`.

    Growth is only meaningful between periods of the SAME shape exactly one
    year apart, and the canonical token encodes exactly that: `FY2025`'s
    comparable is `FY2024`, `9M2025`'s is `9M2024`, `LTM2026Q2`'s is
    `LTM2025Q2`. Comparing tokens makes the test exact.

    Reports routinely print a part-year column beside full fiscal years, and
    the model will tag one of those years as the prior year; dividing 9 months
    of revenue by 12 months of it produces a large negative number that looks
    like a collapse. Different tokens reject that pairing outright.
    """
    cur_token = current.get("period")
    return bool(cur_token) and prior.get("period") == _prior_token(cur_token)


def _ratio(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or den <= 0:
        return None
    return num / den


# ─── Verification ────────────────────────────────────────────────────────────


# A currency symbol between "(" and the digits hides the whole token from the
# shared numeric tokenizer: it only tolerates "$", so "(€244,009,000)" and
# "(SEK 244,009,000)" scan as nothing and every euro figure would be dropped as
# unverified. Collapse that short prefix so the paren binds to the number.
_PAREN_CURRENCY = re.compile(r"\(\s*[^\d(),.-]{1,4}\s*(?=\d)")


# Prose states its own scale: "$40M", "$1.2B", "$104.3 million". The shared
# tokenizer reads only the digits, and `_value_appears` tries just /1e6 and
# /1e3 — so a billion-scale figure the model correctly expanded to
# 1200000000 could never verify against "$1.2B". Add the expanded value as a
# key alongside the digits.
# A bare one-letter suffix ("3 m") is too often a unit, so it counts only
# after a currency sign ("$40M", "€1.2B"); the spelled-out words stand alone.
_MAGNITUDE_RE = re.compile(
    r"(?:[$€£]\s*(\d[\d,]*(?:\.\d+)?)\s*(b|m|k)"
    r"|(\d[\d,]*(?:\.\d+)?)\s*(billion|bn|million|mm|thousand))\b", re.I)
_MAGNITUDE = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mm": 1e6,
              "m": 1e6, "thousand": 1e3, "k": 1e3}


def source_keys(text: str) -> set[str]:
    """Numeric keys of every figure printed in the source (table or prose)."""
    keys = _numeric_keys_in_text(_PAREN_CURRENCY.sub("(", text or ""))
    for m in _MAGNITUDE_RE.finditer(text or ""):
        digits, word = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        n = parse_number(digits)
        if n is not None:
            keys.add(_numeric_key(n * _MAGNITUDE[word.lower()]))
    return keys


# Several figures are only accepted when the model names the line it read them
# from and that line is actually about the right quantity. Without this the
# model reliably lifts a large, correctly-verbatim number off an unrelated
# schedule that happens to sit in the same table. Each rule is
# (must match, must NOT match).
_LABEL_RULES: dict[str, tuple[re.Pattern, "re.Pattern | None"]] = {
    # Net debt hides among valuation bridges and capital accounts.
    "net_debt": (
        re.compile(r"(?i)\bdebt\b|\bleverage\b|\bborrowings?\b"),
        None,
    ),
    # Enterprise value shares its tables with equity value and with the fund's
    # own position ("Total Value", "Fund VI Total Value") — different
    # quantities of a similar magnitude, which is what makes them dangerous.
    "ev": (
        re.compile(r"(?i)enterprise\s+value|\bTEV\b|\bEV\b"),
        re.compile(r"(?i)equity\s+value|total\s+value|fair\s+value|"
                   r"unrealized|realized|invested|\bcost\b|\bfund\b"),
    ),
    # An EV/EBITDA multiple must be a multiple OF EBITDA. "Implied Multiple"
    # rows are also used for revenue and book-value multiples, and a
    # "Valuation Multiple" / "Gross MOIC" is a return on the fund's money —
    # a much larger number that would read as a wild valuation.
    "ev_ebitda": (
        re.compile(r"(?i)ebitda"),
        re.compile(r"(?i)\brevenue\b|book\s+value|invested\s+capital|"
                   r"\bmoic\b|\bmoi\b|gross\s+multiple|valuation\s+multiple"),
    ),
    # Ownership is the field with the most lookalikes, because a GP letter is
    # full of percentages. The evidence must say it is a holding of equity or
    # of an ownership/JV interest, and must not be a disposal, a right to
    # acquire, a target, or another party's stake. Counts measured on the
    # development corpus: ~30 of 287 candidate rows are one of these.
    "ownership_pct": (
        # Widened against the development corpus: GPs name this field a dozen
        # ways, and the first version rejected "The Fund's Percent Interest",
        # "Example Partners FDE" (fully diluted equity) and "Latest Shareholding",
        # all of which are plain fund stakes.
        re.compile(r"(?i)ownership|\bowns?\b|\bowned\b|\bhold(?:s|ing)?\b|"
                   r"\bretain(?:s|ed)?\b|\bstake\b|shareholding|"
                   r"(?:equity|percent|%|ownership)\s*interest|"
                   r"fully[\s-]?diluted|\bFDE\b|%\s+of\s+(?:the\s+)?equity"),
        # Narrowed for two over-firing patterns, also found in the corpus:
        #  - a bare "exit" rejected the COLUMN HEADERS "Ownership Current/Exit"
        #    and "At Exit / Current Fully Diluted Fund % Ownership"; only an
        #    actual disposal should disqualify, so match the verb forms.
        #  - a bare "option" rejected "FP exercised an option to increase its
        #    stake to 69%", where exercising means the equity IS now held;
        #    only an unexercised right should disqualify.
        re.compile(r"(?i)\bwarrant|option(?:s)?\s+(?:to\s+acquire|exercisable|outstanding|pool)|"
                   r"\bsold\b|\bsell(?:ing)?\b|\bdispos|\bdivest|"
                   r"\bexited\b|\bexiting\b|"
                   r"\btarget(?:ing)?\b|\bexpect|\bupon\b|\bwill\s+(?:own|hold)\b|"
                   r"paid[\s-]?in[\s-]?kind|\bPIK\b|dividend|coupon|interest\s+rate|"
                   r"\bIRR\b|\bmargin\b|growth|"
                   r"new\s+investors?|co[\s-]?investors?|other\s+(?:investors|shareholders)|"
                   r"\bremaining\b"),
    ),
}

# Net cash is negative net debt; it is a valid label even though it says
# neither "debt" nor "leverage", so it is checked before the keyword gate.
# "Less: Net Debt   ($339,820,000)" — the parentheses are a subtraction marker
# in a bridge, not a negative sign. Only a genuine net-CASH label keeps a
# negative.
_NET_DEBT_DEDUCTION = re.compile(r"(?i)^\s*(less|plus)\b")
_NET_CASH_LABEL = re.compile(r"(?i)net\s+cash")


def _label_ok(field: str, label: str) -> bool:
    """True when `label` names the quantity `field` is supposed to hold."""
    require, reject = _LABEL_RULES[field]
    if not label or not require.search(label):
        return False
    return not (reject and reject.search(label))


def _resolve_labeled(field: str, raw, label, keys: set[str]) -> float | None:
    """Verify a figure verbatim AND confirm its source label names the right
    quantity. Either check failing discards the figure."""
    n = _verified_number(raw, keys)
    if n is None:
        return None
    return n if _label_ok(field, str(label or "").strip()) else None


def _resolve_ownership(raw, label, keys: set[str]) -> float | None:
    """The fund's percentage stake, verified and sanity-ranged.

    A stake outside (0, 100] is not a percentage — most often the model has
    picked up a share count from a column like "Ownership %/ Number of ADSs",
    or a basis-point figure.
    """
    n = _resolve_labeled("ownership_pct", raw, label, keys)
    if n is None:
        return None
    return n if 0 < n <= 100 else None


def _resolve_net_debt(raw, label, keys: set[str]) -> float | None:
    """Verify a net-debt figure and settle its sign from the source label."""
    n = _verified_number(raw, keys)
    if n is None:
        return None
    label = str(label or "").strip()
    if _NET_CASH_LABEL.search(label):
        return -abs(n)  # net cash is negative net debt, however it was printed
    if not _label_ok("net_debt", label):
        return None  # unlabelled, or lifted from a line that isn't about debt
    if _NET_DEBT_DEDUCTION.match(label):
        return abs(n)
    return n


def _verified_number(raw, source_keys: set[str]) -> float | None:
    """Parse a model-returned figure and confirm it appears in the source.

    Returns the float when it verifies, None when it is blank, unparseable,
    or absent from the table markdown (i.e. the model produced a number the
    source never printed — dropped rather than shown).
    """
    n = parse_number(raw)
    if n is None:
        return None
    if not _value_appears(n, source_keys):
        return None
    return n


# ─── Grid construction ───────────────────────────────────────────────────────


def _order_periods(periods: list[dict]) -> list[dict]:
    """Current column first, then the rest newest → oldest.

    The grid is a history, so after the as-of column the remaining periods run
    in date order rather than whatever order the model emitted. Periods with
    no parseable end date keep their model order at the back — they are the
    "At Entry" / "Budget" style columns that have no place on a timeline.
    """
    cur_i = next((i for i, p in enumerate(periods) if p.get("slot") == "current"), None)
    ordered = [periods[cur_i]] if cur_i is not None else []
    rest = [p for i, p in enumerate(periods) if i != cur_i]
    dated = [p for p in rest if _period_end(p) is not None]
    undated = [p for p in rest if _period_end(p) is None]
    dated.sort(key=_period_end, reverse=True)
    return (ordered + dated + undated)[:MAX_PERIODS]


def _column_header(period: dict, valuation_date: str) -> str:
    """A column is named by its canonical token and nothing else.

    The as-of column needs no marker — it is always the first one — and the
    year-earlier comparable is derivable from the token itself, so neither
    needs an annotation cluttering the header.
    """
    return period["period"]


def holding_ownership(parsed: dict, table_data: str, commentary: str = "") -> float | None:
    """The fund's stake in this company — one as-of fact, not a per-period one.

    Deliberately independent of `verified_periods`: a holdings schedule that
    states only the fund's percentage has no financial period to anchor to, so
    gating ownership on a canonical period would discard exactly the rows where
    it is the only thing on offer.
    """
    keys = source_keys(f"{table_data}\n{commentary}" if commentary else table_data)
    return _resolve_ownership(parsed.get("ownership_pct"),
                              parsed.get("ownership_label"), keys)


def verified_periods(parsed: dict, table_data: str, commentary: str = "") -> list[dict]:
    """Verified + derived values per period, newest first, or [] when nothing
    survived verification.

    This is the numeric core the grid renders. Each element is::

        {"label", "slot", "revenue", "ebitda", "ebitda_margin", "net_debt",
         "net_leverage", "leverage_derived", "revenue_growth", "ebitda_growth"}

    with floats or None. Raw figures come from the model and are checked
    verbatim against `table_data`; every ratio is computed here.
    """
    raw = [p for p in (parsed.get("periods") or []) if isinstance(p, dict)]
    # Name every column canonically up front; anything that cannot be placed on
    # a calendar timeline ("At Entry", "LTM Close") is dropped rather than
    # given a free-text header.
    periods = []
    for p in raw:
        token = canonical_period(p)
        if token:
            periods.append(dict(p, period=token))
    periods = _order_periods(periods)
    if not periods:
        return []

    # Every field may come from the table or the prose, so every field
    # verifies against both.
    keys = source_keys(f"{table_data}\n{commentary}" if commentary else table_data)

    vals: list[dict] = []
    for p in periods:
        row: dict = {"period": p["period"], "label": str(p.get("label") or "").strip(),
                     "slot": p.get("slot"),
                     "basis": str(p.get("basis") or "").strip().upper(),
                     "period_end": p.get("period_end"),
                     "is_estimate": _is_estimate(p),
                     "is_twelve_month": _is_twelve_month(p),
                     "currency": _currency(p, table_data)}
        # Verify against the figure AS PRINTED; scaling happens once the whole
        # grid is known (checking a pre-scaled value would fail every
        # shorthand table).
        for f in ("revenue", "ebitda"):
            row[f] = _verified_number(p.get(f), keys)
        row["net_debt"] = _resolve_net_debt(
            p.get("net_debt"), p.get("net_debt_label"), keys)
        row["ev"] = _resolve_labeled("ev", p.get("ev"), p.get("ev_label"), keys)
        # Leverage and EV/EBITDA are printed multiples, not dollar figures, but
        # are verified the same way so an invented "3.5x" is dropped too. The
        # multiple additionally has to come off a line that names EBITDA.
        row["net_leverage"] = _verified_number(p.get("net_leverage"), keys)
        row["ev_ebitda"] = _resolve_labeled(
            "ev_ebitda", p.get("ev_ebitda"), p.get("ev_ebitda_label"), keys)
        row["ev_ebitda_label"] = str(p.get("ev_ebitda_label") or "")

        vals.append(row)

    # Two source tables in one TABLE_DATA cell can describe the same period
    # (an operating summary and a valuation bridge). They are one column;
    # fold the later one into the first's empty slots rather than repeating it.
    merged: list[dict] = []
    by_token: dict[str, dict] = {}
    for v in vals:
        first = by_token.get(v["period"])
        if first is None:
            by_token[v["period"]] = v
            merged.append(v)
            continue
        for f in _RAW_FIELDS:
            if first.get(f) is None and v.get(f) is not None:
                first[f] = v[f]
    vals = merged

    if not any(v.get(f) is not None for v in vals for f in _RAW_FIELDS):
        return []

    applied = _apply_scale(vals, _candidate_multiplier(periods, table_data))
    own = holding_ownership(parsed, table_data, commentary)
    for i, v in enumerate(vals):
        v["units_multiplier"] = applied
        # Ownership is as-of, so it belongs to the newest column alone —
        # repeating it across history would assert a stake the report never
        # claimed for those periods.
        v["ownership_pct"] = own if i == 0 else None

    for v in vals:
        # Complete the EV / EBITDA / multiple triangle: any two give the third.
        # This leg runs FIRST because EBITDA feeds margin, leverage and growth
        # below — deriving it afterwards would leave those blank on a row that
        # visibly has an EBITDA.
        #
        # It is the riskiest of the three legs, so it carries every guard the
        # other two do plus one more: the multiple must be one the GP PRINTED.
        # A multiple we derived ourselves came from EV and EBITDA, so dividing
        # back out would just restate the EBITDA we already had — and if EBITDA
        # were missing there would have been no multiple to derive.
        v["ebitda_derived"] = False
        if (v["ebitda"] is None and v["ev"] is not None and v["ev_ebitda"]
                and v["is_twelve_month"]
                and _multiple_is_on_own_ebitda(v["ev_ebitda_label"])):
            implied = _ratio(v["ev"], v["ev_ebitda"])
            if implied is not None:
                v["ebitda"] = implied
                v["ebitda_derived"] = True

        m = _ratio(v["ebitda"], v["revenue"])
        v["ebitda_margin"] = m * 100.0 if m is not None else None
        # Leverage: use the printed multiple; fall back to net debt / EBITDA.
        v["leverage_derived"] = False
        if v["net_leverage"] is None:
            lev = _ratio(v["net_debt"], v["ebitda"])
            if lev is not None:
                v["net_leverage"] = lev
                v["leverage_derived"] = True
        # EV/EBITDA: printed multiple first, then EV / EBITDA — but ONLY on a
        # column whose EBITDA covers twelve months. Enterprise value is an
        # as-of valuation of the whole business, so dividing it by a 3-month
        # or 9-month stub overstates the multiple by roughly 4x or 1.3x
        # (Recovery Point read 45x against its Q1 EBITDA and ~12x against the
        # LTM figure). A printed multiple is left alone: the GP knows which
        # base they quoted. The ratio guard separately means a negative or
        # zero EBITDA yields nothing rather than a negative multiple.
        v["ev_ebitda_derived"] = False
        v["ev_derived"] = False
        if v["ev_ebitda"] is None and v["is_twelve_month"]:
            mult = _ratio(v["ev"], v["ebitda"])
            if mult is not None:
                v["ev_ebitda"] = mult
                v["ev_ebitda_derived"] = True
        elif (v["ev"] is None and v["ev_ebitda"] is not None
              and v["is_twelve_month"] and v["ebitda"] and v["ebitda"] > 0
              and _multiple_is_on_own_ebitda(v["ev_ebitda_label"])):
            # The other direction: many reports print the multiple and never
            # state enterprise value outright. Only a printed multiple is used
            # here — one we derived ourselves would just return the EV it came
            # from — and only when it is quoted on this period's own EBITDA.
            v["ev"] = v["ev_ebitda"] * v["ebitda"]
            v["ev_derived"] = True

    # The model's own prior_year tag is not trusted: it routinely tags a full
    # fiscal year as the prior year of a part-year current column. Every
    # pairing is re-derived from basis + period end instead.
    #
    # Growth is filled for EVERY column that has a like-for-like year-earlier
    # column in the same grid, not just the newest one — the point of keeping
    # the full history is being able to read the trend down a row.
    for v in vals:
        comp = next((o for o in vals if o is not v and _is_prior_year_of(o, v)), None)
        v["prior_label"] = comp["label"] if comp else None
        v["revenue_growth"] = _pct_change(v["revenue"], comp["revenue"]) if comp else None
        v["ebitda_growth"] = _pct_change(v["ebitda"], comp["ebitda"]) if comp else None

    # "Prior Year" now means one thing only: the current column's comparable.
    current = vals[0] if vals and vals[0].get("slot") == "current" else None
    for v in vals[1:]:
        v["slot"] = "prior_year" if (
            current is not None and _is_prior_year_of(v, current)) else "other"
    return vals


def build_grid(parsed: dict, table_data: str, valuation_date: str,
               commentary: str = "") -> str:
    """Render one holding's fundamentals grid, or "" when nothing verified."""
    vals = verified_periods(parsed, table_data, commentary)
    if not vals:
        return ""
    periods = vals

    headers = ["Metric"] + [_column_header(p, valuation_date) for p in periods]
    rows: list[list[str]] = [
        ["Currency"] + [v["currency"] for v in vals],
        ["Fund Ownership %"] + [_fmt_pct(v["ownership_pct"]) for v in vals],
        ["Revenue"] + [_fmt_money(v["revenue"]) for v in vals],
        ["EBITDA"] + [_fmt_money(v["ebitda"]) for v in vals],
        ["EBITDA Margin"] + [_fmt_pct(v["ebitda_margin"]) for v in vals],
        ["Net Debt"] + [_fmt_money(v["net_debt"]) for v in vals],
        ["Net Leverage"] + [_fmt_mult(v["net_leverage"]) for v in vals],
        ["EV"] + [_fmt_money(v["ev"]) for v in vals],
        ["EV/EBITDA"] + [_fmt_mult(v["ev_ebitda"]) for v in vals],
    ]
    # Growth is year-over-year, so it belongs to the current column only.
    rows.append(["Revenue Growth"] + [_fmt_pct(v["revenue_growth"]) for v in vals])
    rows.append(["EBITDA Growth"] + [_fmt_pct(v["ebitda_growth"]) for v in vals])

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    lines += ["| " + " | ".join(r) + " |" for r in rows]

    computed = ["Margin", "growth"]
    if any(v["ebitda_derived"] for v in vals):
        computed.append("EBITDA")
    if any(v["leverage_derived"] for v in vals):
        computed.append("leverage")
    if any(v["ev_ebitda_derived"] for v in vals):
        computed.append("EV/EBITDA")
    if any(v["ev_derived"] for v in vals):
        computed.append("EV")
    if len(computed) > 2:
        note = (f"{computed[0]}, {', '.join(computed[1:-1])} and {computed[-1]} "
                f"are computed from the figures above (the rest are as printed).")
    else:
        note = "Margin and growth are computed from the figures above."
    lines.append("")
    lines.append(note)
    return "\n".join(lines)


# ─── Prompt / parse ──────────────────────────────────────────────────────────


def _prompt_parts(row: pd.Series) -> tuple[str, str]:
    """(static, varying) halves of the prompt for one row."""
    holding = row.get("HOLDING") or row.get("HOLDING_NAME_EXTRACTED") or "Unknown"
    fund = row.get("ASSET") or row.get("FUND_NAME_EXTRACTED") or "Unknown"
    val_date = str(row.get("VALUATION_DATE") or "the report date")
    table = str(row.get("TABLE_DATA") or "")[:MAX_TABLE_CHARS]
    commentary = str(row.get("COMMENTARY") or "")[:MAX_COMMENTARY_CHARS]
    static = _PROMPT_STATIC_TMPL.format(max_periods=MAX_PERIODS)
    tail = _PROMPT_TAIL_TMPL.format(
        max_periods=MAX_PERIODS,
        holding_name=holding,
        fund_name=fund,
        valuation_date=val_date,
        table_data=table,
        commentary=commentary or "(none)",
    )
    return static, tail


def _parse_response(text: str) -> dict:
    """The model's full reply: the periods array PLUS the holding-level
    ownership fields that sit beside it."""
    data = _parse_json_object(text)
    periods = data.get("periods") if isinstance(data, dict) else None
    return {
        "periods": periods if isinstance(periods, list) else [],
        "ownership_pct": data.get("ownership_pct") if isinstance(data, dict) else None,
        "ownership_label": data.get("ownership_label") if isinstance(data, dict) else None,
    }


def _parse_json_object(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:-1])
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return {}
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            return {}
    return data if isinstance(data, dict) else {}


# ─── Public entry point ──────────────────────────────────────────────────────


def extract_fundamentals(consolidated_df: pd.DataFrame, progress=None,
                         model: str | None = None) -> pd.DataFrame:
    """Add the FUNDAMENTALS column to a consolidated DataFrame.

    Only rows with non-empty TABLE_DATA are sent. Uses the Batch API (with a
    cached prompt prefix) and falls back to sequential calls when the batch
    path is unavailable.

    `progress` is an optional Stage handle (see `StatusWriter.stage`).
    `model` (None -> FUNDAMENTALS_MODEL) picks the model per-run.
    """
    model = model or FUNDAMENTALS_MODEL
    df = consolidated_df.copy()
    df["FUNDAMENTALS"] = ""
    df["FUND_OWNERSHIP_PCT"] = ""

    if "TABLE_DATA" not in df.columns and "COMMENTARY" not in df.columns:
        print("No TABLE_DATA or COMMENTARY column — skipping fundamentals")
        return df

    # Table data drives every financial figure, but `ownership_pct` can be
    # stated in prose alone, so a row with only commentary still has something
    # to extract and must not be gated out.
    def _long(col: str):
        return (df[col].astype(str).str.strip().str.len() > 40
                if col in df.columns else pd.Series(False, index=df.index))

    has_source = _long("TABLE_DATA") | _long("COMMENTARY")
    to_run = df[has_source]
    if to_run.empty:
        print("No rows with table data or commentary — skipping fundamentals")
        return df

    print(f"\nExtracting fundamentals for {len(to_run)} rows...")
    if progress is not None:
        progress.update(0, total=len(to_run), label="rows")

    results = _run_batch(to_run, progress=progress, model=model)
    if results is None:
        print("Batch API failed, falling back to sequential...")
        results = _run_sequential(to_run, progress=progress, model=model)

    filled = 0
    owned = 0
    for idx, parsed in results.items():
        table = str(df.at[idx, "TABLE_DATA"] or "")
        comm = str(df.at[idx, "COMMENTARY"] or "") if "COMMENTARY" in df.columns else ""
        grid = build_grid(parsed, table, str(df.at[idx, "VALUATION_DATE"] or ""), comm)
        df.at[idx, "FUNDAMENTALS"] = grid
        if grid:
            filled += 1
        # Independent of the grid: a holdings schedule can disclose the fund's
        # stake and no financials at all, and that row still deserves the
        # column even though it has no fundamentals history to render.
        own = holding_ownership(parsed, table, comm)
        if own is not None:
            df.at[idx, "FUND_OWNERSHIP_PCT"] = f"{own:.1f}%"
            owned += 1

    if progress is not None:
        progress.update(len(to_run), total=len(to_run), label="rows")
    print(f"Fundamentals complete: {filled}/{len(to_run)} rows with a source "
          f"produced a grid ({len(df)} rows total); {owned} carry a fund ownership %")
    return df


def _run_batch(to_run: pd.DataFrame, progress=None,
               model: str | None = None) -> Optional[dict]:
    model = model or FUNDAMENTALS_MODEL
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    client = anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)

    requests = []
    idx_map: dict[str, object] = {}
    static_text = ""
    for i, (idx, row) in enumerate(to_run.iterrows()):
        static_text, tail = _prompt_parts(row)
        custom_id = f"fund-{i}"
        idx_map[custom_id] = idx
        requests.append({
            "custom_id": custom_id,
            "params": {
                "model": model,
                "max_tokens": 4096,
                **thinking_kwargs(model),
                "messages": [{
                    "role": "user",
                    "content": cached_content_blocks(static_text, tail),
                }],
            },
        })

    prewarm_prompt_cache(client, model, static_text)

    def _parse_text(text: str) -> list[dict]:
        return [_parse_response(text)]

    def _on_poll(current: int, total: int) -> None:
        if progress is not None:
            progress.update(current, total=total, label="rows")

    raw_results, _failed = submit_and_poll(
        client=client,
        requests=requests,
        parse_fn=_parse_text,
        label="Fundamentals",
        progress_callback=_on_poll,
    )
    if raw_results is None:
        return None

    out: dict = {}
    for custom_id, parsed in raw_results.items():
        df_idx = idx_map.get(custom_id)
        if df_idx is None:
            continue
        out[df_idx] = (parsed[0] if parsed else None) or {"periods": []}
    return out


def _run_sequential(to_run: pd.DataFrame, progress=None,
                    model: str | None = None) -> dict:
    model = model or FUNDAMENTALS_MODEL
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return {}

    client = anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)
    out: dict = {}
    total = len(to_run)
    for i, (idx, row) in enumerate(to_run.iterrows()):
        static_text, tail = _prompt_parts(row)
        try:
            message = client.messages.create(
                model=model,
                max_tokens=4096,
                **thinking_kwargs(model),
                messages=[{
                    "role": "user",
                    "content": cached_content_blocks(static_text, tail),
                }],
            )
            out[idx] = _parse_response(response_text(message))
        except Exception as e:  # noqa: BLE001 — one bad row must not kill the stage
            print(f"  Fundamentals failed for row {idx}: {e}")
            out[idx] = {"periods": []}
        if progress is not None:
            progress.update(i + 1, total=total, label="rows")
    return out
