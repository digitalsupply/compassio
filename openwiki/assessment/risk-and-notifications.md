---
type: architecture
title: Risk Rules and Admin Notifications
description: How scale-declared risk rules are evaluated on every answer, which severities alert administrators, how teacher self-assessments stay private, and how duplicate notifications are prevented atomically.
tags: [risk, notifications, alerts, privacy, deduplication]
sources:
  - id: openwiki-source-0cd4dce04eed5c01bfa7552e
    resource: repo://backend/app/engine/risk.py
  - id: openwiki-source-3604338fc9f6b3cc174041f6
    resource: repo://backend/app/models.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-31a32f68b95bbedf1c7acc53
    resource: repo://backend/app/routers/notify.py
  - id: openwiki-source-a742a4e86f688ae312d4c18a
    resource: repo://backend/app/scales/data/dass21.json
  - id: openwiki-source-7f1d86b00fa15b66f737b63e
    resource: repo://backend/app/scales/data/mht.json
  - id: openwiki-source-d481305201347721c360f83e
    resource: repo://backend/app/scales/data/phq9.json
  - id: openwiki-source-79f02bc49de68ceeffc69663
    resource: repo://backend/app/scales/data/sdq.json
  - id: openwiki-source-be5fa26ff64902bda0f3f562
    resource: repo://backend/tests/test_new_scales.py
  - id: openwiki-source-09e51b51306bcc3e077e1c3a
    resource: repo://frontend/src/App.vue
  - id: openwiki-source-5cd37ce7418f420df6801103
    resource: repo://frontend/src/components/CriticalBanner.vue
