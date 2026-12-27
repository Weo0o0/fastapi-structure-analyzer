"""프론트엔드 폴더 스캔·API 호출 매칭·프론트 위험 점검 테스트."""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))
sys.path.insert(0, str(REPO / "tests"))

import frontend_loader as fl  # noqa: E402
import frontend_scan  # noqa: E402
import run_studio  # noqa: E402
from studio_servers import HAS_FASTAPI, HAS_TESTCLIENT, SKIP_FASTAPI, server_builders  # noqa: E402

SAMPLE = REPO / "samples" / "mini-library"
STUDIO_JS = REPO / "devtools" / "frontend" / "js" / "studio.js"
STUDIO_CSS = REPO / "devtools" / "frontend" / "css" / "studio.css"


def _raw_http(port: int, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    h = {"Host": f"127.0.0.1:{port}"}
    if headers:
        h.update(headers)
    if body is not None:
        h.setdefault("Content-Type", "application/json")
        h["Content-Length"] = str(len(body))
    for key, value in h.items():
        conn.putheader(key, value)
    conn.endheaders(body)
    res = conn.getresponse()
    data = res.read()
    conn.close()
    return res.status, data


def _http_json(port: int, method: str, path: str, payload=None, headers: dict[str, str] | None = None):
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    status, data = _raw_http(port, method, path, body=body, headers=headers)
    try:
        obj = json.loads(data.decode("utf-8"))
    except Exception:
        obj = data
    return status, obj


class _TempFrontendMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self._fe_seq = 0

    def make_fe(self, files: dict[str, str]) -> Path:
        self._fe_seq += 1
        base = self.tmp / f"fe{self._fe_seq}"
        base.mkdir(parents=True, exist_ok=True)
        for rel, text in files.items():
            p = base / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return base


class FrontendScannerTests(_TempFrontendMixin, unittest.TestCase):
    def scan(self, files: dict[str, str], root: Path = SAMPLE) -> dict:
        fe = self.make_fe(files)
        return frontend_scan.analyze_frontend(root, fe)

    def test_f1_react_jsx_tsx_fetch_and_axios_match(self):
        result = self.scan({
            "src/api.jsx": "fetch('/books');\n",
            "src/other.tsx": "axios.post('/books');\n",
        })
        self.assertEqual(result["summary"]["links"], 2)
        self.assertEqual(result["summary"]["unmatched"], 0)
        links = {ln["file"]: ln for ln in result["links"]}
        jsx = links["src/api.jsx"]
        self.assertEqual((jsx["method"], jsx["normalized"], jsx["match"]), ("GET", "/books", "method"))
        self.assertEqual(jsx["backend_file"], "app/routers/books.py")
        self.assertTrue(str(jsx["endpoint_id"]).startswith("GET:"))
        tsx = links["src/other.tsx"]
        self.assertEqual((tsx["method"], tsx["normalized"], tsx["match"]), ("POST", "/books", "method"))
        self.assertEqual(tsx["backend_file"], "app/routers/books.py")
        self.assertTrue(str(tsx["endpoint_id"]).startswith("POST:"))

    def test_f2_html_script_fetch_apifetch_line_numbers(self):
        html = (
            "<!doctype html>\n"
            "<html>\n"
            "<body>\n"
            "<script>\n"
            "  fetch('/books');\n"
            "  apiFetch('/books');\n"
            "</script>\n"
            "<script src=\"https://cdn.example/x.js\"></script>\n"
            "<script>\n"
            "  axios.get('/auth/me');\n"
            "</script>\n"
            "</body>\n"
            "</html>\n"
        )
        result = self.scan({"index.html": html})
        got = [(c["kind"], c["line"], c["normalized"]) for c in result["calls"]]
        self.assertEqual(got, [
            ("fetch", 5, "/books"),
            ("apiFetch", 6, "/books"),
            ("axios.get", 10, "/auth/me"),
        ])

    def test_f3_normalization_variants(self):
        source = (
            "fetch('/books?x=1');\n"
            "fetch(`/books/${id}`);\n"
            "fetch('/books/12');\n"
            "fetch(`${API_BASE}/books`);\n"
            "fetch(API_BASE + '/books');\n"
            "fetch('http://127.0.0.1:8000/books');\n"
        )
        result = self.scan({"src/norm.js": source})
        normalized = [c["normalized"] for c in result["calls"]]
        self.assertEqual(normalized, [
            "/books",
            "/books/{param}",
            "/books/{param}",
            "/books",
            "/books",
            "/books",
        ])

    def test_f4_delete_concat_path_matches_backend_param_route(self):
        result = self.scan({"src/del.js": "fetch('/books/' + id, {method: 'DELETE'});\n"})
        self.assertEqual(result["summary"]["links"], 1)
        link = result["links"][0]
        self.assertEqual(link["method"], "DELETE")
        self.assertEqual(link["normalized"], "/books/{param}")
        self.assertEqual(link["match"], "method")
        self.assertEqual(link["backend_path"], "/books/{book_id}")
        self.assertEqual(link["backend_file"], "app/routers/books.py")

    def test_f5_fallback_match_and_unmatched(self):
        result = self.scan({"src/mix.js": "fetch('/books', {method: 'PATCH'});\nfetch('/missing');\n"})
        self.assertEqual(len(result["links"]), 1)
        link = result["links"][0]
        self.assertEqual(link["normalized"], "/books")
        self.assertEqual(link["match"], "path")
        self.assertTrue(link.get("method_mismatch"))
        self.assertEqual(link["backend_file"], "app/routers/books.py")
        self.assertEqual(len(result["unmatched"]), 1)
        unmatched = result["unmatched"][0]
        self.assertEqual((unmatched["method"], unmatched["normalized"], unmatched["line"]), ("GET", "/missing", 2))

    def test_f6_skips_ignored_dirs_hidden_and_symlinks(self):
        fe = self.make_fe({
            "src/good.js": "fetch('/books');\n",
            "node_modules/pkg/bad.js": "fetch('/nope-node');\n",
            "dist/bad.js": "fetch('/nope-dist');\n",
            ".hidden/bad.js": "fetch('/nope-hidden');\n",
            "src/app.min.js": "fetch('/nope-min');\n",
            "src/app.js.map": "fetch('/nope-map');\n",
        })
        outside = self.tmp / "outside"
        outside.mkdir(parents=True, exist_ok=True)
        (outside / "ext.js").write_text("fetch('/nope-symlink-dir');\n", encoding="utf-8")
        (outside / "file.js").write_text("fetch('/nope-symlink-file');\n", encoding="utf-8")
        try:
            os.symlink(outside / "file.js", fe / "linked.js")
            os.symlink(outside, fe / "linked_dir")
        except OSError as exc:
            self.skipTest(f"심볼릭 링크를 만들 수 없습니다: {exc}")
        result = frontend_scan.analyze_frontend(SAMPLE, fe)
        self.assertEqual([f["path"] for f in result["files"]], ["src/good.js"])
        self.assertEqual([c["normalized"] for c in result["calls"]], ["/books"])
        self.assertNotIn("nope", json.dumps(result))

    def test_f7_fe_sec_001_storage_token(self):
        result = self.scan({
            "src/auth.js": (
                "localStorage.setItem('access_token', token);\n"
                "localStorage.setItem('theme', 'dark');\n"
            ),
        })
        found = [f for f in result["findings"] if f["id"] == "FE-SEC-001"]
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["file"], found[0]["line"]), ("src/auth.js", 1))
        self.assertEqual(result["summary"]["findings"], 1)

    def test_f8_fe_sec_002_inner_html(self):
        result = self.scan({
            "src/dom.jsx": (
                "const x = <div dangerouslySetInnerHTML={{ __html: html }} />;\n"
                "el.innerHTML = html;\n"
                "el.innerHTML = \"\";\n"
            ),
        })
        found = [f for f in result["findings"] if f["id"] == "FE-SEC-002"]
        self.assertEqual([f["line"] for f in found], [1, 2])
        self.assertEqual(len(found), 2)

    def test_f9_fe_sec_003_fake_key_masked_and_env_assignment_ignored(self):
        key_prefix = "s" + "k-"
        fake_key = key_prefix + "FAKE" + "bcdefghijklmnopqrs"
        result = self.scan({
            "src/config.js": (
                f"const client = \"{fake_key}\";\n"
                "const API_KEY = process.env.API_KEY;\n"
            ),
        })
        found = [f for f in result["findings"] if f["id"] == "FE-SEC-003"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "HIGH")
        self.assertIn("[MASKED]", found[0]["snippet"])
        self.assertNotIn(fake_key, found[0]["snippet"])
        self.assertNotIn(fake_key, json.dumps(result, ensure_ascii=False))

    def test_f10_resolve_frontend_dir_rejects_invalid_paths(self):
        valid = self.make_fe({"a.js": "fetch('/books');\n"})
        self.assertEqual(frontend_scan.resolve_frontend_dir(str(valid)), valid.resolve())
        plain_file = self.tmp / "plain.js"
        plain_file.write_text("fetch('/books');\n", encoding="utf-8")
        bad_paths = [
            str(self.tmp / "missing"),
            str(plain_file),
            str(valid) + "\x00x",
            "",
            "   ",
        ]
        for raw in bad_paths:
            with self.subTest(raw=raw):
                with self.assertRaises(frontend_scan.FrontendPathError):
                    frontend_scan.resolve_frontend_dir(raw)
        link = self.tmp / "link"
        try:
            os.symlink(valid, link)
        except OSError as exc:
            self.skipTest(f"심볼릭 링크를 만들 수 없습니다: {exc}")
        with self.assertRaises(frontend_scan.FrontendPathError):
            frontend_scan.resolve_frontend_dir(str(link))


