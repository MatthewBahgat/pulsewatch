# Data model

```
users 1──* websites 1──1 monitoring_configs
                 │  1──1 website_states
                 ├──* uptime_checks
                 ├──* performance_tests 1──1 performance_metrics
                 │                      1──* audit_issues
                 └──* incidents 1──* notifications *──1 users
users 1──* notification_preferences
users 1──* performance_tests (requested_by_user_id; includes on-demand and scheduled runs)
```

Source of truth: `backend/app/models/`. Migration: `backend/migrations/versions/`.

## Decisions
- UUID primary keys, except `uptime_checks` (BigInteger identity; high volume).
- Enums are VARCHAR + CHECK constraints, not native PostgreSQL enums (easier to migrate).
- `website_states` holds derived current status so dashboards do not scan history.
- Websites are soft-deleted (`deleted_at`); a purge job (later phase) removes history and
  MinIO artifacts. History tables cascade on purge.
- One-off tests have `website_id = NULL`.
- In-app alerts are `notifications` rows with `channel = 'in_app'` (`read_at` tracks read state).

## Database-enforced invariants (tested)
- One open incident per (website, incident type) - partial unique index.
- Unique notification `deduplication_key`.
- One monitoring config per website; interval/threshold/timeout range checks.
- One active registration per (owner, URL); case-insensitive unique email.

## Indexes
- `uptime_checks (website_id, checked_at DESC)` - history and charts
- Unique partial index on `(website_id, scheduled_for)` when `scheduled_for IS NOT NULL` - prevents a duplicate scheduled check after broker redelivery
- `monitoring_configs (next_uptime_run_at) WHERE uptime_enabled` and the performance equivalent -
  scheduler
- `performance_tests (website_id, device_profile, completed_at DESC)` - baselines
- `performance_tests (status, locked_until)` - stale job recovery
- `performance_tests (requested_by_user_id, created_at DESC)` - quotas
- `incidents (website_id, started_at DESC)`, `notifications (user_id, created_at DESC)`

## Volume
At 5-minute checks: ~288 rows/day and ~105k rows/year per site. Plan: retention window plus
rollups (Phase 3); time partitioning only if measurements justify it.
