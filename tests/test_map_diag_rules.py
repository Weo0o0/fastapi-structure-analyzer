"""studio.js 규칙 도감 연결 헬퍼(문자열/노드 실행) 테스트."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STUDIO = REPO / "devtools" / "frontend" / "js" / "studio.js"


def _node_load_rule_ids(mock_fetch: str) -> dict:
    src = STUDIO.read_text(encoding="utf-8")
    script = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
global.window = global;
global.document = {
  addEventListener() {},
  querySelectorAll() { return []; },
  getElementById() { return null; },
};
global.typeIcon = (k) => String(k);
global.esc = (s) => String(s ?? '');
global.showToast = () => {};
global.navigator = {};
global.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.sessionStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.fetch = __MOCK_FETCH__;
global.startTraceById = async () => {};
global.renderTraceDock = () => {};
global.focusTraceStep = () => {};
global.clearTrace = () => {};
global.selectFile = () => {};
global.renderDrawer = async () => {};
global.renderAll = () => {};
global.applyLiveErrorFlashing = () => {};
global.pollLiveErrors = () => {};
global.setInterval = () => 0;
global.DATA = null;
global.MODE = "lane";
global.setMode = () => {};
global.ACTIVE_TRACE = null;
global.SELECTED_FILE = null;
global.KEEP_TRACE_SCOPE = false;
global.STUDIO_TRACE_DETAIL = null;
global.TRACE_FOCUS_STEP_IDX = null;
eval(src);
(async () => {
  const out = {};
  try {
    const ids = await loadRuleIds();
    out.ok = true;
    out.ids = Array.from(ids);
    out.isSet = ids instanceof Set;
  } catch (e) {
    out.ok = false;
    out.error = String(e && e.message || e);
  }
  process.stdout.write(JSON.stringify(out));
})().catch((e) => {
  process.stdout.write(JSON.stringify({ ok: false, error: String(e && e.message || e) }));
});
"""
    script = script.replace("__MOCK_FETCH__", mock_fetch)
    proc = subprocess.run(
        ["node", "-e", script, str(STUDIO)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node failed: {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}")
    return json.loads(proc.stdout.strip() or "{}")


class StudioRuleBridgeTests(unittest.TestCase):
    def test_bridge_functions_exist(self):
        src = STUDIO.read_text(encoding="utf-8")
        self.assertIn("async function loadRuleIds()", src)
        self.assertIn("async function openRuleInCatalog(ruleId)", src)
        self.assertIn('openAudit("rules")', src)
        self.assertIn("RULES_EXPANDED.add(id)", src)
        self.assertIn("data-rule-toggle", src)
        self.assertIn("scrollIntoView({ block: \"center\" })", src)

    def test_no_new_onclick_esc_added_by_bridge(self):
        src = STUDIO.read_text(encoding="utf-8")
        # bridge uses data-rule-toggle comparison, not selector interpolation
        self.assertIn("head.dataset.ruleToggle === id", src)
        self.assertNotIn("data-rule-open", src)

    def test_load_rule_ids_success_and_failure(self):
        ok = _node_load_rule_ids(
            "async () => ({ json: async () => ({ rules: [{id:'SEC-001'},{id:'DES-001'}] }) })"
        )
        self.assertTrue(ok.get("ok"), ok)
        self.assertTrue(ok.get("isSet"), ok)
        self.assertEqual(ok.get("ids"), ["SEC-001", "DES-001"])

        bad = _node_load_rule_ids("async () => { throw new Error('boom'); }")
        self.assertTrue(bad.get("ok"), bad)
        self.assertEqual(bad.get("ids"), [])

    def test_open_rule_stops_when_modal_changed_while_waiting(self):
        src = STUDIO.read_text(encoding="utf-8")
        body = src.split("async function openRuleInCatalog", 1)[1].split("function setRulesQuery", 1)[0]
        self.assertIn('AUDIT_TAB !== "rules"', body)


class MapRequestOrderTests(unittest.TestCase):
    def test_load_map_ignores_stale_responses_and_empty_rule_ids_not_cached(self):
        js = (REPO / "devtools" / "frontend" / "js" / "map.js").read_text(encoding="utf-8")
        body = js.split("async function loadMap(", 1)[1].split("async function", 1)[0]
        self.assertIn("reqSeq !== MAP_REQ_SEQ", body)
        ids = js.split("async function ensureDiagRuleIds", 1)[1].split("function refreshDiagCards", 1)[0]
        self.assertIn("if (ids.size)", ids)


if __name__ == "__main__":
    unittest.main()
