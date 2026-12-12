---
type: architecture
title: Deterministic Scoring Engine
description: The pure, JSON-driven scoring rules for MHT, MSSMHS and the teacher reference scale, including validity, bands, factor means and reverse scoring, and why the model never computes a score.
tags: [scoring, engine, psychometrics, determinism, scales]
sources:
  - id: openwiki-source-8e95114113d07d5d3f356b6e
    resource: repo://backend/app/engine/scoring.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-78c173bed6aa251b31b284f7
    resource: repo://backend/app/routers/scales.py
  - id: openwiki-source-a742a4e86f688ae312d4c18a
    resource: repo://backend/app/scales/data/dass21.json
  - id: openwiki-source-7f1d86b00fa15b66f737b63e
    resource: repo://backend/app/scales/data/mht.json
  - id: openwiki-source-c57461f65e61a0318860aeef
    resource: repo://backend/app/scales/data/mssmhs.json
  - id: openwiki-source-79f02bc49de68ceeffc69663
    resource: repo://backend/app/scales/data/sdq.json
  - id: openwiki-source-260dc3a28ebed5a7281bf123
    resource: repo://backend/app/scales/data/teacher_ref.json
  - id: openwiki-source-ce504d490dc397e31192a3bd
    resource: repo://backend/tests/test_scoring.py
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Deterministic Scoring Engine

Scoring is the one part of the assessment pipeline that must never vary. It is a pure function of the scale definition and the answer map: no model call, no randomness, no I/O. `score_assessment` dispatches to a dedicated implementation for MHT, MSSMHS and the teacher reference scale, and to a JSON-driven generic scorer for instruments that declare `scoring.method = "generic"`. Every path reads its cutoffs and bands from the scale JSON rather than hard-coding thresholds.

This separation is the backbone of the product's safety posture: the model may phrase a conclusion, but it can never decide that a score is normal or that a result is valid.

## The shared contract

Every score function receives the scale payload and a mapping of `item_id -> value`, and returns a JSON-serialisable dict that downstream code treats as authoritative. Three properties are common:

- Missing answers count as zero (or one, for the teacher scale), which keeps partial scoring defined during an in-progress assessment.
- Bands and levels are selected from the JSON arrays in order, so editing the JSON changes future behaviour without a code change.
- Rounding is fixed at two decimals for every mean, so reports, exports and prompts all display identical numbers.

`score_assessment` raises `ValueError` for an unknown scale id. Hot-swapping a scale therefore works for an existing id whose payload keeps the same structural keys; introducing a genuinely new instrument still requires a scoring branch.

## MHT

MHT is a 100-item binary instrument: `1` means "yes", `0` means "no".

- **Validity scale.** Ten lie-scale items (82, 84, …, 100) are summed. A validity score of 7 or more marks the assessment invalid, and the scale's note explains that the response may be masking. The boundary is inclusive and pinned by tests: 6 is valid, 7 is invalid.
- **Total score.** All non-validity items are summed, giving a maximum of 90. Bands are `≤55` normal, `56–64` subthreshold, and `65+` high, each with a label that the report and prompt display.
- **Subscales.** Eight dimensions (learning anxiety, social anxiety, loneliness, self-blame, allergy, somatic symptoms, phobia, impulse) are summed. Each carries `low_cutoff = 3` and `high_cutoff = 8`, producing three levels: `≤3` normal ("no obvious tendency"), `4–7` mild ("some distress"), and `≥8` high ("obvious tendency"). A subscale at or above its high cutoff is also copied into `subscale_concerns`, which is what the fallback conclusion and the export use to name areas of concern.

The impulse subscale is interleaved with the validity items (81, 83, 85, …), which is why validity membership, not subscale membership, decides whether an item contributes to the total.

## MSSMHS

MSSMHS is a 60-item, five-point instrument (`1` no problem through `5` severe) across ten six-item factors.

- **Factor score.** Sum divided by item count, rounded to two decimals.
- **Factor band.** Using the scale's bands: a mean below 1.99 is normal, below 2.99 is mild, otherwise moderate-or-above. Because the comparison is strict-less-than against the upper bound, a mean of exactly 2.0 lands in mild and exactly 3.0 lands in moderate, matching the documented "≥2 mild, ≥3 moderate".
- **Overall level.** The total mean is the sum of all item values divided by 60; below 2.0 is normal, otherwise `overall_issue`.

The returned object carries both raw sums and means, plus a per-factor band map, so a report can show numeric detail without recomputing.

## Teacher reference scale

