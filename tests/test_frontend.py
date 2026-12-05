"""화면 파일 분리(index.html + css/ + js/)와 /static/ 라우트 테스트."""
from __future__ import annotations

import http.client
import re
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))
SAMPLE = REPO / "samples" / "mini-library"

import codemap  # noqa: E402
import codemap_xray  # noqa: E402
import frontend_loader as fl  # noqa: E402
import run_studio  # noqa: E402
from studio_servers import HAS_FASTAPI, build_fastapi_server  # noqa: E402


class RenderPageTests(unittest.TestCase):
    def test_tiers_include_only_their_features(self):
        m, x, s = fl.render_page("map"), fl.render_page("xray"), fl.render_page("studio")
        self.assertNotIn("openXrayPicker()", m)
        self.assertNotIn("/static/js/xray.js", m)
        self.assertIn("openXrayPicker()", x)
        self.assertIn("/static/js/xray.js", x)
        self.assertNotIn("openAudit()", x)
        self.assertNotIn("/static/js/studio.js", x)
        for must in ("openAudit()", "openXrayPicker()", "toggleTreeSidebar()", "/static/js/studio.js", 'id="liveErrBg"'):
            self.assertIn(must, s)

    def test_no_inline_script_or_markers_left(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            self.assertEqual(re.findall(r"<script>", html), [], tier)
            self.assertNotIn("<style>", html)
            self.assertNotIn("@tier", html)

    def test_script_order_is_map_xray_studio(self):
        srcs = re.findall(r'<script src="([^"]+)"', fl.render_page("studio"))
        self.assertEqual(srcs, ["/static/js/map.js", "/static/js/xray.js", "/static/js/studio.js"])

    def test_every_asset_resolves(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            for ref in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
                self.assertIsNotNone(fl.read_static(ref), ref)

    def test_public_builders_use_tiers(self):
        self.assertEqual(codemap.HTML_PAGE, fl.render_page("map"))
        self.assertEqual(codemap_xray.build_enhanced_html(), fl.render_page("xray"))

    def test_broken_markers_fail_loudly(self):
        for bad in ("<!-- @tier xray -->no end", "<!-- @tier nope -->x<!-- @end -->"):
            with mock.patch.object(fl, "load_frontend", return_value=bad):
                with self.assertRaises(ValueError):
                    fl.render_page("studio")
        with self.assertRaises(ValueError):
            fl.render_page("admin")


class ReadStaticTests(unittest.TestCase):
    def test_content_types(self):
        self.assertEqual(fl.read_static("/static/js/map.js")[1], "text/javascript; charset=utf-8")
        self.assertEqual(fl.read_static("/static/css/map.css")[1], "text/css; charset=utf-8")

    def test_traversal_and_disallowed(self):
        for bad in ("/static/../codemap.py", "/static/js/../../codemap.py", "/static/js/%2e%2e/%2e%2e/codemap.py",
                    "/static/js/..%2f..%2fcodemap.py", "/static/js/..\\..\\codemap.py", "/static/js/%5c..%5ccodemap.py",
                    "/static/index.html", "/static/js/.hidden.js", "/static//etc/passwd", "/static/js/", "/static/",
                    "/static/js/map.js%00.css", "/static/css/../../frontend_loader.py", "/static/js/nope.js",
                    "/static/js/map.py"):
            self.assertIsNone(fl.read_static(bad), bad)


def raw_get(port, path, host):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", host)
    conn.endheaders()
    res = conn.getresponse()
    body = res.read()
    headers = {k.lower(): v for k, v in res.getheaders()}  # uvicorn은 소문자 헤더
    conn.close()
    return res.status, headers, body


class StaticRouteOnServersTests(unittest.TestCase):
    def test_all_servers_serve_static_safely(self):
        builders = [codemap.build_server, codemap_xray.build_enhanced_server, run_studio.build_legacy_server]
        if HAS_FASTAPI:
            builders.append(build_fastapi_server)
        for builder in builders:
            srv = builder(SAMPLE, 0)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                host = f"127.0.0.1:{port}"
                st, h, body = raw_get(port, "/static/js/map.js", host)
                self.assertEqual(st, 200)
                self.assertTrue(h["content-type"].startswith("text/javascript"))
                self.assertEqual(h["x-content-type-options"], "nosniff")
                self.assertIn(b"loadMap", body)
                st, h, _ = raw_get(port, "/static/css/map.css", host)
                self.assertTrue(h["content-type"].startswith("text/css"))
                self.assertEqual(raw_get(port, "/static/js/%2e%2e/%2e%2e/codemap.py", host)[0], 404)
                self.assertEqual(raw_get(port, "/static/js/map.js", f"evil.example:{port}")[0], 403)
            finally:
                srv.shutdown()
                srv.server_close()



class UiFixStringTests(unittest.TestCase):
    def test_drawer_resizer_present(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            self.assertIn('id="drawerResizer"', html, tier)

    def test_beginner_hints_default_off(self):
        js, _ = fl.read_static("/static/js/map.js")
        text = js.decode("utf-8")
        self.assertIn("let SHOW_HINTS = false;", text)
        self.assertNotIn("let SHOW_HINTS = true;", text)
        self.assertIn("codemap_show_hints", text)
        self.assertIn("function initDrawerResize()", text)
        self.assertIn("codemap_drawer_width", text)

    def test_drawer_and_code_css(self):
        css, _ = fl.read_static("/static/css/map.css")
        text = css.decode("utf-8")
        self.assertIn("--drawer-width:", text)
        self.assertIn(".drawer-resizer", text)
        self.assertIn("white-space: pre", text)
        self.assertIn("overflow-wrap: break-word", text)

    def test_xray_modal_sizes_to_content(self):
        css, _ = fl.read_static("/static/css/xray.css")
        text = css.decode("utf-8")
        self.assertIn("height: auto; max-height: min(88vh, 860px)", text)
        self.assertIn(".flow-code", text)
        self.assertNotIn("max-width: 720px", text)


class XraySnippetTests(unittest.TestCase):
    def test_upgrade_flowchart_keeps_full_tokens(self):
        data = codemap_xray.dissect_function(
            SAMPLE, "alembic/versions/0001_create_books.py", "upgrade", 14
        )
        codes = [n["code"] for n in data["flowchart"]]
        joined = "\n".join(codes)
        self.assertIn("nullable=False", joined)
        self.assertFalse(any(("nullable=Fals" in c) and ("nullable=False" not in c) for c in codes))

    def test_clip_does_not_split_identifier(self):
        out = codemap_xray._clip_snippet("id=nullable=False", 15)
        self.assertTrue(out.endswith("…"))
        self.assertNotIn("nullable=Fals…", out)
        self.assertNotIn("nullable=Fal…", out)


if __name__ == "__main__":
    unittest.main()
