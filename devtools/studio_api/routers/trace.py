"""🎯 추적 집중 모드"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

import trace_engine

from ..deps import get_root

router = APIRouter(prefix="/api", tags=["API 추적"])


@router.get("/trace_detail", summary="API 1개의 바통 터치 단계 카드")
def trace_detail(id: str = "", root: Path = Depends(get_root)) -> Any:  # noqa: A002 (쿼리 이름이 id)
    return trace_engine.build_detailed_trace(root, id)
