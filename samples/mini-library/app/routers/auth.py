from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.security import OAuth2PasswordRequestForm

router = APIRouter(prefix="/auth", tags=["auth"])

# ⚠️ 학습용 가짜 토큰입니다. 실제 서비스는 JWT를 서명·검증해야 합니다.
FAKE_TOKEN = "FAKE-demo-access-token"


@router.post("/token")
def login(form: OAuth2PasswordRequestForm = Depends()):
    return {"access_token": FAKE_TOKEN, "token_type": "bearer"}


@router.get("/me")
def read_me(authorization: str | None = Header(default=None), access_token: str | None = None):
    """토큰이 맞으면 내 정보, 틀리면 401 (인증 실패 로그 실습용)"""
    token = (authorization or "").removeprefix("Bearer ").strip() or (access_token or "")
    if token != FAKE_TOKEN:
        raise HTTPException(status_code=401, detail="토큰이 없거나 올바르지 않습니다.")
    return {"username": "dev@example.com"}
