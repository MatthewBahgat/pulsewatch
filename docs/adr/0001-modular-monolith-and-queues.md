# ADR 0001: Modular monolith with separately deployed workers

Status: accepted (Phase 0)

## Decision
- One FastAPI codebase (`backend/app`) with separated layers: `api/` (HTTP), `services/` (domain
  logic), `models/` (persistence), `tasks/` (Celery entry points). Workers are separate processes
  built from the same codebase.
- PostgreSQL is the source of truth for job state and results. Redis is the Celery broker only.
- Four queues: `uptime`, `performance`, `analysis`, `notifications`, each with its own worker
  concurrency. Lighthouse jobs must not starve uptime checks.
- Full Lighthouse JSON lives in S3-compatible storage (MinIO); normalized metrics live in Postgres.
- Rejected for the MVP: Kubernetes, Kafka, microservices.

## Scheduling and reliability
- One Celery Beat instance runs dispatchers every 15-30s. They select due `monitoring_configs`
  with `FOR UPDATE SKIP LOCKED`. Performance schedules create pending test rows and lease them
  before enqueue; uptime schedules publish while holding the config lock and commit the schedule
  advance only after successful broker publication.
- Performance audits are inserted as `pending` rows in the same transaction as the schedule
- advance; a reaper re-dispatches expired pending leases. Running browser jobs hold a lease
  (`locked_until`), retry transient errors or worker loss up to three attempts, then fail with a
  sanitized `worker_lost` category. The Redis visibility timeout is longer than Lighthouse's task
  time limit.
- Scheduled uptime checks carry their schedule timestamp and a unique `(website_id, scheduled_for)`
  key, making duplicate broker delivery idempotent.
- Incidents: partial unique index guarantees one open incident per website and type. Open after N
  consecutive failures (default 3), resolve after M consecutive successes (default 2).
- Notifications: unique `deduplication_key` (`incident:{id}:{transition}:{channel}`).
- All timestamps are UTC (`timestamptz`).

## Consequences
- Simple to run and debug; scaling means adding worker containers per queue.
- Single probe location in the MVP: a regional network fault can look like an outage. The
  consecutive-failure threshold mitigates this; multi-region probes are out of scope.
