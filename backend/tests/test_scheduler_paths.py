"""Failure-path and lifecycle tests for the checker/scheduler internals.

No real database or network: sessions and HTTP clients are replaced with
fakes so the error-handling branches (persist failures, webhook dispatch,
scheduler crash-resilience, init_db retry exhaustion) run deterministically.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from app import checker, db


class _FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class _RecordingClient:
    """Fake httpx client: canned GETs, recorded POSTs (webhook deliveries)."""

    def __init__(self, status_code=200):
        self._status_code = status_code
        self.posts = []

    async def get(self, url):
        return _FakeResponse(self._status_code)

    async def post(self, url, json=None, timeout=None):
        self.posts.append({"url": url, "json": json, "timeout": timeout})


class _SessionCM:
    """Async context manager yielding a prepared fake session."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


class _ExplodingSession:
    """Raises on first DB touch — exercises check_monitor's except paths."""

    def __init__(self, exc):
        self._exc = exc

    async def execute(self, *args, **kwargs):
        raise self._exc


class _WebhookSession:
    """Working fake session: canned previous-ok, no-op persistence."""

    def __init__(self, previous_ok):
        self._previous_ok = previous_ok

    async def execute(self, *args, **kwargs):
        previous_ok = self._previous_ok

        class _Result:
            def scalar_one_or_none(self):
                return previous_ok

        return _Result()

    def add(self, obj):
        pass

    async def commit(self):
        pass

    async def refresh(self, obj):
        # Stands in for the server-generated timestamptz default.
        obj.checked_at = datetime.now(UTC)


# --- check_monitor(): persistence failure paths -------------------------------


def test_check_monitor_discards_result_when_monitor_vanished(monkeypatch):
    # IntegrityError on persist == monitor deleted mid-check; swallowed quietly.
    monkeypatch.setattr(checker, "_client", _RecordingClient(status_code=200))
    exc = IntegrityError("stmt", {}, Exception("fk violation"))
    monkeypatch.setattr(checker, "SessionLocal", lambda: _SessionCM(_ExplodingSession(exc)))

    asyncio.run(checker.check_monitor(1, "https://example.com"))  # must not raise


def test_check_monitor_logs_unexpected_persist_failures(monkeypatch):
    monkeypatch.setattr(checker, "_client", _RecordingClient(status_code=200))
    monkeypatch.setattr(
        checker, "SessionLocal", lambda: _SessionCM(_ExplodingSession(RuntimeError("db down")))
    )

    asyncio.run(checker.check_monitor(1, "https://example.com"))  # must not raise


# --- check_monitor(): webhook dispatch on a state flip -------------------------


def test_check_monitor_fires_webhook_on_flip(monkeypatch):
    client = _RecordingClient(status_code=200)  # new check is ok=True
    monkeypatch.setattr(checker, "_client", client)
    monkeypatch.setattr(checker, "SessionLocal", lambda: _SessionCM(_WebhookSession(False)))
    monkeypatch.setattr(checker.settings, "webhook_url", "http://hooks.test/alert")

    asyncio.run(checker.check_monitor(7, "https://example.com", "Example"))

    assert len(client.posts) == 1
    delivery = client.posts[0]
    assert delivery["url"] == "http://hooks.test/alert"
    assert delivery["timeout"] == checker.WEBHOOK_TIMEOUT_SECONDS
    payload = delivery["json"]
    assert payload["event"] == "monitor.state_changed"
    assert (payload["previous"], payload["current"]) == ("down", "up")
    assert payload["monitor_id"] == 7 and payload["name"] == "Example"


def test_check_monitor_skips_webhook_without_flip(monkeypatch):
    client = _RecordingClient(status_code=200)  # ok=True, previous also True
    monkeypatch.setattr(checker, "_client", client)
    monkeypatch.setattr(checker, "SessionLocal", lambda: _SessionCM(_WebhookSession(True)))
    monkeypatch.setattr(checker.settings, "webhook_url", "http://hooks.test/alert")

    asyncio.run(checker.check_monitor(7, "https://example.com"))

    assert client.posts == []


# --- _run_due_checks(): nothing due --------------------------------------------


def test_run_due_checks_returns_early_when_nothing_due(monkeypatch):
    class _EmptySession:
        async def execute(self, *args, **kwargs):
            class _Result:
                def all(self):
                    return []

            return _Result()

    monkeypatch.setattr(checker, "SessionLocal", lambda: _SessionCM(_EmptySession()))
    asyncio.run(checker._run_due_checks())  # empty due-list short-circuits


# --- scheduler_loop(): crash resilience and clean cancellation -----------------


def test_scheduler_loop_survives_errors_and_cancels_cleanly(monkeypatch):
    calls = []
    parked = asyncio.Event()

    async def fake_run_due_checks():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")  # first tick crashes; the loop must survive
        parked.set()
        await asyncio.sleep(3600)  # park inside the try so cancel lands here

    monkeypatch.setattr(checker, "_run_due_checks", fake_run_due_checks)
    monkeypatch.setattr(checker.settings, "check_tick_seconds", 0.001)

    async def run():
        task = asyncio.create_task(checker.scheduler_loop())
        await asyncio.wait_for(parked.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5)

    asyncio.run(run())
    assert len(calls) >= 2  # the RuntimeError tick did not kill the loop


# --- init_db(): retry exhaustion ------------------------------------------------


def test_init_db_retries_until_exhausted(monkeypatch):
    attempts = []

    class _FailingBegin:
        async def __aenter__(self):
            attempts.append(1)
            raise ConnectionError("database is down")

        async def __aexit__(self, *exc):
            return False

    class _FakeEngine:
        def begin(self):
            return _FailingBegin()

    async def instant_sleep(_seconds):
        return None

    monkeypatch.setattr(db, "engine", _FakeEngine())
    monkeypatch.setattr(db.asyncio, "sleep", instant_sleep)

    with pytest.raises(ConnectionError):
        asyncio.run(db.init_db())
    assert len(attempts) == 30  # every retry attempt was made before giving up
