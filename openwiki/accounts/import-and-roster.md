---
type: "Reference"
title: "Roster Import and Initial Credentials"
openwiki_generated: true
sources:
  - id: openwiki-source-9bb9315311ec30fffd6ce3ab
    resource: repo://backend/app/roster_service.py
  - id: openwiki-source-9d2a2de16c3d9c68aae09f1b
    resource: repo://backend/app/routers/import_.py
  - id: openwiki-source-009b0e73ebd3c1febe119a8e
    resource: repo://backend/tests/test_import.py
  - id: openwiki-source-23775c3de52f3ab95a13cb8b
    resource: repo://README.md
generated: { by: "opencode", at: "2026-10-31T02:21:29.946Z" }
verified:
  - by: openwiki/0.7.2
    at: 2026-10-31T02:21:29.946Z
---


# Roster Import and Initial Credentials

Compassio onboards a school by importing two spreadsheets, not by creating hundreds of accounts by hand. The import pipeline turns rows of names, classes and phone numbers into users with generated usernames and passwords, links each class to its homeroom teacher, and returns a printable credential sheet. It is a strict two-step workflow: preview first, then commit.

## Surface

| Method and path | Auth | Purpose |
| --- | --- | --- |
| `GET /api/import/template/{kind}` | none | Download a two-row CSV template for `teachers` or `students`. |
| `POST /api/import/{kind}` | admin | Parse and validate an upload, returning accounts, warnings and errors without writing. |
| `POST /api/import/{kind}/commit` | admin | Re-validate and create the accounts, returning the printable roster HTML. |

`kind` must be `teachers` or `students`; any other value is a 400. The template endpoint is deliberately unauthenticated because it serves a static sample file.

## Reading the upload

CSV files are decoded as UTF-8 with BOM tolerance and read with `csv.DictReader`, so headers become the row keys. XLSX files are opened with `openpyxl`; because workbooks such as the shipped `testdata/工作簿2.xlsx` contain several sheets, the reader picks the first worksheet whose title contains `teacher`/`教师`/`老师` (for teachers) or `student`/`学生` (for students), falling back to the active sheet. The first row supplies column names, and every cell is stringified with `None` becoming an empty string. Anything other than `.csv` or `.xlsx` is rejected.

Two different column contracts apply:

- Teachers: `姓名,手机号,性别,班级,是否班主任`
- Students: `姓名,班级,性别,班主任`

## Normalizing classes

Class names arrive in inconsistent forms across years and operators, so every name passes through a normalizer that collapses full-width parentheses to ASCII and rewrites junior aliases: `初一` → `七年级`, `初二` → `八年级`, `初三` → `九年级`. Classes are then resolved by exact normalized name, creating a new `Class` row when absent.

Grade level is inferred from the name in this order:

1. **College.** An explicit `大学`, `学院`, `本科`, `专科`, `高职`, `研究生`, `硕士` or `博士` keyword, or a `大一`–`大五`/`研一`–`研三` prefix, maps to `college`.
2. **School segment.** An explicit `小`, `初` or `高` keyword wins next.
3. **Grade number.** A `一…六年级` or digit-prefixed primary pattern maps to primary, and `七/八/九` maps to junior.
4. **Fallback.** Anything unrecognised defaults to junior *with a warning*.

The college check runs first because a university class name often contains neither 小/初/高 nor a numeral the other rules can use. Names such as `2024级计算机1班` are still ambiguous — high schools also use admission-year prefixes — so they fall through to the junior default and emit a warning. To onboard college students reliably, include an explicit marker such as `大学`, `学院`, `本科`, or `大一` in the class name.

The default is reported as a warning so the operator can see that the segment was guessed rather than declared.

## Teacher rows

For teachers the phone number is mandatory and must be unique within the uploaded file, because it is the identifier later used to match a homeroom teacher from student rows. Gender may be omitted for teachers and defaults to `未知`; if present it must still be `男` or `女`. A `是否班主任` value is truthy for any of `是`, `y`, `yes`, `true`, `1` or `班主任`, and a homeroom teacher must name a class.

Usernames are derived as `t` plus the lowercase pinyin of the real name (`张伟` → `tzhangwei`). Collisions are resolved at commit time by appending an incrementing suffix, so the second `张伟` becomes `tzhangwei2`.

<!-- openwiki: broken internal link [/openwiki/accounts/account-administration.md] link "/openwiki/accounts/account-administration.md" is root-absolute, which no real consumer resolves against the repository root (not a coding agent reading the page, not GitHub's Markdown renderer, not a local viewer); use a path relative to this file instead. Fix the href or restore the target, then delete this comment. -->
On commit, each imported homeroom teacher takes over their class by writing `Class.head_teacher_id`. This bypasses the interactive "[class already has a homeroom](/openwiki/accounts/account-administration.md)" guard; the import path is the sanctioned way to reassign a class wholesale.

## Student rows

Students require a name, a class and a gender; a missing gender is an error rather than a default. The homeroom column is resolved in a deliberate order:

1. Match a teacher by exact phone number (unique).
2. Match by real name restricted to the row's class, if exactly one teacher matches.
3. Match by real name globally, only when exactly one teacher exists.
4. If the cell is blank, reuse the class's already-registered homeroom teacher.

A miss is a warning, not an error: the student is still created, and the class homeroom is simply left unchanged. Ambiguous same-name teachers therefore degrade to "not set" rather than guessing, which is why the two `张伟` case in the tests resolves correctly only because the student row also carries the class.

Student usernames are `s` + class id + lowercase pinyin (`s23baihexiang`). The class id in the name makes students of different classes distinguishable even with identical names; collisions within a class still receive a numeric suffix.

## Credentials and printable roster

Each created account receives an eight-character password from an alphabet that omits confusable characters, a bcrypt hash, and the plaintext in `initial_password`. The commit response includes an HTML roster limited to the accounts created by that request. It is rendered by the same shared service as the [account print roster](account-administration.md): two accounts per row, grouped by class, with a `班主任` marker on homeroom teachers and every value HTML-escaped. The page size follows the browser's print dialog (no orientation is pinned), and every value is HTML-escaped, so passwords cannot break the table and names with `&`, `<` or `>` are safe. The page opens the document in a new window and calls `window.print()` directly; the same HTML is also rendered inside the result card.

## Preview versus commit

Preview never writes users. It does, however, create class rows while resolving names, because the class id is needed to build the student username; those rows are flushed as part of the preview request.

Commit calls the preview function again against the freshly uploaded file and refuses to proceed with 400 when any row error exists, so the operator cannot commit a partially valid file. Warnings never block. The UI enforces the same rule by hiding the commit button when `errors` is non-empty.

## Why re-importing is not idempotent

There is no deduplication against existing users: the pipeline generates a new account for every valid row, and uniqueness is only enforced on the resulting username. Re-uploading the same roster therefore produces suffixed duplicates such as `s23baihexiang2`, and importing students before their homeroom teachers leaves classes without a homeroom link. Operators must clean up duplicates and always import teachers first — a constraint stated in the project README and visible in the tests, where every student scenario imports its teachers beforehand.

## Invariants worth preserving

- A student row always resolves to an existing or newly created class; an empty class is an error.
- Homeroom resolution never guesses between same-name teachers.
- Commit is all-or-nothing with respect to row errors.
- Teacher phone numbers are unique within a file and are the primary matching key.
- Every created account is printed with its plaintext password exactly once, in the commit response.

## Tests

`backend/tests/test_import.py` covers teacher import with class and homeroom assignment, student import with legacy class aliases and homeroom inheritance, same-name teacher resolution by class, and template column presence.
