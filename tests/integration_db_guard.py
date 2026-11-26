import os

import pytest
from sqlalchemy.engine import make_url


def configure_local_test_database() -> str:
    if os.getenv("RUN_INTEGRATION_TESTS") != "1":
        pytest.skip(
            "Set RUN_INTEGRATION_TESTS=1 to opt into database integration tests.",
            allow_module_level=True,
        )

    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.fail("TEST_DATABASE_URL is required for opted-in integration tests.")

    parsed = make_url(database_url)
    if not parsed.database or "test" not in parsed.database.lower():
        pytest.fail("TEST_DATABASE_URL must target a database whose name contains 'test'.")
    if parsed.host and parsed.host.lower() not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Integration tests are restricted to a local test database.")
    os.environ["DATABASE_URL"] = database_url
    return database_url
