---
type: architecture
title: Data Model and Schema Evolution
description: The SQLAlchemy tables that store Compassio accounts, scales, assessments, results, notifications and configuration, plus the JSON column tricks and idempotent startup migrations that keep existing databases working.
tags: [database, sqlalchemy, schema, migrations, postgresql, jsonb]
sources:
  - id: openwiki-source-ae541218d9d1024571765f37
    resource: repo://backend/app/db.py
  - id: openwiki-source-55002f5b1d39cf35fd6d60e2
    resource: repo://backend/app/main.py
  - id: openwiki-source-3604338fc9f6b3cc174041f6
    resource: repo://backend/app/models.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-0f4275ad96d2678ec8e75782
    resource: repo://backend/app/routers/users.py
  - id: openwiki-source-7727cd5d3980182d9c6883ff
    resource: repo://backend/app/scales/service.py
  - id: openwiki-source-99a150b028b454ba94939833
    resource: repo://backend/tests/test_item_order.py
  - id: openwiki-source-e92e5efa5bb9c1813f078047
    resource: repo://backend/tests/test_postgres.py
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---

# Data Model and Schema Evolution

Compassio stores everything in nine tables defined in `backend/app/models.py`: `users`, `classes`, `scale_defs`, `assessments`, `responses`, `results`, `notifications`, `llm_configs` and `audit_logs`. There is no migration framework; schema creation is `create_all` plus a small set of idempotent "light migrations" applied at startup.

## Entity map

| Table | Key columns | Notes |
| --- | --- | --- |
| `users` | `role`, `username` (unique), `password_hash`, `initial_password`, `real_name`, `gender`, `phone`, `class_id`, `is_homeroom`, `is_active` | One table for all three roles; administrator rows carry no class. |
| `classes` | `name` (unique), `grade_level`, `head_teacher_id` | `name` uniqueness is why import normalization matters. |
| `scale_defs` | `scale_id` (unique), `version`, `payload` | The whole scale JSON lives in one JSON column. |
| `assessments` | `user_id`, `scale_id`, `status`, `item_order`, `is_valid`, `invalidated_reason` | One row per attempt; `completed_at` marks finish. |
| `responses` | `assessment_id`, `item_id`, `value`, `answered_at` | Unique on `(assessment_id, item_id)`, which makes answer submission an upsert. |
| `results` | `assessment_id` (unique), `scores`, `risk_flags`, `llm_summary`, `fallback_used` | One result per completed assessment. |
| `notifications` | `recipient_role`, `severity`, `title`, `body`, `ref_student_id`, `read` | Deduplicated by a unique index. |
| `llm_configs` | `provider_key`, `base_url`, `api_key`, `model`, `extra_headers`, `is_active`, `is_default`, `timeout_s` | Overrides environment defaults when a default row exists. |
| `audit_logs` | `actor_id`, `action`, `detail` | Append-only administrative history. |

## Grade levels and adding instruments

`GradeLevel` is a Python enumeration stored through SQLAlchemy's enum column: `primary_g4`, `junior`, `senior` and `college`. The college value was added with the adult-appropriate instruments and is purely additive — existing rows keep their values and the column type does not change. Import inference maps explicit university markers to it, and scale audiences compare against `grade_level.value`.

<!-- openwiki: broken internal link [/openwiki/assessment/instruments.md] link "/openwiki/assessment/instruments.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
Adding an instrument does not change the schema at all. A scale is one `scale_defs` row whose `payload` holds the entire JSON document, so a new file becomes a new row at startup. `assessments.scale_id` is a plain string rather than a foreign key, which means historical assessments remain readable even if a scale definition is later removed or replaced. The [instrument catalogue](/openwiki/assessment/instruments.md) describes what those payloads contain.

## Circular foreign keys

`users.class_id` points at `classes.id` and `classes.head_teacher_id` points back at `users.id`. Both are declared with `use_alter=True` so SQLAlchemy can create the tables in either order by adding the constraint afterwards. The constraints are unnamed, which is fine for `CREATE TABLE ... ADD CONSTRAINT` during `create_all` but breaks `DROP CONSTRAINT` on PostgreSQL. That is why the PostgreSQL integration tests reset the `public` schema instead of calling `drop_all`.

