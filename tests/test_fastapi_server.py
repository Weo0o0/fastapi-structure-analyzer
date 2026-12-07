"""FastAPI 서버 층 테스트: 422 · 415 · Host 403 · /static 경로 탈출 · 샌드박스 보호 · 레거시와 응답 동일성."""
from __future__ import annotations

import contextlib
import http.client
import http.server
import io
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from studio_servers import HAS_FASTAPI, HAS_TESTCLIENT, SKIP_FASTAPI, server_builders

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "samples" / "mini-library"
sys.path.insert(0, str(REPO / "devtools"))

import run_studio  # noqa: E402

FAKE_TOKEN = "FAKE-sandbox-secret-token-123"


def make_client(port: int = 8765, host: str = "127.0.0.1"):
    import warnings
    warnings.simplefilter("ignore")  # starlette의 httpx 관련 안내 경고 숨김
    from fastapi.testclient import TestClient

    from studio_api import create_app
    return TestClient(create_app(SAMPLE, port), base_url=f"http://{host}:{port}", follow_redirects=False)


@unittest.skipUnless(HAS_TESTCLIENT, SKIP_FASTAPI)
class ValidationTests(unittest.TestCase):
    """2단계: Pydantic/쿼리 타입 검사 → 422 (화면이 보여 줄 수 있게 한국어 error 키 포함)"""

    @classmethod
    def setUpClass(cls):
        cls.c = make_client()

    def test_xray_bad_line_is_422_with_error(self):
        r = self.c.get("/api/xray?path=app/services/book_service.py&func=create_book&line=abc")
        self.assertEqual(r.status_code, 422)
        self.assertIn("line", r.json()["error"])
        self.assertIn("정수", r.json()["error"])
        self.assertEqual(self.c.get("/api/xray?path=app/services/book_service.py&func=create_book&line=-1").status_code, 422)
        ok = self.c.get("/api/xray?path=app/services/book_service.py&func=create_book&line=16")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["meta"]["name"], "create_book")

    def test_live_error_line_types(self):
        self.assertEqual(self.c.post("/api/live_errors", json={"title": "x", "line": "abc"}).status_code, 422)
        r = self.c.post("/api/live_errors", json={"title": "x", "file": "main.py", "line": "3"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["event"]["line"], 3)

    def test_bad_json_and_wrong_shape(self):
        r = self.c.post("/api/live_errors", content=b"{bad", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("JSON", r.json()["error"])
        self.assertEqual(self.c.post("/api/sandbox/run", json=[1, 2]).status_code, 422)

    def test_clear_with_or_without_body(self):
        self.assertEqual(self.c.post("/api/live_errors/clear", json={"file": None}).status_code, 200)
        self.assertEqual(self.c.post("/api/live_errors/clear", content=b"", headers={"Content-Type": "application/json"}).status_code, 200)


@unittest.skipUnless(HAS_TESTCLIENT, SKIP_FASTAPI)
class GuardMiddlewareTests(unittest.TestCase):
    """3단계: Host 403 / JSON 전용 415 / 본문 크기 / no-store"""

    @classmethod
    def setUpClass(cls):
        cls.c = make_client()

    def test_415(self):
        for headers, body in (({"Content-Type": "text/plain"}, b'{"title":"x"}'),
                              ({"Content-Type": "application/x-www-form-urlencoded"}, b"title=x"),
                              ({"Content-Type": "multipart/form-data; boundary=x"}, b"--x--")):
            for path in ("/api/live_errors", "/api/live_errors/clear", "/api/sandbox/run"):
                self.assertEqual(self.c.post(path, content=body, headers=headers).status_code, 415, (path, headers))

    def test_body_too_big(self):
        r = self.c.post("/api/live_errors", content=b"x" * (2 * 1024 * 1024 + 1), headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 400)

    def test_host_403_everywhere(self):
        for path in ("/", "/api/map", "/docs", "/openapi.json", "/static/js/map.js", "/api/detect_coverage"):
            self.assertEqual(self.c.get(path, headers={"Host": "evil.example:8765"}).status_code, 403, path)
            self.assertEqual(self.c.get(path, headers={"Host": "127.0.0.1:9999"}).status_code, 403, path)
        for host in ("localhost:8765", "[::1]:8765", "127.0.0.1:8765"):
            self.assertEqual(self.c.get("/api/status", headers={"Host": host}).status_code, 200, host)

    def test_api_no_store(self):
        self.assertEqual(self.c.get("/api/status").headers["cache-control"], "no-store")

    def test_no_slash_redirect(self):
        self.assertEqual(self.c.get("/static").status_code, 404)
        self.assertEqual(self.c.get("/api/map/").status_code, 404)


@unittest.skipUnless(HAS_TESTCLIENT, SKIP_FASTAPI)
class DocsTests(unittest.TestCase):
    def test_openapi_lists_every_endpoint_with_korean_docs(self):
        spec = make_client().get("/openapi.json").json()
        self.assertEqual(spec["info"]["title"], "FastAPI 구조 분석기 API")
        self.assertIn("127.0.0.1", spec["info"]["description"])
        expected = {
            ("get", "/api/status"), ("get", "/api/map"), ("get", "/api/tree"), ("get", "/api/textfile"), ("get", "/api/file"),
            ("get", "/api/glossary"), ("get", "/api/xray_list"), ("get", "/api/xray"), ("get", "/api/trace_detail"),
            ("get", "/api/audit"), ("get", "/api/alembic"), ("get", "/api/auth_matrix"), ("get", "/api/contracts"),
            ("get", "/api/detect_coverage"),
            ("get", "/api/db_overview"), ("get", "/api/outbound"), ("get", "/api/sandbox/spec"), ("post", "/api/sandbox/run"),
            ("get", "/api/live_errors"), ("post", "/api/live_errors"), ("post", "/api/live_errors/clear"),
            ("get", "/api/test_map"), ("get", "/api/env_flow"), ("get", "/api/log_config"),
            ("get", "/api/live_errors/logs"), ("post", "/api/live_errors/logs"),
            ("get", "/api/diagnosis_report"), ("get", "/api/rules"),
        }
        got = {(m, p) for p, ops in spec["paths"].items() for m in ops}
        self.assertEqual(got, expected)  # 화면 경로(/, /static, /favicon)는 문서에서 숨김
        self.assertTrue(all(any("가" <= ch <= "힣" for ch in op["summary"]) for ops in spec["paths"].values() for op in ops.values()))


class _RealServerMixin:
    """실제 서버(레거시·FastAPI)에 HTTP로 붙는 검사"""
    builder = None

    @classmethod
    def setUpClass(cls):
        cls.srv = cls.builder(SAMPLE, 0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def raw(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if body is not None:
            h.setdefault("Content-Type", "application/json")
            h["Content-Length"] = str(len(body))
        for k, v in h.items():
            conn.putheader(k, v)
        conn.endheaders(body)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, data

    def sandbox(self, payload):
        st, data = self.raw("POST", "/api/sandbox/run", json.dumps(payload).encode())
        self.assertEqual(st, 200)
        return json.loads(data)

    def test_static_traversal_raw(self):
        self.assertEqual(self.raw("GET", "/static/js/map.js")[0], 200)
        for bad in ("/static/../devtools/codemap.py", "/static/js/../../codemap.py", "/static/js/%2e%2e/%2e%2e/codemap.py",
                    "/static/js/..%2f..%2fcodemap.py", "/static/js/%252e%252e/codemap.py", "/static/js/%5c..%5ccodemap.py",
                    "/static/index.html", "/static/js/.hidden.js", "/static//etc/passwd", "/static/js/map.py"):
            self.assertEqual(self.raw("GET", bad)[0], 404, bad)

    def test_sandbox_redirect_not_followed_and_secret_masked(self):
        class Redirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://example.com/")
                self.end_headers()

            def log_message(self, *a):
                pass

        target = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
        threading.Thread(target=target.serve_forever, daemon=True).start()
        try:
            r = self.sandbox({"method": "GET", "base_url": f"http://127.0.0.1:{target.server_address[1]}", "path": "/",
                              "headers": {"Authorization": f"Bearer {FAKE_TOKEN}"}})
            self.assertEqual(r["status_code"], 302)
            self.assertEqual(r["response_headers"].get("Location"), "http://example.com/")
            self.assertNotIn(FAKE_TOKEN, json.dumps(r))  # curl 미리보기 등에서 토큰 마스킹
        finally:
            target.shutdown()
            target.server_close()

    def test_sandbox_blocks_own_port_and_external(self):
        r = self.sandbox({"method": "GET", "base_url": f"http://127.0.0.1:{self.port}", "path": "/api/status"})
        self.assertIn("스튜디오 자체 포트", r["error"])
        r = self.sandbox({"method": "GET", "base_url": "http://169.254.169.254", "path": "/"})
        self.assertIn("SSRF", r["error"])


for _name, _builder in server_builders():
    _cls = type(f"RealServer_{_name}", (_RealServerMixin, unittest.TestCase), {"builder": staticmethod(_builder)})
    globals()[_cls.__name__] = _cls
del _cls  # 마지막 클래스가 _cls 이름으로 한 번 더 수집되지 않게


@unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
class SameResponsesAsLegacyTests(unittest.TestCase):
    """1단계: 모든 GET 엔드포인트가 레거시와 같은 상태코드·같은 JSON"""

    def test_parity(self):
        from studio_servers import build_fastapi_server
        legacy = run_studio.build_legacy_server(SAMPLE, 0)
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        fast = build_fastapi_server(SAMPLE, 0)
        try:
            def get(port, p):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=15) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
            ep = get(legacy.server_address[1], "/api/map")[1]["endpoints"][0]["id"]
            paths = ["/api/map", "/api/tree", "/api/textfile?path=.env", "/api/textfile?path=../../etc/passwd",
                     "/api/file?path=main.py", "/api/file?path=nope.py", "/api/file?path=../x.py", "/api/glossary",
                     "/api/xray_list", "/api/xray?path=app/services/book_service.py&func=create_book&line=16",
                     f"/api/trace_detail?id={ep}", f"/api/sandbox/spec?id={ep}", "/api/audit", "/api/alembic",
                     "/api/auth_matrix", "/api/contracts", "/api/detect_coverage", "/api/db_overview", "/api/outbound", "/api/live_errors",
                     "/api/test_map", "/api/env_flow", "/api/log_config", "/api/live_errors/logs?levels=ERROR&after=0",
                     "/api/textfile?path=docker-compose.yml", "/api/diagnosis_report",
                     "/api/diagnosis_report?scope=all", "/api/rules", "/api/rules?category=SEC"]
            for p in paths:
                self.assertEqual(get(legacy.server_address[1], p), get(fast.server_address[1], p), p)
        finally:
            legacy.shutdown()
            legacy.server_close()
            fast.shutdown()

    def test_text_parity(self):
        from studio_servers import build_fastapi_server
        legacy = run_studio.build_legacy_server(SAMPLE, 0)
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        fast = build_fastapi_server(SAMPLE, 0)
        try:
            def get_raw(port, p):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=15) as r:
                        return r.status, r.headers.get("Content-Type"), r.read()
                except urllib.error.HTTPError as e:
                    return e.code, e.headers.get("Content-Type"), e.read()
            for p, ct in (("/api/diagnosis_report?format=csv", "text/csv; charset=utf-8"),
                          ("/api/diagnosis_report?format=md", "text/markdown; charset=utf-8")):
                res_l = get_raw(legacy.server_address[1], p)
                res_f = get_raw(fast.server_address[1], p)
                self.assertEqual((res_l[0], res_f[0]), (200, 200), p)
                self.assertEqual((res_l[1], res_f[1]), (ct, ct), p)
                self.assertEqual(res_l[2], res_f[2], p)
        finally:
            legacy.shutdown()
            legacy.server_close()
            fast.shutdown()


class _Day4LogApiMixin:
    def test_day4_11_live_error_logs_post_validation(self):
        payload = {"entries": [{"level": "INFO", "logger": "app.test", "message": "hello", "request_id": "abc123"}]}
        st, data = self.raw("POST", "/api/live_errors/logs", json.dumps(payload).encode(), {"Content-Type": "application/json"})
        self.assertEqual(st, 200)
        body = json.loads(data)
        self.assertEqual(body.get("stored"), 1)

        bad = {"entries": [{"level": "foo", "message": "x"}]}
        st2, _ = self.raw("POST", "/api/live_errors/logs", json.dumps(bad).encode(), {"Content-Type": "application/json"})
        self.assertIn(st2, (400, 422))

        st3, _ = self.raw("POST", "/api/live_errors/logs", json.dumps(payload).encode(), {"Content-Type": "text/plain"})
        self.assertEqual(st3, 415)

        st4, _ = self.raw("POST", "/api/live_errors/logs", json.dumps(payload).encode(), {"Content-Type": "application/json", "Host": "evil.example:9999"})
        self.assertEqual(st4, 403)

    def test_day4_12_live_error_logs_get_shape(self):
        payload = {"entries": [{"level": "ERROR", "logger": "app.test", "message": "boom", "request_id": "abc123"}]}
        st_post, _ = self.raw("POST", "/api/live_errors/logs", json.dumps(payload).encode(), {"Content-Type": "application/json"})
        self.assertEqual(st_post, 200)
        st, data = self.raw("GET", "/api/live_errors/logs?levels=ERROR&after=0&limit=10&q=boom")
        self.assertEqual(st, 200)
        got = json.loads(data)
        for key in ["seq", "total", "counts", "dropped", "logs"]:
            self.assertIn(key, got)
        self.assertIn("ERROR", got["counts"])


for _name, _builder in server_builders():
    _cls = type(f"Day4LogApi_{_name}", (_Day4LogApiMixin, _RealServerMixin, unittest.TestCase), {"builder": staticmethod(_builder)})
    globals()[_cls.__name__] = _cls
del _name, _builder, _cls


class EntryPointTests(unittest.TestCase):
    """5단계: FastAPI가 없으면 한국어 안내 + 종료코드 2 (표준 라이브러리만으로도 실행되는 테스트)"""

    def test_missing_fastapi_message(self):
        err = io.StringIO()
        with mock.patch.object(run_studio, "_missing_fastapi_packages", return_value=["fastapi", "uvicorn"]), \
                contextlib.redirect_stderr(err):
            code = run_studio.main([str(SAMPLE), "--no-browser"])
        self.assertEqual(code, 2)
        self.assertIn("pip install -r requirements.txt", err.getvalue())
        self.assertIn("--legacy", err.getvalue())

    def test_legacy_flag_uses_stdlib_server(self):
        with mock.patch.object(run_studio.studio_legacy, "run_legacy_server") as fake:
            self.assertEqual(run_studio.main([str(SAMPLE), "--legacy", "--no-browser", "-p", "8899"]), 0)
        args = fake.call_args
        self.assertEqual(args.args[1], 8899)

    def test_fastapi_bind_is_loopback(self):
        if not HAS_FASTAPI:
            self.skipTest(SKIP_FASTAPI)
        import uvicorn
        seen = {}
        real_config = uvicorn.Config

        def spy_config(*a, **kw):
            seen.update(kw)
            return real_config(*a, **kw)
        with mock.patch.object(uvicorn, "Config", side_effect=spy_config), mock.patch.object(uvicorn.Server, "run"), \
                mock.patch.object(run_studio, "_port_free", return_value=True), contextlib.redirect_stdout(io.StringIO()):
            run_studio.main([str(SAMPLE), "--no-browser", "-p", "8899"])
        self.assertEqual(seen["host"], "127.0.0.1")
        self.assertEqual(seen["port"], 8899)
        self.assertFalse(seen.get("reload", False))

if __name__ == "__main__":
    unittest.main()
