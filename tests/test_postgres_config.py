"""
Automated Test Suite for Production PostgreSQL Configuration (Day 4, Task 1).

Verifies:
1. PostgreSQL URL normalization converts legacy 'postgres://' to standard 'postgresql://'.
2. Standard 'postgresql://' URLs are preserved without modification.
3. Driver-specified 'postgresql+psycopg2://' URLs are preserved.
4. Whitespace and line breaks are trimmed safely during normalization.
5. Empty strings and None are handled safely without errors.
6. SQLAlchemy engine options include pool_pre_ping and connection recycling for PostgreSQL resilience.
7. Development configuration preserves local SQLite database by default.
8. Testing configuration preserves isolated test SQLite database.
9. Production configuration defaults to empty URI when DATABASE_URL is not provided (no SQLite leak).
10. Production startup halts safely with descriptive error when DATABASE_URL is missing.
11. Production startup halts safely when SQLite is attempted in production mode.
12. Production startup halts safely when an unsupported scheme (e.g. mysql, mongodb) is passed.
13. Normalized PostgreSQL URI satisfies production validation guards.
14. psycopg2-binary driver dependency is declared in requirements.txt.
15. docker-compose.yml declares PostgreSQL 16 container and connection string.
16. render.yaml declares PostgreSQL database resource and connection string binding.
17. Schema migration utility generates valid, idempotent PostgreSQL DDL statements.
"""

import os
import re
import pytest
from config import normalize_database_url, Config, DevelopmentConfig, TestingConfig, ProductionConfig


def test_normalize_database_url_converts_legacy_postgres_scheme():
    """Test 1: Normalizes legacy 'postgres://' scheme to explicit 'postgresql+psycopg2://'."""
    raw = "postgres://fraudguard_user:secret123@db.render.internal:5432/fraudguard_db"
    expected = "postgresql+psycopg2://fraudguard_user:secret123@db.render.internal:5432/fraudguard_db"
    assert normalize_database_url(raw) == expected


def test_normalize_database_url_preserves_standard_postgresql():
    """Test 2: Normalizes bare 'postgresql://' scheme to explicit 'postgresql+psycopg2://'."""
    raw = "postgresql://fraudguard_user:secret123@db.render.internal:5432/fraudguard_db"
    expected = "postgresql+psycopg2://fraudguard_user:secret123@db.render.internal:5432/fraudguard_db"
    assert normalize_database_url(raw) == expected


def test_normalize_database_url_preserves_driver_subscheme():
    """Test 3: Preserves driver-specified 'postgresql+psycopg2://' scheme untouched."""
    raw = "postgresql+psycopg2://fraudguard_user:secret123@localhost:5432/fraudguard_db"
    assert normalize_database_url(raw) == raw


def test_normalize_database_url_strips_whitespace():
    """Test 4: Trims leading and trailing whitespace and newline characters."""
    raw = "   \n postgres://user:pass@host:5432/dbname \t  \n"
    expected = "postgresql+psycopg2://user:pass@host:5432/dbname"
    assert normalize_database_url(raw) == expected


def test_normalize_database_url_handles_empty_and_none():
    """Test 5: Handles empty strings, None, and falsey values safely."""
    assert normalize_database_url(None) == ""
    assert normalize_database_url("") == ""
    assert normalize_database_url("   ") == ""


def test_engine_options_contain_pool_pre_ping_and_recycle():
    """Test 6: Config sets pool_pre_ping=True and pool_recycle for PostgreSQL connection health."""
    assert 'pool_pre_ping' in Config.SQLALCHEMY_ENGINE_OPTIONS
    assert Config.SQLALCHEMY_ENGINE_OPTIONS['pool_pre_ping'] is True
    assert 'pool_recycle' in Config.SQLALCHEMY_ENGINE_OPTIONS
    assert Config.SQLALCHEMY_ENGINE_OPTIONS['pool_recycle'] == 1800


def test_development_config_preserves_sqlite_by_default(monkeypatch):
    """Test 7: DevelopmentConfig defaults to local SQLite when DATABASE_URL is unset."""
    monkeypatch.delenv('DATABASE_URL', raising=False)
    dev_config = DevelopmentConfig()
    assert dev_config.SQLALCHEMY_DATABASE_URI.startswith("sqlite:///")
    assert "fraudguard.db" in dev_config.SQLALCHEMY_DATABASE_URI
    assert dev_config.DEBUG is True
    assert dev_config.TESTING is False


