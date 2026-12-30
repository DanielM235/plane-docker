# Security audit — docker-compose.yml

This document records the security review of the Compose stack and the
disposition of each finding.  It is updated whenever the stack is audited.

## Summary

| # | Finding | Severity | Status |
|---|---------|----------|--------|
| 1 | `live` missing `LIVE_SERVER_SECRET_KEY` → crash-loop at 100% CPU | High | **Fixed** |
| 2 | `live` missing `REDIS_URL` → could not reach Redis | High | **Fixed** |
| 3 | No healthcheck on `worker`, `beat-worker`, `live` | Medium | **Fixed** |
| 4 | No CPU/memory/pids limits → runaway process exhaustion | High | **Fixed** |
| 5 | Backend/worker containers run as root | Medium | **Fixed** |
| 6 | `minio/minio:latest` unpinned and image removed from Docker Hub | Medium | **Fixed** (`pgsty/silo` pinned via `MINIO_TAG`) |
| 7 | `TRUSTED_PROXIES` default `0.0.0.0/0` | Low | **Fixed** (`private_ranges` default) |
| 8 | `read_only: true` not applied broadly | Low | **Fixed** (every service read-only + tmpfs) |
| 9 | Django `ALLOWED_HOSTS` defaulted to `*` | Medium | **Fixed** (explicit host list) |
| 10 | Mixed-content risk: `MINIO_ENDPOINT_SSL=0` under HTTPS | Medium | **Fixed** (default 1 + setup warning) |
| 11 | Unbounded Docker JSON logs | Medium | **Fixed** (log rotation on every service) |
| 12 | RabbitMQ 3.13 end-of-life (no security updates) | Medium | **Fixed** (RabbitMQ 4.2.9) |
| 13 | nginx config lacked HSTS/streaming/security headers | Medium | **Fixed** (new templates) |
| 14 | `.env` created with default umask | Low | **Fixed** (`chmod 600`) |

---

## Findings

### 1 & 2 — `live` missing required environment variables

- **Symptom:** the `live` service failed its startup environment validation
  (`LIVE_SERVER_SECRET_KEY` required) and looped, pinning a CPU core; after
  adding the key, it could not find Redis.
- **Fix:** the `live` service now receives `LIVE_SERVER_SECRET_KEY`,
  `CORS_ALLOWED_ORIGINS`, `REDIS_HOST`, `REDIS_PORT` and `REDIS_URL`, and the
  backend services receive the same `LIVE_SERVER_SECRET_KEY` (they must
  match).  `live` now also depends on `plane-redis` being healthy.

### 3 — Missing healthchecks

- **Fix:** `worker` and `beat-worker` now check the Celery process is alive
  (`pgrep -x celery`); `live` checks its Node server is listening on port 3000
  (`nc -z 127.0.0.1 3000`).  All other services already had healthchecks.

### 4 — No resource limits

- **Fix:** every service now has `deploy.resources.limits` with a CPU cap, a
  memory cap and a `pids` limit (fork-bomb protection).  Limits are tunable
  through `*_CPU_LIMIT` / `*_MEM_LIMIT` environment variables (see
  `docs/ENV_VARS.md`).  A spinning process can no longer consume more than its
  allotted CPU and will eventually be killed by its memory/pids ceiling.

### 5 — Containers run as root (fixed)

The backend services (`api`, `worker`, `beat-worker`, `migrator`) now run as
`user: nobody`.  The upstream image ships a world-writable `/code`, so logs
and Python bytecode caches still work.  This silences Celery's "superuser
privileges" warning and removes root from every long-running service.

The stateful infra services also run non-root: `plane-db` as `user: postgres`
and `plane-redis` as `user: valkey` (uid 999, same as the former redis user).
Web, space, admin and live run as `user: nobody`; the Caddy images no longer
need nginx capability switches.

### 6 — `minio/minio:latest` (fixed)

The MinIO Docker Hub organization was removed; Plane CE now ships
`pgsty/silo`, a storage-compatible fork.  `plane-minio` runs
`pgsty/silo:${MINIO_TAG:-RELEASE.2026-10-15T00-00-00Z}` — a dated, immutable
tag — while keeping the `miniodata` volume and `/data` mount path.

