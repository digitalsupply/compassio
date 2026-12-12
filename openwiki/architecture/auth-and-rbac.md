---
type: concept
title: Authentication, Sessions and Role Boundaries
description: How Compassio authenticates users with bcrypt and JWTs, throttles brute-force logins, and enforces the administrator, teacher and student visibility matrix in the API layer.
tags: [security, authentication, jwt, rbac, privacy]
sources:
  - id: openwiki-source-4188bfee2e15d969d3152477
    resource: repo://backend/app/config.py
  - id: openwiki-source-b79131702acd8533a3d486b9
    resource: repo://backend/app/ratelimit.py
  - id: openwiki-source-cdcf4f5bffaf47d4163da049
    resource: repo://backend/app/routers/assess.py
  - id: openwiki-source-dce2007753546017e8260af4
    resource: repo://backend/app/routers/auth.py
  - id: openwiki-source-00ba63d5d73bd64e6088fc79
    resource: repo://backend/app/routers/teacher.py
  - id: openwiki-source-a742a4e86f688ae312d4c18a
    resource: repo://backend/app/scales/data/dass21.json
  - id: openwiki-source-7f1d86b00fa15b66f737b63e
    resource: repo://backend/app/scales/data/mht.json
  - id: openwiki-source-d481305201347721c360f83e
    resource: repo://backend/app/scales/data/phq9.json
  - id: openwiki-source-79f02bc49de68ceeffc69663
    resource: repo://backend/app/scales/data/sdq.json
  - id: openwiki-source-c0630ab5388a6855be966ab9
    resource: repo://backend/app/security.py
  - id: openwiki-source-2c436d14df623cd4f54879be
    resource: repo://backend/tests/test_login_ratelimit.py
  - id: openwiki-source-77c413f182fc2eead5535edb
    resource: repo://frontend/src/router/index.ts
