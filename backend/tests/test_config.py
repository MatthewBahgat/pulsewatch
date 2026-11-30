from app.core.config import Settings


def test_defaults_are_development_safe(monkeypatch):
    for var in ("APP_ENV", "DATABASE_URL", "LOG_LEVEL", "JWT_SECRET", "REFRESH_COOKIE_SECURE"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.app_env == "development"
    assert s.database_url.startswith("postgresql+psycopg://")


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')
    monkeypatch.setenv("JWT_SECRET", "production-secret-" + "x" * 40)
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "true")
    s = Settings(_env_file=None)
    assert s.app_env == "production"
    assert s.log_level == "WARNING"
    assert s.cors_origins == ["https://app.example.com"]
