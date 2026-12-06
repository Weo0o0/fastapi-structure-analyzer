"""test_vuln_demo_audit.py — 5일차 샘플 통합 테스트 (day5.md §6.2 케이스 24~27).

samples/vuln-demo 는 규칙 하나마다 취약/안전 함수 한 쌍을 담은 학습용 샘플이고(샘플 README 표),
이 테스트는 진단 결과가 그 표와 정확히 맞는지, mini-library 기준선이 유지되는지, 두 서버가 같은 JSON 을 주는지 확인합니다.
샘플은 정적 분석만 하고 실행하지 않습니다.
"""
from __future__ import annotations

import ast
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from studio_servers import HAS_FASTAPI, SKIP_FASTAPI

REPO = Path(__file__).resolve().parent.parent
VULN = REPO / "samples" / "vuln-demo"
MINI = REPO / "samples" / "mini-library"
sys.path.insert(0, str(REPO / "devtools"))

import audit_engine  # noqa: E402
import run_studio  # noqa: E402

NEW_KEYS = {"what", "lesson", "verdict", "func"}
ALL_KEYS = {"id", "severity", "category", "title", "file", "line", "snippet", "risk", "fix"} | NEW_KEYS

# day5.md §4.3 표의 취약 행: (id, severity, file, func) — 모듈 수준 진단은 func 가 "".
VULN_ROWS = [
    ("SEC-001", "CRITICAL", "app/config.py", ""),
    ("SEC-002", "CRITICAL", "app/config.py", ""),
    ("SEC-003", "CRITICAL", "app/routers/sqli.py", "search_direct_vulnerable"),
    ("SEC-003", "HIGH", "app/routers/sqli.py", "search_indirect_vulnerable"),
    ("SEC-003", "HIGH", "app/routers/sqli.py", "sort_vulnerable"),
    ("SEC-010", "HIGH", "app/routers/files.py", "download_vulnerable"),
    ("SEC-010", "HIGH", "app/routers/files.py", "download_startswith_vulnerable"),
    ("SEC-012", "HIGH", "app/routers/files.py", "upload_vulnerable"),
    ("SEC-012", "MEDIUM", "app/routers/files.py", "upload_ext_only_vulnerable"),
    ("SEC-011", "HIGH", "app/routers/pages.py", "hello_vulnerable"),
    ("SEC-013", "CRITICAL", "app/routers/system.py", "ping_vulnerable"),
    ("SEC-013", "CRITICAL", "app/routers/system.py", "echo_vulnerable"),
    ("SEC-014", "HIGH", "app/routers/documents.py", "read_document_no_owner_vulnerable"),
    ("SEC-014", "LOW", "app/routers/documents.py", "read_document_403_vulnerable"),
    ("SEC-015", "HIGH", "app/routers/auth.py", "register_plaintext_vulnerable"),
    ("SEC-015", "HIGH", "app/routers/auth.py", "register_md5_vulnerable"),
    ("SEC-015", "MEDIUM", "app/routers/auth.py", "register_sha256_vulnerable"),
    ("SEC-015", "HIGH", "app/routers/auth.py", "login_plaintext_compare_vulnerable"),
    ("SEC-016", "MEDIUM", "app/routers/auth.py", "login_no_limit_vulnerable"),
    ("SEC-019", "MEDIUM", "app/routers/auth.py", "login_xff_vulnerable"),
    ("SEC-017", "MEDIUM", "app/routers/errors.py", "divide_leak_vulnerable"),
    ("SEC-017", "HIGH", "app/routers/errors.py", "trace_leak_vulnerable"),
    ("SEC-017", "HIGH", "app/routers/errors.py", "debug_settings_vulnerable"),
    ("SEC-017", "HIGH", "main.py", ""),
    ("SEC-015", "LOW", "app/models.py", ""),
    # day6.md §A.6 표의 TOCTOU 취약 4행
    ("TOC-001", "HIGH", "app/routers/race.py", "reserve_item_vulnerable"),
    ("TOC-001", "MEDIUM", "app/routers/race.py", "adjust_stock_vulnerable"),
    ("TOC-002", "HIGH", "app/routers/race.py", "loan_book_vulnerable"),
    ("TOC-002", "MEDIUM", "app/routers/race.py", "loan_limit_vulnerable"),
]

