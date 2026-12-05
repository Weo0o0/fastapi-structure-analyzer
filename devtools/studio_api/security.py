"""로컬 전용 보호 미들웨어 (모든 요청이 라우터에 닿기 전에 먼저 거치는 문지기).

미들웨어(middleware) = 요청이 들어올 때와 응답이 나갈 때 "공통으로" 끼어드는 층입니다.
라우터마다 같은 검사를 반복해서 적지 않고 한 곳에서 처리합니다.

검사 순서 (예전 http.server 버전과 같은 순서·같은 상태코드)
  1) Host 헤더가 127.0.0.1 / localhost / [::1] + 이 서버 포트인가?  아니면 403  (DNS 리바인딩 차단)
  2) 본문이 있는 요청(POST 등)은 Content-Type: application/json 인가?  아니면 415  (CSRF 차단)
  3) 본문 크기가 2MB 이하인가?  넘으면 400, 길이를 안 밝히면 411
  + /api 응답에는 Cache-Control: no-store
"""
from __future__ import annotations

import json
from typing import Any, Callable

import local_guard

MAX_POST_BYTES = 2 * 1024 * 1024
BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


async def _send_json(send: Callable, status: int, obj: dict[str, Any]) -> None:
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
    ]})
    await send({"type": "http.response.body", "body": body})


class LocalOnlyGuard:
    """순수 ASGI 미들웨어. get_port()는 스튜디오 포트를 돌려주는 함수(app.state를 읽음)."""

    def __init__(self, app, get_port: Callable[[], int]):
        self.app = app
        self.get_port = get_port

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":  # 스튜디오는 웹소켓을 쓰지 않습니다
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":  # lifespan 등
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}

        # 1) Host 검사
        if not local_guard.host_header_ok(headers.get("host"), self.get_port()):
            await _send_json(send, 403, {"error": local_guard.HOST_REJECT_MESSAGE})
            return

        # 2)·3) 본문이 있는 요청: JSON만, 크기 제한
        if scope["method"] in BODY_METHODS:
            ctype = headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype != "application/json":
                await _send_json(send, 415, {"error": "Content-Type: application/json 요청만 허용됩니다."})
                return
            length_txt = headers.get("content-length")
            if length_txt is None:
                await _send_json(send, 411, {"error": "Content-Length 헤더가 필요합니다."})
                return
            try:
                length = int(length_txt)
            except ValueError:
                await _send_json(send, 400, {"error": "잘못된 Content-Length 헤더입니다."})
                return
            if length < 0 or length > MAX_POST_BYTES:
                await _send_json(send, 400, {"error": "요청 본문 크기가 허용 범위를 초과했습니다."})
                return

        # + /api 응답은 브라우저가 캐시하지 않도록
        is_api = scope["path"].startswith("/api/")

        async def send_wrapper(message):
            if is_api and message["type"] == "http.response.start":
                hdrs = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                hdrs.append((b"cache-control", b"no-store"))
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, receive, send_wrapper)