class _FrontendServerMixin(_TempFrontendMixin):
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

    def clear_frontend(self):
        status, body = _http_json(self.port, "POST", "/api/frontend", {"path": ""})
        self.assertEqual(status, 200)
        self.assertEqual(body, {"connected": False})

    def test_f10_server_bad_paths_400_and_previous_state_kept(self):
        fe = self.make_fe({"src/a.js": "fetch('/books');\n"})
        self.clear_frontend()
        status, body = _http_json(self.port, "POST", "/api/frontend", {"path": str(fe)})
        self.assertEqual(status, 200)
        self.assertTrue(body["connected"])
        status, before = _http_json(self.port, "GET", "/api/frontend")
        self.assertEqual(status, 200)
        plain_file = self.tmp / "plain.js"
        plain_file.write_text("x", encoding="utf-8")
        link = self.tmp / "link"
        try:
            os.symlink(fe, link)
        except OSError as exc:
            self.skipTest(f"심볼릭 링크를 만들 수 없습니다: {exc}")
        for bad in (str(self.tmp / "missing"), str(plain_file), str(link), str(fe) + "\x00x"):
            with self.subTest(bad=bad):
                status, err = _http_json(self.port, "POST", "/api/frontend", {"path": bad})
                self.assertEqual(status, 400)
                self.assertIsInstance(err, dict)
                self.assertTrue(err.get("error"))
                status, after = _http_json(self.port, "GET", "/api/frontend")
                self.assertEqual(status, 200)
                self.assertEqual(after, before)

    def test_f11_server_connect_and_clear(self):
        fe = self.make_fe({"src/a.js": "fetch('/books');\n"})
        self.clear_frontend()
        status, body = _http_json(self.port, "GET", "/api/frontend")
        self.assertEqual((status, body), (200, {"connected": False}))
        status, body = _http_json(self.port, "POST", "/api/frontend", {"path": str(fe)})
        self.assertEqual(status, 200)
        self.assertTrue(body["connected"])
        self.assertEqual(body["frontend_path"], str(fe.resolve()))
        self.assertEqual(set(body["summary"]), {"files", "calls", "links", "unmatched", "findings"})
        status, body = _http_json(self.port, "POST", "/api/frontend", {"path": ""})
        self.assertEqual((status, body), (200, {"connected": False}))
        status, body = _http_json(self.port, "GET", "/api/frontend")
        self.assertEqual((status, body), (200, {"connected": False}))

    def test_f13_server_post_guards(self):
        fe = self.make_fe({"src/a.js": "fetch('/books');\n"})
        body = json.dumps({"path": str(fe)}).encode("utf-8")
        status, _ = _raw_http(self.port, "POST", "/api/frontend", body=body, headers={"Host": "evil.example:9999"})
        self.assertEqual(status, 403)
        status, data = _raw_http(self.port, "POST", "/api/frontend", body=body, headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertIn("error", json.loads(data.decode("utf-8")))

    def test_f14_server_map_and_audit_unchanged_after_connect(self):
        fe = self.make_fe({
            "src/a.js": (
                "fetch('/books');\n"
                "localStorage.setItem('access_token', token);\n"
            ),
        })
        self.clear_frontend()
        status, map_before = _http_json(self.port, "GET", "/api/map")
        self.assertEqual(status, 200)
        status, audit_before = _http_json(self.port, "GET", "/api/audit")
        self.assertEqual(status, 200)
        status, body = _http_json(self.port, "POST", "/api/frontend", {"path": str(fe)})
        self.assertEqual(status, 200)
        self.assertTrue(body["connected"])
        status, map_after = _http_json(self.port, "GET", "/api/map")
        self.assertEqual(status, 200)
        status, audit_after = _http_json(self.port, "GET", "/api/audit")
        self.assertEqual(status, 200)
        mb = dict(map_before)
        ma = dict(map_after)
        mb.pop("scanned_at", None)
        ma.pop("scanned_at", None)
        self.assertEqual(mb, ma)
        self.assertEqual(audit_before, audit_after)


for _name, _builder in server_builders():
    _cls = type(f"FrontendServer_{_name}", (_FrontendServerMixin, unittest.TestCase), {"builder": staticmethod(_builder)})
    globals()[_cls.__name__] = _cls
del _name, _builder, _cls


@unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
class FrontendParityTests(_TempFrontendMixin, unittest.TestCase):
    def test_f12_fastapi_and_legacy_same_responses(self):
        builders = dict(server_builders())
        self.assertIn("legacy", builders)
        self.assertIn("fastapi", builders)
        fe = self.make_fe({"src/a.js": "fetch('/books');\n"})
        legacy = builders["legacy"](SAMPLE, 0)
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        fast = builders["fastapi"](SAMPLE, 0)
        lp = legacy.server_address[1]
        fp = fast.server_address[1]
        try:
            def both(method: str, path: str, payload=None):
                left = _http_json(lp, method, path, payload)
                right = _http_json(fp, method, path, payload)
                self.assertEqual(left, right, (method, path))
                return left

            self.assertEqual(both("GET", "/api/frontend"), (200, {"connected": False}))
            status, body = both("POST", "/api/frontend", {"path": str(fe)})
            self.assertEqual(status, 200)
            self.assertTrue(body["connected"])
            self.assertEqual(both("GET", "/api/frontend"), (200, body))
            status, err = both("POST", "/api/frontend", {"path": str(self.tmp / "missing")})
            self.assertEqual(status, 400)
            self.assertIn("error", err)
            self.assertEqual(both("GET", "/api/frontend"), (200, body))
            self.assertEqual(both("POST", "/api/frontend", {"path": ""}), (200, {"connected": False}))
            self.assertEqual(both("GET", "/api/frontend"), (200, {"connected": False}))
        finally:
            legacy.shutdown()
            legacy.server_close()
            fast.shutdown()
            fast.server_close()


@unittest.skipUnless(HAS_TESTCLIENT, SKIP_FASTAPI)
class FrontendOpenApiTests(unittest.TestCase):
    def test_f15_openapi_paths_hide_frontend_endpoint(self):
        from fastapi.testclient import TestClient

        from studio_api import create_app

        client = TestClient(create_app(SAMPLE, 8765), base_url="http://127.0.0.1:8765")
        resp = client.get("/openapi.json")
        self.assertEqual(resp.status_code, 200)
        paths = set(resp.json()["paths"])
        self.assertNotIn("/api/frontend", paths)


class FrontendCliTests(_TempFrontendMixin, unittest.TestCase):
    def test_f16_cli_bad_frontend_exits_before_starting_server(self):
        bad = self.tmp / "missing"
        for extra in ([], ["--legacy"]):
            with self.subTest(extra=extra):
                with mock.patch.object(run_studio.studio_legacy, "run_legacy_server") as legacy_start, \
                        mock.patch.object(run_studio, "run_fastapi_server") as fast_start, \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    code = run_studio.main([str(SAMPLE), "--frontend", str(bad), "--no-browser", "-p", "8899", *extra])
                self.assertEqual(code, 1)
                legacy_start.assert_not_called()
                fast_start.assert_not_called()
                self.assertIn("찾을 수 없습니다", err.getvalue())


class FrontendStaticUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = STUDIO_JS.read_text(encoding="utf-8")
        cls.css = STUDIO_CSS.read_text(encoding="utf-8")
        m_js = re.search(r"/\* frontend-scan:start \*/(.*?)/\* frontend-scan:end \*/", cls.js, re.S)
        cls.js_block = m_js.group(1) if m_js else ""
        m_css = re.search(r"/\* frontend-scan:start \*/(.*?)/\* frontend-scan:end \*/", cls.css, re.S)
        cls.css_block = m_css.group(1) if m_css else ""

    def test_f17_script_order_and_input_only_in_studio(self):
        studio = fl.render_page("studio")
        srcs = re.findall(r'<script src="([^"]+)"', studio)
        self.assertEqual(srcs, ["/static/js/map.js", "/static/js/xray.js", "/static/js/studio.js"])
        for needle in (
            'id="frontendPathInput"',
            'data-frontend-connect="1"',
            'data-frontend-clear="1"',
            "프론트 폴더 경로",
        ):
            self.assertIn(needle, studio)
        for tier in ("map", "xray"):
            html = fl.render_page(tier)
            for absent in ("frontendPathInput", "data-frontend-connect", "data-frontend-clear", "frontend-path-group"):
                self.assertNotIn(absent, html, tier)

    def test_f18_js_block_no_inline_handlers_and_escapes_output(self):
        block = self.js_block
        self.assertTrue(block)
        self.assertIsNone(re.search(
            r"\bon(?:click|change|input|keydown|keyup|keypress|mouseover|mouseout|focus|blur|load|error|submit)\s*=",
            block,
            re.I,
        ))
        self.assertNotIn('setAttribute("on', block)
        self.assertIn("esc(", block)
        self.assertIn("textContent", block)
        self.assertIn("data-frontend-connect", block)
        self.assertIn("addEventListener", block)

    def test_f19_css_block_no_forbidden_props_or_hex(self):
        block = self.css_block
        self.assertTrue(block)
        for name in ("animation", "@keyframes", "transition", "gradient"):
            self.assertNotIn(name, block.lower(), name)
        hexes = re.findall(r"#[0-9a-fA-F]{3,8}\b", block)
        self.assertEqual(hexes, [])

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_f20_node_lane_html_escapes_malicious_text(self):
        self.assertTrue(self.js_block)
        payload = {
            "connected": True,
            "frontend_path": "<img src=x onerror=alert(1)>",
            "files": [{"path": "src/<img src=x onerror=alert(1)>.js", "calls": 2, "findings": 1}],
            "links": [],
            "unmatched": [{"file": "src/x.js", "line": 3, "method": "GET", "url": "/x\" onmouseover=\"alert(1)"}],
            "findings": [{
                "id": "FE-SEC-001",
                "severity": "HIGH",
                "file": "src/a.js",
                "line": 1,
                "snippet": "<img src=x onerror=alert(1)>",
                "title": "<svg onload=alert(1)>",
                "detail": "<b>x</b>",
            }],
            "summary": {"files": 1, "calls": 2, "links": 0, "unmatched": 1, "findings": 1},
        }
        script = (
            "const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/\"/g, '&quot;')"
            ".replace(/'/g, '&#39;').replace(/</g, '&lt;').replace(/>/g, '&gt;');\n"
            + self.js_block
            + "\nconst payload = " + json.dumps(payload, ensure_ascii=False) + ";\n"
            "const html = frontendScanLaneHtml(payload);\n"
            "console.log(JSON.stringify({"
            "html,"
            "rawImg: html.includes('<img src=x'),"
            "rawSvg: html.includes('<svg onload'),"
            "rawB: html.includes('<b>x</b>')"
            "}));\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertFalse(out["rawImg"])
        self.assertFalse(out["rawSvg"])
        self.assertFalse(out["rawB"])
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", out["html"])
        self.assertIn("연결 0", out["html"])
        self.assertIn("미연결 1", out["html"])
        self.assertIn("프론트 위험 1", out["html"])


if __name__ == "__main__":
    unittest.main()
