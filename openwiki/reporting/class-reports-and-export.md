---
type: workflow
title: Class Reporting and Result Export
description: How assessment results become class-level statistics and downloadable files for administrators and homeroom teachers, including counting semantics, attempt selection, and the exclusions that keep teacher data out.
tags: [reporting, export, statistics, privacy, xlsx]
sources:
  - id: openwiki-source-7859479429310a6d6ec06fce
    resource: repo://backend/app/export_service.py
  - id: openwiki-source-4d858c631a1be9e249af2b15
    resource: repo://backend/app/routers/report.py
  - id: openwiki-source-00ba63d5d73bd64e6088fc79
    resource: repo://backend/app/routers/teacher.py
  - id: openwiki-source-d53121d85439ccdcedef8671
    resource: repo://backend/tests/test_export.py
  - id: openwiki-source-be5fa26ff64902bda0f3f562
    resource: repo://backend/tests/test_new_scales.py
  - id: openwiki-source-3add1bcf089129a990f5d269
    resource: repo://frontend/src/views/admin/AdminClassReports.vue
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T23:26:29.559Z
---

# Class Reporting and Result Export

Two audiences consume aggregate results: school administrators, who see every class but only student data, and homeroom teachers, who see only their own class. Both read from the same export builder, so a class's numbers and its spreadsheet always agree.

## Endpoint surface

| Method and path | Role | Purpose |
| --- | --- | --- |
| `GET /api/admin/reports/classes?scale_id=` | admin | Per-class totals, completion rate, dimension means, risk counts. |
| `GET /api/admin/reports/export?class_id=&scale_id=&format=` | admin | Download a class's results as xlsx or csv. |
| `GET /api/teacher/class-summary?scale_id=` | teacher | Own class totals and completion. |
| `GET /api/teacher/class-results?scale_id=` | teacher | Own class students' latest completed results as JSON. |
| `GET /api/teacher/class-export?scale_id=&format=&class_id=` | teacher | Download own class results; any other class is 403. |

The teacher endpoints also answer on the legacy alias `/api/teacher/class-students-results`. The old manual distribution endpoints (admin `POST /dispatch` and a distributed-only teacher listing) no longer exist; visibility is automatic.

## Counting semantics

Class statistics are defined by the selected scale scope, and the valid scopes are discovered from the catalogue rather than hard-coded:

- any enabled scale whose audience is not `teacher` — that instrument only;
- `all` (default) — every student scale combined, where a student counts as completed if any in-scope instrument is finished;
- anything else, including the teacher self-assessment, is a 400.

For each class, the report computes:

- `total` = number of users with the student role and that `class_id`;
- `completed` = distinct students with at least one completed assessment in scope (multiple attempts still count once);
- `pending` = `max(total - completed, 0)`;
- `completion_rate` = completed divided by total, rounded to two decimals, or zero for an empty class.

Dimension aggregation walks each completed assessment's stored scores. MHT contributes subscale `score` values; MSSMHS contributes factor `mean` values; both are averaged per key across the class. Assessments marked invalid are skipped entirely — they contribute neither dimension values nor risk counts, because a deliberately masked response should not move class averages. Risk counts tally `risk_flags` by severity.

The tests pin the subtle case: with one student's MSSMHS complete, one MHT in progress and two untouched, MHT reports 0 completed / 3 pending, MSSMHS reports 1 / 2, and `all` reports 1 / 2. The same scope drives export, so a class showing zero MHT completions exports zero completed MHT rows.

## Teacher scope

Teacher endpoints first resolve the caller's class: the class whose `head_teacher_id` equals the teacher, falling back to the teacher's own `class_id` when `is_homeroom` is set. A teacher with no such class receives 403 rather than an empty list, which makes the permission problem explicit. Any explicit `class_id` on export must equal the resolved class, otherwise 403.

`class-results` returns, per student, the most recent completed assessment for the requested scale (by completion time, then start time). It includes the student's name, username, gender, class, scale name, attempt number, validity flag, scores, risk flags, summary and the fallback indicator. Attempt numbers are computed across every attempt for that scale, including in-progress ones, so a second attempt is labelled consistently with the student's own history.

## Export construction

`build_class_export` selects all students in the class regardless of completion, then gathers their assessments for the requested scale. It numbers attempts per student by chronological order and keeps the latest **completed** attempt per student, so a newer in-progress retake does not replace the finished result.

Every student appears in the file. A student with no completed attempt gets a row with identity fields (name, class, gender), status `未完成`, the scale name, and empty values for all assessment columns — including the LLM conclusion. This matches the UI's "N students still pending" message rather than hiding them.

Column order is:

1. Common: 姓名, 班级, 性别, 状态, 量表, 第几次, 有效性(效度).
2. Scale-specific:
   - MHT: 总分, 评级.
   - MSSMHS: 总均分, then each of the ten factor means, then 评级.
   - Generic sum scales (PHQ-9, GAD-7, SDQ): 总分, then factor means when there is more than one factor (SDQ's five), then 评级.
   - Generic mean scale (DASS-21): 总均分, then the three factor means, then 评级 — filled with 见各维度 because DASS has no total severity.
3. 预警级别 (highest severity or 无), LLM 测评结论, 完成时间.

Validity renders as `有效（效度N）` for MHT when a validity score exists, and plain `有效`/`无效` otherwise. The conclusion cell carries the stored summary and appends `（模板生成）` when the fallback was used. Severity maps to 严重 / 高度关注 / 提示, choosing the highest present.

Rendering differs only in packaging: xlsx builds a workbook with a bold header and column widths derived from the widest cell, while csv writes a UTF-8 BOM so Excel opens Chinese text correctly. The download filename is RFC 5987-encoded and includes the class name, scale and format.

## Privacy guarantees

Three independent mechanisms keep teacher data out:

1. Class reports select users with the student role, so a teacher account in the same class is never counted.
2. `get_scale_payload` rejects any scale whose audience contains `teacher`, and the class-report scope validator only accepts scales with a student audience. This replaces the old MHT/MSSMHS allow-list and covers every new instrument automatically.
3. The teacher results endpoints filter by student role and student ids within the resolved class, and their `/scales` endpoint lists student instruments only.

The tests verify that a completed teacher assessment in the same class does not appear in an administrator export, that a teacher cannot export another class, and that a teacher cannot call the administrator export endpoint at all.

## UI alignment

The administrator class-report screen treats the scale selector as a single source of truth for both statistics and export, displays the current scope in text, and disables export while `all` is selected because a merged scope has no single file format. Its options come from the administrator scale catalogue, with the teacher instrument filtered out. The teacher screen loads its options from `/api/teacher/scales` and shows a dedicated 403 message when the caller is not a homeroom teacher.

## Invariants

- Completed counts distinct students, not attempts.
- Pending is never negative and always equals total minus completed.
- Invalid results do not affect class dimension averages or risk counts.
- Export always includes pending students and never includes teachers.
- Statistics and export use the same scale scope, so counts match the file.

## Tests

`backend/tests/test_export.py` covers pending counts, administrator export including pending rows and excluding teacher data, the LLM conclusion column and fallback marker, teacher export scope and forbidden cross-class access, attempt numbering, scale-scope alignment between statistics and export, and the student's own information in `my-results`.
