import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

import app.models  # noqa: F401
from app.db.base import Base
from tests.conftest import TEST_DATABASE_URL, alembic_config

pytestmark = pytest.mark.db

EXPECTED_TABLES = {
    "users", "websites", "monitoring_configs", "website_states", "uptime_checks",
    "performance_tests", "performance_metrics", "audit_issues", "incidents",
    "notifications", "notification_preferences",
}  # fmt: skip


def test_migrations_create_all_expected_tables(migrated_engine):
    tables = set(inspect(migrated_engine).get_table_names())
    assert EXPECTED_TABLES <= tables


def test_models_and_migrations_have_not_drifted(migrated_engine):
    """Fails if someone changes a model without generating a migration."""
    with migrated_engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_downgrade_then_upgrade_round_trips(migrated_engine):
    cfg = alembic_config(TEST_DATABASE_URL)
    command.downgrade(cfg, "base")
    assert not (EXPECTED_TABLES & set(inspect(migrated_engine).get_table_names()))
    command.upgrade(cfg, "head")
    assert EXPECTED_TABLES <= set(inspect(migrated_engine).get_table_names())
