---
type: concept
title: Account Administration and Audit Trail
description: How school administrators create, reset, print and delete accounts, how destructive operations cascade, and which guards and audit records protect the roster.
tags: [account-management, admin, audit, deletion, credentials]
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
sources:
  - id: openwiki-source-9bb9315311ec30fffd6ce3ab
    resource: repo://backend/app/roster_service.py
  - id: openwiki-source-e709d0b4052656718262e3c1
    resource: repo://backend/app/routers/admin.py
  - id: openwiki-source-0f4275ad96d2678ec8e75782
    resource: repo://backend/app/routers/users.py
  - id: openwiki-source-ee498c50a6a5633417ceccb7
    resource: repo://backend/tests/test_print_roster.py
  - id: openwiki-source-0bae02fad8d3b2a5a2e18a7d
    resource: repo://frontend/src/views/admin/AdminAccounts.vue
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
---

# Account Administration and Audit Trail

<!-- openwiki: broken internal link [/openwiki/accounts/import-and-roster.md] link "/openwiki/accounts/import-and-roster.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
Account administration is the administrator-facing counterpart to the bulk [roster import](/openwiki/accounts/import-and-roster.md): it covers single-account creation, credential recovery, roster printing and destructive cleanup of accounts whose data must disappear. Every endpoint in this area is mounted under `/api/admin` and depends on `require_admin`, so only `school_admin` tokens can reach it.

## Endpoint surface

| Method and path | Purpose |
| --- | --- |
| `GET /api/admin/accounts` | List accounts with optional `role`, `class` and free-text `q` filters. |
| `POST /api/admin/accounts` | Create one account, generating a password when none is supplied. |
| `DELETE /api/admin/accounts/{user_id}` | Delete one account and all of its assessment data. |
| `POST /api/admin/accounts/batch-delete` | Delete many accounts, reporting per-item skips. |
| `POST /api/admin/accounts/{user_id}/reset-password` | Replace one password with a generated one. |
| `POST /api/admin/accounts/reset-passwords` | Reset every account in the current filter to one shared password. |
| `GET /api/admin/accounts/print-roster` | Render a printable HTML roster including initial passwords. |
| `GET /api/admin/classes` | List classes with their homeroom teacher for dropdowns. |
| `GET /api/admin/audit-logs` | Read the audit log, newest first. |

The Vue screen `AdminAccounts.vue` wires all of these into a filter bar, a selection table and shared credential dialogs, and reloads the table after each mutation.

## Creating one account

Creation is a single transaction with validation up front:

- `role` must be `school_admin`, `teacher` or `student`; anything else is a 400.
- `username` must match `^[A-Za-z0-9_.@-]{3,64}$` and must not already exist.
- `real_name` cannot be blank, `gender` must be `男` or `女`, and an explicitly supplied password must be at least eight characters.
- When no password is supplied, an eight-character password is drawn from an unambiguous alphabet that excludes look-alike characters such as `l`, `1`, `0` and `O`.

Class handling differs by role. Administrators never belong to a class. For teachers and students the request may carry `class_id` or a free-form `class_name`; a name is normalised (full-width parentheses collapsed, `初一/初二/初三` rewritten as `七年级/八年级/九年级`) and, if no matching class exists, the class is created with a grade level inferred from the name. A missing `class_id` that does not resolve to a row is rejected rather than silently ignored.

Homeroom assignment is the one intentionally guarded overwrite. If the request sets `is_homeroom` for a teacher and the target class already has a `head_teacher_id`, the API returns 400 naming the incumbent instead of silently replacing them — a guard added after a real production class lost its homeroom link. On success the new teacher's id is written to `Class.head_teacher_id` and `is_homeroom` is stored on the user.

## Credential lifecycle

`User.initial_password` holds the printable plaintext password until the account owner changes it. Each account shares the same bcrypt hash cost as the rest of the system (`BCRYPT_ROUNDS`), and passwords are never stored in clear beyond this roster field.

Single reset generates a fresh password and returns it in the response for the dialog. Bulk reset is scoped by the same `role` / `class_id` / `q` filters as the list endpoint, always excludes `school_admin` rows so administrators cannot lock themselves out, and hashes the password **once** before assigning the same hash to every matched row — important at school scale, where the roster can exceed 900 accounts. Bulk reset also stores the plaintext in `initial_password` so the roster printout reflects the new value.

`must_change_password` is deliberately not used as an enforcement mechanism: the model comment marks it as retained for historical compatibility, and both create and reset paths set it to `false`. The frontend prompt still tells operators that the account must change its password on first login; the backend does not currently block or redirect on that flag, so treat the prompt as guidance rather than an enforced policy.

When a user changes their own password through `/api/auth/change-password`, `initial_password` is cleared so the roster shows `已修改` instead of a stale secret.

