"""종합 보고서를 화면용 JSON 또는 Markdown 첨부 파일로 반환합니다."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from ..deps import get_root

router = APIRouter()
spec = importlib.util.spec_from_file_location("comprehensive_report", Path(__file__).resolve().parents[2] / "comprehensive_report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


@router.post("/api/comprehensive_report", summary="종합 보고서 생성", include_in_schema=False)
async def comprehensive_report(request: Request, root: Path = Depends(get_root)):
    try:
        items, fmt = report.parse_report_request(await request.body())
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    result = await run_in_threadpool(report.build_comprehensive_report, root, items)
    if fmt == "md":
        return Response(result["markdown"], media_type=report.MD_TYPE, headers=report.MD_HEADERS)
    return result
