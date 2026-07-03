"""End-to-end API tests against the real compose Postgres.

These run inside the backend container (`docker compose exec backend pytest`),
where the compose database and the real uvicorn server on localhost:8000 are
both reachable. On a host without that database every test skips cleanly
(a 1-second TCP probe decides).

The FastAPI app is exercised in-process through httpx's ASGITransport — no
lifespan runs, which is fine: the tables already exist and events.publish is
safe with no subscribers. check_monitor calls make REAL HTTP requests to the
container's own /api/health (an always-up URL) and to a refused port
(always-down), so genuine check rows land in the real database.

Every monitor created here carries a unique run marker in its URL; teardown
deletes exactly those monitors (the DB cascade removes their checks) and
leaves pre-existing data — like the demo https://example.com monitor —
untouched.
"""

import asyncio
import socket
import uuid
from datetime import datetime
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy import select

from app.checker import _run_due_checks, check_monitor, close_client
from app.config import settings
from app.db import SessionLocal, engine, init_db
from app.main import app
from app.models import Monitor
from app.routes import wait_for_pending_checks


def _database_reachable() -> bool:
    """Probe the configured Postgres with a 1s TCP connect."""
    parts = urlsplit(settings.database_url)
    try:
        with socket.create_connection((parts.hostname or "localhost", parts.port or 5432), 1):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _database_reachable(),
    reason="compose Postgres unreachable; run via `docker compose exec backend pytest`",
)

RUN_MARKER = uuid.uuid4().hex[:8]

# Served by the real uvicorn process inside this container, so checks against
# it exercise the full HTTP path and record genuine "up" rows.
OK_URL = "http://localhost:8000/api/health"
# Nothing listens on port 1: connection refused -> a genuine "down" row.
REFUSED_URL = "http://localhost:1/"

UNKNOWN_ID = 2**31 - 1  # far beyond anything the id sequence will reach


def _marked_url(slug: str) -> str:
    # Unique per run AND per test (the health route ignores query params), so
    # the duplicate pre-check never trips by accident and teardown can find
    # everything this run created.
    return f"{OK_URL}?marker={RUN_MARKER}-{slug}"


def _api_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def run(coro):
    """asyncio.run a test scenario, then release loop-bound resources.

    Each test gets a fresh event loop, but the module-level engine pool and
    the shared checker httpx client would outlive it; draining and disposing
    them inside the dying loop keeps the next test's loop from inheriting
    connections bound to a closed loop.
    """

    async def _scenario_then_cleanup():
        try:
            return await coro
        finally:
            await wait_for_pending_checks()  # POST-spawned first checks
            await close_client()
            await engine.dispose()

    return asyncio.run(_scenario_then_cleanup())


@pytest.fixture(autouse=True, scope="module")
def _cleanup_created_monitors():
    """Delete every monitor whose URL carries this run's marker."""
    yield

    async def _purge():
        async with SessionLocal() as session:
            created = (
                (await session.execute(select(Monitor).where(Monitor.url.contains(RUN_MARKER))))
                .scalars()
                .all()
            )
            for monitor in created:
                await session.delete(monitor)  # checks go with it (cascade)
            await session.commit()

    run(_purge())


def _find(monitors: list, monitor_id: int) -> dict:
    matches = [monitor for monitor in monitors if monitor["id"] == monitor_id]
    assert len(matches) == 1
    return matches[0]


# --- GET /api/health ----------------------------------------------------------


def test_health_endpoint():
    async def scenario():
        async with _api_client() as client:
            response = await client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    run(scenario())


# --- POST /api/monitors -------------------------------------------------------


def test_create_monitor_returns_pending_shape():
    async def scenario():
        url = _marked_url("create")
        async with _api_client() as client:
            response = await client.post(
                "/api/monitors",
                json={"url": url, "name": "created by test", "interval_seconds": 3600},
            )
        assert response.status_code == 201
        body = response.json()
        assert body["url"] == url
        assert body["name"] == "created by test"
        assert body["interval_seconds"] == 3600
        assert isinstance(body["id"], int)
        assert body["created_at"] is not None
        # No check has run yet, so every derived field is empty/pending.
        assert body["status"] == "pending"
        assert body["last_status_code"] is None
        assert body["last_response_time_ms"] is None
        assert body["last_checked_at"] is None
        assert body["last_error"] is None
        assert body["uptime_24h"] is None
        assert body["recent_checks"] == []

    run(scenario())


def test_create_duplicate_url_conflicts():
    async def scenario():
        url = _marked_url("duplicate")
        async with _api_client() as client:
            first = await client.post("/api/monitors", json={"url": url})
            assert first.status_code == 201
            # An omitted interval falls back to the server-side default.
            assert first.json()["interval_seconds"] == settings.default_check_interval_seconds
            # The pre-check catches this sequential duplicate; the unique
            # constraint (IntegrityError -> 409) only backs up true races.
            second = await client.post("/api/monitors", json={"url": url})
        assert second.status_code == 409
        assert second.json()["detail"] == "This URL is already registered"

    run(scenario())


@pytest.mark.parametrize("bad_url", ["ftp://example.com", "example.com", "   "])
def test_create_rejects_invalid_url(bad_url):
    async def scenario():
        async with _api_client() as client:
            response = await client.post("/api/monitors", json={"url": bad_url})
        assert response.status_code == 422

    run(scenario())


# --- GET /api/monitors after real checks --------------------------------------


