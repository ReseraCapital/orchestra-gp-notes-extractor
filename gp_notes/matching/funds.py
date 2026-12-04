"""Fund-name matching: "Fund IV" in a PDF -> an ASSET_GUID in the holdings database.

Ladder (cheapest first):
  1. in-memory cache for this process
  2. persistent cache  <output_dir>/cache/fund_mapping.json
  3. exact match after normalizing case and entity suffixes (", L.P." etc.)
  4. manager shortcut: "Fund V" in a PDF from manager X -> X's only fund ending in V
  5. Claude (cheap model), given the candidate fund list and prior matches

Successful matches are persisted. No-matches are cached in memory only, so a
fund added to the database later is picked up on the next run.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import threading
from pathlib import Path

import anthropic
import pandas as pd

from gp_notes.config import CLAUDE_MODEL_CHEAP
from gp_notes.llm.utils import response_text, temperature_kwargs, thinking_kwargs
from gp_notes.matching.holdings import _match_executor

_WALL_TIMEOUT_S = 240.0


def normalize_fund_name(name: str | None) -> str:
    """Lowercase and drop one trailing entity suffix, so "Example III, L.P." == "Example III"."""
    if not name or not isinstance(name, str):
        return ""
    n = name.strip().lower()
    n = re.sub(
        r",?\s*(l\.?p\.?|l\.?l\.?c\.?|l\.?l\.?p\.?|inc\.?|ltd\.?|gmbh|"
        r"s\.?p\.?a\.?|b\.?v\.?|n\.?v\.?|s\.?a\.?|sccvp?|scsp|kg|ag|plc|"
        r"corp\.?|co\.?)\s*$",
        "", n,
    )
    n = re.sub(r"[,.]", "", n)
    return re.sub(r"\s+", " ", n).strip()


class FundMatcher:
    def __init__(self, cache_file: Path, model: str | None = None):
        self.cache_file = Path(cache_file)
        self.model = model or CLAUDE_MODEL_CHEAP
        self._lock = threading.Lock()
        self._memory: dict[tuple, str | None] = {}

    # ── persistent cache ─────────────────────────────────────────────────────
    def load_mapping(self) -> dict:
        """Persisted matches (entries without a GUID are ignored)."""
        if not self.cache_file.exists():
            return {}
        try:
            raw = json.loads(self.cache_file.read_text())
            return {k: v for k, v in raw.items() if v.get("asset_guid")}
        except (json.JSONDecodeError, OSError):
            return {}

    def _remember(self, hint: str, asset: str, guid: str, method: str) -> None:
        with self._lock:
            mapping = self.load_mapping()
            mapping[hint] = {"matched_asset": asset, "asset_guid": guid, "method": method}
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(mapping, indent=2, default=str))
            os.replace(tmp, self.cache_file)

    # ── matching ─────────────────────────────────────────────────────────────
    def match(self, hint: str, holdings: pd.DataFrame, manager: str | None = None) -> str | None:
        """ASSET_GUID for fund name `hint` among the funds in `holdings`, or None."""
        if not hint:
            return None
        valid_guids = set(holdings["ASSET_GUID"].dropna())
        mem_key = (hint, frozenset(valid_guids))
        with self._lock:
            if mem_key in self._memory:
                return self._memory[mem_key]

        result = self._match_uncached(hint, holdings, manager, valid_guids)
        with self._lock:
            self._memory[mem_key] = result
        return result

    def _match_uncached(self, hint, holdings, manager, valid_guids) -> str | None:
        mapping = self.load_mapping()
        cached = mapping.get(hint)
        if cached and cached.get("asset_guid") in valid_guids:
            return cached["asset_guid"]

        assets = (holdings[["ASSET", "ASSET_GUID"]].dropna().drop_duplicates("ASSET_GUID")
                  .set_index("ASSET")["ASSET_GUID"].to_dict())

        # Exact after normalization.
        norm = normalize_fund_name(hint)
        for name, guid in assets.items():
            if norm and normalize_fund_name(name) == norm:
                print(f"  Fund matched (exact): '{hint}' -> '{name}'")
                self._remember(hint, name, guid, "exact_normalized")
                return guid

        # Manager shortcut for generic labels ("Fund V", "Co-Investment V").
        if manager:
            h, m = hint.strip().lower(), manager.strip().lower()
            hits = []
            for name in assets:
                lname = name.lower()
                if not lname.startswith(m):
                    continue
                tail = lname[len(m):].strip(" ,.-_")
                if h == tail or tail.endswith(" " + h) or h in tail.split():
                    hits.append(name)
            if len(hits) == 1:
                print(f"  Fund matched (manager prefix): '{hint}' -> '{hits[0]}'")
                self._remember(hint, hits[0], assets[hits[0]], "manager_prefix")
                return assets[hits[0]]

        name = self._claude_match(hint, list(assets), manager, mapping)
        if name and name in assets:
            print(f"  Fund matched (claude): '{hint}' -> '{name}'")
            self._remember(hint, name, assets[name], "claude")
            return assets[name]
        return None

    def _claude_match(self, hint: str, asset_names: list[str], manager: str | None,
                      mapping: dict) -> str | None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key or not asset_names:
            return None
        gp = hint.split()[0].lower()
        prior = [(k, v["matched_asset"]) for k, v in mapping.items()
                 if v.get("matched_asset") and k.lower().startswith(gp)][:15]
        prior_block = ""
        if prior:
            examples = "\n".join(f'  "{k}" → "{v}"' for k, v in prior)
            prior_block = ("\n## Previously Matched Fund Names (for reference)\n"
                           f"These are fund names from the same GP we have already matched. "
                           f"Use these as patterns:\n{examples}\n")
        manager_block = ""
        if manager:
            manager_block = (
                f"\n## Manager Context\n"
                f"This PDF is from a SINGLE manager: \"{manager}\". Every fund mentioned in\n"
                f"this PDF belongs to {manager}. The known funds list above is already\n"
                f"filtered to {manager}'s funds. If the PDF uses a short name like\n"
                f"\"Fund V\" or \"Co-Investment Fund V\" without the manager prefix,\n"
                f"resolve it against the {manager} funds shown above.\n"
            )
        asset_list = "\n".join(f"- {n}" for n in asset_names)
        prompt = f"""Match this fund name from a PDF report to the correct fund in our database.

