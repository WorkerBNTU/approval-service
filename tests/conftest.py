import os

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import get_db
from app.main import app

TEST_DB_URL = "sqlite:///./test_approval.db"
_test_engine = None


@pytest.fixture(scope="session", autouse=True)
def setup_test_database() -> None:
    global _test_engine

    if os.path.exists("test_approval.db"):
        os.remove("test_approval.db")

    os.environ["DATABASE_URL"] = TEST_DB_URL
    get_settings.cache_clear()

    _test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.upgrade(alembic_cfg, "head")

    yield

    get_settings.cache_clear()
    if _test_engine is not None:
        _test_engine.dispose()
        _test_engine = None
    if os.path.exists("test_approval.db"):
        os.remove("test_approval.db")


@pytest.fixture()
def db_session():
    assert _test_engine is not None
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_test_engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def auth_headers(
    workspace_id: str,
    user_id: str = "usr_creator",
    actions: str = "approval:read,approval:create,approval:decide,approval:cancel",
) -> dict[str, str]:
    return {
        "X-User-Id": user_id,
        "X-Workspace-Id": workspace_id,
        "X-User-Actions": actions,
    }
