# Files

- [Authentication, Sessions and Role Boundaries](auth-and-rbac.md) - How Compassio authenticates users with bcrypt and JWTs, throttles brute-force logins, and enforces the administrator, teacher and student visibility matrix in the API layer.
- [Backend Runtime and Request Lifecycle](backend-runtime.md) - How the FastAPI process boots, seeds data, applies schema fixes, serves routers, instruments every request and keeps dependency health in sync across multiple workers.
- [Data Model and Schema Evolution](data-model-and-migrations.md) - The SQLAlchemy tables that store Compassio accounts, scales, assessments, results, notifications and configuration, plus the JSON column tricks and idempotent startup migrations that keep existing databases working.
