---
type: workflow
title: CI/CD Pipeline and GitOps Promotion
description: The push-to-production chain from a GitLab webhook through Tekton builds and Harbor pushes to an Argo CD sync, plus the cleanup job that keeps pipeline storage bounded.
tags: [cicd, tekton, gitops, argocd, buildkit, harbor]
sources:
  - id: openwiki-source-600e7dce49b27b22f5486b40
    resource: repo://backend/Dockerfile
  - id: openwiki-source-a1e6c753819897571c34fc80
    resource: repo://cicd/01-tasks.yaml
  - id: openwiki-source-395b75f912cdb384a1429b18
    resource: repo://cicd/02-pipeline.yaml
  - id: openwiki-source-aa56cc85b83380d3dd6292be
    resource: repo://cicd/03-trigger.yaml
  - id: openwiki-source-1b73c38fd9f9465070123096
    resource: repo://cicd/04-eventlistener.yaml
  - id: openwiki-source-2581e0788a60a9cc3c9e1076
    resource: repo://cicd/05-argocd-application.yaml
  - id: openwiki-source-fc47799847b8ab7274f18bff
    resource: repo://cicd/06-buildkit.yaml
  - id: openwiki-source-e173e6e48a5a8544cab75b1f
    resource: repo://cicd/07-cleanup.yaml
  - id: openwiki-source-ced903812da5292208b2420a
    resource: repo://cicd/08-check-changes.yaml
  - id: openwiki-source-cc3f1d0259a2efebbe62cecf
    resource: repo://frontend/Dockerfile
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# CI/CD Pipeline and GitOps Promotion

Deployment is fully automated from a push to `main`. A webhook starts a Tekton pipeline that builds two images with BuildKit, pushes them to Harbor, rewrites the image tags in a separate GitOps repository, and lets Argo CD roll the change out. The repository itself never contains the production overlay Argo CD watches.

## Trigger path

1. GitLab sends a push webhook to `http://ci-compassio.xyz`, which Traefik routes to the Tekton EventListener service in the `cicd` namespace.
2. The `gitlab-push` trigger validates the request with the GitLab interceptor: the `X-Gitlab-Token` must match the `secretToken` in the `gitlab-webhook-secret` secret, and only `Push Hook` events are accepted.
3. A CEL interceptor narrows the trigger to `Push Hook` events on `refs/heads/main`. Path filtering deliberately does **not** happen here: GitLab's push payload carries at most 20 commits, so a large push or merge could hide a backend/frontend change and silently skip deployment. The decision moved into the pipeline's `check-changes` task, which uses a real `git diff before..after`.
4. The binding extracts the checkout SHA, the previous tip (`body.before`) and the repository URL; the template creates a `PipelineRun` named with a generated `compassio-triggered-` prefix, labelled with the commit SHA.

The PipelineRun runs on `worker03` with a 256 Mi NFS-backed workspace created per run. That workspace is also why cleanup exists.

## Pipeline stages

`compassio-cicd` now has five tasks:

```
clone → check-changes ─┬─(need-build) build-push-backend  ┐
                       └─(need-build) build-push-frontend ┴→ promote-gitops
```

Clone pulls the repository at the triggering revision into the shared workspace. `check-changes` compares `git-before` and `git-revision` and writes `need-build=true` when any changed path matches `backend/*` or `frontend/*`; any failure (missing baseline, unparseable diff) fails open and builds. The two build tasks carry `when` expressions on that result and run in parallel; promotion waits for both images to exist, so a partial build cannot update the GitOps repo.

Results travel in the container termination message, which Tekton caps at 4096 bytes. `changed-files` is therefore capped with `head -c 1200` and the human-readable reason with 200 characters — a push with many long paths previously overflowed the limit and failed the task before results were recorded.

Both build tasks use the same tag: the commit SHA passed as `image-tag`. Backend and frontend images are therefore always published as a matched pair, even when a commit only changed one of them.

## Building images

`compassio-build-push` uses a rootless BuildKit client image and talks to the cluster's `buildkitd` service over TCP. Key details:

