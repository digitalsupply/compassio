---
type: reference
title: Instrument Catalogue
description: Every scale Compassio supports, with audience, length, response format, scoring model, cutoffs, risk rules, licensing and validation limits.
tags: [scales, instruments, catalogue, licensing, audience]
sources:
  - id: openwiki-source-8e95114113d07d5d3f356b6e
    resource: repo://backend/app/engine/scoring.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-78c173bed6aa251b31b284f7
    resource: repo://backend/app/routers/scales.py
  - id: openwiki-source-f85e6b1c8e29db635ac10fa5
    resource: repo://backend/app/scales/__init__.py
  - id: openwiki-source-a742a4e86f688ae312d4c18a
    resource: repo://backend/app/scales/data/dass21.json
  - id: openwiki-source-4ed6febb1406caeeb8817c4d
    resource: repo://backend/app/scales/data/gad7.json
  - id: openwiki-source-7f1d86b00fa15b66f737b63e
    resource: repo://backend/app/scales/data/mht.json
  - id: openwiki-source-c57461f65e61a0318860aeef
    resource: repo://backend/app/scales/data/mssmhs.json
  - id: openwiki-source-d481305201347721c360f83e
    resource: repo://backend/app/scales/data/phq9.json
  - id: openwiki-source-79f02bc49de68ceeffc69663
    resource: repo://backend/app/scales/data/sdq.json
  - id: openwiki-source-260dc3a28ebed5a7281bf123
    resource: repo://backend/app/scales/data/teacher_ref.json
  - id: openwiki-source-7727cd5d3980182d9c6883ff
    resource: repo://backend/app/scales/service.py
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Instrument Catalogue

<!-- openwiki: broken internal link [/openwiki/assessment/scoring-engine.md] link "/openwiki/assessment/scoring-engine.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
Compassio ships seven instruments. Each is a JSON document under `backend/app/scales/data/` that declares its audience, items, subscales, scoring and risk rules; startup seeds any missing scale, and administrators can hot-swap a payload without a code change. This page is the comparison table; the [scoring engine](/openwiki/assessment/scoring-engine.md) explains how each model is evaluated.

## At a glance

| Scale id | Instrument | Audience | Items | Response | Scoring model |
| --- | --- | --- | --- | --- | --- |
| `mht` | 心理健康诊断测验 (MHT) | 小学四年级–高中 | 100 | 是 / 不是 | Dedicated: dimension sums + validity scale + total bands |
| `mssmhs` | 中国中学生心理健康量表 (MSSMHS) | 初中–高中 | 60 | 1–5 | Dedicated: ten factor means + overall mean |
| `sdq` | 长处和困难问卷（学生自评） | 初中–高中 | 25 | 0–2 | Generic: five factor sums, total difficulties excludes prosocial |
| `dass21` | 抑郁-焦虑-压力量表简版 | 高中–大学 | 21 | 0–3 | Generic: three factor sums ×2 (standard score) |
| `phq9` | 患者健康问卷抑郁量表 | 初中–高中–大学 | 9 | 0–3 | Generic: one factor sum, total bands |
| `gad7` | 广泛性焦虑障碍量表 | 初中–高中–大学 | 7 | 0–3 | Generic: one factor sum, total bands |
| `teacher_ref` | 教师心理健康评价量表（参考版） | 教师 | 60 | 1–6 | Dedicated: reverse scoring, factor means, healthy-when-high |

Audience values are grade keys: `primary_g4`, `junior`, `senior`, `college`, or `teacher`. Eligibility is decided from this array, so the list a student sees is exactly the instruments that declare their grade level.

## Student screening instruments

### MHT

- **Structure.** 100 yes/no items across eight content scales (learning anxiety, social anxiety, loneliness, self-blame, allergy, somatic symptoms, phobia, impulse) plus a ten-item validity (lie) scale.
- **Scoring.** Yes = 1, no = 0. Validity score ≥ 7 invalidates the attempt. Total score excludes validity items, maximum 90: ≤55 normal, 56–64 subthreshold, ≥65 high. Each subscale is graded ≤3 normal, 4–7 mild, ≥8 high, and a subscale at 8+ is recorded as a concern.
- **Risk rules.** Items 85 or 97 positive → `critical` (suicidal ideation); total ≥65 → `high`; validity ≥7 → `info`.
- **Use.** The broadest K12 instrument in the system and the only one with a built-in response-validity check. Its length also makes it the main beneficiary of checkpoint-based LLM selection.

### MSSMHS

- **Structure.** 60 items on a 1–5 severity scale across ten six-item factors (obsessive-compulsive, paranoid, hostility, interpersonal sensitivity, depression, anxiety, study pressure, maladaptation, emotional instability, psychological imbalance).
- **Scoring.** Factor mean = sum ÷ 6; below 2 normal, 2–2.99 mild, 3+ moderate-or-above. Overall level is normal only when the mean across all 60 items is below 2.
- **Risk rules.** Item 30 at 3+ → `critical`; depression factor ≥3.5 → `high`; three or more factors at 3+ → `high`.
- **Use.** The standard middle-school companion to MHT, with finer dimension detail and no validity scale.

