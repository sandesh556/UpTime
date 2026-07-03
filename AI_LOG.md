# AI Collaboration Log

A peek behind the curtain: how this repo was built in one evening with an AI pair
that did most of the typing while I made the calls that mattered.

**TL;DR** — I drove [Claude Code](https://claude.com/claude-code) in its multi-agent
mode: one orchestrator session that fanned out **3 parallel builder agents**
(backend / frontend / infra+docs) against a single written system contract, then
**4 parallel adversarial reviewer agents** that produced 17 structured findings —
including one genuine "this documented command crashes" bug — all fixed before
`docker compose up` ever ran. The stack then came up and passed end-to-end
verification on the first try.

---

## 1. The AI tech stack

| Layer | Tool |
|---|---|
| Assistant | **Claude Code** (Anthropic's CLI agent), one interactive session end-to-end |
| Models | Claude **Opus 4.8 (1M context)** / **Fable 5** as the orchestrator; all sub-agents inherited the same model |
| Modes used | *Plan mode* (read-only exploration before any code), *ultracode* effort (multi-agent workflow orchestration), background tasks (Docker install & builds ran while agents wrote code) |
| Sub-agents | 7 total: 3 builders + 4 adversarial reviewers, run as a scripted workflow (deterministic fan-out/fan-in, structured JSON outputs) |

Session stats for the build workflow alone: 7 agents, 173 tool calls, ~275k tokens,
~12 minutes wall clock for all code + review.

The environment had a wrinkle worth logging: **the machine had no Docker at all**
(checked `/Applications`, brew, colima, podman — nothing). Claude flagged it as a
blocker against the "spins up out of the box" grading criterion, proposed options,
and — after I picked Colima — installed and started a headless runtime
(`brew install colima docker docker-compose`, compose CLI plugin config, `colima start`)
in the background while the builder agents were still writing code.

## 2. How the build was orchestrated

```
me: assignment PDF + "enter ultra plan mode"
        │
        ▼
plan mode (read-only)  ──►  4 questions back to me (stack decisions — see §3)
        │
        ▼
one authoritative SYSTEM CONTRACT written first
(API shapes, field names, ports, healthchecks, check semantics)
        │
        ├─► builder agent: /backend   (FastAPI + async SQLAlchemy + scheduler)
        ├─► builder agent: /frontend  (Vue 3 + Vite + nginx)      [parallel]
        └─► builder agent: compose + deploy/main.tf + README
        │
        ▼  barrier (reviewers need all files on disk)
        ├─► reviewer: cross-component contract consistency
        ├─► reviewer: backend runtime correctness (async traps)   [parallel]
        ├─► reviewer: "would docker compose up work first try?"
        └─► reviewer: README accuracy for an evaluator following it verbatim
        │
        ▼
17 findings → deduped to 12 fixes, applied by the orchestrator
        │
        ▼
docker compose up --build  →  full E2E verification (§5)  →  passed first try
```

The single most useful trick: **writing the contract before spawning any agent.**
Three agents writing three directories in parallel only works if the API field
names, ports, error shapes and healthcheck commands are pinned down in one
authoritative document that every prompt embeds. The reviewers then check the
*implementations against the contract* rather than against each other's opinions.

## 3. The prompts that shipped it

### The kickoff (raw, verbatim)

My entire first prompt was the recruiter email pasted as-is, plus:

> `/Users/sandeshmenath/Downloads/MTS Backend AIAssignment.pdf  enter ultra plan mode`

Claude read the PDF itself, entered plan mode, inspected the empty repo, and came
back with questions instead of code — which is exactly what I wanted from it.

### The decisions I kept for myself

Claude asked four questions before writing anything (its recommendation first,
my pick in bold):

1. Backend language — Go (its rec) / Node / **Python FastAPI** / PHP
2. Frontend — React (its rec) / plain HTML / **Vue 3 + Vite** / Next.js
3. Database — **PostgreSQL** (its rec: a third container showcases the compose orchestration and mirrors RDS in the deploy sketch) / SQLite
4. Real-time — **polling every 5 s** (its rec: "zero server state, matches the strict-MVP framing") / SSE / WebSockets

Also mine: the call to install Colima rather than Docker Desktop, and the call to
ship polling instead of the flashier SSE.

### The contract prompt (excerpt — the part that did the heavy lifting)

Every builder and reviewer prompt embedded this block (abridged here; ~90 lines in full):

```
# UpTime Monitor — Shared System Contract (authoritative; do not deviate)
## Ports
- frontend: host 3000 -> container 80 (nginx)
- backend:  host 8000 -> container 8000 (uvicorn)
- db: postgres, NOT exposed to host
## Check semantics
- HTTP GET with follow_redirects=True, timeout 10s
- ok := 200 <= final status_code < 400. Any exception (DNS failure, refused,
  timeout) => ok=false, status_code=null, error=short message
- Monitor status: "up" if latest check ok, "down" if not, "pending" if none yet
- Scheduler: background asyncio task; every CHECK_TICK_SECONDS (10) it finds
  due monitors (never checked, OR now - latest >= interval_seconds) and checks
  them concurrently (gather + Semaphore(20)). The loop must never die.
- Immediately after POST, fire one check via asyncio.create_task so the UI
  shows a real status within ~a second.
## REST API (all JSON; exact field names)
MonitorStatus: {"id":1,"url":"...","name":"...","interval_seconds":60,
 "created_at":"<ISO8601>","status":"up|down|pending","last_status_code":200|null,
 "last_response_time_ms":132.5|null,"last_checked_at":"<ISO8601>"|null,
 "last_error":null|"<msg>"}
## Hard rules for every agent
- Write files ONLY inside your assigned paths. NEVER run git. NEVER run docker.
- Keep it beautifully simple: MVP graded on clean, working end-to-end code.
  No auth, no alembic, no redis, no celery.
```

### The backend builder prompt (excerpt)

```
YOUR SCOPE: create backend/ with:
- app/checker.py — shared lazily-created httpx.AsyncClient; perform_check(url)
  -> dict(status_code, response_time_ms, ok, error) that never raises;
  scheduler_loop() — one LEFT JOIN + GROUP BY query for each monitor's
  MAX(checked_at), pick due ones, gather with Semaphore(20). Timezone-aware
  datetimes ONLY.
- app/routes.py — for GET /api/monitors avoid N+1 and NEVER lazy-load
  relationships (async MissingGreenlet hazard): one DISTINCT ON
  (checks.monitor_id) ... ORDER BY monitor_id, checked_at DESC query, merge
  in Python. POST: 409 on duplicate (also catch the IntegrityError race).
- tests/test_checker.py — pure-logic tests importable classification helper.
VERIFY before returning: python3 -m py_compile on every .py file.
```

The frontend and infra prompts were shaped the same way: exact file lists, exact
behaviors, and a self-verification step (the frontend agent had to run
`npm install && npm run build` and keep the lockfile; the infra agent had to
re-parse its own YAML).

### The adversarial reviewer prompts (the safety net)

```
You are an adversarial reviewer... READ the actual files (do not trust
summaries), hunt for real defects, report ONLY genuine, concrete findings
with exact file paths and a concrete fix each. An empty findings list is
acceptable ONLY after you have actually read the files.

LENS 3 — would 'docker compose up --build' actually work first try?
Statically trace both Dockerfiles step by step (COPY sources exist on disk
RIGHT NOW — check package-lock.json exists since npm ci requires it; ...
verify the exact quoting of the CMD-SHELL python -c healthcheck one-liner
survives YAML parsing; depends_on condition syntax; ...)
```

Each reviewer returned findings as schema-validated JSON
(`severity/file/title/detail/fix`), so triage was mechanical.

## 4. The course corrections

This is where the AI genuinely got things wrong — and where the review pass earned
its keep. Nothing here was caught by me eyeballing code; it was caught by AI
reviewing AI, then fixed and re-verified.

### ① The documented test command crashed (the best catch)

The builder wrote a perfectly reasonable-looking README line —
`docker compose exec backend pytest` — and tests that do `from app import checker`.
**Three of the four reviewers independently flagged that this exact command dies
with `ModuleNotFoundError: No module named 'app'`**: the bare `pytest` console
script (unlike `python -m pytest`) does not put the cwd on `sys.path`, there was no
`conftest.py`/`pytest.ini` anywhere, and the Dockerfile only copied `app/` and
`tests/`. One reviewer even reproduced it empirically with pytest 8 in an identical
layout before reporting. The app itself ran fine (uvicorn adds cwd), so this would
have survived every smoke test — and blown up only when *the evaluator* ran the
README's test command.

**Fix:** a root `backend/conftest.py` (with a comment explaining why it exists) +
`COPY conftest.py .` in the Dockerfile — keeping the nicer bare `pytest` command.
Verified in-container afterwards: `16 passed in 0.28s`.

### ② Checks pinned DB connections while waiting on dead URLs

The generated `check_monitor()` opened a SQLAlchemy session, *then* did the HTTP
request while holding it. With a 10 s timeout, `Semaphore(20)` of concurrent
checks, and SQLAlchemy's default pool of 15, a batch of slow/unreachable monitors
would pin every connection for seconds per tick — starving the API the dashboard
polls every 5 s. Classic plausible-looking async code with a resource-lifetime bug.

**Fix (refactor):** ping first with no session, then open a short-lived session
only to insert the result row (catching `IntegrityError` for monitors deleted
mid-check). The scheduler query now carries `url` so no per-check lookup is needed.

### ③ The two layers disagreed about `HTTP://EXAMPLE.COM`

Frontend scheme detection was case-insensitive (`/^https?:\/\//i`), the backend
validator was case-sensitive (`re.compile(r"^https?://")`) — so an uppercase-scheme
URL sailed past the form and bounced off the API with a 422. Uppercase schemes are
valid per RFC 3986; the backend regex got `re.IGNORECASE`.

### ④ Validation errors rendered as a useless generic message

`api.js` only handled `detail` as a string, but FastAPI returns 422 `detail` as an
*array* of error objects — so the helpful "url must start with http:// or https://"
message was silently dropped. Fixed by handling the array shape.

### ⑤ nginx froze the backend's IP at startup

`proxy_pass http://backend:8000;` makes nginx resolve the name once, at config
load. First boot is fine (compose health-ordering guarantees it), but a backend
container recreation would leave the frontend 502ing at a stale IP. Fixed with
Docker's embedded DNS (`resolver 127.0.0.11`) + a variable `proxy_pass` so nginx
re-resolves per request — then verified by restarting the backend container and
hitting the API through nginx again.

### The smaller ones (same review pass)

| Finding | Fix |
|---|---|
| `interval_seconds` had only an ORM-side default, not the DDL `DEFAULT 60` the schema doc claimed | `server_default=text("60")` |
| `greenlet` (needed by async SQLAlchemy) only arrived via a platform-conditional transitive dep | `SQLAlchemy[asyncio]` extra |
| Shutdown could close the shared httpx client under an in-flight first check, recording a spurious `down` | drain background checks before `close_client()` |
| `db` service had no `restart` policy while the other two did | `restart: unless-stopped` |
| Terraform comment said SSM "SecretString" (a Secrets Manager term) | "SecureString" |
| README claimed "two ECS Fargate services"; the sketch had zero `aws_ecs_service` | added a minimal service resource |
| README's ASCII deployment diagram borders were misaligned | re-padded |

No hallucinated libraries this time — the failure mode of current models is
subtler: code that *reads* correct and passes a smoke test, with the bugs hiding
in tool semantics (`pytest` vs `python -m pytest`), resource lifetimes (connection
held across a slow await), and infra behaviors (nginx DNS pinning). That's exactly
why the review stage was adversarial and multi-lens rather than "LGTM".

## 5. What was verified, not assumed

After the fixes, on a clean `docker compose up --build` (fresh volume):

- health-ordered startup: `db → healthy → backend → healthy → frontend` ✔
- `https://example.com` registered → **UP**, HTTP 200, 158.3 ms, first check landed
  0.4 s after the POST ✔
- `https://this-domain-does-not-exist-abc123.tld` → **DOWN**,
  `ConnectError: Name or service not known`, visible on badge hover ✔
- scheduler re-check appeared at +62.9 s (60 s interval + 10 s tick granularity) ✔
- duplicate URL → 409; schemeless URL → 422 with the real message; history
  endpoint; DELETE → 204 then 404; cascade delete ✔
- `docker compose exec backend pytest` → 16 passed ✔
- `docker compose restart backend` → API still reachable through nginx ✔

## 6. Honest notes

- The split of labor was: AI wrote ~100% of the code and docs; I made the stack
  and infra decisions, chose which review findings mattered, and owned
  verification. For code I don't write daily (the Vue layer), the review-then-verify
  loop mattered more than the generation itself.
- The parallel-agents setup isn't ceremony: builders are only as consistent as the
  contract they share, and reviewers with narrow adversarial lenses found real bugs
  that a single "review this repo" pass plausibly wouldn't have (finding ① was
  reported with an empirical repro).
- One thing I'd do with more time: a Playwright smoke test for the dashboard and a
  seeded demo mode. Both were cut deliberately — the brief said strict MVP.
