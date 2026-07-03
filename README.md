# UpTime — a minimal uptime monitor

Register a URL and UpTime pings it on a schedule, records every check (HTTP status, response time, errors) in PostgreSQL, and shows live up/down state on a dashboard. A background scheduler in the FastAPI backend does the pinging; the Vue 3 SPA gets updates pushed over SSE (with polling as fallback) and renders status badges, 24h-uptime chips, and per-monitor check-history tick-bars. Optional webhook alerts fire whenever a monitor flips up ↔ down. Everything runs with one Docker Compose command.

**Stack:** FastAPI · Vue 3 · PostgreSQL · Docker Compose

## Quick start

```bash
docker compose up --build
```

Then open:

- http://localhost:3000 — dashboard
- http://localhost:8000/docs — API docs (Swagger UI)

The first build takes a few minutes (Python deps + Vite build).

## Verifying up/down detection

1. In the UI, add `https://example.com`. Within a few seconds the badge goes **UP** with a real response time — every monitor gets an immediate first check on registration.
2. Add `https://this-domain-does-not-exist-abc123.tld`. The badge goes **DOWN**; hover the badge to see the error (a DNS resolution failure).
3. Same thing via curl:

```bash
curl -s -X POST http://localhost:8000/api/monitors \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://example.com", "name": "Example"}'
```

```json
{"id": 1, "url": "https://example.com", "name": "Example", "interval_seconds": 60,
 "created_at": "2026-07-03T12:00:00Z", "status": "pending", "last_status_code": null,
 "last_response_time_ms": null, "last_checked_at": null, "last_error": null}
```

A second later, `curl -s http://localhost:8000/api/monitors` shows the result of the first check:

```json
[{"id": 1, "url": "https://example.com", "name": "Example", "interval_seconds": 60,
  "created_at": "2026-07-03T12:00:00Z", "status": "up", "last_status_code": 200,
  "last_response_time_ms": 132.5, "last_checked_at": "2026-07-03T12:00:01Z", "last_error": null}]
```

For the broken domain, `status` is `"down"`, `last_status_code` is `null`, and `last_error` holds a short message.

4. After the immediate first check, each URL is re-checked every `interval_seconds` (default 60, settable per monitor in the add form). State changes appear without a manual reload: check results are pushed to the dashboard over SSE (the header shows a green "live" dot), with 5 s polling as automatic fallback.
5. Optional — webhook alerts: start with `WEBHOOK_URL=https://webhook.site/<your-id> docker compose up -d`, then stop/start something a monitor watches. Every up ↔ down flip POSTs a `monitor.state_changed` JSON payload there.
6. To watch a monitor flip state: registering a host server (e.g. `python3 -m http.server 8099` on your machine) won't work, because `localhost` inside the container is not your host. Instead, register `https://httpstat.us/503` to get a reliable DOWN (5xx), or simply delete and re-add a monitor to watch it go pending → up.

## Architecture

```mermaid
flowchart LR
  B[Browser] -->|:3000| N[nginx / Vue SPA]
  N -->|proxy /api| A[FastAPI backend :8000]
  A --> P[(PostgreSQL)]
  A -->|scheduler loop: HTTP GET| X[Monitored URLs]
```

