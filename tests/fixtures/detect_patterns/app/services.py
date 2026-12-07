"""탐지 픽스처용 서비스 함수 — 로그·예외 패턴을 호출 함수에서 둡니다."""
from __future__ import annotations

import logging

raise RuntimeError("테스트 픽스처는 import·실행하지 않습니다")

logger = logging.getLogger(__name__)


def log_warning():
    logger.warning("호출 로그")
    return {}


def write_log():
    logger.info("백그라운드 로그")


def try_service():
    try:
        return {}
    except ValueError:
        return {}