generated: { by: "opencode", at: "2026-10-30T23:47:39.732Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T23:47:39.732Z
---

# Risk Rules and Admin Notifications

Risk detection is a rule engine driven by each scale's JSON, not by the model. Every accepted answer triggers an evaluation; qualifying flags are stored with the result and, for student assessments, raised as administrator notifications. The rules are auditable because they are data: an operator can read exactly which item or score produces which severity and message.

## Rule expression

A rule is `{id, severity, condition, message}` inside the scale's `risk_rules` array. `evaluate_condition` understands seven condition forms:

| Condition | Semantics |
| --- | --- |
| `any_items_equal` | Any listed item has exactly the given value. |
| `any_items_gte` | Any listed item is at or above the given value. |
| `total_score_gte` | The total score is at or above the threshold. |
| `subscale_mean_gte` | Any named factor's mean is at or above the threshold. |
| `subscales_mean_gte_3_count` | At least N factors have a mean of 3 or more. |
| `validity_score_gte` | The validity score is at or above the threshold. |
| `total_mean_lte` | The total mean is at or below the threshold (used for the healthy-direction teacher scale). |
| `factor_score_gte` | Any named generic factor's (possibly multiplied) score is at or above the threshold. |
| `factor_score_lte` | Any named generic factor's score is at or below the threshold, for healthy-direction factors such as SDQ prosocial. |

Anything unrecognised evaluates false, so adding a new condition type requires a code change as well as data.

The shipped rules illustrate the intended shape:

- MHT: item 85 or 97 answered "yes" is `critical` (suicidal ideation); total score ≥ 65 is `high`; validity score ≥ 7 is `info` (response likely masked).
- MSSMHS: item 30 at level 3 or above is `critical`; depression mean ≥ 3.5 is `high`; three or more factors at 3+ is `high`.
- PHQ-9: item 9 at 1 or more is `critical`; total ≥ 15 is `high`; total ≥ 10 is `info`.
- GAD-7: total ≥ 15 is `high`; total ≥ 10 is `info`.
- DASS-21: depression standard score ≥ 21, anxiety ≥ 15 and stress ≥ 26 are all `high`; there is no critical rule because the instrument has no suicidality item.
- SDQ: total difficulties ≥ 18 is `high`, ≥ 15 is `info`, and prosocial ≤ 4 is `info`.
- Teacher reference: a total mean at or below 3.0 produces a single `self_care_hint`.

`evaluate_risks` returns a list of `{rule_id, severity, message}`. It does not itself decide who gets told.

## Per-answer evaluation versus finish-time evaluation

Two evaluation points exist, and they are not interchangeable:

- **On every answer**, after the response upsert is committed and the relationships refreshed, the handler re-scores and re-evaluates, then raises notifications for qualifying flags.
- **At finish**, the handler re-scores and re-evaluates again, storing the final flag list on the result row rather than creating new notifications.

The per-answer pass is what makes early warning possible: a critical item answered mid-assessment alerts the school immediately rather than at completion. Because some rules depend on aggregates that grow as answers accumulate, a threshold rule can start firing partway through; deduplication ensures the administrator still receives one notification per distinct message.

## Who gets notified

`should_notify_admin` is the entire policy:

- `teacher_ref` never notifies anyone, regardless of severity — teacher self-assessments are private to the teacher.
- Only `high` and `critical` severities notify.
- `info` and `self_care_hint` flags are stored on the result and shown in the owner's report but are never sent to administrators.

Notification rows are always addressed to `recipient_role = school_admin`, so the inbox is a school-level queue rather than a per-user one.

## Notification content and privacy

The body is composed as:

> 学生 {real_name}（班级：{class_name or '-'}）在量表 {scale_name} 命中规则：{message}

`scale_name` is the instrument's display name (for example "患者健康问卷抑郁量表（PHQ-9）"), looked up from the scale definition; the raw scale id is only a fallback when the definition is missing. This matters now that the catalogue has seven instruments — an administrator reading "phq9" or "dass21" would have to decode an identifier, while the display name is immediately actionable.

The title is `{SEVERITY} 预警`, and `ref_student_id` links back to the student. What is **not** included is as important as what is: no question text, no individual answer values, no full score dump, and no narrative conclusion. The administrator learns which student, which instrument and which rule fired, which is the minimum needed to act, while the item-level answers stay in the assessment record.

Unknown severities are mapped to `info` when a row is constructed, which is defensive rather than reachable through `should_notify_admin`.

## Atomic deduplication

Duplicate notifications were historically possible because the code read, found nothing, then inserted — a race under multiple workers. The fix moves correctness into the database: a unique index over `(recipient_role, ref_student_id, title, body)` plus an upsert.

`_maybe_create_notification` builds the row and selects an insert dialect:

- PostgreSQL: `INSERT ... ON CONFLICT DO NOTHING` on the dedup columns.
- SQLite (tests): the same behaviour through the SQLite dialect.
- Other dialects: a plain insert, which may raise on duplicates.

Including `ref_student_id` in the key means the same rule text for two different students produces two notifications, while the same student re-triggering the same rule produces one. The index is created by `create_all` on new databases and by a light migration on existing ones, so both paths agree on the index name and columns.

## Administrator inbox

The notification router is administrator-only:

- `GET /api/notify/list` optionally filters by unread state and returns newest first;
- `POST /api/notify/{id}/read` marks one as read;
- `GET /api/notify/unread-count` reports the current unread total.

The unread count is computed by loading matching rows and taking their length rather than issuing a `COUNT`, which is acceptable at school scale but worth knowing if the inbox ever grows substantially.

On the client, the notification store polls the unread count and the `CriticalBanner` rendered for administrators highlights the first unread critical notification across the top of the application shell.

## Invariants

- Risk evaluation never depends on the LLM.
- Teacher-scale flags never produce administrator notifications.
- Only `high` and `critical` severities alert; everything else is report-only.
- Notification bodies contain identity, the instrument's display name and the rule message, never item content.
- Duplicate suppression is guaranteed by a database constraint, not by application ordering.

## Tests

`backend/tests/test_risk.py` verifies the MHT critical item, the MSSMHS critical item, the absence of a notification for the teacher scale, and the MHT invalidity info flag. `backend/tests/test_notifications_dedup.py` verifies that repeated identical flags produce one row, distinct flags produce two, and a direct duplicate insert violates the unique index.