generated: { by: "opencode", at: "2026-10-30T23:26:29.559Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T23:26:29.559Z
---

# Authentication, Sessions and Role Boundaries

Identity in Compassio is deliberately small: one username/password login, one bearer token, and three roles whose visibility rules are enforced by FastAPI dependencies and per-router filters. The frontend guard mirrors those rules for navigation but is not a security boundary.

## Credentials and hashing

Passwords are stored as bcrypt hashes through a single `passlib` context whose cost factor comes from `BCRYPT_ROUNDS` (default 10). Two helpers, `hash_password` and `verify_password`, are the only places the context is used, which keeps cost configuration in one spot. The plaintext of a generated password is additionally kept in `User.initial_password` for roster printing, and cleared when the user changes their own password.

## Tokens

Login returns a JWT signed with `SECRET_KEY` using HS256 and carrying `sub` (the username), `role`, and an expiry of `ACCESS_TOKEN_EXPIRE_MINUTES` (default 24 hours). The role claim is convenient for clients but is not trusted for authorization on its own: `get_current_user` decodes the token, loads the user row by username, and rejects the request when the user is missing or inactive. Role checks then read `user.role` from the database, so disabling an account or changing a role takes effect on the next request rather than at token expiry.

Requests authenticate with the standard `Authorization: Bearer <token>` header; the `OAuth2PasswordBearer` dependency declares `/api/auth/login` as the token URL, which also drives the OpenAPI documentation.

## Startup guard on the signing key

A guessable JWT secret is equivalent to letting anyone mint an administrator token, so `validate_settings` runs during application startup and refuses to boot when `SECRET_KEY` is the shipped default or shorter than 32 characters. Tests are exempt through an explicit `TESTING` flag because they set a short, deliberate key. The check fails fast rather than logging a warning, so a misconfigured deployment cannot serve traffic with a known secret.

## Login and lockout

The login route evaluates in this order:

1. If the username is currently locked, return 429 with `Retry-After` set to the lock window — even when the supplied password is correct. This prevents an attacker from using the status code as an oracle for a valid password.
2. Look up the user and verify the password; missing users, inactive users and wrong passwords all return the same 401 with a `WWW-Authenticate` challenge.
3. On failure, increment the per-username counter; on success, clear it.

The counter lives in Redis under a key derived from the SHA-256 of the lowercased username, so account identifiers are not stored in Redis in the clear. Increment and expiry are issued in one pipeline, which prevents a counter from surviving without a TTL and locking an account forever. Threshold and window are configurable (`LOGIN_RATE_LIMIT_ATTEMPTS`, default 10 within 300 seconds).

Redis is optional by design. If the client cannot be created, `get`/`incr` raise, or the pipeline fails, every check returns "not limited" and the failure is logged, so a Redis outage degrades brute-force protection but never blocks legitimate logins. The tests pin both behaviours, including that the lock is per username and that a successful login resets the counter to zero.

## Role dependencies

Routers compose three helpers:

- `get_current_user` — authentication only; 401 on any invalid, expired or inactive subject.
- `require_role(*roles)` — authentication plus a role membership test; 403 on mismatch.
- Named aliases `require_admin`, `require_teacher_or_admin` and `require_student` for the common cases.

Because the dependency raises before the route body runs, a route cannot accidentally execute privileged queries for the wrong role.

## The visibility matrix

| Capability | school_admin | teacher | student |
| --- | --- | --- | --- |
| Take a student scale (MHT/MSSMHS) | no | no | yes, if grade is in the scale audience |
| Take the teacher reference scale | no | yes | no |
| View own assessment report | n/a | yes | yes |
| View another teacher's report | **never** | no | no |
| View a student's report | yes | only in own class list | only own |
| Class completion statistics | all classes, students only | own homeroom class only | no |
| Export class results | any class, students only | own homeroom class only | no |
| Account administration | yes | no | no |

The enforcement points differ by capability, and the distinctions matter:

- **Scale eligibility** is decided in the assessment router by `_can_access_scale`, not by a route-level role dependency. Eligibility follows the scale's `audience` array rather than a hard-coded list of ids: a teacher may use a scale whose audience contains `teacher` (currently only the teacher self-assessment), a student may use a scale whose audience contains their class's grade level, and administrators match no branch, so they cannot start an assessment at all. Adding an instrument therefore requires no access-control code — a JSON audience entry is enough.
- **Grade levels** are `primary_g4`, `junior`, `senior` and `college`. The college level is additive: PHQ-9 and GAD-7 list `junior`/`senior`/`college`, DASS-21 lists `senior`/`college`, and SDQ lists `junior`/`senior`, so a university student sees exactly the adult-appropriate instruments and never MHT or SDQ.
- **Report ownership** is checked after loading the assessment. Students are constrained by `_load_assessment`; teachers may only open their own; administrators are allowed to open student reports but explicitly rejected when the owner is not a student. That last rule is what keeps teacher self-assessments private from the school.
- **Class-level reporting** is scoped by query rather than by a single ownership check. Administrator reports iterate classes and select students only, so teacher assessments can never contribute. Teacher endpoints first resolve the caller's homeroom class and return 403 for non-homeroom teachers, then filter students by that class.
- **Teacher-scale exclusion** is additionally enforced in export and reporting services through an allow-list of `mht`/`mssmhs`, so even a mistaken query cannot include teacher data.
- **Notifications** are written for students only; the risk evaluator refuses to notify administrators for `teacher_ref` results.

## Frontend guard versus API enforcement

The router guard checks a `compassio_role` value from `localStorage` against route metadata and redirects mismatches. That protects the user experience — a student typing `/admin/accounts` lands back on their home page instead of seeing an empty shell — but every sensitive call is still authorized by the API, and the API never trusts the stored role. The guard additionally detects "dirty" sessions where a token exists without a valid role and clears them to avoid redirect loops.

## Tests

- `backend/tests/test_auth.py`: successful login, wrong password, password change invalidating the old secret, and rejection of an expired JWT.
- `backend/tests/test_login_ratelimit.py`: lockout after the configured number of failures, 429 even with the correct password while locked, counter reset on success, per-username isolation, and open behaviour when Redis is absent.
- `backend/tests/test_permissions.py`: students cannot start the teacher scale, teachers cannot read other teachers' reports, administrators cannot read teacher reports, and administrator class reports contain no teacher assessments.
