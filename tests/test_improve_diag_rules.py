"""진단 오탐·caveat·점수 및 규칙 도감 API 회귀 테스트.

분석 대상 코드는 정적(AST·텍스트)으로만 검사하며 import하거나 실행하지 않습니다.
"""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from studio_servers import HAS_FASTAPI, SKIP_FASTAPI

REPO = Path(__file__).resolve().parent.parent
FX = REPO / "tests" / "fixtures" / "diag_patterns"
sys.path.insert(0, str(REPO / "devtools"))

import audit_engine  # noqa: E402
import audit_rules_kisa  # noqa: E402
import audit_rules_race  # noqa: E402
import codemap  # noqa: E402
import envflow_engine  # noqa: E402
import loglevel_engine  # noqa: E402
import rule_catalog  # noqa: E402
import run_studio  # noqa: E402
import testmap_engine  # noqa: E402

REQUIRED_30 = {
    "SEC-001", "SEC-002", "SEC-003", "SEC-004", "SEC-005", "SEC-006", "SEC-008",
    "SEC-010", "SEC-011", "SEC-012", "SEC-013", "SEC-014", "SEC-015", "SEC-016",
    "SEC-017", "SEC-019",
    "TOC-001", "TOC-002",
    *(f"ENV-{n:03d}" for n in range(1, 8)),
    *(f"LOG-{n:03d}" for n in range(1, 6)),
}
EXTRA_10 = {
    *(f"DES-{n:03d}" for n in range(1, 4)),
    *(f"DB-{n:03d}" for n in range(1, 5)),
    *(f"TST-{n:03d}" for n in range(1, 4)),
}


