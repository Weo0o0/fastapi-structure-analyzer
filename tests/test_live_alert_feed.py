"""실시간 경보 피드 및 로그 수준 스파크라인 화면·로직 테스트."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import frontend_loader  # noqa: E402

STUDIO_JS = REPO / "devtools/frontend/js/studio.js"
STUDIO_CSS = REPO / "devtools/frontend/css/studio.css"


NODE_HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('/* live-alert-feed:start */');
const end = source.indexOf('/* live-alert-feed:end */', start);
if (start === -1 || end === -1) throw new Error('live-alert-feed block missing');
const block = source.slice(start, end);
const payload = JSON.parse(process.argv[2]);

const calls = { selectFile: [], origFlash: 0, scrollIntoView: [] };
const fakeCard = {
  dataset: { file: payload.focusFile || '' },
  classList: { add() {}, remove() {} },
  offsetWidth: 0,
  scrollIntoView(opts) { calls.scrollIntoView.push(opts); },
};

const ctx = {
  esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
  },
  LIVE_ERR_STATE: payload.errState || { seq: 0, active_count: 0, active_files: {}, events: [] },
  document: {
    getElementById() { return null; },
    addEventListener() {},
    querySelector() { return null; },
    querySelectorAll(sel) { return sel === '.node-card' && payload.focusFile ? [fakeCard] : []; },
  },
  window: { matchMedia() { return { matches: Boolean(payload.reducedMotion) }; } },
  setTimeout(fn) { if (typeof fn === 'function') fn(); },
  fetch() { return Promise.resolve({ ok: false }); },
  selectFile(fp, line) { calls.selectFile.push([fp, line]); },
  applyLiveErrorFlashing() { calls.origFlash += 1; },
};

vm.runInNewContext(block, ctx);

if (payload.mode === 'render') {
  const html = ctx.buildAlertFeedHtml(
    payload.errState,
    payload.logs,
    Boolean(payload.collapsed),
    payload.nowSec || 1700000120
  );
  process.stdout.write(html);
} else if (payload.mode === 'focus') {
  ctx.focusAlertFile(payload.focusFile, payload.focusLine || 0);
  process.stdout.write(JSON.stringify(calls));
}
"""


class LiveAlertFeedStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = STUDIO_CSS.read_text(encoding="utf-8")
        cls.js = STUDIO_JS.read_text(encoding="utf-8")
        cls.css_block = cls.css.split("/* live-alert-feed:start */", 1)[1].split("/* live-alert-feed:end */", 1)[0]
        cls.js_block = cls.js.split("/* live-alert-feed:start */", 1)[1].split("/* live-alert-feed:end */", 1)[0]

    def test_alert_feed_container_renders_only_in_studio_tier(self):
        studio_html = frontend_loader.render_page("studio")
        xray_html = frontend_loader.render_page("xray")
        map_html = frontend_loader.render_page("map")
        self.assertIn('id="liveAlertFeed"', studio_html)
        self.assertNotIn('id="liveAlertFeed"', xray_html)
        self.assertNotIn('id="liveAlertFeed"', map_html)

    def test_css_uses_theme_tokens_only_and_supports_focus_and_reduced_motion(self):
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.css_block))
        for token in ("var(--surface)", "var(--line)", "var(--red)", "var(--gold)", "var(--accent)", ":focus-visible", "prefers-reduced-motion: reduce"):
            with self.subTest(token=token):
                self.assertIn(token, self.css_block)

    def test_js_has_no_inline_handlers_or_emoji_and_uses_incremental_logs_api(self):
        self.assertIsNone(re.search(r"onclick\s*=", self.js_block))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2460-\u2473]", self.js_block))
        self.assertIn("/api/live_errors/logs?after=", self.js_block)
        self.assertIn("applyLiveErrorFlashing", self.js_block)
        self.assertIn("selectFile", self.js_block)


