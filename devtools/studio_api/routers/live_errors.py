"""🔴 실시간 에러 점멸 (live_errors.py --pipe 가 여기로 이벤트를 보냅니다)"""
from __future__ import annotations

from fastapi import APIRouter, Depends

import live_errors

from ..deps import get_error_store
from ..schemas import LiveErrorClearIn, LiveErrorCleared, LiveErrorIn, LiveErrorRecorded, LiveErrorState

router = APIRouter(prefix="/api/live_errors", tags=["실시간 에러 점멸"])


@router.get("", summary="현재 에러 목록과 점멸 중인 파일", response_model=LiveErrorState)
def state(store: live_errors.LiveErrorStore = Depends(get_error_store)):
    return store.get_state()


@router.post("", summary="에러 이벤트 1건 기록", response_model=LiveErrorRecorded)
def record(payload: LiveErrorIn, store: live_errors.LiveErrorStore = Depends(get_error_store)):
    return {"ok": True, "event": store.record(payload.model_dump())}


@router.post("/clear", summary="에러 해소 처리 (file 생략 시 전체)", response_model=LiveErrorCleared)
def clear(payload: LiveErrorClearIn | None = None, store: live_errors.LiveErrorStore = Depends(get_error_store)):
    return {"ok": True, "state": store.clear(payload.file if payload else None)}
