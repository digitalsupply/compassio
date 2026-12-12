# Files

- [CI/CD Pipeline and GitOps Promotion](cicd-and-gitops.md) - The push-to-production chain from a GitLab webhook through Tekton builds and Harbor pushes to an Argo CD sync, plus the cleanup job that keeps pipeline storage bounded.
- [Deployment Topology and Infrastructure](deployment-and-infrastructure.md) - The two supported deployment shapes, their services and secrets, how requests reach the backend, the guardrails that protect availability, and which parts of the manifests are seed material rather than the live source of truth.
- [Observability, Metrics and Alerts](observability-and-alerts.md) - The metrics, structured logs, tracing and alert rules that make Compassio operable, including what each alert detects and which false positives its expression is written to exclude.
