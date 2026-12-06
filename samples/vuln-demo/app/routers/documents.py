# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""부적절한 인가(P32): 로그인만 확인 vs 내 것인지 확인, 403 vs 404."""
from dataclasses import dataclass

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Document

router = APIRouter(prefix="/documents", tags=["documents"])


@dataclass(frozen=True)
class CurrentUser:
    id: int
    role: str


# 가짜 인증: `Authorization: Bearer FAKE-token-alice|bob|admin` (id 는 main.py 시드와 같습니다)
FAKE_USERS = {
    "FAKE-token-alice": CurrentUser(id=1, role="user"),
    "FAKE-token-bob": CurrentUser(id=2, role="user"),
    "FAKE-token-admin": CurrentUser(id=3, role="admin"),
}


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    owner_id: int
    title: str


def get_current_user(authorization: str = Header(default="")) -> CurrentUser:
    user = FAKE_USERS.get(authorization.removeprefix("Bearer ").strip())
    if user is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return user


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "admin":  # 역할 부족은 403 이 맞습니다 (SEC-014 가 잡으면 안 되는 예)
        raise HTTPException(status_code=403, detail="관리자만 볼 수 있습니다.")
    return user


@router.get("/{doc_id}/no-owner-vulnerable", response_model=DocumentOut)
def read_document_no_owner_vulnerable(
    doc_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="문서를 찾을 수 없습니다.")
    return doc


@router.get("/{doc_id}/403-vulnerable", response_model=DocumentOut)
def read_document_403_vulnerable(
    doc_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="문서를 찾을 수 없습니다.")
    if doc.owner_id != user.id:
        raise HTTPException(status_code=403, detail="남의 문서입니다.")  # 문서가 '있다'는 사실이 새어 나갑니다
    return doc


@router.get("/{doc_id}/safe", response_model=DocumentOut)
def read_document_safe(
    doc_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = db.get(Document, doc_id)
    if doc is None or doc.owner_id != user.id:
        raise HTTPException(status_code=404, detail="문서를 찾을 수 없습니다.")
    return doc


@router.get("/all-admin-safe", response_model=list[DocumentOut])
def list_all_admin_safe(
    limit: int = 20, admin: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)
):
    return db.query(Document).limit(limit).all()
