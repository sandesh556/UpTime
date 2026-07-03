"""HTTP checking and the background scheduler loop.

The shared httpx.AsyncClient is created lazily (first use inside the running
event loop) and reused for every check so we get connection pooling for free.
"""

import asyncio
import logging
import time
from datetime import UTC, datetime

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .config import settings
from .db import SessionLocal
from .events import publish
from .models import Check, Monitor

logger = logging.getLogger(__name__)

MAX_CONCURRENT_CHECKS = 20
_ERROR_MAX_LEN = 300

# Webhook POSTs get a tighter timeout than checks: alerting is best-effort
# and must never hold up the checking pipeline for long.
WEBHOOK_TIMEOUT_SECONDS = 5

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
        message = f"{type(exc).__name__}: {exc}"[:_ERROR_MAX_LEN]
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


# --- Webhook alerting (pure helpers first, so they're testable without a DB) --


def should_notify(previous_ok: bool | None, new_ok: bool) -> str | None:
    """Return the NEW state ("up"/"down") when a monitor flips, else None.

    The first-ever check has no previous state, so it never notifies.
    """
    if previous_ok is None or previous_ok == new_ok:
        return None
    return "up" if new_ok else "down"


def build_webhook_payload(
    monitor_id: int,
    url: str,
    name: str | None,
    previous_ok: bool,
    new_ok: bool,
    status_code: int | None,
    response_time_ms: float | None,
    error: str | None,
    checked_at: datetime,
) -> dict:
    """Assemble the monitor.state_changed webhook body (pure function)."""
    return {
        "event": "monitor.state_changed",
        "monitor_id": monitor_id,
        "url": url,
        "name": name,
        "previous": "up" if previous_ok else "down",
        "current": "up" if new_ok else "down",
        "status_code": status_code,
        "response_time_ms": response_time_ms,
        "error": error,
        "checked_at": checked_at.isoformat(),
    }


async def send_webhook(payload: dict) -> None:
    """POST an alert to the configured webhook. Never raises.

    A dead or slow webhook endpoint must never affect checking, so every
    failure is reduced to a warning log line.
    """
    try:
        await get_client().post(settings.webhook_url, json=payload, timeout=WEBHOOK_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.warning("Webhook POST to %s failed: %s", settings.webhook_url, exc)


async def check_monitor(monitor_id: int, url: str, name: str | None = None) -> None:
    """Run one check for a monitor, persist it, then notify listeners.

    Deliberately does NOT hold a DB session open across the HTTP request
    (which can take the full timeout): ping first, then open a short-lived
    session just to insert the row. Runs as an independent asyncio task
    (used both by the scheduler and the fire-right-after-POST check).

    After the insert commits: an SSE refresh event is published, and if the
    monitor flipped state (detected against the previous latest check's `ok`,
    read just before the insert) a webhook alert is POSTed.
    """
    result = await perform_check(url)
    try:
        async with SessionLocal() as session:
            # Previous latest check's ok — one indexed lookup, read BEFORE
            # the insert so the state transition can be detected afterwards.
            previous_ok = (
                await session.execute(
                    select(Check.ok)
                    .where(Check.monitor_id == monitor_id)
                    .order_by(Check.checked_at.desc(), Check.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            check = Check(monitor_id=monitor_id, **result)
            session.add(check)
            await session.commit()
            await session.refresh(check)  # pick up server-generated checked_at
    except IntegrityError:
        # Monitor was deleted while its check was in flight — nothing to record.
        logger.info("Monitor %d vanished mid-check; result discarded", monitor_id)
        return
    except Exception:
        logger.exception("check_monitor(%d) failed to persist", monitor_id)
        return

    publish("check", monitor_id)

    if settings.webhook_url and should_notify(previous_ok, result["ok"]) is not None:
        await send_webhook(
            build_webhook_payload(
                monitor_id=monitor_id,
                url=url,
                name=name,
                previous_ok=previous_ok,
                new_ok=result["ok"],
                status_code=result["status_code"],
                response_time_ms=result["response_time_ms"],
                error=result["error"],
                checked_at=check.checked_at,
            )
        )


async def _run_due_checks() -> None:
    """Find due monitors in one query and check them concurrently."""
    now = datetime.now(UTC)

    # One aggregate query: each monitor's id, url, name, interval, and latest
    # check time. The session is closed before any HTTP work starts so checks
    # never pin database connections while waiting on slow/unreachable URLs.
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                select(
                    Monitor.id,
                    Monitor.url,
                    Monitor.name,
                    Monitor.interval_seconds,
                    func.max(Check.checked_at),
                )
                .outerjoin(Check, Check.monitor_id == Monitor.id)
                .group_by(Monitor.id)
            )
        ).all()

    due = [
        (monitor_id, url, name)
        for monitor_id, url, name, interval_seconds, last_checked_at in rows
        if last_checked_at is None or (now - last_checked_at).total_seconds() >= interval_seconds
    ]
    if not due:
        return

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_CHECKS)

    async def bounded_check(monitor_id: int, url: str, name: str | None) -> None:
        async with semaphore:
            await check_monitor(monitor_id, url, name)

    await asyncio.gather(*(bounded_check(*monitor) for monitor in due))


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
