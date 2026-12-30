"""
test_10_compose_audit.py — Static security/config audit of docker-compose.yml.

Parses the production Compose file and asserts the invariants that prevent
the regressions reported in production (missing live env vars, missing
healthchecks, missing resource limits).  Uses PyYAML.
"""

from pathlib import Path

import pytest
import yaml

COMPOSE_FILE = Path("/project/docker-compose.yml")
TEST_COMPOSE_FILE = Path("/project/docker-compose.test.yml")

# Services that must all carry a deploy.resources.limits block.
ALL_SERVICES = [
    "migrator",
    "api",
    "worker",
    "beat-worker",
    "web",
    "space",
    "admin",
    "live",
    "plane-proxy",
    "plane-db",
    "plane-redis",
    "plane-mq",
    "plane-minio",
]

# Services whose environment must include the live-server secret so the
# backend and the realtime service share the same key.
BACKEND_SERVICES = ["migrator", "api", "worker", "beat-worker"]


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(COMPOSE_FILE.read_text())


def _env(svc: dict) -> dict:
    return svc.get("environment", {}) or {}


def _limits(svc: dict) -> dict:
    return svc.get("deploy", {}).get("resources", {}).get("limits", {}) or {}


class TestTestOverlay:
    """The test overlay must not modify any base service."""

    def test_overlay_does_not_override_base_services(self):
        base = yaml.safe_load(COMPOSE_FILE.read_text())
        overlay = yaml.safe_load(TEST_COMPOSE_FILE.read_text())
        overridden = set(base["services"]) & set(overlay["services"])
        assert not overridden, (
            "docker-compose.test.yml overrides base service(s) "
            f"{sorted(overridden)}; Compose would recreate those containers "
            "and their dependants on every test run"
        )


class TestLiveService:
    """The live service must have everything it needs to boot cleanly."""

    def test_live_has_server_secret(self, compose):
        assert "LIVE_SERVER_SECRET_KEY" in _env(compose["services"]["live"])

    def test_live_has_redis_config(self, compose):
        env = _env(compose["services"]["live"])
        assert "REDIS_URL" in env, "live must have REDIS_URL"
        assert "REDIS_HOST" in env
        assert "REDIS_PORT" in env

    def test_live_depends_on_redis_healthy(self, compose):
        deps = compose["services"]["live"].get("depends_on", {})
        assert deps.get("plane-redis", {}).get("condition") == "service_healthy"

    def test_live_has_healthcheck(self, compose):
        assert compose["services"]["live"].get("healthcheck", {}).get("test")


class TestBackendSecret:
    """Every backend service must share LIVE_SERVER_SECRET_KEY with live."""

    @pytest.mark.parametrize("service", BACKEND_SERVICES)
    def test_backend_has_server_secret(self, compose, service):
        assert "LIVE_SERVER_SECRET_KEY" in _env(compose["services"][service])


class TestHealthchecks:
    """No long-running service may ship without a healthcheck."""

    @pytest.mark.parametrize("service", ["worker", "beat-worker", "live"])
    def test_service_has_healthcheck(self, compose, service):
        hc = compose["services"][service].get("healthcheck", {})
        assert hc.get("test"), f"{service} must define a healthcheck"


class TestResourceLimits:
    """Every service must be capped to prevent runaway CPU/memory/pids."""

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_service_has_cpu_memory_pids_limits(self, compose, service):
        limits = _limits(compose["services"][service])
        assert "cpus" in limits, f"{service} is missing a CPU limit"
        assert "memory" in limits, f"{service} is missing a memory limit"
        assert "pids" in limits, f"{service} is missing a pids limit"


