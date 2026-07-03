"""HTTP checking and the background scheduler loop.

The shared httpx.AsyncClient is created lazily (first use inside the running
event loop) and reused for every check so we get connection pooling for free.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .config import settings
from .db import SessionLocal
from .models import Check, Monitor

logger = logging.getLogger(__name__)

MAX_CONCURRENT_CHECKS = 20
_ERROR_MAX_LEN = 300

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """Return the shared HTTP client, creating it on first use."""
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=settings.http_timeout_seconds,
        )
    return _client


async def close_client() -> None:
    """Close the shared client (called on application shutdown)."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def classify(status_code: int) -> bool:
    """A check is OK when the final (post-redirect) status is 2xx or 3xx."""
    return 200 <= status_code < 400


async def perform_check(url: str) -> dict:
    """GET the URL and return check fields. Never raises.

    Returns a dict with keys: status_code, response_time_ms, ok, error —
    exactly the nullable columns of the Check model.
    """
    client = get_client()
    start = time.perf_counter()
    try:
        response = await client.get(url)
    except Exception as exc:
        # DNS failure, connection refused, timeout, TLS error, ...
        message = "{}: {}".format(type(exc).__name__, exc)[:_ERROR_MAX_LEN]
        return {
            "status_code": None,
            "response_time_ms": None,
            "ok": False,
            "error": message,
        }
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
    return {
        "status_code": response.status_code,
        "response_time_ms": elapsed_ms,
        "ok": classify(response.status_code),
        "error": None,
    }


async def check_monitor(monitor_id: int, url: str) -> None:
    """Run one check for a monitor and persist the result.

    Deliberately does NOT hold a DB session open across the HTTP request
    (which can take the full timeout): ping first, then open a short-lived
    session just to insert the row. Runs as an independent asyncio task
    (used both by the scheduler and the fire-right-after-POST check).
    """
    result = await perform_check(url)
    try:
        async with SessionLocal() as session:
            session.add(Check(monitor_id=monitor_id, **result))
            await session.commit()
    except IntegrityError:
        # Monitor was deleted while its check was in flight — nothing to record.
        logger.info("Monitor %d vanished mid-check; result discarded", monitor_id)
    except Exception:
        logger.exception("check_monitor(%d) failed to persist", monitor_id)


async def _run_due_checks() -> None:
    """Find due monitors in one query and check them concurrently."""
    now = datetime.now(timezone.utc)

    # One aggregate query: each monitor's id, url, interval, and latest check
    # time. The session is closed before any HTTP work starts so checks never
    # pin database connections while waiting on slow or unreachable URLs.
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                select(
                    Monitor.id,
                    Monitor.url,
                    Monitor.interval_seconds,
                    func.max(Check.checked_at),
                )
                .outerjoin(Check, Check.monitor_id == Monitor.id)
                .group_by(Monitor.id)
            )
        ).all()

    due = [
        (monitor_id, url)
        for monitor_id, url, interval_seconds, last_checked_at in rows
        if last_checked_at is None
        or (now - last_checked_at).total_seconds() >= interval_seconds
    ]
    if not due:
        return

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_CHECKS)

    async def bounded_check(monitor_id: int, url: str) -> None:
        async with semaphore:
            await check_monitor(monitor_id, url)

    await asyncio.gather(*(bounded_check(monitor_id, url) for monitor_id, url in due))


async def scheduler_loop() -> None:
    """Background task: every tick, run all due checks. Never dies."""
    logger.info("Scheduler started (tick every %ss)", settings.check_tick_seconds)
    while True:
        await asyncio.sleep(settings.check_tick_seconds)
        try:
            await _run_due_checks()
        except asyncio.CancelledError:
            raise  # let application shutdown cancel us cleanly
        except Exception:
            logger.exception("Scheduler iteration failed; continuing")
