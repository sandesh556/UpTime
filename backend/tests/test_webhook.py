"""Webhook alerting tests: pure transition/payload helpers plus delivery.

No database or network required; the HTTP client is replaced with fakes.
"""

import asyncio
from datetime import UTC, datetime

import pytest

from app import checker

# --- should_notify(): fire only on a state flip -------------------------------


@pytest.mark.parametrize(
    "previous_ok,new_ok,expected",
    [
        (True, False, "down"),  # flip up -> down: notify with the NEW state
        (False, True, "up"),  # flip down -> up
        (True, True, None),  # steady up: no alert
        (False, False, None),  # steady down: no alert (avoid repeat spam)
        (None, True, None),  # first-ever check: no previous state, no alert
        (None, False, None),  # first-ever check failing: still no alert
    ],
)
def test_should_notify(previous_ok, new_ok, expected):
    assert checker.should_notify(previous_ok, new_ok) == expected


# --- build_webhook_payload(): exact wire shape --------------------------------


def test_build_webhook_payload_down_transition():
    checked_at = datetime(2026, 7, 3, 12, 0, 30, tzinfo=UTC)
    payload = checker.build_webhook_payload(
        monitor_id=1,
        url="https://example.com",
        name="Example",
        previous_ok=True,
        new_ok=False,
        status_code=503,
        response_time_ms=87.2,
        error=None,
        checked_at=checked_at,
    )
    assert payload == {
        "event": "monitor.state_changed",
        "monitor_id": 1,
        "url": "https://example.com",
        "name": "Example",
        "previous": "up",
        "current": "down",
        "status_code": 503,
        "response_time_ms": 87.2,
        "error": None,
        "checked_at": "2026-07-03T12:00:30+00:00",
    }


def test_build_webhook_payload_up_transition_nameless_with_error_cleared():
    # Recovery after a connection error: name stays null, error/status of the
    # NEW (successful) check are carried, checked_at is ISO 8601.
    payload = checker.build_webhook_payload(
        monitor_id=42,
        url="http://internal.svc",
        name=None,
        previous_ok=False,
        new_ok=True,
        status_code=200,
        response_time_ms=12.5,
        error=None,
        checked_at=datetime(2026, 7, 3, 8, 15, tzinfo=UTC),
    )
    assert payload["previous"] == "down"
    assert payload["current"] == "up"
    assert payload["name"] is None
    assert payload["checked_at"] == "2026-07-03T08:15:00+00:00"


# --- send_webhook(): best-effort delivery -------------------------------------


class _FakePostClient:
    """Stands in for httpx.AsyncClient; records POSTs or raises on demand."""

    def __init__(self, exc=None):
        self.calls = []
        self._exc = exc

    async def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        if self._exc is not None:
            raise self._exc


def test_send_webhook_posts_payload_with_timeout_override(monkeypatch):
    client = _FakePostClient()
    monkeypatch.setattr(checker, "_client", client)
    monkeypatch.setattr(checker.settings, "webhook_url", "https://hooks.test/uptime")

    asyncio.run(checker.send_webhook({"event": "monitor.state_changed"}))

    assert client.calls == [
        {
            "url": "https://hooks.test/uptime",
            "json": {"event": "monitor.state_changed"},
            "timeout": checker.WEBHOOK_TIMEOUT_SECONDS,
        }
    ]


def test_send_webhook_swallows_delivery_errors(monkeypatch, caplog):
    # A dead webhook endpoint must NEVER break the checking pipeline: the
    # failure is downgraded to a warning and nothing propagates.
    client = _FakePostClient(exc=ConnectionError("connection refused"))
    monkeypatch.setattr(checker, "_client", client)
    monkeypatch.setattr(checker.settings, "webhook_url", "https://hooks.test/dead")

    with caplog.at_level("WARNING"):
        asyncio.run(checker.send_webhook({"event": "monitor.state_changed"}))

    assert len(client.calls) == 1
    assert any("Webhook POST" in message for message in caplog.messages)
