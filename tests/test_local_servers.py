"""단독 서버(codemap.py, codemap_xray.py)와 스튜디오의 Host 헤더 검사 테스트."""
from __future__ import annotations

import http.client
import sys
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))
SAMPLE = REPO / "samples" / "mini-library"

import codemap  # noqa: E402
import codemap_xray  # noqa: E402
import local_guard  # noqa: E402
import run_studio  # noqa: E402
from studio_servers import HAS_FASTAPI, SKIP_FASTAPI, build_fastapi_server  # noqa: E402


class HostHeaderRuleTests(unittest.TestCase):
    def test_allowed(self):
        for h in ("127.0.0.1:8765", "localhost:8765", "LOCALHOST:8765", "[::1]:8765"):
            self.assertTrue(local_guard.host_header_ok(h, 8765), h)

    def test_rejected(self):
        bad = ["", None, "evil.example:8765", "127.0.0.1:9999", "localhost", "127.0.0.1.evil.example:8765",
               "localhost:8765:1", "[::1]", "[::1:8765", "localhost:abc", "localhost:+8765", "0.0.0.0:8765",
               "127.0.0.1:0008765"]
        for h in bad:
            self.assertFalse(local_guard.host_header_ok(h, 8765), h)

    def test_default_port_80(self):
        self.assertTrue(local_guard.host_header_ok("localhost", 80))


def raw_get(port: int, path: str, host: str | None):
    """Host 헤더를 마음대로 넣기 위해 http.client를 직접 씁니다."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("GET", path, skip_host=True)
    if host is not None:
        conn.putheader("Host", host)
    conn.endheaders()
    res = conn.getresponse()
    body = res.read()
    conn.close()
    return res.status, body


class _ServerMixin:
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

    def test_binds_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_good_host(self):
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            self.assertEqual(raw_get(self.port, "/api/status", host)[0], 200, host)

    def test_rebinding_host_rejected(self):
        for host in (f"evil.example:{self.port}", "127.0.0.1:1"):
            status, body = raw_get(self.port, "/api/map", host)
            self.assertEqual(status, 403, host)
            self.assertIn("Host".encode(), body)
        # Host 헤더가 아예 없으면: http.server는 403, uvicorn은 HTTP/1.1 규칙 위반으로 400 — 둘 다 거절
        self.assertIn(raw_get(self.port, "/api/map", None)[0], (400, 403))

    def test_home_also_protected(self):
        self.assertEqual(raw_get(self.port, "/", f"evil.example:{self.port}")[0], 403)

    def test_path_traversal_still_blocked(self):
        self.assertEqual(raw_get(self.port, "/api/file?path=../../etc/passwd", f"127.0.0.1:{self.port}")[0], 403)


class CodemapServerTests(_ServerMixin, unittest.TestCase):
    builder = staticmethod(codemap.build_server)


class XrayServerTests(_ServerMixin, unittest.TestCase):
    builder = staticmethod(codemap_xray.build_enhanced_server)


class StudioServerHostPortTests(_ServerMixin, unittest.TestCase):
    builder = staticmethod(run_studio.build_legacy_server)


@unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
class StudioFastAPIHostPortTests(_ServerMixin, unittest.TestCase):
    builder = staticmethod(build_fastapi_server if HAS_FASTAPI else None)


if __name__ == "__main__":
    unittest.main()
