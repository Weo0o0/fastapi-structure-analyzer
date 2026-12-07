"""탐지 픽스처용 의존성 — 401을 던지는 인증과 조용한 의존성을 둡니다."""
from __future__ import annotations

from fastapi import HTTPException

raise RuntimeError("테스트 픽스처는 import·실행하지 않습니다")


def get_current_user():
    raise HTTPException(status_code=401, detail="로그인 필요")


def get_optional_user():
    return None