Fund name from PDF: "{hint}"

Known funds in our database:
{asset_list}
{manager_block}{prior_block}
IMPORTANT RULES:
- Pay close attention to the fund NUMBER (VI, VII, VIII, IX, etc.) and type.
- "Fund VIII" and "Fund IX" are DIFFERENT funds. Numbers must match exactly.
- Different fund families are DIFFERENT even from the same manager.
  For example, "<GP> Senior Equity VI" is NOT the same as "<GP> Partners IX" or
  "<GP> Heritage Partners II" — these are completely different fund products.
- A fund name from the PDF without the manager prefix (e.g. "Fund V" in a
  PDF you know is from manager X) refers to that manager's fund of that
  number — match it against the corresponding numbered entry in the list.
- A fund name WITHOUT a number sometimes refers to the GP's first or core
  fund (e.g. "<GP> Heritage Partners" = "<GP> Heritage Partners I"). Apply
  this only when the candidate list has a clear single unnumbered or
  Roman-I match. When ambiguous, return null rather than guessing.
- Variant suffixes ("Master", "Feeder", "Onshore", "Offshore", "-A", "-P",
  "USD", "EUR", "Co-Investment") refer to the SAME underlying fund. If the
  PDF says "Fund VIII Lux Master" and the DB has "Fund VIII Lux Master",
  match exactly. If the DB has only "Fund VIII" (no variant), only match
  when no variant-specific entry exists.
- Only return a match if you are CERTAIN it is the exact same fund.
- If the fund from the PDF does not exist in the database list, return null.

Output discipline: return ONLY a single line of JSON. No preamble, no code
fences. Your response must start with `{{` and end with `}}`.
- If CERTAIN match: {{"match": "exact fund name from the list above"}}
- If no match or uncertain: {{"match": null}}"""

        def _call() -> str | None:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
            message = client.messages.create(
                model=self.model, max_tokens=128,
                **temperature_kwargs(self.model), **thinking_kwargs(self.model),
                messages=[{"role": "user", "content": prompt}],
            )
            text = response_text(message).strip()
            found = re.search(r"\{[^{}]*\}", text, re.DOTALL)
            return json.loads(found.group(0) if found else text).get("match")

        # Hard wall-clock ceiling: the SDK has been seen to hang under load.
        try:
            return _match_executor.submit(_call).result(timeout=_WALL_TIMEOUT_S)
        except concurrent.futures.TimeoutError:
            print(f"  Fund matching timed out for '{hint}' after {_WALL_TIMEOUT_S:.0f}s")
        except Exception as e:
            print(f"  Fund matching failed for '{hint}': {e}")
        return None