The teacher instrument is explicitly a reference version, not a validated original; the JSON states that it was built by following the published structure (four subscales, six-point response) and that reliability and validity were not psychometrically established. Its results are for developmental self-awareness only and must not be used for diagnosis, appraisal or evaluation.

Mechanically it differs from the student scales in three ways:

- **Direction.** Higher scores are healthier (`score_high_is_healthy`). Risk logic is inverted accordingly.
- **Reverse items.** Twenty-eight of the sixty items are reverse-keyed; their contribution is `7 - raw`, so raw 1 becomes 6.
- **Bands.** Factor and total bands are selected by a `min` threshold: `≥4.5` good, `≥3.5` fair, otherwise low. The total mean divides by all 60 items.

The scoring output includes `direction`, `total_sum`, `total_mean`, `total_level`, `total_label` and the factor maps. The teacher prompt and template are the only consumers that receive `total_level` without a "problem" framing.

## Generic instruments

PHQ-9, GAD-7, DASS-21 and SDQ use `score_generic`, which reads the whole scoring contract from JSON:

- **Factor values.** Each subscale sums its items, honouring `reverse` as `(min + max) - raw`; unanswered items contribute the scale minimum rather than a reverse-inflated maximum, so partial scores stay monotone.
- **Factor output.** `sum`, `mean` (two decimals), `item_count`, and a `score` equal to `sum × multiplier`. DASS-21 sets `multiplier: 2`, so its factor score is the published 0–42 standard score while the mean stays on the 0–3 response scale.
- **Factor bands.** Chosen by `max` for `score_high_is_worse`, or by `min` for `score_high_is_healthy` (SDQ prosocial). A factor can override the scale's direction.
- **Total.** `aggregate: "sum"` emits `total_score`; `"mean"` emits only `total_mean`. `total.subscales` restricts which factors contribute — SDQ's total difficulties sums only the four difficulty factors and excludes prosocial.
- **Total bands.** Applied to the sum or mean depending on the aggregate. DASS-21 deliberately declares none, so its result has no `total_level` and severity is read per dimension.

<!-- openwiki: broken internal link [/openwiki/assessment/instruments.md] link "/openwiki/assessment/instruments.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
Concrete cutoffs live in the scale files and are summarised in the [instrument catalogue](/openwiki/assessment/instruments.md). The important contract is that adding a banded instrument does not require touching scoring code.

## Determinism as a product guarantee

Three behaviours depend on scores being computed here and only here:

1. **Analysis and reporting.** The report screen, the class statistics and the xlsx/csv export all read the stored score object or recompute with these functions; none of them derives a level independently.
<!-- openwiki: broken internal link [/openwiki/assessment/conclusion-generation.md] link "/openwiki/assessment/conclusion-generation.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
2. **Prompt anchoring.** The [conclusion prompt](/openwiki/assessment/conclusion-generation.md) receives the computed `level` and `level_label` and is instructed not to change severity. The fallback template uses the same labels.
<!-- openwiki: broken internal link [/openwiki/assessment/risk-and-notifications.md] link "/openwiki/assessment/risk-and-notifications.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
3. **Risk evaluation.** [Risk rules](/openwiki/assessment/risk-and-notifications.md) consume the score object for aggregate conditions such as total score, factor mean and validity score.

Consequently, the same answers always produce the same score, the same band, the same risk flags and the same fallback text. Only the narrative wording can differ when a model is involved.

## Admin hot-swap

Administrators can replace a scale payload through `POST /api/admin/scales/{scale_id}/reload`. The upload must be valid JSON and its `id` must match the path, but the payload is otherwise trusted: items, subscale membership, cutoffs, bands, risk rules and instructional text all come from the file. Existing assessments keep the scores computed when they were finished, because results are stored rather than recomputed on read.

This is how the teacher scale can be replaced when the original items become available, and how the project documents a "no code change" path for scale updates — as long as the structural keys the scorer reads stay intact.

## Tests

`backend/tests/test_scoring.py` pins the important boundaries: all-yes MHT is invalid with a total of 90; validity flips between 6 and 7; total bands at 55, 56 and 65; subscale concern at 8; subscale levels at 3, 4, 7 and 8; MSSMHS all-five yields `overall_issue` with every factor at moderate-or-above; factor boundary at exactly 2.0 and 3.0; teacher reverse scoring (`8 × 4 + 7 × 6` for the self factor); and teacher total bands at 6.0, 4.0 and the low band.

`backend/tests/test_new_scales.py` covers the generic path: PHQ-9 and GAD-7 boundary totals, DASS-21 multiplier and per-dimension bands, SDQ reverse scoring and the exclusion of prosocial from total difficulties, and the new risk rules.
