---
type: operations
title: Observability, Metrics and Alerts
description: The metrics, structured logs, tracing and alert rules that make Compassio operable, including what each alert detects and which false positives its expression is written to exclude.
tags: [observability, metrics, prometheus, logging, tracing, alerting, grafana]
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T13:48:15.878Z
sources:
  - id: openwiki-source-337f74eb822caea2acea7b89
    resource: repo://backend/app/observability/logging.py
  - id: openwiki-source-d52262f6319f4a9e9640c517
    resource: repo://backend/app/observability/metrics.py
  - id: openwiki-source-5d1e3f4951d52442d55d9521
    resource: repo://backend/app/observability/tracing.py
  - id: openwiki-source-7e3fe60ccf1f8f145ebd8c43
    resource: repo://backend/tests/test_observability.py
  - id: openwiki-source-7cdba7f102d444f7061091c6
    resource: repo://deploy/k8s/base/04-observability.yaml
  - id: openwiki-source-2fa914c915e586953e5964d5
    resource: repo://deploy/k8s/base/05-grafana-dashboard.yaml
generated: { by: "opencode", at: "2026-10-30T13:48:15.878Z" }
---

# Observability, Metrics and Alerts

Compassio exports Prometheus metrics, writes structured JSON logs with trace correlation, and emits OpenTelemetry spans when configured. The guiding constraint is that none of this may become an availability dependency: metric updates are wrapped so they cannot break a request, tracing failures are logged and ignored, and the app starts with the exporter unset.

## Metric families

All metrics are registered once at import time against the default Prometheus registry.

| Metric | Type | Labels | What it answers |
| --- | --- | --- | --- |
| `compassio_http_request_duration_seconds` | histogram | method, route, status | Latency by route template. |
| `compassio_http_requests_total` | counter | method, route, status | Traffic volume and error mix. |
| `compassio_llm_request_duration_seconds` | histogram | stage, model, outcome | Model latency by purpose. |
| `compassio_llm_fallback_total` | counter | stage | How often deterministic fallback replaced the model. |
| `compassio_llm_requests_total` | counter | stage, mode | Consultations by strategy. |
| `compassio_llm_reachability_total` | counter | outcome | `ok` / `auth_error` / `unreachable` / `config_error` probes. |
| `compassio_adaptive_llm_consulted_total` | counter | — | Checkpoints that actually called the model. |
| `compassio_adaptive_llm_skipped_total` | counter | — | Selections served by rules. |
| `compassio_next_cache_total` | counter | result, reason | Cache hits, misses and writes; reason only on misses. |
| `compassio_next_llm_wait_seconds` | histogram | — | Time a student actually waited for the model. |
| `compassio_assessments_started_total` / `_completed_total` | counter | scale | Assessment throughput. |
| `compassio_items_answered_total` | counter | scale | Answer volume. |
| `compassio_risk_flags_total` | counter | scale, severity | Risk rule firing rates. |
| `compassio_import_created_total` | counter | kind | Bulk account creation. |
| `compassio_users_total` | gauge | role | Roster size by role, refreshed by the health loop. |
| `compassio_dependency_up` | gauge | dependency (`db`, `redis`, `llm`) | Dependency reachability. |

Label values are low-cardinality by construction. The HTTP route label is the **template** (`/api/assess/{id}/next`), never the concrete path; using concrete paths would create a new series per assessment. The tests assert that the template appears and the literal id does not.

The split between `next_cache_total` and `next_llm_wait_seconds` is deliberate: a cache miss served by rules is normal and fast, while a miss that blocked on the model is a latency event. Only the latter is recorded in the wait histogram, and only for foreground requests. The miss `reason` label (`no_prefetch` / `llm_blocked`) carries the same distinction into dashboards.

## Structured logging

One JSON handler is installed on the root logger at startup; uvicorn's own handlers are removed and re-propagated so lines are not duplicated. Each record contains a UTC timestamp, level, logger name, message, and `trace_id`/`span_id` when a valid span is active. A fixed allow-list of extra fields (`request_id`, `route`, `method`, `status`, `duration_ms`, `scale`, `stage`, `item_id`, `outcome`, `fallback`, `cache`, `count`) is promoted to the top level so queries can filter on them; exceptions are serialised into an `exc` field.

