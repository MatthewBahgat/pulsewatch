from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.security import get_current_user
from app.db.session import get_db
from app.main import create_app
from app.models import PerformanceTest, User
from app.services.performance.url_policy import ValidatedTarget


def test_on_demand_test_gets_dispatch_lease_and_queue_task(db, monkeypatch):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings()
    owner = User(email="performance-api@example.test", password_hash="test-hash")
    db.add(owner)
    db.flush()
    app.dependency_overrides[get_current_user] = lambda: owner
    monkeypatch.setattr(
        "app.api.v1.tests.validate_target_url",
        lambda _url: ValidatedTarget(
            url="https://example.com/", host="example.com", port=443, addresses=()
        ),
    )
    queued: list[tuple[list[str], str]] = []
    monkeypatch.setattr(
        "app.tasks.performance.run_performance_test.apply_async",
        lambda args, queue: queued.append((args, queue)) or SimpleNamespace(id="job"),
    )

    response = TestClient(app).post(
        "/api/v1/tests",
        json={"url": "https://example.com", "device_profile": "mobile"},
    )

    assert response.status_code == 202
    test = db.scalar(
        select(PerformanceTest).where(PerformanceTest.id == UUID(response.json()["id"]))
    )
    assert test is not None
    assert test.locked_until is not None
    assert test.locked_until > datetime.now(UTC)
    assert queued == [([str(test.id)], "performance")]
