from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_refresh_token
from app.db.session import get_db
from app.main import create_app
from app.models import MonitoringConfig, RefreshSession, User, Website, WebsiteState


def auth_client(db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="development", jwt_secret="auth-test-secret-" + "x" * 32
    )
    return TestClient(app)


def test_register_login_refresh_rotation_and_logout(db):
    client = auth_client(db)
    credentials = {"email": "Pulse.User@example.com", "password": "correct horse battery staple"}
    registered = client.post("/api/v1/auth/register", json=credentials)
    assert registered.status_code == 201
    session = registered.json()
    assert session["user"]["email"] == "pulse.user@example.com"
    assert (
        "argon2"
        in db.scalar(select(User).where(User.email == session["user"]["email"])).password_hash
    )
    assert "HttpOnly" in registered.headers["set-cookie"]

    me = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {session['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["id"] == session["user"]["id"]
    assert client.get("/api/v1/websites").status_code == 401

    old_cookie = client.cookies.get("pulsewatch_refresh")
    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != session["access_token"]
    assert client.cookies.get("pulsewatch_refresh") != old_cookie

    logged_out = client.post("/api/v1/auth/logout")
    assert logged_out.status_code == 204
    assert client.post("/api/v1/auth/refresh").status_code == 401
    active_sessions = db.scalars(
        select(RefreshSession).where(
            RefreshSession.user_id == UUID(session["user"]["id"]),
            RefreshSession.revoked_at.is_(None),
        )
    ).all()
    assert active_sessions == []


def test_register_rejects_duplicate_email_and_weak_password(db):
    client = auth_client(db)
    body = {"email": "user@example.com", "password": "correct horse battery staple"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 201
    duplicate = client.post("/api/v1/auth/register", json={**body, "email": "USER@example.com"})
    assert duplicate.status_code == 409
    weak = client.post(
        "/api/v1/auth/register", json={"email": "new@example.com", "password": "short"}
    )
    assert weak.status_code == 422


def test_login_has_generic_error_and_rejects_missing_token(db):
    client = auth_client(db)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "unknown@example.com", "password": "not a password"},
        ).status_code
        == 401
    )
    assert client.get("/api/v1/dashboard/overview").status_code == 401


def test_local_session_skips_login_only_in_development(db):
    client = auth_client(db)
    response = client.post("/api/v1/auth/local")
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "local-preview@pulsewatch.invalid"
    assert "HttpOnly" in response.headers["set-cookie"]
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get("/api/v1/websites", headers=headers).status_code == 200

    client.app.dependency_overrides[get_settings] = lambda: Settings(app_env="test")
    assert client.post("/api/v1/auth/local").status_code == 404


def test_local_session_reuses_the_only_existing_local_user(db):
    user = User(email="existing@example.com", password_hash="unused-local-password-hash")
    db.add(user)
    db.commit()
    client = auth_client(db)

    response = client.post("/api/v1/auth/local")

    assert response.status_code == 200
    assert response.json()["user"]["id"] == str(user.id)


def test_local_session_switches_to_single_user_and_rotates_prior_cookie(db):
    client = auth_client(db)
    client.post("/api/v1/auth/local")
    old_cookie = client.cookies.get("pulsewatch_refresh")
    user = User(email="workspace@example.com", password_hash="unused-local-password-hash")
    db.add(user)
    db.commit()

    response = client.post("/api/v1/auth/local")

    assert response.status_code == 200
    assert response.json()["user"]["id"] == str(user.id)
    assert client.cookies.get("pulsewatch_refresh") != old_cookie
    old_hash = hash_refresh_token(old_cookie)
    previous = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == old_hash))
    assert previous.revoked_at is not None


def test_first_account_claims_legacy_local_workspace(db):
    legacy = User(
        email="local-preview@pulsewatch.invalid", password_hash="unusable$local-preview-account"
    )
    db.add(legacy)
    db.flush()
    site = Website(
        owner_id=legacy.id,
        name="Existing monitor",
        url="https://existing.example/",
        normalized_host="existing.example",
    )
    db.add(site)
    site.config = MonitoringConfig()
    site.state = WebsiteState()
    db.commit()

    client = auth_client(db)
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "first@example.com", "password": "long secure password phrase"},
    )
    assert registered.status_code == 201
    owned = client.get(
        "/api/v1/websites", headers={"Authorization": f"Bearer {registered.json()['access_token']}"}
    )
    assert [item["name"] for item in owned.json()] == ["Existing monitor"]
    assert db.scalar(select(User).where(User.email == legacy.email)) is None


def test_user_cannot_read_another_users_website(db, monkeypatch):
    from app.services.performance.url_policy import ValidatedTarget

    monkeypatch.setattr(
        "app.api.v1.websites.validate_target_url",
        lambda _: ValidatedTarget("https://public.example/", "public.example", 443, ()),
    )
    client = auth_client(db)
    first = client.post(
        "/api/v1/auth/register",
        json={"email": "first@example.com", "password": "long secure password phrase"},
    ).json()
    website = client.post(
        "/api/v1/websites",
        json={"url": "https://public.example/"},
        headers={"Authorization": f"Bearer {first['access_token']}"},
    ).json()
    second = User(email="second@example.com", password_hash="unused")
    db.add(second)
    db.flush()
    second_token = create_access_token(second, Settings(jwt_secret="auth-test-secret-" + "x" * 32))
    response = client.patch(
        f"/api/v1/websites/{website['id']}",
        json={"name": "stolen"},
        headers={"Authorization": f"Bearer {second_token}"},
    )
    assert response.status_code == 404
