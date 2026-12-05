"""🔴 실시간 에러 점멸 (live_errors.py --pipe 가 여기로 이벤트를 보냅니다)"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

import live_errors
import loglevel_engine

from ..deps import get_error_store
from ..schemas import (
    LiveErrorClearIn,
    LiveErrorCleared,
    LiveErrorIn,
    LiveErrorRecorded,
    LiveErrorState,
    LogBatchIn,
)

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


@router.get("/logs", summary="수준별 실시간 로그 목록 조회")
def get_logs(
    levels: str | None = Query(None, description="쉼표로 구분한 수준 목록 (생략 시 전체)"),
    after: int = Query(0, ge=0, description="이 id 이후의 로그만 조회"),
    limit: int = Query(200, ge=1, le=500, description="최대 반환 건수 (1~500)"),
    q: str = Query("", max_length=100, description="대소문자 무시 검색어"),
    store: live_errors.LiveErrorStore = Depends(get_error_store),
):
    level_set: set[str] | None = None
    if levels is not None and levels.strip():
        parsed: set[str] = set()
        for raw in levels.split(","):
            tok = raw.strip()
            if not tok:
                continue
            norm = loglevel_engine.normalize_level(tok)
            if norm is None:
                return JSONResponse({"error": f"지원하지 않는 로그 수준입니다: {tok}"}, status_code=422)
            parsed.add(norm)
        level_set = parsed or None
    return store.get_logs(levels=level_set, after=after, limit=limit, q=q)


@router.post("/logs", summary="수준별 실시간 로그 배치 기록")
def post_logs(payload: LogBatchIn, store: live_errors.LiveErrorStore = Depends(get_error_store)):
    stored = store.record_logs([e.model_dump() for e in payload.entries])
    return {"stored": stored, "seq": store.log_seq}
