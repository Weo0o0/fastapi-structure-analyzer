"""프로젝트 지도: 변경 감지, 전체 지도, 파일 트리, 파이썬 파일 상세, 텍스트 파일 미리보기"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

import codemap
import codemap_xray

from ..deps import get_root
from ..schemas import StatusOut

router = APIRouter(prefix="/api", tags=["프로젝트 지도"])


@router.get("/status", summary="변경 감지용 파일 지문", response_model=StatusOut)
def status(root: Path = Depends(get_root)):
    return {"fingerprint": codemap.compute_fingerprint(root)}


@router.get("/map", summary="레인 지도·ERD·API 목록 전체")
def project_map(root: Path = Depends(get_root)) -> Any:
    return codemap.scan_project(root)


@router.get("/tree", summary="파일 트리 (사이드바)")
def tree(root: Path = Depends(get_root)) -> Any:
    return codemap_xray.build_file_tree(root)


@router.get("/textfile", summary="텍스트 파일 미리보기 (.env 값은 마스킹)")
def textfile(path: str = "", root: Path = Depends(get_root)):
    try:
        return codemap_xray.read_safe_text_file(root, path)
    except Exception:
        return JSONResponse({"error": "허용되지 않은 경로입니다."}, status_code=403)


@router.get("/file", summary="파이썬 파일 코드 + 줄별 힌트 + 원리 분석")
def python_file(path: str = "", root: Path = Depends(get_root)):
    try:
        target = (root / path).resolve()
        target.relative_to(root.resolve())  # 프로젝트 폴더 밖 파일은 거절
    except Exception:
        return JSONResponse({"error": "허용되지 않은 경로입니다."}, status_code=403)
    if not target.is_file() or target.suffix != ".py":
        return JSONResponse({"error": "파이썬 파일을 찾을 수 없습니다."}, status_code=404)

    safe_content = codemap.mask_code_secrets(target.read_text(encoding="utf-8", errors="replace"))
    proj = codemap.scan_project(root)
    finfo = next((x for x in proj["files"] if x["path"] == path), None)
    role = finfo["role"] if finfo else "UTIL"
    return {
        "path": path,
        "content": safe_content,
        "hints": codemap.explain_python_lines(safe_content),
        "principles": codemap.analyze_file_principles(path, role, safe_content, finfo),
    }
