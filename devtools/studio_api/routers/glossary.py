"""📖 원리 도감"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

import codemap

from ..deps import get_root

router = APIRouter(prefix="/api", tags=["원리 도감"])


@router.get("/glossary", summary="내 프로젝트 코드로 보는 파이썬·백엔드 원리")
def glossary(root: Path = Depends(get_root)) -> Any:
    return codemap.build_project_glossary(root)
