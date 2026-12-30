# Changelog

This file tracks every change to the plane-docker configuration wrapper.
It is used to generate commit messages when merging feature branches.

## 1.2.0 — Plane CE v1.5.3, Silo/Valkey/RabbitMQ 4.2, hardened Compose and nginx (2026-12-29)

### Changed
- **Plane CE updated to v1.5.3** (latest stable, 2026-12-21).
  Added migration steps `v1.4.2`, `v1.4.3`, `v1.5.0`, `v1.5.1`, `v1.5.2`
  and `v1.5.3` to `releases/order.txt`, with matching `releases/*.env`
  overrides and `docs/releases/*.md` notes.  `.env.example` now pins
  `APP_RELEASE=v1.5.3`.
- **Object storage image:** `plane-minio` now runs
  `pgsty/silo:${MINIO_TAG:-RELEASE.2026-10-15T00-00-00Z}` because
  `minio/minio` is no longer published on Docker Hub.  Silo is storage- and
  API-compatible; the `miniodata` volume and `/data` mount path are unchanged.
- **Redis → Valkey:** `plane-redis` now runs
  `valkey/valkey:${VALKEY_TAG:-7.2.11-alpine}` as `user: valkey` (same uid
  999 as the former redis user; RDB data compatible), matching Plane CE.
- **RabbitMQ 4.2:** `plane-mq` now runs
  `rabbitmq:${RABBITMQ_TAG:-4.2.9-management-alpine}` (3.13 is EOL).  Note
  the `mqdata` upgrade is one-way; queue messages are ephemeral.
- **PostgreSQL:** updated to `postgres:${POSTGRES_TAG:-15.20-alpine}` with
  configurable `POSTGRES_MAX_CONNECTIONS`.
- **nginx templates overhauled:**
  - `nginx/templates/plane.conf.template` is now a full Debian 12 production
    site block: TLS/Certbot certificates, HTTP→HTTPS redirect, ACME challenge
    passthrough, HSTS and security headers, shared WebSocket upgrade map,
    streaming (`proxy_buffering off`), forwarded headers, and configurable
    `client_max_body_size`.
  - `nginx/templates/plane-http.conf.template` is the HTTP-only mirror used by
    the test container and for pre-Certbot bootstrap.
  - `nginx/snippets/00-plane-map.conf` provides the shared WebSocket map.
- **Plane v1.5.x environment variables** wired and documented:
  `ALLOWED_HOSTS`, `NUM_PROXIES=2` (host nginx + Caddy), `TRUSTED_PROXIES=private_ranges`,
  `API_KEY_RATE_LIMIT`, `AUTHENTICATION_RATE_LIMIT`, `WEB_ASSET_RATE_LIMIT`,
  `ADMIN_ASSET_RATE_LIMIT`, `WEBHOOK_ALLOWED_IPS`, `WEBHOOK_ALLOWED_HOSTS`,
  `WEBHOOK_DISALLOWED_DOMAINS`, `SIGNED_URL_EXPIRATION`, `REDIS_SSL_CERT_REQS`,
  `REDIS_SSL_CA_CERTS`, retention variables, auth/OAuth enable flags, and
  `MINIO_ENDPOINT_SSL=1` default for HTTPS deployments.
- `compose` refactored with shared YAML anchors for backend env; `DATABASE_URL`,
  `REDIS_URL` and `AMQP_URL` overrides are now honoured.

### Added (Compose hardening)
- Read-only root filesystems (`read_only: true`) with explicit `tmpfs` mounts
  on every service; non-root `user:` for web, space, admin and live.
- Docker log rotation (`LOG_MAX_SIZE` / `LOG_MAX_FILE`) on every service.
- CPU/memory **reservations** alongside limits for every service.
- `hostname:` set alongside `container_name:` for every service (stable
  RabbitMQ node identity across recreations).
- Healthchecks improved: documented load-balanced `/live/health/` probe for
  `live`, curl probes for web/admin/space/minio/proxy, `valkey-cli ping`.
- `plane-proxy` now waits for `live` to be healthy; worker/beat-worker wait
  for `plane-minio`.
- `setup.sh`: `.env` created mode 600; `--domain` updates `ALLOWED_HOSTS` and
  `MINIO_ENDPOINT_SSL`; warns when `WEB_URL` is HTTPS but
  `MINIO_ENDPOINT_SSL` is not 1; backup helper image configurable via
  `BACKUP_HELPER_IMAGE`.
- Tests updated/added for the new release path, Silo/Valkey images, read-only
  services, logging, reservations and setup.sh hardening.

### Fixed
- **stale test-runner image on upgrade:** `./setup.sh test` (and therefore
  `./setup.sh upgrade` with tests enabled) now passes `--build` to
  `docker compose run`.  Previously Compose reused the cached `test-runner`
  image built from an older checkout, so upgrade tests asserted outdated
  release paths and failed.
- **test overlay restarting production containers:** `docker-compose.test.yml`
  no longer overrides `api`'s `ALLOWED_HOSTS`.  `nginx-test` rewrites the
  forwarded `Host` header to `${NGINX_SERVER_NAME}` (already allowed), so
  running tests no longer recreates the API and its dependants.  `setup.sh`
  now warns when `ALLOWED_HOSTS` is set without the configured `DOMAIN_NAME`.
