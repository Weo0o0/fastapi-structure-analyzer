"""종합 보고서의 분류와 제외 결과가 두 서버, 화면, 내려받기에서 일치하는지 확인합니다."""
from __future__ import annotations

import hashlib
import html
import http.client
import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from studio_servers import HAS_FASTAPI, REPO, SKIP_FASTAPI, server_builders
from test_frontend_scan import _http_json, _raw_http
from frontend_loader import load_frontend, render_page
import comprehensive_report as report

SAMPLE = REPO / "samples/mini-library"
API = "/api/comprehensive_report"
APP = {"kind": "dir", "path": "app"}
ROUTE = {"method": "GET", "full_path": "/books", "file": "app/books.py", "line": 12}
CONTRACT = dict(ROUTE, line=24, status_codes=[{"code": 200}, {"code": 404}])
STOP = "테스트 분석 중 오류로 중단했습니다(FAKE-detail)"


def rows(data, key):
    return next(s["rows"] for s in data["document"] if s["id"] == key)


def statuses(data):
    return {s["id"]: s["status"] for s in data["sources"]}


def endpoint(path="/books", codes=(), covered=True):
    return {"id": "GET " + path, "method": "GET", "path": path,
            "status_asserts": list(codes), "covered": covered}


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ports = cls.start_servers(SAMPLE, cls.addClassCleanup)
        cls.audit = report.audit_engine.run_audit(SAMPLE)
        cls.findings = {f["id"]: f for f in cls.audit["findings"]}

    @staticmethod
    def start_servers(root, cleanup):
        ports = {}
        for name, build in server_builders():
            server = build(root, 0)
            cleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cleanup(server.shutdown)
            ports[name] = server.server_address[1]
        return ports

    def request(self, payload=None, path=API, expected=200):
        results = []
        for name, port in self.ports.items():
            status, data = _http_json(port, "GET" if payload is None else "POST", path, payload)
            self.assertEqual(status, expected, (name, path))
            results.append(data)
        self.assertEqual(results[0], results[-1])
        return results[0]

    def engines(self, findings=(), endpoints=()):
        self.project = {"models": [], "endpoints": [dict(ROUTE, full_path=e["path"]) for e in endpoints]}
        self.migrations = {"initialized": True, "revisions": [], "drift": {
            "unmigrated_tables": [], "unmigrated_columns": [], "orphan_tables": [], "orphan_columns": []}}
        self.auth = {"warnings": [], "endpoints": []}
        self.detect = {"signals": [], "endpoints": []}
        self.tests = {"endpoints": list(endpoints), "tests": []}
        self.contracts = {"contracts": [CONTRACT]}
        self.diagnosis = dict(self.audit, findings=list(findings))
        self.mocks = {}
        for key, target, result in (
            ("scan", "codemap.scan_project", self.project),
            ("audit", "audit_engine.run_audit", self.diagnosis),
            ("alembic", "alembic_tracker.track_alembic", self.migrations),
            ("auth", "auth_matrix.analyze_auth_matrix", self.auth),
            ("detect", "detect_coverage.analyze_detect_coverage", self.detect),
            ("testmap", "testmap_engine.analyze_test_map", self.tests),
            ("contracts", "contract_engine.analyze_contracts_and_pipeline", self.contracts),
        ):
            self.mocks[key] = self.enterContext(patch(target, return_value=result))

    def build(self, *items):
        data = report.build_comprehensive_report(SAMPLE, list(items))
        self.assertNotIn("failed", statuses(data).values(), data["sources"])
        return data

    def test_r01_current_confirmed_and_alembic(self):
        self.engines([self.findings["SEC-008"], self.findings["SEC-001"]])
        self.project["models"] = [dict(tablename="books", file="model.py", line=5)]
        self.migrations["revisions"] = [
            dict(file="rev.py", operations=[dict(table="old", line=2), dict(table="old", line=9)])]
        self.migrations["drift"].update(
            unmigrated_tables=[dict(table="new", file="a.py", line=1)],
            unmigrated_columns=[dict(table="new", column="id", file="a.py", line=2)],
            orphan_tables=[dict(table="old")], orphan_columns=[dict(table="books", column="price")])
        current = rows(self.build(), "current")
        self.assertEqual([r[3] for r in current[:2]], ["CRITICAL", "HIGH"])
        self.assertEqual([r[1:3] for r in current[2:]], [
            ["마이그레이션에 없는 테이블: new", "a.py:1"], ["마이그레이션에 없는 컬럼: new.id", "a.py:2"],
            ["모델에 없는 컬럼: books.price", "model.py:5"], ["모델에 없는 테이블: old", "rev.py:9"]])
        self.migrations["initialized"] = False
        data = self.build()
        self.assertEqual(len(rows(data, "current")), 2)
        self.assertIn(["Alembic", "해당 없음", "해당 없음"], rows(data, "sources"))

    def test_r02_potential_audit_findings(self):
        self.engines([self.findings["SEC-003"], self.findings["DES-003"], self.findings["DB-002"],
                      dict(self.findings["SEC-005"], severity="MEDIUM")])
        potential = rows(self.build(), "potential")
        self.assertCountEqual([r[1].split()[0] for r in potential], ["SEC-003", "DES-003", "DB-002", "SEC-005"])
        self.assertEqual([r[3] for r in potential], ["CRITICAL", "MEDIUM", "LOW", "LOW"])

    def test_r03_untested_endpoints(self):
        self.engines(endpoints=[endpoint(), endpoint("/other", covered=False)])
        self.project["endpoints"][1].update(file="other.py", line=42)
        self.assertEqual([r[1:3] for r in rows(self.build(), "potential")],
                         [["GET /other — 테스트 없음", "other.py:42"]])
        self.mocks["testmap"].assert_called_once_with(SAMPLE, self.project)

    def test_r04_auth_gaps(self):
        self.engines([dict(self.findings["SEC-003"], id="SEC-014", title="인가")])
        self.auth.update(warnings=[dict(ROUTE, method="POST")], endpoints=[
            dict(ROUTE, level="PUBLIC"), dict(ROUTE, full_path="/x", level="UNVERIFIED")])
        data = self.build()
        self.assertEqual([r[1] for r in rows(data, "gap")], ["SEC-014 인가", "POST /books — 인증 없는 쓰기 API"])
        self.assertEqual([r[1] for r in rows(data, "potential")], ["GET /x — 인증 확인 필요"])

    def test_r05_detection_gaps(self):
        self.engines()
        ids = ["log", "auth", "exception", "rate"]
        self.detect["signals"] = [dict(id=k, title=k) for k in ids]
        ep = dict(ROUTE, gaps=ids, **{k: dict(status_label="없음", required=True) for k in ids})
        self.detect["endpoints"] = [ep, dict(ep, full_path="/other", gaps=["auth", "rate"],
                                             auth={"status": "NA"}, rate={"required": False})]
        self.assertCountEqual([r[1] for r in rows(self.build(), "gap")], [f"GET /books — {k} (없음)" for k in ids])

    def test_r06_contract_status_difference(self):
        self.engines(endpoints=[endpoint(codes=[200, 403, 418])])
        self.assertEqual(rows(self.build(), "gap"), [[
            "1", "GET /books — 테스트와 계약서의 차이: 테스트 단언 403, 418 (계약서 상태코드 200, 404)",
            "app/books.py:24", "-", "API 계약서",
            "계약서와 다른 상태코드가 나오면 호출하는 쪽이 성공과 실패를 잘못 처리할 수 있습니다."]])

    def test_r06a_contract_status_no_difference(self):
        self.engines(endpoints=[endpoint(codes=[200]), endpoint("/other", [418])])
        self.contracts["contracts"].append(dict(CONTRACT, method="POST", full_path="/other"))
        for codes in ([200], []):
            self.tests["endpoints"][0]["status_asserts"] = codes
            data = self.build()
            self.assertEqual(rows(data, "gap"), [])
            self.assertIn(["API 계약서 상태코드 불일치", "완료", "완료"], rows(data, "sources"))

    def test_r06b_contract_status_path_parameters(self):
        path = "/books/{book_id}"
        a, b = "/books/{id}", "/books/{name:path}"
        self.engines()
        self.contracts["contracts"] = [dict(CONTRACT, full_path=path)]
        for paths, expected in [([a], 401), ([b], 401), ([a, path], 402), ([a, b], None), (["/books/1"], None)]:
            with self.subTest(paths=paths):
                self.project["endpoints"] = [dict(ROUTE, full_path=p) for p in paths]
                self.tests["endpoints"] = [endpoint(p, [401 + i]) for i, p in enumerate(paths)]
                gaps = rows(self.build(), "gap")
                self.assertEqual(len(gaps), int(expected is not None))
                if expected:
                    self.assertIn(f"GET {path} — 테스트와 계약서의 차이: 테스트 단언 {expected} (", gaps[0][1])

    def test_r06c_contract_status_engine_failure(self):
        self.engines(endpoints=[endpoint(codes=[418]), endpoint("/other", covered=False)])
        for key, result in [("contracts", {"error": "실패"}), ("testmap", {"error": "실패"}),
                            ("testmap", dict(self.tests, warnings=[STOP])),
                            ("contracts", {"contracts": [dict(CONTRACT, status_codes=[{"code": True}])]})]:
            with self.subTest(key=key, result=result):
                self.mocks[key].side_effect = [result] * len(self.ports)
                data = self.request({"items": []})
                self.mocks[key].side_effect = None
                self.assertEqual(rows(data, "gap"), [])
                self.assertEqual(statuses(data)["contracts"], "failed")
                self.assertEqual(dict(rows(data, "summary"))["허점"], "0건 (일부 분석하지 못함)")
                self.assertEqual(len(rows(data, "potential")), int(key == "contracts"))

    def test_r06d_contract_status_exclusion(self):
        self.engines(endpoints=[endpoint(codes=[403, 418])])
        self.tests["tests"] = [
            dict(file="tests/a.py", calls=[dict(file="helper.py", endpoint="GET /books", status_asserts=[403, 418])]),
            dict(file="tests/b.py", calls=[dict(file="tests/b.py", endpoint="GET /books", status_asserts=[418])])]
        for kind, path, expected in [("dir", "app", ""), ("file", "app/books.py", ""), ("dir", "tests", ""),
                                     ("file", "tests/a.py", "418"), ("file", "helper.py", "418"),
                                     ("file", "tests/b.py", "403, 418")]:
            with self.subTest(path=path):
                data = self.build(dict(kind=kind, path=path))
                gaps = rows(data, "gap")
                self.assertEqual(len(gaps), int(bool(expected)))
                self.assertEqual(data["markdown"].count("테스트 단언"), len(gaps))
                if expected:
                    self.assertIn(f"테스트 단언 {expected} (", gaps[0][1])
                    self.assertIn(gaps[0][1], data["markdown"])

    def test_r07_priority_and_duplicates(self):
        design = dict(self.findings["DES-001"], verdict="confirmed")
        self.engines([design, design, dict(self.findings["SEC-003"], id="SEC-014")],
                     [endpoint(covered=False)])
        self.auth["warnings"] = [ROUTE, ROUTE]
        self.detect.update(signals=[dict(id="log", title="기록")],
                           endpoints=[dict(ROUTE, gaps=["log"], log=dict(status_label="없음"))])
        data = self.build()
        self.assertEqual([r[4] for r in rows(data, "current")], ["코드 진단"])
        self.assertEqual([r[4] for r in rows(data, "potential")], ["테스트 지도"])
        self.assertEqual([r[4] for r in rows(data, "gap")], ["코드 진단", "인증·인가", "탐지 사각지대"])

    def test_r08_risk_sentences(self):
        f = self.findings["SEC-001"]
        self.engines([dict(f, line=1, risk="첫\n  설명", what="다음"), dict(f, line=2, risk=" ", what="다음"),
                      dict(f, line=3, risk="", what=""), dict(f, line=4, id="OTHER", risk="", what="")],
                     [endpoint(covered=False)])
        self.detect.update(signals=[dict(id="log", title="기록", why="기록\r\n 필요")],
                           endpoints=[dict(ROUTE, gaps=["log"], log=dict(status_label="없음"))])
        data = self.build()
        self.assertEqual([r[-1] for r in rows(data, "current")], [
            "첫 설명", "다음", report.rule_catalog.KISA_WHAT["SEC-001"],
            "확인된 높은 위험의 문제로, 운영 중 데이터 유출이나 서비스 장애로 이어질 수 있습니다."])
        self.assertEqual(rows(data, "gap")[0][-1], "기록 필요")
        self.assertEqual(rows(data, "potential")[0][-1],
                         "테스트가 없으면 코드를 바꾼 뒤 발생한 오류나 권한 문제를 배포 전에 발견하기 어렵습니다.")
        for section in data["document"][2:]:
            for row in section["rows"]:
                self.assertEqual(row[-1].splitlines(), [row[-1]])

    def test_r09_summary_and_sample_counts(self):
        data = self.build()
        commit = report.diagnosis_report.read_git_commit(SAMPLE)
        self.assertEqual(data["summary"], {
            "project": "mini-library", "commit": commit, "score": 9, "grade": "D",
            "counts": {"current": 4, "potential": 7, "gap": 20}, "excluded_count": 0})
        self.assertEqual(dict(rows(data, "summary")), {
            "프로젝트": "mini-library", "커밋": commit or "(알 수 없음)", "안전 점수": "9 / 100 (D)",
            "지금 문제": "4건", "잠재적 문제": "7건", "허점": "20건", "제외된 파일·폴더": "0개"})
        with tempfile.TemporaryDirectory() as tmp:
            empty = report.build_comprehensive_report(Path(tmp), [])
            self.assertIsNone(empty["summary"]["commit"])
            self.assertEqual(dict(rows(empty, "summary"))["커밋"], "(알 수 없음)")

    def test_r10_empty_exclusion_keeps_score(self):
        audit = self.request(path="/api/audit")
        summary = self.request({"items": []})["summary"]
        self.assertEqual((summary["score"], summary["grade"]), (audit["score"], audit["grade"]))

    def test_r11_file_and_directory_exclusion(self):
        self.engines([dict(self.findings["SEC-001"], file=p) for p in (".env", "old/x.py", "older/x.py")],
                     [endpoint(covered=False)])
        self.migrations["drift"]["unmigrated_tables"] = [dict(ROUTE, table="books")]
        self.auth["warnings"] = [ROUTE]
        self.detect.update(signals=[dict(id="log", title="기록")],
                           endpoints=[dict(ROUTE, gaps=["log"], log=dict(status_label="없음"))])
        self.assertEqual(self.build()["summary"]["counts"], {"current": 4, "potential": 1, "gap": 2})
        for item in (APP, dict(kind="file", path=ROUTE["file"])):
            data = self.build(item, dict(kind="dir", path="old"), dict(kind="file", path=".env"))
            self.assertEqual(data["summary"]["counts"], {"current": 1, "potential": 0, "gap": 0})
            self.assertEqual(rows(data, "current")[0][0], "1")
            self.assertIn("older/x.py:", data["markdown"])
            self.assertNotRegex(data["markdown"], r"old/|\.env|app/books")
            self.assertEqual(data["summary"]["excluded_count"], 3)
            self.assertIn("3개 (파일 1개, 폴더 2개)" if item == APP else "3개 (파일 2개, 폴더 1개)", data["markdown"])

    def test_r12_excluded_score_matches_existing(self):
        audit = self.request({"items": [APP], "views": ["audit"]}, "/api/exclusions")["audit"]
        summary = self.request({"items": [APP]})["summary"]
        self.assertEqual((audit["score"], audit["grade"]), (76, "B"))
        self.assertEqual((summary["score"], summary["grade"]), (audit["score"], audit["grade"]))

    def test_r13_engine_failures_are_isolated(self):
        self.engines([self.findings["SEC-001"]], [endpoint(covered=False)])
        self.auth["warnings"] = [ROUTE]
        self.migrations["drift"]["orphan_columns"] = [dict(table="books", column="id")]
        self.migrations["revisions"] = [dict(file="rev.py", operations=[dict(table="books", line=4)])]
        self.project["models"] = [dict(tablename="books", file="model.py", line=8)]
        baseline = statuses(self.build())
        for key, engine in self.mocks.items():
            with self.subTest(key=key):
                engine.side_effect = ValueError("FAKE-detail")
                data = self.request({"items": []})
                engine.side_effect = None
                expected = baseline.copy()
                if key in ("scan", "testmap"):
                    expected.update(testmap="failed", contracts="failed")
                else:
                    expected[key] = "failed"
                if key == "scan":
                    expected["alembic"] = "partial"
                    self.assertIn("rev.py:4", data["markdown"])
                self.assertEqual(statuses(data), expected)
                self.assertIn("분석하지 못함", data["markdown"])
                self.assertNotIn("FAKE-detail", json.dumps(data))
                self.assertEqual(data["summary"]["counts"], {
                    "current": 1 if key in ("audit", "alembic") else 2,
                    "potential": int(key not in ("scan", "testmap")), "gap": int(key != "auth")})
        self.diagnosis["rule_errors"] = ["FAKE-detail"]
        self.tests["warnings"] = [STOP]
        self.auth["error"] = "FAKE-detail"
        data = self.request({"items": []})
        self.assertEqual(statuses(data), dict(baseline, audit="partial", auth="failed",
                                              testmap="failed", contracts="failed"))
        self.assertIn("일부 진단 규칙 1건", data["markdown"])
        self.assertEqual(len(rows(data, "current")), 2)
        self.assertNotIn("FAKE-detail", json.dumps(data))

    def test_r14_markdown_and_download_consistency(self):
        data = self.request({"items": [], "format": "json"})
        lines = data["markdown"].splitlines()
        self.assertEqual([line[3:] for line in lines if line.startswith("## ")],
                         [s["title"] for s in data["document"]])
        expected = []
        for section in data["document"]:
            for message in section["messages"]:
                self.assertIn(message, lines)
            if section["rows"]:
                columns = section["columns"]
                for row in [columns, ["---"] * len(columns), *section["rows"]]:
                    cells = [re.sub(r"([\\|\[\]`])", r"\\\1", html.escape(cell, quote=False)) for cell in row]
                    expected.append("| " + " | ".join(cells) + " |")
        self.assertEqual([line for line in lines if line.startswith("|")], expected)
        for port in self.ports.values():
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            self.addCleanup(conn.close)
            conn.request("POST", API, b'{"items":[],"format":"md"}', {"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), data["markdown"].encode())
            self.assertEqual(response.getheader("Content-Type"), "text/markdown; charset=utf-8")
            self.assertEqual(response.getheader("Content-Disposition"), 'attachment; filename="comprehensive-report.md"')
            self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
            self.assertEqual(response.getheader("Cache-Control"), "no-store")

    def test_r15_markdown_escaping_and_masking(self):
        title = "a|b\\c\r\n<img>&\u2028[x](url) ![y](url) `z`"
        self.engines([dict(self.findings["SEC-001"], title=title, risk='password="FAKE-private"',
                           snippet="FAKE-snippet")])
        data = self.build()
        self.assertNotIn("FAKE-", json.dumps(data))
        self.assertIn("[MASKED]", rows(data, "current")[0][-1])
        self.assertIn(r"a\|b\\c &lt;img&gt;&amp; \[x\](url) !\[y\](url) \`z\`", data["markdown"])
        self.assertNotIn("<img", data["markdown"])

    def test_r16_invalid_requests(self):
        invalid = [{}, [], {"items": [], "format": "html"}, {"items": [], "extra": 1}]
        invalid.extend({"items": [dict(kind="file", path=p)]}
                       for p in ("../x", "/x", "C:/x", "~", "a\0b", "*.py", "a/./b", "a" * 1025))
        with patch("audit_engine.run_audit") as audit:
            for payload in invalid:
                with self.subTest(payload=payload):
                    self.assertTrue(self.request(payload, expected=400)["error"])
            for port in self.ports.values():
                for raw in (b"{", b""):
                    status, body = _raw_http(port, "POST", API, raw)
                    self.assertEqual(status, 400)
                    self.assertTrue(json.loads(body)["error"])
            audit.assert_not_called()

    def test_r17_post_guards(self):
        for port in self.ports.values():
            for headers, expected in [({"Host": "other.example"}, 403), ({"Content-Type": "text/plain"}, 415)]:
                status, _ = _http_json(port, "POST", API, {"items": []}, headers)
                self.assertEqual(status, expected)

    @unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
    def test_r18_server_parity(self):
        for items in ([], [APP]):
            data = self.request({"items": items})
            self.assertEqual(self.request({"items": items, "format": "md"}), data["markdown"].encode())
        self.assertTrue(self.request({"items": None}, expected=400)["error"])

    @unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
    def test_r19_openapi_and_existing_endpoints(self):
        status, schema = _http_json(self.ports["fastapi"], "GET", "/openapi.json")
        self.assertEqual(status, 200)
        self.assertNotIn(API, schema["paths"])
        self.assertEqual(sum(len(ops) for ops in schema["paths"].values()), 28)
        paths = ("/api/audit", "/api/diagnosis_report")
        before = [self.request(path=p) for p in paths]
        self.request({"items": [APP]})
        self.assertEqual([self.request(path=p) for p in paths], before)

    def test_r20_read_only_no_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.py").write_text('raise RuntimeError("실행 금지")\n', encoding="utf-8")

            def snapshot():
                return {p: (hashlib.sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
                        for p in root.rglob("*") if p.is_file()}

            self.ports = self.start_servers(root, self.addCleanup)
            before = snapshot()
            with patch("subprocess.Popen", side_effect=AssertionError) as process:
                data = self.request({"items": []})
                process.assert_not_called()
            self.assertNotIn("failed", statuses(data).values())
            self.assertEqual(snapshot(), before)


class ReportScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = load_frontend("js/studio.js")
        cls.block = cls.js.split("/* comprehensive-report:start */")[1].split("/* comprehensive-report:end */")[0]

    def test_r21_frontend_rules(self):
        page = render_page("studio")
        self.assertEqual(re.findall(r'<script src="/static/js/(\w+)\.js"', page), ["map", "xray", "studio"])
        for tier in ("map", "xray"):
            self.assertNotRegex(render_page(tier), "comprehensiveReportBg|data-cr-action")
        self.assertIn('id="comprehensiveReportBg"', page)
        self.assertEqual(re.findall(r'<button type="button"[^>]+data-cr-action="(\w+)"', page),
                         ["open", "reload", "download", "close"])
        self.assertRegex(self.js, r'Escape.*"comprehensiveReportBg".*closeStudioModal')
        self.assertIn('new CustomEvent("studio-exclusions-changed")', self.js)
        modal = re.search(r'<div [^>]*id="comprehensiveReportBg".*?\n</div>', page, re.S).group()
        menu = re.search(r'<button [^>]*data-cr-action="open"[^>]*>', page).group()
        css = load_frontend("css/studio.css").partition("/* comprehensive-report:start */")[2]
        added = menu + modal + self.block + css.partition("/* comprehensive-report:end */")[0]
        self.assertNotRegex(added, r"(?i)\son\w+\s*=|setAttribute\(['\"]on\w+|btn-primary|https?://")
        self.assertNotRegex(added, r"(?i)animation|@keyframes|transition|gradient|#[0-9a-f]{3,8}\b")

    @unittest.skipUnless(shutil.which("node"), "Node.js 미설치")
    def test_r22_frontend_render_and_storage(self):
        esc = re.search(r"function esc\(s\).*?\n}", load_frontend("js/map.js"), re.S).group()
        valid = re.search(r"function validExcludeItems\(items\).*?\n}", self.js, re.S).group()
        setup = """
const assert = require("node:assert/strict");
const data = JSON.parse(require("fs").readFileSync(0, "utf8"));
const attack = "<img src=x onerror=alert(1)>";
data.document[0].rows.push(["입력", attack]);
const listeners = {}, requests = [], button = {}, body = {replaceChildren(){}, append(){}};
const bg = {classList: {contains: () => true}, querySelector: () => button};
const document = {
  getElementById: id => id === "comprehensiveReportBg" ? bg : body,
  createElement: () => ({}),
  addEventListener: (event, fn) => listeners[event] = fn
};
const saved = [{kind:"dir", path:"app"}], keyPrefix = () => "project";
const localStorage = {getItem: key => key === "project::excluded" ? JSON.stringify(saved) : null};
let excludeItemsCurrent = null;
async function fetch(url, options) {
  requests.push([url, options.method, JSON.parse(options.body)]);
  return {ok:true, json:async () => data};
}
"""
        checks = """
(async () => {
  assert.equal(requests.length, 0);
  const reload = listeners["studio-exclusions-changed"];
  await reload();
  assert.deepEqual(requests[0], ["/api/comprehensive_report", "POST", {items:saved, format:"json"}]);
  assert.equal(button.disabled, false);
  const html = body.innerHTML;
  assert(!html.includes("<img"));
  assert(html.includes("&lt;img src=x onerror=alert(1)&gt;"));
  const sections = html.split("<section").slice(1);
  assert.equal(sections.length, data.document.length);
  data.document.forEach(({title, messages, columns, rows}, i) => {
    const section = sections[i];
    assert(section.includes(">" + esc(title) + "</h2>"));
    for (const message of messages) assert(section.includes(">" + esc(message) + "</p>"));
    const cells = [...section.matchAll(/<t[hd]([^>]*)>([^<]*)<\\/t[hd]>/g)].map(m => m[2]);
    assert.deepEqual(cells, rows.length ? [...columns, ...rows.flat()].map(esc) : []);
  });
  excludeItemsCurrent = [];
  await reload();
  assert.deepEqual(requests[1][2], {items:[], format:"json"});
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        data = report.build_comprehensive_report(SAMPLE, [APP])
        subprocess.run(["node", "-e", setup + esc + valid + self.block + checks],
                       input=json.dumps(data), text=True, check=True, timeout=15)