class DiagFalsePositiveTests(unittest.TestCase):
    def _audit_tmp(self, files: dict[str, str]) -> dict:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return audit_engine.run_audit(root)

    def test_fixture_files_are_valid_python(self):
        py_files = list(FX.rglob("*.py"))
        self.assertGreaterEqual(len(py_files), 6)
        for p in py_files:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

    def test_fixture_sec001_excludes_placeholder_and_test_tool_files(self):
        res = audit_engine.run_audit(FX)
        sec1 = [f for f in res["findings"] if f["id"] == "SEC-001"]
        self.assertEqual([f["file"] for f in sec1], ["app/settings.py"])

    def test_alembic_placeholder_vs_real_credentials(self):
        safe = self._audit_tmp({
            "alembic.ini": "[alembic]\nsqlalchemy.url = driver://user:pass@localhost/dbname\n",
            "other.ini": "[alembic]\nsqlalchemy.url = postgresql://user:pass@localhost:5432/app\n",
        })
        self.assertEqual([f for f in safe["findings"] if f["id"] == "SEC-001"], [])

        real = self._audit_tmp({
            "alembic.ini": "[alembic]\nsqlalchemy.url = postgresql://u:FAKE-pw-1234@db.internal/prod\n",
        })
        sec1 = [f for f in real["findings"] if f["id"] == "SEC-001"]
        self.assertEqual(len(sec1), 1)
        self.assertEqual(sec1[0]["file"], "alembic.ini")

    def test_sec001_excludes_tests_test_tools_in_both_engines(self):
        code = (
            'import jwt\n'
            'PASSWORD = "FAKE-test-password-0000"\n'
            'DB = "postgresql://admin:FAKE-pw-0000@db/app"\n'
            'def make():\n'
            '    return jwt.encode({"a": 1}, "FAKE-jwt-signing-key", algorithm="HS256")\n'
        )
        res = self._audit_tmp({
            "tests/conftest.py": code,
            "test/helper.py": code,
            "tools/race_test.py": code,
            "tools/secret.py": 'API_KEY = "FAKE-tool-secret-9999"\n',
            "app/tools/secret.py": 'API_KEY = "FAKE-operational-secret-9999"\n',
            "app/test_auth.py": code,
            "app/auth_test.py": code,
            "app/settings.py": 'SECRET_KEY = "FAKE-real-secret-0000"\n',
        })
        sec1 = [f for f in res["findings"] if f["id"] == "SEC-001"]
        self.assertEqual([f["file"] for f in sec1], ["app/settings.py", "app/tools/secret.py"])

    def test_sec010_uuid_names_only_clear_untainted_expressions(self):
        res = self._audit_tmp({"app/paths.py": (
            "import uuid\n"
            "def mixed(ext: str):\n"
            "    path = f\"{uuid.uuid4().hex}{ext}\"\n"
            "    open(path)\n"
            "def uuid_after_input(name: str):\n"
            "    path = f\"{name}{uuid.uuid4().hex}\"\n"
            "    open(path)\n"
            "def joined(user_dir: str):\n"
            "    path = os.path.join(user_dir, uuid.uuid4().hex)\n"
            "    open(path)\n"
            "def generated():\n"
            "    path = uuid.uuid4().hex\n"
            "    open(path)\n"
        )})
        findings = [(f["func"], f["id"]) for f in res["findings"] if f["id"] == "SEC-010"]
        self.assertEqual(findings, [("uuid_after_input", "SEC-010"), ("joined", "SEC-010")])

    def test_sec010_fullmatch_guards_are_scoped_to_rejected_or_matched_paths(self):
        res = self._audit_tmp({"app/paths.py": (
            "import re\n"
            "def early(name: str):\n"
            "    if not re.fullmatch(r'[a-z]+', name):\n"
            "        raise ValueError()\n"
            "    open(name)\n"
            "def unguarded(name: str):\n"
            "    if not re.fullmatch(r'[a-z]+', name):\n"
            "        log(name)\n"
            "    open(name)\n"
            "def positive(name: str):\n"
            "    if re.fullmatch(r'[a-z]+', name):\n"
            "        open(name)\n"
            "    open(name)\n"
        )})
        findings = [(f["func"], f["line"]) for f in res["findings"] if f["id"] == "SEC-010"]
        self.assertEqual([name for name, _ in findings], ["unguarded", "positive"])

    def test_sec010_safe_helpers_are_file_local_or_explicitly_imported(self):
        res = self._audit_tmp({
            "app/safe_paths.py": (
                "def guarded_path(base, name):\n"
                "    path = (base / name).resolve()\n"
                "    if not path.is_relative_to(base):\n"
                "        raise ValueError()\n"
                "    return path\n"
            ),
            "app/imported.py": (
                "from app.safe_paths import guarded_path\n"
                "def use(name: str, base):\n"
                "    path = guarded_path(base, name)\n"
                "    open(path)\n"
            ),
            "app/unrelated.py": (
                "def guarded_path(name: str):\n"
                "    return name\n"
                "def use(name: str):\n"
                "    path = guarded_path(name)\n"
                "    open(path)\n"
            ),
        })
        sec10 = [(f["file"], f["func"]) for f in res["findings"] if f["id"] == "SEC-010"]
        self.assertEqual(sec10, [("app/unrelated.py", "use")])

    def test_sec001_tool_exclusion_is_only_for_top_level_tools(self):
        res = self._audit_tmp({
            "tools/secret.py": 'API_KEY = "FAKE-root-tool-secret-1234"\n',
            "app/tools/secret.py": 'API_KEY = "FAKE-app-tool-secret-1234"\n',
            "app/tools/path.py": "def read(name: str):\n    open(name)\n",
        })
        self.assertEqual([f["file"] for f in res["findings"] if f["id"] == "SEC-001"], ["app/tools/secret.py"])
        self.assertTrue(any(f["file"] == "app/tools/path.py" and f["id"] == "SEC-010" for f in res["findings"]))

    def test_fixture_sec003_orm_and_allowlist_excluded_but_concat_caught(self):
        res = audit_engine.run_audit(FX)
        sec3 = [(f["file"], f["func"]) for f in res["findings"] if f["id"] == "SEC-003"]
        self.assertEqual(sec3, [("app/main.py", "sql_unsafe")])

    def test_sec003_nosec_without_guard_is_still_caught(self):
        res = self._audit_tmp({
            "app/repo.py": (
                "from sqlalchemy import text\n"
                "def bad(db, q: str):\n"
                "    sql = text(f\"SELECT * FROM books WHERE title = '{q}'\")  # nosec B608\n"
                "    return db.execute(sql).all()\n"
            ),
        })
        self.assertTrue(any(f["id"] == "SEC-003" for f in res["findings"]))

    def test_fixture_sec010_guarded_helpers_fullmatch_uuid_excluded_and_raw_caught(self):
        res = audit_engine.run_audit(FX)
        sec10 = [(f["file"], f["func"]) for f in res["findings"] if f["id"] == "SEC-010"]
        self.assertEqual(sec10, [("app/main.py", "download_unsafe")])

    def test_fixture_db003_committing_caller_excluded_and_uncommitted_caught(self):
        res = audit_engine.run_audit(FX)
        db3 = [(f["file"], f["func"]) for f in res["findings"] if f["id"] == "DB-003"]
        self.assertEqual(db3, [("app/repositories.py", "orphan_add_repo")])

    def test_fixture_des001_204_excluded_and_health_kept(self):
        res = audit_engine.run_audit(FX)
        des1 = [(f["file"], f["func"]) for f in res["findings"] if f["id"] == "DES-001"]
        self.assertEqual(des1, [("app/main.py", "health_check")])

    def test_caveat_present_and_matches_catalog_for_all_findings(self):
        res = audit_engine.run_audit(FX)
        self.assertTrue(res["findings"])
        for f in res["findings"]:
            self.assertIn("caveat", f)
            self.assertTrue(f["caveat"].strip(), f["id"])
            self.assertEqual(f["caveat"], rule_catalog.get_caveat(f["id"]))

    def test_score_formula_confirmed_full_and_suspected_half(self):
        # 확인됨 CRITICAL 1건만 -> 페널티 20 -> 80점(B)
        r_crit = self._audit_tmp({"app/settings.py": 'SECRET_KEY = "FAKE-only-confirmed-crit"\n'})
        self.assertEqual([(f["id"], f["severity"], f["verdict"]) for f in r_crit["findings"]],
                         [("SEC-001", "CRITICAL", "confirmed")])
        self.assertEqual((r_crit["score"], r_crit["grade"]), (80, "B"))

        # 의심 HIGH 1건만 -> 페널티 6 -> 94점(A)
        r_high = self._audit_tmp({"app/calc.py": "def calc(expr: str):\n    return eval(expr)\n"})
        self.assertEqual([(f["id"], f["severity"], f["verdict"]) for f in r_high["findings"]],
                         [("SEC-004", "HIGH", "suspected")])
        self.assertEqual((r_high["score"], r_high["grade"]), (94, "A"))