def test_monitor_goes_up_then_down_in_list():
    async def scenario():
        url = _marked_url("lifecycle")
        async with _api_client() as client:
            created = await client.post(
                "/api/monitors", json={"url": url, "interval_seconds": 3600}
            )
            assert created.status_code == 201
            monitor_id = created.json()["id"]

            # Drain the fire-and-forget first check the POST spawned (it hits
            # the marked OK url -> up) so the timeline below is deterministic,
            # then record a second genuine "up" check directly.
            await wait_for_pending_checks()
            await check_monitor(monitor_id, OK_URL)

            listed = await client.get("/api/monitors")
            assert listed.status_code == 200
            monitor = _find(listed.json(), monitor_id)
            assert monitor["status"] == "up"
            assert monitor["last_status_code"] == 200
            assert monitor["last_response_time_ms"] is not None
            assert monitor["last_error"] is None
            assert monitor["uptime_24h"] == 100.0
            checks = monitor["recent_checks"]
            assert len(checks) >= 2
            assert all(check["ok"] for check in checks)
            # API contract: recent_checks arrive oldest -> newest.
            stamps = [datetime.fromisoformat(check["checked_at"]) for check in checks]
            assert stamps == sorted(stamps)

            # A refused connection flips the derived status to "down" and
            # appends a failed (red) check to the tick-bar data.
            await check_monitor(monitor_id, REFUSED_URL)
            relisted = await client.get("/api/monitors")
            monitor = _find(relisted.json(), monitor_id)
            assert monitor["status"] == "down"
            assert monitor["last_status_code"] is None
            assert monitor["last_error"]  # e.g. "ConnectError: ..."
            assert monitor["recent_checks"][-1]["ok"] is False
            assert monitor["uptime_24h"] is not None
            assert monitor["uptime_24h"] < 100.0

    run(scenario())


# --- GET /api/monitors/{id}/checks --------------------------------------------


def test_checks_endpoint_orders_newest_first_and_clamps_limit():
    async def scenario():
        url = _marked_url("checks")
        async with _api_client() as client:
            created = await client.post(
                "/api/monitors", json={"url": url, "interval_seconds": 3600}
            )
            monitor_id = created.json()["id"]
            await wait_for_pending_checks()  # first check: marked OK url -> ok
            await check_monitor(monitor_id, REFUSED_URL)  # second: refused -> failed

            default = await client.get(f"/api/monitors/{monitor_id}/checks")
            assert default.status_code == 200
            checks = default.json()
            assert len(checks) >= 2
            assert all(check["monitor_id"] == monitor_id for check in checks)
            # Newest first: the refused check leads, the ok one follows.
            assert checks[0]["ok"] is False
            assert checks[0]["status_code"] is None
            assert checks[0]["error"]
            assert checks[-1]["ok"] is True
            stamps = [datetime.fromisoformat(check["checked_at"]) for check in checks]
            assert stamps == sorted(stamps, reverse=True)

            # An enormous limit is clamped to 500, not rejected.
            huge = await client.get(f"/api/monitors/{monitor_id}/checks", params={"limit": 9999})
            assert huge.status_code == 200
            assert len(huge.json()) <= 500

            # limit=0 clamps up to 1 — still a 200, never an error.
            floor = await client.get(f"/api/monitors/{monitor_id}/checks", params={"limit": 0})
            assert floor.status_code == 200
            assert len(floor.json()) == 1
            assert floor.json()[0]["ok"] is False  # and it is the newest check

    run(scenario())


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", f"/api/monitors/{UNKNOWN_ID}/checks"),
        ("DELETE", f"/api/monitors/{UNKNOWN_ID}"),
    ],
)
def test_unknown_monitor_returns_404(method, path):
    async def scenario():
        async with _api_client() as client:
            response = await client.request(method, path)
        assert response.status_code == 404
        assert response.json()["detail"] == "Monitor not found"

    run(scenario())


# --- DELETE /api/monitors/{id} ------------------------------------------------


def test_delete_monitor_removes_it_and_its_checks():
    async def scenario():
        url = _marked_url("delete")
        async with _api_client() as client:
            created = await client.post(
                "/api/monitors", json={"url": url, "interval_seconds": 3600}
            )
            monitor_id = created.json()["id"]
            await wait_for_pending_checks()  # ensure a child check row exists

            deleted = await client.delete(f"/api/monitors/{monitor_id}")
            assert deleted.status_code == 204
            assert deleted.content == b""

            listed = await client.get("/api/monitors")
            assert monitor_id not in [monitor["id"] for monitor in listed.json()]
            # The cascade removed its checks too, so history now 404s.
            history = await client.get(f"/api/monitors/{monitor_id}/checks")
            assert history.status_code == 404

    run(scenario())


# --- init_db() and the scheduler body ------------------------------------------


def test_init_db_is_idempotent():
    # Tables already exist; create_all must no-op cleanly on attempt 1.
    run(init_db())


def test_run_due_checks_checks_new_monitor():
    async def scenario():
        url = _marked_url("due")
        # Insert straight through the ORM (no POST) so no fire-and-forget
        # first check exists: a never-checked monitor is immediately due.
        async with SessionLocal() as session:
            monitor = Monitor(url=url, interval_seconds=3600)
            session.add(monitor)
            await session.commit()
            await session.refresh(monitor)

        await _run_due_checks()  # one scheduler tick's worth of work

        async with _api_client() as client:
            history = await client.get(f"/api/monitors/{monitor.id}/checks")
        assert history.status_code == 200
        checks = history.json()
        assert len(checks) >= 1
        assert checks[0]["ok"] is True  # the real server answered 200

    run(scenario())