Relationships are eager by default (`lazy="selectin"` on `User.cls`, `User.assessments`, `Assessment.responses` and `Assessment.result`). This is not a performance tweak: under async SQLAlchemy an unloaded lazy relationship raises `MissingGreenlet` when touched outside a greenlet context, so the schema declares how data must be loaded. `Class.students` and `Class.teachers` are `viewonly` relationships filtered by role, avoiding a second join table for an implicit membership.

## JSON columns and the MutableList trap

Two JSON types exist, and the distinction is load-bearing:

- `JsonType = JSON().with_variant(JSONB(), "postgresql")` stores dictionaries and lists as JSON/JSONB. It is used for scale payloads, result scores, risk flags, extra headers and audit details.
- `JsonListType = MutableList.as_mutable(JSON().with_variant(JSONB(), "postgresql"))` is a **separate instance** used only by `Assessment.item_order`.

The `MutableList` wrapper makes in-place mutations such as `assessment.item_order.append(...)` visible to the unit of work; without it, SQLAlchemy sees no attribute change and the commit writes nothing. A separate instance is required because `Mutable.as_mutable` registers the type instance itself, so wrapping the shared `JsonType` would turn every JSON column into a mutable list type and fail when a dict is assigned. `backend/tests/test_item_order.py` reproduces the original bug and asserts the value is persisted by querying the column directly, bypassing the identity map.

## Assessment lifecycle rows

An assessment starts `in_progress` with an empty `item_order` and no result. Each answer upserts one `responses` row. `item_order` records the actual sequence in which items were served, so the report can replay what the student saw. On finish the row becomes `completed` with `completed_at`, `is_valid` and an optional `invalidated_reason` taken from the scale's validity note, and a `results` row is inserted carrying the deterministic scores, the risk flags and the narrative summary. `fallback_used` records whether the summary came from the LLM or the template.

Two legacy columns, `distributed_to_teacher_id` and `distributed_at`, remain on `assessments`. Manual result distribution was removed in favour of automatic homeroom visibility, but the columns were kept to avoid a destructive migration; the code no longer reads or writes them, and account deletion still nulls them.

## Notification deduplication

Notifications are deduplicated in the database rather than in application code. `Notification.__table_args__` declares a unique index `uq_notifications_dedup` over `(recipient_role, ref_student_id, title, body)`, and the assessment router inserts with `ON CONFLICT DO NOTHING` on PostgreSQL and SQLite, falling back to a plain insert on unknown dialects. Because the dedup key includes the student, two students triggering the same rule text produce two notifications, while the same student re-triggering the same rule produces one.

The index illustrates the migration strategy: new databases get it from `create_all`, existing databases get it from a light migration, and both paths produce the same index name.

## Light migrations

`_apply_light_migrations` runs inside the startup transaction and only on PostgreSQL. It executes:

- `ALTER TABLE users ADD COLUMN IF NOT EXISTS is_homeroom BOOLEAN NOT NULL DEFAULT FALSE`
- `ALTER TABLE users ADD COLUMN IF NOT EXISTS initial_password VARCHAR(64)`
- `CREATE UNIQUE INDEX IF NOT EXISTS uq_notifications_dedup ON notifications (...)`

The SQLite branch is a deliberate no-op: tests always build a fresh schema from the models, so there is nothing to patch. The statements are idempotent and safe to run concurrently from multiple workers.

This approach is intentionally narrow. `create_all` cannot add columns to existing tables, so every new column on a pre-existing table needs either a light migration or a manual database operation. Anything more complex — backfills, type changes, index renames — would need a real migration tool.

## PostgreSQL versus SQLite behaviour

Production runs PostgreSQL through asyncpg; the default test suite runs SQLite in-memory. The observable differences are documented and tested:

- JSONB versus JSON storage and indexing.
- `ILIKE` semantics used by account search.
- The light migrations themselves, which never execute in SQLite.
- Atomic `ON CONFLICT` behaviour.
- Anonymous `use_alter` constraints preventing `drop_all`.

`backend/tests/test_postgres.py` covers exactly those gaps and is skipped unless `TEST_POSTGRES_URL` is provided. It resets the `public` schema, so it must point at a disposable test database.

## Invariants

- `username` and `classes.name` are globally unique; deleting a user frees the username.
- A response is unique per `(assessment, item)`; re-answering updates the existing row.
- A result is unique per assessment, created only at finish.
- Notification duplication is prevented by the database, not by a read-then-write check.
- `item_order` must use the mutable list type or ordering silently stops persisting.
