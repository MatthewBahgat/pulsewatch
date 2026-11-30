# Implementation status

Current phase: **Core monitoring, scheduled performance audits, performance trends/regressions, notification delivery, bounded worker recovery, and browser-verified dashboard workflows are implemented locally.** In-app and email preferences are available; email is asynchronously queued to a dedicated worker and captured by local Mailpit.

Phase 0 design is in `docs/` (ADRs 0001-0003, data model, API contract); Phase 1 is complete.

## Done

- FastAPI app factory, settings, structured logging, request-ID middleware, CORS
- SQLAlchemy 2 models and Alembic migrations
- `/health/live` and `/health/ready` (database + Redis)
- Docker Compose for PostgreSQL, Redis, API, workers, isolated Lighthouse runner, and egress proxy
- URL policy: HTTP(S)-only, credential rejection, normalization, public DNS enforcement and connection-time redirect validation
- Responsive React/Vite dashboard with readiness indicators, saved websites, incidents, and alerts
- Development dashboard starts without a sign-in screen and uses a local-only session; protected API routes remain scoped to the selected workspace
- Website and report dialogs cap to viewport height and scroll internally on short windows
- Website registration and CRUD, uptime scheduler/worker, incident transitions, and manual checks
- On-demand Lighthouse test submission, persisted normalized metrics and report artifacts, status polling, and report display
- Independent recurring Lighthouse schedules per website, with six-hour minimum interval, profile/category selection, scheduler leases, and scheduled test rows
- Transient Lighthouse runner failures retry up to three attempts; expired running-job leases are re-dispatched and ultimately fail with `worker_lost`; pending on-demand and scheduled jobs recover after a queue publish interruption
- Scheduled uptime tasks carry a schedule-slot key with a database uniqueness constraint, and the dispatcher rolls back the schedule advance if broker publishing fails
- Redis visibility timeout exceeds the longest Lighthouse task time limit, preventing premature broker redelivery
- Owner-scoped website performance history API with optional mobile/desktop filtering
- Website detail history panel with profile-specific Lighthouse metric charts, uptime response-time chart, saved configuration, and loading/error/empty states
- Deterministic performance regression detection from the median of five comparable prior runs; opens after two of the latest three fall beyond the 15%/10-point noise band and sends one deduplicated in-app alert
- Recovery transition closes an open performance regression incident after three comparable scores return within the noise band
- Account-scoped notification preferences API and Settings controls for in-app/email channels
- Channel-specific incident transition outbox with deduplication; email messages are asynchronously dispatched, retried up to four attempts, and delivered by the notifications worker
- Local Mailpit SMTP/UI service for development email testing
- Readiness verifies each worker's actual queue and includes the notification worker
- Email/password authentication with Argon2, short-lived JWT access tokens, rotating HttpOnly refresh sessions, logout, and `/me`
- Per-user ownership and isolation for websites, performance tests, dashboard data, incidents, and alerts
- Development-only local session endpoint opens the sole existing account workspace when one exists; account login routes remain disabled from the dashboard UI
- Playwright browser flow covers registration, adding a URL, website history and empty states, pause/resume persistence across reload, Quick Test submission/status, and report display
- Lighthouse audit soft timeout is explicitly set to 225 seconds (240-second hard limit), so the default 35-second worker soft limit cannot prematurely interrupt audits
- First-account migration of legacy local-preview workspace data, preserving existing monitors

## Verified

- Backend suite: **90 passed** (one Starlette/httpx deprecation warning); Ruff lint and format checks clean inside the API container
- Frontend production build succeeds
- Live browser at `http://localhost:5173` opens the dashboard directly at 100% zoom; API and worker stack is healthy
- Auth route tests cover registration, login, refresh rotation, logout, invalid credentials, password rules, legacy data migration, and cross-account isolation
- Full Lighthouse API-to-runner workflow previously completed with persisted report retrieval
- Scheduler/recovery tests verify due jobs dispatch once per enabled profile, skip paused websites, reclaim stale worker and pending queue leases, cap repeated worker loss, retry transient runner failures, and prevent duplicate scheduled uptime checks
- Performance history API tests cover profile filtering and cross-account access denial
- Regression tests cover minimum baseline size, 2-of-3 threshold, incident creation, and one-open-incident deduplication
- Notification tests cover preferences, per-channel outbox selection, dispatcher leasing, SMTP success/failure handling, and excluding email rows from the in-app alert feed
- Frontend production build passes with website detail history, notification preference controls, and incident notification labeling
- `/health/ready` verifies database, Redis, and all three specific worker queues as healthy
- Local Mailpit web UI returns HTTP 200; SMTP responds to a protocol NOOP; notification worker registered its send/dispatch tasks and Beat dispatched the email dispatcher
- Playwright dashboard E2E passes at 1280×720 and verifies the add-website dialog fits inside the viewport; Quick Test UI uses an isolated API fixture, while the actual API-to-runner artifact workflow was verified separately

## Verification boundary

- The browser E2E run uses a dedicated test account/database and does not sign into or modify an existing user account

## Decisions and constraints

See ADRs 0001-0003. The browser runner is isolated behind an egress proxy; the MVP has no teams and uses a single probe location. Website and test routes require authentication in all environments; development bootstraps a workspace session without prompting for login. Access tokens remain in memory; refresh tokens are held in HttpOnly cookies. Local development uses Mailpit. SMTP STARTTLS and optional username/password authentication are supported for a trusted relay.

## Known issues

- Starlette's TestClient emits an httpx deprecation warning.
- Local Windows Python launcher references a missing Anaconda installation; backend checks run in Docker as documented.
- Lighthouse targets can take up to 210 seconds; worker soft and hard time limits are 225 and 240 seconds respectively.
- URL validation rejects unsafe targets before queueing; the uptime connector pins validated addresses at connection time and browser traffic exits through the DNS-checking proxy.

## Run locally

Start backend services with `docker compose up -d --build`, then run the dashboard from `frontend` with `npm run dev`. Open `http://localhost:5173`; development starts directly in the local workspace. API docs are at `http://localhost:8000/docs`.
