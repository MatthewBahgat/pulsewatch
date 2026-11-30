# API contract (MVP draft)

Base path `/api/v1`, OpenAPI at `/docs`. Errors share one JSON shape:
`{code, message, details, request_id}`. Lists use cursor pagination. Async endpoints return
`202` with `{id, status, status_url}` (and a `Location` header). Every query is scoped to the
authenticated owner; owner IDs are never accepted from clients. Responses that show monitoring
data include `last_updated_at` and `stale`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`; `GET /auth/me` |
| Tests | `POST /tests` (url, device, categories) -> 202; `GET /tests/{id}`; `GET /tests/{id}/report` |
| Websites | `POST/GET /websites`; `GET/PATCH/DELETE /websites/{id}` (PATCH covers pause/resume and config); `POST /websites/{id}/check` -> 202; `GET /websites/{id}/history`; `GET /websites/{id}/performance-history` (`profile`, `limit`); `GET /websites/{id}/incidents` |
| Incidents | `GET /incidents/{id}` |
| Dashboard/alerts | `GET /dashboard/overview`; `GET /alerts`; `PATCH /alerts/{id}` |
| Preferences | `GET/PUT /me/notification-preferences` |
| Ops (unversioned) | `GET /health/live`, `GET /health/ready` |

Implemented routes also include dashboard overview/history, incident/alert history and updates,
website CRUD and manual checks, and the on-demand Lighthouse test APIs. `POST /websites` and
`PATCH /websites/{id}` also accept `performance_enabled`, `performance_interval_seconds`,
`mobile_enabled`, `desktop_enabled`, and `performance_categories`. Due schedules create independent
scheduled test rows for each enabled profile; the performance worker executes them on its own queue.
`GET /websites/{id}/performance-history` returns scheduled and on-demand runs with normalized
metrics; `profile=mobile|desktop` filters to comparable device runs. `GET/PUT /me/notification-preferences`
returns or updates `{in_app_enabled, email_enabled}`. Incident
transitions create channel-specific deduplicated delivery rows; enabled email rows are leased and
dispatched to the notifications queue, then retried by the periodic dispatcher after delivery
failures. Authentication routes are
implemented under `/api/v1/auth`; protected website, dashboard, alert, incident, and test routes
require a bearer access token. Refresh sessions rotate through an HttpOnly cookie. The first
registered account adopts records owned by the legacy local-preview user.

`POST /api/v1/tests` accepts `{url, device_profile, categories}` and returns `202` with a test ID
and status URL. `GET /api/v1/tests` lists the latest 50 jobs, `GET /api/v1/tests/{id}` returns
state and normalized metrics, and `GET /api/v1/tests/{id}/report` returns the full JSON artifact
after completion. Two jobs may run at once; up to ten may be submitted per hour per workspace.

The API rejects unsafe targets before queueing. The isolated browser runner has no direct Internet
route; redirects and subresources can exit only through a proxy that validates all DNS answers
and connects directly to a public address.
