---
type: architecture
title: Adaptive Item Selection and LLM Checkpoints
description: How Compassio orders the remaining questions, when it consults the model, how the checkpoint schedule is persisted per assessment, and what happens when the model is slow or wrong.
tags: [adaptive, selection, llm, fusion, checkpoints, engine]
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-fbadbfa09e8d2d9cfc3dfc5f
    resource: repo://backend/app/engine/adaptive.py
  - id: openwiki-source-a49feb5a26e2b8336c9584ea
    resource: repo://backend/app/engine/checkpoint.py
  - id: openwiki-source-d481305201347721c360f83e
    resource: repo://backend/app/scales/data/phq9.json
  - id: openwiki-source-6aab384c7f0b2c32937abf54
    resource: repo://backend/tests/test_adaptive.py
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T23:26:29.559Z
---

# Adaptive Item Selection and LLM Checkpoints

"Adaptive" in Compassio means the order of questions changes with the answers so far — not that the model conducts the test. A deterministic rule engine produces the candidate order for every item, and the model is consulted only at sparse checkpoints where it may re-order a small candidate set and add a short transition sentence. This split is what keeps scoring complete, cheap and reproducible.

## The selector contract

`pick_next_item(scale, answered, provider, ...)` returns a tuple of `(item_id, transition, fallback_used, source)`. `item_id` is `None` only when every item has been answered. `source` is the caller's audit trail:

| Source | Meaning |
| --- | --- |
| `finished` | No remaining items. |
| `rule_coverage` | Coverage phase; the model was deliberately skipped. |
| `rule_weighted` | Weighted phase served by rules — either no provider, `rules_only`, or not a checkpoint. |
| `llm_fusion` | A checkpoint where the model re-ordered the candidates. |
| `llm` | Legacy `adaptive` strategy calling the model on every weighted item. |
| `rule_fallback` | The model was consulted but errored, timed out or returned an unusable ordering. |

The source travels through the API response, the prefetch cache and the metrics, so dashboards can distinguish "fast and deterministic" from "the model helped" from "the model failed".

## Candidate ordering

`select_candidate_order` builds the deterministic order in three tiers:

1. **Validity items first.** For MHT the lie-scale items are always placed at the front of the remaining queue, guaranteeing they are answered regardless of strategy.
2. **Coverage.** Each subscale with fewer than two answered items contributes its remaining items, sorted by item id. Until every subscale reaches two answers the assessment is in the coverage phase, and `is_coverage_phase` returns the first candidate with no model call at all.
3. **Weighted stage.** Subscales past coverage are ranked by a risk weight computed from answers so far, descending, with ties broken by the subscale's declared order. Items inside a subscale stay in ascending id order.

The weight differs by instrument because the scales score in different directions:

- MHT: the raw subscale sum divided by its `high_cutoff`, capped at 2.0 — closer to the concern threshold means higher priority.
- Everything else: the subscale mean divided by a threshold (the scale's cutoff where defined, otherwise 3.0), capped at 2.0.
- Direction-aware inversion: when the scale or factor is declared `score_high_is_healthy` (the teacher reference scale, and SDQ's prosocial factor), the weight becomes the gap between the threshold and the current mean, so a *low* score raises priority and a high prosocial score does not get queued as a risk.

Unanswered items contribute the scale minimum (not a reverse-inflated maximum), so a subscale with no answers is not accidentally prioritised.

## Strategies

`ADAPTIVE_STRATEGY` selects one of three behaviours; any unknown value is coerced to `fusion` defensively.

- **`fusion` (default).** Rules pick every item. The model is consulted only when `should_consult_llm` says the assessment has reached its next checkpoint. This is the production configuration.
- **`adaptive` (legacy).** The model is consulted on every weighted-stage item. A 100-item MHT would mean roughly one call per item, which is why it is documented as debug-only.
- **`rules_only`.** The model is never called. The assessment still completes with identical scoring.

With no provider configured, the selector short-circuits to `rule_weighted` and increments the skipped counter, so an unconfigured LLM costs nothing.

Scale length also bounds model use naturally. The checkpoint schedule starts at an interval drawn from 12–20 answered items, so a 9-item PHQ-9 or 7-item GAD-7 never reaches its first checkpoint and runs entirely on rules; a 21-item DASS-21 or 25-item SDQ can reach at most one. Only the 60- and 100-item instruments approach the documented 5–8 calls.

## Checkpoint scheduling

The fusion strategy converts "call the model per item" into "call it every 12–20 answered items". The schedule is one integer per assessment — the answered count at which the next consultation is due — persisted in Redis under `compassio:llm_sched:{assessment_id}` with a two-hour TTL.

The interval is drawn from `random.Random(f"{assessment_id}:{answered_count}")`, so the same assessment replays identically and no global RNG state is touched. Missing state initialises the schedule and returns `False` (the first weighted call is not a checkpoint); when the answered count reaches the stored value, the schedule advances by a fresh interval and the call is a checkpoint. Repeated calls with the same answered count are idempotent, which matters because `/next` may be retried and prefetch may already have consumed the step.

When Redis is unavailable the scheduler degrades to a bounded `OrderedDict` of 500 entries with the same TTL semantics — per process, so two workers can schedule slightly differently, but the assessment still completes correctly.

## The model call

At a checkpoint the selector sends:

- a per-subscale profile: key, name, answered count, summed value and mean — never item text;
- the top `LLM_PICK_TOP_N` candidates (default 20), each as `{item_id, subscale}`;
- the scale id.

The system prompt requires JSON with `ordered_ids` and an optional `transition`; the request uses temperature 0.1, `max_tokens` 400 (enough for reasoning models to think) and `response_format={"type": "json_object"}`, wrapped in an 8-second timeout. The hard timeout and small payload are deliberate: a checkpoint must never stall the student for long.

The response is sanitised before use: `ordered_ids` must be integers within the candidate set, duplicates collapse, non-integers and `bool` values are dropped, and the legacy single-`item_id` shape is still accepted. If nothing valid survives, the result counts as a fallback rather than a partial ordering. The surviving order is applied to the candidate list, and the first element is chosen; candidates the model omitted keep their relative order after the re-ordered prefix.

## Fallback semantics

Timeout, transport error, invalid JSON, empty ordering or an out-of-set-only ordering all produce the same outcome: the first rule candidate is served, `transition` is `None`, `fallback_used` is `True`, `source` becomes `rule_fallback`, and the fallback counter for the `pick_next_checkpoint` stage increments. The student never sees an error and the assessment never loses an item.

The tests pin this behaviour end to end: a full MHT with an invalid-JSON provider still answers all 100 items and finishes, with exactly one `rule_fallback` source and one fallback metric increment per consultation.

## Cost model and invariants

The documented cost is roughly 5–8 model calls for a 100-item MHT, replacing roughly 84. `test_fusion_call_count_bounded_and_coverage_free` asserts the actual count lands within 4–10, that coverage-phase steps make zero calls, and that every consultation maps to exactly one `llm_fusion` or `rule_fallback` result.

What the model may do is intentionally narrow:

- re-order a subset of the provided candidates;
- optionally supply a transition sentence, truncated to 20 characters.

It may not change question text, remove an item from the queue, skip validity items, or end the assessment early. Finish still requires every item to be answered; the API counts answers against the scale's item list.

## Related telemetry

<!-- openwiki: broken internal link [/openwiki/assessment/next-item-prefetch.md] link "/openwiki/assessment/next-item-prefetch.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
Every consultation records duration and outcome against the model label, increments the consulted counter, and — only when the call is a foreground `/next` request rather than a background prefetch — observes the student-visible wait. Cache effect and that real wait are deliberately separate, which is what the [prefetch page](/openwiki/assessment/next-item-prefetch.md) and the alert rules build on.

## Tests

`backend/tests/test_adaptive.py` covers validity-first ordering, full completion on all three scales, coverage-phase LLM avoidance, bounded fusion call counts, `rules_only` zero-call behaviour, invalid JSON and timeout fallbacks, filtering of out-of-set ids, and exposure of the fusion counters on `/metrics`.
