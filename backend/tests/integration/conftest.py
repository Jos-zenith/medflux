"""Integration fixtures: a migrated, deterministically seeded PostgreSQL test database and an API client."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.database import get_session_factory, reset_engine
from app.models import Facility, Medicine
from tests.integration.helpers import login

get_settings.cache_clear()
reset_engine()


def _assert_test_database() -> None:
    url = make_url(get_settings().database_url)
    if "test" not in (url.database or ""):
        pytest.exit(f"Refusing to run integration tests against non-test database {url.database!r}.", returncode=2)


@pytest.fixture(scope="session")
def migrated_database():
    _assert_test_database()
    try:
        command.upgrade(Config("alembic.ini"), "head")
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        pytest.skip(f"PostgreSQL test database unavailable: {exc}")
    yield


def reseed() -> None:
    _assert_test_database()
    from app.seed.generator import reset_database, seed_database
    from app.services.forecasting import run_forecasts

    settings = get_settings()
    with get_session_factory()() as db:
        reset_database(db)
        seed_database(db, seed=settings.seed, anchor=settings.simulation_anchor_date, password_iterations=1000)
        run_forecasts(db, user_id=None, trigger="TEST_SEED")
        db.commit()


@pytest.fixture(scope="module")
def seeded(migrated_database):
    """A pristine dataset for each test module."""
    reseed()
    yield


@pytest.fixture
def fresh(migrated_database):
    """A pristine dataset for one test."""
    reseed()
    yield


@pytest.fixture(scope="session")
def client(migrated_database):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db(migrated_database):
    with get_session_factory()() as session:
        yield session


@pytest.fixture
def as_user(client, seeded):
    def factory(email: str) -> Api:
        return login(client, email)

    return factory


@pytest.fixture
def ids(db):
    """Lookup of facility and medicine ids by code (ids are deterministic but looked up for clarity)."""
    facilities = {f.code: f.id for f in db.scalars(select(Facility))}
    medicines = {m.code: m.id for m in db.scalars(select(Medicine))}
    return {"facility": facilities, "medicine": medicines}
