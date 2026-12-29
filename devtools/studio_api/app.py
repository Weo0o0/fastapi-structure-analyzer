"""FastAPI 앱 조립"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import frontend_scan
import live_errors
import studio_ui
from project_root import ensure_import_paths

from .security import LocalOnlyGuard
from .routers import analysis, comprehensive_report, exclusions, frontend as frontend_router, glossary, live_errors as live_errors_router, pages, project, sandbox, trace, xray


DOCS_DESCRIPTION = """
**FastAPI 백엔드를 지도로 보여주는 학습 도구, FastAPI 구조 분석기(FastAPI Structure Analyzer)의 내부 API**입니다.
스튜디오 화면(`/`)이 바로 이 API들을 불러서 그림을 그립니다.

- 🔒 **이 문서와 API는 내 컴퓨터(127.0.0.1)에서만 열립니다.** 서버가 127.0.0.1에만 바인딩되고,
  Host 헤더가 `127.0.0.1 / localhost / [::1] : 이 포트`가 아니면 403으로 거절합니다.
- ✉️ POST는 `Content-Type: application/json`만 받습니다(아니면 415). 값 형식이 틀리면 422와 함께 한국어 `error` 설명을 돌려줍니다.
- 🧪 **Try it out**으로 직접 호출해 볼 수 있습니다. 분석 대상 코드는 실행하지 않고 읽기만 합니다
  (샌드박스 실행만 내 로컬 서버로 실제 요청을 보냅니다).
- ℹ️ 이 문서 화면의 디자인 파일(Swagger UI)은 인터넷 CDN에서 받아오므로, 오프라인이면 문서 화면만 비어 보일 수 있습니다. API 자체는 오프라인에서도 동작합니다.
"""

OPENAPI_TAGS = [
    {"name": "프로젝트 지도", "description": "레인 지도·ERD·파일 트리·파일 상세(줄별 힌트). 화면이 2초마다 /api/status로 변경을 감지합니다."},
    {"name": "함수 해부실", "description": "함수 하나를 순서도·변수 변신·한 줄 해부·ORM→SQL·호출 릴레이로 분해합니다."},
    {"name": "원리 도감", "description": "타입 힌트·async·데코레이터·상속 등 원리를 내 프로젝트 코드 예시로 설명합니다."},
    {"name": "심층 분석·진단", "description": "보안·N+1 진단, 인증·인가 표, 미들웨어·계약서, SQLite 데이터, 외부 호출·테스트, Alembic 이력."},
    {"name": "API 추적", "description": "API 하나가 지나가는 함수·스키마·모델을 단계 카드로 보여줍니다."},
    {"name": "API 테스트 샌드박스", "description": "내 로컬 백엔드(127.0.0.1)로 실제 요청을 보냅니다. 리다이렉트는 따라가지 않고, 스튜디오 자신의 포트는 호출할 수 없습니다."},
    {"name": "실시간 에러 점멸", "description": "`live_errors.py --pipe`가 보낸 서버 에러를 모아 지도 카드를 깜빡이게 합니다."},
]

# 자주 나오는 Pydantic 오류 종류 → 한국어
KO_ERROR_TYPES = {
    "int_parsing": "정수여야 합니다",
    "int_type": "정수여야 합니다",
    "greater_than_equal": "허용 최솟값 이상이어야 합니다",
    "less_than_equal": "허용 최댓값 이하여야 합니다",
    "string_type": "문자열이어야 합니다",
    "string_too_long": "문자열 길이가 허용 범위를 초과했습니다",
    "too_long": "항목 수가 허용 범위를 초과했습니다",
    "list_type": "배열([...])여야 합니다",
    "dict_type": "JSON 객체({...})여야 합니다",
    "model_attributes_type": "JSON 객체({...})여야 합니다",
    "json_invalid": "올바른 JSON이 아닙니다",
    "missing": "필수 값이 없습니다",
}


def _validation_message(errors: list[dict]) -> str:
    """Pydantic 검사 오류를 한 줄 한국어 설명으로 바꿉니다. 예) 'line: 정수가 아닙니다 (받은 값: abc)'"""
    parts = []
    for e in errors[:3]:
        loc = ".".join(str(x) for x in e.get("loc", ()) if x not in ("query", "body") and not isinstance(x, int))
        got = e.get("input")
        got_txt = f" (받은 값: {got!r})" if isinstance(got, (str, int, float)) and e.get("type") != "json_invalid" else ""
        msg = KO_ERROR_TYPES.get(e.get("type", ""), e.get("msg", "형식 오류"))
        parts.append(f"{loc or '요청 본문'}: {msg}{got_txt}")
    return "요청 값이 올바르지 않습니다 — " + "; ".join(parts)


def create_app(root: Path, port: int = 8765, frontend: Path | str | None = None) -> FastAPI:
    """분석 대상 폴더(root)와 스튜디오 포트(port), 선택적 프론트 폴더(frontend)를 받아 앱을 만듭니다."""
    root = ensure_import_paths(root)
    # redirect_slashes=False: "/static" → "/static/" 같은 자동 307 이동을 끔 (레거시처럼 그냥 404)
    app = FastAPI(
        title="FastAPI 구조 분석기 API",
        version="3.0",
        description=DOCS_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        redirect_slashes=False,
        redoc_url=None,  # 문서는 /docs (Swagger UI) 하나만
    )

    # 요청마다 다시 만들 필요가 없는 값은 app.state에 보관하고 deps.py가 꺼내 줍니다.
    app.state.root = root
    app.state.studio_port = port
    app.state.error_store = live_errors.LiveErrorStore(root)
    app.state.studio_html = studio_ui.build_studio_html()
    app.state.frontend_state = frontend_scan.FrontendState(frontend)

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 422 응답에도 예전 서버처럼 "error" 키를 넣어 둡니다.
        # 화면 JS는 data.error가 있으면 빨간 안내문을 보여 주므로 JS를 고치지 않아도 됩니다.
        errors = jsonable_encoder(exc.errors())
        return JSONResponse({"error": _validation_message(errors), "detail": errors}, status_code=422)

    # 로컬 전용 문지기: Host 검사(403) → JSON 전용 POST(415) → 본문 크기(400/411)
    app.add_middleware(LocalOnlyGuard, get_port=lambda: app.state.studio_port)

    for r in (pages, project, xray, glossary, analysis, trace, sandbox, live_errors_router, frontend_router, exclusions, comprehensive_report):
        app.include_router(r.router)
    return app
