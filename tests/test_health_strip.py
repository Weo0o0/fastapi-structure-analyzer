"""상단 프로젝트 건강·보안 계기판 스트립(index.html · studio.css · studio.js) 테스트."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO / "devtools") not in sys.path:
    sys.path.insert(0, str(REPO / "devtools"))

import frontend_loader as fl  # noqa: E402

STUDIO_CSS = REPO / "devtools/frontend/css/studio.css"
STUDIO_JS = REPO / "devtools/frontend/js/studio.js"

NODE_TEST_SCRIPT = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('/* health-strip:start */');
const end = source.indexOf('/* health-strip:end */');
if (start === -1 || end === -1) { console.error('missing markers'); process.exit(10); }
const slice = source.slice(start, end);

const clicks = [];
const stripEl = { innerHTML: '' };
const actions = [];
let mapCalls = 0;

const ctx = {
  document: {
    getElementById(id) { return id === 'healthStrip' ? stripEl : null; },
    addEventListener(ev, fn) { if (ev === 'click') clicks.push(fn); },
  },
  esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  },
  openAudit(tab) { actions.push(['audit', tab]); },
  openDeepAnalysis(tab) { actions.push(['deep', tab]); },
  openAlembic() { actions.push(['alembic']); },
  async loadMap(manual) { mapCalls++; return manual ? 'manual' : 'auto'; },
  fetch: async (url) => {
    if (url === '/api/auth_matrix') throw new Error('network down');
    if (url === '/api/audit') return { ok: true, json: async () => ({ score: 92, grade: 'A', total: 0, by_severity: {} }) };
    if (url === '/api/test_map') return { ok: true, json: async () => ({ summary: { covered: 5, endpoints: 5, percent: 100, tests: 8 } }) };
    if (url === '/api/alembic') return { ok: true, json: async () => ({ initialized: true, revisions: [{ revision: '001' }], drift: { is_synced: true, unmigrated_tables: [], unmigrated_columns: [] } }) };
    return { ok: false, json: async () => ({}) };
  },
};

vm.runInNewContext(slice, ctx);

// 1) Healthy state
const healthy = ctx.buildHealthStripHtml({
  loading: false,
  audit: { score: 92, grade: 'A', total: 0, suspected: 0, by_severity: {} },
  auth: { summary: { total: 6, public: 1, auth_required: 3, rbac_or_owner: 2, unverified: 0, warnings: 0 }, warnings: [] },
  testmap: { summary: { covered: 5, endpoints: 6, percent: 83.3, tests: 7 } },
  alembic: { initialized: true, revisions: [{}], drift: { is_synced: true, unmigrated_tables: [], unmigrated_columns: [] } },
});
for (const must of ['A등급', '안전 · 0건', '공개 1/6', '5/6', '83%', '일치', 'health-seg-safe', 'is-good']) {
  if (!healthy.includes(must)) { console.error('healthy missing:', must); process.exit(11); }
}
if (/onclick\s*=/i.test(healthy)) { console.error('unexpected inline onclick'); process.exit(12); }

// 2) Risky + drift + XSS escaping
const risky = ctx.buildHealthStripHtml({
  loading: false,
  audit: { score: 9, grade: '<script>x</script>', total: 10, suspected: 6, by_severity: { CRITICAL: 3, HIGH: 4, MEDIUM: 1, LOW: 2 } },
  auth: { summary: { total: 6, public: 5, warnings: 3 }, warnings: [{}, {}, {}] },
  testmap: { summary: { covered: 1, endpoints: 10, percent: 10, tests: 2 } },
  alembic: { initialized: true, revisions: [{}, {}], drift: { is_synced: false, unmigrated_tables: [{}], unmigrated_columns: [{}] } },
});
for (const must of ['10건', '의심 6', '경고 3건', '1/10', '차이 2건', 'health-seg-critical', 'health-seg-high', 'is-bad']) {
  if (!risky.includes(must)) { console.error('risky missing:', must); process.exit(13); }
}
if (risky.includes('<script>x</script>') || !risky.includes('&lt;script&gt;x&lt;/script&gt;')) {
  console.error('grade not escaped'); process.exit(14);
}

// 3) Uninitialized alembic
const uninit = ctx.buildHealthStripHtml({
  loading: false,
  audit: { score: 0, grade: 'D', total: 0, by_severity: {} },
  auth: { summary: { total: 0, public: 0, warnings: 0 }, warnings: [] },
  testmap: { summary: { covered: 0, endpoints: 0, percent: 0, tests: 0 } },
  alembic: { initialized: false, revisions: [], drift: { is_synced: true } },
});
if (!uninit.includes('미초기화')) { console.error('missing uninit label'); process.exit(15); }

// 4) Delegated click dispatch
const clickFn = clicks[0];
if (typeof clickFn !== 'function') { console.error('no click listener'); process.exit(16); }
for (const act of ['audit', 'auth', 'testmap', 'alembic']) {
  clickFn({ target: { closest: () => ({ dataset: { healthAction: act } }) } });
}
const expected = JSON.stringify([['audit', 'findings'], ['deep', 'auth'], ['deep', 'testmap'], ['alembic']]);
if (JSON.stringify(actions) !== expected) {
  console.error('bad actions:', JSON.stringify(actions)); process.exit(17);
}

// 5) Partial API failure resilience & loadMap refresh hook
(async () => {
  await ctx.loadHealthStrip(false);
  if (!stripEl.innerHTML.includes('A등급') || !stripEl.innerHTML.includes('조회 불가') || !stripEl.innerHTML.includes('5/5')) {
    console.error('partial failure fallback failed:', stripEl.innerHTML);
    process.exit(18);
  }
  const ret = await ctx.loadMap(true);
  if (ret !== 'manual' || mapCalls !== 1) {
    console.error('loadMap wrapper failed');
    process.exit(19);
  }
})().catch((err) => { console.error(err); process.exit(20); });
"""