class TestHardening:
    """Every service must be hardened (no-new-privileges + cap_drop ALL)."""

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_security_opt(self, compose, service):
        opts = compose["services"][service].get("security_opt", [])
        assert "no-new-privileges:true" in opts, f"{service} missing security_opt"

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_cap_drop_all(self, compose, service):
        caps = compose["services"][service].get("cap_drop", [])
        assert "ALL" in caps, f"{service} must drop all capabilities"

    def test_db_runs_as_postgres_user(self, compose):
        """plane-db must run as postgres so cap_drop ALL does not block its
        first-boot chown/chmod/su-exec privilege switch."""
        assert compose["services"]["plane-db"].get("user") == "postgres"

    def test_redis_runs_as_valkey_user(self, compose):
        assert compose["services"]["plane-redis"].get("user") == "valkey"

    @pytest.mark.parametrize(
        "service",
        ["api", "worker", "beat-worker", "migrator", "web", "space", "admin", "live"],
    )
    def test_backend_runs_non_root(self, compose, service):
        user = compose["services"][service].get("user")
        assert user and user not in ("root", "0"), (
            f"{service} must run as a non-root user, got {user!r}"
        )

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_read_only_root_filesystem(self, compose, service):
        assert compose["services"][service].get("read_only") is True, (
            f"{service} should run with read_only: true"
        )

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_container_hostname_set(self, compose, service):
        hostname = compose["services"][service].get("hostname", "")
        assert "${COMPOSE_PROJECT_NAME}" in hostname, (
            f"{service} must set hostname with the project prefix"
        )

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_logging_rotation_configured(self, compose, service):
        logging = compose["services"][service].get("logging")
        assert logging, f"{service} must configure logging rotation"

    @pytest.mark.parametrize("service", ALL_SERVICES)
    def test_resource_reservations_configured(self, compose, service):
        reservations = (
            compose["services"][service]
            .get("deploy", {})
            .get("resources", {})
            .get("reservations", {})
        )
        assert "cpus" in reservations and "memory" in reservations, (
            f"{service} must define CPU and memory reservations"
        )


class TestServiceImagesAndSecurityDefaults:
    """Ancillary images and security-sensitive defaults must stay hardened."""

    def test_minio_replaced_by_silo(self, compose):
        image = compose["services"]["plane-minio"]["image"]
        assert "pgsty/silo" in image
        assert "minio/minio" not in image
        assert ":latest" not in image

    def test_no_floating_latest_image_tag(self, compose):
        for name, svc in compose["services"].items():
            image = svc.get("image", "")
            assert not image.endswith(":latest"), f"{name} uses a floating latest tag"

    def test_redis_uses_valkey(self, compose):
        assert "valkey" in compose["services"]["plane-redis"]["image"]

    def test_api_security_env(self, compose):
        env = _env(compose["services"]["api"])
        for key in (
            "NUM_PROXIES",
            "ALLOWED_HOSTS",
            "API_KEY_RATE_LIMIT",
            "AUTHENTICATION_RATE_LIMIT",
            "WEBHOOK_ALLOWED_IPS",
            "WEBHOOK_ALLOWED_HOSTS",
            "MINIO_ENDPOINT_SSL",
            "SIGNED_URL_EXPIRATION",
        ):
            assert key in env, f"api is missing security variable {key}"

    def test_proxy_trusted_proxies_restricted(self, compose):
        trusted = _env(compose["services"]["plane-proxy"])["TRUSTED_PROXIES"]
        assert "private_ranges" in trusted
        assert "0.0.0.0/0" not in trusted

    def test_proxy_waits_for_live(self, compose):
        deps = compose["services"]["plane-proxy"].get("depends_on", {})
        assert deps.get("live", {}).get("condition") == "service_healthy"

    @pytest.mark.parametrize("service", ["web", "admin"])
    def test_web_admin_support_pre_1_5_nginx_images(self, compose, service):
        """Plane <= v1.4.3 runs nginx in web/admin; Caddy starts in v1.5.0.

        The stepwise migration must keep those images working under
        read_only: true, so nginx's cache and pid directories need tmpfs.
        """
        tmpfs = compose["services"][service].get("tmpfs", [])
        assert any(entry.startswith("/var/cache/nginx") for entry in tmpfs), (
            f"{service} needs a writable /var/cache/nginx tmpfs for nginx images"
        )
        assert any(entry.startswith("/run") for entry in tmpfs), (
            f"{service} needs a writable /run tmpfs for nginx's pid file"
        )


class TestSecurityDocs:
    """The audit and secret-rotation guides must exist."""

    def test_security_audit_doc_exists(self):
        assert (Path("/project/docs/SECURITY_AUDIT.md")).exists()

    def test_secret_rotation_doc_exists(self):
        assert (Path("/project/docs/SECRET_ROTATION.md")).exists()
