"""탐지 사각지대 엔진과 API 응답 구조 검증 (AST만 사용, 대상 코드 실행 없음)."""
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

import auth_matrix
import codemap
import detect_coverage
from auth_status import SourceIndex
from project_root import ensure_import_paths

PATTERNS = REPO / "tests" / "fixtures" / "detect_patterns"
GLOBAL = REPO / "tests" / "fixtures" / "detect_global"
MINI = REPO / "samples" / "mini-library"
VULN = REPO / "samples" / "vuln-demo"
FORBIDDEN = ("or" + "ca", "cur" + "sor", "co" + "dex", "open" + "code", "antigra" + "vity", "오르" + "카", "에이전" + "트", "도우" + "미")


def _write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")


def _project(self, files: dict[str, str]) -> Path:
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    for rel, content in files.items():
        _write(root, rel, content)
    return root


def _row(result: dict, path: str) -> dict:
    return next(r for r in result["endpoints"] if r["full_path"] == path)


class PatternFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = detect_coverage.analyze_detect_coverage(PATTERNS)

    def test_global_devices_are_empty(self):
        self.assertNotIn("error", self.res)
        self.assertEqual(self.res["global"]["logging"], [])
        self.assertEqual(self.res["global"]["exception"]["catch_all"], [])
        self.assertFalse(self.res["global"]["limiter_library"])

    def test_log_patterns(self):
        self.assertEqual((_row(self.res, "/log-direct")["log"]["status"], _row(self.res, "/log-direct")["log"]["scope"]), ("COVERED", "endpoint"))
        self.assertEqual((_row(self.res, "/log-called")["log"]["status"], _row(self.res, "/log-called")["log"]["scope"]), ("COVERED", "called"))
        self.assertEqual(_row(self.res, "/log-logging-error")["log"]["status"], "COVERED")
        self.assertEqual((_row(self.res, "/log-print")["log"]["status"], _row(self.res, "/log-print")["log"]["scope"]), ("PARTIAL", "weak"))
        self.assertEqual((_row(self.res, "/log-debug")["log"]["status"], _row(self.res, "/log-debug")["log"]["scope"]), ("PARTIAL", "weak"))
        self.assertEqual(_row(self.res, "/log-none")["log"]["status"], "MISSING")
        self.assertEqual((_row(self.res, "/log-add-task")["log"]["status"], _row(self.res, "/log-add-task")["log"]["scope"]), ("COVERED", "called"))

    def test_auth_patterns(self):
        self.assertEqual((_row(self.res, "/auth-dep")["auth"]["status"], _row(self.res, "/auth-dep")["auth"]["scope"]), ("COVERED", "dependency"))
        self.assertEqual((_row(self.res, "/auth-direct")["auth"]["status"], _row(self.res, "/auth-direct")["auth"]["scope"]), ("COVERED", "endpoint"))
        self.assertEqual(_row(self.res, "/auth-partial")["auth"]["status"], "PARTIAL")
        self.assertEqual(_row(self.res, "/auth-missing")["auth"]["status"], "MISSING")
        self.assertEqual(_row(self.res, "/auth-na")["auth"]["status"], "NA")

    def test_exception_patterns(self):
        self.assertEqual((_row(self.res, "/exc-direct")["exception"]["status"], _row(self.res, "/exc-direct")["exception"]["scope"]), ("COVERED", "endpoint"))
        self.assertEqual((_row(self.res, "/exc-called")["exception"]["status"], _row(self.res, "/exc-called")["exception"]["scope"]), ("COVERED", "called"))
        self.assertEqual((_row(self.res, "/exc-swallow")["exception"]["status"], _row(self.res, "/exc-swallow")["exception"]["scope"]), ("PARTIAL", "endpoint"))
        self.assertEqual(_row(self.res, "/exc-finally")["exception"]["status"], "MISSING")
        self.assertEqual(_row(self.res, "/exc-none")["exception"]["status"], "MISSING")

    def test_rate_patterns(self):
        self.assertEqual((_row(self.res, "/rate-429")["rate"]["status"], _row(self.res, "/rate-429")["rate"]["scope"]), ("COVERED", "endpoint"))
        self.assertEqual((_row(self.res, "/rate-decorator")["rate"]["status"], _row(self.res, "/rate-decorator")["rate"]["scope"]), ("COVERED", "endpoint"))
        none = _row(self.res, "/rate-none")["rate"]
        self.assertEqual((none["status"], none["required"]), ("MISSING", False))
        login = _row(self.res, "/login")["rate"]
        self.assertEqual((login["status"], login["required"]), ("MISSING", True))

    def test_overall_states(self):
        self.assertEqual(_row(self.res, "/log-none")["overall"], "BLIND")
        self.assertEqual(_row(self.res, "/login-no-auth")["overall"], "BLIND")
        self.assertEqual(_row(self.res, "/exc-direct")["overall"], "GOOD")
        self.assertEqual(_row(self.res, "/rate-optional-good")["overall"], "GOOD")
        self.assertEqual(_row(self.res, "/login")["overall"], "REVIEW")
        self.assertEqual(_row(self.res, "/rate-optional-good")["gaps"], [])


class GlobalFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = detect_coverage.analyze_detect_coverage(GLOBAL)

    def test_global_devices_detected(self):
        self.assertEqual(len(self.res["global"]["logging"]), 1)
        self.assertTrue(self.res["global"]["exception"]["catch_all"])
        self.assertTrue(self.res["global"]["limiter_library"])

    def test_endpoint_without_log_or_try_uses_global(self):
        row = _row(self.res, "/no-limit")
        self.assertEqual((row["log"]["status"], row["log"]["scope"]), ("PARTIAL", "global"))
        self.assertEqual((row["exception"]["status"], row["exception"]["scope"]), ("COVERED", "global"))
        self.assertEqual(row["rate"]["status"], "PARTIAL")

    def test_limiter_decorator_is_covered(self):
        self.assertEqual((_row(self.res, "/with-limit")["rate"]["status"], _row(self.res, "/with-limit")["rate"]["scope"]), ("COVERED", "endpoint"))


class TempProjectTests(unittest.TestCase):
    def test_add_middleware_rate_is_global_coverage(self):
        root = _project(self, {
            "main.py": """
                from fastapi import FastAPI
                from slowapi.middleware import SlowAPIMiddleware
                from app.routes import router
                app = FastAPI()
                app.add_middleware(SlowAPIMiddleware)
                app.include_router(router)
            """,
            "app/__init__.py": "",
            "app/routes.py": """
                from fastapi import APIRouter
                router = APIRouter()
                @router.get("/x")
                def x():
                    return {}
            """,
        })
        res = detect_coverage.analyze_detect_coverage(root)
        self.assertNotIn("error", res)
        row = _row(res, "/x")
        self.assertEqual((row["rate"]["status"], row["rate"]["scope"]), ("COVERED", "global"))

    def test_specific_exception_handler_is_partial(self):
        root = _project(self, {
            "main.py": """
                from fastapi import FastAPI
                from app.routes import router
                class AppError(Exception):
                    pass
                app = FastAPI()
                @app.exception_handler(AppError)
                async def handle(request, exc):
                    return {}
                app.include_router(router)
            """,
            "app/__init__.py": "",
            "app/routes.py": """
                from fastapi import APIRouter
                router = APIRouter()
                @router.get("/x")
                def x():
                    return {}
            """,
        })
        res = detect_coverage.analyze_detect_coverage(root)
        self.assertEqual((_row(res, "/x")["exception"]["status"], _row(res, "/x")["exception"]["scope"]), ("PARTIAL", "global"))
        self.assertEqual(res["global"]["exception"]["specific"][0]["name"], "AppError")

    def test_project_without_endpoints(self):
        root = _project(self, {"main.py": "from fastapi import FastAPI\napp = FastAPI()\n"})
        res = detect_coverage.analyze_detect_coverage(root)
        self.assertNotIn("error", res)
        self.assertEqual(res["summary"]["total"], 0)
        self.assertEqual(res["endpoints"], [])
        self.assertEqual(res["summary"]["log"]["COVERED"], 0)
        self.assertEqual(res["summary"]["overall"], {"GOOD": 0, "REVIEW": 0, "BLIND": 0})

    def test_syntax_error_file_is_skipped(self):
        root = _project(self, {
            "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
            "app/__init__.py": "",
            "app/routes.py": """
                from fastapi import APIRouter
                router = APIRouter()
                @router.get("/x")
                def x():
                    return {}
            """,
            "app/broken.py": "def oops(:\n    pass\n",
        })
        res = detect_coverage.analyze_detect_coverage(root)
        self.assertNotIn("error", res)
        self.assertEqual(res["summary"]["total"], 1)
        self.assertEqual(_row(res, "/x")["method"], "GET")

    def test_missing_handler_body_is_noted(self):
        ensure_import_paths(PATTERNS)
        proj = codemap.scan_project(PATTERNS)
        index = SourceIndex(PATTERNS, proj["files"], codemap)
        ep = {"id": "GET:app/routes.py:1:nope", "method": "GET", "full_path": "/nope",
              "func_name": "does_not_exist", "file": "app/routes.py", "line": 1}
        row = detect_coverage._analyze_endpoint(
            ep, index, {}, {}, {}, set(),
            {"logging": [], "catch_all": [], "specific": [], "rate_limit": []}, False,
        )
        self.assertTrue(row["notes"])
        self.assertIn("본문", row["notes"][0])

    def test_evidence_is_capped(self):
        body = "\n".join(f"    logger.info('{i}')" for i in range(7))
        root = _project(self, {
            "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
            "app/__init__.py": "",
            "app/routes.py": textwrap.dedent("""
                import logging
                from fastapi import APIRouter
                logger = logging.getLogger(__name__)
                router = APIRouter()
                @router.get("/many")
                def many():
            """) + body + "\n    return {}\n",
        })
        res = detect_coverage.analyze_detect_coverage(root)
        log = _row(res, "/many")["log"]
        self.assertEqual(len(log["evidence"]), 5)
        self.assertEqual(log["evidence_total"], 7)


class ResponseShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = detect_coverage.analyze_detect_coverage(MINI)
        cls.auth = auth_matrix.analyze_auth_matrix(MINI)

    def test_top_level_keys_and_meta(self):
        for key in ("summary", "global", "signals", "limits", "terms", "endpoints", "warnings", "suspected"):
            self.assertIn(key, self.res)
        self.assertTrue(self.res["suspected"])
        self.assertEqual([s["id"] for s in self.res["signals"]], ["log", "auth", "exception", "rate"])
        self.assertTrue(all(s["title"] and s["question"] and s["why"] and s["how"] for s in self.res["signals"]))
        self.assertEqual(len(self.res["limits"]), 5)
        self.assertEqual(len(self.res["terms"]), 9)

    def test_no_internal_tool_names(self):
        blob = repr(self.res["signals"] + self.res["limits"] + self.res["terms"])
        for word in FORBIDDEN:
            self.assertNotIn(word, blob.lower())

    def test_error_text_has_no_exception_message(self):
        src = (REPO / "devtools" / "detect_coverage.py").read_text(encoding="utf-8")
        self.assertNotIn("{exc}", src)

    def test_summary_is_consistent(self):
        rows = self.res["endpoints"]
        self.assertEqual(self.res["summary"]["total"], len(rows))
        for signal in ("log", "exception", "rate"):
            self.assertEqual(sum(self.res["summary"][signal].values()), len(rows))
        self.assertEqual(sum(self.res["summary"]["auth"].values()), len(rows))
        self.assertEqual(sum(self.res["summary"]["overall"].values()), len(rows))
        for row in rows:
            for signal in ("log", "auth", "exception", "rate"):
                self.assertIn(row[signal]["status"], {"COVERED", "PARTIAL", "MISSING", "NA"} if signal == "auth" else {"COVERED", "PARTIAL", "MISSING"})
            for key in ("overall", "gaps", "attention", "notes"):
                self.assertIn(key, row)

    def test_endpoint_order_matches_auth_matrix(self):
        self.assertEqual([r["id"] for r in self.res["endpoints"]], [e["id"] for e in self.auth["endpoints"]])

    def test_evidence_is_relative_and_capped(self):
        for row in self.res["endpoints"]:
            for signal in ("log", "auth", "exception", "rate"):
                evidence = row[signal]["evidence"]
                self.assertLessEqual(len(evidence), 5)
                self.assertGreaterEqual(row[signal]["evidence_total"], len(evidence))
                for item in evidence:
                    self.assertFalse(item["file"].startswith("/"))
                    self.assertNotIn("..", item["file"])


class SampleValueTests(unittest.TestCase):
    def test_mini_library_rows(self):
        res = detect_coverage.analyze_detect_coverage(MINI)
        self.assertEqual(res["summary"]["total"], 6)
        self.assertEqual(res["summary"]["overall"], {"GOOD": 0, "REVIEW": 3, "BLIND": 3})
        self.assertEqual(res["summary"]["log"], {"COVERED": 0, "PARTIAL": 6, "MISSING": 0})
        self.assertEqual(res["summary"]["auth"], {"COVERED": 1, "PARTIAL": 0, "MISSING": 3, "NA": 2})
        required = {r["full_path"] for r in res["endpoints"] if r["rate"]["required"]}
        self.assertEqual(required, {"/auth/token", "/books", "/books/{book_id}"})
        self.assertEqual([r["full_path"] for r in res["endpoints"] if r["auth"]["status"] == "MISSING"],
                         ["/auth/token", "/books", "/books/{book_id}"])

    def test_vuln_demo_summary(self):
        res = detect_coverage.analyze_detect_coverage(VULN)
        self.assertEqual(res["summary"]["total"], 40)
        self.assertEqual(res["summary"]["overall"], {"GOOD": 1, "REVIEW": 0, "BLIND": 39})
        self.assertEqual(res["summary"]["log"], {"COVERED": 1, "PARTIAL": 0, "MISSING": 39})
        self.assertEqual(res["summary"]["exception"], {"COVERED": 5, "PARTIAL": 0, "MISSING": 35})
        self.assertEqual(res["summary"]["rate"], {"COVERED": 3, "PARTIAL": 0, "MISSING": 37})
        self.assertEqual(res["summary"]["auth"], {"COVERED": 8, "PARTIAL": 0, "MISSING": 11, "NA": 21})


if __name__ == "__main__":
    unittest.main()
