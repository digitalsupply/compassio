---
type: guide
title: Quickstart and Task Routing
description: Where to start in this wiki, the fastest path to a running instance, and a task-to-page map for changing scoring, tuning the model, debugging latency or notifications, deploying, and investigating alerts.
tags: [quickstart, navigation, onboarding, tasks]
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-fbadbfa09e8d2d9cfc3dfc5f
    resource: repo://backend/app/engine/adaptive.py
  - id: openwiki-source-d04f69ee8813ff01710b6ec0
    resource: repo://backend/app/engine/conclusion.py
  - id: openwiki-source-55002f5b1d39cf35fd6d60e2
    resource: repo://backend/app/main.py
  - id: openwiki-source-78c173bed6aa251b31b284f7
    resource: repo://backend/app/routers/scales.py
  - id: openwiki-source-f85e6b1c8e29db635ac10fa5
    resource: repo://backend/app/scales/__init__.py
  - id: openwiki-source-be5fa26ff64902bda0f3f562
    resource: repo://backend/tests/test_new_scales.py
  - id: openwiki-source-865e5f7fde760f5173bca358
    resource: repo://deploy/compose/docker-compose.yml
  - id: openwiki-source-1047363cf615000e4c9bb694
    resource: repo://frontend/package.json
  - id: openwiki-source-378e3cf05ab0d05d335c68d5
    resource: repo://frontend/vite.config.ts
  - id: openwiki-source-23775c3de52f3ab95a13cb8b
    resource: repo://README.md
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Quickstart and Task Routing

<!-- openwiki: broken internal link [/openwiki/overview.md] link "/openwiki/overview.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
Compassio is a school mental-health screening platform: three roles, three instruments, deterministic scoring, and a model used only for question ordering at sparse checkpoints and for narrative feedback. This page is the map — read the [overview](/openwiki/overview.md) for the product picture, then jump to the system you need.

## Fast facts

| Item | Value |
| --- | --- |
| Backend | Python 3.11, FastAPI, async SQLAlchemy, uvicorn |
| Frontend | Vue 3, TypeScript, Element Plus, Pinia, Vite |
| Datastores | PostgreSQL (production), Redis (cache, checkpoints, limiter) |
| Instruments | Seven: MHT (100), MSSMHS (60), SDQ (25), DASS-21 (21), PHQ-9 (9), GAD-7 (7), teacher reference (60) |
| Default strategy | `fusion` — rules pick every item, model every 12–20 answers |
| Tests | pytest over SQLite (127 passed, 6 skipped); opt-in PostgreSQL module |
| Deployments | docker compose (single host), kustomize + Argo CD (cluster) |

## Run it locally

Backend:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
uvicorn app.main:app --reload --port 8000
```

The app creates tables and seeds every bundled scale JSON on startup. There is no default administrator; create one with the snippet in `README.md` before logging in. The LLM is optional — with `LLM_ENABLED=false` or no API key, assessments still run and conclusions fall back to templates.

Frontend:

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api to :8000
npm run build    # type check + production bundle
```

Everything at once:

```bash
cd deploy/compose
cp .env.example .env   # set SECRET_KEY and LLM_API_KEY
docker compose up -d
```

## Task routing

