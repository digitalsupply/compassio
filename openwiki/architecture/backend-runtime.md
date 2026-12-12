---
type: architecture
title: Backend Runtime and Request Lifecycle
description: How the FastAPI process boots, seeds data, applies schema fixes, serves routers, instruments every request and keeps dependency health in sync across multiple workers.
tags: [fastapi, runtime, lifespan, health, middleware, startup]
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-55002f5b1d39cf35fd6d60e2
    resource: repo://backend/app/main.py
  - id: openwiki-source-5a8d959e22896ee728279315
    resource: repo://backend/app/next_cache.py
  - id: openwiki-source-78c173bed6aa251b31b284f7
    resource: repo://backend/app/routers/scales.py
  - id: openwiki-source-f85e6b1c8e29db635ac10fa5
    resource: repo://backend/app/scales/__init__.py
  - id: openwiki-source-7727cd5d3980182d9c6883ff
    resource: repo://backend/app/scales/service.py
  - id: openwiki-source-600e7dce49b27b22f5486b40
    resource: repo://backend/Dockerfile
  - id: openwiki-source-3784485ddd3197ed5c72d49a
    resource: repo://backend/tests/test_llm_probe.py
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Backend Runtime and Request Lifecycle

The backend is a single FastAPI application (`app.main:app`) built around an async lifespan, a fixed router map, and an observability layer that must never become an availability dependency. Understanding the boot order matters because it determines when the database is ready, when scales exist, and when health probes can start answering truthfully.

## Boot sequence

`app` is created at import time with `lifespan=lifespan`, so importing the module is cheap and all side effects happen when the ASGI server starts the app. The lifespan then runs a strict order:

1. `setup_logging()` installs the JSON formatter on the root logger and re-routes uvicorn loggers through it.
2. `validate_settings()` enforces a strong `SECRET_KEY` outside tests; a weak key aborts startup.
3. `get_engine()` lazily builds the async SQLAlchemy engine.
4. `Base.metadata.create_all` creates any missing tables, followed by `_apply_light_migrations` for columns and indexes that `create_all` cannot add to existing tables.
5. `_seed_scales` loads **every** JSON file in `scales/data` (currently seven instruments) and inserts each one only when its `scale_id` is absent, so new files appear on restart while administrator-uploaded replacements survive.
6. `_refresh_user_metrics` fills the `compassio_users_total{role}` gauge.
7. `setup_tracing(app)` runs best-effort; failures only log.
8. `refresh_dependencies()` performs the first db/redis/llm probe, wrapped so that a failure cannot prevent startup.
9. A background task `_dependency_refresh_loop` starts and repeats the probe every `DEPENDENCY_REFRESH_SECONDS` (30s).

Shutdown sets the stop event, cancels the refresh task, awaits it while swallowing cancellation, and disposes the engine.

Scale seeding is additive by design: editing a JSON file in the repository does not update an already-seeded scale. Replacing content is an explicit administrator action through the scale reload endpoint. Dropping a new file into `scales/data` and restarting is enough to register an instrument; the file ships inside the backend image, so no migration or manual insert is involved.

Loading and inserting live in `app/scales/service.py`, which both the startup hook and `POST /api/admin/scales/sync` call. The endpoint is idempotent and reports which ids it added; the administrator 题目库 page exposes it as 同步内置题目库. This is the repair path when the image is new but the database was restored from an older dump — the student list reads `scale_defs`, not the filesystem.

The catalogue order used by the student list, administrator scale page and teacher dropdowns is not filesystem or database order. `app/scales/__init__.py` defines an explicit `PREFERRED_ORDER` (MHT, MSSMHS, SDQ, DASS-21, PHQ-9, GAD-7, teacher reference), with unknown ids appended alphabetically.

## Router map

| Prefix | Module | Responsibility |
| --- | --- | --- |
| `/api/auth` | `routers.auth` | Login, password change, current user. |
| `/api/import` | `routers.import_` | Template download, roster preview and commit. |
| `/api/admin` | `routers.users` | Accounts, classes, roster printing, bulk operations. |
| `/api/assess` | `routers.assess` | Scale list, start, next, answer, finish, own results, report. |
| `/api/notify` | `routers.notify` | Administrator notification inbox. |
| `/api/admin/reports` | `routers.report` | Class statistics and exports. |
| `/api/teacher` | `routers.teacher` | Homeroom class summary, results and export. |
| `/api/admin` | `routers.admin` | Audit log. |
| `/api/admin/llm-configs` | `routers.llm` | Provider configuration CRUD and connectivity test. |
| `/api/admin/scales` | `routers.scales` | Scale listing and JSON hot reload. |

Two routers share the `/api/admin` prefix, which is legal because their paths do not collide.