# 4일차 머지 후 main(bcf8d55)의 run_audit(samples/mini-library) 실측값 9건: (id, file, line)
MINI_BASELINE = {
    ("SEC-002", "app/config.py", 8),
    ("SEC-001", "app/config.py", 10),
    ("SEC-003", "app/routers/books.py", 33),
    ("SEC-008", ".env", 1),
    ("DES-001", "app/routers/books.py", 27),
    ("SEC-004", "app/routers/books.py", 42),
    ("SEC-005", "main.py", 13),
    ("DES-003", "app/routers/books.py", 12),
    ("DB-002", "app/services/book_service.py", 7),
}


class VulnDemoAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vuln = audit_engine.run_audit(VULN)
        cls.mini = audit_engine.run_audit(MINI)

    def test_case24_every_vulnerable_row_appears_exactly_once(self):
        got = Counter((f["id"], f["severity"], f["file"], f["func"]) for f in self.vuln["findings"])
        for row in VULN_ROWS:
            self.assertEqual(got[row], 1, row)
        self.assertEqual([f for f in self.vuln["findings"] if f["id"] == "SEC-004" and f["func"] == "echo_vulnerable"], [])

    def test_case24_readme_table_lists_every_row_function(self):
        readme = (VULN / "README.md").read_text(encoding="utf-8")
        for _, _, _, func in VULN_ROWS:
            if func:
                self.assertIn(f"`{func}`", readme)

    def test_case25_safe_functions_have_no_sec_findings(self):
        safe = {n.name for p in VULN.rglob("*.py") if "tests" not in p.relative_to(VULN).parts
                for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name.endswith("_safe")}
        self.assertGreaterEqual(len(safe), 10)  # 이름이 바뀌어 검사 대상이 사라지는 일을 막는 확인
        safe.add("require_admin")  # 역할 403 오탐 방지 예(표의 list_all_admin_safe 짝)
        bad = [(f["id"], f["func"], f["line"]) for f in self.vuln["findings"]
               if f["id"].startswith(("SEC-", "TOC-")) and f["func"] in safe]
        self.assertEqual(bad, [])

    def test_case26_mini_library_has_baseline_plus_one_sec016(self):
        fs = self.mini["findings"]
        self.assertEqual(len(fs), 10)
        self.assertEqual({(f["id"], f["file"], f["line"]) for f in fs},
                         MINI_BASELINE | {("SEC-016", "app/routers/auth.py", 11)})
        sec016 = next(f for f in fs if f["id"] == "SEC-016")
        self.assertEqual((sec016["severity"], sec016["func"]), ("MEDIUM", "login"))
        self.assertEqual(self.mini["by_severity"], {"CRITICAL": 3, "HIGH": 4, "MEDIUM": 1, "LOW": 2})
        self.assertEqual(self.mini["by_category"], {"SECURITY": 7, "DESIGN": 2, "PERF_DB": 1})
        sec002 = next(f for f in fs if f["id"] == "SEC-002")
        self.assertNotIn("FAKE-weak-default-for-demo", sec002["snippet"])

    def test_sec001_and_sec002_snippets_mask_fake_secret_values(self):
        for findings in (self.vuln["findings"], self.mini["findings"]):
            for finding in findings:
                if finding["id"] in ("SEC-001", "SEC-002"):
                    self.assertNotIn("FAKE-", finding["snippet"], (finding["id"], finding["file"], finding["line"]))


@unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)  # FastAPI 미설치 환경의 기존 관례(T5)일 뿐, 엔진 상태와 무관
class AuditApiTests(unittest.TestCase):
    def test_case27_both_servers_return_new_keys_and_same_json(self):
        from studio_servers import build_fastapi_server

        def get(port: int, path: str):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        for root in (MINI, VULN):
            legacy = run_studio.build_legacy_server(root, 0)
            threading.Thread(target=legacy.serve_forever, daemon=True).start()
            fast = build_fastapi_server(root, 0)
            try:
                st_l, body_l = get(legacy.server_address[1], "/api/audit")
                st_f, body_f = get(fast.server_address[1], "/api/audit")
            finally:
                legacy.shutdown()
                legacy.server_close()
                fast.shutdown()
            self.assertEqual((st_l, st_f), (200, 200), root.name)
            self.assertEqual(body_l, body_f, root.name)
            self.assertTrue({"by_lesson", "suspected"} <= set(body_f), root.name)
            self.assertTrue(body_f["findings"], root.name)
            for f in body_f["findings"]:
                self.assertTrue(ALL_KEYS <= set(f), (root.name, f["id"]))


if __name__ == "__main__":
    unittest.main()
