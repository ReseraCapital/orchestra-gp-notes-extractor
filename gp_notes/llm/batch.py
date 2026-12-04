"""Shared batch API utilities with retry logic for failed chunks.

Used by both commentary and table extractors.
"""

import time
from typing import Callable, Optional

import anthropic

from gp_notes.config import BATCH_POLL_INTERVAL
from gp_notes.llm.utils import response_text

MAX_RETRIES = 4
POLL_TIMEOUT = 1800  # 30 minutes max per batch poll


def resubmit_chunks(
    client: anthropic.Anthropic,
    requests: list[dict],
    parse_fn: Callable[[str], list[dict]],
    label: str = "Resubmit",
) -> dict[str, list[dict]]:
    """Re-run a set of batch `requests` once and return {custom_id -> parsed}.

    Thin wrapper over `submit_and_poll` used by the row-count guard to re-run a
    handful of chunks that succeeded at the API level but returned suspiciously
    few rows (a silent partial/empty result). Same prompt, same retry ladder as
    the initial submit. Returns {} on total failure so callers can keep the
    original result. Missing ids are simply absent from the returned dict.
    """
    if not requests:
        return {}
    results_by_id, _ = submit_and_poll(
        client=client,
        requests=requests,
        parse_fn=parse_fn,
        label=label,
    )
    return results_by_id or {}


def submit_and_poll(
    client: anthropic.Anthropic,
    requests: list[dict],
    parse_fn: Callable[[str], list[dict]],
    label: str = "Batch",
    progress_callback: Optional[Callable] = None,
) -> tuple[dict[str, list[dict]] | None, int]:
    """Submit a batch, poll for completion, retry failed chunks.

    Args:
        client: Anthropic client
        requests: List of batch request dicts with custom_id and params
        parse_fn: Function to parse response text into list[dict]
        label: Label for print statements
        progress_callback: Optional (current, total) callback

    Returns:
        Tuple of (results_dict, failed_chunk_count).
        results_dict maps custom_id -> parsed results, or None if total failure.
    """
    total = len(requests)
    results_by_id = {}
    api_failed_ids = set()  # chunks that failed at the API level (errored/timed-out)
    pending_requests = list(requests)

    # Prompt-cache accounting, aggregated across all attempts (initial + retries).
    cache_read_tokens = 0
    cache_write_tokens = 0
    uncached_input_tokens = 0
    last_batch_id = None

    for attempt in range(1, MAX_RETRIES + 2):  # initial + retries
        if not pending_requests:
            break

        attempt_label = f"{label}" if attempt == 1 else f"{label} retry {attempt - 1}/{MAX_RETRIES}"
        failed_ids = set()
        timed_out = False

        # Submit
        try:
            batch = client.messages.batches.create(requests=pending_requests)
        except Exception as e:
            print(f"  {attempt_label} submission failed: {e}")
            return None, len(requests)
        last_batch_id = batch.id
        print(f"  {attempt_label} submitted: {batch.id} ({len(pending_requests)} requests)")

        # Poll with timeout
        completed = 0
        poll_start = time.time()
        while True:
            if time.time() - poll_start > POLL_TIMEOUT:
                print(f"  {attempt_label} polling timed out after {POLL_TIMEOUT}s")
                timed_out = True
                for r in pending_requests:
                    if r["custom_id"] not in results_by_id:
                        failed_ids.add(r["custom_id"])
                        api_failed_ids.add(r["custom_id"])
                break

            try:
                batch = client.messages.batches.retrieve(batch.id)
            except Exception as e:
                print(f"  Poll error: {e} — retrying in {BATCH_POLL_INTERVAL}s")
                time.sleep(BATCH_POLL_INTERVAL)
                continue

            new_completed = (batch.request_counts.succeeded +
                             batch.request_counts.errored +
                             batch.request_counts.expired +
                             batch.request_counts.canceled)

            if new_completed != completed:
                completed = new_completed
                print(f"    Progress: {completed}/{len(pending_requests)} "
                      f"(succeeded: {batch.request_counts.succeeded}, "
                      f"errored: {batch.request_counts.errored})")
                if progress_callback:
                    already_done = len(results_by_id)
                    progress_callback(already_done + batch.request_counts.succeeded, total)

            if batch.processing_status == "ended":
                break

            time.sleep(BATCH_POLL_INTERVAL)

        # Collect results (skip if timed out — can't read results from incomplete batch)
        if not timed_out:
            for result in client.messages.batches.results(batch.id):
                if result.result.type == "succeeded":
                    msg = result.result.message
                    # A max_tokens stop means the model ran out of output budget
                    # mid-response. Downstream parse_fn salvages whatever complete
                    # JSON objects exist and silently drops the truncated tail —
                    # the leading cause of under-extraction on long schedules.
                    # Surface it loudly so it can't hide.
                    if getattr(msg, "stop_reason", None) == "max_tokens":
                        print(f"    ⚠ {result.custom_id} hit max_tokens cap — output "
                              f"TRUNCATED; trailing rows likely dropped. Shrink the "
                              f"chunk or raise max_tokens.")
                    # Aggregate prompt-cache usage (fields may be absent/None).
                    usage = getattr(msg, "usage", None)
                    if usage is not None:
                        cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
                        cache_write_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0
                        uncached_input_tokens += getattr(usage, "input_tokens", 0) or 0
                    text = response_text(msg)
                    results_by_id[result.custom_id] = parse_fn(text)
                else:
                    error_detail = getattr(result.result, 'error', None) or result.result
                    print(f"    {result.custom_id} failed: {result.result.type} — {error_detail}")
                    failed_ids.add(result.custom_id)
                    api_failed_ids.add(result.custom_id)

        # Check if we need to retry
        if not failed_ids:
            break

        if attempt > MAX_RETRIES:
            print(f"  {len(failed_ids)} chunks still failed after {MAX_RETRIES} retries — skipping")
            for fid in failed_ids:
                results_by_id.setdefault(fid, [])
                api_failed_ids.add(fid)
            break

        # Build retry requests for failed chunks
        pending_requests = [r for r in pending_requests if r["custom_id"] in failed_ids]
        print(f"  Retrying {len(pending_requests)} failed chunks...")

    # One-line prompt-cache summary for the whole batch (all attempts combined).
    print(f"  Batch {last_batch_id} cache stats: {cache_read_tokens} cache-read tokens, "
          f"{cache_write_tokens} cache-write tokens, {uncached_input_tokens} "
          f"uncached input tokens")

    # Only count chunks that failed at the API level (not legitimate empty results)
    final_failed = len(api_failed_ids)

    # Total failure check — all requests timed out or errored
    if not results_by_id or len(api_failed_ids) == total:
        print(f"  All chunks errored — {label} failed completely")
        return None, total

    return results_by_id, final_failed
