"""improve6 정확도 묶음 회귀 테스트 (A·B·C·E·F).

픽스처는 tests/fixtures/accuracy_batch 에서 임시 디렉터리로 복사해 분석합니다.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
FX = REPO / "tests" / "fixtures" / "accuracy_batch"
sys.path.insert(0, str(REPO / "devtools"))

import audit_engine  # noqa: E402
import audit_rules_kisa  # noqa: E402
import audit_rules_race  # noqa: E402
import auth_matrix  # noqa: E402
import logclean  # noqa: E402

logclean.Color.ENABLED = False

SEV_W = {"CRITICAL": 20, "HIGH": 12, "MEDIUM": 6, "LOW": 2}


def _copy_fx(name: str) -> tuple[tempfile.TemporaryDirectory, Path]:
    td = tempfile.TemporaryDirectory()
    dst = Path(td.name) / name
    shutil.copytree(FX / name, dst)
    return td, dst


def _audit_tmp(name: str) -> tuple[tempfile.TemporaryDirectory, dict]:
    td, dst = _copy_fx(name)
    return td, audit_engine.run_audit(dst)


def _audit_files(files: dict[str, str]) -> dict:
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    res = audit_engine.run_audit(root)
    td.cleanup()
    return res


def _auth_tmp(name: str) -> tuple[tempfile.TemporaryDirectory, dict]:
    td, dst = _copy_fx(name)
    return td, auth_matrix.analyze_auth_matrix(dst)


def _auth_files(files: dict[str, str]) -> dict:
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    res = auth_matrix.analyze_auth_matrix(root)
    td.cleanup()
    return res


def _grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 75:
        return "B"
    if score >= 55:
        return "C"
    return "D"


def _penalty(findings: list[dict]) -> int:
    total = 0
    for f in findings:
        w = SEV_W.get(f["severity"], 2)
        total += w if f.get("verdict") == "confirmed" else w // 2
    return total


def _endpoint(rows: list[dict], method: str, path: str) -> dict:
    for row in rows:
        if row.get("method") == method and row.get("full_path") == path:
            return row
    raise AssertionError(f"endpoint not found: {method} {path}")


class Sec004Tests(unittest.TestCase):
    def test_a1_builtin_eval_exec_pickle_only(self):
        td, res = _audit_tmp("sec004")
        self.addCleanup(td.cleanup)
        sec4 = [(f["file"], f["line"], f.get("func")) for f in res["findings"] if f["id"] == "SEC-004"]
        self.assertEqual(sec4, [
            ("app/main.py", 13, "a"),
            ("app/main.py", 18, "b"),
            ("app/main.py", 24, "c"),
        ])

    def test_a2_attribute_exec_eval_not_flagged(self):
        td, root = _copy_fx("sec004")
        self.addCleanup(td.cleanup)
        p = root / "app" / "main.py"
        p.write_text(p.read_text(encoding="utf-8") + "\n\ndef extra(self):\n    return self.session.exec('select 1')\n", encoding="utf-8")
        res = audit_engine.run_audit(root)
        sec4 = [(f["line"], f.get("func")) for f in res["findings"] if f["id"] == "SEC-004"]
        self.assertEqual(sec4, [(13, "a"), (18, "b"), (24, "c")])

    def test_a3_builtins_eval_is_flagged(self):
        td, root = _copy_fx("sec004")
        self.addCleanup(td.cleanup)
        p = root / "app" / "main.py"
        p.write_text(p.read_text(encoding="utf-8") + "\n\ndef bi(x):\n    return builtins.eval(x)\n", encoding="utf-8")
        res = audit_engine.run_audit(root)
        sec4 = [(f["line"], f.get("func")) for f in res["findings"] if f["id"] == "SEC-004"]
        self.assertEqual(sec4, [(13, "a"), (18, "b"), (24, "c"), (37, "bi")])

    def test_a4_test_locations_skipped_but_app_not(self):
        cases = {
            "tests/test_x.py": "tests/test_x.py",
            "test/test_x.py": "test/test_x.py",
            "app/test_thing.py": "app/test_thing.py",
            "app/conftest.py": "app/conftest.py",
        }
        body = (
            "import os, subprocess\n"
            "from fastapi.middleware.cors import CORSMiddleware\n"
            "def t(db):\n"
            '    os.getenv("JWT_SECRET", "weak-default")\n'
            "    db.execute(f\"select {1}\")\n"
            '    eval("1 + 1")\n'
            '    subprocess.run("ls", shell=True)\n'
            '    print("password", "x")\n'
            "def mount(app):\n"
            '    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True)\n'
        )
        for rel, label in cases.items():
            with self.subTest(location=label):
                res = _audit_files({rel: body})
                bad = [f for f in res["findings"] if f["id"] in {"SEC-002", "SEC-003", "SEC-004", "SEC-005", "SEC-006"}]
                self.assertEqual(bad, [])
                app_rel = "app/main_" + Path(rel).name
                res_app = _audit_files({app_rel: body})
                ids = {f["id"] for f in res_app["findings"]}
                self.assertTrue({"SEC-002", "SEC-003", "SEC-004", "SEC-005", "SEC-006"}.issubset(ids))

    def test_a5_sec001_test_skip_and_tools_dir_still_scanned(self):
        code = 'API_KEY = "FAKE-real-secret-0000"\n'
        res = _audit_files({
            "tests/test_secret.py": code,
            "tools/secret.py": code,
            "app/tools/secret.py": code,
            "app/settings.py": code,
        })
        sec1 = [f["file"] for f in res["findings"] if f["id"] == "SEC-001"]
        self.assertEqual(sec1, ["app/settings.py", "app/tools/secret.py"])

    def test_a6_fixture_sec004_total_and_score(self):
        td, res = _audit_tmp("sec004")
        self.addCleanup(td.cleanup)
        self.assertEqual(res["total"], 4)
        self.assertEqual(res["score"], 81)
        self.assertEqual(res["grade"], "B")

    def test_a6_samples_unchanged(self):
        mini = audit_engine.run_audit(REPO / "samples" / "mini-library")
        vuln = audit_engine.run_audit(REPO / "samples" / "vuln-demo")
        mini_sec4 = [f for f in mini["findings"] if f["id"] == "SEC-004"]
        self.assertEqual(len(mini_sec4), 1)
        self.assertEqual(vuln["total"], 41)
        self.assertEqual(vuln["score"], 0)
        self.assertEqual(vuln["grade"], "D")


class AuthMatrixTests(unittest.TestCase):
    def test_b1_public_and_level_reason(self):
        td, res = _auth_tmp("auth")
        self.addCleanup(td.cleanup)
        rows = res["endpoints"]
        for method, path in [("GET", "/accounts"), ("GET", "/accounts/{id}"), ("PATCH", "/accounts/{id}")]:
            row = _endpoint(rows, method, path)
            self.assertEqual(row["level"], "PUBLIC")
            self.assertIn("인증 의존성이 없습니다", row.get("level_reason", ""))
        warns = [(w.get("method"), w.get("full_path")) for w in res.get("warnings", [])]
        self.assertIn(("PATCH", "/accounts/{id}"), warns)

    def test_b2_auth_required_with_evidence(self):
        td, res = _auth_tmp("auth")
        self.addCleanup(td.cleanup)
        rows = res["endpoints"]
        for method, path in [("GET", "/me"), ("GET", "/keyed"), ("GET", "/checked"), ("GET", "/feed")]:
            row = _endpoint(rows, method, path)
            self.assertEqual(row["level"], "AUTH_REQUIRED")
            self.assertTrue(row.get("auth_evidence"))

    def test_b3_unverified_keeps_auth_deps(self):
        td, res = _auth_tmp("auth")
        self.addCleanup(td.cleanup)
        rows = res["endpoints"]
        for method, path in [("GET", "/optional"), ("GET", "/articles"), ("GET", "/session-user")]:
            row = _endpoint(rows, method, path)
            self.assertEqual(row["level"], "UNVERIFIED")
            self.assertTrue(row.get("auth_deps"))
            self.assertEqual(row.get("auth_evidence"), [])

    def test_b4_summary_and_warning(self):
        td, res = _auth_tmp("auth")
        self.addCleanup(td.cleanup)
        self.assertEqual(res["summary"], {
            "total": 11,
            "public": 4,
            "auth_required": 4,
            "rbac_or_owner": 0,
            "unverified": 3,
            "warnings": 1,
        })
        s = res["summary"]
        self.assertEqual(s["total"], s["public"] + s["auth_required"] + s["rbac_or_owner"] + s["unverified"])
        self.assertEqual([(w.get("method"), w.get("full_path")) for w in res.get("warnings", [])], [("PATCH", "/accounts/{id}")])

    def test_b5_sec014_only_for_evidenced_auth(self):
        td, res = _audit_tmp("auth")
        self.addCleanup(td.cleanup)
        self.assertEqual([f for f in res["findings"] if f["id"] == "SEC-014"], [])

        app2 = _audit_files({
            "app/main.py": (
                "from typing import Annotated\n"
                "from fastapi import Depends, FastAPI, HTTPException\n"
                "app = FastAPI()\n"
                "def get_current_user(token: str = ''):\n"
                "    if not token:\n"
                "        raise HTTPException(status_code=401)\n"
                "    return {'id': 1}\n"
                "@app.get('/items/{id}')\n"
                "def read_item(id: int, user: Annotated[dict, Depends(get_current_user)]):\n"
                "    return {'id': id}\n"
            ),
        })
        sec14 = [f for f in app2["findings"] if f["id"] == "SEC-014"]
        self.assertEqual(len(sec14), 1)
        self.assertIn("get_current_user", sec14[0]["title"])

    def test_b6_name_token_matching(self):
        res = _auth_files({
            "app/main.py": (
                "from fastapi import Depends, FastAPI\n"
                "app = FastAPI()\n"
                "def get_profile_by_username_from_path(username: str):\n    return username\n"
                "def get_session_user():\n    return {}\n"
                "def getCurrentUser():\n    return {}\n"
                "def get_user_from_header():\n    return {}\n"
                "def CurrentUser():\n    return {}\n"
                "@app.get('/p/{username}')\n"
                "def p(username: str, dep=Depends(get_profile_by_username_from_path)):\n    return {}\n"
                "@app.get('/s')\n"
                "def s(user=Depends(get_session_user)):\n    return {}\n"
                "@app.get('/c')\n"
                "def c(user=Depends(getCurrentUser)):\n    return {}\n"
                "@app.get('/h')\n"
                "def h(user=Depends(get_user_from_header)):\n    return {}\n"
                "@app.get('/cu')\n"
                "def cu(user=Depends(CurrentUser)):\n    return {}\n"
            )
        })
        rows = res["endpoints"]
        self.assertEqual(_endpoint(rows, "GET", "/p/{username}")["level"], "PUBLIC")
        for path in ["/s", "/c", "/h", "/cu"]:
            self.assertEqual(_endpoint(rows, "GET", path)["level"], "UNVERIFIED", path)

    def test_b7_router_level_dependencies(self):
        res = _auth_files({
            "app/deps.py": (
                "from fastapi import HTTPException\n"
                "def get_current_user(token: str = ''):\n"
                "    if not token:\n"
                "        raise HTTPException(status_code=401)\n"
                "    return {}\n"
                "def get_session_user():\n"
                "    return {}\n"
            ),
            "app/routers/secure.py": (
                "from fastapi import APIRouter\n"
                "router = APIRouter()\n"
                "@router.get('/a')\n"
                "def secured():\n"
                "    return {}\n"
            ),
            "app/routers/loose.py": (
                "from fastapi import APIRouter, Depends\n"
                "from app.deps import get_session_user\n"
                "router = APIRouter(dependencies=[Depends(get_session_user)])\n"
                "@router.get('/b')\n"
                "def loose():\n"
                "    return {}\n"
            ),
            "app/main.py": (
                "from fastapi import Depends, FastAPI\n"
                "from app.deps import get_current_user\n"
                "from app.routers import secure, loose\n"
                "app = FastAPI()\n"
                "app.include_router(secure.router, dependencies=[Depends(get_current_user)])\n"
                "app.include_router(loose.router)\n"
            ),
        })
        rows = res["endpoints"]
        self.assertEqual(_endpoint(rows, "GET", "/a")["level"], "AUTH_REQUIRED")
        self.assertEqual(_endpoint(rows, "GET", "/b")["level"], "UNVERIFIED")

    def test_b8_existing_auth_and_coverage_tests_pass(self):
        import subprocess, os
        env = os.environ.copy()
        cmd = [
            sys.executable, "-m", "unittest",
            "tests.test_auth_status_patterns",
            "tests.test_detect_coverage",
            "tests.test_detect_ui",
        ]
        p = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stdout + "\n" + p.stderr)

    def test_b9_existing_samples_unchanged(self):
        mini = auth_matrix.analyze_auth_matrix(REPO / "samples" / "mini-library")
        vuln = auth_matrix.analyze_auth_matrix(REPO / "samples" / "vuln-demo")
        self.assertEqual({k: mini["summary"][k] for k in ["public", "auth_required", "rbac_or_owner"]}, {"public": 5, "auth_required": 1, "rbac_or_owner": 0})
        self.assertEqual(mini["summary"].get("unverified"), 0)
        self.assertEqual({k: vuln["summary"][k] for k in ["public", "auth_required", "rbac_or_owner"]}, {"public": 36, "auth_required": 2, "rbac_or_owner": 2})
        self.assertEqual(vuln["summary"].get("unverified"), 0)


class CommandInjectionTests(unittest.TestCase):
    def test_c1_sec013_lines_and_severity(self):
        td, res = _audit_tmp("cmd")
        self.addCleanup(td.cleanup)
        sec13 = [(f["severity"], f["line"], f.get("func")) for f in res["findings"] if f["id"] == "SEC-013"]
        self.assertEqual(sec13, [
            ("CRITICAL", 18, "run1"),
            ("CRITICAL", 25, "run2"),
            ("CRITICAL", 31, "run3"),
            ("CRITICAL", 38, "run4"),
            ("CRITICAL", 45, "run5"),
            ("HIGH", 75, "dyn1"),
            ("HIGH", 81, "dyn2"),
            ("HIGH", 88, "dyn3"),
            ("HIGH", 94, "dyn4"),
        ])

    def test_c2_ok_lines_no_sec013(self):
        td, res = _audit_tmp("cmd")
        self.addCleanup(td.cleanup)
        sec13_lines = {f["line"] for f in res["findings"] if f["id"] == "SEC-013"}
        self.assertNotIn(51, sec13_lines)
        self.assertNotIn(58, sec13_lines)
        sec4 = [(f["id"], f["line"]) for f in res["findings"] if f["line"] == 51]
        self.assertIn(("SEC-004", 51), sec4)
        line58 = [f for f in res["findings"] if f["line"] == 58]
        self.assertEqual(line58, [])

    def test_c3_request_object_passthrough_not_tainted(self):
        res = _audit_files({
            "app/main.py": (
                "import subprocess\n"
                "from fastapi import FastAPI, Request\n"
                "app = FastAPI()\n"
                "def helper(req: Request):\n"
                "    return req.app\n"
                "@app.post('/x')\n"
                "async def x(request: Request):\n"
                "    helper(request)\n"
                "    _ = request.state\n"
                "    _ = request.app\n"
                "    subprocess.run(['ls'])\n"
                "    return {}\n"
            )
        })
        self.assertEqual([f for f in res["findings"] if f["id"] == "SEC-013"], [])

    def test_c4_samples_unchanged_and_cmd_score(self):
        mini = audit_engine.run_audit(REPO / "samples" / "mini-library")
        vuln = audit_engine.run_audit(REPO / "samples" / "vuln-demo")
        td, cmd = _audit_tmp("cmd")
        self.addCleanup(td.cleanup)
        self.assertEqual(len([f for f in mini["findings"] if f["id"] == "SEC-013"]), 0)
        self.assertEqual(len([f for f in vuln["findings"] if f["id"] == "SEC-013"]), 2)
        self.assertEqual(cmd["total"], 10)
        self.assertEqual(cmd["score"], 20)
        self.assertEqual(cmd["grade"], "D")


class RuleErrorAndScoreTests(unittest.TestCase):
    def test_e1_rule_errors_empty_and_keys_present(self):
        mini = audit_engine.run_audit(REPO / "samples" / "mini-library")
        vuln = audit_engine.run_audit(REPO / "samples" / "vuln-demo")
        for res in (mini, vuln):
            self.assertEqual(res["rule_errors"], [])
            for key in ["score", "grade", "total", "by_severity", "by_category", "findings", "by_lesson", "suspected", "score_detail", "rule_errors"]:
                self.assertIn(key, res)

    def test_e2_rule_exception_recorded_other_rules_continue(self):
        real = audit_rules_kisa._rule_command

        def boom(ctx):
            raise TypeError("boom")
        with mock.patch.object(audit_rules_kisa, "RULES", (boom, audit_rules_kisa._rule_sql)):
            res = _audit_files({
                "app/a.py": (
                    "from fastapi import FastAPI\n"
                    "from sqlalchemy import text\n"
                    "app = FastAPI()\n"
                    "@app.get('/x')\n"
                    "def x(name: str, db=None):\n"
                    "    return db.execute(text(f\"select * from t where n='{name}'\")).all()\n"
                )
            })
        self.assertEqual(len(res["rule_errors"]), 1)
        err = res["rule_errors"][0]
        self.assertEqual(err["rule"], "boom")
        self.assertEqual(err["stage"], "kisa")
        self.assertGreaterEqual(err["count"], 1)
        self.assertEqual(err["first_file"], "app/a.py")
        self.assertIn("TypeError", err["error"])
        self.assertTrue(any(f["id"] == "SEC-003" for f in res["findings"]))

    def test_e3_run_rules_exception_preserves_partial_and_no_warnings(self):
        with mock.patch("audit_rules_kisa.run_rules", side_effect=RuntimeError("kisa boom")):
            res = _audit_files({"app/a.py": "from fastapi import FastAPI\napp=FastAPI()\n"})
        self.assertNotIn("warnings", res)
        self.assertEqual(len(res["rule_errors"]), 1)
        self.assertEqual(res["rule_errors"][0]["rule"], "kisa 단계")
        self.assertEqual(res["rule_errors"][0]["stage"], "kisa")

    def test_e4_race_callgraph_ini_recorded(self):
        with mock.patch("audit_rules_race._rule_duplicate_add", side_effect=ValueError("race fail")):
            res = _audit_files({"app/a.py": "def f():\n    x=1\n    return x\n"})
        self.assertTrue(any(e["rule"] in ("TOC-001", "TOC-002") and e["stage"] == "race" and e["count"] >= 1 for e in res["rule_errors"]))

        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        (root / "app").mkdir()
        (root / "app" / "a.py").write_text("def a(db):\n    db.add(1)\n", encoding="utf-8")
        import testmap_engine
        with mock.patch.object(testmap_engine, "_Analyzer", side_effect=RuntimeError("graph fail")):
            res2 = audit_engine.run_audit(root)
        td.cleanup()
        self.assertTrue(any(e["rule"] == "DB-003" and e["stage"] == "engine" for e in res2["rule_errors"]))

        with mock.patch("audit_engine._is_placeholder_secret", side_effect=RuntimeError("ini fail")):
            res3 = _audit_files({"alembic.ini": "[alembic]\nsqlalchemy.url = postgresql://u:FAKE-pw-1234@db.internal/prod\n"})
        self.assertTrue(any(e["rule"] == "SEC-001" and e["first_file"] == "alembic.ini" for e in res3["rule_errors"]))

    def test_e5_error_truncation_and_cap(self):
        long_msg = "X" * 300 + " /Users/secret/path traceback"
        def boom(ctx):
            raise RuntimeError(long_msg)
        rules = tuple(boom for _ in range(35))
        with mock.patch.object(audit_rules_kisa, "RULES", rules):
            res = _audit_files({"app/a.py": "def f():\n    return 1\n"})
        self.assertLessEqual(len(res["rule_errors"]), 30)
        for e in res["rule_errors"]:
            self.assertLessEqual(len(e["error"]), 160)
            self.assertNotIn("Traceback", e["error"])

    def test_e6_existing_keys_still_present(self):
        res = audit_engine.run_audit(REPO / "samples" / "mini-library")
        expected = {"score", "grade", "total", "by_severity", "by_category", "findings", "by_lesson", "suspected"}
        self.assertTrue(expected.issubset(set(res.keys())))
        self.assertIn("score_detail", res)
        self.assertIn("rule_errors", res)

    def test_f1_score_detail_invariants(self):
        mini = audit_engine.run_audit(REPO / "samples" / "mini-library")
        vuln = audit_engine.run_audit(REPO / "samples" / "vuln-demo")
        for res, penalty, raw, floored, score in [
            (mini, 91, 9, False, 9),
            (vuln, 240, -140, True, 0),
        ]:
            sd = res["score_detail"]
            self.assertEqual(sd["max_score"], 100)
            self.assertEqual(sd["penalty"], penalty)
            self.assertEqual(sd["raw_score"], raw)
            self.assertEqual(sd["floored"], floored)
            self.assertEqual(res["score"], score)
            self.assertEqual(sum(r["points"] for r in sd["rows"]), sd["penalty"])
            self.assertEqual(res["score"], max(0, sd["raw_score"]))
            rows = {r["severity"]: r for r in sd["rows"]}
            self.assertEqual(set(rows.keys()), {"CRITICAL", "HIGH", "MEDIUM", "LOW"})
            for sev, row in rows.items():
                w = SEV_W[sev]
                self.assertEqual(row["weight"], w)
                self.assertEqual(row["points"], row["confirmed"] * w + row["suspected"] * (w // 2))

    def test_f2_scores_unchanged_and_grade_boundaries(self):
        mini = audit_engine.run_audit(REPO / "samples" / "mini-library")
        vuln = audit_engine.run_audit(REPO / "samples" / "vuln-demo")
        self.assertEqual((mini["score"], mini["grade"]), (9, "D"))
        self.assertEqual((vuln["score"], vuln["grade"]), (0, "D"))
        # grade_for uses same source as grade_bands
        gf = audit_engine.grade_for
        self.assertEqual(gf(100), "A")
        self.assertEqual(gf(90), "A")
        self.assertEqual(gf(89), "B")
        self.assertEqual(gf(75), "B")
        self.assertEqual(gf(74), "C")
        self.assertEqual(gf(55), "C")
        self.assertEqual(gf(54), "D")
        self.assertEqual(gf(0), "D")
        bands = audit_engine.GRADE_BANDS
        self.assertEqual([b["min"] for b in bands], [90, 75, 55, 0])


class LogAlertIpSplitTests(unittest.TestCase):
    AUTH_LINE = 'INFO:     {ip}:5000 - "POST /auth/token HTTP/1.1" 401 Unauthorized'
    SCAN_LINE = 'INFO:     {ip}:5001 - "GET /.env HTTP/1.1" 404 Not Found'
    MISS_LINE = 'INFO:     {ip}:5002 - "GET /missing-{n} HTTP/1.1" 404 Not Found'
    SSH_LINE = "Failed password for root from {ip} port 22 ssh2"

    @staticmethod
    def _run(lines):
        eng = logclean.LogCleanerEngine(stream_mode=False)
        with contextlib.redirect_stdout(io.StringIO()):
            eng.feed_text("".join(lines))
            eng.finish()
        return eng

    @staticmethod
    def _old_signature(ev):
        # origin/main:devtools/logclean.py 의 signature (수정 전)
        norm_title = re.sub(r"\b\d+\b", "<N>", ev.title)[:140]
        return f"{ev.category}|{ev.location}|{norm_title}"

    def _sec_events(self, eng, marker):
        return [e for e in eng.events_by_sig.values() if e.severity == "SEC" and marker in e.title]

    def test_d1_two_ips_401_burst_split(self):
        lines = []
        for ip in ("10.0.0.1", "10.0.0.2"):
            lines.extend((self.AUTH_LINE.format(ip=ip) + "\n") for _ in range(4))
        eng = self._run(lines)
        evs = self._sec_events(eng, "401 인증 실패 급증")
        self.assertEqual(len(evs), 2)
        ips = sorted(e.source_ip for e in evs)
        self.assertEqual(ips, ["10.0.0.1", "10.0.0.2"])
        for ev in evs:
            self.assertEqual(ev.count, 1)
            self.assertIn(ev.source_ip, ev.title)

    def test_d2_same_ip_burst_merged(self):
        eng = logclean.LogCleanerEngine(stream_mode=False)
        with contextlib.redirect_stdout(io.StringIO()):
            for i in range(4):
                eng._now = lambda i=i: float(i)
                eng.feed_line(self.AUTH_LINE.format(ip="10.0.0.1"))
            for i in range(4):
                eng._now = lambda i=i: 100.0 + i
                eng.feed_line(self.AUTH_LINE.format(ip="10.0.0.1"))
            eng.finish()
        evs = self._sec_events(eng, "401 인증 실패 급증")
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].source_ip, "10.0.0.1")
        self.assertEqual(evs[0].count, 2)

    def test_d3_scan_404_ssh_split_by_ip(self):
        lines = []
        for ip in ("10.0.0.1", "10.0.0.2"):
            lines.append(self.SCAN_LINE.format(ip=ip) + "\n")
        for ip in ("10.0.0.1", "10.0.0.2"):
            lines.extend((self.MISS_LINE.format(ip=ip, n=i) + "\n") for i in range(12))
        for ip in ("10.0.0.1", "10.0.0.2"):
            lines.append(self.SSH_LINE.format(ip=ip) + "\n")
        eng = self._run(lines)

        scan = self._sec_events(eng, "민감 경로/공격 스캔 의심")
        self.assertEqual(len(scan), 2)
        self.assertEqual(sorted(e.source_ip for e in scan), ["10.0.0.1", "10.0.0.2"])

        bursts = self._sec_events(eng, "404 Not Found 급증")
        self.assertEqual(len(bursts), 2)
        self.assertEqual(sorted(e.source_ip for e in bursts), ["10.0.0.1", "10.0.0.2"])

        ssh = [e for e in eng.events_by_sig.values() if e.category == "LINUX" and "SSH 로그인 실패" in e.title]
        self.assertEqual(len(ssh), 2)
        self.assertEqual(sorted(e.source_ip for e in ssh), ["10.0.0.1", "10.0.0.2"])

    def test_d4_old_signature_unchanged_for_events_without_source_ip(self):
        text = (
            'Traceback (most recent call last):\n'
            '  File "/proj/app/main.py", line 3, in boom\n'
            '    raise RuntimeError("x")\n'
            'RuntimeError: x\n'
            'ERROR:    something broke badly\n'
            'INFO:     10.0.0.1:5000 - "POST /auth/token HTTP/1.1" 401 Unauthorized\n'
        )
        eng = self._run([text])
        no_ip = [e for e in eng.events_by_sig.values() if not e.source_ip]
        self.assertGreaterEqual(len(no_ip), 3)
        for ev in no_ip:
            self.assertEqual(ev.signature(), self._old_signature(ev))

    def test_d5_to_dict_has_source_ip_and_json_line_readable(self):
        eng = self._run([(self.AUTH_LINE.format(ip="10.0.0.1") + "\n") for _ in range(4)])
        ev = self._sec_events(eng, "401 인증 실패 급증")[0]
        d = ev.to_dict()
        self.assertIn("source_ip", d)
        self.assertEqual(d["source_ip"], "10.0.0.1")
        for key in ["severity", "category", "title", "count", "masked", "extra_lines"]:
            self.assertIn(key, d)
        line = json.dumps(d, ensure_ascii=False)
        parsed = json.loads(line)
        self.assertEqual(parsed["source_ip"], "10.0.0.1")

    def test_d6_live_bridge_fixtures_have_no_ip_burst_alerts(self):
        fx = REPO / "tests" / "fixtures" / "live_bridge"
        for name in ("legacy_text.log", "json_posix.log", "json_windows.log"):
            text = (fx / name).read_text(encoding="utf-8")
            self.assertNotIn("10.0.0.1", text)
            self.assertNotIn("10.0.0.2", text)
            eng = self._run([text])
            sec = [e for e in eng.events_by_sig.values() if e.severity == "SEC"]
            # 같은 종류 경보가 서로 다른 실제 IP로 2개 생기면 안 됨
            by_kind = {}
            for e in sec:
                kind = "scan" if "스캔 의심" in e.title else ("401" if "401 인증 실패 급증" in e.title else ("404" if "404 Not Found 급증" in e.title else e.title))
                by_kind.setdefault(kind, set()).add(e.source_ip)
            for kind, ips in by_kind.items():
                self.assertLessEqual(len(ips), 1, (name, kind, ips))


class SecurityFixRegressionTests(unittest.TestCase):
    def test_rule_error_hides_unix_and_windows_absolute_paths(self):
        def boom_unix(ctx):
            raise PermissionError("[Errno 13] Permission denied: '/Users/alice/private/alembic.ini'")

        def boom_win(ctx):
            raise PermissionError(r"[Errno 13] Permission denied: 'C:\Users\alice\private\alembic.ini'")

        with mock.patch.object(audit_rules_kisa, "RULES", (boom_unix,)):
            unix = _audit_files({"app/a.py": "def f():\n    return 1\n"})
        self.assertEqual(unix["rule_errors"][0]["error"], "PermissionError: [Errno 13] Permission denied: '<경로>'")
        self.assertNotIn("/Users/alice", unix["rule_errors"][0]["error"])
        self.assertNotIn("alembic.ini", unix["rule_errors"][0]["error"])

        with mock.patch.object(audit_rules_kisa, "RULES", (boom_win,)):
            win = _audit_files({"app/a.py": "def f():\n    return 1\n"})
        self.assertEqual(win["rule_errors"][0]["error"], "PermissionError: [Errno 13] Permission denied: '<경로>'")
        self.assertNotIn(r"C:\Users", win["rule_errors"][0]["error"])
        self.assertNotIn("alice", win["rule_errors"][0]["error"])

        direct = audit_rules_kisa._rule_fail(
            "SEC-001", "kisa", "alembic.ini",
            PermissionError("[Errno 13] Permission denied: '/Users/alice/private/alembic.ini'\nsecond line /tmp/secret"),
        )
        self.assertEqual(direct["error"], "PermissionError: [Errno 13] Permission denied: '<경로>'")
        self.assertNotIn("second line", direct["error"])
        self.assertEqual(
            audit_engine._format_rule_error(PermissionError(r"denied C:\Users\alice\secret.ini")),
            "PermissionError: denied <경로>",
        )

    def test_rule_fail_truncates_error_to_160(self):
        rec = audit_rules_kisa._rule_fail("SEC-013", "kisa", "app/a.py", RuntimeError("Y" * 400))
        self.assertEqual(rec["error"], "RuntimeError: " + "Y" * 146)
        self.assertEqual(len(rec["error"]), 160)

    def test_json_log_control_chars_in_ip_stay_out_of_source_ip_and_signature(self):
        bad = "10.0.0.1\nEVIL\x1b[31m"
        lines = [
            json.dumps({
                "level": "INFO",
                "method": "POST",
                "path": "/auth/token",
                "status": 401,
                "client_ip": bad,
            }) + "\n"
            for _ in range(4)
        ]
        eng = LogAlertIpSplitTests._run(lines)
        evs = [e for e in eng.events_by_sig.values() if e.severity == "SEC" and "401 인증 실패 급증" in e.title]
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].source_ip, "")
        self.assertEqual(evs[0].signature(), LogAlertIpSplitTests._old_signature(evs[0]))
        self.assertNotIn("EVIL", evs[0].signature())
        self.assertNotIn("\n", evs[0].signature())
        self.assertNotIn("\x1b", evs[0].signature())
        self.assertNotIn("EVIL", evs[0].title)
        self.assertNotIn("\x1b", evs[0].title)
        for extra in evs[0].extra_lines:
            self.assertNotIn("EVIL", extra)
            self.assertNotIn("\n", extra)
            self.assertNotIn("\x1b", extra)

        clean = [
            json.dumps({
                "level": "INFO",
                "method": "POST",
                "path": "/auth/token",
                "status": 401,
                "client_ip": "10.0.0.1",
            }) + "\n"
            for _ in range(4)
        ]
        ok = LogAlertIpSplitTests._run(clean)
        good = [e for e in ok.events_by_sig.values() if e.severity == "SEC" and "401 인증 실패 급증" in e.title]
        self.assertEqual(len(good), 1)
        self.assertEqual(good[0].source_ip, "10.0.0.1")
        self.assertTrue(good[0].signature().endswith("|10.0.0.1"))

        missing = [
            json.dumps({
                "level": "INFO",
                "method": "GET",
                "path": "/missing",
                "status": 404,
            }) + "\n"
            for _ in range(4)
        ]
        bare = LogAlertIpSplitTests._run(missing)
        no_ip = [e for e in bare.events_by_sig.values() if not e.source_ip]
        self.assertGreaterEqual(len(no_ip), 1)
        for ev in no_ip:
            self.assertEqual(ev.signature(), LogAlertIpSplitTests._old_signature(ev))
