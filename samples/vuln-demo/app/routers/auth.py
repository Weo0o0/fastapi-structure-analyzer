# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""비밀번호 저장(P33)과 로그인 보호(P34)."""
import hashlib
import hmac
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import login_guard
from app.database import get_db
from app.models import User

router = APIRouter(prefix="/auth", tags=["auth"])

PBKDF2_ROUNDS = 100_000


class Credentials(BaseModel):
    email: str
    password: str


class RegisterOut(BaseModel):
    id: int


class TokenOut(BaseModel):
    access_token: str
    token_type: str


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, digest_hex = stored.split("$")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), PBKDF2_ROUNDS)
    return hmac.compare_digest(digest.hex(), digest_hex)


@router.post("/register-plaintext-vulnerable", status_code=201, response_model=RegisterOut)
def register_plaintext_vulnerable(payload: Credentials, db: Session = Depends(get_db)):
    user = User(email=payload.email, password=payload.password, role="user")
    db.add(user)
    db.commit()
    return {"id": user.id}


@router.post("/register-md5-vulnerable", status_code=201, response_model=RegisterOut)
def register_md5_vulnerable(payload: Credentials, db: Session = Depends(get_db)):
    user = User(email=payload.email, password=hashlib.md5(payload.password.encode()).hexdigest(), role="user")
    db.add(user)
    db.commit()
    return {"id": user.id}


@router.post("/register-sha256-vulnerable", status_code=201, response_model=RegisterOut)
def register_sha256_vulnerable(payload: Credentials, db: Session = Depends(get_db)):
    user = User(email=payload.email, password=hashlib.sha256(payload.password.encode()).hexdigest(), role="user")
    db.add(user)
    db.commit()
    return {"id": user.id}


@router.post("/register-safe", status_code=201, response_model=RegisterOut)
def register_safe(payload: Credentials, db: Session = Depends(get_db)):
    user = User(email=payload.email, password=hash_password(payload.password), role="user")
    db.add(user)
    db.commit()
    return {"id": user.id}


@router.post("/login-plaintext-compare-vulnerable", response_model=TokenOut)
def login_plaintext_compare_vulnerable(payload: Credentials, request: Request, db: Session = Depends(get_db)):
    key = f"{payload.email}|{request.client.host}"
    login_guard.check_allowed(key)
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or user.password != payload.password:
        login_guard.record_failure(key)
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    return {"access_token": f"FAKE-token-{user.id}", "token_type": "bearer"}


@router.post("/login-no-limit-vulnerable", response_model=TokenOut)
def login_no_limit_vulnerable(payload: Credentials, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    return {"access_token": f"FAKE-token-{user.id}", "token_type": "bearer"}


@router.post("/login-xff-vulnerable", response_model=TokenOut)
def login_xff_vulnerable(payload: Credentials, request: Request, db: Session = Depends(get_db)):
    client_ip = request.headers.get("x-forwarded-for", "unknown")  # 클라이언트가 마음대로 바꿀 수 있는 값
    key = f"{payload.email}|{client_ip}"
    login_guard.check_allowed(key)
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password):
        login_guard.record_failure(key)
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    return {"access_token": f"FAKE-token-{user.id}", "token_type": "bearer"}


@router.post("/login-safe", response_model=TokenOut)
def login_safe(payload: Credentials, request: Request, db: Session = Depends(get_db)):
    key = f"{payload.email}|{request.client.host}"
    login_guard.check_allowed(key)
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password):
        login_guard.record_failure(key)
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    return {"access_token": f"FAKE-token-{user.id}", "token_type": "bearer"}
