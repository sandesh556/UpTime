"""FastAPI application entry point."""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .checker import close_client, scheduler_loop
from .db import init_db
from .routes import router, wait_for_pending_checks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    scheduler_task = asyncio.create_task(scheduler_loop())
    yield
    scheduler_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await scheduler_task
    # Drain POST-spawned first checks before closing the client they use,
    # so shutdown can't record a spurious "down" result.
    await wait_for_pending_checks()
    await close_client()


app = FastAPI(title="UpTime Monitor", version="1.0.0", lifespan=lifespan)

# MVP: wide-open CORS makes local development painless (e.g. Vite dev server
# hitting :8000 directly). In production the nginx container proxies /api to
# this service, so browser requests are same-origin and CORS never applies.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/")
async def root() -> dict:
    return {"service": "uptime-monitor-api", "docs": "/docs"}
