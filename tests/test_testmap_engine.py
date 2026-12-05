"""test_testmap_engine.py — 4일차 테스트 지도 엔진 (§A.8)."""
from __future__ import annotations

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import testmap_engine
import outbound_coverage


def _write(root: Path, rel: str, content: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(content), encoding="utf-8")
    return p


def _project(self, files: dict[str, str]) -> Path:
    td = tempfile.TemporaryDirectory()
    self.addCleanup(td.cleanup)
    root = Path(td.name)
    (root / "app").mkdir()
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    for rel, content in files.items():
        _write(root, rel, content)
    return root


class TestMapEngineTests(unittest.TestCase):
    def test_external_symlink_python_file_is_not_collected(self):
        root = _project(self, {})
        outside_td = tempfile.TemporaryDirectory()
        self.addCleanup(outside_td.cleanup)
        outside = Path(outside_td.name) / "test_escape.py"
        outside.write_text("def test_OUTSIDE_LINK_MARKER(): pass\n", encoding="utf-8")
        inside = _write(root, "tests/test_inside.py", "def test_INTERNAL_LINK_MARKER(): pass\n")
        try:
            (root / "tests").mkdir()
            (root / "tests" / "test_escape.py").symlink_to(outside)
            (root / "tests" / "test_inside_link.py").symlink_to(inside)
            (root / "linked_dir").symlink_to(outside.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symbolic links unavailable: {exc}")
        result = testmap_engine.analyze_test_map(root)
        self.assertNotIn("OUTSIDE_LINK_MARKER", str(result))
        self.assertIn("INTERNAL_LINK_MARKER", str(result))

    def test_01_top_level_client_call_direct(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/a')
            def a():
                return {}
            """,
            "tests/test_a.py": """
            def test_x(client):
                client.get('/a')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        ep = next(e for e in res["endpoints"] if e["path"] == "/a")
        self.assertTrue(ep["covered"])
        self.assertEqual(ep["tests"][0]["via"], "direct")

    def test_02_class_method_call(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.post('/b')
            def b():
                return {}
            """,
            "tests/test_b.py": """
            class TestX:
                def test_y(self, client):
                    client.post('/b')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        ep = next(e for e in res["endpoints"] if e["path"] == "/b")
        self.assertTrue(ep["covered"])
        self.assertTrue(any(t["func"] == "test_y" for t in res["tests"]))

    def test_03_unittest_setup_self_client(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/a')
            def a():
                return {}
            """,
            "tests/test_u.py": """
            import unittest
            from fastapi.testclient import TestClient
            from app.main import app
            class T(unittest.TestCase):
                def setUp(self):
                    self.client = TestClient(app)
                def test_a(self):
                    self.client.get('/a')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        ep = next(e for e in res["endpoints"] if e["path"] == "/a")
        self.assertTrue(ep["covered"])

    def test_04_fixture_chain_conftest_token(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.post('/auth/token')
            def token():
                return {}
            """,
            "tests/conftest.py": """
            import pytest
            @pytest.fixture
            def token(client):
                client.post('/auth/token')
                return 't'
            """,
            "tests/test_z.py": """
            def test_z(token):
                assert token
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        ep = next(e for e in res["endpoints"] if e["path"] == "/auth/token")
        self.assertTrue(ep["covered"])
        self.assertTrue(any(t["via"] == "fixture:token" for t in ep["tests"]))

    def test_05_helper_following(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.post('/b')
            def b():
                return {}
            """,
            "tests/helpers.py": """
            def make(client):
                client.post('/b')
            """,
            "tests/test_h.py": """
            from tests.helpers import make
            def test_h(client):
                make(client)
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        ep = next(e for e in res["endpoints"] if e["path"] == "/b")
        self.assertTrue(ep["covered"])
        self.assertTrue(any(c.get("via") == "helper:make" for t in res["tests"] for c in t["calls"]))

    def test_06_helper_cycle_no_infinite_loop(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/a')
            def a():
                return {}
            """,
            "tests/helpers.py": """
            def a(client):
                b(client)
            def b(client):
                a(client)
                client.get('/a')
            """,
            "tests/test_c.py": """
            from tests.helpers import a
            def test_c(client):
                a(client)
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        self.assertIsInstance(res["summary"]["tests"], int)

    def test_07_dynamic_url_fstring_concat_const(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/books/{book_id}')
            def get_book(book_id: int):
                return {}
            @app.get('/books/{book_id}/x')
            def get_book_x(book_id: int):
                return {}
            """,
            "tests/test_d.py": """
            BASE = '/books'
            def test_d(client):
                bid = 1
                client.get(f'/books/{bid}')
                client.get('/books/' + str(bid))
                client.get(BASE + '/x')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        covered = {e["path"] for e in res["endpoints"] if e["covered"]}
        self.assertIn("/books/{book_id}", covered)

    def test_08_static_path_priority_over_param(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/books/debug')
            def debug():
                return {}
            @app.get('/books/{book_id}')
            def get_book(book_id: str):
                return {}
            """,
            "tests/test_p.py": """
            def test_p(client):
                client.get('/books/debug')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        debug = next(e for e in res["endpoints"] if e["path"] == "/books/debug")
        param = next(e for e in res["endpoints"] if e["path"] == "/books/{book_id}")
        self.assertTrue(debug["covered"])
        self.assertFalse(param["covered"])

    def test_09_override_clear_and_missing_clear(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import Depends, FastAPI
            app = FastAPI()
            def get_db():
                yield None
            @app.get('/a')
            def a(db=Depends(get_db)):
                return {}
            """,
            "tests/conftest.py": """
            import pytest
            from app.main import app, get_db
            def override_get_db():
                yield None
            @pytest.fixture
            def client():
                app.dependency_overrides[get_db] = override_get_db
                yield 'c'
                app.dependency_overrides.clear()
            """,
            "tests/test_o.py": """
            def test_o(client):
                pass
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        self.assertEqual(len(res["overrides"]), 1)
        self.assertTrue(res["overrides"][0]["cleared"])
        self.assertFalse(any(n["id"] == "TST-001" for n in res["notes"]))

        root2 = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            def get_db():
                yield None
            """,
            "tests/conftest.py": """
            import pytest
            from app.main import app, get_db
            def override_get_db():
                yield None
            @pytest.fixture
            def client():
                app.dependency_overrides[get_db] = override_get_db
                yield 'c'
            """,
            "tests/test_o.py": """
            def test_o(client):
                pass
            """,
        })
        res2 = testmap_engine.analyze_test_map(root2)
        self.assertFalse(res2["overrides"][0]["cleared"])
        self.assertTrue(any(n["id"] == "TST-001" for n in res2["notes"]))

    def test_10_override_update_and_monkeypatch(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            def get_db():
                yield None
            """,
            "tests/test_u.py": """
            from app.main import app, get_db
            def test_u(monkeypatch):
                app.dependency_overrides.update({get_db: lambda: None})
                monkeypatch.setitem(app.dependency_overrides, get_db, lambda: None)
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        kinds = {o["kind"] for o in res["overrides"]}
        self.assertIn("update", kinds)
        self.assertIn("monkeypatch", kinds)

    def test_11_test_without_assert_note(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/a')
            def a():
                return {}
            """,
            "tests/test_na.py": """
            def test_na(client):
                client.get('/a')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        self.assertTrue(any(n["id"] == "TST-002" for n in res["notes"]))

    def test_12_db_dep_without_override_note(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import Depends, FastAPI
            app = FastAPI()
            def get_db():
                yield None
            @app.get('/a')
            def a(db=Depends(get_db)):
                return {}
            """,
            "tests/test_a.py": """
            def test_a(client):
                client.get('/a')
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        self.assertTrue(any(n["id"] == "TST-003" for n in res["notes"]))

    def test_13_syntax_error_test_file_warns(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/a')
            def a():
                return {}
            """,
            "tests/test_bad.py": "def broken(:\n",
        })
        res = testmap_engine.analyze_test_map(root)
        self.assertTrue(any("test_bad.py" in w for w in res["warnings"]))

    def test_14_no_tests_project(self):
        root = _project(self, {
            "app/main.py": """
            from fastapi import FastAPI
            app = FastAPI()
            @app.get('/a')
            def a():
                return {}
            """,
        })
        res = testmap_engine.analyze_test_map(root)
        self.assertEqual(res["summary"]["tests"], 0)
        self.assertFalse(res["endpoints"][0]["covered"])

    def test_15_mini_library_sample(self):
        res = testmap_engine.analyze_test_map(REPO / "samples" / "mini-library")
        s = res["summary"]
        self.assertEqual(s["tests"], 7)
        self.assertEqual(s["endpoints"], 6)
        self.assertEqual(s["covered"], 5)
        self.assertEqual(s["percent"], 83.3)
        self.assertEqual(s["overrides"], 1)
        self.assertEqual(s["fixtures"], 3)
        self.assertEqual(res["notes"], [])
        covered = {e["id"] for e in res["endpoints"] if e["covered"]}
        self.assertNotIn("GET /books/debug", covered)
        self.assertIn("POST /auth/token", covered)
        token = next(e for e in res["endpoints"] if e["id"] == "POST /auth/token")
        self.assertTrue(any(t["via"] == "fixture:auth_headers" for t in token["tests"]))
        delete = next(e for e in res["endpoints"] if e["id"] == "DELETE /books/{book_id}")
        self.assertEqual(delete["status_asserts"], [404])
        ov = res["overrides"][0]
        self.assertEqual((ov["target"], ov["replacement"], ov["cleared"]), ("get_db", "override_get_db", True))
        names = {f["name"] for f in res["fixtures"]}
        self.assertEqual(names, {"db_session", "client", "auth_headers"})
        self.assertTrue(all(f["scope"] == "function" for f in res["fixtures"]))

    def test_16_outbound_coverage_compatibility(self):
        res = outbound_coverage.analyze_outbound_and_coverage(REPO / "samples" / "mini-library")
        cov = res["coverage"]
        self.assertEqual(cov["covered_endpoints"], 5)
        self.assertEqual(cov["total_endpoints"], 6)
        self.assertEqual(cov["percent"], 83.3)
        for key in ["test_files", "total_endpoints", "covered_endpoints", "untested_endpoints", "percent", "items"]:
            self.assertIn(key, cov)
        self.assertTrue(cov["items"])
        for key in ["id", "method", "full_path", "func_name", "file", "line", "covered", "tests"]:
            self.assertIn(key, cov["items"][0])


if __name__ == "__main__":
    unittest.main()