## Deletion cascade

Deleting an account is a multi-table operation, executed in this order inside one request:

1. Refuse to delete the currently authenticated administrator.
2. Refuse to delete the last active `school_admin`.
3. Collect the user's assessment ids and delete their `Result`, `Response` and `Assessment` rows.
4. Null out foreign references that should survive: `Class.head_teacher_id`, the deprecated `Assessment.distributed_to_teacher_id`, and `AuditLog.actor_id` (audit history is preserved, de-attributed).
5. Delete notifications that referenced the student, then delete the `User` row.

Because assessment data is removed explicitly rather than through database cascades, the same sequence must be reused by any new deletion entry point. The response reports how many assessments were removed, and the test suite verifies that the username becomes reusable immediately afterwards and that deleting a homeroom teacher clears the class link.

## Batch delete

Batch delete accepts a list of ids, de-duplicates it while preserving order, and processes each id independently. A failure on one row (not found, self-deletion, last admin) does not abort the rest: skipped ids are returned with a human-readable reason and successful ones are returned with their removed-assessment counts. One audit entry summarises the whole batch, naming both deleted and skipped usernames. The UI surfaces skips in a modal instead of failing the entire operation.

## Printable roster

`print-roster` returns a standalone HTML document (not JSON) intended for `window.print()` and is built for paper rather than the screen. `app/roster_service.py` renders it once for both this endpoint and the post-import sheet:

- **A4 default, two students per row.** Each table row carries two credential blocks (name, username, password, role marker), so 60 students become 30 rows and fit comfortably on one A4 page with an 8 mm margin. The header row repeats on every printed page.
- **Orientation follows the print dialog.** The stylesheet sets `@page { size: auto; margin: 8mm }` instead of pinning portrait. Pinning `size: A4 portrait` made the browser's 横向/纵向 selector appear to do nothing; with `auto`, the operator's choice applies. Column widths are percentages (index 2.5%, name 12.5%, username 19%, password 13%, role 2.5% per half), so the same table fills the wider landscape sheet instead of leaving a fixed millimetre block in the middle.
- **Grouped by class.** Accounts are grouped into class sections with a heading such as `九年级(1)班（60 人）`; accounts without a class go to a final `未分班` section. The class is therefore stated once instead of repeated in every row.
- **Identity markers.** The narrow role column shows `师` / `生` / `管`, and homeroom teachers additionally carry a `班主任` marker next to the name. Role and homeroom are otherwise kept out of the credential columns.
- **Filters.** `role`, `class_id` and `q` are applied before rendering, so an administrator can print one class, one role, or a search result. The admin screen passes the current filter bar to the endpoint.
- **Per-class dialog.** The "按班级打印" action opens a dialog listing every class with its student and teacher counts. Counts come from `GET /api/admin/classes/print-summary`, which aggregates users by `(class_id, role)` in one query and excludes classless administrators. Each row prints only that class; the dialog footer prints all classes. This is the explicit path for "print this one class" when the operator does not want to change the list filters first.
- **Print-window timing.** The frontend opens the print window synchronously before fetching the HTML, then replaces the placeholder once the document arrives. Opening it after an `await` would lose the click gesture and risk a popup blocker.
- **Ordering.** Within a class, teachers come first, then students, then administrators, each sorted by real name.
- **Escaping.** Every interpolated value, including passwords, is HTML-escaped, so characters such as `&`, `<` or `>` cannot break the table or inject markup. Passwords render from `initial_password`, falling back to `已修改`.

## Audit trail

`AuditLog` rows record `account.create`, `account.delete` and `account.batch_delete` with the acting administrator's id and a JSON detail payload (username, role, class, removed assessment count, or the deleted/skipped lists). The audit list endpoint is administrator-only and sorts newest first. Deleting an actor nulls `actor_id` rather than deleting history, so the record survives while the actor identity is lost by design.

## Invariants and failure modes

- Account mutations are administrator-only; tests assert 403 for a teacher token on create, class listing, single delete and batch delete.
- Usernames are globally unique, and deletion frees the username for reuse.
- A class can have at most one homeroom teacher through `head_teacher_id`; creation refuses to steal it, while deletion clears it.
- Bulk reset never touches administrators, and an all-filter reset resets teachers and students only.
- Deleting an account is irreversible: assessments, answers, results and notifications are gone, and only de-attributed audit entries and nulled class links remain.

## Related tests

`backend/tests/test_admin_accounts.py` pins creation, the homeroom takeover guard, validation failures, the deletion cascade and its guards, and partial-success batch deletion. `backend/tests/test_print_roster.py` pins roster columns, class grouping order, the `已修改` fallback, bulk-reset scoping, administrator exclusion and HTML escaping of passwords.
