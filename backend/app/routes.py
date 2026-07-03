"""REST API routes (all mounted under /api)."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .checker import check_monitor
from .config import settings
from .db import SessionLocal
from .models import Check, Monitor
from .schemas import CheckOut, MonitorCreate, MonitorStatus

router = APIRouter(prefix="/api")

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


def _to_status(monitor: Monitor, latest: "Check | None") -> MonitorStatus:
    """Merge a monitor with its latest check into the API response shape."""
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

    # Two queries total (no N+1, no lazy loads): PostgreSQL's DISTINCT ON
    # picks each monitor's newest check in a single pass.
    latest_checks = (
        (
            await session.execute(
                select(Check)
                .distinct(Check.monitor_id)
                .order_by(Check.monitor_id, Check.checked_at.desc(), Check.id.desc())
            )
        )
        .scalars()
        .all()
    )
    latest_by_monitor = {check.monitor_id: check for check in latest_checks}

    return [_to_status(m, latest_by_monitor.get(m.id)) for m in monitors]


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

    # Fire the first check immediately (in the background) so the dashboard
    # shows a real up/down status within about a second of registering.
    _spawn(check_monitor(monitor.id, monitor.url))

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
    return Response(status_code=status.HTTP_204_NO_CONTENT)
