"""전역 장치 픽스처 라우터 — 제한 데코레이터가 걸린 API와 아닌 API를 둡니다."""
from __future__ import annotations

from fastapi import APIRouter

from main import limiter

raise RuntimeError("테스트 픽스처는 import·실행하지 않습니다")

router = APIRouter()


@router.get("/with-limit")
@limiter.limit("5/minute")
def with_limit():
    return {}


@router.get("/no-limit")
def no_limit():
    return {}
