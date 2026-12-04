"""Async tailers for a job's status.json and log.txt, merged into one SSE stream.

The status file is polled rather than watched: it is rewritten atomically via
os.replace, which doesn't reliably raise filesystem events on macOS. A ping
every 2s keeps proxies and EventSource reconnect logic happy.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import AsyncIterator

HEARTBEAT_SECONDS = 2.0


async def tail_status(path: Path, interval: float = 0.5) -> AsyncIterator[dict]:
    last_mtime, last_emit = -1.0, 0.0
    loop = asyncio.get_event_loop()
    while True:
        now = loop.time()
        try:
            if path.exists() and (m := path.stat().st_mtime) != last_mtime:
                last_mtime = m
                data = json.loads(path.read_text())
                yield {"event": "status", "data": json.dumps(data)}
                last_emit = now
        except (OSError, json.JSONDecodeError):
            pass
        if now - last_emit >= HEARTBEAT_SECONDS:
            yield {"event": "ping", "data": "{}"}
            last_emit = now
        await asyncio.sleep(interval)


async def tail_log(path: Path, interval: float = 0.5) -> AsyncIterator[dict]:
    offset = 0
    while True:
        try:
            if path.exists() and (size := path.stat().st_size) > offset:
                with path.open("rb") as f:
                    f.seek(offset)
                    chunk = f.read(size - offset).decode("utf-8", errors="replace")
                offset = size
                for line in chunk.splitlines():
                    if line.strip():
                        yield {"event": "log", "data": json.dumps({"line": line})}
        except OSError:
            pass
        await asyncio.sleep(interval)


async def merged_stream(status_file: Path, log_file: Path) -> AsyncIterator[dict]:
    queue: asyncio.Queue = asyncio.Queue()

    async def drain(gen: AsyncIterator[dict]) -> None:
        async for ev in gen:
            await queue.put(ev)

    tasks = [asyncio.create_task(drain(tail_status(status_file))),
             asyncio.create_task(drain(tail_log(log_file)))]
    try:
        while True:
            yield await queue.get()
    finally:
        for t in tasks:
            t.cancel()