- **Scheduler tick model:** a background asyncio task (started in FastAPI's lifespan) wakes every `CHECK_TICK_SECONDS` (default 10), finds monitors that are due — never checked, or `now − last_checked_at ≥ interval_seconds` — and checks them concurrently (`asyncio.gather` bounded by a `Semaphore(20)`).
- **Immediate first check:** registering a monitor fires one check right away via `asyncio.create_task`, so the UI shows a real status within about a second instead of waiting for the next tick.
- **Check semantics:** HTTP GET with redirects followed, 10 s timeout. `ok` is true iff the final status code is in `[200, 400)`. Any exception (DNS failure, refused connection, timeout) records `ok=false` with a short error message and no status code.
- **Status derivation:** a monitor is `up` if its latest check was ok, `down` if not, `pending` if it has no checks yet. No extra state column — status is always derived from the latest check row.
- **History:** one row per check in the `checks` table, indexed on `(monitor_id, checked_at)`; deleting a monitor cascades to its checks.
- **Fault tolerance:** the scheduler loop catches and logs all exceptions per iteration, so one bad URL or a transient DB error never kills monitoring.
- **Live updates over SSE, polling as fallback:** every completed check (and every monitor create/delete) publishes a `refresh` event on `GET /api/events`; the SPA holds one EventSource and re-fetches on each event (debounced 300 ms). While the stream is connected the safety poll relaxes to 30 s; if it drops, the SPA falls back to 5 s polling and the header indicator switches from "live" to "polling". nginx proxies the stream with buffering off.
- **Webhook alerts:** when a check flips a monitor's state (up ↔ down), the backend POSTs a `monitor.state_changed` JSON payload to `WEBHOOK_URL` (fire-and-forget, 5 s timeout, failures only logged — a dead webhook can never affect checking). Empty `WEBHOOK_URL` disables the feature.
- **Same-origin API:** the SPA calls relative `/api` URLs; nginx (in the container) and Vite (in dev) proxy them to the backend, so there's no CORS configuration at all.

## API reference

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Liveness probe → `{"status": "ok"}` |
| GET | `/api/monitors` | All monitors with derived status, trailing-24h uptime % and the last 20 checks (`recent_checks`, oldest → newest), ordered by creation time — 3 queries total regardless of monitor count |
| POST | `/api/monitors` | Register a URL (optional `name`, `interval_seconds` 10–3600) → 201; 409 on duplicate URL; 422 on invalid URL |
| GET | `/api/monitors/{id}/checks?limit=N` | Check history, newest first (default 50, max 500); 404 if unknown |
| DELETE | `/api/monitors/{id}` | Delete monitor + its checks → 204; 404 if unknown |
| GET | `/api/events` | Server-Sent Events stream: a `refresh` event (`{"reason": "check"\|"created"\|"deleted", "monitor_id": N}`) after every check and monitor change; 15 s keep-alive heartbeats |

Errors use FastAPI's standard `{"detail": "..."}` shape.

Webhook payload (POSTed to `WEBHOOK_URL` on every up ↔ down transition):

```json
{"event": "monitor.state_changed", "monitor_id": 1, "url": "https://example.com",
 "name": "Example", "previous": "up", "current": "down", "status_code": null,
 "response_time_ms": null, "error": "ConnectError: ...", "checked_at": "2026-07-03T12:00:00Z"}
```

Example — recent checks for monitor 1:

```bash
curl -s 'http://localhost:8000/api/monitors/1/checks?limit=2'
```

```json
[{"id": 42, "monitor_id": 1, "status_code": 200, "response_time_ms": 132.5,
  "ok": true, "error": null, "checked_at": "2026-07-03T12:01:01Z"},
 {"id": 41, "monitor_id": 1, "status_code": 200, "response_time_ms": 140.2,
  "ok": true, "error": null, "checked_at": "2026-07-03T12:00:01Z"}]
```

## Configuration

All backend settings have working defaults, so compose needs no `.env` file.

| Env var | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://uptime:uptime@db:5432/uptime` | Async SQLAlchemy DSN |
| `CHECK_TICK_SECONDS` | `10` | How often the scheduler looks for due monitors |
| `DEFAULT_CHECK_INTERVAL_SECONDS` | `60` | Interval for monitors created without one |
| `HTTP_TIMEOUT_SECONDS` | `10` | Per-request timeout for checks |
| `WEBHOOK_URL` | *(empty = off)* | POST target for `monitor.state_changed` alerts on up ↔ down flips |

Ports: frontend `3000 → 80` (nginx), backend `8000 → 8000` (uvicorn). Postgres is not exposed to the host.

## Tests & quality checks

Every layer has its own check, runnable independently:

| Layer | Command | What it covers |
|---|---|---|
| Backend tests (pytest) | `docker compose exec backend pytest` | 57 tests: pure-logic (classification boundaries, URL validation, webhook transitions/payload, SSE broadcaster, scheduler failure paths, init_db retry) + DB-backed API integration tests (CRUD, 409/422/404, uptime aggregation, tick-bar ordering, cascade delete) — 95% coverage |
| Backend lint (Ruff) | `cd backend && ruff check .` | E/F/W/I/UP/B/SIM/C4 rule set, `ruff format --check .` clean |
| Frontend unit tests (Vitest) | `cd frontend && npm run test` | relative-time helper, API error handling (incl. FastAPI 422 array shape), StatusBadge states, AddMonitorForm auto-prefix/interval/error/emit, uptime chips + tick-bars, full App.vue incl. SSE wiring via a fake EventSource (debounce, live/polling fallback, cleanup) — 43 tests, 97% line coverage |
| Frontend lint (ESLint) | `cd frontend && npm run lint` | `eslint:recommended` + `vue/vue3-recommended` |
| Browser E2E (Selenium) | see [`e2e/README.md`](e2e/README.md) | 8 real-browser flows: add URL → badge flips PENDING→UP live, broken URL → DOWN + error tooltip, duplicate error, delete, SSE "live" indicator, uptime chips + tick-bars |
| Load test (k6) | see [`loadtest/README.md`](loadtest/README.md) | 50 concurrent dashboard pollers + history reads + registration churn through the nginx proxy |
| Static analysis (SonarQube) | [`sonar-project.properties`](sonar-project.properties) | both codebases with test coverage wired in — quality gate green: 0 bugs, 0 vulnerabilities, 0 code smells, 0 duplication, 95.8% coverage |

## Deployment sketch

For a real deployment I'd keep the same three-piece shape and let AWS run it: both images pushed to ECR, run as two ECS Fargate services behind one ALB (`/api/*` routed to the backend target group, everything else to the frontend's nginx), with RDS Postgres (`db.t4g.micro`) in private subnets. `DATABASE_URL` comes from an SSM SecureString injected at task start, and container logs land in CloudWatch. Single region, one public/private AZ pair — roughly the cheapest sane setup for an MVP; see [`deploy/main.tf`](deploy/main.tf) for the illustrative (not apply-ready) Terraform sketch.

