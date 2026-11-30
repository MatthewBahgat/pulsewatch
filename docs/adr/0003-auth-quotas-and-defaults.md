# ADR 0003: Authentication, quotas and product defaults

Status: accepted (Phase 0), adjustable

- Auth: own email + password (argon2); short-lived JWT access token and httpOnly refresh cookie.
  No teams or roles. Login required for all testing (no anonymous quick tests).
- Quotas (adjustable): 10 websites per user; minimum uptime interval 60s (default 300s);
  minimum performance interval 1h (default 6h); 20 on-demand tests per day; 2 concurrent per user.
- Retention (finalized in Phase 3): raw uptime checks 30-90 days, then hourly/daily rollups;
  Lighthouse reports kept for a limited time.
- Regression detection: compare Lighthouse performance scores only across the same website,
  device profile, and category configuration. Use the median of five prior completed runs and a
  noise band of the greater of 10 score points or 15% of baseline. Open an incident when two of
  the latest three scores fall below the band; resolve after three consecutive comparable scores
  return within the band. Lab metrics are never presented as field data; TBT is never labelled INP.
- Local development: Docker Desktop (WSL2), PowerShell commands, Mailpit for email.
