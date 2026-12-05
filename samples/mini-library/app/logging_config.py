"""로깅 설정 (P28) — JSON 한 줄 로그와 요청 ID를 남깁니다."""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware

from app import config

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
                "request_id": request_id_var.get(),
            },
            ensure_ascii=False,
        )


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        logger = logging.getLogger(__name__)
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("request failed")
            raise
        finally:
            request_id_var.reset(token)
        ms = int((time.perf_counter() - started) * 1000)
        payload = f"{request.method} {request.url.path} {response.status_code} {ms}ms"
        if response.status_code >= 500:
            logger.error(payload)
        elif response.status_code >= 400:
            logger.warning(payload)
        else:
            logger.info(payload)
        response.headers["X-Request-ID"] = request_id
        return response


def install_logging(app) -> None:
    setup_logging(getattr(config, "LOG_LEVEL", "INFO"))
    app.add_middleware(RequestLogMiddleware)
