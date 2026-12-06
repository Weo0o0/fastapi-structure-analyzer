# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""vuln-demo 진입점: 라우터 등록 + FAKE 시드 데이터."""
from fastapi import FastAPI

from app.database import Base, SessionLocal, engine
from app.models import Document, Item, User
from app.routers import auth, documents, errors, files, pages, race, sqli, system
from app.routers.auth import hash_password


def seed(db) -> None:
    db.add_all([
        Item(title="FAKE 연필", price=1000, stock=10),
        Item(title="FAKE 공책", price=2500, stock=5),
        Item(title="FAKE 지우개", price=500, stock=20),
    ])
    db.add_all([  # id 1,2,3 = documents.py 의 FAKE-token-alice|bob|admin
        User(email="alice@example.com", password=hash_password("FAKE-alice-pw"), role="user"),
        User(email="bob@example.com", password=hash_password("FAKE-bob-pw"), role="user"),
        User(email="admin@example.com", password=hash_password("FAKE-admin-pw"), role="admin"),
    ])
    db.add_all([
        Document(owner_id=1, title="FAKE 앨리스의 문서"),
        Document(owner_id=2, title="FAKE 밥의 문서"),
    ])
    db.commit()


Base.metadata.create_all(bind=engine)
with SessionLocal() as session:
    seed(session)

app = FastAPI(title="vuln-demo", debug=True)  # 일부러 나쁜 예: SEC-017 debug=True

app.include_router(sqli.router)
app.include_router(files.router)
app.include_router(pages.router)
app.include_router(system.router)
app.include_router(documents.router)
app.include_router(auth.router)
app.include_router(errors.router)
app.include_router(race.router)
