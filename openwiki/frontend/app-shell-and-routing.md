---
type: "Reference"
title: "Frontend Shell, Routing and Session Handling"
openwiki_generated: true
verified:
  - by: openwiki/0.7.2
    at: 2026-10-30T13:48:15.878Z
sources:
  - id: openwiki-source-1047363cf615000e4c9bb694
    resource: repo://frontend/package.json
  - id: openwiki-source-e1203af9dfebfe1b0264745d
    resource: repo://frontend/src/api/client.ts
  - id: openwiki-source-09e51b51306bcc3e077e1c3a
    resource: repo://frontend/src/App.vue
  - id: openwiki-source-f0c84d6f3cabf0a5c4857206
    resource: repo://frontend/src/components/AppHeader.vue
  - id: openwiki-source-69b522f10ffdb79d601b4fcf
    resource: repo://frontend/src/main.ts
  - id: openwiki-source-77c413f182fc2eead5535edb
    resource: repo://frontend/src/router/index.ts
  - id: openwiki-source-a24b8c7addf4043e826237ec
    resource: repo://frontend/src/stores/auth.ts
  - id: openwiki-source-755b0eee62f04857314a7a02
    resource: repo://frontend/src/stores/notify.ts
  - id: openwiki-source-378e3cf05ab0d05d335c68d5
    resource: repo://frontend/vite.config.ts
generated: { by: "opencode", at: "2026-10-30T13:48:15.878Z" }
---


# Frontend Shell, Routing and Session Handling

The frontend is a Vue 3 single-page application built with Vite, styled with Element Plus, and organised around two Pinia stores and a single axios instance. It has no server-side rendering and no per-page data layer — each screen calls the typed API helpers directly.

## Toolchain and entry point

`package.json` builds with `vue-tsc --noEmit && vite build`, so a type error fails the build rather than shipping. Development uses `vite` on port 5173 with an `/api` proxy to `http://localhost:8000`, which lets the SPA run against a local backend without CORS configuration. The production build emits to `dist/` with source maps disabled and is copied into the nginx image.

`main.ts` creates the app, registers every Element Plus icon globally, installs Pinia, the router and Element Plus with the Chinese locale (`zh-cn`) and a raised `zIndex`, then mounts to `#app`.

## Application shell

`App.vue` defines a three-row layout: header, optional critical banner, content area, footer. Two details matter:

- The critical banner renders only for administrators and only when at least one unread critical notification exists; it is hidden in print styles.
- The `<router-view>` is keyed by `route.fullPath`, which forces a remount when the path changes (including query changes). Screens therefore do not retain stale state when navigating between attempts.

The shell also owns notification polling: when an administrator is logged in it calls `pollAndAlert` immediately and every five seconds, and stops on logout or unmount.

## Header and role navigation

The header's navigation is computed from the auth store: administrators get notifications, import, accounts, class reports, LLM configuration and scale management; teachers get their assessment, reports and class results; students get home and reports. Logged-out visitors see only the brand and login action.

The header also chooses one of three display modes: `full` when logged in (suppressed on the change-password screen), `simple` on the public landing page, and `none` on login and password-change screens. The unread count is rendered as a badge on the notification entry.

## Route table

Routes are declared with two pieces of metadata:

- `meta.public` — reachable without a session (login and the landing page);
- `meta.role` — the single role allowed to enter (`student`, `teacher` or `school_admin`).

All role-specific views are lazy imports, so the initial bundle contains only the shell, login and landing page. An unknown path redirects to `/` rather than showing a 404 page.

The table makes the information architecture explicit:

| Path | Role | Screen |
| --- | --- | --- |
| `/login`, `/`, `/change-password` | public / any authenticated | Login, landing, password change |
| `/student`, `/student/assess/:id`, `/student/reports` | student | Home, running assessment, own reports |
| `/teacher`, `/teacher/reports`, `/teacher/class-results` | teacher | Own assessment, own reports, homeroom class results |
| `/admin/import`, `/admin/accounts`, `/admin/notifications`, `/admin/class-reports`, `/admin/llm`, `/admin/scales` | school_admin | Administration screens |

## The navigation guard

The guard runs in a fixed order and is written to avoid a redirect loop:

1. **Dirty-session recovery.** If the store has a token or role but not a *valid* pair, the session is cleared. This is the loop breaker: a stale `compassio_token` with a missing or unknown `compassio_role` previously made the landing page believe it was authenticated, then bounced to a role route, whose guard rejected it and sent it back — producing a page that appeared stuck on "redirecting".
2. **Login while authenticated** redirects to `/`.
3. **Public routes** pass through.
4. **No session** redirects to the login route.
5. **Role mismatch** redirects to `/`, where the home screen routes by role, rather than to a hard-coded destination.
6. Otherwise navigation proceeds.

This guard is a user-experience filter. It prevents an obviously wrong screen from rendering, but every API route re-checks identity and role on the server; clearing localStorage does not grant access to anything.

## Auth store and storage contract

The auth store keeps two pieces of state mirrored in `localStorage`:

- `compassio_token` — the JWT;
- `compassio_role` — the role string returned by login.

`isLoggedIn` only checks the token; `hasValidSession` additionally requires the role to be one of `school_admin`, `teacher` or `student`. Login writes both values; `clearSession` removes both; `logout` also removes `compassio_current_assessment`, the key used to resume an in-progress attempt. `setRole` exists for flows that must refresh the stored role.

Because the axios interceptor reads the token from `localStorage` rather than from the store, a page reload immediately restores authenticated requests without a bootstrap call.

## API client behaviour

One axios instance is configured with `baseURL: '/api'` and a 30-second timeout. Two interceptors do the work:

- **Request:** attach `Authorization: Bearer <token>` when a token exists.
- **Response:** on 401, clear the token, role and must-change flags and perform a hard navigation to `/login` — but only when the failing URL is not the login or change-password endpoint. Those two return 401 for business reasons (wrong password, wrong old password) and must be left to the page to display, otherwise a typo would eject the user to the login screen instead of showing an error.

The service modules on top (`authApi`, `assessApi`, `usersApi`, `notifyApi`, `reportApi`, `teacherApi`, `llmApi`, `scalesApi`, `importApi`) are thin typed wrappers. Binary downloads share helpers that parse `Content-Disposition` (including RFC 5987 `filename*=UTF-8''`) and save blobs.

## Notification store

The store fetches the unread count and the unread list, exposes `criticalUnread` as a computed filter, marks items read and refreshes the count. `pollAndAlert` compares the ids of unread critical notifications with the previous poll and plays a short beep when a new one appears, so an administrator notices an alert even while working on another screen. Audio failures are swallowed, which matters for browsers that block autoplay before user interaction.

## Tests and verification

There is no frontend unit-test suite; correctness is enforced by `vue-tsc` during the build and by manual/end-to-end use. The backend tests therefore carry the behavioural contract for anything the UI depends on, and the build is the frontend's quality gate.
