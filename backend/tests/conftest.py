"""Test-wide configuration. Runs before any application module reads settings.

Integration tests use a separate database (``medflux_test`` by default; override with
MEDFLUX_TEST_DATABASE_URL). They refuse to run against a database whose name does not contain "test", so
the demo database is never truncated by a test run.
"""

import os

TEST_DATABASE_URL = os.environ.get(
    "MEDFLUX_TEST_DATABASE_URL", "postgresql+psycopg://postgres:@127.0.0.1:50001/medflux_test"
)
os.environ["MEDFLUX_DATABASE_URL"] = TEST_DATABASE_URL
os.environ["MEDFLUX_ENVIRONMENT"] = "test"
os.environ["MEDFLUX_PASSWORD_HASH_ITERATIONS"] = "1000"
os.environ["MEDFLUX_LLM_NARRATION_ENABLED"] = "false"
os.environ.pop("ANTHROPIC_API_KEY", None)
