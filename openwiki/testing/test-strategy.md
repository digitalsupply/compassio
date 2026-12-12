---
type: concept
title: Test Strategy and Quality Gates
description: How Compassio's pytest suite is wired, which system each module protects, how model and Redis behaviour are faked, which tests only run against PostgreSQL, and what a green run does not prove.
tags: [testing, pytest, quality, sqlite, postgresql, ci]
sources:
  - id: openwiki-source-e384b761792d3a0b176c1242
    resource: repo://backend/pytest.ini
  - id: openwiki-source-d408df1b63b94f7ec0ac26b4
    resource: repo://backend/requirements.txt
  - id: openwiki-source-539ff1e55b1e385204a4bb93
    resource: repo://backend/tests/conftest.py
  - id: openwiki-source-6aab384c7f0b2c32937abf54
    resource: repo://backend/tests/test_adaptive.py
  - id: openwiki-source-3784485ddd3197ed5c72d49a
    resource: repo://backend/tests/test_llm_probe.py
  - id: openwiki-source-2c436d14df623cd4f54879be
    resource: repo://backend/tests/test_login_ratelimit.py
  - id: openwiki-source-be5fa26ff64902bda0f3f562
    resource: repo://backend/tests/test_new_scales.py
  - id: openwiki-source-e92e5efa5bb9c1813f078047
    resource: repo://backend/tests/test_postgres.py
  - id: openwiki-source-ee498c50a6a5633417ceccb7
    resource: repo://backend/tests/test_print_roster.py
  - id: openwiki-source-395b75f912cdb384a1429b18
    resource: repo://cicd/02-pipeline.yaml
  - id: openwiki-source-1047363cf615000e4c9bb694
    resource: repo://frontend/package.json
  - id: openwiki-source-92189c356ff0e938a858f6db
    resource: repo://frontend/src/views/student/StudentReports.vue
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Test Strategy and Quality Gates

The backend has 136 test functions across twenty modules. They run the real FastAPI application against an in-memory SQLite database, with the model disabled and external integrations faked at the seam. The frontend has no unit tests; its gate is the TypeScript check inside the production build.

## Harness design

`backend/tests/conftest.py` sets environment variables **before** importing the application, which matters because settings are cached and the engine is built lazily on first use:

- `DATABASE_URL` and `TEST_DATABASE_URL` point at `sqlite+aiosqlite:///:memory:`;
- `REDIS_URL` points at a port that is not used by the fakes;
- `SECRET_KEY=test-secret` and `TESTING` mode allows the startup length check;
- `LLM_ENABLED=false` removes the model from every path by default;
- `OTEL_EXPORTER_OTLP_ENDPOINT=""` disables tracing;
- `PREFETCH_ENABLED=false` keeps background tasks out of request tests, while cache tests call prefetch explicitly.

A session-scoped fixture clears the `get_settings` cache, then pins the test database, testing mode and disabled LLM. Per-test fixtures create a fresh engine, create all tables from the models, drop them afterwards, and yield a session. The `client` fixture overrides the `get_db` dependency with that session, seeds the scale definitions, and wraps the real ASGI app in an `httpx.AsyncClient` with `ASGITransport`.

Because the app itself is under test — middleware, routers, dependencies and lifespan-independent startup helpers — the suite exercises the same code paths as production for everything except the engine dialect and the external services.

Helper functions provide the recurring setup: `create_user` (with role, class, phone and password), `create_class`, and `auth_token` (login and return the bearer token).

`pytest.ini` sets `asyncio_mode = auto` so async tests need no decorator, uses a session-scoped event loop for fixtures, adds the backend root to `pythonpath`, restricts discovery to `tests/`, and ignores deprecation warnings.

## Module map

