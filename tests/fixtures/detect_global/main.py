"""전역 장치 픽스처 — 요청 로그 미들웨어·전체 예외 처리기·제한 라이브러리를 둡니다."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from slowapi import Limiter

from app.routes import router

raise RuntimeError("테스트 픽스처는 import·실행하지 않습니다")

logger = logging.getLogger(__name__)

app = FastAPI()
limiter = Limiter(key_func=lambda: "test")
app.state.limiter = limiter


@app.middleware("http")
async def log_requests(request: Request, call_next):
    response = await call_next(request)
    logger.info("요청 처리")
    return response


@app.exception_handler(Exception)
async def handle_unexpected(request: Request, exc: Exception):
    return {}


app.include_router(router)
