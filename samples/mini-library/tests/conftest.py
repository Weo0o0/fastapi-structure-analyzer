"""테스트용 DB 바꿔치기 (P23) — 운영 DB(library.db)는 건드리지 않습니다."""
import os

os.environ["DATABASE_URL"] = "sqlite://"                      # import 전에! (app.database가 읽음)
os.environ["JWT_SECRET"] = "FAKE-test-jwt-secret-for-pytest-0000"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from main import app

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def db_session():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db_session):
    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers(client):
    r = client.post("/auth/token", data={"username": "dev@example.com", "password": "FAKE-pass"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