class HealthStripStaticTests(unittest.TestCase):
    def test_tiers_keep_health_strip_studio_only(self):
        m_html = fl.render_page("map")
        x_html = fl.render_page("xray")
        s_html = fl.render_page("studio")
        self.assertIn('id="healthStrip"', s_html)
        self.assertIn('aria-label="프로젝트 건강·보안 계기판"', s_html)
        for tier_name, html in (("map", m_html), ("xray", x_html)):
            self.assertNotIn('id="healthStrip"', html, tier_name)
            self.assertNotIn("health-strip", html, tier_name)

    def test_css_block_has_tokens_focus_reduced_motion_and_no_hex(self):
        css = STUDIO_CSS.read_text(encoding="utf-8")
        self.assertIn("/* health-strip:start */", css)
        self.assertIn("/* health-strip:end */", css)
        block = css.split("/* health-strip:start */", 1)[1].split("/* health-strip:end */", 1)[0]
        self.assertIn(":focus-visible", block)
        self.assertIn("prefers-reduced-motion: reduce", block)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", block))
        self.assertIsNone(re.search(r"https?://", block))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", block))

    def test_js_uses_only_existing_apis_and_no_inline_onclick(self):
        js = STUDIO_JS.read_text(encoding="utf-8")
        block = js.split("/* health-strip:start */", 1)[1].split("/* health-strip:end */", 1)[0]
        for api in ("/api/audit", "/api/auth_matrix", "/api/test_map", "/api/alembic"):
            self.assertIn(api, block)
        self.assertNotRegex(block, r"onclick\s*=")
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", block))


@unittest.skipUnless(shutil.which("node"), "Node.js is required")
class HealthStripBehaviorTests(unittest.TestCase):
    def test_render_actions_partial_failure_and_refresh_in_node(self):
        proc = subprocess.run(
            ["node", "-e", NODE_TEST_SCRIPT, str(STUDIO_JS)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
