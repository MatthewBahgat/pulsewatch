from fastapi.testclient import TestClient

from app.core.health import get_readiness_checks
from app.main import create_app


def test_liveness_ok(client: TestClient):
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_readiness_all_dependencies_ok():
    app = create_app()
    app.dependency_overrides[get_readiness_checks] = lambda: {
        "database": lambda: True,
        "redis": lambda: True,
        "uptime_worker": lambda: True,
        "performance_worker": lambda: True,
        "notification_worker": lambda: True,
    }
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "checks": {
            "database": "ok",
            "redis": "ok",
            "uptime_worker": "ok",
            "performance_worker": "ok",
            "notification_worker": "ok",
        },
    }


def test_readiness_reports_503_when_a_dependency_is_down():
    app = create_app()
    app.dependency_overrides[get_readiness_checks] = lambda: {
        "database": lambda: True,
        "redis": lambda: False,
        "uptime_worker": lambda: True,
        "performance_worker": lambda: True,
        "notification_worker": lambda: True,
    }
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "unavailable"
    assert body["checks"] == {
        "database": "ok",
        "redis": "failed",
        "uptime_worker": "ok",
        "performance_worker": "ok",
        "notification_worker": "ok",
    }


def test_readiness_database_check_hits_real_postgres(migrated_engine):
    from app.core.health import check_database

    assert check_database() is True


def test_readiness_redis_check_returns_false_when_unreachable(monkeypatch):
    from app.core import health

    class Settings:
        redis_url = "redis://127.0.0.1:1/0"  # nothing listens here

    monkeypatch.setattr(health, "get_settings", lambda: Settings())
    assert health.check_redis() is False


def test_worker_health_checks_verify_the_expected_queue(monkeypatch):
    from app.core import health

    class Inspector:
        def active_queues(self):
            return {"worker-1": [{"name": "uptime"}, {"name": "performance"}]}

    monkeypatch.setattr(health.celery_app.control, "inspect", lambda timeout: Inspector())
    assert health.check_uptime_worker() is True
    assert health.check_performance_worker() is True
    assert health.check_notification_worker() is False


def test_request_id_is_generated_and_echoed(client: TestClient):
    r = client.get("/health/live")
    generated = r.headers["X-Request-ID"]
    assert len(generated) == 32

    r = client.get("/health/live", headers={"X-Request-ID": "abc-12345678"})
    assert r.headers["X-Request-ID"] == "abc-12345678"


def test_malformed_request_id_is_replaced(client: TestClient):
    r = client.get("/health/live", headers={"X-Request-ID": "bad id\twith spaces!"})
    assert r.headers["X-Request-ID"] != "bad id\twith spaces!"
    assert len(r.headers["X-Request-ID"]) == 32
