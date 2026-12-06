# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""테스트 공통 준비: 메모리 DB + 시드, 업로드 폴더는 tmp_path, 로그인 시도 기록 초기화."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import login_guard
from app.database import Base, get_db
from app.routers import files
from main import app, seed


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    seed(session)
    yield session
    session.close()


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch, tmp_path):
    monkeypatch.setattr(files, "UPLOAD_DIR", tmp_path)  # 커밋 대상 파일이 생기지 않게
    login_guard._failures.clear()


@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()
