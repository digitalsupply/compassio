---
type: workflow
title: Conclusion Generation and Fallbacks
description: How the narrative feedback shown at the end of an assessment is prompted, constrained by deterministic levels, persisted, and replaced with a template when the model is unavailable or unusable.
tags: [llm, conclusion, narrative, fallback, finish]
sources:
  - id: openwiki-source-d04f69ee8813ff01710b6ec0
    resource: repo://backend/app/engine/conclusion.py
  - id: openwiki-source-7859479429310a6d6ec06fce
    resource: repo://backend/app/export_service.py
  - id: openwiki-source-281af3e99c3f4847f04074da
    resource: repo://backend/app/llm/provider.py
  - id: openwiki-source-3604338fc9f6b3cc174041f6
    resource: repo://backend/app/models.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-a742a4e86f688ae312d4c18a
    resource: repo://backend/app/scales/data/dass21.json
  - id: openwiki-source-c052fae739a4f7f9af1d35f1
    resource: repo://backend/app/schemas.py
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T23:26:29.559Z
---

# Conclusion Generation and Fallbacks

Finishing an assessment produces three things: a deterministic score object, a list of risk flags, and a short narrative written for the person who took the test. The narrative is the only part a language model writes. Everything it must not contradict — levels, labels, totals, validity — is computed first and passed in as fixed input.

## Where it runs

`generate_conclusion` is called from the finish endpoint after the answer count has been checked against the scale's item list. Both the scoring pass and the risk evaluation run again at that moment, independent of the incremental evaluation performed on every answer, so the conclusion is always based on the complete response set.

The result is stored on the `results` row as `llm_summary` together with `fallback_used`, and the assessment is marked completed with `completed_at`, `is_valid` and an invalidity reason when the scale has a validity scale that failed. The finish response returns status and validity but not the text; the report endpoint and the report screen read the stored summary.

## Inputs sent to the model

The prompt contains only the score object and the risk flags. It never contains question text or per-item answers, which keeps the privacy surface minimal and the token cost low. The score object already carries deterministic severity: `level`/`level_label` per MHT subscale, `total_level`/`total_label` when the instrument defines total bands, and `factor_bands` for the generic instruments. The prompt instructs the model to stay consistent with those judgements rather than re-deriving severity.

Two prompt families exist:

- **Student scales (MHT, MSSMHS, PHQ-9, GAD-7, DASS-21, SDQ).** A school screening assistant writing 120–200 characters: non-diagnostic phrasing ("the screening result suggests…", "we recommend…"), positive framing, one or two actionable suggestions, a recommendation to contact the school counsellor when risk is elevated, and a closing line that frames the result as a chance to see oneself rather than a label.
- **Teacher reference scale.** A psychological-support assistant writing a 120–200 character self-care note. The instructions forbid the words for "problem", "disorder" and "diagnosis", emphasise self-care, feasible suggestions and help channels, and end with a reminder that this is not an evaluation but an opportunity to look after oneself.

## Severity-aware priority

For student scales the prompt is prefixed with a priority rule derived from the highest severity present:

- If any flag is `critical`, the first sentence must state that there is a risk signal needing immediate attention, tell the student to talk to a trusted teacher, parent or the school psychologist, and offer supportive reassurance. It explicitly forbids opening with "everything is fine" or softening the risk.
- If the highest flag is `high`, the first sentence must raise the area needing attention in a warm but clear way before covering scores and suggestions.
- Otherwise no priority prefix is added.

This ordering exists because a generic, gentle opening could otherwise bury the one sentence that matters most.

## The model call

The request uses temperature 0.6 and `max_tokens` 1200. The larger budget is deliberate: reasoning models spend tokens thinking before writing, and a small budget produces an empty body. The system message constrains the output to one Chinese paragraph with no JSON and no Markdown.

The provider unwraps the response. If the content is a dict, the code accepts `summary` or `conclusion`, otherwise stringifies it. A string of at least 20 characters is accepted as the conclusion. Anything shorter, empty, or raised is treated as a failure. Separately, the provider layer retries once with a larger token budget when a response is cut off by length and the content is empty, which prevents a truncated reasoning pass from being mistaken for "no answer".

## Template fallback

When no provider is configured, or the call fails, times out or returns too little text, the code falls back to a deterministic template and sets `fallback_used = True`. The template selects by scale:

- **Teacher scale:** separate text for `good`, `fair` and the remaining levels, with an extra line about seeking help when risk flags exist, and the same closing self-care sentence.
- **Other student scales:** text for `high`/`moderate_plus`, `subthreshold`/`mild`, and the normal case; when MHT subscales or generic factors are marked `high`, their names are appended to name the areas of concern; when a critical flag exists, one explicit sentence tells the student to take it seriously and seek help.

DASS-21 defines no total band, so the template derives a severity from the worst factor band (`high` before `moderate_plus` before `mild`) instead of defaulting to "normal". This keeps a severe depression or anxiety dimension from producing a reassuring fallback.

Both branches end with the same caring closing line, so the tone does not collapse when the model is unavailable. The fallback is not a degraded error state — it is a complete, safe result.

## Observability and exposure

Each attempt is wrapped in an `llm.conclusion` span with the scale, stage, outcome, fallback flag and duration, records the model label and duration in the LLM histogram, and increments the fallback counter for the `conclusion` stage when applicable. The finish handler additionally increments completion and risk-flag counters.

`fallback_used` is not just telemetry:

- the report payload exposes it, so clients can distinguish generated from templated text;
- the class export appends `（模板生成）` to the conclusion cell when the template was used;
- the report screen renders the summary under "发展性反馈" only when a summary exists.

## Invariants

- Scoring and risk flags are computed before the prompt and are not editable by the model.
- The narrative never becomes a diagnosis, and the teacher branch never uses problem language.
- A critical flag must lead the student narrative.
- The model receives aggregates and flags only, never item content.
- Every finished assessment has a summary: either model-written or templated.

## Tests

`backend/tests/test_flow.py` exercises the full MHT flow through finish and report retrieval with the LLM disabled, which is exactly the template path. `backend/tests/test_adaptive.py` runs full flows for all three scales and asserts that finish succeeds even when no provider is injected.