- **HTTP 429 on Plane v1.5.0/v1.5.1:** documented that those releases
  hardcode 300 static-asset requests/minute per client IP in the web/admin
  Caddyfiles and ignore `WEB_ASSET_RATE_LIMIT`/`ADMIN_ASSET_RATE_LIMIT`
  (fixed upstream in v1.5.2, default 3000/minute).  Added notes to release
  steps v1.5.0–v1.5.2, `.env.example`, `docs/ENV_VARS.md` and
  `docs/TROUBLESHOOTING.md` (including the nginx `http2` deprecation warning
  and stale `Connection refused` logs during upgrades).
- **nginx template render instructions:** use `| sudo tee /etc/nginx/sites-available/plane`
  instead of a plain shell redirection (which fails with permission denied for
  non-root users).  Fixed in the template header and `docs/ARCHITECTURE.md`.
- **v1.4.x upgrade compatibility for web/admin:** Plane <= v1.4.3 still runs
  nginx inside the `web` and `admin` images (Caddy only starts in v1.5.0).
  Under `read_only: true` nginx failed with
  `mkdir() "/var/cache/nginx/client_temp" failed (30: Read-only file system)`.
  Both services now mount writable `tmpfs` at `/var/cache/nginx` and `/run`
  (mode 1777), which is harmless for the Caddy-based v1.5.x images and lets
  the stepwise migration through v1.4.x complete.

### Documentation
- Updated `README.md`, `docs/ARCHITECTURE.md`, `docs/ENV_VARS.md`,
  `docs/MIGRATION.md`, `docs/SECURITY_AUDIT.md`, `docs/BACKUP_RESTORE.md`,
  `docs/TROUBLESHOOTING.md` and added release notes for `v1.4.2`–`v1.5.3`.

## 1.1.0 — stepwise Plane migration, backup/restore (2026-08-20)

### Added
- `releases/` directory with per-release configuration overrides
  (`v1.2.3`, `v1.3.0`, `v1.3.1`, `v1.4.0`, `v1.4.1`) and the canonical
  migration order in `releases/order.txt`.
- `./setup.sh backup` — dumps PostgreSQL and archives the MinIO file volume
  into a timestamped directory under `BACKUP_DIR`.
- `./setup.sh restore <backup-dir>` — restores a backup (database + files).
- `./setup.sh upgrade [--to VERSION] [--skip-tests]` — stepwise migration
  through the release order, with a backup before every step and the
  integration test suite run after every step by default.
- New `.env` variables: `BACKUP_DIR`, `BACKUP_RETENTION_DAYS`.
- Documentation: `docs/MIGRATION.md`, `docs/BACKUP_RESTORE.md`, and per-step
  release notes under `docs/releases/`.
- Tests: `tests/test_07_backup.py`, `tests/test_08_upgrade.py`,
  `tests/test_09_releases.py`, plus a shared `tests/support.py` helper.

### Fixed (production hardening)
- `live` service: added the required `LIVE_SERVER_SECRET_KEY` (which caused a
  100%-CPU crash-loop when missing) and `REDIS_URL`/`REDIS_HOST`/`REDIS_PORT`
  (live could not find Redis), plus a `plane-redis` health dependency.
- Backend services (`api`, `worker`, `beat-worker`, `migrator`) now share the
  same `LIVE_SERVER_SECRET_KEY` as `live`.
- Added healthchecks to `worker`, `beat-worker` and `live`.
- Added CPU / memory / pids resource limits to every service (tunable via
  `*_CPU_LIMIT` / `*_MEM_LIMIT` environment variables).
- `setup.sh install` now generates `LIVE_SERVER_SECRET_KEY`.
- `plane-db` now runs as `user: postgres` (instead of relying on `cap_add`)
  so `cap_drop: [ALL]` no longer blocks PostgreSQL's first-boot
  `chown`/`chmod`/`su-exec` privilege switch ("chmod … Operation not
  permitted" fix).  `plane-redis` uses the same pattern (`user: redis`).
- Backend services (`api`, `worker`, `beat-worker`, `migrator`) now run as
  `user: nobody` — silences Celery's "superuser privileges" warning and
  removes root from every long-running service.
- `setup.sh install` now warns when `vm.overcommit_memory` is not `1` on the
  host (required by Redis for reliable background saves); documented in
  `docs/TROUBLESHOOTING.md`.
- Added `tests/test_11_db_first_boot.py` — boots `postgres:15.7-alpine` as
  `user: postgres` with `cap_drop: [ALL]` against a **fresh** volume and
  asserts a successful `initdb`/first start (the Docker socket is mounted
  into the test-runner for this; the test skips if it is unavailable).

### Added (hardening docs)
- `docs/SECRET_ROTATION.md` and `docs/SECURITY_AUDIT.md`.
- `tests/test_10_compose_audit.py` (static Compose audit) and a
  `LIVE_SERVER_SECRET_KEY` generation test in `test_06_setup_sh.py`.

### Changed
- `VERSION` bumped to `1.1.0`.
- `.env.example` baseline `APP_RELEASE` aligned to `v1.2.3`.
- `README.md` and `docs/ENV_VARS.md` updated for the new commands, variables,
  and hardening.

## 1.0.0 — initial production stack

- Initial production Docker Compose configuration for Plane CE v1.2.1.
- `setup.sh` with `install`, `start`, `stop`, `restart`, `pull`, `migrate`,
  `status`, `test`, `logs`.
- nginx templates, pytest integration suite (26 tests), and core docs.
