"""파일·폴더 제외 응답과 스튜디오 복원 목록을 검증합니다."""
import ast
import hashlib
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path

from studio_servers import HAS_FASTAPI, REPO, SKIP_FASTAPI, server_builders
from test_frontend_scan import _http_json
from frontend_loader import load_frontend, render_page

API = "/api/exclusions"
FILE = {"kind": "file", "path": "service.py"}
DIR = {"kind": "dir", "path": "old"}


def tree_nodes(node):
    yield node
    for child in node.get("children", []):
        yield from tree_nodes(child)


class ExclusionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for name, source in {
            "main.py": "import service\nservice.run()",
            "service.py": "import helper\ndef run():\n    helper.run()\n    eval(input())",
            "helper.py": "def run():\n    eval(input())",
            "old/a.py": "", "old/sub/c.py": "", "old/info.md": "안내", "older/b.py": "",
        }.items():
            path = cls.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        cls.ports = {}
        for name, build in server_builders():
            server = build(cls.root, 0)
            cls.addClassCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.addClassCleanup(server.shutdown)
            cls.ports[name] = server.server_address[1]

    def request(self, payload=None, *, path=API, expected=200, headers=None):
        responses = []
        for name, port in self.ports.items():
            status, body = _http_json(port, "GET" if payload is None else "POST", path, payload, headers)
            self.assertEqual(status, expected, (name, path, body))
            if status == 200:
                body.get("map", body).pop("scanned_at", None)
            responses.append(body)
        self.assertEqual(responses[0], responses[-1])
        return responses[0]

    def originals(self):
        return {key: self.request(path="/api/" + key) for key in ("map", "tree", "audit")}

    def test_e01_empty_matches_originals(self):
        result = self.request({"items": []})
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["excluded_files"], [])
        for key, value in self.originals().items():
            self.assertEqual(result[key], value)

    def test_e02_file_and_links(self):
        before = self.request(path="/api/map")
        after = self.request({"items": [FILE]})["map"]
        self.assertEqual(len(before["edges"]), 2)
        self.assertEqual(after["edges"], [])
        self.assertEqual(after["stats"]["edges"], 0)
        self.assertEqual(after["stats"]["files"], before["stats"]["files"] - 1)
        self.assertEqual({f["path"] for f in after["files"]},
                         {f["path"] for f in before["files"]} - {"service.py"})
        for f in after["files"]:
            self.assertFalse(f["in_links"] or f["out_links"])

    def test_e03_directory_boundary(self):
        result = self.request({"items": [DIR]})
        self.assertEqual(result["excluded_files"], ["old/a.py", "old/info.md", "old/sub/c.py"])
        for nodes in (result["map"]["files"], tree_nodes(result["tree"])):
            paths = {node["path"] for node in nodes}
            self.assertIn("older/b.py", paths)
            self.assertFalse(any(p == "old" or p.startswith("old/") for p in paths))

    def test_e04_markdown_and_counts(self):
        result = self.request({"items": [{"kind": "file", "path": "old/info.md"}], "views": ["tree"]})
        nodes = {n["path"]: n for n in tree_nodes(result["tree"])}
        self.assertNotIn("old/info.md", nodes)
        self.assertEqual(nodes["old"]["count"], 2)
        self.assertEqual(nodes[""]["count"], 6)
        self.assertEqual(result["excluded_files"], ["old/info.md"])

    def test_e05_score_from_remaining_findings(self):
        before = self.request(path="/api/audit")
        after = self.request({"items": [FILE]})["audit"]
        hits = [f for f in before["findings"] if f["file"] != "service.py"]
        self.assertTrue(0 < len(hits) < before["total"])
        self.assertEqual(after["findings"], hits)
        self.assertEqual(after["total"], len(hits))
        self.assertEqual(after["rule_errors"], before["rule_errors"])
        self.assertEqual(after["suspected"], sum(f["verdict"] == "suspected" for f in hits))
        for field in ("severity", "category", "lesson"):
            counts = Counter(f[field] for f in hits if f[field])
            self.assertEqual(+Counter(after["by_" + field]), counts)
        rows = []
        for severity, weight in {"CRITICAL": 20, "HIGH": 12, "MEDIUM": 6, "LOW": 2}.items():
            verdicts = Counter(f["verdict"] for f in hits if f["severity"] == severity)
            known, suspected = verdicts["confirmed"], verdicts["suspected"]
            rows.append(dict(severity=severity, weight=weight, confirmed=known, suspected=suspected,
                             points=known * weight + suspected * (weight // 2)))
        penalty = sum(row["points"] for row in rows)
        score = max(0, 100 - penalty)
        grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 55 else "D"
        self.assertEqual((after["score"], after["grade"]), (score, grade))
        self.assertEqual(after["score_detail"], dict(before["score_detail"], rows=rows, penalty=penalty,
                                                     raw_score=100 - penalty, floored=penalty >= 100))

    def test_e06_rules_and_report(self):
        before = self.request({"items": []})
        after = self.request({"items": [FILE]})
        rules = after["rules"]["rules"]
        self.assertEqual(sum(r["finding_count"] for r in before["rules"]["rules"]), 2)
        self.assertEqual(sum(r["finding_count"] for r in rules), 1)
        for rule in rules:
            self.assertEqual(rule["finding_count"], len(rule["findings"]))
            for hit in rule["findings"]:
                self.assertEqual(hit["file"], "helper.py")
        for scope in ("security", "all"):
            report = after["report"][scope]
            location = report["columns"][3]
            original = before["report"][scope]["rows"]
            expected = [r[location] for r in original if not r[location].startswith("service.py,")]
            self.assertTrue(0 < len(expected) < len(original))
            self.assertEqual([r[location] for r in report["rows"]], expected)
            self.assertEqual(report["meta"]["total"], len(expected))

    def test_e07_normalize_and_deduplicate(self):
        items = [dict(FILE, path=r" ./old\sub//c.py/ "), dict(FILE, path="old/sub/c.py")]
        result = self.request({"items": items})
        self.assertEqual(result["items"], items[1:])
        self.assertEqual(result["count"], 1)
        self.assertEqual(self.request({"items": items + [DIR]})["items"], [DIR])

    def test_e08_invalid_input(self):
        paths = ["../x", "a/../../x", "/etc/passwd", "C:/x", "~/x", "a\0b", "", "a/./b",
                 "*.py", "a?", "[a]", "x" * 1025, None]
        bad = [[dict(FILE, path=p)] for p in paths] + [[dict(FILE, kind="other")], {}, [None], [FILE] * 501]
        for items in bad:
            with self.subTest(items=str(items)[:60]):
                error = self.request({"items": items}, expected=400)
                self.assertEqual(set(error), {"error"})
                self.assertRegex(error["error"], "[가-힣]")

    @unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
    def test_e09_server_parity(self):
        self.assertEqual(set(self.ports), {"legacy", "fastapi"})
        for items, status in (([FILE, DIR], 200), ([], 200), (None, 400)):
            self.request({"items": items}, expected=status)

    def test_e10_post_guards(self):
        self.request({"items": []}, headers={"Host": "invalid.example"}, expected=403)
        self.request({"items": []}, headers={"Content-Type": "text/plain"}, expected=415)

    @unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
    def test_e11_openapi_unchanged(self):
        status, spec = _http_json(self.ports["fastapi"], "GET", "/openapi.json")
        self.assertEqual(status, 200)
        paths = spec["paths"]
        self.assertNotIn(API, paths)
        self.assertEqual(len(paths), 26)
        self.assertEqual(sum(map(len, paths.values())), 28)

    def test_e12_read_only(self):
        def snapshot():
            return {p.relative_to(self.root): (hashlib.sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
                    for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        self.request({"items": [FILE, DIR]})
        self.assertEqual(snapshot(), before)
        for name in ("exclude_filter.py", "studio_api/routers/exclusions.py"):
            source = (REPO / "devtools" / name).read_text(encoding="utf-8")
            for call in ast.walk(ast.parse(source)):
                if not isinstance(call, ast.Call):
                    continue
                func = ast.unparse(call.func)
                self.assertNotRegex(func, r"^shutil\.|^os\.replace$|(?:^|\.)(?:write_\w+|remove|unlink|rename|mkdir|touch)$")
                if func == "open" or func.endswith(".open"):
                    modes = list(call.args[1 if func == "open" else 0:][:1])
                    modes.extend(k.value for k in call.keywords if k.arg == "mode")
                    for mode in modes:
                        self.assertIn(ast.literal_eval(mode), ("r", "rt", "rb"))

    def test_e13_no_server_state(self):
        before = self.originals()
        self.request({"items": [FILE, DIR]})
        self.assertEqual(self.originals(), before)


def exclude_block(path):
    source = load_frontend(path)
    return source.split("/* file-exclude:start */")[1].split("/* file-exclude:end */")[0]


class ExclusionScreenTests(unittest.TestCase):
    def test_e14_studio_only(self):
        html = render_page("studio")
        self.assertEqual(re.findall(r'<script src="/static/js/(\w+)\.js"', html), ["map", "xray", "studio"])
        self.assertRegex(html, r'id="excludeBadgeWrap"[^>]* hidden')
        for tier in ("map", "xray"):
            self.assertNotIn("excludeBadgeWrap", render_page(tier))

    def test_e15_handlers_and_storage(self):
        js = exclude_block("js/studio.js")
        self.assertNotRegex(js, r"(?i)\son\w+\s*=|setAttribute\(['\"]on\w+")
        self.assertIn("esc(path)", js)
        self.assertIn('keyPrefix() + "::excluded"', js)

    def test_e16_css(self):
        css = exclude_block("css/studio.css")
        self.assertNotRegex(css, r"(?i)animation|@keyframes|transition|gradient|#[0-9a-f]{3,8}\b")

    @unittest.skipUnless(shutil.which("node"), "Node.js 미설치")
    def test_e17_safe_list_and_empty_badge(self):
        js = exclude_block("js/studio.js")
        esc = re.search(r"function esc\(s\).*?\n}", load_frontend("js/map.js"), re.S).group()
        visibility = re.search(r"badge\.hidden = wrap\.hidden = [^;]+;", js).group()
        checks = """
const assert = require("node:assert/strict");
const path = '<img src=x onerror=alert(1)>';
const file = {kind: 'file', path};
assert(validExcludeItems([file]));
assert(!validExcludeItems([{kind:'file', path:'../x'}]));
const html = buildExcludeListHtml([file]);
assert(!html.includes('<img'));
assert(html.includes('&lt;img src=x onerror=alert(1)&gt;</span>'));
assert(html.includes('data-exclude-restore-path="&lt;img src=x onerror=alert(1)&gt;"'));
for (const items of [[], [file]]) {
  const badge = {}, wrap = {};
  """ + visibility + """
  assert.equal(badge.hidden, !items.length);
  assert.equal(wrap.hidden, !items.length);
}
"""
        subprocess.run(["node", "-e", esc + "\n" + js + checks], check=True)
