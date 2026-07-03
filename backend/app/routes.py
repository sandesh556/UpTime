"""REST API routes (all mounted under /api)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from .checker import check_monitor
from .config import settings
from .db import SessionLocal
from .events import event_stream, publish
from .models import Check, Monitor
from .schemas import CheckBrief, CheckOut, MonitorCreate, MonitorStatus

router = APIRouter(prefix="/api")

# How much recent-check context the monitor list carries per monitor.
RECENT_CHECKS_LIMIT = 20
UPTIME_WINDOW_HOURS = 24

# asyncio only keeps weak references to tasks, so hold fire-and-forget tasks
# here until they finish to guarantee they aren't garbage-collected mid-run.
_background_tasks: set = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def wait_for_pending_checks() -> None:
    """Let in-flight fire-and-forget checks finish (called on app shutdown,
    before the shared HTTP client is closed underneath them)."""
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)


async def get_session():
    async with SessionLocal() as session:
        yield session


# FastAPI's Annotated dependency style: declared once, reused by every route.
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _to_status(
    monitor: Monitor,
    latest: "Check | None",
    uptime_24h: float | None = None,
    recent_checks: "list[Check] | None" = None,
) -> MonitorStatus:
    """Merge a monitor with its recent checks into the API response shape.

    `recent_checks` must already be ordered oldest -> newest; a fresh monitor
    passes None (serialized as [] with uptime_24h null).
    """
    if latest is None:
        derived = "pending"
    elif latest.ok:
        derived = "up"
    else:
        derived = "down"
    return MonitorStatus(
        id=monitor.id,
        url=monitor.url,
        name=monitor.name,
        interval_seconds=monitor.interval_seconds,
        created_at=monitor.created_at,
        status=derived,
        last_status_code=latest.status_code if latest else None,
        last_response_time_ms=latest.response_time_ms if latest else None,
        last_checked_at=latest.checked_at if latest else None,
        last_error=latest.error if latest else None,
        uptime_24h=uptime_24h,
        recent_checks=[CheckBrief.model_validate(check) for check in recent_checks or []],
    )


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/monitors", response_model=list[MonitorStatus])
async def list_monitors(session: SessionDep):
    monitors = (
        (await session.execute(select(Monitor).order_by(Monitor.created_at, Monitor.id)))
        .scalars()
        .all()
    )

    # Three queries total regardless of monitor count (no N+1, no lazy loads).

    # Query 2 — trailing-24h uptime for every monitor in ONE aggregate:
    # AVG over a CASE turns the boolean into an ok-ratio (percent / 100).
    window_start = datetime.now(UTC) - timedelta(hours=UPTIME_WINDOW_HOURS)
    uptime_rows = (
        await session.execute(
            select(Check.monitor_id, func.avg(case((Check.ok, 1.0), else_=0.0)))
            .where(Check.checked_at >= window_start)
            .group_by(Check.monitor_id)
        )
    ).all()
    uptime_by_monitor = {
        monitor_id: round(float(ratio) * 100, 1) for monitor_id, ratio in uptime_rows
    }

    # Query 3 — the last N checks of every monitor in ONE window-function
    # query: rank checks newest-first per monitor, keep rank <= N.
    ranked = select(
        Check,
        func.row_number()
        .over(
            partition_by=Check.monitor_id,
            order_by=(Check.checked_at.desc(), Check.id.desc()),
        )
        .label("recency_rank"),
    ).subquery()
    recent_check = aliased(Check, ranked)
    recent_rows = (
        (
            await session.execute(
                select(recent_check)
                .where(ranked.c.recency_rank <= RECENT_CHECKS_LIMIT)
                .order_by(recent_check.monitor_id, ranked.c.recency_rank)
            )
        )
        .scalars()
        .all()
    )
    # Rows arrive newest-first per monitor; the API contract wants oldest ->
    # newest, so group them and reverse each monitor's slice in Python.
    recent_by_monitor: dict[int, list[Check]] = {}
    for check in recent_rows:
        recent_by_monitor.setdefault(check.monitor_id, []).append(check)
    for checks in recent_by_monitor.values():
        checks.reverse()

    result = []
    for monitor in monitors:
        recent = recent_by_monitor.get(monitor.id, [])
        result.append(
            _to_status(
                monitor,
                recent[-1] if recent else None,  # newest check drives `status`
                uptime_24h=uptime_by_monitor.get(monitor.id),
                recent_checks=recent,
            )
        )
    return result


@router.post(
    "/monitors",
    response_model=MonitorStatus,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "This URL is already registered"}},
)
async def create_monitor(payload: MonitorCreate, session: SessionDep):
    duplicate = (
        await session.execute(select(Monitor.id).where(Monitor.url == payload.url))
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="This URL is already registered")

    monitor = Monitor(
        url=payload.url,
        name=payload.name,
        interval_seconds=payload.interval_seconds or settings.default_check_interval_seconds,
    )
    session.add(monitor)
    try:
        await session.commit()
    except IntegrityError as exc:
        # Two concurrent POSTs can both pass the pre-check; the unique
        # constraint is the real guarantee, so map its violation to 409 too.
        await session.rollback()
        raise HTTPException(status_code=409, detail="This URL is already registered") from exc
    await session.refresh(monitor)  # pick up server-generated created_at

    publish("created", monitor.id)

    # Fire the first check immediately (in the background) so the dashboard
    # shows a real up/down status within about a second of registering.
    _spawn(check_monitor(monitor.id, monitor.url, monitor.name))

    return _to_status(monitor, None)


@router.get(
    "/monitors/{monitor_id}/checks",
    response_model=list[CheckOut],
    responses={404: {"description": "Monitor not found"}},
)
async def list_checks(
    monitor_id: int,
    session: SessionDep,
    limit: Annotated[int, Query()] = 50,
):
    monitor = await session.get(Monitor, monitor_id)
    if monitor is None:
        raise HTTPException(status_code=404, detail="Monitor not found")

    limit = max(1, min(limit, 500))  # clamp rather than reject
    checks = (
        (
            await session.execute(
                select(Check)
                .where(Check.monitor_id == monitor_id)
                .order_by(Check.checked_at.desc(), Check.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return checks


@router.delete(
    "/monitors/{monitor_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Monitor not found"}},
)
async def delete_monitor(monitor_id: int, session: SessionDep):
    monitor = await session.get(Monitor, monitor_id)
    if monitor is None:
        raise HTTPException(status_code=404, detail="Monitor not found")
    # passive_deletes on the relationship means Postgres cascades the checks.
    await session.delete(monitor)
    await session.commit()
    publish("deleted", monitor_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/events")
async def events() -> StreamingResponse:
    """Server-Sent Events stream of refresh hints.

    Emits an `event: refresh` frame whenever a monitor is created/deleted or
    a check completes, so the SPA can refetch immediately instead of polling.
    X-Accel-Buffering / Cache-Control keep nginx and browsers from buffering.
    """
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