### SDQ (student self-report)

- **Structure.** 25 items on a three-point scale (not true / somewhat true / certainly true) across emotional symptoms, conduct problems, hyperactivity/inattention, peer relationship problems and prosocial behaviour. Five items (7, 11, 14, 21, 25) are reverse-scored.
- **Scoring.** Each difficulty factor is a sum of five items (0–10): emotional 0–5 normal / 6 borderline / 7+ abnormal; conduct and peer 0–3 / 4 / 5+; hyperactivity 0–5 / 6 / 7+. Prosocial runs the other way: 6–10 normal, 5 borderline, 0–4 abnormal. Total difficulties sums only the four difficulty factors (0–40): ≤14 normal, 15–17 borderline, ≥18 abnormal.
- **Risk rules.** Total ≥18 → `high`; total ≥15 → `info`; prosocial ≤4 → `info`.
- **Use.** Strengths-and-difficulties framing rather than pure symptom counting, and the only instrument with a positive-behaviour dimension.

### DASS-21

- **Structure.** 21 items on a four-point scale across depression, anxiety and stress (seven items each).
- **Scoring.** Raw factor sum (0–21) is doubled to the published standard score (0–42). Cutoffs are applied to the standard score: depression 0–9 / 10–13 / 14–20 / 21–27 / 28+; anxiety 0–7 / 8–9 / 10–14 / 15–19 / 20+; stress 0–14 / 15–18 / 19–25 / 26–33 / 34+. There is no total band.
- **Risk rules.** Depression standard score ≥21 → `high`; anxiety ≥15 → `high`; stress ≥26 → `high`.
- **Use.** Separates anxiety from depression from general stress, at the cost of requiring high-school reading level. Because it has no total severity, reports and exports show per-dimension ratings.

### PHQ-9

- **Structure.** Nine items on a four-point frequency scale over the past two weeks.
- **Scoring.** Sum 0–27: ≤4 none/minimal, 5–9 mild, 10–14 moderate, 15–19 moderately severe, ≥20 severe.
- **Risk rules.** Item 9 at 1+ → `critical` (self-harm/suicidal thoughts); total ≥15 → `high`; total ≥10 → `info`.
- **Use.** The shortest depression screen in the catalogue and the one most likely to be used as a quick universal check. Item 9 is the only PHQ rule that pages the school.

### GAD-7

- **Structure.** Seven items on the same four-point frequency scale and two-week window.
- **Scoring.** Sum 0–21: ≤4 none/minimal, 5–9 mild, 10–14 moderate, ≥15 severe.
- **Risk rules.** Total ≥15 → `high`; total ≥10 → `info`.
- **Use.** Pairs naturally with PHQ-9; the two together take under two minutes.

## Teacher instrument

`teacher_ref` is a 60-item, six-point self-assessment across self, social, work and life. Twenty-eight items are reverse-keyed (`7 - raw`), factor and total bands run in the healthy direction (≥4.5 good, ≥3.5 fair, otherwise low), and scores are never shown to administrators or included in class reports and exports.

The JSON declares `is_reference: true` and states that the item set was built by following a published structure rather than reproducing the validated original; reliability and validity were not established. Results are for developmental self-awareness only and must not be used for diagnosis, appraisal or evaluation. Replacing the payload with the official instrument requires no code change.

## Licensing and validation

| Instrument | Licensing | Notes |
| --- | --- | --- |
| MHT | Copyrighted instrument (Zhou Bucheng); the repository includes a Chinese item set for internal use | Confirm permission for any commercial distribution |
| MSSMHS | Published Chinese scale (Wang Jisheng) | Confirm permission for redistribution |
| PHQ-9 / GAD-7 | Free to use, no permission required | Standard Chinese wording; still have a school psychologist verify item text |
| SDQ | Free for non-commercial use (Youthinmind) | Commercial deployment needs a licence |
| DASS-21 | Free for non-commercial use | Commercial deployment needs author confirmation |
| teacher_ref | Self-built reference version | Not a validated instrument; replacement recommended |

None of these instruments is diagnostic. Scores and labels are screening signals, every report says so, and the model is explicitly forbidden from overriding the deterministic severity.

## Adding another instrument

1. Add a JSON file with `id`, `name`, `audience`, `options`, `items`, `subscales`, `scoring`, `risk_rules` and sources/licensing notes.
2. Use `"scoring": {"method": "generic", ...}` if the instrument is a banded sum or mean; a genuinely different scoring model needs a new branch in `score_assessment` and tests.
3. Restart the backend (or let the next deployment restart it) so the missing scale id is seeded; alternatively an administrator can call `POST /api/admin/scales/sync` or click 同步内置题目库 after the new image is running. Existing assessments are untouched.
4. The scale appears automatically in the student list, administrator scale page, class-report scope selector and teacher dropdown, because those read the catalogue rather than a hard-coded list.

Adding a scale whose audience introduces a new grade level is the one case that needs code: the grade enum, import inference and frontend labels must learn it.
