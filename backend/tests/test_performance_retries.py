import httpx
from sqlalchemy.orm import Session

from app.models import PerformanceTest, User
from app.models.enums import DeviceProfile, TestStatus, TestTrigger
from app.tasks.performance import run_performance_test


def test_transient_runner_failure_retries_then_fails_after_three_attempts(db, monkeypatch):
    user = User(email="runner-retry@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    test = PerformanceTest(
        requested_by_user_id=user.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.ON_DEMAND,
        status=TestStatus.PENDING,
    )
    db.add(test)
    db.flush()
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    class FailingClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            raise httpx.ConnectTimeout("transient runner timeout")

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("app.tasks.performance.httpx.Client", FailingClient)

    run_performance_test(str(test.id))
    db.refresh(test)
    assert test.status == TestStatus.PENDING
    assert test.attempt == 1
    assert test.error_type == "ConnectTimeout"
    assert test.completed_at is None
    assert test.locked_until is None

    run_performance_test(str(test.id))
    db.refresh(test)
    assert test.status == TestStatus.PENDING
    assert test.attempt == 2

    run_performance_test(str(test.id))
    db.refresh(test)
    assert test.status == TestStatus.FAILED
    assert test.attempt == 3
    assert test.completed_at is not None
    assert test.locked_until is None