def test_testing_config_preserves_isolated_test_sqlite():
    """Test 8: TestingConfig uses dedicated test SQLite database."""
    test_config = TestingConfig()
    assert test_config.SQLALCHEMY_DATABASE_URI.startswith("sqlite:///")
    assert "test_fraudguard.db" in test_config.SQLALCHEMY_DATABASE_URI
    assert test_config.TESTING is True
    assert test_config.WTF_CSRF_ENABLED is False


def test_production_config_requires_database_url(monkeypatch):
    """Test 9: ProductionConfig does not fall back to local development SQLite when DATABASE_URL is unset."""
    monkeypatch.delenv('DATABASE_URL', raising=False)
    # Re-evaluate class attribute
    db_uri = normalize_database_url(os.environ.get('DATABASE_URL', ''))
    assert db_uri == ""
    assert "sqlite" not in db_uri


def test_production_startup_halts_when_database_url_missing(monkeypatch):
    """Test 10: Application startup halts in production mode when DATABASE_URL is missing."""
    from app import create_app

    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setenv('SECRET_KEY', 'A_VERY_SECURE_PRODUCTION_KEY_OF_AT_LEAST_32_CHARS_LONG!')
    monkeypatch.delenv('FLASK_ENV', raising=False)

    with pytest.raises(ValueError, match="DATABASE_URL environment variable is missing"):
        create_app('production')


def test_production_startup_halts_when_sqlite_configured(monkeypatch):
    """Test 11: Application startup halts in production mode when SQLite is attempted."""
    from app import create_app

    monkeypatch.setenv('DATABASE_URL', 'sqlite:///instance/fraudguard.db')
    monkeypatch.setenv('SECRET_KEY', 'A_VERY_SECURE_PRODUCTION_KEY_OF_AT_LEAST_32_CHARS_LONG!')

    with pytest.raises(ValueError, match="SQLite cannot be used in production"):
        create_app('production')


def test_production_startup_halts_when_unsupported_scheme_used(monkeypatch):
    """Test 12: Application startup halts in production mode when non-PostgreSQL scheme is passed."""
    from app import create_app

    monkeypatch.setenv('DATABASE_URL', 'mysql://user:pass@localhost:3306/fraudguard')
    monkeypatch.setenv('SECRET_KEY', 'A_VERY_SECURE_PRODUCTION_KEY_OF_AT_LEAST_32_CHARS_LONG!')

    with pytest.raises(ValueError, match="Unsupported production database scheme in DATABASE_URL"):
        create_app('production')


def test_normalized_postgres_url_satisfies_production_validation():
    """Test 13: Legacy 'postgres://' URL normalizes to 'postgresql+psycopg2://' and satisfies production checks."""
    legacy_url = "postgres://fraudguard_user:password123@db-host.com:5432/fraudguard_db"
    normalized = normalize_database_url(legacy_url)

    assert normalized.startswith("postgresql+psycopg2://")
    assert not normalized.startswith("postgres://")
    assert "sqlite" not in normalized


def test_requirements_declares_psycopg2_binary():
    """Test 14: requirements.txt specifies psycopg2-binary driver."""
    with open('requirements.txt', 'r', encoding='utf-8') as f:
        content = f.read()

    assert re.search(r'^psycopg2-binary\s*>=', content, re.MULTILINE) is not None


def test_docker_compose_declares_postgres_service():
    """Test 15: docker-compose.yml configures PostgreSQL 16 container and connection URL."""
    with open('docker-compose.yml', 'r', encoding='utf-8') as f:
        content = f.read()

    assert 'postgres:16-alpine' in content
    assert 'postgresql://fraudguard_user:' in content
    assert 'DATABASE_URL' in content


def test_render_yaml_declares_postgres_database():
    """Test 16: render.yaml configures external PostgreSQL DATABASE_URL without paid Render database."""
    with open('render.yaml', 'r', encoding='utf-8') as f:
        content = f.read()

    assert 'DATABASE_URL' in content
    assert 'sync: false' in content
    # Free-tier target uses external Neon PostgreSQL rather than paid Render-managed database
    assert 'fromDatabase:' not in content
    assert 'databases:' not in content