- The Harbor CA is not in the client image's trust store, so the script concatenates the system bundle with the mounted `harbor-ca` ConfigMap and exports `SSL_CERT_FILE`. Without this, `buildctl` fails with an unknown-authority error during registry token exchange.
- Registry credentials come from the `harbor-auth` secret mounted as a Docker config, so the push authenticates without embedding a password.
- The build uses the Dockerfile frontend with separate context and Dockerfile locals, pushes with `type=image,...,push=true`, and exports an inline cache.

`buildkitd` itself runs as a single replica pinned to `m01`, with a node tolerance, an init container that builds the CA bundle, and another that prepares and re-owns the cache directory. Its config points Docker Hub at mirrors (`docker.1ms.run` and a Huawei mirror) because the environment has no direct Docker Hub access, and registers the Harbor CA.

The application Dockerfiles follow the same mirroring policy: base images come from the internal Harbor project, OS packages are upgraded against Aliyun mirrors, and pip/npm use Tsinghua and npmmirror registries. That keeps rebuilds reproducible inside the firewall and is also how known CVEs in base packages get picked up.

## Promotion to GitOps

`compassio-update-gitops` clones `compassio-gitops` using the shared `gitlab-auth` credentials, then rewrites every `newTag:` line in `overlays/prod/kustomization.yaml` with the new tag via `sed`. If the file is unchanged it exits successfully without committing. Otherwise it commits with a message naming the tag and pushes to `main`.

The prod overlay is where both image tags live; rewriting both is intentional, because the pipeline always builds both images. Argo CD then observes a new commit on the GitOps repository, not on this one.

## Argo CD

The `compassio` Application points at the GitOps repository, revision `main`, path `overlays/prod`, syncing into the `compassio` namespace. Sync is automated with `selfHeal: true` and `prune: false`. Pruning is disabled deliberately: secrets and other out-of-band resources must not be deleted by a sync, and a missing manifest should not silently remove a running resource. `CreateNamespace=true` allows the first sync to create the namespace.

The practical consequence: this repository's `deploy/k8s` is the source of truth for review and local rendering, while the GitOps repository is the source of truth for what actually runs.

## Cleanup

Each PipelineRun creates a PVC through `volumeClaimTemplate`, and Tekton retains runs by default, so storage would grow without bound. `cicd-cleanup` is a daily CronJob (03:00) that:

- lists PipelineRuns in the namespace;
- skips runs that are unfinished or labelled/annotated `cleanup=keep`;
- deletes runs that finished more than `RETAIN_DAYS` (7) ago;
- lets Kubernetes garbage collection remove the owned TaskRuns, Pods and PVCs;
- supports `DRY_RUN=true` for a preview run, and logs per-run counts.

It runs under its own service account with a namespaced Role limited to reading PipelineRuns, TaskRuns and PVCs and deleting PipelineRuns.

## Diagnosing failures

The chain fails in distinguishable places, which keeps incidents tractable:

- **No PipelineRun appears** — the webhook was rejected (token, event type, branch, or no backend/frontend path change). Inspect the EventListener pod logs and the GitLab webhook delivery history.
- **Clone fails** — credentials or repository URL in the binding.
- **A build task fails** — inspect the TaskRun log; the common causes are registry CA, Harbor auth or a failing Dockerfile step.
- **Promotion fails** — `gitlab-auth` permissions or a GitOps merge conflict; the built images still exist and can be promoted manually.
- **Sync does not roll out** — check the Argo CD application for `OutOfSync`/`Degraded`; `selfHeal` will revert manual cluster edits.

Because the image tag is the commit SHA, a running pod's image tag identifies exactly which commit produced it.

## Files

| File | Role |
| --- | --- |
| `cicd/03-trigger.yaml` | TriggerBinding and TriggerTemplate that turn a webhook into a PipelineRun. |
| `cicd/04-eventlistener.yaml` | EventListener, interceptors and the ingress for `ci-compassio.xyz`. |
| `cicd/02-pipeline.yaml` | Pipeline definition and default image repositories. |
| `cicd/01-tasks.yaml` | Build/push and GitOps promotion tasks. |
| `cicd/06-buildkit.yaml` | BuildKit daemon, mirrors and CA configuration. |
| `cicd/05-argocd-application.yaml` | Argo CD application for the GitOps repository. |
| `cicd/07-cleanup.yaml` | Daily PipelineRun/PVC cleanup CronJob and its RBAC. |
| `cicd/08-check-changes.yaml` | Diff-based build/skip decision task with byte-capped results. |