### 7 — `TRUSTED_PROXIES=0.0.0.0/0` (fixed)

`TRUSTED_PROXIES` now defaults to `private_ranges`; Caddy only trusts
`X-Forwarded-*` headers coming from the private Docker bridge (host nginx).
Add your load balancer/CDN ranges explicitly if you add another hop.

### 8 — `read_only: true` (fixed)

Every service now runs with `read_only: true` and minimal explicit `tmpfs`
mounts (`/tmp`, backend log/static directories, Caddy `/config`/`/data`,
Postgres `/var/run/postgresql`, RabbitMQ log/conf directories).  Writable
state remains confined to named volumes (`pgdata`, `redisdata`, `mqdata`,
`miniodata`).  The integration suite and `test_11` validate first boot under
these constraints.

### 9 — `ALLOWED_HOSTS` (fixed)

The API now receives an explicit `ALLOWED_HOSTS` list:
`${ALLOWED_HOSTS:-<DOMAIN_NAME>,localhost,127.0.0.1,api}`.  `localhost` and
`127.0.0.1` serve container healthchecks; `api` is required for the live
service's server-to-server calls.  `setup.sh --domain` updates the value.

### 10 — Object-storage URL protocol (fixed)

`MINIO_ENDPOINT_SSL` defaults to `1` in `.env.example` so presigned upload and
download URLs use `https://` when Plane is served over TLS (the internal
`AWS_S3_ENDPOINT_URL` stays HTTP on the Docker network).  `setup.sh start`
and `upgrade` warn when `WEB_URL` is HTTPS but `MINIO_ENDPOINT_SSL` is not 1.

### 11 — Log rotation (fixed)

Every container uses `logging` with `max-size` / `max-file`
(`LOG_MAX_SIZE=10m`, `LOG_MAX_FILE=5` by default), preventing a log flood
from filling the host disk.

### 12 — RabbitMQ 3.13 EOL (fixed)

`plane-mq` moves to `rabbitmq:4.2.9-management-alpine` (the line documented
by Plane).  The data-directory migration is one-way; queue messages are
ephemeral.  `hostname:` is now fixed per container so RabbitMQ keeps a stable
node identity across recreations.

### 13 — nginx reverse proxy (fixed)

The production template (`nginx/templates/plane.conf.template`) enforces
TLS/Certbot, HSTS and security headers, hides upstream server headers,
forwards `X-Forwarded-*` and WebSocket upgrades through a shared map,
disables response buffering for SSE streaming, and bounds request bodies via
`NGINX_CLIENT_MAX_BODY_SIZE`.  The test nginx container uses the HTTP-only
mirror (`plane-http.conf.template`) with identical proxy behaviour.

### 14 — `.env` permissions (fixed)

`setup.sh install` now creates `.env` with mode `600`, since it contains
Django, database, broker and object-storage secrets.

---

## Already in place (verified)

- `security_opt: [no-new-privileges:true]` on every service.
- `cap_drop: [ALL]` on every service (minimal `cap_add` only where the image
  requires it: `CHOWN`/`SETUID`/`SETGID` for RabbitMQ, `NET_BIND_SERVICE` for
  the proxy's port 80).
- Read-only root filesystems and non-root users wherever supported.
- Only `plane-proxy` publishes a host port, and only on loopback.
- No hard-coded secrets in the Compose file; all values come from `.env`.
- `.env` is gitignored and mode 600; `setup.sh install` generates strong hex
  secrets and replaces every `CHANGE_ME_*` placeholder.
- Rate limits (`API_KEY_RATE_LIMIT`, `AUTHENTICATION_RATE_LIMIT`,
  `WEB_ASSET_RATE_LIMIT`, `ADMIN_ASSET_RATE_LIMIT`) and webhook SSRF
  allow-lists (`WEBHOOK_ALLOWED_IPS`, `WEBHOOK_ALLOWED_HOSTS`,
  `WEBHOOK_DISALLOWED_DOMAINS`) are wired and documented.
- Short `SIGNED_URL_EXPIRATION` configurable; login/OAuth enable flags
  documented for first-boot hardening.