| Module | Tests | Protects |
| --- | --- | --- |
| `test_scoring.py` | 10 | MHT validity/bands/levels, MSSMHS factor bands, teacher reverse scoring and bands. |
| `test_adaptive.py` | 11 | Candidate ordering, coverage phase, fusion call bounds, `rules_only`, invalid JSON, timeout, id filtering, three-scale completion, metrics. |
| `test_risk.py` | 4 | Critical rules per scale, teacher-scale exemption, invalidity flag. |
| `test_export.py` | 11 | Pending counts, administrator and teacher exports, privacy, attempt numbers, scale alignment, conclusion column. |
| `test_permissions.py` | 4 | Cross-role visibility: student scales, teacher reports, administrator access, class report contents. |
| `test_auth.py` | 4 | Login success/failure, password change, expired JWT. |
| `test_login_ratelimit.py` | 4 | Lockout, 429 while locked, counter reset, per-user isolation, Redis-down behaviour. |
| `test_admin_accounts.py` | 11 | Creation, homeroom guard, validation, deletion cascade and guards, batch partial success, class listing. |
| `test_import.py` | 4 | Teacher/student import, class normalization, homeroom inheritance, same-name resolution, template columns. |
| `test_print_roster.py` | 7 | Roster compact two-per-row layout for 60 students, orientation-agnostic print CSS, per-class filtering and class-summary counts, ordering, reset/self-change, bulk reset scope, HTML escaping. |
| `test_notifications_dedup.py` | 3 | Repeated flags, distinct flags, unique-index enforcement. |
| `test_next_cache.py` | 5 | Prefetch-consume, one-shot reads, capacity, HTTP cache hit, key format. |
| `test_observability.py` | 5 | Key metrics, request id echo, route-template labels, no wait on rule path, miss reason. |
| `test_llm_probe.py` | 21 | Token-free reachability, status classification, session header, throttling/sharing, retries, ping semantics. |
| `test_llm_config.py` | 3 | Key masking, mask round-trip, real key replacement. |
| `test_config.py` | 4 | Secret-key startup guard and test exemption. |
| `test_item_order.py` | 1 | MutableList persistence regression. |
| `test_flow.py` | 2 | End-to-end MHT completion and health endpoint. |
| `test_new_scales.py` | 14 | Generic scoring boundaries, DASS multiplier, SDQ reverse/total, audience and college access, full PHQ-9 flow with critical notification, dynamic export scopes. |
| `test_postgres.py` | 6 | PostgreSQL-only behaviour, skipped by default. |

## Faking the outside world

Three patterns recur, and each is chosen to match the layer under test:

- **Model behaviour** — `test_adaptive.py` defines providers that script a response (`valid`, `invalid_json`, `timeout`, `outside_ids`) and monkeypatches `assess.resolve_provider` to return them. The full HTTP loop then runs with a fake model, proving the request path and the selector together.
- **HTTP transport** — `test_llm_probe.py` builds real `LLMProvider` instances but replaces `_client` with an `httpx.AsyncClient` backed by `httpx.MockTransport`. This tests header construction, body shape and status classification without a network.
- **Redis** — a minimal in-memory `FakeRedis` with `get`/`incr`/`expire`/`delete` and a pipeline shim drives the login limiter; the shared LLM probe state is faked at the `main` module seam with a slot-acquiring stub.

Time and intervals are shortened through monkeypatched settings rather than sleeps, except for the deliberate one-second probe retry delay.

## PostgreSQL-only tests

The default suite cannot exercise JSONB, `ILIKE`, startup `ALTER TABLE ... IF NOT EXISTS` migrations or atomic `ON CONFLICT` semantics, because SQLite behaves differently. `test_postgres.py` covers exactly those and is skipped unless `TEST_POSTGRES_URL` is set:

```bash
cd backend
TEST_POSTGRES_URL=postgresql+asyncpg://compassio:compassio@localhost:5432/compassio_test \
  pytest tests/test_postgres.py
```

It resets the `public` schema before and after the run, so the target **must** be a disposable database. The module also runs its fixtures on a session-scoped loop because asyncpg connections cannot cross event loops.

The six cases cover JSONB payload round-trips, case-insensitive search, idempotent light migrations, mutable `item_order` persistence, atomic notification deduplication, and administrator login plus search over HTTP.

## Running the suite

```bash
cd backend
python -m pytest            # default SQLite run: 132 passed, 6 skipped
npm --prefix ../frontend run build   # type check + production bundle
```

The backend virtual environment already contains the dependencies when present; otherwise install `requirements.txt`. Tests are not invoked by the Tekton pipeline — the CI stages build and publish images only — so a green suite is a developer/reviewer responsibility, not an automated gate. The same file also installs pytest and aiosqlite into the runtime image, because development and test dependencies are not separated.

## What a green run does not prove

- Real gateway behaviour: latency, truncation, reasoning token budgets and provider-specific error bodies are only simulated.
- Real Redis semantics under concurrency: the fake does not reproduce atomicity, eviction or TTL expiry timing.
- PostgreSQL in the default run: the six integration tests are skipped unless explicitly enabled.
- Anything beyond the light migrations: the project has no migration framework despite listing Alembic as a dependency, so there is no applied-migration history to test.
- Frontend behaviour: there are no component or end-to-end tests; the build checks types only.
- Instrument content: the suite verifies scoring mechanics against the shipped JSON, but it cannot confirm that a translated item wording matches the official instrument or that licensing is appropriate for a commercial deployment.
- Load, capacity and multi-worker coordination beyond the specific shared-state unit tests.

## Related quality gates

The CD pipeline adds build reproducibility (pinned internal base images, mirrored package sources), Harbor vulnerability scanning on push, and runtime alerts that catch regressions the tests cannot — latency, fallback rate, dependency outages and ineffective prefetch.
