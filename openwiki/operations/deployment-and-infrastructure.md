---
type: operations
title: Deployment Topology and Infrastructure
description: The two supported deployment shapes, their services and secrets, how requests reach the backend, the guardrails that protect availability, and which parts of the manifests are seed material rather than the live source of truth.
tags: [deployment, docker-compose, kubernetes, nginx, ingress, secrets]
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-78c173bed6aa251b31b284f7
    resource: repo://backend/app/routers/scales.py
  - id: openwiki-source-7727cd5d3980182d9c6883ff
    resource: repo://backend/app/scales/service.py
  - id: openwiki-source-600e7dce49b27b22f5486b40
    resource: repo://backend/Dockerfile
  - id: openwiki-source-f072c79efa7de2bb789082b0
    resource: repo://deploy/compose/.env.example
  - id: openwiki-source-865e5f7fde760f5173bca358
    resource: repo://deploy/compose/docker-compose.yml
  - id: openwiki-source-9a67df7264c6f94102504e72
    resource: repo://deploy/k8s/base/01-namespace-postgres-redis.yaml
  - id: openwiki-source-bf6c6ef08d1d5b266092f867
    resource: repo://deploy/k8s/base/02-backend.yaml
  - id: openwiki-source-5a63f635ed648abb6953bdef
    resource: repo://deploy/k8s/base/03-frontend-ingress.yaml
  - id: openwiki-source-13fcdee978257f883ca55312
    resource: repo://deploy/k8s/base/06-guardrails.yaml
  - id: openwiki-source-1095cfc154315e5f3bc3d53b
    resource: repo://deploy/k8s/overlays/prod/kustomization.yaml
  - id: openwiki-source-257ed589164694f9a73a6cdb
    resource: repo://deploy/k8s/README.md
  - id: openwiki-source-3bf010613ba932768dfd80bd
    resource: repo://frontend/nginx.conf.template
  - id: openwiki-source-23775c3de52f3ab95a13cb8b
    resource: repo://README.md
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Deployment Topology and Infrastructure

Compassio ships in two shapes from one codebase: a four-service `docker compose` stack for a single host, and a kustomize layout for the cluster. Both run the same backend and frontend images; the cluster variant adds probes, spread constraints, disruption budgets and a shared PostgreSQL.

## Compose stack

`deploy/compose/docker-compose.yml` defines four services:

| Service | Image | Notes |
| --- | --- | --- |
| `postgres` | `postgres:16` | Database `compassio`, user `compassio`, password from `POSTGRES_PASSWORD`, named `pgdata` volume, `pg_isready` healthcheck. |
| `redis` | `redis:7-alpine` | 512 MB max memory with `allkeys-lru`, so cache pressure evicts rather than fails. |
| `backend` | built from `backend/` | Uvicorn with 4 workers on port 8000, waits for a healthy database. |
| `frontend` | built from `frontend/` | Nginx serving the built SPA on port 80, depends on the backend. |

The backend receives `DATABASE_URL`, `REDIS_URL`, `BCRYPT_ROUNDS`, the LLM variables and two secret variables. Only `SECRET_KEY` is read by the application; the `JWT_SECRET` variable present in the compose file is not referenced by `config.py`, so setting it changes nothing — the signing key is `SECRET_KEY`, and startup refuses a weak one.

The `.env.example` documents the expected overrides: a random `SECRET_KEY` of at least 32 characters, and the default `opencode-go` provider with its base URL, model and API key. The compose defaults are development values and must not be used in production.

There is no seeded administrator account. The README's bootstrap snippet creates the first `school_admin` by executing a short Python script inside the running container, because a hard-coded default administrator would be a permanent credential risk.

## Cluster layout

The kustomize base creates the `compassio` namespace and a single-replica Redis deployment. Redis sets `--maxmemory 384mb` with a 512 Mi container limit, deliberately leaving headroom so eviction happens before the kubelet OOM-kills the process, and runs with `appendonly no` because its contents are caches and rate-limit counters.

PostgreSQL is **not** deployed here. The application uses the shared CloudNativePG cluster `cnpg-system/pg16-ceph` with database and role `compassio`, and the connection string lives in a secret. An earlier per-application cluster was migrated away; the deployment README records the change.

Secrets are bootstrapped out of band, never committed: `compassio-app-secrets` (application environment), `compassio-db-credentials`, `harbor-auth` (image pulls) and others listed in the GitOps repository's secrets document.

