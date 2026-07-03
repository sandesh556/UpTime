"""In-process SSE broadcaster tests: fan-out, backpressure, stream framing.

No server required — publish()/subscribe() are plain asyncio primitives and
event_stream() is driven directly as an async generator.
"""

import asyncio
import contextlib

import pytest

from app import events


@pytest.fixture(autouse=True)
def clean_subscribers():
    """Isolate every test from leftover subscriber queues."""
    events.subscribers.clear()
    yield
    events.subscribers.clear()


# --- publish(): non-blocking fan-out ------------------------------------------


def test_publish_without_subscribers_is_a_noop():
    events.publish("check", 1)  # must not raise, nothing to deliver to
    assert events.subscribers == set()


def test_publish_delivers_to_every_subscriber():
    first, second = events.subscribe(), events.subscribe()

    events.publish("created", 7)

    expected = {"reason": "created", "monitor_id": 7}
    assert first.get_nowait() == expected
    assert second.get_nowait() == expected


def test_publish_drops_oldest_when_queue_is_full():
    # A client that stopped reading loses its OLDEST event — publish() must
    # never block the checker, and the newest state matters most.
    queue = asyncio.Queue(maxsize=2)
    events.subscribers.add(queue)

    events.publish("check", 1)
    events.publish("check", 2)
    events.publish("check", 3)  # full: event 1 evicted

    assert queue.get_nowait() == {"reason": "check", "monitor_id": 2}
    assert queue.get_nowait() == {"reason": "check", "monitor_id": 3}
    assert queue.empty()


def test_unsubscribe_stops_delivery_and_is_idempotent():
    queue = events.subscribe()
    events.unsubscribe(queue)
    events.unsubscribe(queue)  # calling twice must be safe

    events.publish("deleted", 3)

    assert queue.empty()


# --- event_stream(): SSE framing, heartbeat, disconnect cleanup ---------------


def test_event_stream_yields_refresh_frame():
    async def scenario():
        stream = events.event_stream()
        pending = asyncio.ensure_future(anext(stream))
        await asyncio.sleep(0)  # let the generator subscribe and block
        events.publish("check", 7)
        frame = await pending
        await stream.aclose()
        return frame

    frame = asyncio.run(scenario())
    assert frame == 'event: refresh\ndata: {"reason": "check", "monitor_id": 7}\n\n'


def test_event_stream_sends_heartbeat_when_idle(monkeypatch):
    # Shrink the heartbeat so the test doesn't wait 15 real seconds.
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.01)

    async def scenario():
        stream = events.event_stream()
        try:
            return await anext(stream)
        finally:
            await stream.aclose()

    assert asyncio.run(scenario()) == ": keep-alive\n\n"


def test_event_stream_unsubscribes_on_disconnect():
    # uvicorn cancels the streaming task when the client goes away; the
    # generator's finally block must drop the queue so publish() stops
    # fanning out to a dead client.
    async def scenario():
        stream = events.event_stream()
        pending = asyncio.ensure_future(anext(stream))
        await asyncio.sleep(0)
        while_connected = len(events.subscribers)
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pending
        return while_connected, len(events.subscribers)

    while_connected, after_disconnect = asyncio.run(scenario())
    assert while_connected == 1
    assert after_disconnect == 0