## Request instrumentation

Every HTTP request passes through one middleware that:

- accepts an incoming `X-Request-ID` or generates a UUID hex,
- stores it on `request.state` and on the active span,
- times the call and records it against the **route template** rather than the concrete path,
- writes one structured log record with request id, route, method, status and duration,
- echoes `X-Request-ID` back on the response.

Template resolution exists to protect metric cardinality: `/api/assess/42/next` must be recorded as `/api/assess/{id}/next`. `_iter_route_templates` walks nested routers (including FastAPI's `original_router`/`include_context` wrappers), converts path parameters to a `[^/]+` regex, and caches the compiled index per app object. Unmatched paths fall back to the route object's path or the literal `unmatched`.

If the handler raises, the middleware records a 500 for the template and re-raises, so the exception still propagates to FastAPI's error handling and server logs.

## Health and metrics endpoints

- `GET /metrics` serves the Prometheus registry with no authentication and no `/api` prefix. The k8s ServiceMonitor scrapes this path.
- `GET /api/health/live` has zero dependencies and only proves the process is running; it backs the liveness probe.
- `GET /api/health` is the readiness endpoint: it runs `SELECT 1` and refreshes user counts, pings Redis, and reports the LLM state, then updates the `compassio_dependency_up{dependency=...}` gauges.

Health deliberately does not call the LLM synchronously. A reasoning model can take seconds per call, which would make probes slow and expensive, so the endpoint reads a value that the background loop maintains.

## LLM dependency probing across workers

The LLM check is the most delicate part of the runtime because it is both slow and billed. It is split into two tiers and shared through Redis:

- `provider.reachable()` sends a request missing `messages`; a valid credential returns 400 before inference starts, so it is token-free. This runs at most every `LLM_REACHABILITY_INTERVAL_SECONDS` (default 900).
- `provider.ping()` issues one tiny real completion, at most every `LLM_PING_INTERVAL_SECONDS` (default 1800), and only after reachability succeeded.

The result is stored under `compassio:deps:llm` with a TTL, and a `SET NX EX` slot key ensures only one process performs a probe per interval. That matters because production runs two pods with two uvicorn workers each: an in-process cache would let four workers disagree and would multiply billing. A successful probe caches for the full interval; a failure caches for at most 60 seconds so recovery is quick.

Network flakiness is handled explicitly: the reachability probe retries up to three times with a one-second delay, but an auth failure is returned immediately and never retried. When Redis is unavailable, the code falls back to a process-local timestamp and still serves traffic; probes simply become per-process.

<!-- openwiki: broken internal link [/openwiki/assessment/next-item-prefetch.md] link "/openwiki/assessment/next-item-prefetch.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/assessment/adaptive-item-selection.md] link "/openwiki/assessment/adaptive-item-selection.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
The same pattern — Redis as the shared source of truth, process-local state only as a bounded fallback — repeats in the [next-item prefetch cache](/openwiki/assessment/next-item-prefetch.md) and the [checkpoint scheduler](/openwiki/assessment/adaptive-item-selection.md).

## Configuration and process model

Settings are pydantic-settings objects read from environment variables and an optional `.env`, with explicit aliases such as `DATABASE_URL` and `ADAPTIVE_STRATEGY`. `get_settings()` is `lru_cache`d, so a process reads configuration once; the test suite clears the cache to override values. Notable defaults: PostgreSQL via asyncpg, Redis on `localhost:6379`, `ADAPTIVE_STRATEGY=fusion`, prefetch enabled, tracing disabled unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set.

The container runs uvicorn with two workers (the compose file uses four), and Kubernetes runs two pods. Consequences worth remembering:

- Module-level caches are per process and can disagree between workers; anything correctness-critical must live in the database or Redis.
- Background loops run once per worker, not once per deployment, which is exactly why probing is slot-guarded in Redis.
- Startup migrations and scale seeding run concurrently in every worker; both are written idempotently (`IF NOT EXISTS`, existence checks) for that reason.

## Degrade-gracefully conventions

The codebase repeats one rule: optional infrastructure failures must not break user-facing flows. Observability setup catches exceptions, metric updates are wrapped in `try/except`, Redis access returns `None` on failure and callers fall back to local caches, and the login limiter fails open. New code should follow the same shape: attempt, log, continue with a deterministic fallback.

## Tests

`backend/tests/test_observability.py` verifies that metrics are exposed, that `X-Request-ID` is echoed, that HTTP metrics use route templates rather than concrete ids, that the rule path does not record an LLM wait, and that cache misses carry a reason label. `backend/tests/test_llm_probe.py` verifies throttling, shared state, slot contention, retry behaviour and the disabled-probe configuration.
