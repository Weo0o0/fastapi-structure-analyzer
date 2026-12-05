"""라우터 함수들이 Depends(...)로 받아 쓰는 공용 값.

예전 http.server 버전은 핸들러 클래스가 바깥 변수(root, error_store)를 직접 잡아 썼습니다.
FastAPI에서는 "필요한 값을 함수 인자로 선언하면 프레임워크가 넣어 주는" 의존성 주입(Depends)을 씁니다.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Request

import live_errors


def get_root(request: Request) -> Path:
    """분석 대상 프로젝트 폴더"""
    return request.app.state.root


def get_error_store(request: Request) -> live_errors.LiveErrorStore:
    """실시간 에러 저장소 (서버가 살아 있는 동안 메모리에 유지)"""
    return request.app.state.error_store


def get_studio_port(request: Request) -> int:
    """스튜디오 자신의 포트 (샌드박스가 스튜디오를 다시 부르지 못하게 막을 때 사용)"""
    return request.app.state.studio_port
