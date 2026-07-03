"""In-process pub/sub broadcaster backing the /api/events SSE stream.

Each connected SSE client owns one asyncio.Queue registered in `subscribers`;
publish() fans an event out to every queue without ever blocking (a client
that stops reading just loses its oldest events). This is deliberately
single-process — the MVP runs one backend container. Scaling to multiple
workers would swap this module for Redis pub/sub or Postgres LISTEN/NOTIFY
behind the same publish()/event_stream() interface.
"""

import asyncio
import json
from collections.abc import AsyncGenerator

# Bounded so a stalled client cannot grow memory without limit.
_QUEUE_MAXSIZE = 100

# Idle time before an SSE comment line is sent to keep proxies from timing
# out the connection (nginx proxy_read_timeout, load balancers, ...).
HEARTBEAT_SECONDS = 15

subscribers: set[asyncio.Queue] = set()


def subscribe() -> asyncio.Queue:
    """Register a new subscriber queue (one per connected SSE client)."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
    subscribers.add(queue)
    return queue


def unsubscribe(queue: asyncio.Queue) -> None:
    """Remove a subscriber queue; safe to call more than once."""
    subscribers.discard(queue)


def publish(reason: str, monitor_id: int | None = None) -> None:
    """Fan an event out to every subscriber without blocking the caller.

    If a queue is full (its client stopped reading), the oldest queued event
    is dropped to make room — the newest state is always the most useful.
    """
    event = {"reason": reason, "monitor_id": monitor_id}
    for queue in subscribers:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()  # drop the oldest event
                queue.put_nowait(event)
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass  # raced with the consumer; skipping one event is fine


async def event_stream() -> AsyncGenerator[str, None]:
    """Yield SSE frames for one client until it disconnects.

    Emits an `event: refresh` frame for every published event, and a
    `: keep-alive` comment whenever HEARTBEAT_SECONDS pass without one.
    The finally block guarantees the queue is unregistered on disconnect
    (uvicorn cancels this generator when the client goes away).
    """
    queue = subscribe()
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield f"event: refresh\ndata: {json.dumps(event)}\n\n"
    finally:
        unsubscribe(queue)
