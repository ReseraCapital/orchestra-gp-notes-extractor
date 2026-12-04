"""Fund scoping: narrow the holdings list to the funds a PDF is about.

Extraction and matching both work best against a short, relevant holdings list
(one manager's funds) instead of every fund in the database. A document's
scope is resolved in this order:

  1. `asset_guids` supplied by the source             -> exactly those funds
  2. `fund_name` supplied by the source               -> fund-name match
  3. the PDF filename                                 -> manager prefix
       a. explicit alias map (settings: pipeline.asset_prefix_aliases)
       b. a prefix already resolved earlier in this batch
       c. the GP name appearing literally in the filename
       d. Claude (cheap model) given the fund list
       e. acronym derived from fund names ("ASDLF" -> "Ares Senior Direct ...")

A prefix is only accepted when it matches the START of at least one fund name.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

import anthropic
import pandas as pd

from gp_notes.config import CLAUDE_MODEL_CHEAP
from gp_notes.llm.utils import response_text, temperature_kwargs, thinking_kwargs

# Entity/legal suffix tokens always dropped from acronyms.
_ACRO_ENTITY = {
    "LP", "LLC", "LTD", "INC", "CO", "THE", "AND", "OF",
    "PARTNERSHIP", "LIMITED", "MASTER", "FEEDER", "SICAV", "SIF", "SCA",
}
# Generic descriptors that filename acronyms sometimes keep and sometimes drop
# ("ASDLF" keeps Fund's F; "ASDL" drops it). Both variants are generated.
_ACRO_GENERIC = {
    "FUND", "FUNDS", "PARTNERS", "CAPITAL", "VENTURES", "GROUP", "GROWTH",
    "MANAGEMENT", "INVESTMENTS", "EQUITY", "CREDIT", "OPPORTUNITIES",
}


@dataclass
class Scope:
    """The holdings a document is matched against, plus context for prompts."""
    holdings: pd.DataFrame
    manager: str | None = None            # prefix / manager name, used as prompt context
    pinned_asset_guid: str | None = None  # set when the document is known to cover ONE fund
    how: str = ""                         # human-readable resolution note
    notes: list[str] = field(default_factory=list)

    @property
    def fund_names(self) -> list[str]:
        return self.holdings["ASSET"].dropna().unique().tolist()


class FundScopeResolver:
    def __init__(self, all_holdings: pd.DataFrame, aliases: dict | None = None,
                 fund_matcher=None, model: str | None = None):
        self.all_holdings = all_holdings
        self.asset_names = sorted(all_holdings["ASSET"].dropna().unique().tolist())
        self.aliases = {k.upper(): v for k, v in (aliases or {}).items()}
        self.fund_matcher = fund_matcher
        self.model = model or CLAUDE_MODEL_CHEAP
        self._prefix_cache: dict[str, str | None] = {}

    # ── public ───────────────────────────────────────────────────────────────
    def resolve(self, doc) -> Scope | None:
        """Scope for a `SourceDocument`; None when no fund could be identified."""
        if doc.asset_guids:
            guids = {g.strip().upper() for g in doc.asset_guids if g and g.strip()}
            scoped = self.all_holdings[self.all_holdings["ASSET_GUID"].str.upper().isin(guids)]
            if not scoped.empty:
                return self._pinned_or_union(scoped, doc.manager, "source asset_guids")

        if doc.fund_name and self.fund_matcher is not None:
            guid = self.fund_matcher.match(doc.fund_name, self.all_holdings, manager=doc.manager)
            if guid:
                scoped = self.all_holdings[self.all_holdings["ASSET_GUID"] == guid]
                return self._pinned_or_union(scoped, doc.manager, f"source fund_name {doc.fund_name!r}")

        prefix = self.prefix_for_filename(doc.filename)
        if prefix is None:
            return None
        scoped = self.all_holdings[self.all_holdings["ASSET"].str.startswith(prefix, na=False)]
        if scoped.empty:
            return None
        return Scope(holdings=scoped, manager=prefix, how=f"filename prefix {prefix!r}")

    def retry_unresolved(self) -> None:
        """Forget cached misses so a second pass can reuse prefixes learned later."""
        self._prefix_cache = {k: v for k, v in self._prefix_cache.items() if v is not None}

    # ── helpers ──────────────────────────────────────────────────────────────
    @staticmethod
    def _pinned_or_union(scoped: pd.DataFrame, manager: str | None, how: str) -> Scope:
        guids = scoped["ASSET_GUID"].unique().tolist()
        return Scope(holdings=scoped, manager=manager or None,
                     pinned_asset_guid=guids[0] if len(guids) == 1 else None, how=how)

    def _valid(self, prefix: str | None) -> str | None:
        if prefix and any(a.startswith(prefix) for a in self.asset_names):
            return prefix
        return None

    @staticmethod
    def _filename_tokens(filename: str) -> list[str]:
        stem = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE)
        return [t.upper() for t in re.split(r"[^A-Za-z0-9]+", stem) if re.search(r"[A-Za-z]", t)]

    def prefix_for_filename(self, filename: str) -> str | None:
        if filename in self._prefix_cache:
            return self._prefix_cache[filename]
        prefix = (self._alias_prefix(filename)
                  or self._reused_prefix(filename)
                  or self._direct_name_prefix(filename)
                  or self._claude_prefix(filename)
                  or self._acronym_prefix(filename))
        self._prefix_cache[filename] = prefix
        print(f"  Fund prefix for '{filename}': {prefix!r}")
        return prefix

    def _alias_prefix(self, filename: str) -> str | None:
        tokens = set(self._filename_tokens(filename))
        for token, prefix in self.aliases.items():
            if token in tokens and self._valid(prefix):
                return prefix
        return None

    def _reused_prefix(self, filename: str) -> str | None:
        for prefix in {v for v in self._prefix_cache.values() if v}:
            if prefix.lower() in filename.lower():
                return prefix
        return None

    def _direct_name_prefix(self, filename: str) -> str | None:
        """GP name (fund name minus fund number / suffix) appears in the filename."""
        clean = filename.lower().replace(".pdf", "")
        for asset in sorted(set(self.asset_names), key=len, reverse=True):
            gp = re.split(r"\s+(?:Fund|[IVX]+[,.]?\s|L\.P\.|LLC|Co-investment)", asset)[0].strip()
            if len(gp) >= 4 and gp.lower() in clean:
                prefix = self._valid(gp.split()[0])
                if prefix:
                    return prefix
        return None

    @staticmethod
    def _asset_acronyms(asset: str) -> set[str]:
        words = [w for w in re.split(r"[^A-Za-z]+", asset) if w]
        full, core = [], []
        for w in words:
            wu = w.upper()
            if wu in _ACRO_ENTITY or re.fullmatch(r"[IVXLC]+", wu):
                continue
            full.append(wu[0])
            if wu not in _ACRO_GENERIC:
                core.append(wu[0])
        return {"".join(full), "".join(core)}

    def _acronym_prefix(self, filename: str) -> str | None:
        by_acro: dict[str, list[str]] = {}
        for asset in set(self.asset_names):
            for acro in self._asset_acronyms(asset):
                if len(acro) >= 3:
                    by_acro.setdefault(acro, []).append(asset)
        for token in set(self._filename_tokens(filename)):
            assets = by_acro.get(token) if len(token) >= 3 else None
            if not assets:
                continue
            # Word-level common prefix across all funds sharing the acronym.
            common: list[str] = []
            for parts in zip(*[re.split(r"(\s+)", a) for a in assets]):
                if len(set(parts)) != 1:
                    break
                common.append(parts[0])
            prefix = self._valid("".join(common).strip() or assets[0])
            if prefix:
                return prefix
        return None

    def _claude_prefix(self, filename: str) -> str | None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key or not self.asset_names:
            return None
        asset_list = "\n".join(f"- {name}" for name in self.asset_names)
        prompt = f"""Given this PDF filename from a private equity investor report:
"{filename}"

And these known fund/asset names in our database:
{asset_list}

Identify which fund family this PDF belongs to and return the shortest prefix string
that matches the START of ALL funds from that GP in the database.

GUIDELINES:
- Filenames often have date prefixes (e.g. "2025.06.30", "10.27.25") and operational
  suffixes (e.g. "Investor Reports", "Quarterly Report", "Capital Account Statement",
  "CAS", "Update Call", fund numbers like "III"/"IV"). IGNORE dates and operational
  language; focus on the GP/manager identifier.
- Acronyms / abbreviations are common. DO NOT rely on memorized GP names — derive
  the abbreviation from the candidate list. For each GP family in the candidate list,
  build its likely acronym from the capital letters of the words in the GP name
  (drop common suffix words like "Partners", "Capital", "Ventures", "Group", "Fund",
  fund-number tokens, and entity types). If a token in the filename matches the
  CAPITAL-LETTER initials of one of those GP names, that's the prefix to use.
- The prefix you return is the SHORTEST string at the START of every fund of that GP.
  E.g. if the candidate list has "Accel Growth Fund II" and "Accel Growth Fund III",
  the prefix is "Accel".

Output discipline: return ONLY a single line of JSON. No code fences, no preamble.
Your response must start with `{{` and end with `}}`.
- If you find a match: {{"prefix": "<the prefix string>"}}
- If you truly cannot determine a matching prefix: {{"prefix": null}}"""
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
            message = client.messages.create(
                model=self.model, max_tokens=128,
                **thinking_kwargs(self.model), **temperature_kwargs(self.model),
                messages=[{"role": "user", "content": prompt}],
            )
            text = response_text(message).strip()
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:-1])
            return self._valid(json.loads(text).get("prefix"))
        except Exception as e:
            print(f"  Prefix lookup via Claude failed for '{filename}': {e}")
            return None


_FUND_HINT_CACHE: dict = {}


def fund_hint_from_filename(filename: str, scope: Scope, model: str | None = None) -> str | None:
    """Soft fallback for items with no extracted fund name: the fund the filename names.

    1. one fund in scope           -> that fund
    2. exactly one fund whose number token (II / 3 / IX) appears in the filename
    3. ask Claude to pick one fund from the scope, or null when ambiguous
    Returns an ASSET_GUID or None.
    """
    key = (filename, scope.manager or "", tuple(sorted(scope.holdings["ASSET_GUID"].unique())))
    if key in _FUND_HINT_CACHE:
        return _FUND_HINT_CACHE[key]

    candidates = scope.holdings[["ASSET", "ASSET_GUID"]].dropna().drop_duplicates()
    result = None
    if len(candidates) == 1:
        result = candidates.iloc[0]["ASSET_GUID"]
    elif not candidates.empty:
        fn = re.sub(r"\s+", " ", re.sub(r"[_\-./]+", " ", filename.lower())).strip()
        tokens = {t for t in fn.split() if t and not t[0].isdigit()}
        manager = (scope.manager or "").lower()
        hits = []
        for _, row in candidates.iterrows():
            suffix = row["ASSET"]
            if manager and suffix.lower().startswith(manager):
                suffix = suffix[len(manager):]
            m = re.search(r"\b([IVX]+|[1-9][0-9]?)\b", suffix.upper())
            if m and m.group(1).lower() in tokens:
                hits.append(row["ASSET_GUID"])
        result = hits[0] if len(hits) == 1 else _claude_fund_hint(filename, candidates, scope.manager, model)
    _FUND_HINT_CACHE[key] = result
    return result


def _claude_fund_hint(filename: str, candidates: pd.DataFrame, manager: str | None,
                      model: str | None) -> str | None:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    model = model or CLAUDE_MODEL_CHEAP
    asset_list = "\n".join(f"- {a}" for a in candidates["ASSET"].tolist())
    manager_line = f' Manager: "{manager}".' if manager else ""
    prompt = (
        f"Identify which SINGLE fund a PDF filename refers to, from the\n"
        f"candidate list below.{manager_line}\n\n"
        f"Filename: \"{filename}\"\n\n"
        f"Candidate funds:\n{asset_list}\n\n"
        f"Rules:\n"
        f"- Match the EXACT fund: the fund-number tokens must match\n"
        f"  (Roman or Arabic — III == 3, but VIII != IX).\n"
        f"- Filename abbreviations are common; DERIVE them on the fly from\n"
        f"  the candidate list (capital letters of each candidate's words, dropping\n"
        f"  generic words like Partners / Capital / Fund and entity types).\n"
        f"- Variant suffixes (Master / Feeder / Onshore / Offshore / -A / -P /\n"
        f"  USD / EUR / Co-Investment) are part of the fund name. Keep them when\n"
        f"  the filename names a variant, otherwise pick the un-suffixed candidate.\n"
        f"- If the filename names MULTIPLE funds or is too generic to land on one\n"
        f"  candidate, return null. Better to return null than guess.\n\n"
        f"Output discipline: return ONLY a single line of JSON. No code\n"
        f"fences. Start with `{{`, end with `}}`.\n"
        f'- If you can pick ONE fund: {{"fund": "<exact name from list>"}}\n'
        f'- Otherwise: {{"fund": null}}'
    )
    try:
        client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
        msg = client.messages.create(
            model=model, max_tokens=128,
            **thinking_kwargs(model), **temperature_kwargs(model),
            messages=[{"role": "user", "content": prompt}],
        )
        text = response_text(msg).strip()
        if text.startswith("```"):
            text = "\n".join(text.split("\n")[1:-1])
        picked = json.loads(text).get("fund")
        row = candidates[candidates["ASSET"] == picked] if picked else candidates.iloc[0:0]
        return None if row.empty else row.iloc[0]["ASSET_GUID"]
    except Exception as e:
        print(f"  Filename fund hint via Claude failed for '{filename}': {e}")
        return None