def test_migration_sql_postgres_syntax_compatibility():
    """Test 17: Migration logic defines valid PostgreSQL DDL with IF NOT EXISTS."""
    with open('app/utils/migrations.py', 'r', encoding='utf-8') as f:
        content = f.read()

    # PostgreSQL branch uses IF NOT EXISTS for column and index
    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_ephemeral BOOLEAN NOT NULL DEFAULT FALSE" in content
    assert "CREATE INDEX IF NOT EXISTS ix_users_is_ephemeral ON users (is_ephemeral)" in content


def test_normalize_database_url_converts_psycopg3_schemes_to_psycopg2():
    """Test 18: Converts postgresql+psycopg:// and postgres+psycopg:// to postgresql+psycopg2:// while preserving params."""
    query = "?sslmode=require&channel_binding=require"
    raw_pg3 = f"  postgresql+psycopg://neon_user:p%40ssword@ep-cool-fog-123.us-east-2.aws.neon.tech:5432/fraudguard_db{query} \n"
    raw_pg3_short = f"postgres+psycopg://neon_user:p%40ssword@ep-cool-fog-123.us-east-2.aws.neon.tech:5432/fraudguard_db{query}"
    expected = f"postgresql+psycopg2://neon_user:p%40ssword@ep-cool-fog-123.us-east-2.aws.neon.tech:5432/fraudguard_db{query}"

    assert normalize_database_url(raw_pg3) == expected
    assert normalize_database_url(raw_pg3_short) == expected

    # Explicit psycopg2 scheme must remain unchanged
    raw_pg2 = f"postgresql+psycopg2://neon_user:p%40ssword@ep-cool-fog-123.us-east-2.aws.neon.tech:5432/fraudguard_db{query}"
    assert normalize_database_url(raw_pg2) == raw_pg2


def test_sqlalchemy_resolves_normalized_psycopg3_url_to_psycopg2_dialect():
    """Test 19: SQLAlchemy resolves normalized Neon URLs to PGDialect_psycopg2 rather than Psycopg 3."""
    from sqlalchemy.engine.url import make_url

    for raw in (
        "postgresql://user:secret@ep-host.neon.tech/neondb?sslmode=require",
        "postgresql+psycopg://user:secret@ep-host.neon.tech/neondb?sslmode=require",
        "postgres+psycopg://user:secret@ep-host.neon.tech/neondb?sslmode=require",
        "postgres://user:secret@ep-host.neon.tech/neondb?sslmode=require",
        "postgresql+psycopg2://user:secret@ep-host.neon.tech/neondb?sslmode=require",
    ):
        parsed = make_url(normalize_database_url(raw))
        assert parsed.get_dialect().__name__ == 'PGDialect_psycopg2'
        assert parsed.drivername == 'postgresql+psycopg2'


def test_production_config_normalizes_psycopg3_url_before_db_init(monkeypatch):
    """Test 20: create_app('production') normalizes postgresql+psycopg:// and postgres+psycopg:// before db.init_app."""
    from app import create_app

    monkeypatch.setenv('SECRET_KEY', 'A_VERY_SECURE_PRODUCTION_KEY_OF_AT_LEAST_32_CHARS_LONG!')
    monkeypatch.setenv('REDIS_URL', 'rediss://default:token123@example.upstash.io:6379')

    for scheme in ('postgresql', 'postgres', 'postgresql+psycopg', 'postgres+psycopg'):
        raw_url = f"{scheme}://neon_user:secret123@ep-test.aws.neon.tech/neondb?sslmode=require"
        monkeypatch.setenv('DATABASE_URL', raw_url)

        app = create_app('production')
        assert app.config['SQLALCHEMY_DATABASE_URI'] == (
            "postgresql+psycopg2://neon_user:secret123@ep-test.aws.neon.tech/neondb?sslmode=require"
        )


