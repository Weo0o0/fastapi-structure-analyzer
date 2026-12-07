"""탐지 신호 픽스처 — 전역 장치·제한 라이브러리 없이 패턴을 하나씩 둡니다."""
from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app import services
from app.deps import get_current_user, get_optional_user

raise RuntimeError("테스트 픽스처는 import·실행하지 않습니다")

logger = logging.getLogger(__name__)

router = APIRouter()


class _Limiter:
    def limit(self, *args, **kwargs):
        def wrap(func):
            return func
        return wrap


limiter = _Limiter()


@router.get("/log-direct")
def log_direct():
    logger.info("직접 로그")
    return {}


@router.get("/log-called")
def log_called():
    return services.log_warning()


@router.get("/log-logging-error")
def log_logging_error():
    logging.error("모듈 직접 호출")
    return {}


@router.get("/log-print")
def log_print():
    print("약한 신호")
    return {}


@router.get("/log-debug")
def log_debug():
    logger.debug("약한 신호")
    return {}


@router.get("/log-none")
def log_none():
    return {}


@router.post("/log-add-task")
def log_add_task(tasks: BackgroundTasks):
    tasks.add_task(services.write_log)
    return {}


@router.get("/auth-dep")
def auth_dep(user=Depends(get_current_user)):
    return {}


@router.get("/auth-direct")
def auth_direct():
    raise HTTPException(status_code=403, detail="권한 없음")


@router.get("/auth-partial")
def auth_partial(user=Depends(get_optional_user)):
    return {}


@router.post("/auth-missing")
def auth_missing():
    return {}


@router.get("/auth-na")
def auth_na():
    return {}


@router.get("/exc-direct")
def exc_direct():
    try:
        raise ValueError("x")
    except ValueError:
        logger.warning("직접 예외")
    return {}


@router.get("/exc-called")
def exc_called():
    return services.try_service()


@router.get("/exc-swallow")
def exc_swallow():
    try:
        int("x")
    except ValueError:
        pass
    return {}


@router.get("/exc-finally")
def exc_finally():
    try:
        return {}
    finally:
        pass


@router.get("/exc-none")
def exc_none():
    return {}


@router.get("/rate-429")
def rate_429():
    raise HTTPException(status_code=429, detail="너무 많음")


@router.get("/rate-decorator")
@limiter.limit("5/minute")
def rate_decorator():
    return {}


@router.get("/rate-none")
def rate_none():
    return {}


@router.post("/login")
def login():
    logger.info("로그인 시도")
    try:
        raise ValueError("x")
    except ValueError:
        raise HTTPException(status_code=401, detail="로그인 필요")


@router.get("/rate-optional-good")
def rate_optional_good():
    logger.info("로그")
    try:
        int("x")
    except ValueError:
        logger.warning("예외")
    return {}


@router.post("/login-no-auth")
def login_no_auth():
    logger.info("로그인")
    try:
        int("x")
    except ValueError:
        logger.warning("예외")
    return {}