class RuleCatalogAndApiTests(unittest.TestCase):
    def test_catalog_has_all_required_30_plus_extra_10_and_single_source(self):
        self.assertEqual(len(rule_catalog.RULES), 40)
        ids = {r["id"] for r in rule_catalog.RULES}
        self.assertTrue(REQUIRED_30 <= ids)
        self.assertEqual(ids, REQUIRED_30 | EXTRA_10)

        for r in rule_catalog.RULES:
            for key in ("id", "category", "catches", "limits", "fix"):
                self.assertTrue(isinstance(r[key], str) and r[key].strip(), (r["id"], key))
            self.assertIn("kisa_type", r)
            self.assertIn("lesson", r)
            if r["lesson"] is not None:
                self.assertRegex(r["lesson"], r"^P\d+$", r["id"])

        # 단일 출처 검증 (손 복제 제거)
        self.assertIs(audit_engine.RULE_META, rule_catalog.AUDIT_RULE_META)
        self.assertIs(audit_engine.KISA_ITEM, rule_catalog.KISA_ITEM)
        self.assertIs(audit_rules_kisa.WHAT, rule_catalog.KISA_WHAT)
        self.assertIs(audit_rules_kisa.FIX, rule_catalog.KISA_FIX)
        self.assertIs(audit_rules_kisa.FIX_EXAMPLES, rule_catalog.KISA_FIX_EXAMPLES)
        self.assertIs(audit_rules_race.WHAT, rule_catalog.RACE_WHAT)

    def test_build_rules_catalog_counts_and_inside_root_paths(self):
        res = rule_catalog.build_rules_catalog(FX)
        self.assertEqual(res["total"], 40)
        self.assertTrue(REQUIRED_30 <= {r["id"] for r in res["rules"]})

        expected_counts: dict[str, int] = {}
        for item in (
            audit_engine.run_audit(FX).get("findings", [])
            + envflow_engine.analyze_env_flow(FX).get("findings", [])
            + loglevel_engine.analyze_logging_config(FX).get("findings", [])
            + testmap_engine.analyze_test_map(FX).get("notes", [])
        ):
            expected_counts[item["id"]] = expected_counts.get(item["id"], 0) + 1

        root_res = FX.resolve()
        for r in res["rules"]:
            self.assertEqual(r["finding_count"], expected_counts.get(r["id"], 0), r["id"])
            self.assertEqual(r["finding_count"], len(r["findings"]), r["id"])
            for hit in r["findings"]:
                self.assertEqual(set(hit), {"file", "line", "severity", "title"})
                self.assertFalse(Path(hit["file"]).is_absolute(), hit["file"])
                self.assertNotIn("..", Path(hit["file"]).parts, hit["file"])
                self.assertTrue(codemap._inside_root(root_res / hit["file"], root_res), hit["file"])

    def test_build_rules_catalog_rejects_out_of_root_paths(self):
        fake_findings = {
            "findings": [
                {"id": "SEC-001", "file": "../../etc/passwd", "line": 1, "severity": "CRITICAL", "title": "escape"},
                {"id": "SEC-001", "file": "/etc/passwd", "line": 1, "severity": "CRITICAL", "title": "abs"},
                {"id": "SEC-001", "file": "app/settings.py", "line": 1, "severity": "CRITICAL", "title": "ok"},
            ]
        }
        with mock.patch.object(audit_engine, "run_audit", return_value=fake_findings):
            res = rule_catalog.build_rules_catalog(FX, category="SEC")
        sec1 = next(r for r in res["rules"] if r["id"] == "SEC-001")
        self.assertEqual(sec1["finding_count"], 1)
        self.assertEqual([h["file"] for h in sec1["findings"]], ["app/settings.py"])

    def test_build_rules_catalog_empty_and_broken_project_no_error(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        empty = Path(td.name) / "empty"
        empty.mkdir()
        res_empty = rule_catalog.build_rules_catalog(empty)
        self.assertEqual(res_empty["total"], 40)
        self.assertTrue(all(r["finding_count"] == 0 and r["findings"] == [] for r in res_empty["rules"]))

        broken = Path(td.name) / "broken"
        broken.mkdir()
        (broken / "bad.py").write_text("def oops(:\n    pass\n", encoding="utf-8")
        res_broken = rule_catalog.build_rules_catalog(broken)
        self.assertEqual(res_broken["total"], 40)
        self.assertTrue(all(r["finding_count"] == 0 for r in res_broken["rules"]))

    @unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
    def test_api_rules_parity_and_category_filter(self):
        from studio_servers import build_fastapi_server

        legacy = run_studio.build_legacy_server(FX, 0)
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        fast = build_fastapi_server(FX, 0)
        try:
            def get(port: int, path: str):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=15) as r:
                    return r.status, json.loads(r.read())

            for path in ("/api/rules", "/api/rules?category=SEC", "/api/rules?category=ENV"):
                st_l, body_l = get(legacy.server_address[1], path)
                st_f, body_f = get(fast.server_address[1], path)
                self.assertEqual((st_l, st_f), (200, 200), path)
                self.assertEqual(body_l, body_f, path)

            _, full = get(fast.server_address[1], "/api/rules")
            self.assertEqual(full["total"], 40)
            self.assertTrue(REQUIRED_30 <= {r["id"] for r in full["rules"]})
            _, sec_only = get(fast.server_address[1], "/api/rules?category=SEC")
            self.assertEqual(sec_only["total"], 16)
            self.assertTrue(all(r["category"] == "SEC" for r in sec_only["rules"]))
        finally:
            legacy.shutdown()
            legacy.server_close()
            fast.shutdown()


if __name__ == "__main__":
    unittest.main()
