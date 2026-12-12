# `deploy/k8s` is a seed, not the live source of truth

Argo CD watches `digitalsupply/compassio-gitops`, path `overlays/prod`.
This directory is a template for bootstrapping a new environment.

## What is not here

Application secrets are intentionally **not** in Git:

- `compassio-app-secrets`
- `compassio-db-credentials`
- `frp-token`
- `harbor-auth`

Create them with the GitOps repository's bootstrap script before the first sync:

```bash
cd /path/to/compassio-gitops
./scripts/bootstrap-secrets.sh
```

See `compassio-gitops/docs/secrets.md` for the full inventory, rotation and
disaster-recovery procedure.

## PostgreSQL

The app uses the shared CloudNativePG cluster `cnpg-system/pg16-ceph`:

```text
pg16-ceph-rw.cnpg-system.svc:5432
database: compassio
role:     compassio
```

The old per-app `compassio-pg` cluster was removed on 2026-10-27 after a
logical dump/restore migration. See
`docs/28-复用cnpg-system-PostgreSQL迁移实录.md`.

## Guardrail

The Argo CD Application uses `prune: false` and `syncOptions: [Prune=false]`.
Removing a Secret or ConfigMap from Git does not delete the live object.
