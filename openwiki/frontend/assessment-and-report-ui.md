---
type: "Reference"
title: "Assessment and Report Screens"
openwiki_generated: true
sources:
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-8bbfbedac7f2e96af8e7d2db
    resource: repo://frontend/src/components/ReportCard.vue
  - id: openwiki-source-3add1bcf089129a990f5d269
    resource: repo://frontend/src/views/admin/AdminClassReports.vue
  - id: openwiki-source-15da43bf4ba35ffef47c267c
    resource: repo://frontend/src/views/admin/AdminScales.vue
  - id: openwiki-source-0ba52a2cb5583392d9fd84b5
    resource: repo://frontend/src/views/student/StudentAssess.vue
  - id: openwiki-source-164f6eb96e5c4dfe90014935
    resource: repo://frontend/src/views/student/StudentHome.vue
  - id: openwiki-source-92189c356ff0e938a858f6db
    resource: repo://frontend/src/views/student/StudentReports.vue
  - id: openwiki-source-3116391cf3d7e336a5c45317
    resource: repo://frontend/src/views/teacher/TeacherAssess.vue
  - id: openwiki-source-a36fe470558b9d9a6f7976e3
    resource: repo://frontend/src/views/teacher/TeacherClassResults.vue
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---


# Assessment and Report Screens

Two screens run the question loop and three screens render results. The student assessment screen is a self-contained implementation with the richest feedback; the teacher assessment screen reuses a shared `AssessRun` component with the same round-trip logic but fewer notices. Both feed the same `ReportCard` renderer, which turns a stored result into a radar chart, a dimension table, risk badges and narrative text.

## How each role sees the catalogue

The pages that choose a scale read the catalogue instead of a fixed list, but each role gets a different surface:

- **Student home.** Calls the assessment scale endpoint, which already filters by grade-level audience, so a junior student sees MHT, MSSMHS, SDQ, PHQ-9 and GAD-7 while a college student sees PHQ-9, GAD-7 and DASS-21. The page explains that scales are matched by grade and tags each as 综合筛查 (50+ items) or 专项筛查 (shorter), alongside the completed/in-progress badges and the resume card.
- **Teacher 我的测评.** The same endpoint returns only instruments whose audience contains `teacher`, which is the teacher self-assessment. The page states this explicitly and points teachers to 本班学生结果 for student scales, so an empty student list is self-explanatory rather than a bug.
- **Teacher 本班学生结果.** Loads `/api/teacher/scales` (student instruments only) and uses the selection to drive the summary, result list, report card and export.
- **Administrator 题目库.** Lists every scale with its display name, role tag (学生/教师), applicable grade levels, version and item count, plus the per-scale JSON replacement control and a 同步内置题目库 action that inserts any bundled scale missing from the database. New instruments are visible, repairable and hot-swappable without a frontend change.
- **Administrator 班级报告.** Builds its scope options from the administrator scale list, excluding the teacher instrument, and disables export for the merged `all` scope.

## Starting or resuming an assessment

The student home screen lists every scale the API returns for that user, each with an instruction, item count and response-type label, plus `completed` / `in_progress` tags derived from the server's attempt statistics. Starting follows three ordered rules:

1. If the scale is already completed, show a notice and do not start another attempt.
2. If an attempt is in progress, start again — the backend reuses the existing assessment rather than creating a duplicate — and tell the student they are continuing.
3. If another scale was already completed, ask for confirmation before starting a second instrument.

Before navigating, the screen writes `{id, scale_id}` to `compassio_current_assessment` in local storage and passes `scale_id` as a query parameter. The home page also renders a dedicated "resume" card from that key, and logout clears it.

## The question loop

`GET /assess/{id}/next` is fetched on mount, so reloading the browser resumes rather than restarts. Each answer posts `{item_id, value}` and then fetches the next item. Answer options come from the scale metadata returned by the API, so MHT shows two buttons, MSSMHS five, PHQ-9/GAD-7 four and SDQ three without any frontend branching. The home screen maps response types (`binary`, `likert3`, `likert4`, `likert4_freq`, `likert5`, `likert6`) to short Chinese labels and falls back to "逐题作答" for unknown values.

Progress is rendered from the response's `progress.answered` and `progress.total` fields, not from local counters, so a resumed attempt immediately shows the true position.