Setting `COMPASSIO_JSON_LOGS=0` disables the handler, which is useful for local development. The handler never logs request bodies, passwords, phone numbers, item text or full conclusions; routes log identifiers and durations instead.

The middleware attaches a request id (client-supplied or generated), stores it on the request state and span, and echoes it back, so one log line can be joined to a client report and to a trace.

## Tracing

Tracing is off by default: the default OTLP endpoint is empty, and `setup_tracing` returns without configuring anything. When `OTEL_EXPORTER_OTLP_ENDPOINT` is set, it builds a `TracerProvider` with a service resource, exports spans over insecure gRPC to an OTLP collector, and instruments FastAPI, httpx and — best effort — SQLAlchemy. Every step is wrapped: a missing SDK, a bad endpoint or an instrumentation conflict degrades to no-op spans rather than a failed start.

Manual spans cover the expensive, business-meaningful work: finish, checkpoint selection, conclusion generation, the billed ping, the reachability probe and prefetch. They carry scale, stage, outcome, fallback and duration attributes so traces answer "what did the model do and how long did it take" without reading logs.

## Scrape and dashboards

`04-observability.yaml` declares a ServiceMonitor labelled `release: prometheus` pointing at the backend's `http` port, path `/metrics`, every 30 seconds with a 10-second timeout. The cluster Prometheus selects ServiceMonitors by that release label across namespaces.

`05-grafana-dashboard.yaml` is a ConfigMap labelled `grafana_dashboard: "1"`, which the Grafana sidecar picks up automatically. It provides panels for:

- next-question latency (P50/P95) filtered to `/api/assess/.*/next`;
- cache events by result;
- LLM duration P95 by stage;
- fallback rate;
- dependency up/down for db, redis and llm;
- HTTP rate by route;
- assessment start and answer rates;
- risk flags by scale and severity over one hour;
- user counts by role.

It also adds deep links to Tempo (filtered by service name) and Loki (filtered by namespace).

## Alert rules and their intent

`compassio-alerts` contains six rules, each written to avoid a known false positive:

- **CompassioBackendDown** — `up == 0` or the series is absent for five minutes. The `absent()` branch catches a fully missing target, not just a failing one.
- **CompassioHttpLatencyHigh** — P95 over two seconds for ten minutes, excluding `/metrics` from the query so scrape latency cannot trigger it.
- **CompassioNextLlmWaitHigh** — P95 student-visible model wait over two seconds **and** at least five observations in ten minutes. The count condition prevents a single slow request from paging anyone.
- **CompassioPrefetchIneffective** — a miss ratio above 50% **and** recent LLM consultations **and** Redis healthy, sustained for fifteen minutes. All three must hold: a high miss rate with no model calls is just the fast rule path, and a Redis outage already has its own alert.
- **CompassioLlmFallbackRateHigh** — more than 0.2 fallbacks per second over fifteen minutes, indicating widespread model failure or token exhaustion.
- **CompassioRedisDown** — the `redis` dependency gauge at zero for five minutes; the annotation notes that prefetch has degraded to process memory and that a restart loses it.

## Operationally useful drills

| Symptom | Where to look |
| --- | --- |
| Students waiting between questions | `compassio_next_llm_wait_seconds` P95, then LLM duration by stage, then cache miss reasons. |
| Cache seems useless | Miss ratio split by `reason`; if misses are `no_prefetch`, the cache is not the problem. |
| Conclusions sound generic | `compassio_llm_fallback_total{stage="conclusion"}` and the provider health gauge. |
| Login failures cluster | Logs by route `/api/auth/login`; the limiter itself is silent by design, so 429s appear as status labels. |
| Trace needed for one request | Use the `X-Request-ID` from the client, then the correlated `trace_id` in Loki to open Tempo. |

## Tests

`backend/tests/test_observability.py` verifies that the key metric families are exposed, that `X-Request-ID` is echoed and generated when absent, that HTTP metrics use route templates, that the rule path records no LLM wait, and that cache misses carry the `no_prefetch` reason label.
