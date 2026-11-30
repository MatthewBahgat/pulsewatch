from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.security import get_current_user
from app.db.session import get_db
from app.main import create_app
from app.models import PerformanceMetric, PerformanceTest, User
from app.models.enums import DeviceProfile, TestStatus, TestTrigger
from app.services.performance.url_policy import UnsafeTarget, ValidatedTarget


def make_client(db, monkeypatch, app_env="development"):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env=app_env,
        jwt_secret="test-production-secret-" + "x" * 32,
        refresh_cookie_secure=app_env == "production",
    )
    user = User(email="monitor@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    app.dependency_overrides[get_current_user] = lambda: user
    monkeypatch.setattr(
        "app.api.v1.websites.validate_target_url",
        lambda value: ValidatedTarget(
            url="https://example.com/", host="example.com", port=443, addresses=()
        ),
    )
    return TestClient(app)


def test_create_and_list_website_with_default_monitor_config(db, monkeypatch):
    client = make_client(db, monkeypatch)

    created = client.post(
        "/api/v1/websites",
        json={"url": "HTTPS://Example.COM", "uptime_interval_seconds": 900},
    )
    assert created.status_code == 201
    site = created.json()
    assert site["url"] == "https://example.com/"
    assert site["normalized_host"] == "example.com"
    assert site["name"] == "example.com"
    assert site["uptime_enabled"] is True
    assert site["uptime_interval_seconds"] == 900
    assert site["current_status"] == "unknown"
    assert site["last_checked_at"] is None
    assert site["performance_enabled"] is False
    assert site["performance_interval_seconds"] == 21600

    listed = client.get("/api/v1/websites")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [site["id"]]


def test_duplicate_website_returns_conflict(db, monkeypatch):
    client = make_client(db, monkeypatch)
    payload = {"url": "https://example.com"}

    assert client.post("/api/v1/websites", json=payload).status_code == 201
    duplicate = client.post("/api/v1/websites", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "This website is already in your workspace."


def test_create_accepts_http_expectations_and_queues_manual_check(db, monkeypatch):
    from types import SimpleNamespace

    client = make_client(db, monkeypatch)
    created = client.post(
        "/api/v1/websites",
        json={
            "url": "https://example.com",
            "expected_status_codes": [200, 204, 200],
            "expected_content": "Welcome",
        },
    )
    assert created.status_code == 201
    site = created.json()
    assert site["expected_status_codes"] == [200, 204]
    assert site["expected_content"] == "Welcome"

    monkeypatch.setattr(
        "app.tasks.uptime.check_website_task.apply_async",
        lambda **kwargs: SimpleNamespace(id="test-task-id"),
    )
    queued = client.post(f"/api/v1/websites/{site['id']}/check")
    assert queued.status_code == 202
    assert queued.json() == {"task_id": "test-task-id", "status": "pending"}


def test_paused_website_cannot_queue_manual_check(db, monkeypatch):
    client = make_client(db, monkeypatch)
    created = client.post("/api/v1/websites", json={"url": "https://example.com"})
    website_id = created.json()["id"]
    assert (
        client.patch(f"/api/v1/websites/{website_id}", json={"is_active": False}).status_code == 200
    )
    response = client.post(f"/api/v1/websites/{website_id}/check")
    assert response.status_code == 409


def test_unsafe_url_is_rejected(db, monkeypatch):
    client = make_client(db, monkeypatch)

    def reject(_value):
        raise UnsafeTarget("The target must resolve only to public IP addresses")

    monkeypatch.setattr("app.api.v1.websites.validate_target_url", reject)
    response = client.post("/api/v1/websites", json={"url": "http://127.0.0.1"})
    assert response.status_code == 422
    assert "public IP" in response.json()["detail"]


def test_website_management_works_with_authentication_in_production(db, monkeypatch):
    client = make_client(db, monkeypatch, app_env="production")
    assert client.get("/api/v1/websites").status_code == 200


def test_pause_resume_and_soft_delete_website(db, monkeypatch):
    client = make_client(db, monkeypatch)
    created = client.post("/api/v1/websites", json={"url": "https://example.com"})
    website_id = created.json()["id"]

    paused = client.patch(f"/api/v1/websites/{website_id}", json={"is_active": False})
    assert paused.status_code == 200
    assert paused.json()["is_active"] is False
    assert paused.json()["uptime_enabled"] is False

    resumed = client.patch(
        f"/api/v1/websites/{website_id}",
        json={"is_active": True, "uptime_interval_seconds": 600},
    )
    assert resumed.status_code == 200
    assert resumed.json()["is_active"] is True
    assert resumed.json()["uptime_interval_seconds"] == 600

    removed = client.delete(f"/api/v1/websites/{website_id}")
    assert removed.status_code == 204
    assert client.get("/api/v1/websites").json() == []
    assert client.get(f"/api/v1/websites/{website_id}/history").status_code == 404


def test_performance_schedule_can_be_enabled_and_configured(db, monkeypatch):
    client = make_client(db, monkeypatch)
    created = client.post(
        "/api/v1/websites",
        json={
            "url": "https://example.com",
            "performance_enabled": True,
            "performance_interval_seconds": 43200,
            "mobile_enabled": True,
            "desktop_enabled": False,
            "performance_categories": ["performance", "seo"],
        },
    )
    assert created.status_code == 201
    site = created.json()
    assert site["performance_enabled"] is True
    assert site["performance_interval_seconds"] == 43200
    assert site["mobile_enabled"] is True
    assert site["desktop_enabled"] is False
    assert site["performance_categories"] == ["performance", "seo"]

    updated = client.patch(
        f"/api/v1/websites/{site['id']}",
        json={"performance_enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["performance_enabled"] is False


def test_performance_schedule_rejects_invalid_interval_and_no_profiles(db, monkeypatch):
    client = make_client(db, monkeypatch)
    too_frequent = client.post(
        "/api/v1/websites",
        json={"url": "https://example.com", "performance_interval_seconds": 300},
    )
    assert too_frequent.status_code == 422

    no_profile = client.post(
        "/api/v1/websites",
        json={
            "url": "https://example.com",
            "performance_enabled": True,
            "mobile_enabled": False,
            "desktop_enabled": False,
        },
    )
    assert no_profile.status_code == 422


def test_website_history_and_incidents_start_empty(db, monkeypatch):
    client = make_client(db, monkeypatch)
    created = client.post("/api/v1/websites", json={"url": "https://example.com"})
    website_id = created.json()["id"]

    assert client.get(f"/api/v1/websites/{website_id}/history").json() == []
    assert client.get(f"/api/v1/websites/{website_id}/incidents").json() == []
    assert client.get(f"/api/v1/websites/{website_id}/performance-history").json() == []


def test_website_performance_history_is_owned_and_filterable_by_profile(db, monkeypatch):
    client = make_client(db, monkeypatch)
    website_id = client.post("/api/v1/websites", json={"url": "https://example.com"}).json()["id"]
    owner = db.scalar(select(User).where(User.email == "monitor@example.test"))
    mobile = PerformanceTest(
        website_id=website_id,
        requested_by_user_id=owner.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.SCHEDULED,
        status=TestStatus.COMPLETED,
    )
    desktop = PerformanceTest(
        website_id=website_id,
        requested_by_user_id=owner.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.DESKTOP,
        categories=["performance"],
        trigger=TestTrigger.SCHEDULED,
        status=TestStatus.PENDING,
    )
    db.add_all([mobile, desktop])
    db.flush()
    db.add(PerformanceMetric(test_id=mobile.id, performance_score=92, lcp_ms=1200))
    db.flush()

    all_runs = client.get(f"/api/v1/websites/{website_id}/performance-history")
    assert all_runs.status_code == 200
    assert len(all_runs.json()) == 2
    assert all_runs.json()[0]["device_profile"] == "desktop"
    mobile_runs = client.get(f"/api/v1/websites/{website_id}/performance-history?profile=mobile")
    assert len(mobile_runs.json()) == 1
    assert mobile_runs.json()[0]["performance_score"] == 92

    other_owner = User(email="another@example.test", password_hash="test-hash")
    db.add(other_owner)
    db.flush()
    client.app.dependency_overrides[get_current_user] = lambda: other_owner
    assert client.get(f"/api/v1/websites/{website_id}/performance-history").status_code == 404


def test_dashboard_and_incident_lists_return_real_empty_states(db, monkeypatch):
    client = make_client(db, monkeypatch)

    overview = client.get("/api/v1/dashboard/overview")
    assert overview.status_code == 200
    assert overview.json()["website_count"] == 0
    assert overview.json()["uptime_30d_percentage"] is None
    assert overview.json()["open_incident_count"] == 0
    assert client.get("/api/v1/dashboard/history").json() == []
    assert client.get("/api/v1/incidents").json() == []
    assert client.get("/api/v1/alerts").json() == []
