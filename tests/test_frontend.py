"""화면 파일 분리(index.html + css/ + js/)와 /static/ 라우트 테스트."""
from __future__ import annotations

import http.client
import re
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))
SAMPLE = REPO / "samples" / "mini-library"

import codemap  # noqa: E402
import codemap_xray  # noqa: E402
import frontend_loader as fl  # noqa: E402
import run_studio  # noqa: E402
from studio_servers import HAS_FASTAPI, build_fastapi_server  # noqa: E402


class RenderPageTests(unittest.TestCase):
    def test_tiers_include_only_their_features(self):
        m, x, s = fl.render_page("map"), fl.render_page("xray"), fl.render_page("studio")
        self.assertNotIn("openXrayPicker()", m)
        self.assertNotIn("/static/js/xray.js", m)
        self.assertIn("openXrayPicker()", x)
        self.assertIn("/static/js/xray.js", x)
        self.assertNotIn("openAudit()", x)
        self.assertNotIn("/static/js/studio.js", x)
        for must in ("openAudit()", "openXrayPicker()", "toggleTreeSidebar()", "/static/js/studio.js", 'id="liveErrBg"'):
            self.assertIn(must, s)

    def test_no_inline_script_or_markers_left(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            self.assertEqual(re.findall(r"<script>", html), [], tier)
            self.assertNotIn("<style>", html)
            self.assertNotIn("@tier", html)

    def test_script_order_is_map_xray_studio(self):
        srcs = re.findall(r'<script src="([^"]+)"', fl.render_page("studio"))
        self.assertEqual(srcs, ["/static/js/map.js", "/static/js/xray.js", "/static/js/studio.js"])

    def test_every_asset_resolves(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            for ref in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
                self.assertIsNotNone(fl.read_static(ref), ref)

    def test_public_builders_use_tiers(self):
        self.assertEqual(codemap.HTML_PAGE, fl.render_page("map"))
        self.assertEqual(codemap_xray.build_enhanced_html(), fl.render_page("xray"))

    def test_broken_markers_fail_loudly(self):
        for bad in ("<!-- @tier xray -->no end", "<!-- @tier nope -->x<!-- @end -->"):
            with mock.patch.object(fl, "load_frontend", return_value=bad):
                with self.assertRaises(ValueError):
                    fl.render_page("studio")
        with self.assertRaises(ValueError):
            fl.render_page("admin")


class ReadStaticTests(unittest.TestCase):
    def test_content_types(self):
        self.assertEqual(fl.read_static("/static/js/map.js")[1], "text/javascript; charset=utf-8")
        self.assertEqual(fl.read_static("/static/css/map.css")[1], "text/css; charset=utf-8")

    def test_traversal_and_disallowed(self):
        for bad in ("/static/../codemap.py", "/static/js/../../codemap.py", "/static/js/%2e%2e/%2e%2e/codemap.py",
                    "/static/js/..%2f..%2fcodemap.py", "/static/js/..\\..\\codemap.py", "/static/js/%5c..%5ccodemap.py",
                    "/static/index.html", "/static/js/.hidden.js", "/static//etc/passwd", "/static/js/", "/static/",
                    "/static/js/map.js%00.css", "/static/css/../../frontend_loader.py", "/static/js/nope.js",
                    "/static/js/map.py"):
            self.assertIsNone(fl.read_static(bad), bad)


def raw_get(port, path, host):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", host)
    conn.endheaders()
    res = conn.getresponse()
    body = res.read()
    headers = {k.lower(): v for k, v in res.getheaders()}  # uvicorn은 소문자 헤더
    conn.close()
    return res.status, headers, body


class StaticRouteOnServersTests(unittest.TestCase):
    def test_all_servers_serve_static_safely(self):
        builders = [codemap.build_server, codemap_xray.build_enhanced_server, run_studio.build_legacy_server]
        if HAS_FASTAPI:
            builders.append(build_fastapi_server)
        for builder in builders:
            srv = builder(SAMPLE, 0)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                host = f"127.0.0.1:{port}"
                st, h, body = raw_get(port, "/static/js/map.js", host)
                self.assertEqual(st, 200)
                self.assertTrue(h["content-type"].startswith("text/javascript"))
                self.assertEqual(h["x-content-type-options"], "nosniff")
                self.assertIn(b"loadMap", body)
                st, h, _ = raw_get(port, "/static/css/map.css", host)
                self.assertTrue(h["content-type"].startswith("text/css"))
                self.assertEqual(raw_get(port, "/static/js/%2e%2e/%2e%2e/codemap.py", host)[0], 404)
                self.assertEqual(raw_get(port, "/static/js/map.js", f"evil.example:{port}")[0], 403)
            finally:
                srv.shutdown()
                srv.server_close()



class UiFixStringTests(unittest.TestCase):
    def test_drawer_resizer_present(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            self.assertIn('id="drawerResizer"', html, tier)

    def test_beginner_hints_default_off(self):
        js, _ = fl.read_static("/static/js/map.js")
        text = js.decode("utf-8")
        self.assertIn("let SHOW_HINTS = false;", text)
        self.assertNotIn("let SHOW_HINTS = true;", text)
        self.assertIn("codemap_show_hints", text)
        self.assertIn("function initDrawerResize()", text)
        self.assertIn("codemap_drawer_width", text)

    def test_drawer_and_code_css(self):
        css, _ = fl.read_static("/static/css/map.css")
        text = css.decode("utf-8")
        self.assertIn("--drawer-width:", text)
        self.assertIn(".drawer-resizer", text)
        self.assertIn("white-space: pre", text)
        self.assertIn("overflow-wrap: break-word", text)

    def test_xray_modal_sizes_to_content(self):
        css, _ = fl.read_static("/static/css/xray.css")
        text = css.decode("utf-8")
        self.assertIn("height: auto; max-height: min(88vh, 860px)", text)
        self.assertIn(".flow-code", text)
        self.assertNotIn("max-width: 720px", text)


class Day4UiStringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")

    def test_u1_day4_css_has_no_hex_literals(self):
        added = self.css.split("/* day4:start */", 1)[1].split("/* day4:end */", 1)[0]
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", added))

    def test_u2_day4_render_strings_have_no_emoji(self):
        added = "\n".join((
            self.js.split("function renderTestMap(", 1)[1].split("function renderEnvFlow(", 1)[0],
            self.js.split("function renderEnvFlow(", 1)[1].split("/* ================== API 추적", 1)[0],
            self.js.split("function renderLiveLogs(", 1)[1].split("function renderLiveLogConfig(", 1)[0],
            self.js.split("function renderLiveLogConfig(", 1)[1].split("const _stOrigRenderAll", 1)[0],
        ))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", added))

    def test_u3_no_external_resources(self):
        for content in (self.html, self.css, self.js):
            self.assertIsNone(re.search(r"(?:<script[^>]+src|<link[^>]+href|@import|url\()\s*['\"]?https?://", content, re.I))

    def test_u4_deep_tab_selector_is_modal_scoped(self):
        body = self.js.split("async function loadDeepTab(", 1)[1].split("function setAuthFilter", 1)[0]
        self.assertIn('querySelectorAll("#deepBg .stab")', body)
        self.assertNotIn('querySelectorAll(".stab")', body)

    def test_u5_render_page_rules_remain_covered(self):
        self.assertIn("test_no_inline_script_or_markers_left", RenderPageTests.__dict__)
        self.assertIn("test_every_asset_resolves", RenderPageTests.__dict__)

    def test_testmap_and_envflow_screens(self):
        self.assertIn('data-dtab="testmap"', self.html)
        self.assertIn('data-dtab="envflow"', self.html)
        self.assertIn('typeIcon(\'test\')', self.js)
        self.assertIn("function renderTestMap(", self.js)
        self.assertIn('class="flow-wrap"', self.js)
        self.assertIn("컨테이너 안의 localhost는 자기 자신", self.js)

    def test_log_tabs_filters_polling_and_escaped_render(self):
        for tab in ('data-ltab="errors"', 'data-ltab="logs"', 'data-ltab="config"'):
            self.assertIn(tab, self.html)
        self.assertIn('class="seg-toggle"', self.js)
        self.assertIn('LIVE_TAB === "logs"', self.js)
        self.assertIn("function renderLiveLogs()", self.js)
        render_logs = self.js.split("function renderLiveLogs()", 1)[1].split("function renderLiveLogConfig()", 1)[0]
        self.assertIn("esc(log.message)", render_logs)
        self.assertNotIn("${log.message}", render_logs)

    def test_request_id_and_day4_file_links_use_safe_dom_values(self):
        render_logs = self.js.split("function renderLiveLogs()", 1)[1].split("function renderLiveLogConfig()", 1)[0]
        self.assertIn('data-req="${esc(log.request_id)}"', render_logs)
        self.assertIn('closest("[data-req]")', render_logs)
        self.assertIn("setLiveLogQuery(b.dataset.req)", render_logs)
        self.assertIn('id="liveLogList"', render_logs)
        self.assertIn('class="mini-chip" data-req=', render_logs)
        renders = (("function renderTestMap(", "function renderEnvFlow("),
                   ("function renderEnvFlow(", "/* ================== API 추적"),
                   ("function renderLiveLogs()", "function renderLiveLogConfig()"),
                   ("function renderLiveLogConfig()", "const _stOrigRenderAll"))
        for render, end in renders:
            body = self.js.split(render, 1)[1].split(end, 1)[0]
            self.assertNotRegex(body, r"onclick\s*=\s*['\"][^'\"]*esc\(")
        for key in ("t.file", "f.file", "o.file", "def.file", "read.file", "log.file", "loc.file", "p.file"):
            self.assertIn(f'data-jump="${{esc({key})}}"', self.js)
        self.assertIn('closest("[data-jump]")', self.js)
        self.assertIn('document.addEventListener("click"', self.js)
        self.assertIn("Number(link.dataset.line) || 1", self.js)
        self.assertIn('else onTreeFileClick(link.dataset.jump, false)', self.js)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_request_id_is_rendered_without_inline_handler(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const fn = source.slice(source.indexOf('function renderLiveLogs()'), source.indexOf('function renderLiveLogConfig()'));
const list = { addEventListener() {}, scrollHeight: 0 };
const body = { innerHTML: '' };
const context = {
  document: { getElementById(id) { return id === 'liveErrBody' ? body : id === 'liveLogList' ? list : null; } },
  LIVE_LOGS: [{ time: '', level: 'INFO', logger: 'x', message: 'ok', request_id: "');alert(1);//" }],
  LIVE_LEVELS: [], LIVE_LOG_LEVELS: [], LIVE_LOG_COUNTS: {}, LIVE_LOG_QUERY: '', LIVE_LOG_PAUSED: false,
  LIVE_LOG_SCROLL: false, LIVE_LEVEL_COLORS: {}, SHOW_HINTS: false,
  esc(s) { return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, '&#39;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); },
  setLiveLogQuery() {},
};
vm.runInNewContext(fn + '; renderLiveLogs();', context);
if (/onclick=[^>]*setLiveLogQuery/.test(body.innerHTML) || !body.innerHTML.includes('data-req=')) process.exit(1);
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/studio.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_log_config_and_errors_render_user_text_escaped(self):
        self.assertIn("function renderLiveLogConfig()", self.js)
        render_config = self.js.split("function renderLiveLogConfig()", 1)[1].split("const _stOrigRenderAll", 1)[0]
        self.assertIn("esc(f.what)", render_config)
        self.assertIn("esc(f.why)", render_config)
        self.assertIn("esc(f.fix)", render_config)

    def test_lesson_chips_use_lesson_urls_external_links(self):
        self.assertIn('const LESSON_BASE_URL = "https://myanjini.github.io/fastapi-rest-api/";', self.js)
        self.assertIn("const LESSON_URLS = {", self.js)
        helper = self.js.split("function lessonChip(", 1)[1].split("function copyStudioText(", 1)[0]
        self.assertIn('target="_blank"', helper)
        self.assertIn('rel="noopener noreferrer"', helper)
        self.assertIn("LESSON_URLS[key] || LESSON_BASE_URL", helper)
        render_testmap = self.js.split("function renderTestMap(", 1)[1].split("function renderEnvFlow(", 1)[0]
        render_envflow = self.js.split("function renderEnvFlow(", 1)[1].split("/* ================== API 추적", 1)[0]
        render_logcfg = self.js.split("function renderLiveLogConfig()", 1)[1].split("const _stOrigRenderAll", 1)[0]
        self.assertIn("lessonChip(n.lesson", render_testmap)
        self.assertIn("lessonChip(f.lesson", render_envflow)
        self.assertIn("lessonChip(f.lesson", render_logcfg)

    def test_uncovered_endpoints_use_muted_text_and_red_dot(self):
        render_testmap = self.js.split("function renderTestMap(", 1)[1].split("function renderEnvFlow(", 1)[0]
        self.assertIn("testmap-uncovered", render_testmap)
        self.assertIn('background:var(${ep.covered ? "--green" : "--red"})', render_testmap)
        added_css = self.css.split("/* day4:start */", 1)[1].split("/* day4:end */", 1)[0]
        self.assertIn(".testmap-uncovered", added_css)
        self.assertIn(".testmap-uncovered, .testmap-uncovered .mini-chip { color: var(--muted); }", added_css)
        dot = added_css.split(".testmap-dot", 1)[1].split("}", 1)[0]
        self.assertNotIn("color:", dot)


class XraySnippetTests(unittest.TestCase):
    def test_upgrade_flowchart_keeps_full_tokens(self):
        data = codemap_xray.dissect_function(
            SAMPLE, "alembic/versions/0001_create_books.py", "upgrade", 14
        )
        codes = [n["code"] for n in data["flowchart"]]
        joined = "\n".join(codes)
        self.assertIn("nullable=False", joined)
        self.assertFalse(any(("nullable=Fals" in c) and ("nullable=False" not in c) for c in codes))

    def test_clip_does_not_split_identifier(self):
        out = codemap_xray._clip_snippet("id=nullable=False", 15)
        self.assertTrue(out.endswith("…"))
        self.assertNotIn("nullable=Fals…", out)
        self.assertNotIn("nullable=Fal…", out)


class Day5UiStringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")
        cls.audit = cls.js.split("function renderAudit()", 1)[1].split("/* ================== 내장 API 샌드박스", 1)[0]
        cls.day5_css = "\n".join(re.findall(r"/\* day5:start \*/(.*?)/\* day5:end \*/", cls.css, re.S))

    def test_case28_renderAudit_uses_what_lesson_verdict_and_esc(self):
        for token in ("it.what", "it.lesson", "it.verdict", "by_lesson", "suspected", "esc("):
            self.assertIn(token, self.audit)
        for token in ("무엇인가요?", "왜 위험한가요?", "어떻게 고치나요?", 'data-jump="${esc(it.file)}"', "lessonChip(it.lesson)"):
            self.assertIn(token, self.audit)
        self.assertIn('String(it.fix || "").split("\\n")', self.audit)
        self.assertIn('<pre class="mini-pre mono">${esc(fixCode)}</pre>', self.audit)
        self.assertNotRegex(self.audit, r"onclick\s*=\s*['\"][^'\"]*esc\(")

    def test_low_severity_uses_muted_token(self):
        self.assertIn(".sev-LOW { color: var(--muted); border-color: var(--muted); }", self.day5_css)
        self.assertIn(".sev-text.sev-LOW { color: var(--muted); }", self.day5_css)

    def test_u1_day5_css_has_no_hex_literals(self):
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.day5_css))

    def test_u2_day5_audit_render_has_no_emoji(self):
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", self.audit))

    def test_u3_no_external_resources(self):
        for content in (self.html, self.css, self.js):
            self.assertIsNone(re.search(r"(?:<script[^>]+src|<link[^>]+href|@import|url\()\s*['\"]?https?://", content, re.I))

    def test_u4_deep_tab_selector_still_modal_scoped(self):
        body = self.js.split("async function loadDeepTab(", 1)[1].split("function setAuthFilter", 1)[0]
        self.assertIn('querySelectorAll("#deepBg .stab")', body)
        self.assertNotIn('querySelectorAll(".stab")', body)

    def test_u5_audit_lesson_links_and_no_glow_shadow(self):
        helper = self.js.split("function lessonChip(", 1)[1].split("function copyStudioText(", 1)[0]
        self.assertIn('rel="noopener noreferrer"', helper)
        self.assertIn('target="_blank"', helper)
        self.assertNotIn("box-shadow", self.day5_css)
        for url in ("s9/p29/s9-p29-01.html", "s9/p30/s9-p30-01.html", "s9/p31/s9-p31-01.html", "s9/p32/s9-p32-01.html", "s10/p33/s10-p33-01.html", "s10/p34/s10-p34-01.html", "s10/p35/s10-p35-01.html"):
            self.assertIn(url, self.js)


class LiveBadgeWidgetTests(unittest.TestCase):
    def test_live_badge_and_hover_widget_in_all_tiers(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            self.assertIn('id="liveBadge"', html, tier)
            self.assertIn('id="liveStatusWidget"', html, tier)
            for token in (
                'data-state="connected"',
                'data-state="error"',
                'data-state="disconnected"',
                "초록색 · 실시간 감시",
                "주황색 · 연결 오류",
                "빨간색 · 연결 끊김",
            ):
                self.assertIn(token, html, (tier, token))

    def test_live_badge_css_colors_and_hover_rules(self):
        css, _ = fl.read_static("/static/css/map.css")
        text = css.decode("utf-8")
        for token in (
            "--live-connected:",
            "--live-error:",
            "--live-disconnected:",
            '.live-badge[data-live-state="connected"]',
            '.live-badge[data-live-state="error"]',
            '.live-badge[data-live-state="disconnected"]',
            ".live-status-widget",
            ".live-badge:hover .live-status-widget",
        ):
            self.assertIn(token, text, token)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_live_status_transitions_in_poll_changes(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const slice = source.slice(
  source.indexOf('const LIVE_STATUS_META ='),
  source.indexOf('function populateApiSelect()')
);

function makeRow(state) {
  const classes = new Set();
  return {
    dataset: { state },
    classList: {
      toggle(cls, on) { if (on) classes.add(cls); else classes.delete(cls); },
      contains(cls) { return classes.has(cls); },
    },
  };
}

const rows = [makeRow('connected'), makeRow('error'), makeRow('disconnected')];
const cur = { textContent: '', dataset: {} };
const meta = { textContent: '' };
const attrs = {};
const badge = {
  id: 'liveBadge',
  dataset: {},
  hasAttribute(k) { return k in attrs; },
  setAttribute(k, v) { attrs[k] = v; },
  querySelector(sel) {
    if (sel === '.live-status-widget') return {};
    if (sel === '#liveWidgetCurrent') return cur;
    if (sel === '#liveWidgetMeta') return meta;
    return null;
  },
  querySelectorAll(sel) { return sel === '.live-widget-row' ? rows : []; },
};

const responses = [
  async () => ({ ok: true, status: 200, json: async () => ({ fingerprint: 'fp1' }) }),
  async () => ({ ok: false, status: 500, json: async () => ({ error: 'boom' }) }),
  async () => { throw new TypeError('Failed to fetch'); },
  async () => { throw new TypeError('Failed to fetch'); },
  async () => ({ ok: true, status: 200, json: async () => ({ fingerprint: 'fp1' }) }),
];

const context = {
  LAST_FP: '',
  DATA: { files: [] },
  navigator: { onLine: true },
  document: {
    hidden: false,
    getElementById(id) { return id === 'liveBadge' ? badge : null; },
    querySelector(sel) { return sel === '.live-badge' ? badge : null; },
    addEventListener() {},
  },
  window: { addEventListener() {} },
  fetch: async () => responses.shift()(),
  setTimeout,
  clearTimeout,
  AbortController,
  showToast() {},
};

vm.runInNewContext(slice, context);

(async () => {
  await context.pollChanges();
  if (badge.dataset.liveState !== 'connected' || !rows[0].classList.contains('is-active')) process.exit(11);

  await context.pollChanges();
  if (badge.dataset.liveState !== 'error' || !rows[1].classList.contains('is-active')) process.exit(12);

  await context.pollChanges();
  if (badge.dataset.liveState !== 'error') process.exit(13);

  await context.pollChanges();
  if (badge.dataset.liveState !== 'disconnected' || !rows[2].classList.contains('is-active')) process.exit(14);

  await context.pollChanges();
  if (badge.dataset.liveState !== 'connected' || !rows[0].classList.contains('is-active')) process.exit(15);
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/map.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


class GlossaryPipelineUiTests(unittest.TestCase):
    def test_glossary_backend_includes_matched_files(self):
        chapters = codemap.build_project_glossary(SAMPLE)
        self.assertEqual(len(chapters), 6)
        ids = {c["id"] for c in chapters}
        self.assertEqual(ids, {"decorator", "type_hint", "depends_yield", "def_async", "class_inherit", "import_pkg"})
        for ch in chapters:
            self.assertIn("matched_files", ch)
            self.assertIsInstance(ch["matched_files"], list)
            for ex in ch["examples"]:
                self.assertIn(ex["file"], ch["matched_files"])

    def test_glossary_modal_pipeline_markup_css_and_js(self):
        for tier in ("map", "xray", "studio"):
            html = fl.render_page(tier)
            self.assertIn('class="modal gloss-modal"', html, tier)
            self.assertIn('class="modal-body gloss-modal-body"', html, tier)

        css = fl.read_static("/static/css/map.css")[0].decode("utf-8")
        for tok in (".gloss-shell", ".gloss-nav", ".gloss-step-btn", ".gloss-visual-box", ".gv-lifecycle", ".gloss-filter-tag"):
            self.assertIn(tok, css, tok)

        js = fl.read_static("/static/js/map.js")[0].decode("utf-8")
        for tok in (
            "const GLOSSARY_PIPELINE =",
            "function formatGlossaryText(",
            "function buildGlossaryVisual(",
            "function highlightGlossaryOnMap(",
            "function clearGlossaryHighlight(",
            'data-gloss-jump=',
            'data-gloss-map=',
        ):
            self.assertIn(tok, js, tok)
        # No unsafe inline onclick with esc() inside glossary render
        gloss_js = js.split("const GLOSSARY_PIPELINE =", 1)[1].split("function closeGlossary()", 1)[0]
        self.assertNotRegex(gloss_js, r"onclick\s*=\s*['\"][^'\"]*esc\(")


class Day6UiStringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")
        cls.report = cls.js.split("function renderAuditReport(", 1)[1].split("async function copyAuditReportMd(", 1)[0]
        cls.copy_md = cls.js.split("async function copyAuditReportMd()", 1)[1].split("/* ================== 내장 API 샌드박스", 1)[0]
        cls.day6_css = "\n".join(re.findall(r"/\* day6:start \*/(.*?)/\* day6:end \*/", cls.css, re.S))

    def test_case20_audit_modal_has_report_tabs_and_scoped_selector(self):
        self.assertIn('data-atab="findings"', self.html)
        self.assertIn('data-atab="report"', self.html)
        self.assertIn("진단 결과", self.html)
        self.assertIn("진단·조치 결과표", self.html)
        body = self.js.split("function loadAuditTab(", 1)[1].split("async function loadAudit(", 1)[0]
        self.assertIn('querySelectorAll("#auditBg .stab[data-atab]")', body)
        self.assertNotIn('querySelectorAll(".stab")', body)

    def test_case20_report_toolbar_and_safe_rendering(self):
        self.assertIn('data-report-scope="security"', self.report)
        self.assertIn('data-report-scope="all"', self.report)
        self.assertIn('data-report-copy="1"', self.report)
        self.assertIn("/api/diagnosis_report?format=csv&scope=", self.report)
        self.assertIn("/api/diagnosis_report?format=md&scope=", self.report)
        self.assertIn("download", self.report)
        self.assertIn("표에 넣을 진단이 없습니다.", self.report)
        self.assertIn("esc(", self.report)
        for mapping in ('"높음": "risk-high"', '"중간": "risk-mid"', '"낮음": "risk-low"'):
            self.assertIn(mapping, self.report)
        self.assertIn('c === "위험도"', self.report)
        self.assertIn("${esc(value)}", self.report)
        for rule in (".risk-high { color: var(--red); }", ".risk-mid { color: var(--gold); }", ".risk-low { color: var(--muted); }"):
            self.assertIn(rule, self.day6_css)
        self.assertIn("copyStudioText(", self.copy_md)
        self.assertIn('Markdown 표를 복사했습니다.', self.copy_md)
        self.assertNotRegex(self.report, r"onclick\s*=\s*['\"][^'\"]*esc\(")

    def test_case20_audit_tab_delegation_uses_data_attrs(self):
        top = self.js.split("document.addEventListener(\"click\", (e) => {", 1)[1].split("function closeStudioModal", 1)[0]
        self.assertIn('closest("#auditBg .stab[data-atab]")', top)
        self.assertIn("loadAuditTab(aTab.dataset.atab)", top)
        self.assertIn('closest("[data-report-scope]")', top)
        self.assertIn('closest("[data-report-copy]")', top)

    def test_u1_day6_css_has_no_hex_literals(self):
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.day6_css))

    def test_u2_day6_report_render_has_no_emoji(self):
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", self.report + self.copy_md))


class ImproveCoreUiStringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")
        cls.improve_css = "\n".join(
            re.findall(r"/\* improve-core:start \*/(.*?)/\* improve-core:end \*/", cls.css, re.S)
        )
        cls.audit = cls.js.split("function renderAudit()", 1)[1].split("const RULE_CAT_GROUPS", 1)[0]
        cls.rules = cls.js.split("const RULE_CAT_GROUPS", 1)[1].split("function setAuditReportScope", 1)[0]
        cls.access_helper = cls.js.split("function accessSummary(", 1)[1].split("function copyStudioText(", 1)[0]

    def test_rules_tab_marker_search_and_filter(self):
        self.assertIn('data-atab="rules"', self.html)
        self.assertIn("규칙 도감", self.html)
        self.assertIn('id="rulesSearch"', self.rules)
        self.assertIn('data-rule-cat="${esc(key)}"', self.rules)
        for cat in ("ALL", "SEC", "TOC", "ENV", "LOG", "DTT"):
            self.assertIn(f'"{cat}"', self.rules)
        self.assertIn("function renderRuleRow", self.rules)
        self.assertIn("lessonChip(r.lesson)", self.rules)
        self.assertIn("강의 없음", self.rules)
        self.assertIn("finding_count", self.rules)
        self.assertIn("없음", self.rules)

    def test_rules_tab_delegation_and_scoped_selector(self):
        body = self.js.split("function loadAuditTab(", 1)[1].split("async function loadAudit(", 1)[0]
        self.assertIn('querySelectorAll("#auditBg .stab[data-atab]")', body)
        self.assertIn('tab === "rules"', body)
        self.assertNotIn('querySelectorAll(".stab")', body)
        top = self.js.split('document.addEventListener("click", (e) => {', 1)[1].split("function closeStudioModal", 1)[0]
        self.assertIn('closest("[data-rule-toggle]")', top)
        self.assertIn('closest("[data-rule-cat]")', top)
        self.assertIn('closest("#rulesSearch")', self.js)

    def test_access_summary_rendering_and_status_pill_jump(self):
        for token in ("ep.access_summary", "ep.access_file", "ep.access_line"):
            self.assertIn(token, self.access_helper)
        auth = self.js.split('if (DEEP_TAB === "auth")', 1)[1].split('if (DEEP_TAB === "contract")', 1)[0]
        self.assertIn("${accessSummary(ep)}", auth)
        contract = self.js.split('if (DEEP_TAB === "contract")', 1)[1].split('if (DEEP_TAB === "db")', 1)[0]
        self.assertIn("${accessSummary(c)}", contract)
        self.assertIn('data-jump="${esc(sc.file)}" data-line="${Number(sc.line) || 1}"', contract)
        self.assertIn('title="${esc(desc + loc)}"', contract)
        self.assertNotRegex(contract, r"onclick\s*=\s*['\"][^'\"]*esc\(")

    def test_caveat_line_for_suspected(self):
        self.assertIn('it.verdict === "suspected" && it.caveat', self.audit)
        self.assertIn("이 경우엔 괜찮을 수도 있어요:", self.audit)
        self.assertIn("${esc(it.caveat)}", self.audit)

    def test_improve_core_css_block_has_no_hex_or_emoji(self):
        self.assertTrue(self.improve_css.strip())
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.improve_css))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", self.improve_css))

    def test_new_render_strings_have_no_emoji(self):
        added = "\n".join((self.audit, self.rules, self.access_helper))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", added))

    def test_new_onclick_esc_stays_zero(self):
        expected = {"map.js": 10, "studio.js": 20, "xray.js": 8}
        for name, want in expected.items():
            text = (REPO / "devtools/frontend/js" / name).read_text(encoding="utf-8")
            got = len([ln for ln in text.splitlines() if re.search(r"onclick=.*esc\(", ln)])
            self.assertLessEqual(got, want, name)
        for body in (self.audit, self.rules, self.access_helper):
            self.assertNotRegex(body, r"onclick\s*=\s*['\"][^'\"]*esc\(")

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_rules_render_filters_and_toggles(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const slice = source.slice(source.indexOf('const RULE_CAT_GROUPS'), source.indexOf('function setAuditReportScope'));
const body = { innerHTML: '' };
const list = { innerHTML: '' };
const context = {
  RULES_DATA: { total: 3, rules: [
    { id: 'SEC-001', category: 'SEC', catches: '하드코딩 비밀', limits: '환경변수', fix: 'env', lesson: 'P30', finding_count: 2, findings: [{ file: 'app/x.py', line: 3, severity: 'HIGH', title: '비밀' }] },
    { id: 'DES-001', category: 'DES', catches: '긴 함수', limits: '복잡도', fix: '분리', lesson: '', finding_count: 0, findings: [] },
    { id: 'TST-001', category: 'TST', catches: '테스트 없음', limits: '모킹', fix: '추가', lesson: 'P35', finding_count: 0, findings: [] },
  ] },
  RULES_QUERY: '', RULES_CAT: 'ALL', RULES_EXPANDED: new Set(),
  document: { getElementById(id) { return id === 'auditBody' ? body : id === 'rulesList' ? list : null; } },
  esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); },
  lessonChip(code) { return '<a class="mini-chip lesson-chip" href="#">' + code + '</a>'; },
};
vm.runInNewContext(slice, context);
context.renderRules();
if (!/SEC-001/.test(list.innerHTML) || !/DES-001/.test(list.innerHTML)) process.exit(1);
if (/onclick=/.test(list.innerHTML)) process.exit(2);
context.setRulesCategory('DTT');
if (/SEC-001/.test(list.innerHTML) || !/DES-001/.test(list.innerHTML) || !/TST-001/.test(list.innerHTML)) process.exit(3);
context.setRulesQuery('테스트');
if (!/TST-001/.test(list.innerHTML) || /DES-001/.test(list.innerHTML)) process.exit(4);
context.setRulesCategory('ALL');
context.setRulesQuery('');
context.toggleRule('SEC-001');
if (!/data-jump="app\/x.py"/.test(list.innerHTML) || !/한계/.test(list.innerHTML)) process.exit(5);
context.toggleRule('SEC-001');
if (!/없음/.test(list.innerHTML)) process.exit(6);
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/studio.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


class UiPolishFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/map.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/map.js").read_text(encoding="utf-8")
        cls.polish_css = "\n".join(
            re.findall(r"/\* ui-polish:start \*/(.*?)/\* ui-polish:end \*/", cls.css, re.S)
        )

    def test_tokens_wrap_focus_reduced_motion_and_common_classes(self):
        for tok in (
            "--space-1:", "--space-2:", "--space-3:", "--space-4:", "--space-5:",
            "--ctrl-y:", "--ctrl-x:",
            "--fs-title:", "--fs-body:", "--fs-desc:", "--fs-meta:", "--fs-code:", "--fs-score:",
            "word-break: keep-all",
            ":focus-visible",
            "prefers-reduced-motion: reduce",
            ".sec-head", ".disclose", ".empty-state", ".caveat", ".cell-clip",
            "table.mini-table", ".mini-chip", ".sec-box", ".btn-ghost", ".line-jump", ".text-path",
        ):
            self.assertIn(tok, self.css, tok)

    def test_ui_polish_block_has_no_hex_and_neon_removed(self):
        self.assertTrue(self.polish_css.strip())
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.polish_css))
        for bad in ("rgba(0, 229, 255, 0.45)", "#d8f8ff", "#ffe57f"):
            self.assertNotIn(bad, self.css, bad)

    def test_no_forbidden_symbols_or_inline_white_titles(self):
        for name, content in (("index.html", self.html), ("map.js", self.js)):
            self.assertIsNone(re.search(r"[📂↻①②③④⑤⑥⑦⑧]", content), name)
        self.assertIsNone(re.search(r"color\s*:\s*#fff(?:fff)?\b", self.html, re.I))
        self.assertIsNone(re.search(r'class="swatch"\s+style="background:#', self.html))

    def test_fixed_korean_copy_and_xray_tabs(self):
        for tok in ("빈 패키지 파일 숨김", "기본키", "외래키"):
            self.assertIn(tok, self.html, tok)
        for tab in ("실행 순서", "값이 바뀌는 과정", "한 줄씩 읽기", "DB 질문으로 번역", "이 함수가 부르는 함수"):
            self.assertIn(tab, self.html, tab)
        for tok in ("지도를 불러오지 못했습니다", "다시 시도", "이 프로젝트에서 테이블 설계를 찾지 못했습니다", "기본키"):
            self.assertIn(tok, self.js, tok)

    def test_subtitles_have_no_jargon(self):
        subtitles = "\n".join(re.findall(r'class="modal-subtitle"[^>]*>(.*?)</div>', self.html, re.S))
        self.assertTrue(subtitles.strip())
        for jargon in ("SQLi", "N+1", "Drift", "Alembic", "logclean"):
            self.assertNotIn(jargon, subtitles, jargon)

    def test_keyboard_and_aria_markers(self):
        self.assertIn('id="btnMore" aria-expanded="false"', self.html)
        self.assertIn('card.setAttribute("tabindex", "0")', self.js)
        self.assertIn('setAttribute("aria-expanded"', self.js)
        self.assertIn('.closest(".stab, .xtab, .dtab")', self.js)
        self.assertIn('[data-map-retry]', self.js)
        self.assertIn('[data-drawer-file]', self.js)

    def test_map_js_neon_and_link_pill_removed(self):
        for bad in ('fill="#00E5FF"', "drop-shadow(0 0 8px #00E5FF)", "#556680", "#8dffbe", "#e0aaff", "link-pill"):
            self.assertNotIn(bad, self.js, bad)
        svg_fn = self.js.split("function renderSvgEdges(", 1)[1].split("function applyHighlightState(", 1)[0]
        self.assertNotIn("#00E5FF", svg_fn)
        gloss_js = self.js.split("const GLOSSARY_PIPELINE =", 1)[1].split("function closeGlossary()", 1)[0]
        self.assertNotIn("btn-primary", gloss_js)
        self.assertNotIn("STEP ", gloss_js)
        self.assertIn('<details class="disclose', gloss_js)

    def test_preserved_existing_decisions(self):
        self.assertIn("border-top: 3px solid var(--lane-color);", self.css)
        self.assertIn(".node-card.dim { opacity: 1;", self.css)
        self.assertIn('id="btnMore"', self.html)
        self.assertIn("더 보기", self.html)
        self.assertIn("border-left: 2px solid var(--accent);", self.css)
        self.assertIn("function makeCurvePath(", self.js)
        self.assertIn('word-break:break-all;" id="dPath"', self.html)

    def test_onclick_esc_within_caps(self):
        caps = {"studio.js": 20, "map.js": 10, "xray.js": 8}
        for name, cap in caps.items():
            text = (REPO / "devtools/frontend/js" / name).read_text(encoding="utf-8")
            got = len([ln for ln in text.splitlines() if re.search(r"onclick=.*esc\(", ln)])
            self.assertLessEqual(got, cap, name)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_loadmap_failure_shows_persistent_empty_state_until_success(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const slice = source.slice(
  source.indexOf('const LIVE_STATUS_META ='),
  source.indexOf('function populateApiSelect()')
);

const subStats = { textContent: '스캔 중...', innerHTML: '' };
const children = [];
const mapViewport = {
  appendChild(el) { children.push(el); return el; },
};
let removed = false;
const els = { subStats, mapViewport };
const responses = [
  async () => ({ ok: false, status: 500 }),
  async () => { throw new Error('offline'); },
  async () => ({ ok: true, status: 200, json: async () => ({ files: [], models: [], endpoints: [], lanes: [], edges: [], stats: {} }) }),
];
let rendered = 0;
const context = {
  DATA: null, SELECTED_FILE: null, ACTIVE_TRACE: null, CODE_CACHE: {}, LAST_FP: '',
  navigator: { onLine: true },
  document: {
    hidden: false,
    getElementById(id) { return els[id] || null; },
    querySelector() { return null; },
    createElement(tag) {
      const node = {
        tagName: tag, id: '', className: '', innerHTML: '',
        remove() { removed = true; delete els[this.id]; },
      };
      return new Proxy(node, {
        set(t, k, v) { t[k] = v; if (k === 'id' && v) els[v] = node; return true; },
      });
    },
    addEventListener() {},
  },
  window: { addEventListener() {} },
  fetch: async () => responses.shift()(),
  esc(s) { return String(s ?? ''); },
  loadLocalState() {}, ensureCanvasPositions() {}, ensureErdPositions() {},
  visibleFiles() { return []; }, populateApiSelect() {}, renderAll() { rendered++; },
  renderDrawer() {}, renderTraceDock() {}, clearTrace() {}, showToast() {},
  setTimeout, clearTimeout, AbortController,
};
vm.runInNewContext(slice, context);
(async () => {
  await context.loadMap(false);
  if (subStats.textContent.includes('스캔 중')) process.exit(11);
  if (!els.mapLoadError || !els.mapLoadError.innerHTML.includes('지도를 불러오지 못했습니다') || !els.mapLoadError.innerHTML.includes('data-map-retry')) process.exit(12);
  await context.loadMap(true);
  if (!els.mapLoadError || removed) process.exit(13);
  await context.loadMap(true);
  if (!removed || rendered !== 1) process.exit(14);
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/map.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_keyboard_and_more_menu_aria_behavior(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const moreSlice = source.slice(source.indexOf('function syncMoreMenuAria('), source.indexOf('function showToast('));
const keySlice = source.slice(source.indexOf('document.addEventListener("keydown"'), source.indexOf('initShowHints();'));

let moreOpen = false;
const moreAttrs = {};
const btnMore = { setAttribute(k, v) { moreAttrs[k] = v; } };
const moreWrap = {
  classList: {
    toggle(c) { moreOpen = !moreOpen; return moreOpen; },
    remove() { moreOpen = false; },
    contains() { return moreOpen; },
  },
  contains() { return false; },
};
const listeners = {};
const glossBg = { classList: { contains() { return false; } } };
const ctx = {
  document: {
    getElementById(id) { return id === 'btnMore' ? btnMore : id === 'moreWrap' ? moreWrap : id === 'glossaryBg' ? glossBg : null; },
    addEventListener(ev, fn) { listeners[ev] = fn; },
  },
  ACTIVE_TRACE: null, SELECTED_FILE: null, SELECTED_ERD_MODEL: null, GLOSSARY_HIGHLIGHT: null,
  loadMap() {}, selectFile() {}, closeGlossary() {}, clearTrace() {}, closeDrawer() {}, clearGlossaryHighlight() {}, stepGlossaryChapter() {},
};
vm.runInNewContext(moreSlice + '\n' + keySlice, ctx);

ctx.toggleMoreMenu();
if (moreAttrs['aria-expanded'] !== 'true') process.exit(21);
ctx.closeMoreMenu();
if (moreAttrs['aria-expanded'] !== 'false') process.exit(22);

let cardClicked = 0;
const card = {
  closest(sel) { return sel.includes('.node-card') ? card : null; },
  click() { cardClicked++; },
};
listeners.keydown({ key: 'Enter', target: card, preventDefault() {} });
listeners.keydown({ key: ' ', target: card, preventDefault() {} });
if (cardClicked !== 2) process.exit(23);

let t2Focused = 0, t2Clicked = 0;
const makeTab = (onFocus, onClick) => {
  const t = {
    classList: { contains(c) { return c === 'stab'; } },
    closest(sel) { return sel.includes('.stab') ? t : null; },
    focus() { onFocus(); },
    click() { onClick(); },
  };
  return t;
};
const t1 = makeTab(() => {}, () => {});
const t2 = makeTab(() => { t2Focused++; }, () => { t2Clicked++; });
const bar = { querySelectorAll(sel) { return sel === '.stab' ? [t1, t2] : []; } };
t1.parentElement = bar;
t2.parentElement = bar;
listeners.keydown({ key: 'ArrowRight', target: t1, preventDefault() {} });
if (t2Focused !== 1 || t2Clicked !== 1) process.exit(24);
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/map.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


class UiPolishAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")
        cls.audit = cls.js.split("function renderAudit()", 1)[1].split("const RULE_CAT_GROUPS", 1)[0]
        cls.rules = cls.js.split("const RULE_CAT_GROUPS", 1)[1].split("function setAuditReportScope", 1)[0]
        cls.report = cls.js.split("function renderAuditReport(", 1)[1].split("async function copyAuditReportMd", 1)[0]
        cls.top = cls.js.split('document.addEventListener("keydown", (e) => {', 1)[1].split("function closeStudioModal", 1)[0]

    def test_rule_row_keyboard_skips_lesson_link(self):
        head = self.top.split("if (ruleHead", 1)[1].split("{", 1)[0]
        self.assertIn('.lesson-chip', head)

    def test_report_table_keep_all_and_nowrap_columns(self):
        day6 = self.css.split("/* day6:start */", 1)[1].split("/* day6:end */", 1)[0]
        self.assertIn("keep-all", day6)
        self.assertNotIn("word-break: break-word", day6)
        self.assertIn("nowrap-col", day6)
        self.assertIn("report-table-wrap", self.css)
        self.assertNotIn("min-width: 980px", self.css)

    def test_report_cells_clip_and_empty_state(self):
        self.assertIn('class="cell-clip"', self.report)
        self.assertIn('data-clip', self.report)
        for col in ("진단 근거", "조치 내용", "확인 방법(테스트)"):
            self.assertIn(col, self.report)
        self.assertIn('split(", ")', self.report)
        self.assertIn('class="empty-state"', self.report)
        self.assertNotIn('class="score-hero"', self.report)
        self.assertIn('class="sec-head"', self.report)
        self.assertIn('class="btn btn-ghost"', self.report)

    def test_rules_use_sec_head_search_and_muted_empty(self):
        self.assertIn('class="sec-head"', self.rules)
        self.assertNotIn('class="score-hero"', self.rules)
        self.assertIn('id="rulesSearch"', self.rules)
        self.assertIn('class="field-input"', self.rules)
        self.assertIn('class="rule-count is-empty">없음', self.rules)
        self.assertNotIn('mini-chip rule-count" style="color:var(--muted);">없음', self.rules)

    def test_rule_row_keyboard_toggle_markers(self):
        self.assertIn('data-rule-toggle="${esc(id)}"', self.rules)
        self.assertIn('tabindex="0"', self.rules)
        self.assertIn('role="button"', self.rules)
        self.assertIn('aria-expanded="${open}"', self.rules)
        self.assertIn('closest("[data-rule-toggle]")', self.top)
        self.assertIn('e.key === "Enter" || e.key === " "', self.top)
        self.assertIn("preventDefault()", self.top)
        self.assertIn("toggleRule(ruleHead.dataset.ruleToggle)", self.top)
        self.assertIn('document.querySelectorAll("#rulesList [data-rule-toggle]")', self.js)
        self.assertIn(".focus()", self.js)

    def test_finding_what_open_why_how_folded(self):
        card = self.audit.split("filtered.map(it =>", 1)[1]
        what_i = card.index("무엇인가요?")
        details_i = card.index('<details class="disclose">')
        self.assertLess(what_i, details_i)
        folded = card[details_i:]
        self.assertIn("이유와 고치는 법 보기", folded)
        self.assertIn("왜 위험한가요?", folded)
        self.assertIn("어떻게 고치나요?", folded)

    def test_caveat_outside_disclose(self):
        card = self.audit.split("filtered.map(it =>", 1)[1]
        self.assertGreater(card.index('class="caveat"'), card.index("</details>"))
        self.assertIn("이 경우엔 괜찮을 수도 있어요:", card)

    def test_finding_head_korean_severity(self):
        self.assertIn('SEV_KO = { CRITICAL: "치명", HIGH: "높음", MEDIUM: "중간", LOW: "낮음" }', self.rules)
        self.assertIn("SEV_KO[it.severity]", self.audit)
        self.assertNotIn('>${esc(it.severity)}</span>', self.audit)
        self.assertIn('치명 <b class="sev-text', self.audit)
        self.assertIn('class="audit-filters"', self.audit)

    def test_studio_css_no_sec_box_and_ui_polish_no_hex(self):
        self.assertIsNone(re.search(r"\.sec-box\s*\{", self.css))
        ui = "\n".join(
            re.findall(r"/\* ui-polish:start \*/(.*?)/\* ui-polish:end \*/", self.css, re.S)
        )
        self.assertTrue(ui.strip())
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", ui))




class UiPolishDeepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.studio_css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.studio_js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")
        cls.xray_css = (REPO / "devtools/frontend/css/xray.css").read_text(encoding="utf-8")
        cls.xray_js = (REPO / "devtools/frontend/js/xray.js").read_text(encoding="utf-8")

    def test_auth_badges_and_pipe_box_drop_neon_and_3px_top_border(self):
        for sel in (".auth-AUTH_REQUIRED", ".auth-RBAC_OR_OWNER"):
            rule = self.studio_css.split(sel, 1)[1].split("}", 1)[0]
            self.assertNotIn("#ffd600", rule)
            self.assertNotIn("#e040fb", rule)
            self.assertIn("transparent", rule)
        pipe_rule = self.studio_css.split(".pipe-box", 1)[1].split("}", 1)[0]
        self.assertNotIn("border-top: 3px", pipe_rule)
        self.assertNotIn("#101723", pipe_rule)
        self.assertIn("border-radius: 6px", pipe_rule)

    def test_studio_css_has_no_neon_hex_and_ui_polish_blocks_have_no_hex(self):
        for bad in ("#00e676", "#ffd600", "#ff5252", "#69f0ae", "#ffd180", "#e040fb"):
            self.assertNotIn(bad, self.studio_css)
        for name, css in (("studio.css", self.studio_css), ("xray.css", self.xray_css)):
            blocks = re.findall(r"/\* ui-polish:start \*/(.*?)/\* ui-polish:end \*/", css, re.S)
            self.assertTrue(blocks, name)
            self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", "\n".join(blocks)), name)

    def test_access_summary_toggle_and_contract_status_jump_preserved(self):
        helper = self.studio_js.split("function accessSummary(", 1)[1].split("function copyStudioText(", 1)[0]
        self.assertIn('data-jump="${esc(file)}" data-line="${line}"', helper)
        self.assertIn('data-access-toggle="1"', helper)
        self.assertIn("더 보기", helper)
        self.assertNotIn("title=", helper)
        contract = self.studio_js.split('if (DEEP_TAB === "contract")', 1)[1].split('if (DEEP_TAB === "db")', 1)[0]
        self.assertIn('data-jump="${esc(sc.file)}" data-line="${Number(sc.line) || 1}"', contract)
        self.assertIn('<details class="disclose"', contract)

    def test_testmap_and_outbound_drop_chip_soup_and_neon_coverage(self):
        testmap = self.studio_js.split("function renderTestMap(", 1)[1].split("function renderEnvFlow(", 1)[0]
        ep_block = testmap.split("(ep.tests || []).map(", 1)[1].split("엔드포인트", 1)[0]
        self.assertNotIn("mini-chip", ep_block)
        self.assertIn("testmap-via", ep_block)
        outbound = self.studio_js.split('if (DEEP_TAB === "outbound")', 1)[1].split("function renderTestMap(", 1)[0]
        self.assertNotIn("#69f0ae", outbound)
        self.assertNotIn("#ffd180", outbound)
        self.assertIn('<details class="disclose"', outbound)
        self.assertIn('class="testmap-row', outbound)
        self.assertNotIn("⬜", outbound)

    def test_db_envflow_sandbox_and_logs_use_disclose_and_empty_state(self):
        db_tab = self.studio_js.split('if (DEEP_TAB === "db")', 1)[1].split('if (DEEP_TAB === "outbound")', 1)[0]
        self.assertIn('<details class="disclose"', db_tab)
        self.assertIn('class="empty-state"', db_tab)
        envflow = self.studio_js.split("function renderEnvFlow(", 1)[1].split("/* ================== API 추적", 1)[0]
        self.assertIn("renderClipText(", envflow)
        self.assertIn('class="empty-state"', envflow)
        sandbox = self.studio_js.split("async function loadSandboxSpec(", 1)[1].split("/* ================== DB 변경 이력", 1)[0]
        self.assertIn('class="empty-state"', sandbox)
        self.assertNotIn("#00e676", sandbox)
        self.assertNotIn("#69f0ae", sandbox)
        logs = self.studio_js.split("function renderLiveLogs()", 1)[1].split("function renderLiveLogConfig()", 1)[0]
        self.assertIn('class="empty-state"', logs)
        self.assertIn('<pre class="mini-pre mono"', logs)

    def test_no_circled_numbers_or_decorative_symbols_in_js(self):
        for name, js in (("studio.js", self.studio_js), ("xray.js", self.xray_js)):
            self.assertIsNone(re.search(r"[\u2460-\u2473↻📂]", js), name)

    def test_xray_tabs_orm_empty_text_tokens_and_tree_active_ring(self):
        for label in ("실행 순서", "값이 바뀌는 과정", "한 줄씩 읽기", "DB 질문으로 번역", "이 함수가 부르는 함수"):
            self.assertIn(label, self.xray_js)
        sql_block = self.xray_js.split('if (XRAY_TAB === "sql")', 1)[1].split('if (XRAY_TAB === "relay")', 1)[0]
        self.assertNotIn("⑤", sql_block)
        self.assertNotIn("#8dffbe", self.xray_js)
        self.assertNotIn("#101723", self.xray_js)
        self.assertNotIn("#101723", self.xray_css)
        self.assertIn(".flow-dot", self.xray_css)
        self.assertIn("flow-dot", self.xray_js)
        active_rule = self.xray_css.split(".tree-file-row.active", 1)[1].split("}", 1)[0]
        self.assertNotIn("rgba(0, 229, 255", active_rule)
        self.assertIn("outline: 2px solid var(--accent)", active_rule)
        meta_rule = self.xray_css.split(".tree-meta-tag", 1)[1].split("}", 1)[0]
        self.assertNotIn("#8beeff", meta_rule)
        self.assertIn("var(--muted)", meta_rule)

    def test_onclick_esc_count_does_not_increase(self):
        limits = {"map.js": 10, "studio.js": 20, "xray.js": 8}
        for name, limit in limits.items():
            text = (REPO / "devtools/frontend/js" / name).read_text(encoding="utf-8")
            got = len([ln for ln in text.splitlines() if re.search(r"onclick=.*esc\(", ln)])
            self.assertLessEqual(got, limit, name)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_access_summary_and_clip_text_render_separate_expand_toggle(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const accFn = source.slice(source.indexOf('function accessSummary('), source.indexOf('function copyStudioText('));
const clipFn = source.slice(source.indexOf('function renderClipText('), source.indexOf('document.addEventListener("click", (e) => {\n  const accessBtn'));
const ctx = {
  esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); },
};
vm.runInNewContext(accFn + '\n' + clipFn, ctx);
const shortHtml = ctx.accessSummary({ access_summary: '누구나 호출할 수 있습니다' });
if (shortHtml.includes('data-access-toggle')) process.exit(1);
const longHtml = ctx.accessSummary({
  access_summary: '로그인한 소유자 또는 관리자만 호출할 수 있습니다 · 권한 검사는 check_owner에서 합니다 · 실패하면 403',
  access_file: 'app/deps.py',
  access_line: 12,
});
if (!longHtml.includes('data-jump="app/deps.py" data-line="12"') || !longHtml.includes('data-access-toggle="1"')) process.exit(2);
const clipHtml = ctx.renderClipText('postgresql+asyncpg://user:pass@db.internal:5432/very_long_database_name_example');
if (!clipHtml.includes('data-clip-toggle="1"') || !clipHtml.includes('env-clip')) process.exit(3);
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/studio.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_testmap_test_names_collapse_into_disclose_without_per_test_icon(self):
        testmap = self.studio_js.split("function renderTestMap(", 1)[1].split("function renderEnvFlow(", 1)[0]
        self.assertIn('class="disclose"', testmap)
        self.assertIn("더 보기", testmap)
        tests_block = testmap.split("(ep.tests || []).map(", 1)[1].split("엔드포인트", 1)[0]
        self.assertNotIn("typeIcon('test')", tests_block)


class UiMapDiagMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/map.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/map.js").read_text(encoding="utf-8")
        cls.diag_css = "\n".join(
            re.findall(r"/\* map-diag:start \*/(.*?)/\* map-diag:end \*/", cls.css, re.S)
        )
        cls.diag_js = "\n".join(
            re.findall(r"/\* map-diag:start \*/(.*?)/\* map-diag:end \*/", cls.js, re.S)
        )

    def test_tiers_keep_diag_toggle_and_markers_studio_only(self):
        m, x, s = fl.render_page("map"), fl.render_page("xray"), fl.render_page("studio")
        for must in ("data-diag-toggle", "진단 보기", 'aria-pressed="false"', "빨간 점은 위험도 높음 이상"):
            self.assertIn(must, s, must)
        for tier_name, html in (("map", m), ("xray", x)):
            for forbidden in ("data-diag-toggle", "진단 보기", "data-diag-count", "diag-dot", "node-ep-public", "빨간 점은 위험도 높음 이상"):
                self.assertNotIn(forbidden, html, (tier_name, forbidden))

    def test_map_diag_markers_contract_and_no_emoji(self):
        card_fn = self.js.split("function buildCardInner(", 1)[1].split("function renderSubbarBadges(", 1)[0]
        erd_fn = self.js.split("function renderErdMode()", 1)[1].split("function drawErdEdges()", 1)[0]
        hl_fn = self.js.split("function applyHighlightState()", 1)[1].split("function applyFilters()", 1)[0]

        for tok in (
            "function findingsForFile(",
            "function findingsForEndpoint(",
            "function isPublicEndpoint(",
            "data-diag-count",
            "data-ep-id",
            "공개",
            "diag-dot",
            "data-rule-open",
            "data-jump",
            'typeof loadRuleIds === "function"',
            'typeof openRuleInCatalog === "function"',
            "openRuleInCatalog(",
            "치명", "높음", "중간", "낮음",
        ):
            self.assertIn(tok, self.js, tok)

        self.assertIn("node-endpoints", card_fn)
        self.assertNotIn("node-methods", card_fn)
        self.assertNotIn("data-diag-count", erd_fn)
        self.assertIn("MAP_DIAG.enabled && MAP_DIAG.available", hl_fn)
        self.assertIn('classList.add("dim")', hl_fn)

        added = self.diag_js + "\n" + card_fn
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2460-\u2473]", added))
        self.assertNotRegex(added, r"onclick\s*=\s*['\"][^'\"]*esc\(")

    def test_map_diag_css_tokens_no_hex_and_dim_opacity_preserved(self):
        self.assertTrue(self.diag_css.strip())
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.diag_css))
        self.assertIsNone(re.search(r"gradient\(", self.diag_css, re.I))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", self.diag_css))
        self.assertIn(".diag-dot", self.diag_css)
        dot_rule = self.diag_css.split(".diag-dot", 1)[1].split("}", 1)[0]
        self.assertIn("var(--red)", dot_rule)
        self.assertNotIn("animation", dot_rule)
        self.assertIn(":focus-visible", self.diag_css)
        self.assertIsNone(re.search(r"\bopacity\s*:", self.diag_css))
        self.assertIn(".node-card.dim { opacity: 1;", self.css)
        self.assertIn("border-top: 3px solid var(--lane-color);", self.css)

    def test_onclick_esc_caps_strict_for_map_diag(self):
        caps = {"map.js": 8, "studio.js": 20, "xray.js": 8}
        for name, cap in caps.items():
            text = (REPO / "devtools/frontend/js" / name).read_text(encoding="utf-8")
            got = len([ln for ln in text.splitlines() if re.search(r"onclick=.*esc\(", ln)])
            self.assertLessEqual(got, cap, name)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_pure_binding_functions_and_render_in_node(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const escFn = source.slice(source.indexOf('function esc('), source.indexOf('function stripEmoji('));
const diagSlice = source.slice(source.indexOf('/* map-diag:start */'), source.indexOf('/* map-diag:end */'));
const cardFn = source.slice(source.indexOf('function buildCardInner('), source.indexOf('function renderSubbarBadges('));

const ctx = {
  iconForFile() { return '<svg></svg>'; },
  getFileDiff() { return { status: 'same', label: '', delta: '' }; },
  document: { getElementById() { return null; } },
};
const state = vm.runInNewContext(escFn + '\n' + diagSlice + '\n' + cardFn + '\n; ({ MAP_DIAG });', ctx);

const findings = [
  { id: 'DES-001', severity: 'HIGH', file: 'app/main.py', line: 94, func: 'health_check', title: '응답 스키마 미지정' },
  { id: 'DB-002', severity: 'LOW', file: 'app/routers/authors.py', line: 31, func: 'list_authors', title: 'N+1 의심' },
  { id: 'DES-003', severity: 'LOW', file: 'app/routers/loans.py', line: 16, func: 'list_my_loans', title: '페이지네이션 없음' },
  { id: 'SEC-001', severity: 'CRITICAL', file: 'app/routers/reports.py', line: 12, func: '', title: '줄 일치 치명 항목' },
  { id: 'SEC-014', severity: 'LOW', file: 'app/services/books.py', line: 36, func: 'check_can_modify', title: '서비스 권한 체크' },
];
const files = [
  {
    path: 'app/main.py', name: 'main.py', dir: 'app', lines: 100,
    endpoints: [
      { id: 'GET:app/main.py:10:root', method: 'GET', full_path: '/', func_name: 'root', file: 'app/main.py', line: 10 },
      { id: 'GET:app/main.py:94:health_check', method: 'GET', full_path: '/health', func_name: 'health_check', file: 'app/main.py', line: 94 },
    ],
  },
  {
    path: 'app/routers/authors.py', name: 'authors.py', dir: 'app/routers', lines: 50,
    endpoints: [
      { id: 'GET:app/routers/authors.py:31:list_authors', method: 'GET', full_path: '/authors', func_name: 'list_authors', file: 'app/routers/authors.py', line: 31 },
    ],
  },
  {
    path: 'app/routers/loans.py', name: 'loans.py', dir: 'app/routers', lines: 40,
    endpoints: [
      { id: 'GET:app/routers/loans.py:16:list_my_loans', method: 'GET', full_path: '/loans/me', func_name: 'list_my_loans', file: 'app/routers/loans.py', line: 16 },
    ],
  },
  {
    path: 'app/routers/reports.py', name: 'reports.py', dir: 'app/routers', lines: 30,
    endpoints: [
      { id: 'GET:app/routers/reports.py:12:stock_report', method: 'GET', full_path: '/reports/stock', func_name: 'stock_report', file: 'app/routers/reports.py', line: 12 },
    ],
  },
  { path: 'app/services/books.py', name: 'books.py', dir: 'app/services', lines: 70, endpoints: [] },
  {
    path: 'app/routers/books.py', name: 'books.py', dir: 'app/routers', lines: 90,
    endpoints: [
      { id: 'POST:app/routers/books.py:20:create_book', method: 'POST', full_path: '/books', func_name: 'create_book', file: 'app/routers/books.py', line: 20 },
    ],
  },
];
const authEndpoints = [
  { id: 'GET:app/main.py:10:root', method: 'GET', full_path: '/', func_name: 'root', file: 'app/main.py', line: 10, level: 'PUBLIC', level_label: '공개 API' },
  { id: 'GET:app/main.py:94:health_check', method: 'GET', full_path: '/health', func_name: 'health_check', file: 'app/main.py', line: 94, level: 'PUBLIC', level_label: '공개 API' },
  { id: 'GET:app/routers/loans.py:16:list_my_loans', method: 'GET', full_path: '/loans/me', func_name: 'list_my_loans', file: 'app/routers/loans.py', line: 16, level: 'AUTH_REQUIRED', level_label: '로그인 필요' },
  { id: 'POST:app/routers/books.py:20:create_book', method: 'POST', full_path: '/books', func_name: 'create_book', file: 'app/routers/books.py', line: 20, level: 'RBAC_OR_OWNER', level_label: '권한 필요' },
];

// 1) File totals match total findings
const fileSum = files.reduce((acc, f) => acc + ctx.findingsForFile(findings, f.path).length, 0);
if (fileSum !== findings.length) process.exit(11);

// 2) Same file+func and same file+line match endpoint; service function stays file-only
const healthF = ctx.findingsForEndpoint(findings, files[0].endpoints[1]);
if (healthF.length !== 1 || healthF[0].id !== 'DES-001') process.exit(12);
const reportF = ctx.findingsForEndpoint(findings, files[3].endpoints[0]);
if (reportF.length !== 1 || reportF[0].id !== 'SEC-001') process.exit(13);
const serviceOnly = ctx.findingsForFile(findings, 'app/services/books.py');
if (serviceOnly.length !== 1 || serviceOnly[0].id !== 'SEC-014') process.exit(14);
const fakeEpInService = { id: 'GET:app/services/books.py:5:other', file: 'app/services/books.py', func_name: 'other', line: 5 };
if (ctx.findingsForEndpoint(findings, fakeEpInService).length !== 0) process.exit(15);

// 3) Red dot only for HIGH or CRITICAL
if (!ctx.hasHighSeverity(healthF)) process.exit(16);
if (!ctx.hasHighSeverity(reportF)) process.exit(17);
if (ctx.hasHighSeverity(serviceOnly)) process.exit(18);
if (ctx.hasHighSeverity([{ severity: 'MEDIUM' }, { severity: 'LOW' }])) process.exit(19);

// 4) PUBLIC detection
if (!ctx.isPublicEndpoint(authEndpoints, files[0].endpoints[1])) process.exit(20);
if (ctx.isPublicEndpoint(authEndpoints, files[2].endpoints[0])) process.exit(21);
if (ctx.isPublicEndpoint(authEndpoints, files[5].endpoints[0])) process.exit(22);

// 5) Card rendering: endpoints replace methods; counts >= 1; red dot only when HIGH/CRITICAL; PUBLIC label
state.MAP_DIAG.available = true;
state.MAP_DIAG.findings = findings;
state.MAP_DIAG.authEndpoints = authEndpoints;

const mainCard = ctx.buildCardInner(files[0]);
if (!mainCard.includes('node-endpoints') || mainCard.includes('node-methods')) process.exit(23);
if (!mainCard.includes('data-diag-count="1"') || !mainCard.includes('diag-dot') || !mainCard.includes('공개')) process.exit(24);
if (!mainCard.includes('data-ep-id="GET:app/main.py:94:health_check"')) process.exit(25);

const svcCard = ctx.buildCardInner(files[4]);
if (svcCard.includes('node-endpoints') || svcCard.includes('node-methods')) process.exit(26);
if (!svcCard.includes('data-diag-count="1"') || svcCard.includes('diag-dot')) process.exit(27);

const cleanCard = ctx.buildCardInner(files[5]);
if (cleanCard.includes('data-diag-count') || cleanCard.includes('diag-dot') || cleanCard.includes('공개')) process.exit(28);

// 6) Popover HTML escapes server strings, shows Korean severity, only shows rule link when ID exists in catalog
const popHtml = ctx.buildDiagPopoverHtml(
  'GET /health',
  [
    { id: 'DES-001', severity: 'HIGH', file: 'app/main.py', line: 94, title: '<script>xss</script>' },
    { id: 'UNKNOWN-999', severity: 'LOW', file: 'app/main.py', line: 10, title: '알 수 없는 규칙' },
  ],
  new Set(['DES-001']),
  true
);
if (!popHtml.includes('높음') || !popHtml.includes('낮음') || popHtml.includes('>HIGH<')) process.exit(29);
if (popHtml.includes('<script>xss</script>') || !popHtml.includes('&lt;script&gt;xss&lt;/script&gt;')) process.exit(30);
if (!popHtml.includes('data-rule-open="DES-001"') || popHtml.includes('data-rule-open="UNKNOWN-999"')) process.exit(31);
if (!popHtml.includes('data-jump="app/main.py" data-line="94"')) process.exit(32);
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/map.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_load_failure_disables_toggle_and_highlight_priority_in_node(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const escFn = source.slice(source.indexOf('function esc('), source.indexOf('function stripEmoji('));
const diagSlice = source.slice(source.indexOf('/* map-diag:start */'), source.indexOf('/* map-diag:end */'));
const hlFn = source.slice(source.indexOf('function applyHighlightState()'), source.indexOf('function applyFilters()'));

function makeClassList(initial = []) {
  const s = new Set(initial);
  return {
    add(...xs) { xs.forEach(x => s.add(x)); },
    remove(...xs) { xs.forEach(x => s.delete(x)); },
    contains(x) { return s.has(x); },
  };
}
function makeRow(epCount) {
  return { dataset: { epCount: String(epCount) }, classList: makeClassList() };
}
function makeCard(file, rows = []) {
  return {
    dataset: { file },
    classList: makeClassList(),
    querySelector() { return null; },
    querySelectorAll(sel) {
      if (sel === '.node-ep-row.dim') return rows.filter(r => r.classList.contains('dim'));
      if (sel === '.node-ep-row') return rows;
      return [];
    },
    appendChild() {},
  };
}

const toggleAttrs = {};
const toggleBtn = {
  disabled: false,
  setAttribute(k, v) { toggleAttrs[k] = v; },
};
const searchBox = { value: '' };
const row0 = makeRow(0);
const row1 = makeRow(1);
const cardHit = makeCard('app/main.py', [row0, row1]);
const cardClean = makeCard('app/routers/books.py', [makeRow(0)]);

const ctx = {
  MODE: 'lane',
  DATA: {
    files: [
      { path: 'app/main.py', in_links: [], out_links: [] },
      { path: 'app/routers/books.py', in_links: [], out_links: [] },
    ],
  },
  ACTIVE_TRACE: null,
  SELECTED_FILE: null,
  SELECTED_ERD_MODEL: null,
  GLOSSARY_HIGHLIGHT: null,
  ONLY_CHANGED: false,
  document: {
    getElementById(id) {
      if (id === 'diagOverlayToggle') return toggleBtn;
      if (id === 'searchBox') return searchBox;
      return null;
    },
    querySelectorAll(sel) {
      if (sel.includes('.node-card')) return [cardHit, cardClean];
      return [];
    },
  },
  fetch: async () => ({ ok: false, status: 500, json: async () => ({ error: 'fail' }) }),
  drawLaneEdges() {},
  drawCanvasEdges() {},
  requestAnimationFrame(fn) { fn(); },
  buildCardInner() { return ''; },
};
const state = vm.runInNewContext(escFn + '\n' + diagSlice + '\n' + hlFn + '\n; ({ MAP_DIAG });', ctx);

(async () => {
  // 1) Failed fetch hides counts and disables toggle
  state.MAP_DIAG.enabled = true;
  await ctx.loadMapDiag(true);
  if (state.MAP_DIAG.available !== false || state.MAP_DIAG.enabled !== false) process.exit(41);
  if (toggleBtn.disabled !== true || toggleAttrs['aria-pressed'] !== 'false') process.exit(42);

  // 2) With findings + toggle ON, 0-count card and 0-count row get .dim
  state.MAP_DIAG.available = true;
  state.MAP_DIAG.findings = [{ id: 'DES-001', severity: 'HIGH', file: 'app/main.py', line: 94, func: 'health_check' }];
  ctx.toggleDiagOverlay();
  if (toggleAttrs['aria-pressed'] !== 'true') process.exit(43);
  if (cardHit.classList.contains('dim') || !cardClean.classList.contains('dim')) process.exit(44);
  if (!row0.classList.contains('dim') || row1.classList.contains('dim')) process.exit(45);

  // 3) Selection highlight wins over diag toggle and clears row .dim
  ctx.SELECTED_FILE = 'app/routers/books.py';
  ctx.applyHighlightState();
  if (!cardClean.classList.contains('selected') || !cardHit.classList.contains('dim')) process.exit(46);
  if (row0.classList.contains('dim')) process.exit(47);
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/map.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


class FileEventsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map_css = (REPO / "devtools/frontend/css/map.css").read_text(encoding="utf-8")
        cls.studio_css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.map_js = (REPO / "devtools/frontend/js/map.js").read_text(encoding="utf-8")
        cls.event_css = "\n".join(
            re.findall(r"/\* file-events:start \*/(.*?)/\* file-events:end \*/", cls.map_css, re.S)
        )
        cls.event_js = "\n".join(
            re.findall(r"/\* file-events:start \*/(.*?)/\* file-events:end \*/", cls.map_js, re.S)
        )

    def test_file_events_css_uses_calm_tokens_distinct_borders_and_no_neon(self):
        self.assertTrue(self.event_css.strip())
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.event_css))
        self.assertIsNone(re.search(r"gradient\(|drop-shadow\(", self.event_css, re.I))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", self.event_css))
        # Every box-shadow inside file-events CSS must be 'none' (no neon glow)
        shadows = re.findall(r"box-shadow\s*:\s*([^;]+);", self.event_css)
        for sh in shadows:
            self.assertEqual(sh.strip(), "none")

        for tok in (
            ".node-card.evt-added",
            ".node-card.evt-code-added",
            ".node-card.evt-modified",
            ".node-card.evt-error",
            ".node-card.has-file-event",
            ".node-card.has-file-event.is-event-blink",
            "@keyframes evtBorderAdded",
            "@keyframes evtBorderCodeAdded",
            "@keyframes evtBorderModified",
            "@keyframes evtBorderError",
            ".node-event-badge",
            ".evt-badge-added",
            ".evt-badge-code-added",
            ".evt-badge-modified",
            ".evt-badge-error",
            ".node-ep-row.is-ep-new",
            ".file-event-tag",
            "prefers-reduced-motion: reduce",
        ):
            self.assertIn(tok, self.event_css, tok)

        # Studio live runtime error flash also blinks border calmly without glow
        err_flash = self.studio_css.split(".node-card.live-err-flash", 1)[1].split(".err-flash-badge", 1)[0]
        self.assertIn("cardErrFlash", err_flash)
        self.assertIn("outline-color: var(--red)", err_flash)
        self.assertIn("outline-color: var(--line)", err_flash)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", err_flash))

    def test_file_events_js_contracts_and_no_inline_handlers(self):
        self.assertTrue(self.event_js.strip())
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2460-\u2473]", self.event_js))
        self.assertNotRegex(self.event_js, r"onclick\s*=")
        for tok in (
            "function classifyFileChange(",
            "function syncFileEventsFromPayload(",
            "function resolveCardEvent(",
            "function applyCardEventClasses(",
            "function syncAllCardEventClasses(",
            "function acknowledgeFileEvent(",
            "function replayFileEventBlinks(",
            "function clearFileEvents(",
            "data-replay-file-events",
            "data-clear-file-events",
        ):
            self.assertIn(tok, self.map_js, tok)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_file_events_classification_and_blink_lifecycle_in_node(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const escFn = source.slice(source.indexOf('function esc('), source.indexOf('function stripEmoji('));
const eventSlice = source.slice(source.indexOf('/* file-events:start */'), source.indexOf('/* file-events:end */'));
const diagSlice = source.slice(source.indexOf('/* map-diag:start */'), source.indexOf('/* map-diag:end */'));
const cardFn = source.slice(source.indexOf('function buildCardInner('), source.indexOf('function renderSubbarBadges('));

function makeClassList() {
  const s = new Set();
  return {
    add(...xs) { xs.forEach(x => s.add(x)); },
    remove(...xs) { xs.forEach(x => s.delete(x)); },
    contains(x) { return s.has(x); },
  };
}

const store = {};
const ctx = {
  DATA: null,
  SNAPSHOT: null,
  sessionStorage: {
    getItem(k) { return k in store ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
  },
  document: { getElementById() { return null; }, querySelectorAll() { return []; } },
  iconForFile() { return '<svg></svg>'; },
  getFileDiff() { return { status: 'same', label: '', delta: '' }; },
  visibleFiles() { return ctx.DATA ? ctx.DATA.files : []; },
  renderAll() {},
  showToast() {},
  setTimeout: () => 1,
  clearTimeout: () => {},
};
vm.runInNewContext(escFn + '\n' + eventSlice + '\n' + diagSlice + '\n' + cardFn, ctx);

const t0 = 100000;
const basePayload = {
  root_path: '/proj',
  files: [
    { path: 'main.py', name: 'main.py', dir: '.', lines: 20, content_hash: 'h1', mtime: 1000, mtime_tier: 'old', endpoints: [] },
    {
      path: 'app/routers/books.py', name: 'books.py', dir: 'app/routers', lines: 40, content_hash: 'h2', mtime: 1000, mtime_tier: 'old',
      endpoints: [{ id: 'GET:app/routers/books.py:10:list_books', method: 'GET', full_path: '/books', func_name: 'list_books' }],
    },
    { path: 'app/config.py', name: 'config.py', dir: 'app', lines: 12, content_hash: 'h3', mtime: 1000, mtime_tier: 'old', endpoints: [] },
  ],
};

// 1) Initial uniform scan sets baseline with 0 false events
const batch0 = ctx.syncFileEventsFromPayload(basePayload, t0);
ctx.DATA = basePayload;
if (batch0.length !== 0) process.exit(11);
if (ctx.resolveCardEvent(basePayload.files[0], t0) !== null) process.exit(12);

// 2) Next scan: new file + new API/code in books.py + in-place modification in config.py + syntax error file
const t1 = t0 + 2000;
const nextPayload = {
  root_path: '/proj',
  files: [
    basePayload.files[0],
    {
      path: 'app/routers/books.py', name: 'books.py', dir: 'app/routers', lines: 52, content_hash: 'h2_new', mtime: 1002, mtime_tier: 'just',
      endpoints: [
        { id: 'GET:app/routers/books.py:12:list_books', method: 'GET', full_path: '/books', func_name: 'list_books' },
        { id: 'POST:app/routers/books.py:28:create_book', method: 'POST', full_path: '/books', func_name: 'create_book' },
      ],
    },
    { path: 'app/config.py', name: 'config.py', dir: 'app', lines: 12, content_hash: 'h3_mod', mtime: 1002, mtime_tier: 'just', endpoints: [] },
    { path: 'app/routers/reviews.py', name: 'reviews.py', dir: 'app/routers', lines: 25, content_hash: 'h4', mtime: 1002, mtime_tier: 'just', endpoints: [] },
    { path: 'app/broken.py', name: 'broken.py', dir: 'app', lines: 8, content_hash: 'h5', mtime: 1002, mtime_tier: 'just', syntax_error: '3번 줄 문법 오류', endpoints: [] },
  ],
};
const batch1 = ctx.syncFileEventsFromPayload(nextPayload, t1);
ctx.DATA = nextPayload;
if (batch1.length !== 4) process.exit(13);

const evBooks = ctx.resolveCardEvent(nextPayload.files[1], t1 + 100);
if (!evBooks || evBooks.kind !== 'code-added' || evBooks.label !== 'API +1' || !evBooks.blinking) process.exit(14);

const evCfg = ctx.resolveCardEvent(nextPayload.files[2], t1 + 100);
if (!evCfg || evCfg.kind !== 'modified' || evCfg.label !== '코드 수정' || !evCfg.blinking) process.exit(15);

const evNew = ctx.resolveCardEvent(nextPayload.files[3], t1 + 100);
if (!evNew || evNew.kind !== 'added' || evNew.label !== '새 파일' || !evNew.blinking) process.exit(16);

const evErr = ctx.resolveCardEvent(nextPayload.files[4], t1 + 100);
if (!evErr || evErr.kind !== 'error' || evErr.label !== '문법 오류' || !evErr.blinking) process.exit(17);

// 3) Card HTML includes event badge and marks only the newly added endpoint row
const booksHtml = ctx.buildCardInner(nextPayload.files[1]);
if (!booksHtml.includes('evt-badge-code-added') || !booksHtml.includes('API +1')) process.exit(18);
if (!booksHtml.includes('is-ep-new') || !booksHtml.includes('node-ep-added')) process.exit(19);

// 4) Blinking expires after 18s while colored border state remains
const cardEl = { dataset: { file: 'app/routers/reviews.py' }, classList: makeClassList() };
ctx.applyCardEventClasses(cardEl, nextPayload.files[3], t1 + 500);
if (!cardEl.classList.contains('evt-added') || !cardEl.classList.contains('is-event-blink')) process.exit(20);

ctx.applyCardEventClasses(cardEl, nextPayload.files[3], t1 + 25000);
if (!cardEl.classList.contains('evt-added') || cardEl.classList.contains('is-event-blink')) process.exit(21);

// 5) Acknowledge stops blink immediately; clear removes all events
ctx.acknowledgeFileEvent('app/routers/books.py');
if (ctx.resolveCardEvent(nextPayload.files[1], t1 + 500).blinking !== false) process.exit(22);

ctx.clearFileEvents(false);
if (ctx.resolveCardEvent(nextPayload.files[1], t1 + 500) !== null) process.exit(23);
"""
        proc = subprocess.run(["node", "-e", script, str(REPO / "devtools/frontend/js/map.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


if __name__ == "__main__":
    unittest.main()
