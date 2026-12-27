"""프론트엔드 폴더 스캔 연결 상태 (선택 기능, OpenAPI 문서에는 숨김)"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

import frontend_scan

from ..deps import get_root
from ..schemas import FrontendPathIn

router = APIRouter(prefix="/api", tags=["프론트엔드 스캔"])


@router.get("/frontend", summary="프론트엔드 폴더 스캔 연결 상태와 결과", include_in_schema=False)
def get_frontend(request: Request, root: Path = Depends(get_root)):
    return request.app.state.frontend_state.current(root)


@router.post("/frontend", summary="프론트엔드 폴더 경로 연결 또는 해제", include_in_schema=False)
def set_frontend(payload: FrontendPathIn, request: Request, root: Path = Depends(get_root)):
    state = request.app.state.frontend_state
    if payload.path == "":
        return state.clear()
    try:
        return state.connect(root, payload.path)
    except frontend_scan.FrontendPathError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
