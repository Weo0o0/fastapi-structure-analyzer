"""탐지 패턴 픽스처 진입점."""
from __future__ import annotations

from fastapi import FastAPI

from app.routes import router

raise RuntimeError("테스트 픽스처는 import·실행하지 않습니다")

app = FastAPI()
app.include_router(router)