| If you need to… | Read |
| --- | --- |
<!-- openwiki: broken internal link [/openwiki/overview.md] link "/openwiki/overview.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Understand the product, roles or scale choices | [System Overview](/openwiki/overview.md) |
<!-- openwiki: broken internal link [/openwiki/assessment/instruments.md] link "/openwiki/assessment/instruments.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Compare instruments, audiences, cutoffs and licensing | [Instrument Catalogue](/openwiki/assessment/instruments.md) |
| Add a new instrument | Same catalogue's "Adding another instrument" section: new JSON, choose the generic scorer or add a branch, restart to seed. |
<!-- openwiki: broken internal link [/openwiki/assessment/scoring-engine.md] link "/openwiki/assessment/scoring-engine.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Change a cutoff, band, label or validity rule | [Scoring Engine](/openwiki/assessment/scoring-engine.md), then edit the scale JSON and reload it through `POST /api/admin/scales/{id}/reload`. |
<!-- openwiki: broken internal link [/openwiki/assessment/adaptive-item-selection.md] link "/openwiki/assessment/adaptive-item-selection.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Change how the next question is chosen | [Adaptive Item Selection](/openwiki/assessment/adaptive-item-selection.md) |
| Reduce or eliminate model cost | Same page, plus `ADAPTIVE_STRATEGY` and interval settings in `config.py`. |
<!-- openwiki: broken internal link [/openwiki/assessment/next-item-prefetch.md] link "/openwiki/assessment/next-item-prefetch.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/operations/observability-and-alerts.md] link "/openwiki/operations/observability-and-alerts.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Investigate slow "next question" responses | [Next-Item Prefetch](/openwiki/assessment/next-item-prefetch.md) and [Observability](/openwiki/operations/observability-and-alerts.md) |
<!-- openwiki: broken internal link [/openwiki/assessment/risk-and-notifications.md] link "/openwiki/assessment/risk-and-notifications.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Add or adjust a risk rule | [Risk Rules and Notifications](/openwiki/assessment/risk-and-notifications.md); rules live in the scale JSON. |
| Find out why an administrator was not notified | Same page — only `high`/`critical` notify, and teacher results never do. |
<!-- openwiki: broken internal link [/openwiki/assessment/conclusion-generation.md] link "/openwiki/assessment/conclusion-generation.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Change the report narrative or its prompt | [Conclusion Generation](/openwiki/assessment/conclusion-generation.md) |
<!-- openwiki: broken internal link [/openwiki/llm/provider-and-configuration.md] link "/openwiki/llm/provider-and-configuration.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Add a provider or rotate an API key | [LLM Provider and Configuration](/openwiki/llm/provider-and-configuration.md) |
<!-- openwiki: broken internal link [/openwiki/accounts/import-and-roster.md] link "/openwiki/accounts/import-and-roster.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Change import parsing, usernames or class mapping | [Roster Import](/openwiki/accounts/import-and-roster.md) |
<!-- openwiki: broken internal link [/openwiki/accounts/account-administration.md] link "/openwiki/accounts/account-administration.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Add a destructive account operation | [Account Administration](/openwiki/accounts/account-administration.md) — reuse the deletion cascade. |
<!-- openwiki: broken internal link [/openwiki/reporting/class-reports-and-export.md] link "/openwiki/reporting/class-reports-and-export.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Change class statistics or the export columns | [Class Reporting and Export](/openwiki/reporting/class-reports-and-export.md) |
<!-- openwiki: broken internal link [/openwiki/frontend/app-shell-and-routing.md] link "/openwiki/frontend/app-shell-and-routing.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Work on routing, session or API plumbing | [Frontend Shell](/openwiki/frontend/app-shell-and-routing.md) |
<!-- openwiki: broken internal link [/openwiki/frontend/assessment-and-report-ui.md] link "/openwiki/frontend/assessment-and-report-ui.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Work on the assessment or report screens | [Assessment and Report UI](/openwiki/frontend/assessment-and-report-ui.md) |
<!-- openwiki: broken internal link [/openwiki/operations/deployment-and-infrastructure.md] link "/openwiki/operations/deployment-and-infrastructure.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Deploy, size resources or add a secret | [Deployment and Infrastructure](/openwiki/operations/deployment-and-infrastructure.md) |
<!-- openwiki: broken internal link [/openwiki/operations/cicd-and-gitops.md] link "/openwiki/operations/cicd-and-gitops.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Understand a failing build or a release | [CI/CD and GitOps](/openwiki/operations/cicd-and-gitops.md) |
<!-- openwiki: broken internal link [/openwiki/operations/observability-and-alerts.md] link "/openwiki/operations/observability-and-alerts.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Respond to an alert | [Observability and Alerts](/openwiki/operations/observability-and-alerts.md) |
<!-- openwiki: broken internal link [/openwiki/testing/test-strategy.md] link "/openwiki/testing/test-strategy.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Write or repair tests | [Test Strategy](/openwiki/testing/test-strategy.md) |
<!-- openwiki: broken internal link [/openwiki/architecture/data-model-and-migrations.md] link "/openwiki/architecture/data-model-and-migrations.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Understand the schema or add a column | [Data Model and Migrations](/openwiki/architecture/data-model-and-migrations.md) |
<!-- openwiki: broken internal link [/openwiki/architecture/auth-and-rbac.md] link "/openwiki/architecture/auth-and-rbac.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
| Change authentication or visibility rules | [Authentication and RBAC](/openwiki/architecture/auth-and-rbac.md) |