@unittest.skipUnless(shutil.which("node"), "Node.js is required")
class LiveAlertFeedRenderTests(unittest.TestCase):
    def run_node(self, payload: dict) -> str:
        proc = subprocess.run(
            ["node", "-e", NODE_HARNESS, str(STUDIO_JS), json.dumps(payload, ensure_ascii=False)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_empty_state_renders_quiet_message_and_zero_sparkline(self):
        html = self.run_node({
            "mode": "render",
            "errState": {"seq": 0, "active_count": 0, "active_files": {}, "events": []},
            "logs": [],
            "nowSec": 1700000120,
        })
        self.assertIn("경보 없음", html)
        self.assertIn("af-status-ok", html)
        self.assertIn("<svg class=\"af-spark-svg\"", html)
        self.assertIn("ERROR 0", html)
        self.assertIn("WARN 0", html)
        self.assertIn("INFO 0", html)
        self.assertIn('aria-expanded="true"', html)

    def test_recent_alerts_stack_newest_first_and_sparkline_counts_levels(self):
        html = self.run_node({
            "mode": "render",
            "nowSec": 1700000120,
            "errState": {
                "seq": 2,
                "active_count": 1,
                "active_files": {},
                "events": [
                    {
                        "id": 1, "ts": 1700000110, "time_label": "10:01:50",
                        "severity": "ERROR", "title": "ValueError: 도서 저장 실패",
                        "file": "app/routers/books.py", "line": 42, "resolved": False,
                    },
                    {
                        "id": 2, "ts": 1700000115, "time_label": "10:01:55",
                        "severity": "ERROR", "title": "해소된 오류는 숨김",
                        "file": "app/main.py", "line": 1, "resolved": True,
                    },
                ],
            },
            "logs": [
                {"id": 1, "ts": 1700000090, "time_label": "10:01:30", "level": "INFO", "logger": "app.req", "message": "GET /books 200", "file": ""},
                {"id": 2, "ts": 1700000100, "time_label": "10:01:40", "level": "WARNING", "logger": "app.routers.books", "message": "재고 부족 경고", "file": "app/routers/books.py"},
                {"id": 3, "ts": 1700000118, "time_label": "10:01:58", "level": "CRITICAL", "logger": "app.database", "message": "DB 풀 고갈", "file": "app/database.py"},
            ],
        })
        self.assertNotIn("경보 없음", html)
        self.assertNotIn("해소된 오류는 숨김", html)
        self.assertNotIn("GET /books 200", html)
        self.assertIn("ERROR 2", html)
        self.assertIn("WARN 1", html)
        self.assertIn("INFO 1", html)
        self.assertIn('data-af-file="app/routers/books.py" data-af-line="42"', html)
        self.assertIn("<polyline class=\"af-spark-line af-spark-err\"", html)
        # 최신 경보(CRITICAL 10:01:58)가 이전 경보(ERROR 10:01:50, WARNING 10:01:40)보다 위에 쌓입니다.
        self.assertLess(html.index("DB 풀 고갈"), html.index("ValueError: 도서 저장 실패"))
        self.assertLess(html.index("ValueError: 도서 저장 실패"), html.index("재고 부족 경고"))

    def test_markup_escapes_untrusted_text_and_supports_collapsed_mode(self):
        xss = '<img src=x onerror=alert(1)>'
        html = self.run_node({
            "mode": "render",
            "nowSec": 1700000120,
            "collapsed": True,
            "errState": {
                "seq": 1,
                "active_count": 1,
                "active_files": {},
                "events": [{
                    "id": 1, "ts": 1700000110, "time_label": "10:00:00",
                    "severity": "ERROR", "title": xss,
                    "file": 'app/"bad".py', "line": 7, "resolved": False,
                }],
            },
            "logs": [{
                "id": 1, "ts": 1700000112, "time_label": "10:00:02",
                "level": "WARNING", "logger": "app", "message": xss, "file": "",
            }],
        })
        self.assertNotIn(xss, html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
        self.assertIn('data-af-open-modal="1"', html)
        self.assertIn('aria-expanded="false"', html)
        self.assertIn('id="liveAlertFeedBody" hidden', html)

    def test_focus_alert_file_reuses_select_and_flash_respecting_reduced_motion(self):
        out = json.loads(self.run_node({
            "mode": "focus",
            "focusFile": 'app/routers/books.py',
            "focusLine": 19,
            "reducedMotion": True,
        }))
        self.assertEqual(out["selectFile"], [["app/routers/books.py", 19]])
        self.assertEqual(out["origFlash"], 1)
        self.assertEqual(out["scrollIntoView"][0]["behavior"], "auto")


if __name__ == "__main__":
    unittest.main()
