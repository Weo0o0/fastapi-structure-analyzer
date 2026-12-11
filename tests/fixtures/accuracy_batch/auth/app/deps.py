from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")
api_key_header = APIKeyHeader(name="X-API-Key")
TokenDep = Annotated[str, Depends(oauth2_scheme)]


class AccountRepo:
    def __init__(self, db):
        self.db = db


def get_db():
    return object()


def get_repository(repo_type):
    # DB 세션을 만들어 주는 팩터리. 인자 이름에 account가 들어가도 인증과 무관
    def _get(db=Depends(get_db)):
        return repo_type(db)

    return _get


def get_current_user(token: TokenDep):
    # 스킴(OAuth2PasswordBearer)이 근거. 401 raise는 없음
    return {"token": token}


def get_user_from_header(key: str = Security(api_key_header)):
    return key


def get_optional_user(token: Optional[str] = Depends(OAuth2PasswordBearer(tokenUrl="login", auto_error=False))):
    return token


def get_session_user(session_cache: dict):
    # 이름만 인증처럼 보이고 근거(스킴, 401)가 없음
    return session_cache.get("user")


def get_user_checked():
    raise HTTPException(status_code=401, detail="로그인이 필요합니다")


def user_authorizer(*, required: bool = True):
    return _strict_user if required else _optional_user


def _strict_user(token: TokenDep):
    return {"token": token}


def _optional_user(token: Optional[str] = Depends(OAuth2PasswordBearer(tokenUrl="login", auto_error=False))):
    return token
