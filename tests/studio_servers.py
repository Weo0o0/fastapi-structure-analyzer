"""테스트 도우미: 스튜디오 서버를 레거시(http.server)와 FastAPI(uvicorn) 두 방식으로 띄웁니다.

FastAPI가 설치되지 않은 환경(표준 라이브러리만)에서는 FastAPI 쪽 테스트가 skip 됩니다.
  python -m unittest discover -s tests         # 레거시만 (+ FastAPI 테스트는 skip)
  pip install -r requirements-dev.txt 후 실행   # 두 방식 모두
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))

try:
    import fastapi  # noqa: F401
    import uvicorn
    HAS_FASTAPI = True
except ImportError:  # 표준 라이브러리만 있는 환경
    HAS_FASTAPI = False

try:
    import httpx  # noqa: F401  (FastAPI TestClient가 사용)
    HAS_TESTCLIENT = HAS_FASTAPI
except ImportError:
    HAS_TESTCLIENT = False

SKIP_FASTAPI = "FastAPI/uvicorn 미설치 (pip install -r requirements-dev.txt)"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FastAPIServerHandle:
    """레거시 ThreadingHTTPServer와 같은 모양(server_address, serve_forever, shutdown, server_close)으로
    실제 uvicorn 서버를 감싼 것. 그래서 기존 서버 테스트를 그대로 재사용할 수 있습니다."""

    def __init__(self, root: Path, port: int = 0):
        from studio_api import create_app

        port = port or free_port()
        self.server_address = ("127.0.0.1", port)
        self.app = create_app(root, port)
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="error",
                                access_log=False, server_header=False, proxy_headers=False)
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None  # 테스트 스레드에서 실행
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.time() + 10
        while not self._server.started and time.time() < deadline:
            time.sleep(0.02)
        if not self._server.started:
            raise RuntimeError("uvicorn 테스트 서버가 시작되지 않았습니다")

    def serve_forever(self):
        self._stopped.wait()

    def shutdown(self):
        self._server.should_exit = True
        self._thread.join(timeout=10)
        self._stopped.set()

    def server_close(self):
        pass


def build_fastapi_server(root: Path, port: int = 0) -> FastAPIServerHandle:
    return FastAPIServerHandle(root, port)


def server_builders():
    """(이름, 만드는 함수) 목록: 레거시는 항상, FastAPI는 설치돼 있을 때만"""
    import run_studio
    builders = [("legacy", run_studio.build_legacy_server)]
    if HAS_FASTAPI:
        builders.append(("fastapi", build_fastapi_server))
    return builders
