"""Sentiment scoring for consolidated GP commentary.

Assigns a 1–5 score to each holding's commentary based on how positive
the GP's outlook is for that specific company. Uses the extraction model
(gp_notes/config.py: CLAUDE_MODEL) via the Batch API for efficiency.
"""

import json
import os

import anthropic
import pandas as pd

from gp_notes.llm.batch import submit_and_poll
from gp_notes.config import CLAUDE_MODEL
from gp_notes.llm.utils import response_text


SENTIMENT_MODEL = CLAUDE_MODEL

# Sentiment deliberately leaves thinking at the model's default (on, for the
# 5.5 generation) — scoring a GP's outlook is a judgement task that benefits
# from it, unlike the extraction paths, which disable it via
# `llm_utils.thinking_kwargs`. Thinking is billed as output and drawn from this
# budget, so it is sized for reasoning + a short JSON answer rather than the
# answer alone.
SENTIMENT_MAX_TOKENS = 4096

SENTIMENT_PROMPT = """\
You are a private equity analyst scoring GP (General Partner) commentary about a \
portfolio company on a 1–5 sentiment scale.

Company: {holding_name}
Fund: {fund_name}

## Scoring Guide

**5 — Strongly Positive**
Strong revenue/EBITDA growth, successful exits or realizations at high multiples, \
major strategic wins (large acquisitions, marquee customer wins), expanding margins, \
ahead of plan, IPO or sale process at attractive valuations, record performance.

**4 — Positive**
Solid growth, stable operations, new product launches gaining traction, healthy \
pipeline, modest margin improvement, performing at or above expectations, successful \
refinancing, positive industry tailwinds.

**3 — Neutral / Mixed**
Flat performance, company in transition or early-stage pivot, some positives offset by \
negatives, "in line with plan" without strong conviction, no material change in outlook, \
early investment with limited operating history to judge.

**2 — Negative**
Slowing growth, increased churn, margin compression, management turnover, missed \
targets, restructuring or cost cuts driven by underperformance, valuation write-downs, \
challenging competitive dynamics, elongated sales cycles.

**1 — Strongly Negative**
Significant valuation write-down or write-off, failed turnaround, loss of key customers, \
severe cash burn with unclear path to profitability, bankruptcy risk, total loss of \
investment, distressed sale, operational crisis.

## Important Rules

- Score the GP's OUTLOOK for the company, not just current results. A company with \
poor past results but a clear turnaround story may deserve a 3, not a 1.
- If the commentary describes a realized exit at a strong multiple, that's a 4 or 5 \
even if the company had challenges.
- Weight forward-looking statements heavily — "expects growth to accelerate" vs \
"growth expected to slow".
- If commentary is purely factual with no opinion (e.g., just describing what the \
company does), score 3.
- Valuation write-ups → positive signal. Valuation write-downs → negative signal.

## Commentary

{commentary}

Output discipline: return ONLY a single line of JSON. No preamble, no code fences,
no explanation outside the JSON. Your response must start with `{{` and end with `}}`.
Example: {{"score": 4, "reason": "Marquee customer win and margin expansion guided to continue."}}
"""


def score_sentiment(consolidated_df: pd.DataFrame, progress=None,
                     model: str | None = None) -> pd.DataFrame:
    """Add SENTIMENT column (1–5) to the consolidated DataFrame.

    Uses Batch API for efficiency — sends all rows in one batch.
    Falls back to sequential if batch fails.

    `progress` is an optional Stage handle (anything with an
    `update(current, total=, label=)` method, e.g. the object yielded
    by StatusWriter.stage(Stage.SENTIMENT)). When provided, batch poll
    updates and sequential per-row progress flow through it.

    `model` (None -> SENTIMENT_MODEL) picks the scoring model per-run.
    """
    model = model or SENTIMENT_MODEL
    df = consolidated_df.copy()

    # Only score rows that have commentary
    has_commentary = df["COMMENTARY"].astype(str).str.strip().str.len() > 20
    to_score = df[has_commentary].copy()

    if to_score.empty:
        df["SENTIMENT"] = None
        df["SENTIMENT_REASON"] = ""
        return df

    print(f"\nScoring sentiment for {len(to_score)} rows...")
    if progress is not None:
        progress.update(0, total=len(to_score), label="rows")

    results = _score_batch(to_score, progress=progress, model=model)
    if results is None:
        print("Batch API failed, falling back to sequential...")
        results = _score_sequential(to_score, progress=progress, model=model)

    # Map results back
    df["SENTIMENT"] = None
    df["SENTIMENT_REASON"] = ""
    for idx, (score, reason) in results.items():
        df.at[idx, "SENTIMENT"] = score
        df.at[idx, "SENTIMENT_REASON"] = reason

    scored = df["SENTIMENT"].notna().sum()
    if progress is not None:
        progress.update(int(scored), total=len(to_score), label="rows")
    print(f"Sentiment scoring complete: {scored}/{len(df)} rows scored")
    if scored > 0:
        dist = df["SENTIMENT"].dropna().value_counts().sort_index()
        print(f"Distribution:\n{dist.to_string()}")

    return df


