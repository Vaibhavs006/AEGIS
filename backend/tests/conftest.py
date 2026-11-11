"""Test configuration. The environment is set before any application module is imported:
an isolated SQLite database and data directory, the mock provider and the mock executor."""

from __future__ import annotations

import os
import tempfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="aegis-tests-"))
os.environ.update(
    AEGIS_ENV="test",
    # Set AEGIS_TEST_POSTGRES_URL to run the suite against PostgreSQL + pgvector instead.
    AEGIS_DATABASE_URL=os.environ.get("AEGIS_TEST_POSTGRES_URL") or f"sqlite:///{_TMP / 'test.db'}",
    AEGIS_DATA_DIR=str(_TMP),
    AEGIS_EXECUTOR="mock",
    AEGIS_LLM_PROVIDER="mock",
    AEGIS_EXECUTION_MODE="inline",
    AEGIS_RATE_LIMIT_PER_MINUTE="100000",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import models as m  # noqa: E402
from app.database.base import Base, create_all, get_engine, session_scope  # noqa: E402
from app.services.workflows import create_project, create_workflow  # noqa: E402

OBJECTIVE = (
    "Investigate whether different machine-learning approaches can improve classification "
    "performance on a highly imbalanced dataset, check for leakage and report reproducibly."
)
SMALL = {"budget": {"max_hypotheses": 2, "optuna_trials": 2, "replication_splits": 3}, "dataset": {"n_rows": 1200}}


@pytest.fixture(scope="session", autouse=True)
def _schema() -> None:
    if get_engine().dialect.name == "postgresql":
        # A dedicated test database is expected; start from an empty schema.
        Base.metadata.drop_all(get_engine())
    create_all()


@pytest.fixture
def db() -> Iterator[Session]:
    with session_scope() as session:
        yield session


@pytest.fixture
def clean_db() -> Iterator[Session]:
    """A database with empty tables, for tests that assert on global state."""
    Base.metadata.drop_all(get_engine())
    create_all()
    with session_scope() as session:
        yield session


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def make_workflow(overrides: dict | None = None, preset: str = "synthetic_imbalanced") -> uuid.UUID:
    merged = {**SMALL, **(overrides or {})}
    merged["budget"] = {**SMALL["budget"], **(overrides or {}).get("budget", {})}
    with session_scope() as session:
        project = create_project(
            session, name="test project", objective=OBJECTIVE, constraints={"dataset_preset": preset}
        )
        return create_workflow(session, project, merged).id


def wait_for(client: TestClient, run_id: str, states: set[str], timeout: float = 120.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/v1/runs/{run_id}").json()
        if run["status"] in states:
            return run
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} did not reach {states}; last status {run['status']}")


def tasks_of(session: Session, workflow_id: uuid.UUID) -> dict[str, m.Task]:
    from sqlalchemy import select

    return {t.key: t for t in session.scalars(select(m.Task).where(m.Task.workflow_id == workflow_id))}