## Reading order for a newcomer

<!-- openwiki: broken internal link [/openwiki/overview.md] link "/openwiki/overview.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
1. [System Overview](/openwiki/overview.md) — what exists and why.
<!-- openwiki: broken internal link [/openwiki/architecture/backend-runtime.md] link "/openwiki/architecture/backend-runtime.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
2. [Backend Runtime](/openwiki/architecture/backend-runtime.md) — how a request is served.
<!-- openwiki: broken internal link [/openwiki/architecture/data-model-and-migrations.md] link "/openwiki/architecture/data-model-and-migrations.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
3. [Data Model](/openwiki/architecture/data-model-and-migrations.md) — what is stored.
<!-- openwiki: broken internal link [/openwiki/assessment/scoring-engine.md] link "/openwiki/assessment/scoring-engine.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/assessment/adaptive-item-selection.md] link "/openwiki/assessment/adaptive-item-selection.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/assessment/next-item-prefetch.md] link "/openwiki/assessment/next-item-prefetch.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
4. [Scoring](/openwiki/assessment/scoring-engine.md) → [Adaptive Selection](/openwiki/assessment/adaptive-item-selection.md) → [Prefetch](/openwiki/assessment/next-item-prefetch.md) — the assessment pipeline in order.
<!-- openwiki: broken internal link [/openwiki/architecture/auth-and-rbac.md] link "/openwiki/architecture/auth-and-rbac.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
5. [Auth and RBAC](/openwiki/architecture/auth-and-rbac.md) — who can see what.
<!-- openwiki: broken internal link [/openwiki/frontend/app-shell-and-routing.md] link "/openwiki/frontend/app-shell-and-routing.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/frontend/assessment-and-report-ui.md] link "/openwiki/frontend/assessment-and-report-ui.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
6. [Frontend Shell](/openwiki/frontend/app-shell-and-routing.md) → [Assessment UI](/openwiki/frontend/assessment-and-report-ui.md).
<!-- openwiki: broken internal link [/openwiki/operations/deployment-and-infrastructure.md] link "/openwiki/operations/deployment-and-infrastructure.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/operations/cicd-and-gitops.md] link "/openwiki/operations/cicd-and-gitops.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
<!-- openwiki: broken internal link [/openwiki/operations/observability-and-alerts.md] link "/openwiki/operations/observability-and-alerts.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
7. [Deployment](/openwiki/operations/deployment-and-infrastructure.md) → [CI/CD](/openwiki/operations/cicd-and-gitops.md) → [Observability](/openwiki/operations/observability-and-alerts.md).

## Rules of thumb

- **Code and tests are authoritative.** `SPEC.md` and `docs/` explain intent and history; where they disagree with behaviour, trust the code and the tests.
- **Never let the model decide a score.** Levels, labels, validity and risk flags are deterministic; the prompt is explicitly instructed not to change them.
- **Privacy is layered.** Teacher results are excluded by query scope, by export allow-lists and by report ownership checks — changing one layer is not enough.
- **Fail soft on optional infrastructure.** Redis, the model and tracing must never block an assessment; follow the existing try/log/fallback pattern.
- **Think in workers.** Production runs multiple pods and workers; correctness-critical state belongs in PostgreSQL or Redis, not module globals.
