"""파일·폴더 제외 결과를 요청 단위로 반환합니다."""
import importlib.util
import json
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ..deps import get_root

router = APIRouter()

# 대상 프로젝트가 sys.path 앞에 있어도 분석기 모듈만 불러옵니다.
spec = importlib.util.spec_from_file_location("exclude_filter", Path(__file__).resolve().parents[2] / "exclude_filter.py")
exclude_filter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exclude_filter)


@router.post("/api/exclusions", include_in_schema=False)
async def exclusions(request: Request, root: Path = Depends(get_root)):
    raw = await request.body()
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
    except json.JSONDecodeError as exc:
        return JSONResponse({"error": f"JSON 파싱 오류: {exc.msg}"}, status_code=400)
    except (ValueError, RecursionError):
        return JSONResponse({"error": "올바른 JSON이 아닙니다."}, status_code=400)
    try:
        return await run_in_threadpool(exclude_filter.build_exclusions, root, payload if isinstance(payload, dict) else {})
    except exclude_filter.ExclusionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
