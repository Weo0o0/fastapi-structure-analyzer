"""화면: / (index.html 스튜디오 단계), /favicon.ico, /static/*"""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

import frontend_loader

router = APIRouter(include_in_schema=False)  # 화면 경로는 /docs API 목록에서 숨김


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return HTMLResponse(request.app.state.studio_html)


@router.get("/favicon.ico")
def favicon() -> Response:
    # 브라우저가 자동으로 요청하는 아이콘: 콘솔 404 에러가 뜨지 않도록 빈 응답
    return Response(status_code=204)


@router.get("/static/{file_path:path}")
def static_file(file_path: str, request: Request) -> Response:
    """css/js 폴더의 허용 확장자 파일만 내려줍니다. 검사는 frontend_loader.read_static()이 담당
    (폴더 탈출 · 숨김 파일 · 허용 안 된 확장자 · 인코딩 우회 차단 — 예전 서버와 같은 함수).

    Starlette StaticFiles 대신 이 함수를 쓰는 이유: 허용 폴더·확장자 목록과 검사 규칙을
    레거시 서버와 "같은 코드"로 유지하기 위해서입니다.
    file_path는 이미 %-해독된 값이라, 브라우저가 보낸 원래 경로(raw_path)를 넘겨
    해독을 read_static 안에서 "딱 한 번"만 하게 합니다(레거시와 동일).
    """
    raw = request.scope.get("raw_path", b"").decode("latin-1").split("?", 1)[0]
    found = frontend_loader.read_static(raw if raw.startswith("/static/") else "/static/" + file_path)
    if found is None:
        return Response(status_code=404)
    body, ctype = found
    return Response(body, media_type=ctype.split(";")[0], headers={
        "Content-Type": ctype,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-cache",
    })
