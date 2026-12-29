#!/usr/bin/env python3
"""
devtools/studio_legacy.py — 표준 라이브러리(http.server)만 쓰는 예전 스튜디오 서버

`python devtools/run_studio.py --legacy` 로 실행합니다. FastAPI를 설치할 수 없는 환경용이며,
FastAPI 버전(devtools/studio_api)과 같은 경로·같은 JSON·같은 보호 장치(Host 403, JSON 전용 POST 415,
경로 탈출 차단, 샌드박스 보호)를 유지합니다. 차이점: 잘못된 숫자 값(line=abc)을 0으로 바꿔 처리합니다.
"""

from __future__ import annotations

import importlib.util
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
import frontend_scan
import local_guard
import codemap
import codemap_xray
import alembic_tracker
import audit_engine
import auth_matrix
import contract_engine
import db_diff
import detect_coverage
import diagnosis_report
import envflow_engine
import live_errors
import loglevel_engine
import outbound_coverage
import rule_catalog
import sandbox_proxy
import studio_ui
import testmap_engine
import trace_engine

spec = importlib.util.spec_from_file_location("comprehensive_report", DEVTOOLS_DIR / "comprehensive_report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

MAX_POST_BYTES = 2 * 1024 * 1024
# 브라우저 주소창에 들어올 수 있는 정상 Host 이름 (DNS 리바인딩 공격 차단용)
ALLOWED_HOST_NAMES = local_guard.ALLOWED_HOST_NAMES  # 예전 이름 호환


def build_studio_server(root: Path, port: int, frontend: Path | str | None = None) -> ThreadingHTTPServer:
    """스튜디오 HTTP 서버 객체를 만듭니다 (테스트에서도 재사용). 항상 127.0.0.1에만 바인딩합니다."""
    root = ensure_import_paths(root)
    studio_html_bytes = studio_ui.build_studio_html().encode("utf-8")
    error_store = live_errors.LiveErrorStore(root)
    frontend_state = frontend_scan.FrontendState(frontend)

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

        def _send_bytes(self, body: bytes, content_type: str, status: int = 200, extra_headers: dict[str, str] | None = None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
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

            if parsed.path == "/api/frontend":
                self._send_json(frontend_state.current(root))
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

            if parsed.path == "/api/rules":
                cat = qs.get("category", [None])[0]
                self._send_json(rule_catalog.build_rules_catalog(root, category=cat))
                return

            if parsed.path == "/api/diagnosis_report":
                fmt, scope, download = (qs.get("format", ["json"])[0], qs.get("scope", ["security"])[0], qs.get("download", ["0"])[0])
                if fmt not in ("json", "csv", "md"):
                    self._send_json({"error": "format은 json, csv, md 중 하나여야 합니다."}, status=400)
                    return
                if scope not in ("security", "all"):
                    self._send_json({"error": "scope는 security 또는 all이어야 합니다."}, status=400)
                    return
                if download not in ("0", "1"):
                    self._send_json({"error": "download는 0 또는 1이어야 합니다."}, status=400)
                    return
                meta, rows = diagnosis_report.build_rows(root, scope)
                if fmt == "json":
                    self._send_json({"meta": meta, "columns": diagnosis_report.COLUMNS, "rows": rows})
                    return
                if fmt == "csv":
                    body, content_type, filename = diagnosis_report.render_csv(rows), "text/csv; charset=utf-8", "diagnosis-report.csv"
                else:
                    body, content_type, filename = diagnosis_report.render_markdown(meta, rows).encode("utf-8"), "text/markdown; charset=utf-8", "diagnosis-report.md"
                headers = {"X-Content-Type-Options": "nosniff"}
                if download == "1":
                    headers["Content-Disposition"] = f'attachment; filename="{filename}"'
                self._send_bytes(body, content_type, extra_headers=headers)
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

            if parsed.path == "/api/live_errors/logs":
                levels_raw = qs.get("levels", [None])[0]
                level_set: set[str] | None = None
                if levels_raw is not None and levels_raw.strip():
                    parsed_lvls: set[str] = set()
                    for tok in (t.strip() for t in levels_raw.split(",") if t.strip()):
                        norm = loglevel_engine.normalize_level(tok)
                        if norm is None:
                            self._send_json({"error": f"지원하지 않는 로그 수준입니다: {tok}"}, status=400)
                            return
                        parsed_lvls.add(norm)
                    level_set = parsed_lvls or None
                try:
                    after = int(qs.get("after", ["0"])[0])
                    limit = int(qs.get("limit", ["200"])[0])
                except ValueError:
                    self._send_json({"error": "after·limit 파라미터는 정수여야 합니다."}, status=400)
                    return
                if after < 0 or not (1 <= limit <= 500):
                    self._send_json({"error": "after는 0 이상, limit는 1~500 범위여야 합니다."}, status=400)
                    return
                q_str = qs.get("q", [""])[0]
                if len(q_str) > 100:
                    self._send_json({"error": "검색어(q)는 100자 이하여야 합니다."}, status=400)
                    return
                self._send_json(error_store.get_logs(levels=level_set, after=after, limit=limit, q=q_str))
                return

            # --- 나머지 20% (인증·계약서·DB실데이터·외부/테스트) 신규 라우트 ---
            if parsed.path == "/api/auth_matrix":
                self._send_json(auth_matrix.analyze_auth_matrix(root))
                return

            if parsed.path == "/api/contracts":
                self._send_json(contract_engine.analyze_contracts_and_pipeline(root))
                return

            if parsed.path == "/api/detect_coverage":
                self._send_json(detect_coverage.analyze_detect_coverage(root))
                return

            if parsed.path == "/api/db_overview":
                self._send_json(db_diff.inspect_db_overview(root))
                return

            if parsed.path == "/api/outbound":
                self._send_json(outbound_coverage.analyze_outbound_and_coverage(root))
                return

            if parsed.path == "/api/test_map":
                self._send_json(testmap_engine.analyze_test_map(root))
                return

            if parsed.path == "/api/env_flow":
                self._send_json(envflow_engine.analyze_env_flow(root))
                return

            if parsed.path == "/api/log_config":
                self._send_json(loglevel_engine.analyze_logging_config(root))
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
            if parsed.path == "/api/exclusions":
                import importlib.util

                # 대상 프로젝트가 sys.path 앞에 있어도 분석기 모듈만 불러옵니다.
                spec = importlib.util.spec_from_file_location("exclude_filter", DEVTOOLS_DIR / "exclude_filter.py")
                exclude_filter = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(exclude_filter)
                if self.headers.get("Content-Length") is None:
                    self._send_json({"error": "Content-Length 헤더가 필요합니다."}, status=411)
                    return
                try:
                    payload, err = self._read_json_body()
                except (ValueError, RecursionError):
                    self._send_json({"error": "올바른 JSON이 아닙니다."}, status=400)
                    return
                if err:
                    self._send_json({"error": err}, status=400)
                    return
                try:
                    self._send_json(exclude_filter.build_exclusions(root, payload))
                except exclude_filter.ExclusionError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            if parsed.path == "/api/comprehensive_report":
                length_text = self.headers.get("Content-Length")
                if length_text is None:
                    self._send_json({"error": "Content-Length 헤더가 필요합니다."}, status=411)
                    return
                try:
                    length = int(length_text)
                except ValueError:
                    self._send_json({"error": "잘못된 Content-Length 헤더입니다."}, status=400)
                    return
                if not 0 <= length <= MAX_POST_BYTES:
                    self._send_json({"error": "요청 본문 크기가 허용 범위를 초과했습니다."}, status=400)
                    return
                try:
                    items, fmt = report.parse_report_request(self.rfile.read(length))
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                result = report.build_comprehensive_report(root, items)
                if fmt == "md":
                    self._send_bytes(result["markdown"].encode("utf-8"), report.MD_TYPE, extra_headers=report.MD_HEADERS)
                else:
                    self._send_json(result)
                return

            payload, err = self._read_json_body()
            if err or payload is None:
                self._send_json({"error": err}, status=400)
                return

            if parsed.path == "/api/frontend":
                raw_path = payload.get("path")
                if not isinstance(raw_path, str):
                    self._send_json({"error": "path는 문자열이어야 합니다."}, status=400)
                    return
                if raw_path == "":
                    self._send_json(frontend_state.clear())
                    return
                try:
                    self._send_json(frontend_state.connect(root, raw_path))
                except frontend_scan.FrontendPathError as exc:
                    self._send_json({"error": str(exc)}, status=400)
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

            if parsed.path == "/api/live_errors/logs":
                entries = payload.get("entries")
                if not isinstance(entries, list):
                    self._send_json({"error": "entries는 배열([...])여야 합니다."}, status=400)
                    return
                if len(entries) > 200:
                    self._send_json({"error": "entries는 한 번에 최대 200건까지 허용됩니다."}, status=400)
                    return
                for item in entries:
                    if not isinstance(item, dict):
                        self._send_json({"error": "각 로그 항목은 JSON 객체여야 합니다."}, status=400)
                        return
                    lvl = item.get("level")
                    msg = item.get("message")
                    if not isinstance(lvl, str) or loglevel_engine.normalize_level(lvl) is None:
                        self._send_json({"error": f"지원하지 않는 로그 수준입니다: {lvl!r}"}, status=400)
                        return
                    if not isinstance(msg, str) or len(msg) > 2000:
                        self._send_json({"error": "message는 2000자 이하 문자열이어야 합니다."}, status=400)
                        return
                    if item.get("logger") is not None and (not isinstance(item["logger"], str) or len(item["logger"]) > 80):
                        self._send_json({"error": "logger는 80자 이하 문자열이어야 합니다."}, status=400)
                        return
                    if item.get("request_id") is not None and (not isinstance(item["request_id"], str) or len(item["request_id"]) > 64):
                        self._send_json({"error": "request_id는 64자 이하 문자열이어야 합니다."}, status=400)
                        return
                    if item.get("extra") is not None and not isinstance(item["extra"], dict):
                        self._send_json({"error": "extra는 JSON 객체여야 합니다."}, status=400)
                        return
                stored = error_store.record_logs(entries)
                self._send_json({"stored": stored, "seq": error_store.log_seq})
                return

            self.send_error(404)

    return ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)


def run_legacy_server(root: Path, port: int, open_browser: bool, frontend: Path | str | None = None):
    root = ensure_import_paths(root)
    server = build_studio_server(root, port, frontend=frontend)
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