def _build_prompt(row: pd.Series) -> str:
    holding = row.get("HOLDING") or row.get("HOLDING_NAME_EXTRACTED", "Unknown")
    fund = row.get("ASSET") or row.get("FUND_NAME_EXTRACTED", "Unknown")
    commentary = str(row["COMMENTARY"])[:4000]  # cap to avoid token bloat
    return SENTIMENT_PROMPT.format(
        holding_name=holding,
        fund_name=fund,
        commentary=commentary,
    )


def _parse_score(text: str) -> tuple[int | None, str]:
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1])
    try:
        result = json.loads(text)
        score = int(result["score"])
        reason = result.get("reason", "")
        if 1 <= score <= 5:
            return score, reason
    except (json.JSONDecodeError, KeyError, ValueError):
        pass
    return None, ""


def _score_batch(to_score: pd.DataFrame, progress=None, model: str | None = None) -> dict | None:
    """Score all rows using the Message Batches API."""
    model = model or SENTIMENT_MODEL
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)

    requests = []
    idx_map = {}  # custom_id -> dataframe index
    for i, (idx, row) in enumerate(to_score.iterrows()):
        custom_id = f"sent-{i}"
        idx_map[custom_id] = idx
        requests.append({
            "custom_id": custom_id,
            "params": {
                "model": model,
                "max_tokens": SENTIMENT_MAX_TOKENS,
                "messages": [{"role": "user", "content": _build_prompt(row)}],
            },
        })

    # Use shared batch utility with retry
    def _parse_score_text(text: str) -> list[dict]:
        """Wrapper to make _parse_score compatible with submit_and_poll."""
        score, reason = _parse_score(text)
        return [{"score": score, "reason": reason}]

    def _on_poll(current: int, total: int) -> None:
        if progress is not None:
            progress.update(current, total=total, label="rows")

    raw_results, _failed = submit_and_poll(
        client=client,
        requests=requests,
        parse_fn=_parse_score_text,
        label="Sentiment",
        progress_callback=_on_poll,
    )

    if raw_results is None:
        return None

    results = {}
    for custom_id, parsed in raw_results.items():
        df_idx = idx_map.get(custom_id)
        if df_idx is None:
            continue
        if parsed and parsed[0].get("score") is not None:
            results[df_idx] = (parsed[0]["score"], parsed[0]["reason"])
        else:
            results[df_idx] = (None, "")

    return results


def _score_sequential(to_score: pd.DataFrame, progress=None, model: str | None = None) -> dict:
    """Score rows one at a time. Fallback when batch API is down."""
    model = model or SENTIMENT_MODEL
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return {}

    client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
    results = {}
    total = len(to_score)

    for i, (idx, row) in enumerate(to_score.iterrows()):
        if i > 0 and i % 50 == 0:
            print(f"  Scored {i}/{total}...")

        try:
            message = client.messages.create(
                model=model,
                max_tokens=SENTIMENT_MAX_TOKENS,
                messages=[{"role": "user", "content": _build_prompt(row)}],
            )
            score, reason = _parse_score(response_text(message))
            results[idx] = (score, reason)
        except Exception as e:
            print(f"  Sentiment scoring failed for row {idx}: {e}")
            results[idx] = (None, "")

        if progress is not None:
            progress.update(i + 1, total=total, label="rows")

    return results
