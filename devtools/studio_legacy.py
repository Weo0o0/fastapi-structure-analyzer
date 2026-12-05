#!/usr/bin/env python3
"""
devtools/studio_legacy.py — 표준 라이브러리(http.server)만 쓰는 예전 스튜디오 서버

`python devtools/run_studio.py --legacy` 로 실행합니다. FastAPI를 설치할 수 없는 환경용이며,
FastAPI 버전(devtools/studio_api)과 같은 경로·같은 JSON·같은 보호 장치(Host 403, JSON 전용 POST 415,
경로 탈출 차단, 샌드박스 보호)를 유지합니다. 차이점: 잘못된 숫자 값(line=abc)을 0으로 바꿔 처리합니다.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

ensure_import_paths()

import frontend_loader
import local_guard
import codemap
import codemap_xray
import alembic_tracker
import audit_engine
import auth_matrix
import contract_engine
import db_diff
import live_errors
import outbound_coverage
import sandbox_proxy
import studio_ui
import trace_engine

MAX_POST_BYTES = 2 * 1024 * 1024
# 브라우저 주소창에 들어올 수 있는 정상 Host 이름 (DNS 리바인딩 공격 차단용)
ALLOWED_HOST_NAMES = local_guard.ALLOWED_HOST_NAMES  # 예전 이름 호환


def build_studio_server(root: Path, port: int) -> ThreadingHTTPServer:
    """스튜디오 HTTP 서버 객체를 만듭니다 (테스트에서도 재사용). 항상 127.0.0.1에만 바인딩합니다."""
    root = ensure_import_paths(root)
    studio_html_bytes = studio_ui.build_studio_html().encode("utf-8")
    error_store = live_errors.LiveErrorStore(root)

    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any):
            return

        def _send_json(self, obj: Any, status: int = 200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> tuple[dict[str, Any] | None, str]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None, "잘못된 Content-Length 헤더입니다."
            if length < 0 or length > MAX_POST_BYTES:
                return None, "요청 본문 크기가 허용 범위를 초과했습니다."
            if length == 0:
                return {}, ""
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
                return (data if isinstance(data, dict) else {}), ""
            except json.JSONDecodeError as je:
                return None, f"JSON 파싱 오류: {je.msg}"

        def _host_ok(self) -> bool:
            """Host 헤더가 127.0.0.1/localhost + 이 서버 포트가 아니면 거절합니다 (DNS 리바인딩 차단)."""
            if local_guard.host_header_ok(self.headers.get("Host"), self.server.server_address[1]):
                return True
            self._send_json({"error": local_guard.HOST_REJECT_MESSAGE}, status=403)
            return False

        def do_GET(self):
            if not self._host_ok():
                return
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)

            if parsed.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(studio_html_bytes)))
                self.end_headers()
                self.wfile.write(studio_html_bytes)
                return

            if frontend_loader.send_static(self, parsed.path):  # /static/css/*.css, /static/js/*.js (경로 탈출 차단)
                return

            if parsed.path == "/favicon.ico":
                # 브라우저가 자동으로 요청하는 아이콘: 콘솔 404 에러가 뜨지 않도록 빈 응답
                self.send_response(204)
                self.end_headers()
                return

            if parsed.path == "/api/status":
                self._send_json({"fingerprint": codemap.compute_fingerprint(root)})
                return

            if parsed.path == "/api/map":
                self._send_json(codemap.scan_project(root))
                return

            if parsed.path == "/api/tree":
                self._send_json(codemap_xray.build_file_tree(root))
                return

            if parsed.path == "/api/textfile":
                rel = qs.get("path", [""])[0]
                try:
                    self._send_json(codemap_xray.read_safe_text_file(root, rel))
                except Exception:
                    self._send_json({"error": "허용되지 않은 경로입니다."}, status=403)
                return

            if parsed.path == "/api/glossary":
                self._send_json(codemap.build_project_glossary(root))
                return

            if parsed.path == "/api/xray_list":
                self._send_json(codemap_xray.list_all_functions(root))
                return

            if parsed.path == "/api/xray":
                rel = qs.get("path", [""])[0]
                fn_name = qs.get("func", [""])[0]
                try:
                    ln = int(qs.get("line", ["0"])[0])
                except ValueError:
                    ln = 0
                try:
                    self._send_json(codemap_xray.dissect_function(root, rel, fn_name, ln))
                except Exception as exc:
                    self._send_json({"error": f"해부 오류: {exc}"}, status=400)
                return

            if parsed.path == "/api/file":
                rel = qs.get("path", [""])[0]
                try:
                    target = (root / rel).resolve()
                    target.relative_to(root.resolve())
                except Exception:
                    self._send_json({"error": "허용되지 않은 경로입니다."}, status=403)
                    return
                if not target.is_file() or target.suffix != ".py":
                    self._send_json({"error": "파이썬 파일을 찾을 수 없습니다."}, status=404)
                    return

                safe_content = codemap.mask_code_secrets(target.read_text(encoding="utf-8", errors="replace"))
                proj = codemap.scan_project(root)
                finfo = next((x for x in proj["files"] if x["path"] == rel), None)
                role = finfo["role"] if finfo else "UTIL"
                self._send_json({
                    "path": rel,
                    "content": safe_content,
                    "hints": codemap.explain_python_lines(safe_content),
                    "principles": codemap.analyze_file_principles(rel, role, safe_content, finfo),
                })
                return

            # --- Studio 1·2단계 핵심 라우트 ---
            if parsed.path == "/api/trace_detail":
                self._send_json(trace_engine.build_detailed_trace(root, qs.get("id", [""])[0]))
                return

            if parsed.path == "/api/audit":
                self._send_json(audit_engine.run_audit(root))
                return

            if parsed.path == "/api/alembic":
                self._send_json(alembic_tracker.track_alembic(root))
                return

            if parsed.path == "/api/sandbox/spec":
                ep_id = qs.get("id", [""])[0]
                base_url = qs.get("base_url", ["http://127.0.0.1:8000"])[0]
                self._send_json(sandbox_proxy.build_sandbox_spec(root, ep_id, base_url))
                return

            if parsed.path == "/api/live_errors":
                self._send_json(error_store.get_state())
                return

            # --- 나머지 20% (인증·계약서·DB실데이터·외부/테스트) 신규 라우트 ---
            if parsed.path == "/api/auth_matrix":
                self._send_json(auth_matrix.analyze_auth_matrix(root))
                return

            if parsed.path == "/api/contracts":
                self._send_json(contract_engine.analyze_contracts_and_pipeline(root))
                return

            if parsed.path == "/api/db_overview":
                self._send_json(db_diff.inspect_db_overview(root))
                return

            if parsed.path == "/api/outbound":
                self._send_json(outbound_coverage.analyze_outbound_and_coverage(root))
                return

            self.send_error(404)

        def do_POST(self):
            if not self._host_ok():
                return
            # 다른 웹사이트가 몰래 보내는 폼/텍스트 요청(CSRF)을 막기 위해 JSON 요청만 받습니다.
            # (브라우저는 다른 사이트에서 application/json 요청을 보낼 때 사전 확인을 거치고, 이 서버는 그걸 허락하지 않음)
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                self._send_json({"error": "Content-Type: application/json 요청만 허용됩니다."}, status=415)
                return
            parsed = urllib.parse.urlparse(self.path)
            payload, err = self._read_json_body()
            if err or payload is None:
                self._send_json({"error": err}, status=400)
                return

            if parsed.path == "/api/sandbox/run":
                self._send_json(sandbox_proxy.execute_sandbox_request(payload, root=root, studio_port=self.server.server_address[1]))
                return

            if parsed.path == "/api/live_errors":
                ev = error_store.record(payload)
                self._send_json({"ok": True, "event": ev})
                return

            if parsed.path == "/api/live_errors/clear":
                st = error_store.clear(payload.get("file"))
                self._send_json({"ok": True, "state": st})
                return

            self.send_error(404)

    return ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)


def run_legacy_server(root: Path, port: int, open_browser: bool):
    root = ensure_import_paths(root)
    server = build_studio_server(root, port)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print("=" * 76)
    print(f" 🚀 FastAPI 구조 분석기 (레거시 http.server 모드) 실행 중: {url}")
    print(f" 📁 자동 감지된 프로젝트 루트: {root}")
    print(" ✨ 기본: 레인 지도 · 자유 캔버스 · DB ERD · 파일 트리(Ctrl+B) · 함수 해부실")
    print(" ✨ 심층: 인증·인가 표 · 미들웨어/계약서 · SQLite 실데이터/Diff · 외부·업로드·테스트")
    print(" ✨ 실전: 추적 집중 모드 · 보안/N+1 진단 · API 샌드박스(JWT 자동주입) · 에러 점멸")
    print(" 🛑 종료: Ctrl+C")
    print("=" * 76, flush=True)

    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nFastAPI 구조 분석기 서버를 종료했습니다.")
        server.server_close()
