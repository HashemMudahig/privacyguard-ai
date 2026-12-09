"""Interactive local .env setup for PrivacyGuard AI platform PostgreSQL roles."""

from __future__ import annotations

import getpass
import sys
from pathlib import Path
from urllib.parse import quote_plus

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from privacyguard.platform.database import (  # noqa: E402
    MIGRATION_DATABASE_URL_ENV,
    PLATFORM_DATABASE_NAME,
    RUNTIME_DATABASE_URL_ENV,
    sanitized_database_identity,
    validate_database_url,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5432
RUNTIME_ROLE = "privacyguard_app"
MIGRATION_ROLE = "privacyguard_migrator"


def build_postgres_url(role: str, password: str) -> str:
    """Build a URL-encoded PostgreSQL connection string for the platform DB."""
    if not password:
        raise ValueError(f"Password for {role} must not be empty")
    encoded_password = quote_plus(password)
    url = (
        f"postgresql+psycopg://{role}:{encoded_password}"
        f"@{DEFAULT_HOST}:{DEFAULT_PORT}/{PLATFORM_DATABASE_NAME}"
    )
    return validate_database_url(url)


def upsert_env_values(env_path: Path, updates: dict[str, str]) -> None:
    """Write or update KEY=VALUE entries in env_path while preserving other lines."""
    existing_lines = (
        env_path.read_text(encoding="utf-8").splitlines()
        if env_path.exists()
        else []
    )
    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)
    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main(env_path: Path | None = None) -> int:
    target_path = env_path if env_path is not None else REPO_ROOT / ".env"
    app_password = getpass.getpass(f"Password for {RUNTIME_ROLE}: ")
    migrator_password = getpass.getpass(f"Password for {MIGRATION_ROLE}: ")

    runtime_url = build_postgres_url(RUNTIME_ROLE, app_password)
    migration_url = build_postgres_url(MIGRATION_ROLE, migrator_password)

    upsert_env_values(
        target_path,
        {
            RUNTIME_DATABASE_URL_ENV: runtime_url,
            MIGRATION_DATABASE_URL_ENV: migration_url,
        },
    )

    print(f"Updated {target_path.name} (credentials not displayed):")
    print(f"  {RUNTIME_DATABASE_URL_ENV}: {sanitized_database_identity(runtime_url)}")
    print(f"  {MIGRATION_DATABASE_URL_ENV}: {sanitized_database_identity(migration_url)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
