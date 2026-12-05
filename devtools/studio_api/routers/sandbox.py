"""⚡ API 테스트 샌드박스 (보호 장치는 sandbox_proxy에 그대로: localhost만, 리다이렉트 안 따라감, 스튜디오 포트 차단, 비밀값 마스킹)"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

import sandbox_proxy

from ..deps import get_root, get_studio_port
from ..schemas import SandboxRunRequest

router = APIRouter(prefix="/api/sandbox", tags=["API 테스트 샌드박스"])


@router.get("/spec", summary="엔드포인트 요청 양식 + 샘플 데이터")
def spec(id: str = "", base_url: str = "http://127.0.0.1:8000", root: Path = Depends(get_root)) -> Any:  # noqa: A002
    return sandbox_proxy.build_sandbox_spec(root, id, base_url)


@router.post("/run", summary="내 로컬 서버로 요청 실행 (+ SQLite 전/후 비교)")
def run(payload: SandboxRunRequest, root: Path = Depends(get_root),
        studio_port: int = Depends(get_studio_port)) -> Any:
    # 일반 def: FastAPI가 스레드에서 실행하므로 느린 로컬 호출이 서버 전체를 막지 않습니다.
    return sandbox_proxy.execute_sandbox_request(payload.model_dump(), root=root, studio_port=studio_port)