## Backend and frontend workloads

The backend Deployment runs two replicas with a `topologySpreadConstraint` (`maxSkew: 1`, hostname, `ScheduleAnyway`) so the two pods prefer different nodes. It pulls with `harbor-auth`, loads environment from `compassio-app-secrets`, and sets:

- `OTEL_EXPORTER_OTLP_ENDPOINT` pointing at the cluster collector,
- `OTEL_SERVICE_NAME` and resource attributes identifying the deployment,
- `LOG_FORMAT=json`.

Readiness probes `GET /api/health` (database, Redis, cached LLM health) every 10 seconds after a 10-second delay; liveness probes `GET /api/health/live`, which has no dependencies. The split prevents a dependency outage from restarting every pod. Resource requests are 50m CPU and 384Mi memory, limits 500m and 768Mi.

The instrument catalogue ships inside the backend image: the Dockerfile copies `app`, including `app/scales/data/*.json`, and startup seeds any scale id that is missing. A deployment that adds an instrument therefore needs a new image and a rolling restart, but no database migration or manual insert. Administrator-uploaded replacements stay in the database and are not overwritten by the bundled files. If a database is restored from an older dump while the new image is already running, an administrator can click 同步内置题目库 or call `POST /api/admin/scales/sync` to insert the missing rows without another rollout.

The frontend Deployment also runs two replicas with the same spread policy. Its nginx template needs one environment variable, `BACKEND_HOST`, set to the backend Service name. Probes hit `/` on port 80. Requests are small: 10m/16Mi requested, 100m/64Mi limited.

The `nginx.conf.template` is rendered by the nginx image at startup. It proxies `/api/` to `http://${BACKEND_HOST}:8000/api/`, sets forwarding headers, and uses 600-second read and send timeouts so long model-backed requests are not cut off. It falls back to `index.html` for SPA routes, caches hashed assets for a year as immutable, and marks `index.html` as no-store so a deploy never leaves a browser pointing at removed bundles.

## Ingress

A single Traefik Ingress routes host `compassio.xyz` to the frontend Service on port 80. The backend has no separate ingress: all client traffic goes through nginx, which proxies `/api`. This keeps one origin, avoids CORS, and means TLS and host policy are configured in one place.

## Guardrails

`06-guardrails.yaml` adds:

- a PodDisruptionBudget per workload with `minAvailable: 1`, so voluntary disruptions cannot take the whole tier down;
- a ResourceQuota limiting the namespace to 1 CPU / 3Gi of requests, 10 CPU / 10Gi of limits, 20 pods and 4 PVCs — sized to cover rolling updates;
- a LimitRange supplying default requests and limits and capping any container at 2 CPU / 2Gi.

The quota's limit headroom exists because a rolling update briefly runs old and new pods together; a quota sized to steady state would block deployments.

## Production overlay

<!-- openwiki: broken internal link [/openwiki/operations/cicd-and-gitops.md] link "/openwiki/operations/cicd-and-gitops.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
`deploy/k8s/overlays/prod/kustomization.yaml` sets the namespace, pins both image tags (currently `v0.0.1`), and patches each Deployment to two replicas. These tags are exactly what the [CI/CD promotion task](/openwiki/operations/cicd-and-gitops.md) rewrites in the GitOps repository, and in the live environment the GitOps repository — not this directory — is what Argo CD applies.

The deployment README states this explicitly: `deploy/k8s` is a seed for bootstrapping a new environment. Removing a secret or config map from this repository does not delete the live object, because Argo CD runs with pruning disabled.

## Failure and degradation behaviour

- Database unavailable: readiness fails, pods are removed from the Service, liveness keeps them running; Redis-dependent features degrade but the process stays up.
- Redis unavailable: prefetch and checkpoint scheduling fall back to per-process memory, login throttling fails open, and alerts fire after five minutes.
- LLM unavailable: assessments still complete using rules and template conclusions; `/api/health` reports the LLM dependency down but the pod remains ready, because readiness does not require the model.
- Frontend deploy: nginx serves `index.html` uncached, so clients pick up new asset hashes immediately.

## Verification

There is no automated test for the manifests. Changes should be validated by rendering the overlay (`kustomize build deploy/k8s/overlays/prod`) and, for compose, by `docker compose config` plus a local `up` against the example environment.
