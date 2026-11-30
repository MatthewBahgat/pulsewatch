# ADR 0002: SSRF threat model and enforcement boundary

Status: accepted; URL validation, connection-time enforcement, and browser egress controls are
implemented for the local monitoring workflows.

## Threat model
Attacker: an authenticated user submitting URLs, or a site they control that redirects, rebinds
DNS, or loads subresources toward internal targets.
Targets: Postgres, Redis, MinIO on the Docker network; cloud metadata (169.254.169.254 and IPv6
equivalents); host localhost; other private ranges.
Vectors: direct internal IPs (decimal/octal/hex forms, IPv4-mapped IPv6), hostnames resolving to
private IPs, redirects to internal addresses, DNS rebinding, browser subresources/iframes/JS.

## Enforcement layers
1. Input validation (API): http/https only, no embedded credentials, normalization, port policy,
   resolve and check every address. Fast-fail and good errors; NOT the security boundary.
2. Connection-time enforcement (uptime checks): custom resolver validates every address and the
   connection is pinned to the validated IP, preserving Host and TLS SNI. Every redirect hop is
   revalidated; redirect count and response size are capped.
3. Network-level enforcement (browser): the Lighthouse runner can only egress through the local
   CONNECT proxy. It resolves every destination, rejects the whole answer set if any address is
   non-public, then connects to a selected validated public IP. HTTPS preserves browser-side TLS
   hostname verification inside the tunnel.
4. Segmentation: the runner container has no secrets and no route to Postgres, Redis or MinIO
   (`internal: true` network; only the proxy has external connectivity). The worker that
   orchestrates audits talks to the runner over an HTTP API.
5. Current local-workspace quotas allow two active tests and ten submissions per hour. Per-user
   and per-target-host quotas should replace these defaults when authentication is implemented.

A string check or a single DNS lookup is not considered sufficient. Layers 2 and 3 are the real
controls and each gets a dedicated test suite (internal IPs, rebinding via a controlled
resolver, redirect chains, metadata addresses).

## Known gap
No domain-ownership verification in the MVP. Revisit before any public launch.

The API-side validator normalizes HTTP(S) URLs and rejects non-public DNS answers. The uptime
connector pins validated IPs and revalidates each redirect. The browser proxy independently
resolves and pins every connection, covering redirects and subresources. The runner is on isolated
internal networks and has resource limits. Authentication and ownership verification remain
required before production exposure.
