"""정확도 점수·규칙 실패·인증 확인 필요 화면 테스트."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STUDIO_JS = REPO / "devtools/frontend/js/studio.js"
STUDIO_CSS = REPO / "devtools/frontend/css/studio.css"


NODE_RENDER = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const mode = process.argv[2];
const data = JSON.parse(process.argv[3]);
const body = { innerHTML: '' };
const context = {
  document: { getElementById() { return body; } },
  esc(s) { return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, '&#39;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); },
  lessonChip() { return ''; },
  SEV_KO: { CRITICAL: '치명', HIGH: '높음', MEDIUM: '중간', LOW: '낮음' },
  AUDIT_DATA: data, AUDIT_FILTER: 'ALL', AUDIT_SEV: 'ALL', AUDIT_LESSON: 'ALL',
  DEEP_TAB: 'auth', DEEP_CACHE: { auth: data }, AUTH_FILTER: 'UNVERIFIED',
  accessSummary() { return ''; },
};
if (mode === 'audit') {
  const start = source.indexOf('function renderAudit()');
  const end = source.indexOf('const RULE_CAT_GROUPS', start);
  vm.runInNewContext(source.slice(start, end) + '; renderAudit();', context);
} else {
  const start = source.indexOf('function renderDeepTab()');
  const end = source.indexOf('function renderTestMap', start);
  vm.runInNewContext(source.slice(start, end) + '; renderDeepTab();', context);
}
process.stdout.write(body.innerHTML);
"""


def audit_response(**overrides):
    response = {
        "score": 9,
        "grade": "D",
        "total": 4,
        "by_severity": {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 1, "LOW": 1},
        "by_category": {},
        "findings": [],
        "score_detail": {
            "penalty": 91,
            "raw_score": 9,
            "max_score": 100,
            "floored": False,
            "rows": [
                {"severity": "CRITICAL", "weight": 30, "confirmed": 1, "suspected": 0, "points": 30},
                {"severity": "HIGH", "weight": 20, "confirmed": 1, "suspected": 0, "points": 20},
                {"severity": "MEDIUM", "weight": 10, "confirmed": 1, "suspected": 0, "points": 10},
                {"severity": "LOW", "weight": 5, "confirmed": 1, "suspected": 0, "points": 5},
            ],
            "grade_bands": [
                {"grade": "A", "min": 90, "max": 100},
                {"grade": "B", "min": 75, "max": 89},
            ],
        },
    }
    response.update(overrides)
    return response


@unittest.skipUnless(shutil.which("node"), "Node.js is required")
class AccuracyFrontendRenderTests(unittest.TestCase):
    def render(self, mode, data):
        proc = subprocess.run(
            ["node", "-e", NODE_RENDER, str(STUDIO_JS), mode, json.dumps(data, ensure_ascii=False)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_tg1_score_detail_and_grade_bands_render(self):
        html = self.render("audit", audit_response())
        for expected in ("9 / 100점", "D등급", "점수 계산 방법", "A 90~100"):
            with self.subTest(expected=expected):
                self.assertIn(expected, html)

    def test_tg1_floored_score_shows_zero_and_finding_count(self):
        html = self.render("audit", audit_response(
            score=0,
            total=41,
            score_detail={"penalty": 240, "raw_score": -140, "max_score": 100, "floored": True, "rows": [], "grade_bands": []},
        ))
        self.assertIn("점수는 0점", html)
        self.assertIn("41", html)

    def test_tg1_without_score_detail_keeps_score_card(self):
        response = audit_response()
        del response["score_detail"]
        html = self.render("audit", response)
        self.assertIn("score-hero", html)
        self.assertIn("D등급", html)
        self.assertNotIn("점수 계산 방법", html)

    def test_tg2_rule_errors_show_notice_and_escape_error_markup(self):
        html = self.render("audit", audit_response(rule_errors=[{
            "rule": "R-X", "stage": "kisa 단계", "count": 1, "first_file": "app.py",
            "error": "<img src=x onerror=alert(1)>",
        }]))
        self.assertIn("일부 규칙 실행 실패", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)

    def test_tg2_missing_or_empty_rule_errors_hide_notice(self):
        missing = audit_response()
        empty = audit_response(rule_errors=[])
        for response in (missing, empty):
            with self.subTest(response=response.get("rule_errors", "missing")):
                self.assertNotIn("일부 규칙 실행 실패", self.render("audit", response))

    def test_tg3_unverified_filter_chip_and_reason_render(self):
        html = self.render("auth", {
            "summary": {"total": 1, "public": 0, "auth_required": 0, "rbac_or_owner": 0, "unverified": 1},
            "security_stack": {"schemes": [], "token_libs": [], "hashing": []},
            "login_endpoints": [],
            "warnings": [],
            "endpoints": [{
                "method": "GET", "full_path": "/items", "level": "UNVERIFIED",
                "level_label": "확인 필요", "level_reason": "자동 검증할 근거가 없습니다.",
                "reasons": [], "file": "app.py", "line": 1, "id": "get_items",
            }],
        })
        self.assertIn('data-auth-filter="UNVERIFIED"', html)
        self.assertIn("확인 필요", html)
        self.assertIn('<details class="disclose"><summary>근거 보기</summary><div class="disclose-body">자동 검증할 근거가 없습니다.</div></details>', html)


class AccuracyFrontendSourceTests(unittest.TestCase):
    def test_tg3_filter_label_reason_and_inline_handler_count(self):
        source = STUDIO_JS.read_text(encoding="utf-8")
        for expected in ('data-auth-filter="UNVERIFIED"', "확인 필요", "ep.level_reason"):
            with self.subTest(expected=expected):
                self.assertIn(expected, source)
        current = sum(bool(re.search(r"onclick=.*?esc\(", line)) for line in source.splitlines())
        git = shutil.which("git")
        if not git:
            self.skipTest("git is required to compare origin/main")
        baseline = subprocess.run(
            [git, "show", "origin/main:devtools/frontend/js/studio.js"],
            cwd=REPO, capture_output=True, text=True,
        )
        if baseline.returncode:
            self.skipTest("origin/main:devtools/frontend/js/studio.js is unavailable")
        original = sum(bool(re.search(r"onclick=.*?esc\(", line)) for line in baseline.stdout.splitlines())
        self.assertLessEqual(current, original)

    def test_added_studio_css_lines_have_no_motion_or_new_hex(self):
        git = shutil.which("git")
        if not git:
            self.skipTest("git is required to inspect added CSS lines")
        diff = subprocess.run(
            [git, "diff", "origin/main", "-U0", "--", "devtools/frontend/css"],
            cwd=REPO, capture_output=True, text=True,
        )
        if diff.returncode or not STUDIO_CSS.exists():
            self.skipTest("git or origin/main CSS diff is unavailable")
        added = [line[1:] for line in diff.stdout.splitlines() if line.startswith("+") and not line.startswith("+++")]
        css = "\n".join(added)
        for pattern in (r"linear-gradient", r"animation", r"transition", r"@keyframes", r"#[0-9a-fA-F]{3,8}\b"):
            with self.subTest(pattern=pattern):
                self.assertNotRegex(css, pattern)


if __name__ == "__main__":
    unittest.main()
