"""🔬 함수 해부실"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

import codemap_xray

from ..deps import get_root

router = APIRouter(prefix="/api", tags=["함수 해부실"])


@router.get("/xray_list", summary="해부할 수 있는 함수 목록")
def xray_list(root: Path = Depends(get_root)) -> Any:
    return codemap_xray.list_all_functions(root)


@router.get("/xray", summary="함수 1개 해부 (순서도·변수 시뮬레이터·한 줄 해부·ORM→SQL·호출 릴레이)")
def xray(
    path: str = Query("", description="프로젝트 기준 파일 경로", examples=["app/services/book_service.py"]),
    # 파이썬 변수명은 func_name, URL 쿼리 이름은 예전 그대로 func (alias).
    # 변수명을 func로 두면 옛 FastAPI(0.115)가 스레드풀 호출 인자 func와 충돌해 500이 납니다.
    func_name: str = Query("", alias="func", description="함수 이름", examples=["create_book"]),
    line: int = Query(0, ge=0, description="함수가 시작하는 줄 (정수). 예전엔 'abc'를 0으로 바꿨지만 이제 422"),
    root: Path = Depends(get_root),
):
    try:
        return codemap_xray.dissect_function(root, path, func_name, line)
    except Exception as exc:
        return JSONResponse({"error": f"해부 오류: {exc}"}, status_code=400)