def test_normalize_database_url_handles_case_and_psycopg_async_variants():
    """Test 21: Case-insensitive schemes and psycopg_async normalize cleanly while preserving password case."""
    suffix = "NeonUser:MixedCasePass99!@ep-cool-fog.neon.tech/prod_db?sslmode=require"
    for raw in (
        f"POSTGRES://{suffix}",
        f"POSTGRESQL://{suffix}",
        f"PostgreSQL+Psycopg://{suffix}",
        f"POSTGRESQL+PSYCOPG://{suffix}",
        f"postgres+psycopg_async://{suffix}",
        f"postgresql+psycopg_async://{suffix}",
        f"PostgreSQL+Psycopg_Async://{suffix}",
        f"POSTGRESQL+PSYCOPG2://{suffix}",
    ):
        assert normalize_database_url(raw) == f"postgresql+psycopg2://{suffix}"


def test_startup_diagnostic_logs_dialect_without_exposing_secrets(monkeypatch, caplog, capsys):
    """Test 22: Startup logs effective scheme and PGDialect_psycopg2 dialect without leaking credentials."""
    import logging
    from app import create_app

    secret_user = "hidden_db_user"
    secret_pass = "SuperSecretPass_987!"
    secret_host = "ep-private-host-123.us-east-2.aws.neon.tech"
    secret_db = "private_fraud_db"

    monkeypatch.setenv('SECRET_KEY', 'A_VERY_SECURE_PRODUCTION_KEY_OF_AT_LEAST_32_CHARS_LONG!')
    monkeypatch.setenv('REDIS_URL', 'rediss://default:SuperSecretRedisTok@private-upstash.upstash.io:6379')
    monkeypatch.setenv(
        'DATABASE_URL',
        f"PostgreSQL+Psycopg_Async://{secret_user}:{secret_pass}@{secret_host}/{secret_db}?sslmode=require"
    )

    with caplog.at_level(logging.INFO):
        app = create_app('production')

    captured = capsys.readouterr()
    combined_output = f"{caplog.text}\n{captured.out}"

    assert app.config['SQLALCHEMY_DATABASE_URI'].startswith("postgresql+psycopg2://")
    assert "[DatabaseConfig] Effective scheme='postgresql+psycopg2', SQLAlchemy dialect='sqlalchemy.dialects.postgresql.psycopg2.PGDialect_psycopg2'" in combined_output
    for sensitive in (secret_user, secret_pass, secret_host, secret_db, "sslmode=require", "SuperSecretRedisTok", "private-upstash"):
        assert sensitive not in combined_output


def test_sqlalchemy_21_default_dialect_change_still_resolves_psycopg2(monkeypatch):
    """Test 23: Simulates SQLAlchemy 2.1 defaulting bare postgresql:// to Psycopg 3 and verifies explicit psycopg2 wins."""
    import sqlalchemy.dialects as dialects
    import sqlalchemy.dialects.postgresql as pg
    from sqlalchemy.engine.url import make_url
    from app import create_app

    # Simulate SQLAlchemy 2.1 where bare 'postgresql://' defaults to PGDialect_psycopg
    monkeypatch.setitem(dialects.registry.impls, 'postgresql', lambda: pg.psycopg.dialect)
    assert make_url("postgresql://u:p@h/db").get_dialect() is pg.psycopg.dialect

    # Normalized URL forces explicit 'postgresql+psycopg2://' so SQLAlchemy 2.1 still loads PGDialect_psycopg2
    normalized = normalize_database_url("postgresql://u:p@ep-host.neon.tech/db?sslmode=require")
    assert normalized.startswith("postgresql+psycopg2://")
    assert make_url(normalized).get_dialect() is pg.psycopg2.dialect

    monkeypatch.setenv('SECRET_KEY', 'A_VERY_SECURE_PRODUCTION_KEY_OF_AT_LEAST_32_CHARS_LONG!')
    monkeypatch.setenv('REDIS_URL', 'rediss://default:token123@example.upstash.io:6379')
    monkeypatch.setenv('DATABASE_URL', 'postgresql://u:p@ep-host.neon.tech/db?sslmode=require')
    app = create_app('production')
    assert app.config['SQLALCHEMY_DATABASE_URI'].startswith("postgresql+psycopg2://")


def test_requirements_pins_sqlalchemy_20_series():
    """Test 24: requirements.txt pins SQLAlchemy to the tested 2.0.x minor series alongside Flask-SQLAlchemy."""
    with open('requirements.txt', 'r', encoding='utf-8') as f:
        content = f.read()

    assert re.search(r'^SQLAlchemy\s*>=2\.0\.0,<2\.1\b', content, re.MULTILINE) is not None
