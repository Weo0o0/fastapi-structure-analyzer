#!/usr/bin/env python3
"""
devtools/run_studio.py — FastAPI 구조 분석기 실행기

  python devtools/run_studio.py [분석할 폴더]            # FastAPI + uvicorn (기본)
  python devtools/run_studio.py [폴더] -p 8800 --no-browser
  python devtools/run_studio.py [폴더] --legacy          # 표준 라이브러리 서버 (FastAPI 없이)

폴더를 생략하면 프로젝트 루트를 자동 감지합니다(저장소만 받았다면 samples/mini-library).
어떤 모드든 서버는 127.0.0.1 에만 열립니다. FastAPI 모드의 API 문서: http://127.0.0.1:<포트>/docs
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import webbrowser
from pathlib import Path

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

ensure_import_paths()

import frontend_scan  # noqa: E402
import local_guard  # noqa: E402
import studio_legacy  # noqa: E402

# 예전 이름 호환 (테스트·다른 스크립트가 run_studio.build_studio_server를 불러도 동작)
build_studio_server = studio_legacy.build_studio_server
build_legacy_server = studio_legacy.build_studio_server
MAX_POST_BYTES = studio_legacy.MAX_POST_BYTES
ALLOWED_HOST_NAMES = local_guard.ALLOWED_HOST_NAMES

FASTAPI_MISSING_MESSAGE = """\
⚠️ FastAPI 모드에 필요한 패키지가 없습니다: {missing}

  방법 1) 설치 후 다시 실행 (가상환경 권장)
      pip install -r requirements.txt
  방법 2) 설치 없이 표준 라이브러리 서버로 실행
      python devtools/run_studio.py {target}--legacy
"""

BANNER = """\
============================================================================
 🚀 FastAPI 구조 분석기 실행 중 (FastAPI + uvicorn): {url}
 📁 분석 대상 프로젝트: {root}
 📚 API 문서(Swagger UI): {url}/docs   ← 이 컴퓨터(127.0.0.1)에서만 열립니다
 ✨ 기본: 레인 지도 · 자유 캔버스 · DB ERD · 파일 트리(Ctrl+B) · 함수 해부실
 ✨ 심층: 인증·인가 표 · 미들웨어/계약서 · SQLite 실데이터/Diff · 외부·업로드·테스트
 ✨ 실전: 추적 집중 모드 · 보안/N+1 진단 · API 샌드박스(JWT 자동주입) · 에러 점멸
 🛑 종료: Ctrl+C
============================================================================"""


def _missing_fastapi_packages() -> list[str]:
    missing = []
    for name in ("fastapi", "uvicorn", "pydantic"):
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    return missing


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def run_fastapi_server(root: Path, port: int, open_browser: bool, frontend: Path | str | None = None) -> int:
    import uvicorn

    from studio_api import create_app

    if not _port_free(port):
        print(f"⚠️ 포트 {port}를 이미 다른 프로그램이 쓰고 있습니다. -p 8800 처럼 다른 포트를 지정하세요.", file=sys.stderr)
        return 1

    app = create_app(root, port, frontend=frontend)
    url = f"http://127.0.0.1:{port}"
    print(BANNER.format(url=url, root=root), flush=True)
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    config = uvicorn.Config(
        app,
        host="127.0.0.1",      # 항상 이 컴퓨터에서만 접속 가능 (0.0.0.0 금지)
        port=port,
        reload=False,          # 코드 자동 재시작 끔 (분석 대상 폴더를 감시하는 건 화면의 실시간 감지가 담당)
        log_level="warning",
        access_log=False,
        server_header=False,
        proxy_headers=False,   # X-Forwarded-* 헤더를 믿지 않음
    )
    try:
        uvicorn.Server(config).run()
    except KeyboardInterrupt:
        pass
    print("\nFastAPI 구조 분석기 서버를 종료했습니다.")
    return 0


def _enable_line_buffering() -> None:
    """파이프/백그라운드 실행에서도 시작 안내 문구가 바로 보이도록 줄 단위로 출력합니다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True)
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _enable_line_buffering()
    parser = argparse.ArgumentParser(description="FastAPI 구조 분석기 실행기 (FastAPI 기본, --legacy는 표준 라이브러리 서버)")
    parser.add_argument("target", nargs="?", default="", help="분석할 프로젝트 폴더 (생략 시 자동 감지)")
    parser.add_argument("-p", "--port", type=int, default=8765, help="로컬 서버 포트 (기본 8765)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 실행 끄기")
    parser.add_argument("--legacy", action="store_true", help="FastAPI 없이 표준 라이브러리(http.server) 서버로 실행")
    parser.add_argument("--frontend", default=None, help="선택: 프론트엔드 폴더 경로 (React·HTML·JS 호출을 백엔드 라우트와 매칭)")
    args = parser.parse_args(argv)

    root = ensure_import_paths(args.target or None)
    if not root.is_dir():
        print(f"⚠️ 폴더를 찾을 수 없습니다: {root}", file=sys.stderr)
        return 1

    frontend_dir: Path | None = None
    if args.frontend is not None:
        try:
            frontend_dir = frontend_scan.resolve_frontend_dir(args.frontend)
        except frontend_scan.FrontendPathError as exc:
            print(f"⚠️ {exc}", file=sys.stderr)
            return 1

    if args.legacy:
        studio_legacy.run_legacy_server(root, args.port, open_browser=not args.no_browser, frontend=frontend_dir)
        return 0

    missing = _missing_fastapi_packages()
    if missing:
        target_txt = f"{args.target} " if args.target else ""
        print(FASTAPI_MISSING_MESSAGE.format(missing=", ".join(missing), target=target_txt), file=sys.stderr)
        return 2
    return run_fastapi_server(root, args.port, open_browser=not args.no_browser, frontend=frontend_dir)


if __name__ == "__main__":
    sys.exit(main())
