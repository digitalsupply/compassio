---
type: architecture
title: Next-Item Prefetch and Perceived Latency
description: How Compassio computes the next question in the background and serves it from a one-shot cache, how stale entries and misses are classified, and how the UI hides or reveals the wait.
tags: [latency, cache, redis, prefetch, metrics, ux]
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T13:48:15.878Z
sources:
  - id: openwiki-source-fbadbfa09e8d2d9cfc3dfc5f
    resource: repo://backend/app/engine/adaptive.py
  - id: openwiki-source-5a8d959e22896ee728279315
    resource: repo://backend/app/next_cache.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-655303b473a9a4f033564147
    resource: repo://backend/tests/test_next_cache.py
  - id: openwiki-source-7e3fe60ccf1f8f145ebd8c43
    resource: repo://backend/tests/test_observability.py
  - id: openwiki-source-0ba52a2cb5583392d9fd84b5
    resource: repo://frontend/src/views/student/StudentAssess.vue
generated: { by: "opencode", at: "2026-10-30T13:48:15.878Z" }
---

# Next-Item Prefetch and Perceived Latency

Serving the next question is the hottest path in the product: it runs after every single answer. If it blocked on a checkpoint model call, a student would wait several seconds per question. The prefetch cache inverts that: the next item is computed in the background as soon as an answer is stored, and the following `GET /next` usually returns a cached value in milliseconds.

## Where prefetch is triggered

`schedule_prefetch` is called after a new assessment is started and after every accepted answer. It is purely fire-and-forget:

- it returns immediately when `PREFETCH_ENABLED` is false;
- it requires a running event loop and silently gives up when there is none (for example in a synchronous context);
- it creates a task and holds a strong reference in a module-level set, discarding it on completion so in-flight tasks are not garbage collected;
- it never raises.

`prefetch_next` performs the actual work. When given a session it reuses it; otherwise it opens its own `db_session`. It loads the assessment and its responses, skips completed assessments or missing scales, resolves the provider, and calls the same `pick_next_item` used by the foreground path. Every exception except task cancellation is swallowed and counted as `prefetch_error`, because a failed prefetch must never surface to the student — the next `/next` will simply compute synchronously.

## Cache shape and storage

The payload is small and self-describing: `item_id` (may be `null` when finished), `transition`, `source` and `created_at`. It is stored under `compassio:next:{assessment_id}` with a 300-second TTL.

Redis is the primary store. When it is unavailable, writes and reads fall back to an `OrderedDict` capped at 500 entries with the same TTL, evicting the oldest entry first. Redis operations are individually wrapped so a cache failure degrades to recomputation rather than an error.

Reads are **one-shot**: `read_next` deletes the key (or pops the local entry) when returning a value, so a cached item is served at most once. This is what makes a retry safe — the retry cannot receive the same stale suggestion twice.

## Stale-entry validation

A cached item can become wrong if the student answers that item through another path. The route therefore checks whether `item_id` is already present in the answered map before trusting the cache. A cached item that has been answered is treated as stale and discarded; the route recomputes the selection from current answers. The cache is also ignored when the assessment is already completed, in which case the route returns a finished response.

On a cache hit the route still appends the chosen item to `assessment.item_order` if it is not already recorded, so the served order stays accurate even for prefetched items.

## Miss classification

Cache misses are counted with a reason label, and the reasons are deliberately not equivalent:

- `llm_blocked` — the synchronous computation actually consulted the model (`llm_fusion`, `llm`, or `rule_fallback`, which means it waited and then fell back).
- `no_prefetch` — the rules served the item instantly (`rule_coverage`, `rule_weighted`), or no provider was configured.

Finished responses are excluded from miss accounting so they do not pollute the hit-rate denominator. This distinction is the whole point: a high miss rate caused by fast rule-based serving is normal, while a high miss rate caused by real model waits is a latency incident.

The related histogram `compassio_next_llm_wait_seconds` is observed **only** when the selector runs in the foreground with `observe_llm_wait=True`. Background prefetch and rule paths never record it, so the metric answers "how long did a student actually wait for the model", not "how long did any model call take".

## Frontend behaviour

The assessment screen does not show a spinner for fast responses. It schedules a "considering the next question" hint only after 400 ms, and clears it as soon as the request resolves, so a cache hit — typically far below the threshold — produces no visible flicker.

Two other feedback elements are driven by response fields:

- `transition`, when present, is shown as a chat-style bubble for 2.5 seconds;
- `source === "llm_fusion"` triggers a one-time informational notice that the following order was lightly adjusted, auto-dismissed after 2.5 seconds and cleared when the student answers.

The screen fetches the next item on mount, so reloading the page resumes an in-progress assessment rather than restarting it.

## Operational consequences

Three properties follow from this design and show up in alerting:

1. A prefetch hit makes model latency invisible to the student; therefore latency alerts look at the dedicated wait histogram, not at overall HTTP latency alone.
2. Prefetch effectiveness is only meaningful when the model is actually being consulted. The `CompassioPrefetchIneffective` rule requires a majority of misses **and** recent consultations **and** healthy Redis before firing.
3. With Redis down, the local fallback only helps requests routed to the same worker, and a restart loses the cache entirely; the fallback exists for correctness, not for performance.

## Invariants

- Prefetch never blocks or fails a request.
- A cached item is consumed at most once.
- A cached item that has already been answered is discarded.
- Only foreground model waits are recorded as student wait.
- Miss reasons distinguish rule-path serving from genuine model blocking.

## Tests

`backend/tests/test_next_cache.py` covers prefetch-then-consume behaviour, one-shot reads, local capacity eviction, HTTP use of a seeded cache entry, and the cache key format. `backend/tests/test_observability.py` verifies that rule-path requests do not touch the wait histogram and that misses carry the `no_prefetch` reason label.
