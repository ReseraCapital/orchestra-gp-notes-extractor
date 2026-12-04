"""Shared helpers for calling the Anthropic Messages API across model families.

Two API behaviors differ by model generation and break code written for the
older families when the extraction/matching model is switched (e.g. to
``claude-sonnet-5`` or ``claude-opus-4-8`` via the per-run model dropdown):

1. **Sampling parameters removed.** ``claude-sonnet-5``, the Opus 4.7/4.8
   family, and ``claude-fable-5`` / ``claude-mythos-5`` reject an explicit
   ``temperature`` (and ``top_p`` / ``top_k``) with a 400. The older families
   we run (``claude-haiku-4-5``, ``claude-sonnet-4-6``, and anything earlier)
   still accept ``temperature`` and we WANT ``temperature=0`` there for
   determinism. ``temperature_kwargs`` returns the right thing per model.

2. **Thinking blocks.** Responses from the newer families can begin with a
   ``ThinkingBlock``, so ``message.content[0].text`` grabs the wrong block (or
   ``AttributeError``s on a block with no ``.text``). ``response_text`` selects
   and concatenates the TextBlock(s) instead.

These were first solved in an earlier extraction track; this module is the
shared home so every call site behaves identically.
"""
from __future__ import annotations


# Model families that STILL accept the `temperature` sampling parameter.
#
# Allowlist (not denylist): the API removed `temperature`/`top_p`/`top_k` from
# claude-sonnet-5, the Opus 4.7/4.8 family, and claude-fable-5 / claude-mythos-5
# (sending any of them 400s). Only the older families below still accept it, and
# we send temperature=0 there for run-to-run determinism. Any model string we
# don't recognize is treated as newer → no temperature (safe: a rejected
# parameter is a hard 400, an omitted one just uses the model's own sampling).
_TEMPERATURE_MODEL_PREFIXES: tuple[str, ...] = (
    "claude-haiku-4-5",
    "claude-sonnet-4-6",
    # Legacy families that predate the sampling-parameter removal.
    "claude-haiku-3",
    "claude-sonnet-4-5",
    "claude-sonnet-4-0",
    "claude-sonnet-3",
    "claude-opus-4-5",
    "claude-opus-4-1",
    "claude-opus-4-0",
    "claude-opus-3",
    "claude-3",
    "claude-2",
)


# ── Thinking ────────────────────────────────────────────────────────────────
# The 5.5 generation flipped the default: on claude-haiku-4-5 / claude-sonnet-4-6
# and earlier, OMITTING `thinking` meant no thinking; on claude-haiku-5-5,
# claude-sonnet-5-5, claude-opus-5 and claude-opus-5-5 it means adaptive
# thinking is ON. That is not just a quality change — thinking tokens are drawn
# from `max_tokens`, so a 128-token name-matching call can spend its whole
# budget reasoning and return empty text with stop_reason="max_tokens".
#
# Every call site in this repo was written against the old default, so to
# migrate models without silently changing behaviour we disable thinking
# explicitly. How you disable it differs by family:
#   - claude-sonnet-5-5 rejects {"type": "disabled"} with a 400; the off-switch
#     there is {"type": "between_tools"}, which takes no other field.
#   - claude-opus-5-5 cannot disable thinking at any effort. Nothing is sent,
#     so those calls must keep enough max_tokens headroom for reasoning (the
#     two Opus call sites here use 16384 and 64000, so they do).
_THINKING_BETWEEN_TOOLS_PREFIXES: tuple[str, ...] = ("claude-sonnet-5-5",)
_THINKING_CANNOT_DISABLE_PREFIXES: tuple[str, ...] = (
    "claude-opus-5-5", "claude-fable", "claude-mythos",
)
# Families where omitting `thinking` already means off — send nothing.
_THINKING_OFF_BY_DEFAULT_PREFIXES: tuple[str, ...] = _TEMPERATURE_MODEL_PREFIXES + (
    "claude-opus-4-7", "claude-opus-4-8",
)


def thinking_kwargs(model: str) -> dict:
    """Return the kwargs that keep thinking OFF for ``model``.

    Spread alongside ``temperature_kwargs`` at any call site whose
    ``max_tokens`` budget assumes the response is answer-only::

        client.messages.create(model=m, max_tokens=256,
                               **temperature_kwargs(m), **thinking_kwargs(m), ...)

    Returns ``{}`` both for models where thinking is already off by default and
    for models where it cannot be turned off — in the latter case the call site
    is responsible for a ``max_tokens`` large enough to absorb reasoning.
    """
    m = (model or "").lower()
    if m.startswith(_THINKING_OFF_BY_DEFAULT_PREFIXES):
        return {}
    if m.startswith(_THINKING_CANNOT_DISABLE_PREFIXES):
        return {}
    if m.startswith(_THINKING_BETWEEN_TOOLS_PREFIXES):
        return {"thinking": {"type": "between_tools"}}
    # claude-haiku-5-5, claude-sonnet-5, claude-opus-5 and anything unrecognised
    # but newer: "disabled" is accepted at effort high or below, which is the
    # default everywhere we call.
    return {"thinking": {"type": "disabled"}}