When the response reports `finished: true`, the screen posts to `/finish` itself and shows a completion dialog whose action navigates to the reports page. The teacher screen instead emits `done` and its parent routes to the teacher reports page.

## Feedback tied to latency and source

Three behaviours map directly to backend fields:

| UI behaviour | Trigger |
| --- | --- |
| "Considering the next question" hint | The `/next` request is still pending after 400 ms, so cache hits stay silent. |
| Transition bubble for 2.5 s | `transition` is non-empty in the response. |
| "Order slightly adjusted" notice for 2.5 s | `source === 'llm_fusion'`. |

The two timers are cleared on unmount, and the notice is dismissed when the student answers, so neither element lingers across questions. The teacher screen's shared component shows the transition bubble but not the fusion notice or slow-request hint.

## Reports list and selection

The student reports screen loads `/assess/my-results`, which returns all attempts plus a `student` brief. It sorts by creation time descending, labels each entry with its attempt number and timestamp, and marks in-progress entries. Selection works from the `?id=` query when present, otherwise defaults to the most recent completed attempt; clicking an in-progress entry navigates back into the assessment instead of opening a report.

The header of the detail pane prints a single line built from the `student` payload — name, class, gender and username — so a printed report identifies its owner. `onErrorCaptured` converts any child render failure into a friendly "report failed to load" result with a retry action rather than a blank page.

Teacher report screens reuse the same `ReportCard` component, and the teacher class-results screen embeds it for an individual student. That screen's scale selector is no longer a fixed MHT/MSSMHS pair: it loads `/api/teacher/scales` and renders whatever student instruments the catalogue exposes, then drives the summary, list and export from the selected id. The administrator class-report screen does the same with the administrator scale list, filtering out the teacher instrument and disabling export while the merged `all` scope is selected.

## ReportCard rendering

The renderer derives its data from the stored score object, which differs by scale:

- MHT stores `scores.subscales[key] = {name, score, level, level_label, ...}`; the card plots `score`.
- MSSMHS and the teacher scale store `scores.factors[key] = {name, sum, mean, ...}`; the card plots `mean`.

This branching is why one component can visualise every instrument without scale-specific code. Dimensions feed an ECharts radar whose axis maximum is the largest observed value (minimum 1), and a table lists the same values. Where the backend provides `level_label` or a factor band, the table adds a tag coloured danger/warning/info for `high`/`mild`/other.

After the instrument expansion, the radar is only drawn when there are **at least three** dimensions. PHQ-9 and GAD-7 expose a single factor, so a one-axis radar would be meaningless; those reports render the dimension table full-width instead. DASS-21 (three factors) and SDQ (five) still get a radar.

The summary line concatenates whatever exists among `total_score`, `total_mean`, `total_label`/`band`, and `validity_score`, joined with separators, with a fallback sentence when none are present.

Three conditionals shape what the reader sees:

- `is_valid === false` renders a warning alert that the responses showed a high validity score and the result is for reference only.
- `report.risk_flags` renders a "关注提示" block with severity tags (critical → danger, high → warning, other → info) and the rule messages.
- `report.llm_summary` renders under "发展性反馈"; when absent the section is omitted.

An empty dimension list is handled explicitly: the chart is not initialised, a placeholder is shown, and any existing chart instance is disposed, so a missing score shape cannot break the page. The same guard covers the one- and two-dimension case, which now disposes any previous chart and lets the table take the full width.

## Printing

The card offers a print action that calls `window.print()`. Print styles hide the action button, remove card padding and width limits, keep the two-column layout from splitting across pages, shrink the chart, and reveal a footer stating that results are developmental screening references and not medical diagnoses. The reports screen additionally hides its sidebar in print, so only the report prints. The administrator critical banner is also suppressed in print.

## Known structural duplication

The student assessment screen and `AssessRun.vue` implement nearly the same loop. `AssessRun` is not dead code — it is the teacher assessment path — but changes to the question loop must be applied in both places, and only the student version currently has the slow-request hint and fusion notice.

## Types

`frontend/src/types/index.ts` mirrors the API schemas: `ScaleBrief` (audience, options, attempt flags), `NextItem` (item, text, transition, progress, finished, source, mode), `ReportOut` (scores, flags, summary, fallback flag, attempt number) and the assessment start/finish responses. Keeping these in sync with `backend/app/schemas.py` is a manual step; the build's type check catches drift only where the shape is used.
