# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""오류 정보 노출(P35): 응답에 내부 오류를 싣는 것과 로그에만 남기는 것."""
import logging
import os
import traceback
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from app import config

logger = logging.getLogger("vuln_demo")
router = APIRouter(prefix="/errors", tags=["errors"])


@router.get("/divide-leak-vulnerable")
def divide_leak_vulnerable(a: int, b: int):
    try:
        return {"result": a / b}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/trace-leak-vulnerable")
def trace_leak_vulnerable(a: int, b: int):
    try:
        return {"result": a / b}
    except Exception as e:
        return JSONResponse(status_code=500, content={"trace": traceback.format_exc()})


@router.get("/debug/settings-vulnerable")
def debug_settings_vulnerable():
    # 호스트 환경변수 전체가 아니라 FAKE 값과 UPLOAD_DIR 만 돌려줍니다(그래도 설정 노출은 취약).
    return {"settings": {"SECRET_KEY": config.SECRET_KEY, "JWT_SECRET": config.JWT_SECRET,
                         "UPLOAD_DIR": os.environ.get("UPLOAD_DIR")}}


@router.get("/divide-safe")
def divide_safe(a: int, b: int):
    request_id = uuid.uuid4().hex[:8]
    try:
        return {"result": a / b}
    except Exception as exc:
        logger.exception("divide failed request_id=%s", request_id)
        return JSONResponse(
            status_code=500,
            content={"code": "internal_error", "message": "요청을 처리하지 못했습니다.", "request_id": request_id},
        )