def temperature_kwargs(model: str, temperature: float = 0.0) -> dict:
    """Return ``{"temperature": temperature}`` only for models that accept it.

    Spread the result into a ``messages.create`` call or a batch request's
    ``params`` dict::

        client.messages.create(model=model, **temperature_kwargs(model), ...)

    - Accepting families (claude-haiku-4-5, claude-sonnet-4-6, and older) get
      ``{"temperature": temperature}`` (default 0.0 for determinism).
    - claude-sonnet-5 / Opus 4.7+ / fable / mythos / any unrecognized (assumed
      newer) model get ``{}`` — sending ``temperature`` there is a 400.

    Pass the model string ACTUALLY used for the call (the per-run override when
    one is set, else the configured default), not a hardcoded constant.
    """
    m = (model or "").lower()
    if m.startswith(_TEMPERATURE_MODEL_PREFIXES):
        return {"temperature": temperature}
    return {}


def cached_content_blocks(static_text: str, varying_text: str) -> list[dict]:
    """Split a rendered prompt into cacheable + per-request content blocks.

    Batch call sites repeat a large identical prefix (static prompt + manager
    context + report-date context + known-holdings list) across every request;
    only the document chunk varies. Rendering the STATIC and VARYING halves
    separately and passing them here yields two Anthropic content blocks whose
    concatenation is byte-identical to the old single prompt string:

      1. `static_text` with a 1-hour `cache_control` breakpoint — billed at
         cache-write rates once, then cache-read rates for the rest of the batch.
      2. `varying_text` (the chunk) with no breakpoint.

    When `static_text` is empty (no cacheable prefix), returns a single block so
    the model sees exactly `varying_text`.
    """
    if not static_text:
        return [{"type": "text", "text": varying_text}]
    return [
        {"type": "text", "text": static_text,
         "cache_control": {"type": "ephemeral", "ttl": "1h"}},
        {"type": "text", "text": varying_text},
    ]


def prewarm_prompt_cache(client, model: str, static_text: str) -> None:
    """Write the shared cache prefix before a batch is submitted.

    Fires ONE synchronous ``max_tokens=0`` request whose only cacheable block is
    ``static_text`` with a 1-hour breakpoint. The API runs prefill (writing the
    cache) and returns immediately, so the first real request in the batch reads
    the prefix instead of re-writing it.

    A pre-warm is best-effort and must NEVER break the pipeline: the whole body
    is guarded, and if the SDK rejects ``max_tokens=0`` client-side
    (ValueError/TypeError) we retry once with ``max_tokens=1``. On any failure we
    log a warning (this codebase logs via ``print``) and return.
    """
    if not static_text:
        return

    def _fire(max_tokens: int) -> None:
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": [
                {"type": "text", "text": static_text,
                 "cache_control": {"type": "ephemeral", "ttl": "1h"}},
                {"type": "text", "text": "warmup"},
            ]}],
        )
        usage = getattr(resp, "usage", None)
        created = getattr(usage, "cache_creation_input_tokens", None) if usage else None
        print(f"  Cache pre-warm ok: {created or 0} cache-write tokens")

    try:
        _fire(0)
    except (ValueError, TypeError):
        # SDK refused max_tokens=0 client-side — try once with max_tokens=1.
        try:
            _fire(1)
        except Exception as e:  # noqa: BLE001 — pre-warm must never propagate
            print(f"  Cache pre-warm skipped (max_tokens fallback failed): {e}")
    except Exception as e:  # noqa: BLE001 — pre-warm must never propagate
        print(f"  Cache pre-warm skipped: {e}")


def response_text(message) -> str:
    """Concatenate the text of every TextBlock in a Messages response.

    Works for both a synchronous ``messages.create`` response and a batch
    ``result.result.message`` (identical content-block shape). Newer models
    (claude-sonnet-5, Opus 4.7/4.8, fable/mythos) can emit a ``ThinkingBlock``
    before the answer, so ``message.content[0]`` is not reliably the text —
    select blocks by ``type == "text"`` instead. Returns ``""`` if there is no
    text block (e.g. a pre-output refusal with empty content).
    """
    parts: list[str] = []
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) == "text":
            parts.append(getattr(block, "text", "") or "")
    if parts:
        return "".join(parts)
    # Fallback: first block that exposes a string `.text` (defensive — covers
    # shapes that don't set a `.type` attribute).
    for block in getattr(message, "content", None) or []:
        t = getattr(block, "text", None)
        if isinstance(t, str):
            return t
    return ""
