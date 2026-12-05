"""FastAPI 구조 분석기 수정 사항 회귀 테스트 (표준 라이브러리 unittest만 사용).

실행: 저장소 최상위 폴더에서
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import http.server
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
SAMPLE = REPO / "samples" / "mini-library"
sys.path.insert(0, str(DEVTOOLS))

from project_root import ensure_import_paths  # noqa: E402

ROOT = ensure_import_paths(SAMPLE)

import alembic_tracker  # noqa: E402
import audit_engine  # noqa: E402
import codemap  # noqa: E402
import contract_engine  # noqa: E402
import live_errors  # noqa: E402
import run_studio  # noqa: E402
import sandbox_proxy  # noqa: E402
from studio_servers import HAS_FASTAPI, SKIP_FASTAPI, build_fastapi_server  # noqa: E402


def _serve(handler_cls) -> http.server.HTTPServer:
    """테스트용 임시 HTTP 서버를 127.0.0.1의 빈 포트에 띄웁니다."""
    srv = http.server.HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class DeclarativeBaseTests(unittest.TestCase):
    """① class Base(DeclarativeBase)를 테이블로 오인하던 문제"""

    @classmethod
    def setUpClass(cls):
        cls.proj = codemap.scan_project(ROOT)

    def test_base_is_not_a_table(self):
        tables = [m["tablename"] for m in self.proj["models"]]
        self.assertNotIn("base", tables)
        self.assertEqual(sorted(tables), ["authors", "books"])

    def test_database_py_is_db_config(self):
        role = next(f["role"] for f in self.proj["files"] if f["path"] == "app/database.py")
        self.assertEqual(role, "DB_CONFIG")

    def test_no_phantom_drift(self):
        drift = alembic_tracker.track_alembic(ROOT)["drift"]
        self.assertEqual(drift["unmigrated_tables"], [])

    def test_hint_for_declarative_base(self):
        hints = codemap.explain_python_lines("class Base(DeclarativeBase):\n    pass\n")
        self.assertIn("공통 부모", hints["1"])

    def test_real_subclass_still_model(self):
        src = SAMPLE / "app" / "models" / "book.py"
        self.assertTrue(src.is_file())
        names = [m["name"] for m in self.proj["models"]]
        self.assertIn("Book", names)
        self.assertIn("Author", names)


class PaginationTests(unittest.TestCase):
    """② /debug 같은 단건 GET에도 페이지네이션 경고가 뜨던 문제"""

    def test_only_collection_gets_flagged(self):
        titles = [f["title"] for f in audit_engine.run_audit(ROOT)["findings"] if f["id"] == "DES-003"]
        self.assertTrue(any("GET /books)" in t for t in titles), titles)
        self.assertFalse(any("/books/debug" in t for t in titles), titles)

    def test_collection_detection_by_body(self):
        lines = ["def items(db):", "    return db.query(X).all()"]
        ep = {"response": "JSON 응답", "func_name": "items", "line": 1}
        self.assertTrue(audit_engine._looks_like_collection(ep, lines))
        ep2 = {"response": "BookOut", "func_name": "items", "line": 1}
        self.assertFalse(audit_engine._looks_like_collection(ep2, lines))


class YieldHintTests(unittest.TestCase):
    """③ 모든 yield를 'DB 세션 대여'로 설명하던 문제"""

    def test_plain_generator_is_generic(self):
        hints = codemap.explain_python_lines("def numbers():\n    for i in range(3):\n        yield i\n")
        self.assertNotIn("세션", hints["3"])
        self.assertIn("제너레이터", hints["3"])

    def test_get_db_is_session(self):
        src = (SAMPLE / "app" / "database.py").read_text(encoding="utf-8")
        hints = codemap.explain_python_lines(src)
        yield_line = next(str(i) for i, l in enumerate(src.splitlines(), 1) if "yield" in l)
        self.assertIn("세션 대여", hints[yield_line])


class EndpointDescriptionTests(unittest.TestCase):
    """④ 로그인/토큰 POST를 '새 데이터 등록'으로 설명하던 문제"""

    def test_login_description(self):
        text = codemap.describe_endpoint_ko("POST", "/auth/token", "login", "")
        self.assertIn("토큰", text)
        self.assertNotIn("등록(생성)", text)

    def test_other_cases(self):
        self.assertIn("재발급", codemap.describe_endpoint_ko("POST", "/auth/refresh", "refresh", ""))
        self.assertIn("회원가입", codemap.describe_endpoint_ko("POST", "/users/register", "register", ""))
        self.assertIn("등록(생성)", codemap.describe_endpoint_ko("POST", "/books", "create_book", ""))
        self.assertIn("조회", codemap.describe_endpoint_ko("GET", "/auth/token/info", "token_info", ""))

    def test_contract_default_status_is_200(self):
        res = contract_engine.analyze_contracts_and_pipeline(ROOT)
        codes = {(c["method"], c["full_path"]): [s["code"] for s in c["status_codes"]] for c in res["contracts"]}
        self.assertEqual(codes[("POST", "/auth/token")][0], 200)
        self.assertEqual(codes[("DELETE", "/books/{book_id}")][0], 200)
        self.assertEqual(codes[("POST", "/books")][0], 201)  # status_code=201을 직접 적은 경우


class SandboxTests(unittest.TestCase):
    """⑤ 샌드박스 리다이렉트 추적 / 스튜디오 포트 호출"""

    def test_redirect_not_followed(self):
        class Redirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://example.com/")
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = _serve(Redirect)
        try:
            port = srv.server_address[1]
            r = sandbox_proxy.execute_sandbox_request({"method": "GET", "base_url": f"http://127.0.0.1:{port}", "path": "/"})
            self.assertEqual(r["status_code"], 302)
            self.assertEqual(r["response_headers"].get("Location"), "http://example.com/")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_studio_port_blocked(self):
        r = sandbox_proxy.execute_sandbox_request(
            {"method": "GET", "base_url": "http://127.0.0.1:8765", "path": "/api/status"}, studio_port=8765)
        self.assertFalse(r["ok"])
        self.assertIn("스튜디오 자체 포트", r["error"])

    def test_isbn_sample_does_not_collide_with_seed_book(self):
        """샘플 POST /books 본문의 isbn이 시드 책(978-89-12345-67-8)과 겹치면 500이 난다."""
        sample = sandbox_proxy._sample_primitive("isbn", "str")
        self.assertEqual(sample, "978-89-76543-21-0")
        self.assertNotEqual(sample, "978-89-12345-67-8")

    def test_external_host_still_blocked(self):

        for base in ("http://example.com", "http://169.254.169.254"):
            r = sandbox_proxy.execute_sandbox_request({"method": "GET", "base_url": base, "path": "/"})
            self.assertIn("SSRF", r["error"])


class LiveErrorTests(unittest.TestCase):
    """⑥ live_errors 입력 검증 / logclean 없음 안내"""

    def setUp(self):
        self.store = live_errors.LiveErrorStore(ROOT)

    def test_bad_line_does_not_crash(self):
        ev = self.store.record({"title": "x", "file": "app/routers/books.py", "line": "abc"})
        self.assertEqual(ev["line"], 0)
        self.assertEqual(ev["file"], "app/routers/books.py")

    def test_unsafe_or_missing_file_dropped(self):
        for bad in ("a');alert(1);//", "../../etc/passwd", "no/such/file.py"):
            self.assertEqual(self.store.record({"title": "x", "file": bad, "line": 1})["file"], "", bad)

    def test_dot_file_name_kept(self):
        rel, _, _ = live_errors.normalize_error_location("./.env:3", Path("/nowhere/else"))
        self.assertEqual(rel, ".env")

    def test_missing_logclean_returns_2(self):
        import contextlib
        import io
        buf = io.StringIO()
        saved = sys.modules.get("logclean")
        sys.modules["logclean"] = None  # None을 넣으면 import가 ImportError → "파일 없음" 상황 재현
        try:
            with contextlib.redirect_stderr(buf):
                code = live_errors.run_pipe_bridge(ROOT, "http://127.0.0.1:8765")
        finally:
            if saved is None:
                sys.modules.pop("logclean", None)
            else:
                sys.modules["logclean"] = saved
        self.assertEqual(code, 2)
        self.assertIn("logclean.py", buf.getvalue())
        self.assertIn("다른 기능", buf.getvalue())


class _StudioServerChecks:
    """⑦ 스튜디오 서버: 127.0.0.1 바인딩, Host 확인, JSON 전용 POST, 경로 탈출 차단 (레거시·FastAPI 공통)"""
    builder = None

    @classmethod
    def setUpClass(cls):
        cls.srv = cls.builder(ROOT, 0)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def _req(self, path, data=None, headers=None, method=None):
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def test_binds_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_home_and_map(self):
        self.assertEqual(self._req("/")[0], 200)
        status, body = self._req("/api/map")
        self.assertEqual(status, 200)
        self.assertNotIn("base", [m["tablename"] for m in json.loads(body)["models"]])

    def test_bad_host_rejected(self):
        self.assertEqual(self._req("/api/map", headers={"Host": "evil.example"})[0], 403)

    def test_post_requires_json(self):
        status, _ = self._req("/api/live_errors", data=b'{"title":"x"}', headers={"Content-Type": "text/plain"}, method="POST")
        self.assertEqual(status, 415)
        status, _ = self._req("/api/live_errors", data=b'{"title":"x"}', headers={"Content-Type": "application/json"}, method="POST")
        self.assertEqual(status, 200)

    def test_sandbox_cannot_call_studio(self):
        port = self.srv.server_address[1]
        payload = json.dumps({"method": "GET", "base_url": f"http://127.0.0.1:{port}", "path": "/api/status"}).encode()
        status, body = self._req("/api/sandbox/run", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        self.assertEqual(status, 200)
        self.assertIn("스튜디오 자체 포트", json.loads(body)["error"])

    def test_path_traversal_blocked(self):
        self.assertEqual(self._req("/api/textfile?path=../../../../etc/passwd")[0], 403)
        self.assertEqual(self._req("/api/file?path=../devtools/run_studio.py")[0], 403)

    def test_env_masked(self):
        status, body = self._req("/api/textfile?path=.env")
        self.assertEqual(status, 200)
        self.assertNotIn("FAKE-demo-jwt-secret", body)
        self.assertIn("[MASKED]", body)


class StudioServerTests(_StudioServerChecks, unittest.TestCase):
    """레거시(http.server) 모드"""
    builder = staticmethod(run_studio.build_legacy_server)


@unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
class StudioServerFastAPITests(_StudioServerChecks, unittest.TestCase):
    """FastAPI(uvicorn) 모드 — 같은 검사를 실제 uvicorn 서버에"""
    builder = staticmethod(build_fastapi_server if HAS_FASTAPI else None)


class FrontendFilesTests(unittest.TestCase):
    """⑧ 화면 파일을 devtools/frontend/로 분리한 뒤에도 전체 HTML이 정상 조립되는지"""

    def test_studio_html_builds(self):
        import studio_ui
        html = studio_ui.build_studio_html()
        for must in ("<html", "</html>", "openAudit()", "openXrayPicker()", "toggleTreeSidebar()", "/static/js/studio.js"):
            self.assertIn(must, html)
        self.assertIn("FastAPI 구조 분석기", html)
        self.assertNotIn("CodeMap", html)
        self.assertIn('id="btnMore"', html)


if __name__ == "__main__":
    unittest.main()
