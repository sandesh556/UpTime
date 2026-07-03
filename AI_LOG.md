# AI Collaboration Log

A peek behind the curtain: how this repo was built in one evening — the system design
and every quality bar set by me, the typing and iteration done by an AI pair working
under those decisions.

**TL;DR** — I drove [Claude Code](https://claude.com/claude-code) in its multi-agent
mode through **two rounds**. Round 1: one orchestrator fanned out **3 parallel builder
agents** (backend / frontend / infra+docs) against a system contract derived from my
design decisions, then **4 parallel adversarial reviewer agents** produced 17 structured
findings — including a genuine "this documented command crashes" bug — all fixed before
`docker compose up` ever ran; the stack then passed end-to-end verification first try.
Round 2, after I reviewed the result and set a hardening bar: ESLint, Ruff, Vitest,
SonarQube (quality gate green, 0 bugs / 0 vulnerabilities / 0 smells), a Selenium
browser E2E suite (6/6), and a k6 load test (≈90 req/s sustained, 0 failures,
dashboard p95 111 ms).

---

## 1. The AI tech stack

| Layer | Tool |
|---|---|
| Assistant | **Claude Code** (Anthropic's CLI agent), one interactive session end-to-end |
| Models | Claude **Opus 4.8 (1M context)** / **Fable 5** as the orchestrator; all sub-agents inherited the same model |
| Modes used | *Plan mode* (read-only exploration before any code), *ultracode* effort (multi-agent workflow orchestration), background tasks (Docker installs, image builds, SonarQube boot and scans ran while agents wrote code) |
| Sub-agents | 11 total: 3 builders + 4 adversarial reviewers (round 1), 3 quality agents + 1 Selenium author (round 2), as scripted workflows with structured JSON outputs |

Build-workflow stats: round 1 — 7 agents, 173 tool calls, ~275k tokens, ~12 min wall
clock; round 2 — 4 agents, ~99 tool calls, ~141k tokens, ~5 min. Everything else
(fixes, verification, scans, load tests) ran in the orchestrator loop.

The environment had a wrinkle worth logging: **the machine had no Docker at all**.
Claude flagged it as a blocker against the "spins up out of the box" grading criterion
and proposed options; I picked **Colima** (headless, open-source) over Docker Desktop,
and it installed and started the runtime in the background while the builder agents
were still writing code.

## 2. System design — who decided what

The architecture was set in a design dialogue before any code: Claude explored the
brief in plan mode and brought me options with trade-offs; I made the calls. Two of
them went **against** its recommendation — the design is mine, not autocompleted:

| Decision | Options the AI presented (its pick first) | My call | Rationale |
|---|---|---|---|
| Backend | Go · Node · Python/FastAPI · PHP | **FastAPI** (overrode Go) | async-native fits an I/O-bound pinger; fastest to read and defend; auto-OpenAPI for free |
| Frontend | React · plain HTML · Vue 3 · Next.js | **Vue 3 + Vite** (overrode React) | simpler mental model, single-file components, same "stretch across the stack" signal |
| Database | PostgreSQL · SQLite | **PostgreSQL** | a third container showcases the compose-orchestration requirement and mirrors RDS in the deployment sketch |
| Real-time model | polling 5 s · SSE · WebSockets | **Polling** | stateless, proxy-friendly; checks land at ≥10 s granularity anyway — SSE is round-2 work, WebSockets is overkill for one-way data |
| Container runtime | Colima · Docker Desktop · OrbStack | **Colima** | headless, scriptable, no license/GUI friction on my machine |
| Quality bar (round 2) | — (my directive, see §4) | **ESLint + backend lint + SonarQube + unit tests both sides + independent E2E + load test** | an MVP you can't lint, gate, and load-test isn't done |
| Scope guards | — | **strict MVP**: no auth, no Alembic, no queue/Redis; scalability documented as trade-offs in the README instead of built | the brief explicitly grades pragmatism over architecture astronautics |

Downstream design followed from those calls: Postgres⇒`DISTINCT ON` latest-check
queries and the RDS box in `deploy/main.tf`; polling⇒no CORS (same-origin via nginx
proxy); FastAPI⇒lifespan-managed scheduler task.

## 3. How the build was orchestrated

```
me: assignment PDF + "enter ultra plan mode"
        │
        ▼
plan mode (read-only)  ──►  design decisions back to me (§2)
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
17 findings → deduped to 12 fixes → docker compose up --build → E2E passed first try
        │
        ▼  my review checkpoint: held the push, set the quality bar
        ├─► agent: frontend ESLint + Vitest suite                 [parallel]
        ├─► agent: backend Ruff + regression tests
        └─► agent: k6 load-test suite authoring
        │
        ▼
SonarQube boot+scan · Selenium suite (agent-written, orchestrator re-verified)
· k6 load test at the brief's scale · final rescan: gate green, 0 open issues
```

The single most useful trick: **writing the contract before spawning any agent.**
Three agents writing three directories in parallel only works if the API field names,
ports, error shapes and healthcheck commands are pinned down in one authoritative
document every prompt embeds. Reviewers then check implementations *against the
contract*, not against each other's opinions.

## 4. The prompts that shipped it

### The kickoff (raw, verbatim)

My entire first prompt was the recruiter email pasted as-is, plus:

> `/Users/sandeshmenath/Downloads/MTS Backend AIAssignment.pdf  enter ultra plan mode`

Claude read the PDF itself, entered plan mode, inspected the empty repo, and came back
with the §2 design questions instead of code — which is exactly what I wanted from it.

### The round-2 directives (raw, verbatim)

After reviewing the working MVP, I held the push and raised the bar — these are the
actual messages, typos and all:

> "Also few more things, Makes sure we do quality cehcks. Eslint, backend code check,
> sonarqube, unit tests and then a testing from your end. […] Also if we can do load
> testign even that."

> "Also mention scalability and trade offs if any"

> "You can run selenium tests to cap it off to see if it works as expected?"

> "Also carefull don't mess up my laptop keep the load in mind"

That last one shaped real engineering choices: the load test pings an **internal
nginx container** on the compose network instead of hammering external sites, and
SonarQube (2.1 GB) and the Selenium browser (0.5 GB) were stopped the moment their
results were recorded.

### The contract prompt (excerpt — the part that did the heavy lifting)

Every builder and reviewer prompt embedded this block (abridged; ~90 lines in full):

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

## 5. The course corrections

This is where the AI genuinely got things wrong — and where the review passes earned
their keep. These were caught by AI reviewing AI (plus one external tool), then fixed
and re-verified.

### ① The documented test command crashed (the best catch)

The builder wrote a perfectly reasonable-looking README line —
`docker compose exec backend pytest` — and tests that do `from app import checker`.
**Three of the four reviewers independently flagged that this exact command dies with
`ModuleNotFoundError: No module named 'app'`**: the bare `pytest` console script
(unlike `python -m pytest`) does not put the cwd on `sys.path`, there was no
`conftest.py`/`pytest.ini` anywhere, and the Dockerfile only copied `app/` and
`tests/`. One reviewer even reproduced it empirically with pytest 8 in an identical
layout before reporting. The app itself ran fine (uvicorn adds cwd), so this would
have survived every smoke test — and blown up only when *the evaluator* ran the
README's test command.

**Fix:** a root `backend/conftest.py` (with a comment explaining why it exists) +
`COPY conftest.py .` in the Dockerfile — keeping the nicer bare `pytest` command.
Verified in-container afterwards: all tests pass.

### ② Checks pinned DB connections while waiting on dead URLs

The generated `check_monitor()` opened a SQLAlchemy session, *then* did the HTTP
request while holding it. With a 10 s timeout, `Semaphore(20)` of concurrent checks,
and SQLAlchemy's default pool of 15, a batch of slow/unreachable monitors would pin
every connection for seconds per tick — starving the API the dashboard polls every
5 s. Classic plausible-looking async code with a resource-lifetime bug.

**Fix (refactor):** ping first with no session, then open a short-lived session only
to insert the result row (catching `IntegrityError` for monitors deleted mid-check).
The scheduler query now carries `url` so no per-check lookup is needed.

### ③ The two layers disagreed about `HTTP://EXAMPLE.COM`

Frontend scheme detection was case-insensitive (`/^https?:\/\//i`), the backend
validator was case-sensitive (`re.compile(r"^https?://")`) — so an uppercase-scheme
URL sailed past the form and bounced off the API with a 422. Uppercase schemes are
valid per RFC 3986; the backend regex got `re.IGNORECASE` — and round 2 added a
parametrized regression test locking it in.

### ④ Validation errors rendered as a useless generic message

`api.js` only handled `detail` as a string, but FastAPI returns 422 `detail` as an
*array* of error objects — so the helpful "url must start with http:// or https://"
message was silently dropped. Fixed by handling the array shape; round 2 added a
Vitest regression test for exactly this.

### ⑤ nginx froze the backend's IP at startup

`proxy_pass http://backend:8000;` makes nginx resolve the name once, at config load.
First boot is fine (compose health-ordering guarantees it), but a backend container
recreation would leave the frontend 502ing at a stale IP. Fixed with Docker's
embedded DNS (`resolver 127.0.0.11`) + a variable `proxy_pass` so nginx re-resolves
per request — then verified by restarting the backend container and hitting the API
through nginx again.

### ⑥ Round 2: what the external tools caught (and one judgment call)

- **Ruff (8 findings):** four `B008` function-calls-in-defaults (`Depends(...)`)
  modernized to the `Annotated` dependency pattern; `B904` exception chaining
  (`raise ... from exc`) on the 409 race handler; f-string and `datetime.UTC`
  upgrades; import-order fix.
- **ESLint (33 warnings):** triaged, not blindly silenced — 1 real markup
  inconsistency fixed; 2 purely-stylistic Vue formatting rules configured off with
  written reasons; void-element self-closing configured to the HTML5 norm.
- **SonarQube (7 issues):** 4 majors — the API's 409/404 error responses weren't
  documented in OpenAPI (`responses=` added, so `/docs` now tells the truth);
  1 `Annotated` query-param modernization; 1 `globalThis` preference. The 7th was a
  **BLOCKER** — hardcoded DB password in `config.py`. That one got a judgment call
  instead of a mechanical fix: it's a throwaway local-dev default for a database
  that isn't host-exposed, and the deploy sketch injects `DATABASE_URL` from an SSM
  SecureString. Marked **accepted** in SonarQube with that justification written on
  the issue, and a comment added in code. Final rescan: quality gate green,
  0 bugs / 0 vulnerabilities / 0 smells / 0 open issues.

No hallucinated libraries anywhere — the failure mode of current models is subtler:
code that *reads* correct and passes a smoke test, with bugs hiding in tool semantics
(`pytest` vs `python -m pytest`), resource lifetimes (a connection held across a slow
await), and infra behaviors (nginx DNS pinning). That's exactly why the review stages
were adversarial and multi-lens rather than "LGTM".

## 6. What was verified, not assumed

Round 1, on a clean `docker compose up --build` (fresh volume):

- health-ordered startup: `db → healthy → backend → healthy → frontend` ✔
- `https://example.com` registered → **UP**, HTTP 200, 158.3 ms, first check landed
  0.4 s after the POST ✔
- `https://this-domain-does-not-exist-abc123.tld` → **DOWN**,
  `ConnectError: Name or service not known`, visible on badge hover ✔
- scheduler re-check appeared at +62.9 s (60 s interval + 10 s tick granularity) ✔
- duplicate URL → 409; schemeless URL → 422 with the real message; history endpoint;
  DELETE → 204 then 404; cascade delete ✔
- `docker compose restart backend` → API still reachable through nginx ✔

Round 2 (every agent claim re-run independently by the orchestrator before commit):

| Check | Result |
|---|---|
| Backend unit tests (in-container) | **20/20** (`docker compose exec backend pytest`) |
| Frontend unit tests (Vitest) | **20/20** in 4 files, incl. both regression tests from §5 |
| ESLint / Ruff / ruff format | 0 problems / all checks passed / all formatted |
| SonarQube (final rescan) | **Quality gate PASSED** — 0 bugs, 0 vulnerabilities, 0 code smells, 0 duplication, 50.4% coverage on 853 NCLOC, coverage wired from pytest-cov + Vitest lcov |
| Selenium E2E (dockerized Chromium) | **6/6**: dashboard load, healthy URL PENDING→UP via live polling (no reload), broken URL → DOWN + error tooltip, duplicate → inline 409 error, schemeless auto-prefix, delete via confirm() dialog. Written by an agent, then re-run independently — 6/6 again |
| k6 load test (through the real nginx proxy) | **5,498 requests, ~90 req/s sustained, 0 failed**; dashboard p95 111 ms (threshold 200), history p95 225 ms, churn p95 232 ms (thresholds 400); 50 concurrent dashboard pollers + 10 history readers + POST/DELETE churn against 31 monitors; backend peaked at 48% CPU / 77 MB in a 4-CPU VM |

The load test models the brief's stated scale honestly: ~30 monitored URLs on 60 s
intervals (seeded against an internal nginx target so no external site gets hammered),
with the dashboard read path pushed well past realistic viewer counts.

## 7. Honest notes — division of labour

- **Mine:** the system design decisions and their rationale (§2 — including two
  overrides of the AI's recommendations), the infra runtime choice, the review
  checkpoint that held the push, the entire round-2 quality bar (lint, SonarQube,
  unit tests, independent E2E, load test — §4 directives), the scalability &
  trade-offs analysis now in the README, resource discipline on the host machine,
  and final sign-off on what ships.
- **The AI's:** ~100% of the typing — code, configs, tests, docs — plus the
  multi-agent review choreography and the first round of its own bug-hunting.
- For code I don't write daily (the Vue layer), the review-then-verify loop mattered
  more than the generation itself; for the parts I know well (backend, infra), the
  leverage was speed — the design conversation in §2 took minutes, and everything
  downstream inherited it.
- The parallel-agents setup isn't ceremony: builders are only as consistent as the
  contract they share, and reviewers with narrow adversarial lenses found real bugs
  a single "review this repo" pass plausibly wouldn't have (finding ① came with an
  empirical repro).
- With more time: SSE for push updates, retention policy for the checks table, and a
  seeded demo mode. All cut deliberately — the brief said strict MVP, and the README's
  trade-offs section documents the upgrade paths instead.
