---
type: architecture
title: LLM Provider Layer and Configuration
description: The single OpenAI-compatible client used for every model call, how provider presets and database configs resolve, how API keys stay masked, and how the token-free reachability probe differs from a billed ping.
tags: [llm, provider, configuration, api-key, health]
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T13:48:15.878Z
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-b94a5f223cdd0cf8ead735a7
    resource: repo://backend/app/llm/presets.py
  - id: openwiki-source-281af3e99c3f4847f04074da
    resource: repo://backend/app/llm/provider.py
  - id: openwiki-source-f5296f2cc459c9313ef6607a
    resource: repo://backend/app/llm/service.py
  - id: openwiki-source-7baf33183b1b9bc8052b285b
    resource: repo://backend/app/routers/llm.py
  - id: openwiki-source-c052fae739a4f7f9af1d35f1
    resource: repo://backend/app/schemas.py
  - id: openwiki-source-bdff9d03068e695a92ad7175
    resource: repo://backend/tests/test_llm_config.py
  - id: openwiki-source-3784485ddd3197ed5c72d49a
    resource: repo://backend/tests/test_llm_probe.py
generated: { by: "opencode", at: "2026-10-30T13:48:15.878Z" }
---

# LLM Provider Layer and Configuration

Every model interaction in Compassio — checkpoint re-ordering and conclusion writing — goes through one thin provider class that speaks the OpenAI-compatible `POST {base_url}/chat/completions` protocol. There are no SDKs, no provider-specific branches, and exactly two operations that matter operationally: `chat` for real work, and the two probes used for health.

## Provider configuration

`ProviderConfig` is a dataclass of `provider_key`, `base_url`, `api_key`, `model`, `extra_headers` and `timeout_s` (default 30). An `LLMProvider` holds one config and builds a fresh `httpx.AsyncClient` per call with the configured timeout and a 5-second connect timeout, which avoids sharing connection state across concurrent requests.

Headers are assembled deterministically:

1. `Content-Type: application/json`.
2. `Authorization: Bearer <key>` when a key is present.
3. Every `extra_headers` entry, with `{{uuid}}` or `{uuid}` replaced by a fresh UUID per request.

The `opencode-go` preset depends on that placeholder: its gateway requires an `x-opencode-session` header. The provider validates this before sending anything and raises a client-side error when the header is missing, so a misconfigured preset fails immediately instead of producing an opaque gateway rejection.

## chat

`chat(messages, temperature, max_tokens, **kwargs)` posts the model, messages, temperature and max-token budget, and merges any extra keyword arguments into the payload — which is how the selector requests `response_format={"type": "json_object"}`.

Response handling is tolerant of real-world gateways:

- `choices[0].message.content` is JSON-decoded when possible, otherwise returned as a raw string; this lets a JSON-mode response arrive as an object or as text.
- `reasoning_content` and the raw body are returned alongside, so callers can inspect truncated reasoning.
- A 400 is raised as an `LLMError` immediately, preserving the gateway message; other transport failures are retried once and then surfaced as a 502-style error.
- If the content is empty and `finish_reason` is `length`, the request is retried once with `max_tokens` raised to `min(max(4×, 1200), 4000)`. This targets reasoning models that consume the entire budget on hidden thinking and return an empty body, which would otherwise look like "the model said nothing".

## Two kinds of health check

The distinction between the probes is a cost decision:

**`ping()` — billed.** Sends one real completion with `max_tokens: 5` and a single `Ping` message, returning true for any status below 400. It deliberately does not reuse `chat`, because `chat` would treat an empty reasoning response as a truncation and retry with roughly 1200 tokens, turning one ping into two upstream inference calls. HTTP 200 already proves credential, model and path.

**`reachable()` — token-free.** Sends `{"model": ...}` only, omitting `messages` on purpose. A valid credential is rejected with 400 ("messages is required") *before* inference starts, while an invalid credential returns 401. The classification is:

| Response | Outcome | Meaning |
| --- | --- | --- |
| 2xx, 400, 422, 429 | `ok` | Credential accepted; request-shape or rate-limit errors do not imply outage. |
| 401, 403 | `auth_error` | Key rejected; retrying will not help. |
| 404, 405 | `unreachable` | Path or endpoint is wrong. |
| 5xx or transport error | `unreachable` | Upstream or network failure; worth retrying. |
| Missing session header | `config_error` | No HTTP call is made. |

This classification drives the retry policy in the runtime: `unreachable` is retried a few times because the cluster sees occasional gateway handshake failures, while `auth_error` is final. It also drives alert interpretation — an auth error means a broken key, not a flaky network, and the metric is labelled accordingly.

## Resolution order

`resolve_provider(db)` decides which config to use:

1. If `LLM_ENABLED` is false, return `None` — every caller then uses deterministic behaviour.
2. Query `llm_configs` for an active row marked as default. If found, use it verbatim, including its headers and timeout.
3. Otherwise fall back to the environment: `LLM_PROVIDER` selects a preset, and `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` override the preset's base URL, model and key.

The database therefore wins over the environment, which is what makes the administrator screen authoritative in a running deployment. Deleting the default row or clearing its flag reverts behaviour to environment configuration on the next request — no restart required, because settings are cached but the database is queried per resolution.

## Presets

`presets.py` ships nine entries: `opencode-go` (default; `https://opencode.ai/inference/go/v1`, `deepseek-v4.1-flash`, session header), `deepseek`, `qwen`, `zhipu`, `openrouter`, `volcano`, `kimi`, `ollama` and `custom`. Each preset only supplies metadata; the API key is always supplied by the operator. An unknown key falls back to the `custom` preset with empty base URL and model, which surfaces as an obvious configuration error rather than silently calling a wrong endpoint.

## Administrator configuration API

`/api/admin/llm-configs` provides list, create, update, delete and a `/{id}/test` endpoint that performs a real `ping`. Only administrators can reach it. Two behaviours deserve attention:

- **Single default.** Setting `is_default` on create or update first clears the flag on every other row, so exactly one default can exist.
- **Secret masking.** Responses never include the plaintext key. `mask_api_key` keeps the first three and last four characters (`sk-****1234`), or collapses very short values to `****`. On update, the incoming key is dropped when it is `None`, an empty string, or equal to the mask currently shown; otherwise the real value is replaced. This is what lets the UI round-trip a form without destroying the stored secret, and the tests pin all three cases.

## How health reaches the API

The runtime probes `resolve_provider(db)` on its schedule and stores the result in Redis; `/api/health` reports the shared value as the `llm` field, and the `compassio_dependency_up{dependency="llm"}` gauge follows it. Because the token-free probe runs every 15 minutes by default and the billed ping every 30 minutes, the health signal is cheap, fresh enough, and shared across pods and workers.

## Failure behaviour

If the provider is unavailable, callers degrade rather than fail: the selector serves the rule-ordered candidate, the conclusion falls back to a template, and the assessment completes. No assessment can be blocked by the model layer.

## Tests

`backend/tests/test_llm_config.py` verifies masking in all outputs, preservation of the stored secret when the mask or an empty value is submitted, and replacement when a new real key arrives. `backend/tests/test_llm_probe.py` verifies that reachability sends no `messages`, maps each status class correctly, avoids HTTP calls on a missing session header, throttles and shares probe results, retries only transient failures, and issues exactly one request per ping.
