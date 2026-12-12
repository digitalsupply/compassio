---
type: concept
title: System Overview
description: What Compassio does, who uses it, the seven instruments it scores across K12 and college, its safety boundaries, and how the SPA, API, datastores and optional model gateway fit together.
tags: [overview, product, architecture, roles, screening]
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-fbadbfa09e8d2d9cfc3dfc5f
    resource: repo://backend/app/engine/adaptive.py
  - id: openwiki-source-d04f69ee8813ff01710b6ec0
    resource: repo://backend/app/engine/conclusion.py
  - id: openwiki-source-0cd4dce04eed5c01bfa7552e
    resource: repo://backend/app/engine/risk.py
  - id: openwiki-source-8e95114113d07d5d3f356b6e
    resource: repo://backend/app/engine/scoring.py
  - id: openwiki-source-7859479429310a6d6ec06fce
    resource: repo://backend/app/export_service.py
  - id: openwiki-source-281af3e99c3f4847f04074da
    resource: repo://backend/app/llm/provider.py
  - id: openwiki-source-55002f5b1d39cf35fd6d60e2
    resource: repo://backend/app/main.py
  - id: openwiki-source-5a8d959e22896ee728279315
    resource: repo://backend/app/next_cache.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-f85e6b1c8e29db635ac10fa5
    resource: repo://backend/app/scales/__init__.py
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
  - id: openwiki-source-c0630ab5388a6855be966ab9
    resource: repo://backend/app/security.py
  - id: openwiki-source-865e5f7fde760f5173bca358
    resource: repo://deploy/compose/docker-compose.yml
  - id: openwiki-source-1095cfc154315e5f3bc3d53b
    resource: repo://deploy/k8s/overlays/prod/kustomization.yaml
  - id: openwiki-source-257ed589164694f9a73a6cdb
    resource: repo://deploy/k8s/README.md
  - id: openwiki-source-3bf010613ba932768dfd80bd
    resource: repo://frontend/nginx.conf.template
  - id: openwiki-source-8bbfbedac7f2e96af8e7d2db
    resource: repo://frontend/src/components/ReportCard.vue
  - id: openwiki-source-23775c3de52f3ab95a13cb8b
    resource: repo://README.md
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T23:26:29.559Z
---

# System Overview

Compassio is a school-level mental-health screening platform. It replaces paper questionnaires and spreadsheet tallying with a guided online assessment, deterministic scoring, early risk alerts and printable reports — while keeping the model's role deliberately small and its output non-diagnostic.

## Who uses it

| Role | What they do |
| --- | --- |
| School administrator | Import rosters, generate accounts and printable credential sheets, watch completion rates, receive risk alerts, produce class reports and exports. |
| Teacher (homeroom) | Take the teacher self-assessment, read their own report, and view results for students in the class they lead. |
| Student | Choose an eligible scale, answer one question at a time, resume after interruption, and read their own developmental feedback. |

The role split is enforced by the API, not only by the interface: scale eligibility, report ownership and class scope are all checked server-side, and a teacher's self-assessment is never visible to an administrator.

## The instruments

| Scale | Audience | Items | Response | Use |
| --- | --- | --- | --- | --- |
| MHT | Grades 4–12 | 100 | Yes / No | Broad K12 screening with a ten-item validity scale. |
| MSSMHS | Junior and senior high | 60 | 1–5 severity | Ten-factor middle-school screening. |
| SDQ (self-report) | Junior and senior high | 25 | 0–2 | Strengths and difficulties, including a prosocial dimension. |
| DASS-21 | Senior high and college | 21 | 0–3 | Depression, anxiety and stress as separate dimensions. |
| PHQ-9 | Junior high and above | 9 | 0–3 frequency | Depression screen; item 9 is a critical risk rule. |
| GAD-7 | Junior high and above | 7 | 0–3 frequency | Anxiety screen. |
| Teacher reference scale | Teachers | 60 | 1–6 agreement | Self-care self-assessment; never visible to administrators. |

Eligibility is driven by each scale's `audience`, so a college student sees PHQ-9/GAD-7/DASS-21 while a primary pupil sees only MHT. The teacher instrument is explicitly a self-built reference version following a published structure, not a validated original, and must not be used for diagnosis, appraisal or evaluation.

