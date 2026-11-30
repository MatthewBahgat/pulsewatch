import os
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session

from app.core.config import get_settings  # noqa: E402


def _test_database_url() -> str:
    """TEST_DATABASE_URL if set, else the configured database with a `_test` suffix."""
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    base = make_url(get_settings().database_url)
    return base.set(database=f"{base.database}_test").render_as_string(hide_password=False)


TEST_DATABASE_URL = _test_database_url()
# Settings are read by the app, so point them at the test database before it is imported.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["APP_ENV"] = "test"
get_settings.cache_clear()

from app.main import create_app  # noqa: E402


def alembic_config(url: str) -> Config:
    cfg = Config("alembic.ini")
    # ConfigParser interpolation reserves `%`; double it so URL escapes like `%40`
    # survive configuration parsing and are restored when Alembic reads the option.
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture(scope="session")
def migrated_engine():
    """Fresh schema built by running the real migrations. Skips (loudly) if no database."""
    # Safety: the suite runs `downgrade base`, which drops every table.
    db_name = make_url(TEST_DATABASE_URL).database or ""
    if not db_name.endswith("_test"):
        raise RuntimeError(f"Refusing to run destructive tests on database {db_name!r}")

    engine = create_engine(TEST_DATABASE_URL)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(
            f"PostgreSQL test database unavailable at TEST_DATABASE_URL: {exc.__class__.__name__}"
        )

    cfg = alembic_config(TEST_DATABASE_URL)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db(migrated_engine) -> Iterator[Session]:
    """A session inside an outer transaction that is rolled back after each test."""
    conn = migrated_engine.connect()
    outer = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        conn.close()