```
            ┌─────────────── ALB ────────────────┐
  default → │ frontend (nginx)  /api/* → backend │  ← ECS Fargate, images from ECR
            └───────────────────┬────────────────┘
                                │ DATABASE_URL from SSM
                          RDS Postgres (private subnet)
                                │
                       logs → CloudWatch
```

## Scalability & trade-offs

Every choice below was made deliberately for the brief's scale (a few dozen URLs, checked
every minute or so ≈ 0.5 checks/sec) — with a concrete upgrade path for when it's outgrown:

- **In-process scheduler** (an asyncio task inside the API process): zero extra moving
  parts, but one process must own it — run two backend replicas and every URL gets
  checked twice. The upgrade path keeps Postgres as the coordinator: turn the due-monitor
  query into a work queue (`SELECT … FOR UPDATE SKIP LOCKED`) so N replicas can share
  checks safely, or split the checker into its own worker service. Both are schema-compatible
  with what's here today.
- **Polling first, SSE second**: v1 shipped with 5 s polling (stateless, proxy-friendly,
  and checks land at ≥10 s granularity anyway); SSE was documented here as the upgrade
  path and then implemented exactly that way — a `refresh` event stream the SPA reacts
  to, with polling retained as automatic fallback. WebSockets remain unjustified:
  nothing flows client → server in real time. The SSE broadcaster is in-process, so
  multiple backend replicas would each hold their own subscriber set — fan-out via
  Postgres LISTEN/NOTIFY or Redis pub/sub is the scale-out path.
- **One row per check, kept forever**: complete history with trivially simple writes.
  At MVP scale that's ~43k rows/monitor/month — fine for Postgres with the
  `(monitor_id, checked_at)` index. Past that: a nightly retention delete, then roll-up
  aggregates (or partitioning/TimescaleDB) before the table becomes the biggest thing you own.
- **Status derived from the latest check row** (`DISTINCT ON`) rather than a denormalized
  `current_status` column: nothing to keep in sync, no update contention. If reads ever
  dominate, maintain a `last_check_id` pointer on `monitors` — a one-migration change.
- **Single uvicorn worker**: asyncio covers the I/O-bound workload (the load test below
  holds 50 concurrent dashboard pollers with p95 well under the threshold on a laptop VM).
  CPU saturation is solved horizontally (ECS `desired_count`) or with `--workers N` — but
  note the scheduler point above before scaling out.
- **`create_all` instead of Alembic**: right up until the first schema change after real
  data exists — that's the day migrations get introduced, not before.
- **No auth**: this is an internal status tool by assumption. Before any public exposure:
  API keys at minimum, or park it behind an SSO proxy / ALB auth action.

## Project structure

```
UpTime/
├── backend/                  # FastAPI app: API, models, scheduler, SSE, webhooks + 57 tests
├── frontend/                 # Vue 3 + Vite SPA (43 tests), served by nginx in the container
├── e2e/                      # Selenium browser suite (8 tests, dockerized Chromium)
├── loadtest/                 # k6 scenarios + seed/cleanup scripts (internal target)
├── deploy/main.tf            # illustrative IaC sketch (see Deployment sketch)
├── docker-compose.yml        # db + backend + frontend, healthcheck-ordered startup
├── sonar-project.properties  # SonarQube config with coverage wiring
├── AI_LOG.md                 # the AI collaboration log (see below)
└── README.md
```

## AI collaboration

See [AI_LOG.md](AI_LOG.md) for the full log of the AI tools, prompts and course-corrections behind this build.