<!-- openwiki: broken internal link [/openwiki/assessment/instruments.md] link "/openwiki/assessment/instruments.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
The [instrument catalogue](/openwiki/assessment/instruments.md) has item counts, cutoffs, risk rules, licensing and validation caveats for every scale.

## An assessment in one breath

A student starts a scale (or resumes an existing attempt), and the client repeatedly requests the next item, answers it, and requests again. The server chooses items deterministically: lie-scale items first, then broad coverage across every dimension, then dimensions whose current scores are closest to a concern threshold. At sparse checkpoints the model may re-order a small candidate set and add a short caring sentence; it never changes question text, skips items or ends early.

Every answer is scored immediately to drive selection and risk rules. Finishing recomputes the full score, evaluates risk, generates a narrative conclusion (or a template fallback), and stores a result. The report screen turns that result into a radar chart, a dimension table, risk badges and narrative text, with print styling.

## Safety and cost boundaries

These are product decisions, not implementation details:

- **Screening, not diagnosis.** Every report ends with a statement that results are developmental screening references, not medical diagnoses.
- **Deterministic scoring.** Levels, totals and validity are computed in pure functions from the scale JSON. The model may only phrase the narrative and is instructed not to change severity.
- **Privacy of teacher results.** Teacher self-assessments never create administrator notifications, never appear in class statistics or exports, and cannot be opened by an administrator even by assessment id.
- **Minimum necessary notification.** Alerts name the student, class, scale and rule message; they never copy question text or item-level answers.
- **Bounded model cost.** Rules pick every item; the model is consulted at checkpoints spaced 12–20 answers apart, making a 100-item MHT cost roughly 5–8 calls instead of ~84. Short screens (PHQ-9, GAD-7) never reach a checkpoint at all, and `rules_only` disables the model entirely.
- **Graceful degradation.** With no model, no Redis, or a failing gateway, assessments still complete, results still exist, and the UI still works.

## Runtime topology

```
Browser (Vue 3 + Element Plus)
        │  static assets + /api
        ▼
   nginx (SPA + reverse proxy)
        │
        ▼
FastAPI / uvicorn (2–4 workers, 2 pods in prod)
        ├── PostgreSQL  (users, scales, assessments, results, notifications, config)
        ├── Redis       (prefetch cache, checkpoint schedule, login counters, shared health)
        └── OpenAI-compatible gateway (optional; checkpoints + conclusions only)
```

Both supported deployments use this same topology. Compose runs everything on one host; the cluster uses a shared CloudNativePG PostgreSQL, a small Redis deployment, two replicas per application tier, and a Traefik ingress. Application secrets live outside the repository and are bootstrapped before the first sync.

## Monorepo layout

| Path | Contents |
| --- | --- |
| `backend/app` | FastAPI application: routers, engine, LLM layer, models, observability. |
| `backend/tests` | Pytest suite over SQLite, plus an opt-in PostgreSQL integration module. |
| `frontend/src` | Vue application: router, stores, API services, views and components. |
| `deploy/compose` | Single-host stack and example environment. |
| `deploy/k8s` | Kustomize base and prod overlay (a seed; Argo CD watches a separate GitOps repository). |
| `cicd` | Tekton triggers, pipeline, tasks, BuildKit daemon, Argo CD application, cleanup job. |
| `testdata` | Real-shaped teacher/student spreadsheets used for import and demo. |
| `docs` | Operational history, runbooks and review notes. |
| `SPEC.md` | The authoritative functional specification. |

## The knowledge boundary

There are three sources of truth, and they answer different questions:

1. **Code and tests** define what the system actually does.
2. **Scale JSON** defines what is asked, how it is scored and which risk rules exist.
3. **`SPEC.md` and `docs/`** record intent, decisions and operational history; where they disagree with code, the code wins.

<!-- openwiki: broken internal link [/openwiki/quickstart.md] link "/openwiki/quickstart.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
This wiki is organised around systems and workflows rather than directories. Start at the [quickstart](/openwiki/quickstart.md) for task routing, then follow the architecture, assessment, accounts, reporting, frontend, operations and testing pages.
