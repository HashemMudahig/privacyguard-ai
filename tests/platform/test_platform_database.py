import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from privacyguard.config import PROJECT_ROOT

from privacyguard.platform.app import create_app
from privacyguard.platform.database import (
    load_local_env,
    resolve_database_url,
    validate_database_url,
)
from privacyguard.platform.models import AuditRun


def test_runtime_requires_database_environment(monkeypatch) -> None:
    monkeypatch.delenv("PRIVACYGUARD_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="PRIVACYGUARD_DATABASE_URL"):
        resolve_database_url()


def test_postgres_database_isolation_guard() -> None:
    with pytest.raises(ValueError, match="privacyguard_platform"):
        validate_database_url("postgresql+psycopg://user@localhost/smartshop_test")


def test_explicit_in_memory_sqlite_gets_test_schema() -> None:
    app = create_app("sqlite:///:memory:")
    assert set(inspect(app.state.platform_db.engine).get_table_names()) == {
        "audit_requests",
        "audit_runs",
        "audit_tasks",
        "evidence_records",
        "workspaces",
    }


def test_file_sqlite_is_not_initialized_implicitly(project_tmp_path) -> None:
    database_path = project_tmp_path / "isolated.db"
    app = create_app(f"sqlite:///{database_path.as_posix()}")
    try:
        assert inspect(app.state.platform_db.engine).get_table_names() == []
    finally:
        app.state.platform_db.engine.dispose()


def test_isolated_sqlite_enforces_foreign_keys_and_rollback() -> None:
    app = create_app("sqlite:///:memory:")
    session = app.state.platform_db.session()
    try:
        session.add(
            AuditRun(
                id="invalid-run",
                audit_request_id="missing-request",
                status="PENDING",
                step_count=0,
                created_at=datetime.now(timezone.utc),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        assert session.get(AuditRun, "invalid-run") is None
    finally:
        session.close()
        app.state.platform_db.dispose()


def test_load_local_env_parses_quotes_comments_and_respects_existing_env(
    tmp_path, monkeypatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# Leading comment",
                "UNQUOTED_KEY=plain_value # trailing comment",
                'DOUBLE_QUOTED="value with # inside and \\"quotes\\"" # comment',
                "SINGLE_QUOTED='single # literal'",
                "OVERRIDE_ME=from_dotenv",
                "",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("UNQUOTED_KEY", raising=False)
    monkeypatch.delenv("DOUBLE_QUOTED", raising=False)
    monkeypatch.delenv("SINGLE_QUOTED", raising=False)
    monkeypatch.setenv("OVERRIDE_ME", "from_real_env")
    monkeypatch.delenv("PRIVACYGUARD_DISABLE_DOTENV", raising=False)

    assert load_local_env(env_file) is True
    assert os.environ["UNQUOTED_KEY"] == "plain_value"
    assert os.environ["DOUBLE_QUOTED"] == 'value with # inside and "quotes"'
    assert os.environ["SINGLE_QUOTED"] == "single # literal"
    assert os.environ["OVERRIDE_ME"] == "from_real_env"


def test_load_local_env_respects_disable_flag_and_missing_file(
    tmp_path, monkeypatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SHOULD_NOT_LOAD=1\n", encoding="utf-8")
    monkeypatch.delenv("SHOULD_NOT_LOAD", raising=False)
    monkeypatch.setenv("PRIVACYGUARD_DISABLE_DOTENV", "1")

    assert load_local_env(env_file) is False
    assert "SHOULD_NOT_LOAD" not in os.environ

    monkeypatch.delenv("PRIVACYGUARD_DISABLE_DOTENV", raising=False)
    assert load_local_env(tmp_path / "missing.env") is False


def test_resolve_database_url_for_migrations(monkeypatch) -> None:
    monkeypatch.delenv("PRIVACYGUARD_MIGRATION_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="PRIVACYGUARD_MIGRATION_DATABASE_URL"):
        resolve_database_url(for_migrations=True)

    migrator_url = (
        "postgresql+psycopg://privacyguard_migrator:secret@127.0.0.1:5432/privacyguard_platform"
    )
    monkeypatch.setenv("PRIVACYGUARD_MIGRATION_DATABASE_URL", migrator_url)
    assert resolve_database_url(for_migrations=True) == migrator_url


def test_env_sqlite_is_rejected_without_allow_flag(monkeypatch) -> None:
    monkeypatch.setenv("PRIVACYGUARD_DATABASE_URL", "sqlite:///local.db")
    monkeypatch.delenv("PRIVACYGUARD_ALLOW_SQLITE", raising=False)
    with pytest.raises(ValueError, match="PRIVACYGUARD_ALLOW_SQLITE"):
        resolve_database_url()

    monkeypatch.setenv("PRIVACYGUARD_ALLOW_SQLITE", "1")
    assert resolve_database_url() == "sqlite:///local.db"


def test_alembic_upgrade_persists_schema_and_tables(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "alembic_persist.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("PRIVACYGUARD_DISABLE_DOTENV", "1")
    monkeypatch.setenv("PRIVACYGUARD_ALLOW_SQLITE", "1")
    monkeypatch.setenv("PRIVACYGUARD_MIGRATION_DATABASE_URL", db_url)

    alembic_cfg = AlembicConfig(str(PROJECT_ROOT / "alembic.ini"))
    alembic_command.upgrade(alembic_cfg, "head")

    verify_engine = create_engine(db_url, future=True)
    try:
        table_names = set(inspect(verify_engine).get_table_names())
        assert table_names == {
            "alembic_version",
            "audit_requests",
            "audit_runs",
            "audit_tasks",
            "evidence_records",
            "workspaces",
        }
        with verify_engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert version == "2091eaa64392"
    finally:
        verify_engine.dispose()


def test_alembic_postgresql_precheck_ends_outer_transaction_before_begin(
    tmp_path, monkeypatch
) -> None:
    """Verify SQLAlchemy 2.x autobegin from SELECT current_database() is cleared."""
    import runpy
    from contextlib import contextmanager
    import alembic.context as alembic_ctx

    db_path = tmp_path / "pg_precheck.db"
    real_engine = create_engine(f"sqlite:///{db_path.as_posix()}", future=True)
    observed_in_tx: list[bool] = []

    class _PgPrecheckConnProxy:
        def __init__(self, inner) -> None:
            self._inner = inner
            self.dialect = SimpleNamespace(name="postgresql")

        def execute(self, stmt, *args, **kwargs):
            if "current_database()" in str(stmt):
                return self._inner.execute(text("SELECT 'privacyguard_platform'"))
            return self._inner.execute(stmt, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    class _EngineProxy:
        @contextmanager
        def connect(self):
            with real_engine.connect() as conn:
                yield _PgPrecheckConnProxy(conn)

    @contextmanager
    def _fake_begin_tx():
        yield

    monkeypatch.setenv("PRIVACYGUARD_DISABLE_DOTENV", "1")
    monkeypatch.setenv(
        "PRIVACYGUARD_MIGRATION_DATABASE_URL",
        "postgresql+psycopg://privacyguard_migrator:secret@127.0.0.1:5432/privacyguard_platform",
    )
    monkeypatch.setattr("sqlalchemy.create_engine", lambda *a, **kw: _EngineProxy())
    monkeypatch.setattr(alembic_ctx, "config", SimpleNamespace(config_file_name=None), raising=False)
    monkeypatch.setattr(alembic_ctx, "is_offline_mode", lambda: False, raising=False)
    monkeypatch.setattr(
        alembic_ctx,
        "configure",
        lambda *, connection, **_kw: observed_in_tx.append(connection.in_transaction()),
        raising=False,
    )
    monkeypatch.setattr(
        alembic_ctx,
        "begin_transaction",
        _fake_begin_tx,
        raising=False,
    )
    monkeypatch.setattr(alembic_ctx, "run_migrations", lambda: None, raising=False)

    try:
        runpy.run_path(str(PROJECT_ROOT / "alembic" / "env.py"), run_name="test_env")
    finally:
        real_engine.dispose()

    assert observed_in_tx == [False]
